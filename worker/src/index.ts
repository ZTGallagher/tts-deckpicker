// Deck Picker feedback Worker.
//   POST /feedback  public, called by the TTS tablet (no secrets in the client)
//   POST /spawn     public, logs a deck a player spawned (recent decks)
//   POST /recent    public, lists a player's recent spawns (POST so the Steam ID stays out of URLs)
//   GET  /export    bearer-token protected, used by the weekly review job
//   GET  /health    liveness
import { validateFeedback, validateRecent, validateSpawn, type Feedback } from "./validate";
import { ipKey, MAX_BODY_BYTES } from "./limits";

export interface Env {
  DB: D1Database;
  // "1" turns the public endpoints off (503) without deleting anything; see `task cf:pause`.
  PAUSED?: string;
  // Secrets (wrangler secret put ...). Never in wrangler.toml.
  HASH_SALT: string;
  EXPORT_TOKEN: string;
  // Tunables ([vars] in wrangler.toml). Strings because vars may be strings.
  MIN_CLIENT_VERSION?: string;
  RL_IP_PER_HOUR?: string;
  RL_IP_PER_DAY?: string;
  RL_RATER_PER_HOUR?: string;
  RL_RATER_PER_DAY?: string;
  RL_GLOBAL_PER_DAY?: string;
  MAX_REVISIONS_PER_DAY?: string;
  MAX_RATERS_PER_IP_DECK_DAY?: string;
  RL_SPAWN_IP_PER_HOUR?: string;
  RL_SPAWN_RATER_PER_HOUR?: string;
  RL_RECENT_IP_PER_HOUR?: string;
}

const EXPORT_MAX_LIMIT = 5000;
const HOUR = 3600;
const DAY = 86400;

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers },
  });
const fail = (status: number, error: string, extra: Record<string, unknown> = {}, headers?: Record<string, string>) =>
  json(status, { ok: false, error, ...extra }, headers);

const num = (v: string | undefined, dflt: number) => {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : dflt;
};

// ---------- hashing ----------

const enc = new TextEncoder();
const hex = (buf: ArrayBuffer) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");

async function hmac(secret: string, domain: string, value: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  // Domain separation so an IP hash can never equal a rater hash.
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(`${domain}\u0000${value}`));
  return hex(sig).slice(0, 32);
}

async function sha256(value: string): Promise<string> {
  return hex(await crypto.subtle.digest("SHA-256", enc.encode(value))).slice(0, 32);
}


// Constant-time string compare (via fixed-length digests).
async function safeEqual(a: string, b: string): Promise<boolean> {
  const [da, db] = await Promise.all([crypto.subtle.digest("SHA-256", enc.encode(a)), crypto.subtle.digest("SHA-256", enc.encode(b))]);
  const x = new Uint8Array(da), y = new Uint8Array(db);
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}

// ---------- rate limiting (fixed windows in D1) ----------

interface Limit { key: string; window: number; max: number }

/** Increments every counter and returns the first limit exceeded (or null). */
async function hit(db: D1Database, now: number, limits: Limit[]): Promise<Limit | null> {
  const stmt = db.prepare(
    `INSERT INTO rate_limits (key, window_start, count) VALUES (?1, ?2, 1)
     ON CONFLICT (key, window_start) DO UPDATE SET count = count + 1
     RETURNING count`,
  );
  const results = await db.batch<{ count: number }>(
    limits.map((l) => stmt.bind(`${l.key}:${l.window}`, now - (now % l.window))),
  );
  for (let i = 0; i < limits.length; i++) {
    const count = results[i].results[0]?.count ?? 0;
    if (count > limits[i].max) return limits[i];
  }
  return null;
}

const tooMany = (l: Limit, now: number, why = "rate limited") =>
  fail(429, why, { scope: l.key.split(":")[0] }, { "retry-after": String(l.window - (now % l.window)) });

// ---------- body reading ----------

type ReadResult = { text: string } | { error: "too_large" | "bad_utf8" };

async function readCapped(req: Request, cap: number): Promise<ReadResult> {
  if (!req.body) return { text: "" };
  const reader = req.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > cap) {
      await reader.cancel();
      return { error: "too_large" };
    }
    chunks.push(value);
  }
  const all = new Uint8Array(total);
  let off = 0;
  for (const c of chunks) { all.set(c, off); off += c.byteLength; }
  try {
    return { text: new TextDecoder("utf-8", { fatal: true, ignoreBOM: false }).decode(all) };
  } catch {
    return { error: "bad_utf8" };
  }
}

// ---------- POST /feedback ----------

interface Prelude { now: number; ipHash: string; body: unknown }

/** Shared front half of the POST endpoints: config, content-type, size, per-IP limits, JSON parse. */
async function prelude(req: Request, env: Env, ipLimits: (ipHash: string) => Limit[]): Promise<Prelude | Response> {
  if (!env.HASH_SALT || env.HASH_SALT.length < 16) return fail(503, "server not configured");

  const ctype = (req.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
  if (ctype !== "application/json") return fail(415, "content-type must be application/json");
  const declared = req.headers.get("content-length");
  if (declared !== null && (!/^\d+$/.test(declared) || Number(declared) > MAX_BODY_BYTES))
    return fail(413, `body larger than ${MAX_BODY_BYTES} bytes`);

  const now = Math.floor(Date.now() / 1000);
  const ip = req.headers.get("cf-connecting-ip") ?? "unknown";
  const ipHash = await hmac(env.HASH_SALT, "ip", ipKey(ip));

  // Per-IP (and global) limits apply to every attempt, valid or not.
  const pre = await hit(env.DB, now, ipLimits(ipHash));
  if (pre) return tooMany(pre, now);

  const read = await readCapped(req, MAX_BODY_BYTES);
  if ("error" in read)
    return read.error === "too_large" ? fail(413, `body larger than ${MAX_BODY_BYTES} bytes`) : fail(400, "body is not valid UTF-8");
  let body: unknown;
  try {
    body = JSON.parse(read.text);
  } catch {
    return fail(400, "body is not valid JSON");
  }
  return { now, ipHash, body };
}

const rejected = (errors: string[], what: string) => {
  const outdated = errors.some((e) => e.startsWith("client_version below"));
  return fail(outdated ? 426 : 400, outdated ? "client outdated" : `invalid ${what}`, { details: errors });
};

async function postFeedback(req: Request, env: Env): Promise<Response> {
  const p = await prelude(req, env, (ipHash) => [
    { key: `ip:${ipHash}`, window: HOUR, max: num(env.RL_IP_PER_HOUR, 30) },
    { key: `ip:${ipHash}`, window: DAY, max: num(env.RL_IP_PER_DAY, 200) },
    { key: `global:all`, window: DAY, max: num(env.RL_GLOBAL_PER_DAY, 20000) },
  ]);
  if (p instanceof Response) return p;
  const { now, ipHash, body } = p;

  const v = validateFeedback(body, env.MIN_CLIENT_VERSION ?? "0.0.0");
  if (!v.ok) return rejected(v.errors, "feedback");
  const fb = v.value;
  const raterHash = await hmac(env.HASH_SALT, "steam", fb.steam_id);

  const perRater = await hit(env.DB, now, [
    { key: `rater:${raterHash}`, window: HOUR, max: num(env.RL_RATER_PER_HOUR, 20) },
    { key: `rater:${raterHash}`, window: DAY, max: num(env.RL_RATER_PER_DAY, 100) },
  ]);
  if (perRater) return tooMany(perRater, now);

  return storeFeedback(env, fb, raterHash, ipHash, now);
}

// validateFeedback builds Feedback with a fixed key order (vibes sorted), so
// plain JSON.stringify is canonical. steam_id is already in rater_hash.
function canonicalRating(fb: Feedback): string {
  // deck is omitted when null so hashes of ordinary ratings match pre-0002 rows.
  const { steam_id: _s, client_version: _c, deck, ...rest } = fb;
  if (deck) (rest as Record<string, unknown>).deck = deck;
  return JSON.stringify(rest);
}

async function storeFeedback(env: Env, fb: Feedback, raterHash: string, ipHash: string, now: number): Promise<Response> {
  const iso = new Date(now * 1000).toISOString();
  const day = iso.slice(0, 10);
  const payloadHash = await sha256(canonicalRating(fb));

  const [mine, ipRaters] = await env.DB.batch([
    env.DB.prepare(`SELECT id, payload_hash, superseded FROM feedback WHERE rater_hash = ?1 AND deck_id = ?2 AND day = ?3 ORDER BY id`)
      .bind(raterHash, fb.deck_id, day),
    env.DB.prepare(`SELECT COUNT(DISTINCT rater_hash) AS n FROM feedback WHERE ip_hash = ?1 AND deck_id = ?2 AND day = ?3 AND rater_hash != ?4`)
      .bind(ipHash, fb.deck_id, day, raterHash),
  ]);
  const rows = mine.results as { id: number; payload_hash: string; superseded: number }[];
  const latest = rows.find((r) => r.superseded === 0);

  // Exact repeat (double-click, retry): accept idempotently, store nothing.
  if (latest && latest.payload_hash === payloadHash) return json(200, { ok: true, id: latest.id, duplicate: true });

  if (rows.length >= num(env.MAX_REVISIONS_PER_DAY, 3))
    return fail(429, "already rated this deck today", { scope: "deck" }, { "retry-after": String(DAY - (now % DAY)) });

  // Many Steam IDs voting on one deck from one network = likely sock puppets.
  // A real pod sharing a LAN fits under the default of 6.
  const otherRaters = (ipRaters.results[0] as { n: number }).n;
  if (otherRaters >= num(env.MAX_RATERS_PER_IP_DECK_DAY, 6))
    return fail(429, "too many raters for this deck from this network today", { scope: "ip_deck" });

  const j = (x: unknown) => (x === null ? null : JSON.stringify(x));
  const stmts = [
    env.DB.prepare(`UPDATE feedback SET superseded = 1 WHERE rater_hash = ?1 AND deck_id = ?2 AND day = ?3 AND superseded = 0`)
      .bind(raterHash, fb.deck_id, day),
    env.DB.prepare(
      `INSERT INTO feedback (created_at, day, deck_id, data_version, client_version, rater_hash, ip_hash, payload_hash,
         power, salt, strategy, vibes_json, won, pod_size, experience, other_brackets_json, claimed_json, note, deck_json)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17, ?18, ?19) RETURNING id`,
    ).bind(iso, day, fb.deck_id, fb.data_version, fb.client_version, raterHash, ipHash, payloadHash,
      fb.power, fb.salt, fb.strategy, j(fb.vibes), fb.won, fb.pod_size, fb.experience,
      j(fb.other_brackets), j(fb.claimed), fb.note, j(fb.deck)),
    env.DB.prepare(
      `INSERT INTO raters (rater_hash, first_seen, last_seen, submissions) VALUES (?1, ?2, ?2, 1)
       ON CONFLICT (rater_hash) DO UPDATE SET last_seen = ?2, submissions = submissions + 1`,
    ).bind(raterHash, iso),
  ];
  const res = await env.DB.batch(stmts); // D1 batches run as one transaction
  const id = (res[1].results[0] as { id: number }).id;
  return json(201, { ok: true, id, updated: rows.length > 0 });
}

// ---------- POST /spawn, POST /recent ----------

const SPAWN_KEEP_PER_RATER = 50;
const SPAWN_MAX_AGE_DAYS = 180;

async function postSpawn(req: Request, env: Env): Promise<Response> {
  const p = await prelude(req, env, (ipHash) => [
    { key: `spawn_ip:${ipHash}`, window: HOUR, max: num(env.RL_SPAWN_IP_PER_HOUR, 120) },
  ]);
  if (p instanceof Response) return p;
  const { now, body } = p;

  const v = validateSpawn(body, env.MIN_CLIENT_VERSION ?? "0.0.0");
  if (!v.ok) return rejected(v.errors, "spawn");
  const raterHash = await hmac(env.HASH_SALT, "steam", v.value.steam_id);

  const perRater = await hit(env.DB, now, [
    { key: `spawn_rater:${raterHash}`, window: HOUR, max: num(env.RL_SPAWN_RATER_PER_HOUR, 60) },
  ]);
  if (perRater) return tooMany(perRater, now);

  const { id, ...rest } = v.value.deck;
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO spawns (rater_hash, created_at, deck_id, deck_json) VALUES (?1, ?2, ?3, ?4)`)
      .bind(raterHash, new Date(now * 1000).toISOString(), id, JSON.stringify(rest)),
    env.DB.prepare(
      `DELETE FROM spawns WHERE rater_hash = ?1
         AND id NOT IN (SELECT id FROM spawns WHERE rater_hash = ?1 ORDER BY id DESC LIMIT ?2)`,
    ).bind(raterHash, SPAWN_KEEP_PER_RATER),
  ]);
  return json(201, { ok: true });
}

async function postRecent(req: Request, env: Env): Promise<Response> {
  const p = await prelude(req, env, (ipHash) => [
    { key: `recent_ip:${ipHash}`, window: HOUR, max: num(env.RL_RECENT_IP_PER_HOUR, 240) },
  ]);
  if (p instanceof Response) return p;

  const v = validateRecent(p.body, env.MIN_CLIENT_VERSION ?? "0.0.0");
  if (!v.ok) return rejected(v.errors, "request");
  const raterHash = await hmac(env.HASH_SALT, "steam", v.value.steam_id);

  // Latest spawn per deck, newest first.
  const { results } = await env.DB.prepare(
    `SELECT deck_id, deck_json, created_at FROM spawns
      WHERE rater_hash = ?1 AND id IN (SELECT MAX(id) FROM spawns WHERE rater_hash = ?1 GROUP BY deck_id)
      ORDER BY id DESC LIMIT ?2`,
  ).bind(raterHash, v.value.limit).all<{ deck_id: string; deck_json: string; created_at: string }>();
  const recent = results.map((r) => {
    const d = JSON.parse(r.deck_json) as { name: string; commanders: string[]; bracket?: number; colors: string };
    return { deck_id: r.deck_id, name: d.name, commanders: d.commanders, ...(d.bracket === undefined ? {} : { bracket: d.bracket }), colors: d.colors, spawned_at: r.created_at };
  });
  return json(200, { ok: true, recent });
}

// What `task cf:pause` turns off: the public endpoints. /export and /health stay up.
const PAUSABLE = new Set(["/feedback", "/spawn", "/recent"]);

// ---------- GET /health ----------
// Liveness. With ?db=1 it also runs one trivial read, so tools/health.py can
// tell "the Worker is up" apart from "and its database answers".
async function getHealth(env: Env, url: URL): Promise<Response> {
  const paused = env.PAUSED === "1" ? { paused: true } : {};
  if (url.searchParams.get("db") !== "1") return json(200, { ok: true, ...paused });
  try {
    await env.DB.prepare("SELECT 1").first();
    return json(200, { ok: true, db: true, ...paused });
  } catch (err) {
    console.error("health db", err instanceof Error ? err.message : String(err));
    return json(503, { ok: false, db: false });
  }
}

// ---------- GET /export ----------

function parseTime(v: string | null, dflt: Date): Date | null {
  if (v === null || v === "") return dflt;
  if (!/^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d{1,3})?)?Z)?$/.test(v)) return null;
  const d = new Date(v.length === 10 ? `${v}T00:00:00Z` : v);
  return Number.isNaN(d.getTime()) ? null : d;
}

interface Row {
  id: number; created_at: string; day: string; deck_id: string; data_version: string; client_version: string;
  rater_hash: string; ip_hash: string; power: string | null; salt: number | null; strategy: string | null;
  vibes_json: string | null; won: string | null; pod_size: number | null; experience: string | null;
  other_brackets_json: string | null; claimed_json: string | null; note: string | null; deck_json: string | null; superseded: number;
  rater_first_seen: string | null; rater_submissions: number | null; ip_raters_same_deck_day: number;
}

async function getExport(req: Request, env: Env, url: URL): Promise<Response> {
  const auth = req.headers.get("authorization") ?? "";
  const m = /^Bearer (\S+)$/.exec(auth);
  // Fail closed if the secret is missing or weak.
  if (!env.EXPORT_TOKEN || env.EXPORT_TOKEN.length < 32 || !m || !(await safeEqual(m[1], env.EXPORT_TOKEN)))
    return fail(401, "unauthorized", {}, { "www-authenticate": "Bearer" });

  const nowD = new Date();
  const since = parseTime(url.searchParams.get("since"), new Date(nowD.getTime() - 7 * DAY * 1000));
  const until = parseTime(url.searchParams.get("until"), nowD);
  if (!since || !until || since >= until) return fail(400, "since/until must be YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ, since < until");
  const afterRaw = url.searchParams.get("after_id") ?? "0";
  const limitRaw = url.searchParams.get("limit") ?? "1000";
  if (!/^\d{1,12}$/.test(afterRaw) || !/^\d{1,5}$/.test(limitRaw)) return fail(400, "after_id/limit must be integers");
  const limit = Math.min(Math.max(Number(limitRaw), 1), EXPORT_MAX_LIMIT);
  for (const k of url.searchParams.keys())
    if (!["since", "until", "after_id", "limit"].includes(k)) return fail(400, `unknown parameter: ${k.slice(0, 40)}`);

  const { results } = await env.DB.prepare(
    `SELECT f.*, r.first_seen AS rater_first_seen, r.submissions AS rater_submissions,
            (SELECT COUNT(DISTINCT g.rater_hash) FROM feedback g
              WHERE g.ip_hash = f.ip_hash AND g.deck_id = f.deck_id AND g.day = f.day) AS ip_raters_same_deck_day
       FROM feedback f LEFT JOIN raters r ON r.rater_hash = f.rater_hash
      WHERE f.created_at >= ?1 AND f.created_at < ?2 AND f.id > ?3
      ORDER BY f.id LIMIT ?4`,
  ).bind(since.toISOString(), until.toISOString(), Number(afterRaw), limit + 1).all<Row>();

  const hasMore = results.length > limit;
  const page = results.slice(0, limit);
  const parse = (s: string | null) => (s === null ? null : JSON.parse(s));
  const items = page.map((r) => ({
    id: r.id,
    created_at: r.created_at,
    day: r.day,
    deck_id: r.deck_id,
    deck: parse(r.deck_json),
    data_version: r.data_version,
    client_version: r.client_version,
    rater: r.rater_hash,
    ip: r.ip_hash,
    superseded: r.superseded === 1,
    ratings: { power: r.power, salt: r.salt, strategy: r.strategy, vibes: parse(r.vibes_json) },
    context: { won: r.won, pod_size: r.pod_size, experience: r.experience, other_brackets: parse(r.other_brackets_json) },
    claimed: parse(r.claimed_json),
    note: r.note,
    signals: {
      rater_first_seen: r.rater_first_seen,
      rater_total_submissions: r.rater_submissions ?? 0,
      ip_raters_same_deck_day: r.ip_raters_same_deck_day,
    },
  }));
  return json(200, {
    schema: 1,
    generated_at: nowD.toISOString(),
    since: since.toISOString(),
    until: until.toISOString(),
    count: items.length,
    has_more: hasMore,
    next_after_id: hasMore ? items[items.length - 1].id : null,
    items,
  });
}

// ---------- router ----------

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const url = new URL(req.url);
    try {
      if (env.PAUSED === "1" && PAUSABLE.has(url.pathname))
        return fail(503, "paused", {}, { "retry-after": "3600" });
      switch (url.pathname) {
        case "/feedback":
          return req.method === "POST" ? await postFeedback(req, env) : fail(405, "method not allowed", {}, { allow: "POST" });
        case "/spawn":
          return req.method === "POST" ? await postSpawn(req, env) : fail(405, "method not allowed", {}, { allow: "POST" });
        case "/recent":
          return req.method === "POST" ? await postRecent(req, env) : fail(405, "method not allowed", {}, { allow: "POST" });
        case "/export":
          return req.method === "GET" ? await getExport(req, env, url) : fail(405, "method not allowed", {}, { allow: "GET" });
        case "/health":
          return req.method === "GET" ? await getHealth(env, url) : fail(405, "method not allowed", {}, { allow: "GET" });
        default:
          return fail(404, "not found");
      }
    } catch (err) {
      console.error("unhandled", err instanceof Error ? err.message : String(err));
      return fail(500, "internal error");
    }
  },

  // Daily cron: drop rate-limit windows older than two days and spawns older
  // than 180 days. Feedback is never pruned.
  async scheduled(_c: ScheduledController, env: Env): Promise<void> {
    const cutoff = Math.floor(Date.now() / 1000) - 2 * DAY;
    await env.DB.prepare(`DELETE FROM rate_limits WHERE window_start < ?1`).bind(cutoff).run();
    const spawnCutoff = new Date(Date.now() - SPAWN_MAX_AGE_DAYS * DAY * 1000).toISOString();
    await env.DB.prepare(`DELETE FROM spawns WHERE created_at < ?1`).bind(spawnCutoff).run();
  },
} satisfies ExportedHandler<Env>;
