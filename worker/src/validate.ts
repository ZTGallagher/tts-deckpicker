// Strict validation of POST /feedback bodies. Anything not explicitly allowed
// is rejected: unknown keys, wrong types, out-of-vocab values, oversized text.
import { VOCAB } from "./vocab.generated";

export const SCHEMA_VERSION = 1;
export const NOTE_MAX_CHARS = 280;
export const DECK_ID_MAX = 160;

// Deck ids look like "edhrec-avg/<commander-slug>/<bracket-slug>": 2 to 4
// lowercase slug segments separated by "/" (later segments may contain ":",
// e.g. "avg/aang/t:clones"; the first may not, so a client can never forge a
// "commander:..." deckless id). Format only: the Worker does not
// know the deck list, so the review job drops ids missing from decks.json.
const DECK_ID_RE = /^[a-z0-9][a-z0-9-]{0,39}(?:\/[a-z0-9][a-z0-9_.:-]{0,79}){1,3}$/;
const DATA_VERSION_RE = /^[A-Za-z0-9][A-Za-z0-9._:+-]{0,39}$/;
const SEMVER_RE = /^(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})$/;
// SteamID64 for individual accounts: 17 digits, 7656119xxxxxxxxxx.
const STEAM_ID_RE = /^7656119\d{10}$/;
// C0/C1 control characters other than \n, plus bidi overrides and zero-width
// joiners commonly used to disguise text.
const BAD_CHARS_RE = /[\u0000-\u0009\u000B-\u001F\u007F-\u009F​-‏‪-‮⁦-⁩﻿]/;

const POWER = ["weaker", "about_right", "stronger"] as const;
const STRATEGY = ["yes", "partly", "no"] as const;
const WON = ["yes", "no", "skip"] as const;
const EXPERIENCE = ["first_time", "played_before"] as const;

const TOP_KEYS = new Set([
  "schema", "client_version", "deck_id", "deck", "data_version", "steam_id",
  "power", "salt", "strategy", "vibes", "claimed",
  "won", "pod_size", "experience", "other_brackets", "note",
]);
const CLAIMED_KEYS = new Set(["bracket", "salt", "strategies", "vibes"]);

const VIBES = new Set<string>(VOCAB.vibes);
const STRATEGIES = new Set<string>([...VOCAB.strategies, ...VOCAB.tribal_types]);
const BRACKETS = new Set<number>(VOCAB.brackets);
const SALT_LEVELS = new Set<number>(VOCAB.salt_levels);

export interface Claimed {
  bracket?: number;
  salt?: number;
  strategies?: string[];
  vibes?: string[];
}

export interface DecklessDeck {
  commanders: string[];
  bracket?: number;
  colors?: string;
}

export interface Feedback {
  client_version: string;
  deck_id: string;
  deck: DecklessDeck | null;
  data_version: string;
  steam_id: string;
  power: (typeof POWER)[number] | null;
  salt: number | null;
  strategy: (typeof STRATEGY)[number] | null;
  vibes: Record<string, boolean> | null;
  claimed: Claimed | null;
  won: (typeof WON)[number] | null;
  pod_size: number | null;
  experience: (typeof EXPERIENCE)[number] | null;
  other_brackets: number[] | null;
  note: string | null;
}

export type ValidationResult =
  | { ok: true; value: Feedback }
  | { ok: false; errors: string[] };

const isObj = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const isInt = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v);

export function compareSemver(a: string, b: string): number {
  const pa = a.split(".").map(Number);
  const pb = b.split(".").map(Number);
  for (let i = 0; i < 3; i++) if (pa[i] !== pb[i]) return pa[i] - pb[i];
  return 0;
}

// TTS's JSON.encode turns an empty Lua table into [], so treat [] as "absent"
// for the object-valued fields.
const emptyToNull = (v: unknown) => (Array.isArray(v) && v.length === 0 ? null : v);

const COLORS_RE = /^W?U?B?R?G?$/;
const CMD_MAX = 100;

/** 1-2 non-empty commander names, each <=100 chars, no control characters. */
function commandersField(v: unknown, name: string, errors: string[]): string[] | null {
  if (!Array.isArray(v) || v.length < 1 || v.length > 2 || !v.every((x) => typeof x === "string")) {
    errors.push(`${name} must be a list of 1-2 strings`);
    return null;
  }
  const out = (v as string[]).map((x) => x.normalize("NFC").trim());
  if (out.some((x) => x.length === 0 || [...x].length > CMD_MAX || BAD_CHARS_RE.test(x) || x.includes("\n"))) {
    errors.push(`${name} entries must be 1-${CMD_MAX} characters without control characters`);
    return null;
  }
  return out;
}

function clientAndSteam(body: Record<string, unknown>, minClientVersion: string, errors: string[]): void {
  if (body.schema !== SCHEMA_VERSION) errors.push(`schema must be ${SCHEMA_VERSION}`);
  const cv = body.client_version;
  if (typeof cv !== "string" || !SEMVER_RE.test(cv)) errors.push("client_version must be semver x.y.z");
  else if (SEMVER_RE.test(minClientVersion) && compareSemver(cv, minClientVersion) < 0)
    errors.push(`client_version below minimum ${minClientVersion}`);
  if (typeof body.steam_id !== "string" || !STEAM_ID_RE.test(body.steam_id))
    errors.push("steam_id must be a 17-digit SteamID64 string");
}

export interface SpawnDeck {
  id: string;
  name: string;
  commanders: string[];
  bracket?: number;
  colors: string;
}
export interface Spawn { steam_id: string; deck: SpawnDeck }

export function validateSpawn(body: unknown, minClientVersion: string): { ok: true; value: Spawn } | { ok: false; errors: string[] } {
  const errors: string[] = [];
  if (!isObj(body)) return { ok: false, errors: ["body must be a JSON object"] };
  for (const k of Object.keys(body)) if (!["schema", "client_version", "steam_id", "deck"].includes(k)) errors.push(`unknown field: ${k.slice(0, 40)}`);
  clientAndSteam(body, minClientVersion, errors);
  let deck: SpawnDeck | null = null;
  const d = body.deck;
  if (!isObj(d)) errors.push("deck must be an object");
  else {
    for (const k of Object.keys(d)) if (!["id", "name", "commanders", "bracket", "colors"].includes(k)) errors.push(`unknown field: deck.${k.slice(0, 40)}`);
    if (typeof d.id !== "string" || d.id.length > DECK_ID_MAX || !DECK_ID_RE.test(d.id)) errors.push("deck.id has an invalid format");
    const name = typeof d.name === "string" ? d.name.normalize("NFC").trim() : "";
    if (typeof d.name !== "string" || name.length === 0 || [...name].length > 120 || BAD_CHARS_RE.test(name) || name.includes("\n"))
      errors.push("deck.name must be 1-120 characters without control characters");
    const commanders = commandersField(d.commanders, "deck.commanders", errors);
    let bracket: number | undefined;
    if (d.bracket !== undefined && d.bracket !== null) {
      if (!isInt(d.bracket) || !BRACKETS.has(d.bracket)) errors.push("deck.bracket must be 1-5");
      else bracket = d.bracket;
    }
    if (typeof d.colors !== "string" || !COLORS_RE.test(d.colors)) errors.push("deck.colors must be distinct letters of WUBRG in that order (may be empty)");
    if (errors.length === 0 && commanders)
      deck = { id: d.id as string, name, commanders, ...(bracket === undefined ? {} : { bracket }), colors: d.colors as string };
  }
  if (errors.length > 0 || !deck) return { ok: false, errors: errors.slice(0, 20) };
  return { ok: true, value: { steam_id: body.steam_id as string, deck } };
}

export interface Recent { steam_id: string; limit: number }

export function validateRecent(body: unknown, minClientVersion: string): { ok: true; value: Recent } | { ok: false; errors: string[] } {
  const errors: string[] = [];
  if (!isObj(body)) return { ok: false, errors: ["body must be a JSON object"] };
  for (const k of Object.keys(body)) if (!["schema", "client_version", "steam_id", "limit"].includes(k)) errors.push(`unknown field: ${k.slice(0, 40)}`);
  clientAndSteam(body, minClientVersion, errors);
  let limit = 20;
  if (body.limit !== undefined && body.limit !== null) {
    if (!isInt(body.limit) || body.limit < 1 || body.limit > 50) errors.push("limit must be an integer 1-50");
    else limit = body.limit;
  }
  if (errors.length > 0) return { ok: false, errors: errors.slice(0, 20) };
  return { ok: true, value: { steam_id: body.steam_id as string, limit } };
}

export function validateFeedback(body: unknown, minClientVersion: string): ValidationResult {
  const errors: string[] = [];
  if (!isObj(body)) return { ok: false, errors: ["body must be a JSON object"] };
  body = { ...body, vibes: emptyToNull(body.vibes), claimed: emptyToNull(body.claimed) };
  if (!isObj(body)) return { ok: false, errors: ["body must be a JSON object"] };

  for (const k of Object.keys(body)) if (!TOP_KEYS.has(k)) errors.push(`unknown field: ${k.slice(0, 40)}`);

  if (body.schema !== SCHEMA_VERSION) errors.push(`schema must be ${SCHEMA_VERSION}`);

  const cv = body.client_version;
  if (typeof cv !== "string" || !SEMVER_RE.test(cv)) errors.push("client_version must be semver x.y.z");
  else if (SEMVER_RE.test(minClientVersion) && compareSemver(cv, minClientVersion) < 0)
    errors.push(`client_version below minimum ${minClientVersion}`);

  // Exactly one of deck_id (known deck) / deck (tablet couldn't identify it).
  let deck: DecklessDeck | null = null;
  let deck_id: string | null = null;
  const hasId = body.deck_id !== undefined && body.deck_id !== null;
  const hasDeck = body.deck !== undefined && body.deck !== null;
  if (hasId === hasDeck) errors.push("send exactly one of deck_id or deck");
  else if (hasId) {
    if (typeof body.deck_id !== "string" || body.deck_id.length > DECK_ID_MAX || !DECK_ID_RE.test(body.deck_id))
      errors.push("deck_id has an invalid format");
    else deck_id = body.deck_id;
  } else {
    const d = body.deck;
    if (!isObj(d)) errors.push("deck must be an object");
    else {
      for (const k of Object.keys(d)) if (!["commanders", "bracket", "colors"].includes(k)) errors.push(`unknown field: deck.${k.slice(0, 40)}`);
      const cmd = commandersField(d.commanders, "deck.commanders", errors);
      const out: Partial<DecklessDeck> = {};
      if (d.bracket !== undefined && d.bracket !== null) {
        if (!isInt(d.bracket) || !BRACKETS.has(d.bracket)) errors.push("deck.bracket must be 1-5");
        else out.bracket = d.bracket;
      }
      if (d.colors !== undefined && d.colors !== null) {
        if (typeof d.colors !== "string" || !COLORS_RE.test(d.colors)) errors.push("deck.colors must be distinct letters of WUBRG in that order");
        else out.colors = d.colors;
      }
      if (cmd) deck = { commanders: cmd, ...out };
    }
  }
  if (typeof body.data_version !== "string" || !DATA_VERSION_RE.test(body.data_version))
    errors.push("data_version has an invalid format");
  if (typeof body.steam_id !== "string" || !STEAM_ID_RE.test(body.steam_id))
    errors.push("steam_id must be a 17-digit SteamID64 string");

  const enumField = <T extends string>(name: string, allowed: readonly T[]): T | null => {
    const v = body[name];
    if (v === undefined || v === null) return null;
    if (typeof v !== "string" || !(allowed as readonly string[]).includes(v)) {
      errors.push(`${name} must be one of ${allowed.join(", ")}`);
      return null;
    }
    return v as T;
  };
  const intField = (name: string, ok: (n: number) => boolean, desc: string): number | null => {
    const v = body[name];
    if (v === undefined || v === null) return null;
    if (!isInt(v) || !ok(v)) {
      errors.push(`${name} must be ${desc}`);
      return null;
    }
    return v;
  };

  const power = enumField("power", POWER);
  const strategy = enumField("strategy", STRATEGY);
  const won = enumField("won", WON);
  const experience = enumField("experience", EXPERIENCE);
  const salt = intField("salt", (n) => SALT_LEVELS.has(n), "an integer 1-5");
  const pod_size = intField("pod_size", (n) => n >= 2 && n <= 8, "an integer 2-8");

  // claimed: what the tablet displayed when the player rated.
  let claimed: Claimed | null = null;
  if (body.claimed !== undefined && body.claimed !== null) {
    const c = body.claimed;
    if (!isObj(c)) errors.push("claimed must be an object");
    else {
      claimed = {};
      for (const k of Object.keys(c)) if (!CLAIMED_KEYS.has(k)) errors.push(`unknown field: claimed.${k.slice(0, 40)}`);
      if (c.bracket !== undefined) {
        if (!isInt(c.bracket) || !BRACKETS.has(c.bracket)) errors.push("claimed.bracket must be 1-5");
        else claimed.bracket = c.bracket;
      }
      if (c.salt !== undefined) {
        if (!isInt(c.salt) || !SALT_LEVELS.has(c.salt)) errors.push("claimed.salt must be 1-5");
        else claimed.salt = c.salt;
      }
      const strList = (key: "strategies" | "vibes", allowed: Set<string>, max: number) => {
        const v = c[key];
        if (v === undefined) return;
        if (!Array.isArray(v) || v.length > max || !v.every((x) => typeof x === "string" && allowed.has(x)) || new Set(v).size !== v.length)
          errors.push(`claimed.${key} must be a list of up to ${max} distinct known ${key}`);
        else claimed![key] = v as string[];
      };
      strList("strategies", STRATEGIES, 6);
      strList("vibes", VIBES, VIBES.size);
    }
  }

  // vibes: { vibe: true (accurate) | false (inaccurate) }
  let vibes: Record<string, boolean> | null = null;
  if (body.vibes !== undefined && body.vibes !== null) {
    const v = body.vibes;
    if (!isObj(v)) errors.push("vibes must be an object of vibe -> boolean");
    else {
      const entries = Object.entries(v);
      if (entries.length > VIBES.size) errors.push("vibes has too many entries");
      for (const [k, b] of entries) {
        if (!VIBES.has(k)) errors.push(`unknown vibe: ${k.slice(0, 40)}`);
        else if (typeof b !== "boolean") errors.push(`vibes.${k} must be true or false`);
        else if (claimed?.vibes && !claimed.vibes.includes(k)) errors.push(`vibes.${k} was not a claimed vibe`);
      }
      if (entries.length > 0) vibes = Object.fromEntries(entries.sort(([a], [b]) => a.localeCompare(b))) as Record<string, boolean>;
    }
  }

  let other_brackets: number[] | null = null;
  if (body.other_brackets !== undefined && body.other_brackets !== null) {
    const ob = body.other_brackets;
    if (!Array.isArray(ob) || ob.length > 7 || !ob.every((n) => isInt(n) && BRACKETS.has(n)))
      errors.push("other_brackets must be a list of up to 7 brackets (1-5)");
    else if (ob.length > 0) other_brackets = ob as number[];
  }

  let note: string | null = null;
  if (body.note !== undefined && body.note !== null) {
    if (typeof body.note !== "string") errors.push("note must be a string");
    else {
      const n = body.note.normalize("NFC").replace(/\r\n?/g, "\n").trim();
      if ([...n].length > NOTE_MAX_CHARS) errors.push(`note must be at most ${NOTE_MAX_CHARS} characters`);
      else if (BAD_CHARS_RE.test(n)) errors.push("note contains control characters");
      else if (n.length > 0) note = n;
    }
  }

  if (errors.length === 0 && power === null && salt === null && strategy === null && vibes === null && note === null)
    errors.push("submit at least one of power, salt, strategy, vibes, note");

  if (errors.length > 0) return { ok: false, errors: errors.slice(0, 20) };
  return {
    ok: true,
    value: {
      client_version: cv as string,
      deck_id: deck_id ?? "commander:" + [...deck!.commanders].sort().join(" + "),
      deck,
      data_version: body.data_version as string,
      steam_id: body.steam_id as string,
      power, salt, strategy, vibes, claimed, won, pod_size, experience, other_brackets, note,
    },
  };
}
