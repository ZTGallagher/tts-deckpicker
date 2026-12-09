-- Per-player spawn log (powers the tablet's "recent decks" across table resets)
-- and deckless feedback. Do not edit 0001; schema changes go in new files.

-- Capped at 50 rows per rater (older rows deleted on insert) and pruned after
-- 180 days by the scheduled handler. Only the rater hash is stored, never a Steam ID.
CREATE TABLE spawns (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  rater_hash TEXT    NOT NULL,              -- HMAC(HASH_SALT, steam id), same as feedback.rater_hash
  created_at TEXT    NOT NULL,              -- ISO-8601 UTC, server clock
  deck_id    TEXT    NOT NULL,
  deck_json  TEXT    NOT NULL               -- {"name":..,"commanders":[..],"bracket":3?,"colors":"WU"}
);
CREATE INDEX idx_spawns_rater   ON spawns (rater_hash, id);
CREATE INDEX idx_spawns_created ON spawns (created_at);

-- Set only for deckless feedback (deck_id is then "commander:<names sorted, joined by ' + '>"):
-- {"commanders":[..],"bracket":3?,"colors":"WU"?}
ALTER TABLE feedback ADD COLUMN deck_json TEXT;
