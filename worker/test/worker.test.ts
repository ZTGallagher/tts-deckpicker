import { env } from "cloudflare:test";
import { exports } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker, { type Env } from "../src/index";
import { ipKey, MAX_BODY_BYTES } from "../src/limits";

const TOKEN = env.EXPORT_TOKEN;
let ipCounter = 0;
let steamCounter = 0;
const freshIp = () => `203.0.113.${++ipCounter % 250}`;
const freshSteam = () => `7656119${String(8000000000 + ++steamCounter).padStart(10, "0")}`;

const base = () => ({
  schema: 1,
  client_version: "0.2.0",
  deck_id: "edhrec-avg/ultima-origin-of-oblivion/core",
  data_version: "2026-12-07",
  steam_id: freshSteam(),
  power: "stronger",
  salt: 4,
  strategy: "partly",
  vibes: { chill: false },
  claimed: { bracket: 2, salt: 1, strategies: ["ramp"], vibes: ["chill"] },
  won: "no",
  pod_size: 4,
  experience: "first_time",
  other_brackets: [3, 3, 4],
  note: "Way stronger than a 2. Ugin's Labyrinth + Eldrazi Temple turn 2.",
});

type Over = Partial<Env>;
function call(req: Request, over: Over = {}) {
  // Direct module call so individual tests can tighten limits via env overrides.
  return worker.fetch(req, { ...(env as unknown as Env), ...over });
}
function post(body: unknown, opts: { ip?: string; headers?: Record<string, string>; raw?: string } = {}, over: Over = {}) {
  return call(
    new Request("https://w.test/feedback", {
      method: "POST",
      headers: { "content-type": "application/json", "cf-connecting-ip": opts.ip ?? freshIp(), ...opts.headers },
      body: opts.raw ?? JSON.stringify(body),
    }),
    over,
  );
}
function exportReq(qs = "", token: string | null = TOKEN, over: Over = {}) {
  const headers: Record<string, string> = token === null ? {} : { authorization: `Bearer ${token}` };
  return call(new Request(`https://w.test/export${qs}`, { headers }), over);
}

beforeEach(async () => {
  await env.DB.batch([
    env.DB.prepare("DELETE FROM feedback"),
    env.DB.prepare("DELETE FROM raters"),
    env.DB.prepare("DELETE FROM spawns"),
    env.DB.prepare("DELETE FROM rate_limits"),
  ]);
});

describe("routing", () => {
  it("PAUSED=1 turns the public endpoints off and leaves health and export up", async () => {
    const paused = { ...env, PAUSED: "1" } as unknown as Env;
    const call = (path: string, init?: RequestInit) =>
      worker.fetch(new Request(`https://w.test${path}`, init), paused);
    for (const path of ["/feedback", "/spawn", "/recent"]) {
      const r = await call(path, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
      expect(r.status, path).toBe(503);
      expect(r.headers.get("retry-after")).toBe("3600");
    }
    const h = await call("/health");
    expect(await h.json()).toEqual({ ok: true, paused: true });
    expect((await call("/export")).status).toBe(401);
  });

  it("health with ?db=1 also checks the database", async () => {
    const r = await (exports as unknown as { default: Fetcher }).default.fetch("https://w.test/health?db=1");
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, db: true });
  });

  it("serves health through the real entrypoint", async () => {
    const r = await (exports as unknown as { default: Fetcher }).default.fetch("https://w.test/health");
    expect(r.status).toBe(200);
  });
  it("404s unknown paths and 405s wrong methods", async () => {
    expect((await call(new Request("https://w.test/nope"))).status).toBe(404);
    expect((await call(new Request("https://w.test/feedback"))).status).toBe(405);
    expect((await call(new Request("https://w.test/export", { method: "POST" }))).status).toBe(405);
  });
});

describe("POST /feedback: happy path and storage", () => {
  it("accepts a full valid submission and stores hashes, not raw ids", async () => {
    const b = base();
    const r = await post(b, { ip: "198.51.100.7" });
    expect(r.status).toBe(201);
    const j = await r.json<{ ok: boolean; id: number }>();
    expect(j.ok).toBe(true);
    const row = await env.DB.prepare("SELECT * FROM feedback WHERE id = ?").bind(j.id).first<Record<string, unknown>>();
    expect(row).not.toBeNull();
    const dump = JSON.stringify(row);
    expect(dump).not.toContain("198.51.100.7");
    expect(dump).not.toContain(b.steam_id);
    expect(row!.ip_hash).toMatch(/^[0-9a-f]{32}$/);
    expect(row!.rater_hash).toMatch(/^[0-9a-f]{32}$/);
    expect(row!.ip_hash).not.toBe(row!.rater_hash);
  });

  it("accepts a minimal submission (one rating field)", async () => {
    const r = await post({ schema: 1, client_version: "0.1.0", deck_id: "precon/abc/x", data_version: "v1", steam_id: freshSteam(), salt: 1 });
    expect(r.status).toBe(201);
  });

  it("accepts the vocab from taxonomy.json (tribal types in claimed.strategies)", async () => {
    const b = { ...base(), claimed: { strategies: ["tribal", "elves"], vibes: ["flavorful", "big_dumb"] }, vibes: { flavorful: true, big_dumb: false } };
    const r = await post(b);
    expect(await r.json()).toMatchObject({ ok: true });
  });
});

describe("POST /feedback: strict validation", () => {
  const bad: [string, (b: Record<string, unknown>) => void][] = [
    ["unknown top-level key", (b) => (b.extra = 1)],
    ["wrong schema", (b) => (b.schema = 2)],
    ["missing deck_id", (b) => delete b.deck_id],
    ["deck_id with uppercase", (b) => (b.deck_id = "edhrec-avg/Ultima/core")],
    ["deck_id with traversal", (b) => (b.deck_id = "edhrec-avg/../core")],
    ["deck_id single segment", (b) => (b.deck_id = "ultima")],
    ["deck_id too long", (b) => (b.deck_id = "a/" + "b".repeat(200))],
    ["deck_id SQL-ish", (b) => (b.deck_id = "x/y'; DROP TABLE feedback;--")],
    ["data_version empty", (b) => (b.data_version = "")],
    ["client_version not semver", (b) => (b.client_version = "1.0")],
    ["steam_id numeric", (b) => (b.steam_id = 76561198000000000)],
    ["steam_id wrong prefix", (b) => (b.steam_id = "12345678901234567")],
    ["power out of vocab", (b) => (b.power = "way stronger")],
    ["salt 0", (b) => (b.salt = 0)],
    ["salt 6", (b) => (b.salt = 6)],
    ["salt float", (b) => (b.salt = 2.5)],
    ["salt string", (b) => (b.salt = "3")],
    ["strategy out of vocab", (b) => (b.strategy = "maybe")],
    ["unknown vibe", (b) => (b.vibes = { cozy: true })],
    ["vibe not boolean", (b) => (b.vibes = { chill: "no" })],
    ["vibe not claimed", (b) => (b.vibes = { spicy: true })],
    ["claimed unknown strategy", (b) => (b.claimed = { strategies: ["yolo"] })],
    ["claimed bracket 6", (b) => (b.claimed = { bracket: 6 })],
    ["claimed unknown key", (b) => (b.claimed = { colors: "U" })],
    ["won out of vocab", (b) => (b.won = "kinda")],
    ["pod_size 1", (b) => (b.pod_size = 1)],
    ["pod_size 99", (b) => (b.pod_size = 99)],
    ["experience out of vocab", (b) => (b.experience = "veteran")],
    ["other_brackets too many", (b) => (b.other_brackets = [1, 2, 3, 4, 5, 1, 2, 3])],
    ["other_brackets bad value", (b) => (b.other_brackets = [7])],
    ["note too long", (b) => (b.note = "x".repeat(281))],
    ["note with control chars", (b) => (b.note = "hi\u0007there")],
    ["note with bidi override", (b) => (b.note = "abc‮def")],
    ["note not string", (b) => (b.note = ["a"])],
  ];
  for (const [name, mutate] of bad) {
    it(`rejects ${name}`, async () => {
      const b = base() as Record<string, unknown>;
      mutate(b);
      const r = await post(b);
      expect(r.status).toBe(400);
      const j = await r.json<{ ok: boolean; details: string[] }>();
      expect(j.ok).toBe(false);
      expect(j.details.length).toBeGreaterThan(0);
    });
  }

  it("rejects a submission with no rating at all", async () => {
    const { power, salt, strategy, vibes, note, ...rest } = base();
    expect((await post(rest)).status).toBe(400);
  });

  it("treats [] (TTS-encoded empty Lua table) as absent for vibes/claimed", async () => {
    expect((await post({ ...base(), vibes: [], claimed: [] })).status).toBe(201);
    expect((await post({ ...base(), vibes: ["chill"] })).status).toBe(400);
  });

  it("accepts a 280-character note (code points, not UTF-16 units)", async () => {
    expect((await post({ ...base(), note: "🙂".repeat(280) })).status).toBe(201);
  });

  it("rejects non-object JSON, bad JSON and bad UTF-8", async () => {
    expect((await post(null, { raw: "[1,2]" })).status).toBe(400);
    expect((await post(null, { raw: "{not json" })).status).toBe(400);
    const r = await call(new Request("https://w.test/feedback", {
      method: "POST", headers: { "content-type": "application/json" }, body: new Uint8Array([0x7b, 0xff, 0x7d]),
    }));
    expect(r.status).toBe(400);
  });

  it("requires application/json", async () => {
    expect((await post(base(), { headers: { "content-type": "text/plain" } })).status).toBe(415);
  });

  it("rejects oversized bodies (declared and streamed)", async () => {
    const big = JSON.stringify({ ...base(), note: "x".repeat(MAX_BODY_BYTES) });
    expect((await post(null, { raw: big })).status).toBe(413);
    // No content-length: a stream that keeps going must be cut off.
    const stream = new ReadableStream({
      start(c) { for (let i = 0; i < 10; i++) c.enqueue(new TextEncoder().encode("x".repeat(1024))); c.close(); },
    });
    const r = await call(new Request("https://w.test/feedback", {
      method: "POST", headers: { "content-type": "application/json" }, body: stream, duplex: "half",
    } as RequestInit));
    expect(r.status).toBe(413);
  });

  it("returns 426 for clients below MIN_CLIENT_VERSION", async () => {
    const r = await post({ ...base(), client_version: "0.0.9" }, {}, { MIN_CLIENT_VERSION: "0.1.0" });
    expect(r.status).toBe(426);
  });

  it("fails closed when HASH_SALT is missing", async () => {
    expect((await post(base(), {}, { HASH_SALT: "" })).status).toBe(503);
  });
});

describe("POST /feedback: dedupe", () => {
  it("treats an exact repeat as idempotent and stores one row", async () => {
    const b = base();
    const first = await post(b);
    const second = await post(b);
    expect(first.status).toBe(201);
    expect(second.status).toBe(200);
    expect(await second.json()).toMatchObject({ duplicate: true });
    const n = await env.DB.prepare("SELECT COUNT(*) AS n FROM feedback").first<number>("n");
    expect(n).toBe(1);
  });

  it("keeps revisions append-only, marks older ones superseded, caps revisions per day", async () => {
    const b = base();
    expect((await post({ ...b, salt: 1 })).status).toBe(201);
    expect((await post({ ...b, salt: 2 })).status).toBe(201);
    expect((await post({ ...b, salt: 3 })).status).toBe(201);
    const capped = await post({ ...b, salt: 4 });
    expect(capped.status).toBe(429);
    const rows = await env.DB.prepare("SELECT salt, superseded FROM feedback ORDER BY id").all();
    expect(rows.results).toEqual([
      { salt: 1, superseded: 1 },
      { salt: 2, superseded: 1 },
      { salt: 3, superseded: 0 },
    ]);
  });

  it("the same rater may rate different decks", async () => {
    const b = base();
    expect((await post(b)).status).toBe(201);
    expect((await post({ ...b, deck_id: "edhrec-avg/karn-legacy-reforged/upgraded" })).status).toBe(201);
  });

  it("limits distinct Steam IDs per network per deck per day", async () => {
    const ip = "192.0.2.50";
    for (let i = 0; i < 3; i++) expect((await post(base(), { ip }, { MAX_RATERS_PER_IP_DECK_DAY: "3" })).status).toBe(201);
    const r = await post(base(), { ip }, { MAX_RATERS_PER_IP_DECK_DAY: "3" });
    expect(r.status).toBe(429);
    expect(await r.json()).toMatchObject({ scope: "ip_deck" });
  });
});

describe("POST /feedback: rate limits", () => {
  it("limits per IP, counting invalid attempts too", async () => {
    const ip = "192.0.2.77";
    const over = { RL_IP_PER_HOUR: "3" };
    expect((await post({ junk: true }, { ip }, over)).status).toBe(400);
    expect((await post(base(), { ip }, over)).status).toBe(201);
    expect((await post(base(), { ip }, over)).status).toBe(201);
    const r = await post(base(), { ip }, over);
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
    expect(await r.json()).toMatchObject({ scope: "ip" });
    expect((await post(base(), { ip: "192.0.2.78" }, over)).status).toBe(201);
  });

  it("treats all addresses in one IPv6 /64 as one source", async () => {
    const over = { RL_IP_PER_HOUR: "2" };
    expect((await post(base(), { ip: "2001:db8:1:2::1" }, over)).status).toBe(201);
    expect((await post(base(), { ip: "2001:db8:1:2:aaaa::9" }, over)).status).toBe(201);
    expect((await post(base(), { ip: "2001:0db8:0001:0002:ffff:ffff:ffff:ffff" }, over)).status).toBe(429);
  });

  it("limits per rater (Steam ID) across IPs", async () => {
    const steam = freshSteam();
    const over = { RL_RATER_PER_HOUR: "2" };
    const deck = (n: number) => `edhrec-avg/deck-${n}/core`;
    expect((await post({ ...base(), steam_id: steam, deck_id: deck(1) }, {}, over)).status).toBe(201);
    expect((await post({ ...base(), steam_id: steam, deck_id: deck(2) }, {}, over)).status).toBe(201);
    const r = await post({ ...base(), steam_id: steam, deck_id: deck(3) }, {}, over);
    expect(r.status).toBe(429);
    expect(await r.json()).toMatchObject({ scope: "rater" });
  });

  it("enforces a global daily cap", async () => {
    const over = { RL_GLOBAL_PER_DAY: "2" };
    await post(base(), {}, over);
    await post(base(), {}, over);
    const r = await post(base(), {}, over);
    expect(r.status).toBe(429);
    expect(await r.json()).toMatchObject({ scope: "global" });
  });

  it("scheduled handler prunes old rate-limit windows only", async () => {
    await env.DB.batch([
      env.DB.prepare("INSERT INTO rate_limits VALUES ('old', 1000, 5)"),
      env.DB.prepare("INSERT INTO rate_limits VALUES ('new', ?, 5)").bind(Math.floor(Date.now() / 1000)),
    ]);
    await post(base());
    await worker.scheduled!({} as ScheduledController, env as unknown as Env);
    const keys = (await env.DB.prepare("SELECT key FROM rate_limits").all<{ key: string }>()).results.map((r) => r.key);
    expect(keys).not.toContain("old");
    expect(keys).toContain("new");
    expect(await env.DB.prepare("SELECT COUNT(*) AS n FROM feedback").first("n")).toBe(1);
  });
});

describe("GET /export", () => {
  it("requires the bearer token", async () => {
    expect((await exportReq("", null)).status).toBe(401);
    expect((await exportReq("", "wrong-token-wrong-token-wrong-token-xx")).status).toBe(401);
    expect((await call(new Request("https://w.test/export", { headers: { authorization: `Basic ${TOKEN}` } }))).status).toBe(401);
  });

  it("fails closed when EXPORT_TOKEN is unset or weak", async () => {
    expect((await exportReq("", "", { EXPORT_TOKEN: "" })).status).toBe(401);
    expect((await exportReq("", "short", { EXPORT_TOKEN: "short" })).status).toBe(401);
  });

  it("exports the documented shape", async () => {
    const b = base();
    const ip = "198.51.100.200";
    await post({ ...b, salt: 2 }, { ip });
    await post({ ...b, salt: 5 }, { ip });
    await post({ ...base(), note: undefined, vibes: undefined }, { ip });
    const r = await exportReq();
    expect(r.status).toBe(200);
    const j = await r.json<any>();
    expect(j).toMatchObject({ schema: 1, count: 3, has_more: false, next_after_id: null });
    expect(typeof j.generated_at).toBe("string");
    const [first, second, third] = j.items;
    expect(first.superseded).toBe(true);
    expect(second.superseded).toBe(false);
    expect(second).toMatchObject({
      deck_id: b.deck_id,
      data_version: "2026-12-07",
      client_version: "0.2.0",
      ratings: { power: "stronger", salt: 5, strategy: "partly", vibes: { chill: false } },
      context: { won: "no", pod_size: 4, experience: "first_time", other_brackets: [3, 3, 4] },
      claimed: { bracket: 2, salt: 1, strategies: ["ramp"], vibes: ["chill"] },
      note: b.note,
      signals: { rater_total_submissions: 2, ip_raters_same_deck_day: 2 },
    });
    expect(second.rater).toBe(first.rater);
    expect(third.rater).not.toBe(first.rater);
    expect(third.ip).toBe(first.ip);
    expect(third.note).toBeNull();
    expect(third.ratings.vibes).toBeNull();
    expect(JSON.stringify(j)).not.toContain(b.steam_id);
    expect(JSON.stringify(j)).not.toContain(ip);
  });

  it("paginates with after_id and validates params", async () => {
    for (let i = 0; i < 5; i++) await post(base());
    const p1 = await (await exportReq("?limit=2")).json<any>();
    expect(p1.count).toBe(2);
    expect(p1.has_more).toBe(true);
    const p2 = await (await exportReq(`?limit=2&after_id=${p1.next_after_id}`)).json<any>();
    const p3 = await (await exportReq(`?limit=2&after_id=${p2.next_after_id}`)).json<any>();
    expect(p3.count).toBe(1);
    expect(p3.has_more).toBe(false);
    const ids = [...p1.items, ...p2.items, ...p3.items].map((x: any) => x.id);
    expect(new Set(ids).size).toBe(5);

    expect((await exportReq("?since=yesterday")).status).toBe(400);
    expect((await exportReq("?since=2026-12-08&until=2026-12-01")).status).toBe(400);
    expect((await exportReq("?limit=-1")).status).toBe(400);
    expect((await exportReq("?foo=1")).status).toBe(400);
    const empty = await (await exportReq("?since=2020-01-01&until=2020-01-02")).json<any>();
    expect(empty.count).toBe(0);
  });
});

function postTo(path: string, body: unknown, opts: { ip?: string } = {}, over: Over = {}) {
  return call(
    new Request(`https://w.test${path}`, {
      method: "POST",
      headers: { "content-type": "application/json", "cf-connecting-ip": opts.ip ?? freshIp() },
      body: JSON.stringify(body),
    }),
    over,
  );
}
const spawnBody = (steam_id: string, id = "avg/teysa-karlov/b2", extra: Record<string, unknown> = {}) => ({
  schema: 1,
  client_version: "0.2.0",
  steam_id,
  deck: { id, name: "Teysa Karlov (Bracket 2)", commanders: ["Teysa Karlov"], bracket: 2, colors: "WB", ...extra },
});
const recentBody = (steam_id: string, extra: Record<string, unknown> = {}) => ({ schema: 1, client_version: "0.2.0", steam_id, ...extra });

describe("POST /spawn and /recent", () => {
  it("stores spawns and lists them newest first, one per deck", async () => {
    const steam = freshSteam();
    const ids = ["avg/a-one/b2", "avg/aang-at-the-crossroads/t:clones", "avg/c-three/b3"];
    for (const id of ids) {
      const r = await postTo("/spawn", spawnBody(steam, id));
      expect(r.status).toBe(201);
      expect(await r.json()).toEqual({ ok: true });
      await new Promise((res) => setTimeout(res, 5));
    }
    await postTo("/spawn", spawnBody(steam, ids[0], { name: "A One again", bracket: undefined, colors: "" }));
    const r = await postTo("/recent", recentBody(steam));
    expect(r.status).toBe(200);
    const j = await r.json<any>();
    expect(j.ok).toBe(true);
    expect(j.recent.map((x: any) => x.deck_id)).toEqual([ids[0], ids[2], ids[1]]);
    expect(j.recent[0]).toMatchObject({ name: "A One again", commanders: ["Teysa Karlov"], colors: "" });
    expect("bracket" in j.recent[0]).toBe(false);
    expect(j.recent[1]).toMatchObject({ bracket: 2, colors: "WB" });
    expect(j.recent[0].spawned_at).toMatch(/^\d{4}-\d\d-\d\dT.*Z$/);
    const lim = await (await postTo("/recent", recentBody(steam, { limit: 2 }))).json<any>();
    expect(lim.recent).toHaveLength(2);
  });

  it("returns an empty list for an unknown player", async () => {
    const r = await postTo("/recent", recentBody(freshSteam()));
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, recent: [] });
  });

  it("keeps at most 50 spawn rows per rater and leaves others alone", async () => {
    const steam = freshSteam(), other = freshSteam();
    await postTo("/spawn", spawnBody(other));
    for (let i = 0; i < 53; i++) expect((await postTo("/spawn", spawnBody(steam, `avg/deck-${i}/b2`))).status).toBe(201);
    const mine = await env.DB.prepare("SELECT COUNT(*) AS n FROM spawns WHERE rater_hash != (SELECT rater_hash FROM spawns WHERE deck_id = 'avg/teysa-karlov/b2')").first<{ n: number }>();
    expect(mine!.n).toBe(50);
    const total = await env.DB.prepare("SELECT COUNT(*) AS n FROM spawns").first<{ n: number }>();
    expect(total!.n).toBe(51);
    const j = await (await postTo("/recent", recentBody(steam, { limit: 50 }))).json<any>();
    expect(j.recent).toHaveLength(50);
    expect(j.recent[0].deck_id).toBe("avg/deck-52/b2");
    expect(j.recent[49].deck_id).toBe("avg/deck-3/b2");
  });

  it("never stores the raw steam id or ip", async () => {
    const steam = freshSteam();
    await postTo("/spawn", spawnBody(steam), { ip: "198.51.100.9" });
    const { results } = await env.DB.prepare("SELECT * FROM spawns").all();
    const dump = JSON.stringify(results);
    expect(dump).not.toContain(steam);
    expect(dump).not.toContain("198.51.100.9");
    expect(results[0].rater_hash).toMatch(/^[0-9a-f]{32}$/);
    const rl = JSON.stringify((await env.DB.prepare("SELECT key FROM rate_limits").all()).results);
    expect(rl).not.toContain(steam);
    expect(rl).not.toContain("198.51.100.9");
  });

  const badSpawn: [string, (b: any) => void][] = [
    ["unknown top-level key", (b) => (b.extra = 1)],
    ["wrong schema", (b) => (b.schema = 2)],
    ["bad steam id", (b) => (b.steam_id = "123")],
    ["missing deck", (b) => delete b.deck],
    ["deck unknown key", (b) => (b.deck.foo = 1)],
    ["deck id uppercase", (b) => (b.deck.id = "Avg/x")],
    ["deck id single segment", (b) => (b.deck.id = "x")],
    ["empty name", (b) => (b.deck.name = "")],
    ["name too long", (b) => (b.deck.name = "x".repeat(121))],
    ["no commanders", (b) => (b.deck.commanders = [])],
    ["three commanders", (b) => (b.deck.commanders = ["a", "b", "c"])],
    ["commander too long", (b) => (b.deck.commanders = ["x".repeat(101)])],
    ["commander not string", (b) => (b.deck.commanders = [1])],
    ["bracket 6", (b) => (b.deck.bracket = 6)],
    ["bracket float", (b) => (b.deck.bracket = 2.5)],
    ["colors wrong order", (b) => (b.deck.colors = "UW")],
    ["colors duplicate", (b) => (b.deck.colors = "WW")],
    ["colors lowercase", (b) => (b.deck.colors = "w")],
    ["colors missing", (b) => delete b.deck.colors],
  ];
  for (const [name, mutate] of badSpawn) {
    it(`rejects spawn with ${name}`, async () => {
      const b = spawnBody(freshSteam());
      mutate(b);
      const r = await postTo("/spawn", b);
      expect(r.status).toBe(400);
      expect(await r.json()).toMatchObject({ ok: false, error: "invalid spawn" });
    });
  }

  it("accepts empty colors and no bracket, and rejects non-JSON content types", async () => {
    const b = spawnBody(freshSteam(), "avg/x-y/b1", { colors: "", bracket: undefined });
    expect((await postTo("/spawn", b)).status).toBe(201);
    const r = await call(new Request("https://w.test/spawn", { method: "POST", headers: { "content-type": "text/plain" }, body: "{}" }));
    expect(r.status).toBe(415);
    expect((await call(new Request("https://w.test/spawn"))).status).toBe(405);
    expect((await call(new Request("https://w.test/recent"))).status).toBe(405);
  });

  it("validates /recent bodies", async () => {
    const s = freshSteam();
    for (const b of [recentBody(s, { limit: 0 }), recentBody(s, { limit: 51 }), recentBody(s, { limit: 1.5 }), recentBody(s, { x: 1 }), recentBody("nope")])
      expect((await postTo("/recent", b)).status).toBe(400);
  });

  it("rate limits spawns per rater and per IP with the 429 shape", async () => {
    const steam = freshSteam();
    const over = { RL_SPAWN_RATER_PER_HOUR: "2" };
    expect((await postTo("/spawn", spawnBody(steam), {}, over)).status).toBe(201);
    expect((await postTo("/spawn", spawnBody(steam), {}, over)).status).toBe(201);
    const r = await postTo("/spawn", spawnBody(steam), {}, over);
    expect(r.status).toBe(429);
    expect(r.headers.get("retry-after")).toMatch(/^\d+$/);
    expect(await r.json()).toMatchObject({ ok: false, error: "rate limited", scope: "spawn_rater" });

    const ip = "192.0.2.77";
    const over2 = { RL_SPAWN_IP_PER_HOUR: "1" };
    expect((await postTo("/spawn", spawnBody(freshSteam()), { ip }, over2)).status).toBe(201);
    const r2 = await postTo("/spawn", spawnBody(freshSteam()), { ip }, over2);
    expect(r2.status).toBe(429);
    expect(await r2.json()).toMatchObject({ scope: "spawn_ip" });
  });

  it("rate limits /recent per IP", async () => {
    const ip = "192.0.2.78", over = { RL_RECENT_IP_PER_HOUR: "1" };
    expect((await postTo("/recent", recentBody(freshSteam()), { ip }, over)).status).toBe(200);
    const r = await postTo("/recent", recentBody(freshSteam()), { ip }, over);
    expect(r.status).toBe(429);
    expect(await r.json()).toMatchObject({ scope: "recent_ip" });
  });

  it("scheduled handler prunes spawns older than 180 days", async () => {
    const old = new Date(Date.now() - 181 * 86400_000).toISOString();
    await env.DB.prepare("INSERT INTO spawns (rater_hash, created_at, deck_id, deck_json) VALUES ('h', ?1, 'a/b', '{}'), ('h', ?2, 'c/d', '{}')")
      .bind(old, new Date().toISOString()).run();
    await worker.scheduled({} as ScheduledController, env as unknown as Env);
    const { results } = await env.DB.prepare("SELECT deck_id FROM spawns").all();
    expect(results.map((r) => r.deck_id)).toEqual(["c/d"]);
  });
});

describe("deckless feedback", () => {
  const deckless = () => {
    const b = base() as Record<string, unknown>;
    delete b.deck_id;
    b.deck = { commanders: ["Zimone, Mystery Unraveler", "Kinnan, Bonder Prodigy"], bracket: 3, colors: "UG" };
    return b;
  };

  it("stores commander: id and deck_json, and exports them", async () => {
    const r = await post(deckless());
    expect(r.status).toBe(201);
    const { id } = await r.json<{ id: number }>();
    const row = await env.DB.prepare("SELECT deck_id, deck_json FROM feedback WHERE id = ?").bind(id).first<any>();
    expect(row.deck_id).toBe("commander:Kinnan, Bonder Prodigy + Zimone, Mystery Unraveler");
    expect(JSON.parse(row.deck_json)).toEqual({ commanders: ["Zimone, Mystery Unraveler", "Kinnan, Bonder Prodigy"], bracket: 3, colors: "UG" });
    const ex = await (await exportReq()).json<any>();
    expect(ex.items[0].deck_id).toBe(row.deck_id);
    expect(ex.items[0].deck).toEqual(JSON.parse(row.deck_json));
  });

  it("exports deck: null for ordinary feedback and dedupes deckless on the stored id", async () => {
    await post(base());
    expect((await (await exportReq()).json<any>()).items[0].deck).toBeNull();
    const b = deckless(), steam = b.steam_id as string;
    expect((await post(b)).status).toBe(201);
    const again = await post({ ...deckless(), steam_id: steam, deck: { commanders: ["Kinnan, Bonder Prodigy", "Zimone, Mystery Unraveler"] }, salt: 4 });
    // same stored deck_id (order-insensitive); a changed rating becomes a revision
    expect(await again.json()).toMatchObject({ ok: true, updated: true });
  });

  it("accepts minimal deck and rejects both/neither/bad deck objects", async () => {
    const min = deckless() as any;
    min.deck = { commanders: ["Atraxa"] };
    expect((await post(min)).status).toBe(201);
    const both = { ...deckless(), deck_id: "precon/abc/x" };
    const neither = deckless(); delete neither.deck;
    expect((await post(both)).status).toBe(400);
    expect((await post(neither)).status).toBe(400);
    const bads: unknown[] = [
      {}, { commanders: [] }, { commanders: ["a", "b", "c"] }, { commanders: ["x".repeat(101)] },
      { commanders: ["a"], bracket: 9 }, { commanders: ["a"], colors: "GW" }, { commanders: ["a"], foo: 1 }, "Atraxa",
    ];
    for (const deck of bads) expect((await post({ ...deckless(), deck })).status).toBe(400);
  });

  it("allows ':' in later deck_id segments but cannot forge a commander: id", async () => {
    expect((await post({ ...base(), deck_id: "avg/aang-at-the-crossroads/t:clones" })).status).toBe(201);
    expect((await post({ ...base(), deck_id: "commander:atraxa/x" })).status).toBe(400);
  });
});

describe("ipKey", () => {
  it("normalizes IPv6 to /64 and leaves IPv4 alone", () => {
    expect(ipKey("203.0.113.9")).toBe("203.0.113.9");
    expect(ipKey("2001:db8:1:2::1")).toBe("2001:db8:1:2::/64");
    expect(ipKey("2001:0db8:0001:0002:ffff::")).toBe("2001:db8:1:2::/64");
    expect(ipKey("::1")).toBe("0:0:0:0::/64");
  });
});
