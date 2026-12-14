--   .------------------------------------------------------------------.
--   |                                                                  |
--   |       ____            _        ____  _      _                    |
--   |      |  _ \  ___  ___| | __   |  _ \(_) ___| | _____ _ __        |
--   |      | | | |/ _ \/ __| |/ /   | |_) | |/ __| |/ / _ \ '__|       |
--   |      | |_| |  __/ (__|   <    |  __/| | (__|   <  __/ |          |
--   |      |____/ \___|\___|_|\_\   |_|   |_|\___|_|\_\___|_|          |
--   |                                                                  |
--   |                     {W}  {U}  {B}  {R}  {G}                      |
--   |                                                                  |
--   |          a Commander deck picker for Tabletop Simulator          |
--   |                                                                  |
--   |                 made by  J A M E S   K E E N A N                 |
--   |                                                                  |
--   '------------------------------------------------------------------'
--
-- Deck Picker, by James Keenan (github.com/ZTGallagher).
-- A tablet that filters Commander decks by color, bracket, strategy and vibe,
-- spawns the pick through rikrassen's MTG Deck Importer server (or builds it
-- itself when that's down), and privately tells the spawning player how the
-- deck wins.
-- https://github.com/ZTGallagher/tts-deckpicker

local VERSION = '0.3.0'

-- Every log line also goes to a short in-memory history (dpLog), so a test
-- driver can read what happened between its calls.
local logHistory = {}
local ttsLog = log
local function log(msg)
  logHistory[#logHistory + 1] = tostring(msg)
  if #logHistory > 40 then table.remove(logHistory, 1) end
  if ttsLog then ttsLog(msg) end
end
function dpLog() return logHistory end
local IMPORTER_URL = 'https://importer.rikrassen.com/build'
-- Wizards' Commander Brackets chart (1532x1016), drawn on the tablet's underside.
-- Our own Steam Cloud upload (TTS Modding > Cloud Manager).
-- The official bracket chart (Commander Brackets beta, December 14, 2026), drawn
-- on the tablet's underside. The online version.json can name a newer one, so
-- saved tablets pick up a chart change like any data update. A new chart gets a
-- new file name: TTS caches images by URL.
local BRACKET_CHART_URL = 'https://raw.githubusercontent.com/ZTGallagher/tts-deckpicker/main/assets/bracket-chart-2026-12-14.png'
local drawBracketChart   -- defined beside onLoad; checkOnlineData uses it too
-- The importer server checks this to decide which response format to send.
local IMPORTER_CLIENT_VERSION = 'v0.11.0'

-- Live deck data, so an old saved tablet picks up new decks without being
-- re-saved. On load the tablet fetches only VERSION_URL (tiny); if its version
-- matches the built-in data, nothing else is downloaded. Otherwise it fetches
-- the three files below and, once all three arrive complete, they replace the
-- built-in set. Any failure leaves the built-in data in use. Every build writes
-- them (tools/build_object.py, write_online). Format: a JSON array with ONE
-- entry per line: TTS's JSON.decode takes minutes on a multi-megabyte string,
-- so the tablet splits on newlines and decodes a few entries per frame.
local VERSION_URL, DATA_URL, PRECONS_URL, AVG_URL
local function setOnlineBase(base)
  VERSION_URL, DATA_URL = base .. 'version.json', base .. 'decks.min.json'
  PRECONS_URL, AVG_URL = base .. 'precons.min.json', base .. 'avg.min.json'
end
setOnlineBase('https://raw.githubusercontent.com/ZTGallagher/tts-deckpicker/main/dist/')
-- EDHREC average decks (runner/averages.py): one small JSON file per commander,
-- fetched only when someone picks one under Average. The embedded index
-- (data.avg) says which commanders have which lists, so nothing is fetched to
-- draw the chooser. dpSetAvgBase points this at a local server for testing.
local avgBase = 'https://raw.githubusercontent.com/ZTGallagher/tts-deckpicker/main/dist/avg/'

-- tools/build_object.py replaces the next line with the embedded data, as a
-- Lua table literal: { decks = {...}, precons = {...}, taxonomy = {...},
-- packed = { alphabet=, k1=, k2=, words= } }. Decklists are packed (field `l`)
-- and only decoded when a deck is spawned or exported (see unpackList).
local EMBEDDED_DATA = nil --@@EMBEDDED_DATA@@

local RECENT_CAP = 50        -- remembered spawns per player (SPEC §1 Memory)
local EXCLUDE_RECENT_N = 15  -- how many of those "Exclude recent" skips
local ROWS_PER_PAGE = 8

-- ---------------------------------------------------------------- Static tables

local WUBRG = { 'W', 'U', 'B', 'R', 'G' }

local IDENTITY_NAMES = {
  [''] = 'Colorless', W = 'White', U = 'Blue', B = 'Black', R = 'Red', G = 'Green',
  WU = 'Azorius', UB = 'Dimir', BR = 'Rakdos', RG = 'Gruul', WG = 'Selesnya',
  WB = 'Orzhov', UR = 'Izzet', BG = 'Golgari', WR = 'Boros', UG = 'Simic',
  WUB = 'Esper', UBR = 'Grixis', BRG = 'Jund', WRG = 'Naya', WUG = 'Bant',
  WBG = 'Abzan', URG = 'Temur', WBR = 'Mardu', WUR = 'Jeskai', UBG = 'Sultai',
  WUBR = 'Yore-Tiller', UBRG = 'Glint-Eye', WBRG = 'Dune-Brood', WURG = 'Ink-Treader',
  WUBG = 'Witch-Maw', WUBRG = 'Five-Color',
}

local BRACKET_NAMES = { 'Exhibition', 'Battlecruiser', 'Clash', 'High-Power', 'Unlimited' }
-- Which official bracket rules the decks were sorted by, shown under the title.
local BRACKET_RULES_NOTE = "Dec 14 '26 brackets"
local BRACKET_RULES_TIP = 'Updated for the Commander Brackets update of December 14, 2026:\n'
  .. 'Exhibition, Battlecruiser, Clash, High-Power, Unlimited.\nThe chart is on the back of this tablet.'
-- EDHREC's average-deck pages still use the bracket names from before the
-- December 2026 update.
local EDHREC_BRACKET_SLUGS = { 'exhibition', 'core', 'upgraded', 'optimized', 'cedh' }

-- Fallback vocab; replaced by the taxonomy in the embedded data when present.
local STRATEGIES = {}   -- { {key=, label=}, ... }
local VIBES = {}
local LABELS = {}       -- key -> label, for both
local TAGLINES = {}     -- key -> one-sentence meaning (hover tooltip)

-- ---------------------------------------------------------------- Colors

local C = {
  title = { 0.95, 0.85, 0.55 },
  text = { 1, 1, 1 },
  dim = { 0.62, 0.66, 0.74 },
  faint = { 0.45, 0.49, 0.56 },
  gold = { 0.98, 0.84, 0.45 },
  blue = { 0.55, 0.85, 1 },
  off = { 0.28, 0.32, 0.40 }, offHover = { 0.36, 0.40, 0.49 }, offText = { 0.72, 0.75, 0.82 },
  on = { 0.30, 0.55, 0.85 }, onHover = { 0.38, 0.63, 0.92 },
  gray = { 0.42, 0.44, 0.48 }, grayHover = { 0.52, 0.54, 0.58 },
  green = { 0.16, 0.62, 0.30 }, greenHover = { 0.20, 0.72, 0.36 },
  row = { 0.25, 0.29, 0.37 }, rowHover = { 0.33, 0.38, 0.47 },
  rowSel = { 0.18, 0.48, 0.30 }, rowSelHover = { 0.22, 0.56, 0.36 },
}

local MANA = {
  W = { bg = { 0.95, 0.92, 0.76 }, fg = { 0.15, 0.13, 0.10 }, dim = { 0.95, 0.92, 0.76 } },
  U = { bg = { 0.20, 0.45, 0.85 }, fg = { 1, 1, 1 }, dim = { 0.45, 0.65, 1.0 } },
  B = { bg = { 0.12, 0.10, 0.13 }, fg = { 0.85, 0.78, 0.88 }, dim = { 0.70, 0.62, 0.74 } },
  R = { bg = { 0.85, 0.25, 0.20 }, fg = { 1, 1, 1 }, dim = { 1.0, 0.50, 0.45 } },
  G = { bg = { 0.18, 0.60, 0.30 }, fg = { 1, 1, 1 }, dim = { 0.45, 0.85, 0.50 } },
  C = { bg = { 0.70, 0.70, 0.73 }, fg = { 0.12, 0.12, 0.14 }, dim = { 0.80, 0.80, 0.83 } },
}

-- ---------------------------------------------------------------- Button helper

-- Buttons are laid out in world units, then divided by the object's scale so
-- a non-uniform scale (the tablet is wider than it is deep) doesn't stretch them.
local BUTTON_UNITS = 600   -- button width/height units per world unit (tuned in-game)
local TOP = 0.51           -- just above the top face (local y; the block is 1 unit tall)
local MESH = 0.83          -- BlockSquare's mesh is ~0.83 world units per local unit

local function addButton(spec)
  local s = self.getScale()
  spec.function_owner = self
  spec.click_function = spec.click_function or 'noop'
  spec.position = { spec.x / (s.x * MESH), TOP, spec.z / (s.z * MESH) }
  spec.scale = { 1 / s.x, 1, 1 / s.z }
  spec.width = math.floor((spec.w or 0) * BUTTON_UNITS)
  spec.height = math.floor((spec.h or 0) * BUTTON_UNITS)
  spec.font_size = math.floor((spec.font or 0.3) * BUTTON_UNITS)
  spec.x, spec.z, spec.w, spec.h, spec.font = nil, nil, nil, nil, nil
  self.createButton(spec)
end

-- A text-only label (zero-size button, not clickable).
local function label(text, x, z, font, color, tooltip)
  addButton({ label = text, x = x, z = z, w = 0, h = 0, font = font, font_color = color or C.text,
    tooltip = tooltip })
end

-- A clickable button. `on` picks the highlighted palette.
local function button(fn, text, x, z, w, h, font, opts)
  opts = opts or {}
  local bg, hover, fg = C.off, C.offHover, C.offText
  if opts.on then bg, hover, fg = C.on, C.onHover, C.text end
  if opts.palette then bg, hover, fg = opts.palette[1], opts.palette[2], opts.palette[3] end
  addButton({
    click_function = fn, label = text, tooltip = opts.tooltip,
    x = x, z = z, w = w, h = h, font = font,
    color = bg, hover_color = hover, press_color = hover, font_color = fg,
  })
end

-- Click handlers have to be named globals. Dynamic ones (list rows, tag toggles)
-- get generated names.
local function bind(name, fn)
  _G[name] = fn
  return name
end

function noop() end

-- ---------------------------------------------------------------- Text helpers

local function trunc(s, n)
  s = tostring(s or '')
  if #s <= n then return s end
  return s:sub(1, n - 3) .. '...'
end

local function wrap(text, width, maxLines)
  local lines, line = {}, ''
  for word in tostring(text or ''):gmatch('%S+') do
    if line == '' then line = word
    elseif #line + 1 + #word <= width then line = line .. ' ' .. word
    else lines[#lines + 1] = line; line = word end
  end
  if line ~= '' then lines[#lines + 1] = line end
  if maxLines and #lines > maxLines then
    local kept = {}
    for i = 1, maxLines do kept[i] = lines[i] end
    kept[maxLines] = trunc(kept[maxLines], width - 3) .. '...'
    lines = kept
  end
  return table.concat(lines, '\n')
end

local function titleCase(s)
  s = tostring(s or ''):gsub('_', ' ')
  return (s:gsub('^%l', string.upper))
end

local function tagLabel(key)
  return LABELS[key] or titleCase(key)
end

local function tagList(keys, sep)
  local out = {}
  for _, k in ipairs(keys or {}) do out[#out + 1] = tagLabel(k) end
  return table.concat(out, sep or ', ')
end

local function canonColors(s)
  s = tostring(s or ''):upper()
  local out = ''
  for _, c in ipairs(WUBRG) do
    if s:find(c, 1, true) then out = out .. c end
  end
  return out
end

local function identityText(colors)
  local name = IDENTITY_NAMES[colors] or colors
  if colors == '' then return 'Colorless' end
  return colors .. '  ' .. name
end

local function commanderText(deck)
  if deck.commanders and #deck.commanders > 0 then
    return table.concat(deck.commanders, ' + ')
  end
  return deck.name or '?'
end

local function now()
  local ok, t = pcall(os.time)
  return ok and math.floor(t) or 0
end

local function ago(t)
  if not t or t == 0 then return '' end
  local d = now() - t
  if d < 3600 then return math.max(1, math.floor(d / 60)) .. 'm ago' end
  if d < 86400 then return math.floor(d / 3600) .. 'h ago' end
  return math.floor(d / 86400) .. 'd ago'
end

-- ---------------------------------------------------------------- Data

local pool = {}      -- random-pool decks (never precons)
local precons = {}   -- precon decks, Precons tab only
local byId = {}
local cmdIndex = nil   -- commander search index; rebuilt after every ingest (see buildCmdIndex)
local dataSource = 'none'

-- Placeholder deck used only if no data was embedded at build time.
local TEST_DECK_LIST = [[
Commander
1 Teysa Karlov

Deck
1 Sol Ring
1 Arcane Signet
1 Orzhov Signet
1 Blood Artist
1 Zulaport Cutthroat
1 Cruel Celebrant
1 Falkenrath Noble
1 Bastion of Remembrance
1 Elas il-Kor, Sadistic Pilgrim
1 Pitiless Plunderer
1 Viscera Seer
1 Carrion Feeder
1 Yawgmoth, Thran Physician
1 Ashnod's Altar
1 Phyrexian Altar
1 Skullclamp
1 Bitterblossom
1 Ophiomancer
1 Grave Pact
1 Dictate of Erebos
1 Bastion Protector
1 Doomed Traveler
1 Requiem Angel
1 Elspeth, Sun's Champion
1 Lingering Souls
1 Spectral Procession
1 Raise the Alarm
1 Swords to Plowshares
1 Path to Exile
1 Anguished Unmaking
1 Vindicate
1 Swift Reckoning
1 Black Sun's Zenith
1 Village Rites
1 Deadly Dispute
1 Demonic Tutor
1 Vampiric Tutor
1 Enlightened Tutor
1 Victimize
1 Unburial Rites
1 Ravenous Chupacabra
1 Sun Titan
1 Smothering Tithe
1 Mirkwood Bats
1 Godless Shrine
1 Caves of Koilos
1 Scoured Barrens
1 Silent Clearing
1 Isolated Chapel
1 Shineshadow Snarl
1 Vault of the Archangel
1 Command Tower
1 Exotic Orchard
1 Path of Ancestry
1 Bojuka Bog
1 Reliquary Tower
1 Fellwar Stone
1 Mind Stone
1 Talisman of Hierarchy
1 Wayfarer's Bauble
1 Morbid Opportunist
1 Midnight Reaper
1 Grim Haruspex
1 Bloodghast
1 Reassembling Skeleton
1 Gravecrawler
1 Butcher of Malakir
1 Sifter of Skulls
1 Pawn of Ulamog
1 Sling-Gang Lieutenant
1 Mondrak, Glory Dominus
1 Anointed Procession
1 Teysa, Orzhov Scion
1 Endrek Sahr, Master Breeder
1 Mardu Strike Leader
1 Elenda, the Dusk Rose
1 Sorin, Vengeful Bloodlord
1 Teferi's Protection
1 Generous Gift
1 Kaya's Guile
10 Plains
9 Swamp
]]

local FALLBACK_DECKS = {
  {
    id = 'poc/teysa-aristocrats', name = 'Teysa Death Triggers (sample)',
    commanders = { 'Teysa Karlov' }, colors = 'WB', bracket = 3,
    strategies = { 'aristocrats', 'tokens' }, vibes = { 'political' }, salt = 2,
    how_to_win = 'Make tokens, sacrifice them for value, and let Teysa double every '
      .. 'Blood Artist drain until the table runs out of life.',
    list = TEST_DECK_LIST,
  },
}

local function asArray(v)
  if type(v) == 'table' then return v end
  if v == nil then return {} end
  return { v }
end

-- Lists may be importer text already, or [{qty,name}] arrays.
local function listText(list, commanders)
  if type(list) == 'string' then return list end
  if type(list) ~= 'table' then return nil end
  local out = { 'Commander' }
  for _, c in ipairs(commanders or {}) do out[#out + 1] = '1 ' .. c end
  out[#out + 1] = ''
  out[#out + 1] = 'Deck'
  local isCmdr = {}
  for _, c in ipairs(commanders or {}) do isCmdr[c] = true end
  for _, card in ipairs(list) do
    if type(card) == 'table' and card.name and not isCmdr[card.name] then
      out[#out + 1] = tostring(card.qty or card.count or 1) .. ' ' .. card.name
    elseif type(card) == 'string' then
      out[#out + 1] = card
    end
  end
  return table.concat(out, '\n')
end

-- ---- Packed decklists (format: ListPacker in tools/build_object.py)
-- `words` is one dictionary entry per line. A deck's code string is a run of
-- variable-length numbers in a 91-symbol alphabet: [~qty] index per list line,
-- qty 1 when omitted, qty 0 = the entry is a literal line ('Commander', '').
local PACK = nil        -- { val = byte -> digit, A, k1, k2, wordsText, words = nil until first use }

-- p.words is the dictionary: a list (what the build embeds) or, from older
-- builds, one newline-joined string.
local function setPacked(p)
  if type(p) ~= 'table' or type(p.alphabet) ~= 'string' then return end
  if type(p.words) ~= 'table' and type(p.words) ~= 'string' then return end
  local val = {}
  for i = 1, #p.alphabet do val[p.alphabet:byte(i)] = i - 1 end
  PACK = { val = val, A = #p.alphabet, k1 = p.k1, k2 = p.k2 }
  if type(p.words) == 'table' then PACK.words = p.words else PACK.wordsText = p.words end
end

-- A string dictionary is split the first time any list is needed. In TTS that
-- takes ~5 s for 20k lines (the spinning wheel on a first spawn), which is why
-- the build embeds a ready-made list instead.
local function packWords()
  if not PACK.words then
    local words = {}
    for w in (PACK.wordsText .. '\n'):gmatch('([^\n]*)\n') do words[#words + 1] = w end
    PACK.words = words
  end
  return PACK.words
end

local function unpackList(code)
  if not PACK or type(code) ~= 'string' then return nil end
  local words, val, A, k1, k2 = packWords(), PACK.val, PACK.A, PACK.k1, PACK.k2
  local b = { code:byte(1, -1) }
  local i, n, out = 1, #b, {}
  local function read()
    local v = val[b[i]]
    if v == nil then error('bad packed list') end
    if v < k1 then i = i + 1; return v end
    if v < k1 + k2 then
      local r = k1 + (v - k1) * A + val[b[i + 1]]
      i = i + 2
      return r
    end
    local r = k1 + k2 * A + ((v - k1 - k2) * A + val[b[i + 1]]) * A + val[b[i + 2]]
    i = i + 3
    return r
  end
  local ok, err = pcall(function()
    while i <= n do
      local qty = 1
      if b[i] == 126 then i = i + 1; qty = read() end -- '~'
      local w = words[read() + 1]
      if w == nil then error('bad packed index') end
      out[#out + 1] = qty == 0 and w or (qty .. ' ' .. w)
    end
  end)
  if not ok then log('[DeckPicker] ' .. tostring(err)); return nil end
  return table.concat(out, '\n')
end

-- The importer-format list of a deck, decoding a packed one on first use.
local function deckList(deck)
  if deck and not deck.list and deck.packed then
    deck.list = unpackList(deck.packed)
    if deck.list then deck.packed = nil end
  end
  return deck and deck.list
end

local function normalizeDeck(d, isPrecon)
  if type(d) ~= 'table' then return nil end
  local commanders = asArray(d.commanders or d.commander)
  local deck = {
    id = tostring(d.id or d.name or ''),
    name = d.name or table.concat(commanders, ' + '),
    commanders = commanders,
    colors = canonColors(d.colors or d.identity or d.color_identity or ''),
    bracket = tonumber(d.bracket),
    strategies = asArray(d.strategies),
    vibes = asArray(d.vibes),
    salt = tonumber(d.salt),
    how_to_win = d.how_to_win,
    backup = d.backup,
    source = d.source or d.url,
    set = d.set or d.set_name,
    year = d.year,
    released = d.release_date or (d.year and tostring(d.year)) or '',
    precon = isPrecon or d.precon == true,
    list = listText(d.list, commanders),
    packed = type(d.l) == 'string' and d.l or nil,
  }
  if deck.id == '' or not (deck.list or (deck.packed and PACK)) then return nil end
  if deck.precon and not deck.id:find('^precon') then deck.id = 'precon/' .. deck.id end
  return deck
end

-- Color identity as a 5-bit mask (W=1 U=2 B=4 R=8 G=16) and the number of
-- colors two identities differ by, for "nearest deck" fallbacks.
local COLOR_BIT = { W = 1, U = 2, B = 4, R = 8, G = 16 }
local function colorMask(colors)
  local m = 0
  for c in colors:gmatch('.') do m = m + (COLOR_BIT[c] or 0) end
  return m
end
-- Colors in `a` that are not in `b`.
local function missing(a, b)
  local n = 0
  for bit = 0, 4 do
    local v = 2 ^ bit
    if math.floor(a / v) % 2 == 1 and math.floor(b / v) % 2 == 0 then n = n + 1 end
  end
  return n
end

local function setTaxonomy(tax)
  if type(tax) ~= 'table' then return end
  local function load(list)
    local out = {}
    for _, e in ipairs(list or {}) do
      local key, lbl, tip = e[1] or e.key, e[2] or e.label, e[3] or e.tagline
      if key then
        out[#out + 1] = { key = key, label = lbl or titleCase(key) }
        LABELS[key] = lbl
        if tip and tip ~= '' then TAGLINES[key] = tip end
      end
    end
    return out
  end
  if tax.strategies then STRATEGIES = load(tax.strategies) end
  if tax.vibes then VIBES = load(tax.vibes) end
end

local function indexDecks()
  byId = {}
  for _, d in ipairs(pool) do byId[d.id] = d end
  for _, d in ipairs(precons) do byId[d.id] = d end
end

-- Same-id entries in `incoming` replace those in `list`; new ids are appended.
local function mergeInto(list, incoming)
  if #list == 0 then return incoming end
  local at = {}
  for i, d in ipairs(list) do at[d.id] = i end
  for _, d in ipairs(incoming) do
    if at[d.id] then list[at[d.id]] = d else list[#list + 1] = d; at[d.id] = #list end
  end
  return list
end

-- data: array of decks, or { decks=[], precons=[], taxonomy={}, packed={} }.
-- The first load (embedded) sets the pool; later loads (remote) merge into it.
-- Commander key -> { slug, { {key, label, decks}, ... } }; see runner/averages.py.
local avgIndex = {}
local dataVersion = 'dev'   -- build date + decks.json hash, sent with feedback
local avgCache = {}    -- slug -> decoded file
local avgBusy = false

-- replace: the incoming set is complete (the online files), so it replaces
-- the pool and precons instead of being merged over them.
local function ingest(data, source, replace)
  if type(data) ~= 'table' then return false end
  if type(data.avg) == 'table' then avgIndex = data.avg end
  cmdIndex = nil
  if type(data.version) == 'string' then dataVersion = data.version end
  if data.packed then setPacked(data.packed) end
  local decks = data.decks or (data[1] and data) or nil
  local newPool, newPrecons = {}, {}
  for _, raw in ipairs(decks or {}) do
    local d = normalizeDeck(raw, false)
    if d then
      d.mask = colorMask(d.colors)
      if d.precon then newPrecons[#newPrecons + 1] = d else newPool[#newPool + 1] = d end
    end
  end
  for _, raw in ipairs(data.precons or {}) do
    local d = normalizeDeck(raw, true)
    if d then d.mask = colorMask(d.colors); newPrecons[#newPrecons + 1] = d end
  end
  if data.taxonomy then setTaxonomy(data.taxonomy) end
  if #newPool > 0 then
    pool = replace and newPool or mergeInto(pool, newPool)
    dataSource = (replace or dataSource == 'none' or dataSource == source) and source
      or (dataSource .. '+' .. source)
  end
  if #newPrecons > 0 then precons = replace and newPrecons or mergeInto(precons, newPrecons) end
  table.sort(precons, function(a, b)
    if a.released ~= b.released then return a.released > b.released end
    return (a.name or '') < (b.name or '')
  end)
  indexDecks()
  return #newPool > 0 or #newPrecons > 0
end

local loadSeconds = nil
local function loadEmbedded()
  local t0 = os.clock()
  local ok = type(EMBEDDED_DATA) == 'table' and ingest(EMBEDDED_DATA, 'embedded')
  EMBEDDED_DATA = nil   -- the normalized decks are all that is needed now
  loadSeconds = os.clock() - t0
  if ok then return end
  ingest({ decks = FALLBACK_DECKS }, 'placeholder')
end

-- ---------------------------------------------------------------- JSON
-- A small decoder for single deck lines. Faster than JSON.decode, and since
-- MoonSharp string calls cost time proportional to the string's length, it is
-- only ever run on one short line at a time.

-- TTS's MoonSharp strings are UTF-16 code units and string.char(0xE9) is "é";
-- standard Lua strings are bytes, so "é" must be built from its UTF-8 bytes.
-- WIDE_CHARS says which kind of Lua this is (string.char only takes values
-- above 255 in MoonSharp).
local WIDE_CHARS = pcall(string.char, 256)

local function utf8char(c)
  if c < 0x80 then return string.char(c)
  elseif c < 0x800 then return string.char(0xC0 + math.floor(c / 0x40), 0x80 + c % 0x40)
  elseif c < 0x10000 then
    return string.char(0xE0 + math.floor(c / 0x1000), 0x80 + math.floor(c / 0x40) % 0x40, 0x80 + c % 0x40)
  end
  return string.char(0xF0 + math.floor(c / 0x40000), 0x80 + math.floor(c / 0x1000) % 0x40,
    0x80 + math.floor(c / 0x40) % 0x40, 0x80 + c % 0x40)
end

local function jsonDecode(s)
  local find, sub, byte = string.find, string.sub, string.byte
  local pos = 1
  local ESC = { ['"'] = '"', ['\\'] = '\\', ['/'] = '/', b = '\b', f = '\f', n = '\n', r = '\r', t = '\t' }
  local value

  local function ws()
    pos = find(s, '[^ \t\r\n]', pos) or (#s + 1)
  end

  local function str()
    local i = pos + 1
    local j = find(s, '["\\]', i)
    if not j then error('unterminated string at ' .. pos) end
    if byte(s, j) == 34 then pos = j + 1; return sub(s, i, j - 1) end
    local parts = {}
    while true do
      j = find(s, '["\\]', i)
      if not j then error('unterminated string at ' .. pos) end
      parts[#parts + 1] = sub(s, i, j - 1)
      if byte(s, j) == 34 then pos = j + 1; return table.concat(parts) end
      local c = sub(s, j + 1, j + 1)
      if c == 'u' and WIDE_CHARS then
        -- One UTF-16 unit per escape; a surrogate pair is simply two escapes.
        parts[#parts + 1] = string.char(tonumber(sub(s, j + 2, j + 5), 16) or 63)
        i = j + 6
      elseif c == 'u' then
        local code = tonumber(sub(s, j + 2, j + 5), 16) or 63
        i = j + 6
        if code >= 0xD800 and code <= 0xDBFF and sub(s, i, i + 1) == '\\u' then
          local lo = tonumber(sub(s, i + 2, i + 5), 16) or 0xDC00
          code = 0x10000 + (code - 0xD800) * 0x400 + (lo - 0xDC00)
          i = i + 6
        end
        parts[#parts + 1] = utf8char(code)
      else
        parts[#parts + 1] = ESC[c] or c
        i = j + 2
      end
    end
  end

  value = function()
    ws()
    local c = byte(s, pos)
    if c == 123 then -- {
      local obj = {}
      pos = pos + 1; ws()
      if byte(s, pos) == 125 then pos = pos + 1; return obj end
      while true do
        ws()
        if byte(s, pos) ~= 34 then error('expected key at ' .. pos) end
        local k = str()
        ws()
        if byte(s, pos) ~= 58 then error('expected : at ' .. pos) end
        pos = pos + 1
        obj[k] = value()
        ws()
        c = byte(s, pos); pos = pos + 1
        if c == 125 then return obj end
        if c ~= 44 then error('expected , or } at ' .. (pos - 1)) end
      end
    elseif c == 91 then -- [
      local arr, n = {}, 0
      pos = pos + 1; ws()
      if byte(s, pos) == 93 then pos = pos + 1; return arr end
      while true do
        n = n + 1
        arr[n] = value()
        ws()
        c = byte(s, pos); pos = pos + 1
        if c == 93 then return arr end
        if c ~= 44 then error('expected , or ] at ' .. (pos - 1)) end
      end
    elseif c == 34 then return str()
    elseif c == 116 then pos = pos + 4; return true
    elseif c == 102 then pos = pos + 5; return false
    elseif c == 110 then pos = pos + 4; return nil
    end
    local a, b = find(s, '^-?[%d%.eE+-]+', pos)
    if not a then error('unexpected character at ' .. pos) end
    pos = b + 1
    return tonumber(sub(s, a, b))
  end

  local ok, result = pcall(value)
  if ok then return result end
  return nil, result
end

-- The average-deck index entry for a deck's commander(s), or nil.
local function avgEntry(deck)
  if not deck or not deck.commanders or #deck.commanders == 0 then return nil end
  local names = {}
  for i, n in ipairs(deck.commanders) do names[i] = n end
  table.sort(names)
  return avgIndex[table.concat(names, ' + ')]
end

-- ---------------------------------------------------------------- State

local ui = {
  tab = 'picker',          -- picker | precons | recent
  chooser = nil,           -- nil | 'strategies' | 'vibes' | 'average'
  avgFor = nil,            -- the deck whose commander the Average chooser is for
  page = { precons = 1, recent = 1, feedback = 1 },
  fb = nil,                -- Feedback tab state (see renderFeedback)
  viewer = nil,            -- color whose Recent list is shown
}

local filters = {
  colors = {},             -- W/U/B/R/G -> true
  colorless = false,
  mode = 'exact',          -- exact | includes | within
  brackets = {},           -- 1..5 -> true
  strategies = {},         -- key -> true
  vibes = {},              -- key -> true
  exclude = false,
  commander = nil,         -- a commander key (see cmdKey): only that commander's decks
}

local matches, matchIdx = {}, 0
local current, currentFrom = nil, nil   -- the deck the action bar acts on
local lastClicker = nil
local memory = { recent = {} }          -- steam_id -> { {id,name,cmd,b,t}, ... }

-- ---------------------------------------------------------------- Memory

local function steamId(color)
  local p = color and Player[color]
  if p and p.steam_id and p.steam_id ~= '' then return tostring(p.steam_id) end
  return color and ('seat:' .. color) or nil
end

local function recentFor(color)
  local id = steamId(color)
  return id and memory.recent[id] or {}
end

local function recordRecent(color, deck)
  local sid = steamId(color)
  if not sid or not deck or not deck.id then return end
  local list = memory.recent[sid] or {}
  local fresh = { {
    id = deck.id, name = deck.name, cmd = commanderText(deck),
    b = deck.bracket, c = deck.colors, p = deck.precon or nil, t = now(),
    a = deck.average and { s = deck.average.slug, k = deck.average.key } or nil,
  } }
  for _, e in ipairs(list) do
    if e.id ~= deck.id and #fresh < RECENT_CAP then fresh[#fresh + 1] = e end
  end
  memory.recent[sid] = fresh
end

local function recentIdSet(color)
  local set = {}
  for i, e in ipairs(recentFor(color)) do
    if i > EXCLUDE_RECENT_N then break end
    set[e.id] = true
  end
  return set
end

function onSave()
  local f = filters
  local function keys(t)
    local out = {}
    for k, v in pairs(t) do if v then out[#out + 1] = k end end
    return out
  end
  return JSON.encode({
    v = 1,
    recent = memory.recent,
    filters = {
      colors = keys(f.colors), colorless = f.colorless, mode = f.mode,
      brackets = keys(f.brackets), strategies = keys(f.strategies), vibes = keys(f.vibes),
      exclude = f.exclude, commander = f.commander,
    },
  })
end

local function restore(state)
  if not state or state == '' then return end
  local ok, data = pcall(JSON.decode, state)
  if not ok or type(data) ~= 'table' then return end
  if type(data.recent) == 'table' then
    for sid, list in pairs(data.recent) do
      if type(list) == 'table' and #list > 0 then memory.recent[tostring(sid)] = list end
    end
  end
  local f = data.filters
  if type(f) == 'table' then
    for _, c in ipairs(f.colors or {}) do filters.colors[c] = true end
    for _, b in ipairs(f.brackets or {}) do filters.brackets[tonumber(b)] = true end
    for _, s in ipairs(f.strategies or {}) do filters.strategies[s] = true end
    for _, v in ipairs(f.vibes or {}) do filters.vibes[v] = true end
    filters.colorless = f.colorless == true
    filters.exclude = f.exclude == true
    if f.mode == 'includes' or f.mode == 'within' then filters.mode = f.mode end
    if type(f.commander) == 'string' and f.commander ~= '' then filters.commander = f.commander end
  end
end

-- ---------------------------------------------------------------- Filtering

-- "Name A + Name B", partners sorted: one key per commander (or pair).
local function cmdKey(d)
  if d.ck then return d.ck end
  local names = {}
  for i, n in ipairs(d.commanders or {}) do names[i] = n end
  table.sort(names)
  d.ck = table.concat(names, ' + ')
  return d.ck
end

local function anySet(t)
  for _, v in pairs(t) do if v then return true end end
  return false
end

local function hasAny(list, set)
  for _, k in ipairs(list or {}) do if set[k] then return true end end
  return false
end

local function wantedColors()
  local want = ''
  for _, c in ipairs(WUBRG) do if filters.colors[c] then want = want .. c end end
  return want
end

local function colorMatch(deckColors)
  local want = wantedColors()
  if want == '' then
    if filters.colorless then return deckColors == '' end
    return true
  end
  if filters.mode == 'exact' then
    return deckColors == want
  elseif filters.mode == 'includes' then
    for c in want:gmatch('.') do if not deckColors:find(c, 1, true) then return false end end
    return true
  else -- within: every deck color is one of the selected ones (colorless always fits)
    for c in deckColors:gmatch('.') do if not want:find(c, 1, true) then return false end end
    return true
  end
end

local function deckMatches(d, skip)
  if skip and skip[d.id] then return false end
  if filters.commander then
    -- A chosen commander replaces the color filter (it fixes the colors).
    if cmdKey(d) ~= filters.commander then return false end
  elseif not colorMatch(d.colors) then return false end
  if anySet(filters.brackets) and not filters.brackets[d.bracket or 0] then return false end
  if anySet(filters.strategies) and not hasAny(d.strategies, filters.strategies) then return false end
  if anySet(filters.vibes) and not hasAny(d.vibes, filters.vibes) then return false end
  return true
end

-- How far a deck is from the filters, for when nothing matches exactly.
-- Colors weigh most (each color off = 100), then bracket steps (10 each), then
-- each tag group with no hit (1). 0 means a real match.
local function deckDistance(d)
  local dist = 0
  local want = wantedColors()
  if filters.commander then
    -- Never another commander's deck; only bracket and tags may relax.
  elseif want ~= '' or filters.colorless then
    local w, m = colorMask(want), d.mask or colorMask(d.colors)
    local off
    if filters.mode == 'includes' then off = missing(w, m)
    elseif filters.mode == 'within' then off = missing(m, w)
    else off = missing(w, m) + missing(m, w) end
    dist = dist + off * 100
  end
  if anySet(filters.brackets) then
    local best = 9
    for b in pairs(filters.brackets) do
      if d.bracket then best = math.min(best, math.abs(d.bracket - b)) end
    end
    dist = dist + best * 10
  end
  if anySet(filters.strategies) and not hasAny(d.strategies, filters.strategies) then dist = dist + 1 end
  if anySet(filters.vibes) and not hasAny(d.vibes, filters.vibes) then dist = dist + 1 end
  return dist
end

-- "Dimir B1", "Dimir B1/B2", "Dimir", "B3", "any" for a colors string + bracket set.
local function cellText(colors, brackets, anyColor)
  local parts = {}
  if not anyColor then
    local name = colors == '' and 'Colorless' or (IDENTITY_NAMES[colors] or colors)
    parts[#parts + 1] = name
  end
  local bs = {}
  for b = 1, 5 do if brackets[b] then bs[#bs + 1] = 'B' .. b end end
  if #bs > 0 then parts[#parts + 1] = table.concat(bs, '/') end
  return #parts > 0 and table.concat(parts, ' ') or 'matching'
end

local function wantedText()
  local want = wantedColors()
  local anyColor = want == '' and not filters.colorless
  local text
  if filters.commander then
    local b = cellText('', filters.brackets, true)
    text = trunc(filters.commander:match('^[^,+]+'), 24) .. (b ~= 'matching' and (' ' .. b) or '')
  elseif filters.mode ~= 'exact' and want ~= '' then
    text = cellText('', filters.brackets, true)
    text = (filters.mode == 'includes' and ('with ' .. want) or ('within ' .. want))
      .. (text ~= 'matching' and (' ' .. text) or '')
  else
    text = cellText(want, filters.brackets, anyColor)
  end
  local tags = {}
  for k, v in pairs(filters.strategies) do if v then tags[#tags + 1] = tagLabel(k) end end
  for k, v in pairs(filters.vibes) do if v then tags[#tags + 1] = tagLabel(k) end end
  table.sort(tags)
  if #tags > 0 then text = text .. ' ' .. trunc(table.concat(tags, ', '), 32) end
  return text
end

-- What the fallback set has in common, e.g. "Dimir B2", "B2 decks in nearby colors".
local function shownText(list, colorsOff, bracketsOff, tagsOff)
  local idents, bs = {}, {}
  for _, d in ipairs(list) do
    idents[d.colors] = true
    if d.bracket then bs[d.bracket] = true end
  end
  local identList = {}
  for k in pairs(idents) do identList[#identList + 1] = k end
  local text
  local want = wantedColors()
  local colorText
  if filters.commander then
    colorText = trunc(filters.commander:match('^[^,+]+'), 24)
  elseif colorsOff then
    if #identList == 1 then
      colorText = identList[1] == '' and 'Colorless' or (IDENTITY_NAMES[identList[1]] or identList[1])
    else
      colorText = 'nearest colors'
    end
  elseif filters.mode == 'exact' and (want ~= '' or filters.colorless) then
    colorText = want == '' and 'Colorless' or (IDENTITY_NAMES[want] or want)
  end
  local brText = ''
  if bracketsOff then
    local b = {}
    for i = 1, 5 do if bs[i] then b[#b + 1] = 'B' .. i end end
    brText = table.concat(b, '/')
  elseif anySet(filters.brackets) then
    brText = cellText('', filters.brackets, true)
  end
  text = colorText and (colorText .. (brText ~= '' and (' ' .. brText) or '')) or brText
  if text == '' then text = 'the nearest decks' end
  if tagsOff then text = text .. ' (other tags)' end
  return text
end

local function pickIndex(n, avoid)
  if n <= 1 then return n end
  if not avoid then return math.random(1, n) end
  local i = math.random(1, n - 1)
  if avoid and i >= avoid then i = i + 1 end
  return i
end

local function select(deck, from)
  current, currentFrom = deck, from
end

local fallbackNote = nil   -- why the matches aren't an exact fit, or nil

-- When nothing matches, the decks nearest to the filters (see deckDistance),
-- plus a note saying what was relaxed. Never empty while the pool has decks.
local function nearestMatches(skip)
  local best, list = nil, {}
  local function scan(useSkip)
    best, list = nil, {}
    for _, d in ipairs(pool) do
      if not (useSkip and useSkip[d.id]) and not (filters.commander and cmdKey(d) ~= filters.commander) then
        local dist = deckDistance(d)
        if best == nil or dist < best then best, list = dist, { d }
        elseif dist == best then list[#list + 1] = d end
      end
    end
  end
  scan(skip)
  local skipDropped = false
  if best == nil and skip then scan(nil); skipDropped = true end
  if best == nil then return {}, nil end
  local want = wantedText()
  if best == 0 then
    -- Only possible when "Exclude recent" removed every exact match.
    return list, 'Every ' .. want .. ' deck was spawned recently; showing them anyway'
  end
  local colorsOff = best >= 100
  local bracketsOff = math.floor(best / 10) % 10 > 0
  local tagsOff = best % 10 > 0
  local note = 'No ' .. want .. ' decks'
  if skip and not skipDropped then
    -- Were there exact matches that "Exclude recent" hid?
    for _, d in ipairs(pool) do
      if skip[d.id] and deckDistance(d) == 0 then note = note .. ' (besides recent ones)'; break end
    end
  end
  return list, note .. '; showing ' .. shownText(list, colorsOff, bracketsOff, tagsOff)
end

-- Recompute the match list. Keeps the current pick if it still matches,
-- otherwise rolls a new one. If nothing matches, falls back to the nearest decks.
local function recompute(color)
  local skip = filters.exclude and recentIdSet(color or lastClicker) or nil
  matches = {}
  fallbackNote = nil
  for _, d in ipairs(pool) do
    if deckMatches(d, skip) then matches[#matches + 1] = d end
  end
  if #matches == 0 then matches, fallbackNote = nearestMatches(skip) end
  matchIdx = 0
  if currentFrom == 'picker' or current == nil then
    for i, d in ipairs(matches) do
      if current and d.id == current.id then matchIdx = i end
    end
    if matchIdx == 0 then
      matchIdx = pickIndex(#matches)
      select(matches[matchIdx], 'picker')
    end
  end
end

local function reroll()
  if #matches == 0 then select(nil, 'picker'); return end
  local avoid = (currentFrom == 'picker' and matchIdx > 0) and matchIdx or nil
  matchIdx = pickIndex(#matches, avoid)
  select(matches[matchIdx], 'picker')
end

local function step(delta)
  if #matches == 0 then return end
  if currentFrom ~= 'picker' or matchIdx == 0 then matchIdx = 1
  else matchIdx = ((matchIdx - 1 + delta) % #matches) + 1 end
  select(matches[matchIdx], 'picker')
end

local function tagCounts(field)
  local counts = {}
  for _, d in ipairs(pool) do
    for _, k in ipairs(d[field] or {}) do counts[k] = (counts[k] or 0) + 1 end
  end
  return counts
end

-- Tags to offer in a chooser: the taxonomy, plus anything the data uses that it lacks.
local function chooserTags(field)
  local vocab = field == 'strategies' and STRATEGIES or VIBES
  local counts = tagCounts(field)
  local out, seen = {}, {}
  for _, e in ipairs(vocab) do out[#out + 1] = e.key; seen[e.key] = true end
  local extra = {}
  for k in pairs(counts) do if not seen[k] then extra[#extra + 1] = k end end
  table.sort(extra)
  for _, k in ipairs(extra) do out[#out + 1] = k end
  return out, counts
end

-- ---------------------------------------------------------------- Rendering
-- Coordinates are world units on the tablet face: x is the seated player's
-- right, z is toward the player. The face is about 12.1 x 8.0 (scale 14.54 x 9.64).

local render

local ROW_Z = { tabs = -3.45, colors = -2.75, bracket = -2.1, bar = 3.3 }

local function filterSummary(set, field)
  local picked = {}
  local vocab = field == 'strategies' and STRATEGIES or VIBES
  for _, e in ipairs(vocab) do if set[e.key] then picked[#picked + 1] = e.key end end
  for k, v in pairs(set) do
    if v and not LABELS[k] then picked[#picked + 1] = k end
  end
  if #picked == 0 then return 'any' end
  if #picked == 1 then return trunc(tagLabel(picked[1]), 16) end
  return trunc(tagLabel(picked[1]), 12) .. ' +' .. (#picked - 1)
end

local function renderTabs()
  label('DECK PICKER', -3.95, ROW_Z.tabs, 0.36, C.title, 'v' .. VERSION)
  label(BRACKET_RULES_NOTE, -3.95, ROW_Z.tabs + 0.36, 0.16, C.title, BRACKET_RULES_TIP)
  local tabs = { { 'picker', 'Picker' }, { 'precons', 'Precons' }, { 'recent', 'Recent' }, { 'feedback', 'Feedback' } }
  for i, t in ipairs(tabs) do
    button('onTab_' .. t[1], t[2], -1.55 + (i - 1) * 1.8, ROW_Z.tabs, 1.7, 0.5, 0.22,
      { on = ui.tab == t[1] })
  end
end

local function renderFilters()
  local z = ROW_Z.colors
  local x0 = -3.75
  if filters.commander then
    label('Commander', -4.55, z, 0.17, C.dim)
    button('onOpenCommander', trunc(filters.commander, 44), -1.35, z, 4.7, 0.5, 0.18,
      { on = true, tooltip = 'Only ' .. filters.commander .. ' decks.\nClick to pick another commander.' })
    button('onClearCommander', 'X', 1.3, z, 0.5, 0.5, 0.2, { tooltip = 'Back to choosing by colors' })
  else
    label('Colors', -4.7, z, 0.19, C.dim)
    for i, c in ipairs({ 'W', 'U', 'B', 'R', 'G', 'C' }) do
      local on = (c == 'C') and filters.colorless or filters.colors[c]
      local m = MANA[c]
      local pal = on and { m.bg, m.bg, m.fg } or { C.off, C.offHover, m.dim }
      button('onColor_' .. c, c, x0 + (i - 1) * 0.62, z, 0.55, 0.5, 0.26,
        { palette = pal, tooltip = c == 'C' and 'Colorless' or IDENTITY_NAMES[c] })
    end
    local modeText = { exact = 'Exactly these', includes = 'Includes these', within = 'Within these' }
    local modeTip = {
      exact = 'Decks whose identity is exactly the selected colors.\nClick to change.',
      includes = 'Decks that contain every selected color (and maybe more).\nClick to change.',
      within = 'Decks that use only the selected colors (colorless fits too).\nClick to change.',
    }
    button('onColorMode', modeText[filters.mode], 0.6, z, 1.7, 0.5, 0.18, { tooltip = modeTip[filters.mode] })
  end
  button('onExclude', (filters.exclude and '[x]' or '[  ]') .. ' Exclude recent', 2.8, z, 2.3, 0.5, 0.19,
    { on = filters.exclude, tooltip = 'Skip the last ' .. EXCLUDE_RECENT_N .. ' decks you spawned' })
  button('onResetFilters', 'Reset', 4.6, z, 0.9, 0.5, 0.19, { tooltip = 'Clear every filter' })

  z = ROW_Z.bracket
  label('Bracket', -4.7, z, 0.19, C.dim)
  for b = 1, 5 do
    button('onBracket_' .. b, tostring(b), x0 + (b - 1) * 0.62, z, 0.55, 0.5, 0.26,
      { on = filters.brackets[b], tooltip = 'Bracket ' .. b .. ': ' .. BRACKET_NAMES[b] })
  end
  button('onOpen_strategies', 'Strategy: ' .. filterSummary(filters.strategies, 'strategies'),
    1.0, z, 2.5, 0.5, 0.19,
    { on = ui.chooser == 'strategies' or anySet(filters.strategies), tooltip = 'Pick strategies (matches any)' })
  button('onOpen_vibes', 'Vibe: ' .. filterSummary(filters.vibes, 'vibes'), 3.6, z, 2.5, 0.5, 0.19,
    { on = ui.chooser == 'vibes' or anySet(filters.vibes), tooltip = 'Pick vibes (matches any)' })
end

local function saltText(salt)
  if not salt then return 'Salt ?' end
  local n = math.max(0, math.min(5, math.floor(salt)))
  return 'Salt ' .. n .. '/5'
end

-- The result card: whatever `current` is, wherever it came from.
local function renderCard(z0)
  local d = current
  local status
  local src = #pool .. ' decks' .. (dataSource == 'embedded' and ' (built in)' or '')
  if currentFrom == 'picker' and #matches > 0 and fallbackNote then
    -- Nothing matched exactly: say why and what is shown instead.
    label(trunc(fallbackNote, 92) .. '   ·   ' .. string.format('%d of %d', matchIdx, #matches),
      0, z0, 0.17, { 1.0, 0.72, 0.35 }, fallbackNote .. '\n' .. src)
    status = nil
  elseif currentFrom == 'picker' and #matches > 0 then
    status = string.format('Match %d of %d', matchIdx, #matches)
  elseif currentFrom == 'precon' then
    status = 'Precon'
  elseif d and d.average then
    status = 'EDHREC average deck: the most-played cards, not one real deck'
  elseif currentFrom == 'recent' then
    status = 'From your recent decks'
  else
    status = (#matches == 0) and 'No matches' or ''
  end
  if status then label(status .. '     ' .. src, 0, z0, 0.16, C.faint) end

  if not d then
    -- Only reachable with an empty pool (the picker falls back to the nearest decks).
    label(#pool == 0 and 'No deck data loaded.' or 'No decks match these filters.', 0, z0 + 0.9, 0.32, C.text)
    label(#pool == 0 and 'The built-in decks failed to load; see the log.' or 'Loosen a filter or press Reset.',
      0, z0 + 1.45, 0.2, C.dim)
    if filters.exclude then
      label('("Exclude recent" is on.)', 0, z0 + 1.85, 0.18, C.faint)
    end
    return
  end

  local cmd = commanderText(d)
  label(trunc(cmd, 44), 0, z0 + 0.55, #cmd > 30 and 0.3 or 0.38, C.text)
  local sub = d.name ~= cmd and d.name or nil
  local meta = identityText(d.colors)
  if d.bracket then meta = meta .. '   ·   Bracket ' .. d.bracket .. ' ' .. (BRACKET_NAMES[d.bracket] or '') end
  if d.precon then
    meta = meta .. '   ·   ' .. (d.set or 'Precon') .. (d.year and (' ' .. d.year) or '')
  elseif d.average then
    meta = meta .. '   ·   from ' .. d.average.decks .. ' decks'
  else
    meta = meta .. '   ·   ' .. saltText(d.salt)
  end
  if sub then label(trunc(sub, 60), 0, z0 + 1.0, 0.19, C.dim) end
  label(meta, 0, z0 + 1.4, 0.21, C.gold)
  if #d.strategies > 0 then label('Strategy: ' .. trunc(tagList(d.strategies), 70), 0, z0 + 1.8, 0.2, C.text) end
  if #d.vibes > 0 then label('Vibe: ' .. trunc(tagList(d.vibes), 70), 0, z0 + 2.15, 0.2, C.text) end
  -- how_to_win stays off the shared card: only the spawner sees it (onSpawnClicked).
end

local renderAverageChooser   -- defined with the Average handlers below
local renderCommanderSearch  -- defined after the commander search (Feedback tab section)

local function renderPicker()
  renderFilters()
  local z0 = -1.45
  if ui.chooser == 'average' then
    renderAverageChooser(z0)
    return
  end
  if ui.chooser == 'commander' then return renderCommanderSearch(z0) end
  if ui.chooser then
    local field = ui.chooser
    local tags, counts = chooserTags(field)
    local set = filters[field]
    label(field == 'strategies' and 'Strategies  (decks with any of these)' or 'Vibes  (decks with any of these)',
      -1.2, z0, 0.21, C.dim)
    button('onChooserClear', 'Clear', 2.7, z0, 1.1, 0.42, 0.18)
    button('onChooserDone', 'Done', 4.2, z0, 1.3, 0.42, 0.2, { palette = { C.green, C.greenHover, C.text } })
    local cols, colW, rowH = 4, 2.6, 0.47
    for i, key in ipairs(tags) do
      if i > 32 then break end
      local col, row = (i - 1) % cols, math.floor((i - 1) / cols)
      local x = -3.9 + col * colW
      local z = z0 + 0.6 + row * rowH
      local n = counts[key] or 0
      local fn = bind('onTag_' .. field .. '_' .. i, function(_, color)
        lastClicker = color
        filters[field][key] = not filters[field][key] or nil
        recompute(color)
        render()
      end)
      local tip = tagLabel(key) .. (TAGLINES[key] and (':\n' .. TAGLINES[key]) or '')
        .. '\n' .. n .. (n == 1 and ' deck' or ' decks')
      button(fn, trunc(tagLabel(key), 20) .. ' (' .. n .. ')', x, z, 2.45, 0.4, 0.16,
        { on = set[key], tooltip = tip,
          palette = (not set[key] and n == 0) and { C.off, C.offHover, C.faint } or nil })
    end
    return
  end

  renderCard(z0)
  local navZ = 2.3
  button('onOpenCommander', 'Find commander', -3.75, navZ, 2.1, 0.5, 0.19,
    { tooltip = 'Search for a commander by name' })
  button('onPrev', '<', -1.85, navZ, 0.8, 0.5, 0.26, { tooltip = 'Previous match' })
  button('onReroll', 'Reroll', 0, navZ, 2.4, 0.5, 0.24, { tooltip = 'Random deck from the matches' })
  button('onNext', '>', 1.85, navZ, 0.8, 0.5, 0.26, { tooltip = 'Next match' })
  if avgEntry(current) then
    button('onOpenAverage', 'Average', 3.7, navZ, 1.9, 0.5, 0.22,
      { on = current and current.average ~= nil,
        tooltip = 'EDHREC average decks for this commander:\nby bracket, or by its most popular themes' })
  end
end

local function pager(kind, total, z)
  local pages = math.max(1, math.ceil(total / ROWS_PER_PAGE))
  if ui.page[kind] > pages then ui.page[kind] = pages end
  if pages <= 1 then return end
  button('onPage_' .. kind .. '_prev', '<', -1.3, z, 0.8, 0.45, 0.24)
  label(string.format('Page %d / %d', ui.page[kind], pages), 0, z, 0.2, C.dim)
  button('onPage_' .. kind .. '_next', '>', 1.3, z, 0.8, 0.45, 0.24)
end

local function selectedLine(z)
  if not current then
    label('Nothing selected', 0, z, 0.19, C.faint)
    return
  end
  local text = 'Selected: ' .. trunc(commanderText(current), 40)
  if current.bracket then text = text .. '  ·  B' .. current.bracket end
  if current.precon then text = text .. '  ·  ' .. trunc(current.name, 30) end
  label(text, 0, z, 0.2, C.gold)
end

-- One list row per entry, ROWS_PER_PAGE per page.
local function renderRows(kind, entries, rowText, onPick, isSelected)
  local page = ui.page[kind]
  local first = (page - 1) * ROWS_PER_PAGE
  for r = 1, ROWS_PER_PAGE do
    local i = first + r
    local e = entries[i]
    if not e then break end
    local z = -2.2 + (r - 1) * 0.52
    local fn = bind('onRow_' .. kind .. '_' .. r, function(_, color)
      lastClicker = color
      local entry = entries[first + r]
      if entry then onPick(entry, color) end
      render()
    end)
    local sel = isSelected(e)
    button(fn, rowText(e, i), 0, z, 10.2, 0.44, 0.18,
      { palette = sel and { C.rowSel, C.rowSelHover, C.text } or { C.row, C.rowHover, C.text } })
  end
end

local function renderPrecons()
  if #precons == 0 then
    label('Precons', 0, -2.75, 0.3, C.text)
    label('No precon data yet.', 0, -1.6, 0.3, C.dim)
    label('Official Commander precons will be listed here once data/precons.json exists\n'
      .. '(tools/build_object.py embeds it) or the online precon list is reachable.', 0, -0.8, 0.18, C.faint)
    label('Precons are never part of the random pool.', 0, 0.0, 0.18, C.faint)
    selectedLine(2.45)
    return
  end
  label(#precons .. ' precons, newest first. Tap one to select it.', 0, -2.75, 0.2, C.dim)
  renderRows('precons', precons, function(p)
    local yr = p.year and (' (' .. p.year .. ')') or ''
    return trunc(p.name, 34) .. '   ·   ' .. trunc(p.set or '', 30) .. yr
      .. '   ·   ' .. trunc(commanderText(p), 34)
  end, function(p) select(p, 'precon') end,
  function(p) return current and current.id == p.id end)
  pager('precons', #precons, 1.95)
  selectedLine(2.45)
end

local function renderRecent()
  local who = ui.viewer and Player[ui.viewer]
  local name = who and who.steam_name or ui.viewer or '?'
  local entries = ui.viewer and recentFor(ui.viewer) or {}
  label('Recent decks for ' .. trunc(name, 24) .. ' (newest first)', -1.2, -2.75, 0.2, C.dim)
  button('onRecentMine', 'Show mine', 3.9, -2.75, 1.6, 0.45, 0.18,
    { tooltip = 'Show the recent list of whoever clicks this' })
  if #entries == 0 then
    label('No decks spawned yet.', 0, -1.2, 0.3, C.dim)
    label('Decks you spawn from this tablet show up here.', 0, -0.6, 0.19, C.faint)
    selectedLine(2.45)
    return
  end
  renderRows('recent', entries, function(e, i)
    local b = e.b and ('B' .. e.b) or (e.p and 'Precon' or '')
    return string.format('%d.  %s   ·   %s   ·   %s   ·   %s', i, trunc(e.cmd or e.name, 40),
      IDENTITY_NAMES[e.c or ''] or (e.c or ''), b, ago(e.t))
  end, function(e, color)
    local d = byId[e.id]
    if d then
      select(d, 'recent')
    elseif e.a then
      loadAverage(e.a.s, e.a.k, e.c or '', color, 'recent')
    else
      broadcastToColor('Deck Picker: "' .. tostring(e.name) .. '" is not in the current deck data.', color, Color.Yellow)
    end
  end, function(e) return current and current.id == e.id end)
  pager('recent', #entries, 1.95)
  selectedLine(2.45)
end

-- ---------------------------------------------------------------- Feedback tab

-- The feedback service (worker/): stores ratings and each player's spawns, so
-- "your recent decks" survives this tablet being deleted. Public, not a secret.
-- Empty = the tab works from this tablet's memory only. dpSetFeedbackBase
-- points it elsewhere for testing.
local feedbackBase = 'https://deckpicker-feedback.polysloth.workers.dev'
local serverRecent = {}   -- steam id -> { status = 'loading'|'ok'|'error', list = {...}, at = time }

-- A real SteamID64, or nil (hot-seat colors have none).
local function realSteamId(color)
  local p = color and Player[color]
  local id = p and p.steam_id and tostring(p.steam_id) or ''
  return id:match('^%d+$') and id or nil
end

-- POST JSON to the feedback service; cb(code, decodedBody, error).
local function postJson(path, body, cb)
  if feedbackBase == '' then
    if cb then cb(nil, nil, 'not configured') end
    return
  end
  WebRequest.custom(feedbackBase .. path, 'POST', true, JSON.encode(body), {
    ['Content-Type'] = 'application/json',
    ['X-Client'] = 'tts-deckpicker/' .. VERSION,
  }, function(req)
    if not req.is_done and req.error == nil then return end
    if not cb then return end
    local ok, data = pcall(JSON.decode, req.text or '')
    cb(req.response_code or 0, ok and data or nil, req.error)
  end)
end

-- Tell the service a player spawned a deck (fire and forget).
function logSpawn(color, deck)
  local sid = realSteamId(color)
  if not sid or feedbackBase == '' or not deck or deck.custom then return end
  postJson('/spawn', { schema = 1, client_version = VERSION, steam_id = sid,
    deck = { id = deck.id, name = (deck.name or ''):sub(1, 120), commanders = deck.commanders,
      bracket = deck.bracket, colors = deck.colors or '' } })
  serverRecent[sid] = nil   -- refetch next time the tab opens
end

-- About half an hour into the game, one private nudge to rate the deck.
local REMINDER_S = 1800
local reminded = {}
function remindFeedback(color, deck)
  if not deck or deck.custom or reminded[color] then return end
  reminded[color] = true
  Wait.time(function()
    reminded[color] = nil
    local p = Player[color]
    if p and p.seated then
      broadcastToColor('Deck Picker: once your game ends, rate ' .. commanderText(deck)
        .. ' on the tablet\'s Feedback tab. It helps the next player.', color, C.dim)
    end
  end, REMINDER_S)
end

local function utcToEpoch(iso)
  local y, mo, d, h, mi, s = tostring(iso or ''):match('^(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)')
  if not y then return 0 end
  local ok, t = pcall(os.time, { year = tonumber(y), month = tonumber(mo), day = tonumber(d),
    hour = tonumber(h), min = tonumber(mi), sec = tonumber(s) })
  if not ok then return 0 end
  local okOff, offset = pcall(function() return os.time() - os.time(os.date('!*t')) end)
  return t + (okOff and offset or 0)
end

local function fetchServerRecent(color)
  local sid = realSteamId(color)
  if not sid or feedbackBase == '' then return end
  local cur = serverRecent[sid]
  if cur and (cur.status == 'loading' or (cur.status == 'ok' and now() - (cur.at or 0) < 120)) then return end
  serverRecent[sid] = { status = 'loading', list = cur and cur.list }
  postJson('/recent', { schema = 1, client_version = VERSION, steam_id = sid, limit = 30 }, function(code, data)
    if code == 200 and type(data) == 'table' and type(data.recent) == 'table' then
      serverRecent[sid] = { status = 'ok', list = data.recent, at = now() }
    else
      serverRecent[sid] = { status = 'error', list = cur and cur.list, at = now() }
    end
    if ui.tab == 'feedback' then render() end
  end)
end

-- This tablet's memory plus the service's, newest first, one entry per deck.
local function feedbackEntries(color)
  local all = {}
  for _, e in ipairs(recentFor(color)) do
    all[#all + 1] = { id = e.id, name = e.name, cmd = e.cmd, b = e.b, c = e.c, t = e.t, p = e.p }
  end
  local sid = realSteamId(color)
  local srv = sid and serverRecent[sid]
  for _, r in ipairs(srv and srv.list or {}) do
    if type(r) == 'table' and r.deck_id then
      all[#all + 1] = { id = r.deck_id, name = r.name, commanders = r.commanders,
        cmd = table.concat(type(r.commanders) == 'table' and r.commanders or {}, ' + '),
        b = tonumber(r.bracket), c = r.colors or '', t = utcToEpoch(r.spawned_at) }
    end
  end
  table.sort(all, function(x, y) return (x.t or 0) > (y.t or 0) end)
  local out, seen = {}, {}
  for _, e in ipairs(all) do
    if e.id and not seen[e.id] then seen[e.id] = true; out[#out + 1] = e end
  end
  return out
end

-- Commander search over the pool and precons (fuzzy: prefix, word start,
-- substring, then letters in order).
local FOLD = { ['á'] = 'a', ['à'] = 'a', ['â'] = 'a', ['ä'] = 'a', ['ã'] = 'a', ['é'] = 'e', ['è'] = 'e',
  ['ê'] = 'e', ['ë'] = 'e', ['í'] = 'i', ['ì'] = 'i', ['î'] = 'i', ['ï'] = 'i', ['ó'] = 'o', ['ò'] = 'o',
  ['ô'] = 'o', ['ö'] = 'o', ['õ'] = 'o', ['ú'] = 'u', ['ù'] = 'u', ['û'] = 'u', ['ü'] = 'u', ['ñ'] = 'n',
  ['ç'] = 'c', ['É'] = 'e', ['Ó'] = 'o', ['Á'] = 'a', ['Í'] = 'i', ['Ú'] = 'u', ['Ö'] = 'o', ['Ü'] = 'u' }
local function normName(s)
  -- Accents fold ("Clavileño" ~ "clavileno"), apostrophes vanish ("Praetors'"),
  -- other punctuation splits words ("Ur-Dragon").
  -- TTS's MoonSharp sees "ñ" as one character, standard Lua as two bytes:
  -- fold both ways so the same names match everywhere (and in tests).
  s = (s or ''):gsub('’', ''):gsub("'", '')
  -- (MoonSharp also counts "ñ" as a letter, so the second pass must visit
  -- every character, not just non-letters.)
  s = s:gsub('[\195][\128-\191]', function(ch) return FOLD[ch] end)
  s = s:gsub('.', function(ch) return FOLD[ch] end):lower()
  return (s:gsub('[^%w%s]', ' '):gsub('%s+', ' '):match('^%s*(.-)%s*$'))
end
local function buildCmdIndex()
  cmdIndex = {}
  local byKey = {}
  local function add(d)
    if not d.commanders or #d.commanders == 0 then return end
    local names = {}
    for i, n in ipairs(d.commanders) do names[i] = n end
    table.sort(names)
    local key = table.concat(names, ' + ')
    local e = byKey[key]
    if not e then
      e = { key = key, names = names, colors = d.colors or '', decks = {}, pool = 0, norm = normName(key) }
      byKey[key] = e
      cmdIndex[#cmdIndex + 1] = e
    end
    e.decks[#e.decks + 1] = d
    if not d.precon then e.pool = e.pool + 1 end
  end
  for _, d in ipairs(pool) do add(d) end
  for _, d in ipairs(precons) do add(d) end
end
-- poolOnly: only commanders with random-pool decks (the Picker's search).
local function searchCommanders(query, limit, poolOnly)
  local q = normName(query)
  if #q < 2 then return {} end
  if not cmdIndex then buildCmdIndex() end
  local letters = q:gsub(' ', '')
  local scored = {}
  for _, e in ipairs(cmdIndex) do
    local s = 0
    if poolOnly and e.pool == 0 then
      s = -1   -- precon-only commanders aren't in the Picker
    elseif e.norm:sub(1, #q) == q then s = 100
    elseif e.norm:find(' ' .. q, 1, true) then s = 80
    elseif e.norm:find(q, 1, true) then s = 60
    else
      -- every typed word starts some word of the name, in any order
      local all = true
      for w in q:gmatch('%S+') do
        if not (e.norm:sub(1, #w) == w or e.norm:find(' ' .. w, 1, true)) then all = false; break end
      end
      if all then s = 50 end
    end
    if s == 0 then
      local pos = 1
      for ch in letters:gmatch('.') do
        pos = e.norm:find(ch, pos, true)
        if not pos then break end
        pos = pos + 1
      end
      if pos then s = 30 end
    end
    if s > 0 then scored[#scored + 1] = { e = e, s = s } end
  end
  table.sort(scored, function(a, b)
    if a.s ~= b.s then return a.s > b.s end
    if #a.e.decks ~= #b.e.decks then return #a.e.decks > #b.e.decks end
    return a.e.key < b.e.key
  end)
  local out = {}
  for i = 1, math.min(limit, #scored) do out[i] = scored[i].e end
  return out
end

-- What the form rates: a known deck, or (deckless) just a commander.
local function targetFromDeck(d)
  local bits = {}
  if d.bracket then bits[#bits + 1] = 'Bracket ' .. d.bracket .. ' ' .. (BRACKET_NAMES[d.bracket] or '') end
  if d.precon then bits[#bits + 1] = 'Precon' end
  if d.strategies and #d.strategies > 0 then bits[#bits + 1] = tagList(d.strategies) end
  if d.vibes and #d.vibes > 0 then bits[#bits + 1] = tagList(d.vibes) end
  local cmd = commanderText(d)
  local salt = tonumber(d.salt)
  return { id = d.id, title = cmd .. ((d.name and d.name ~= cmd) and ('  ·  ' .. d.name) or ''),
    sub = #bits > 0 and ('Listed as: ' .. table.concat(bits, '  ·  ')) or '',
    commanders = d.commanders, colors = d.colors or '', bracket = d.bracket,
    salt = (salt and salt >= 1) and math.min(5, math.floor(salt)) or nil,
    strategies = d.strategies or {}, vibes = d.vibes or {} }
end

local function newRating() return { vibes = {} } end

local function startForm(target)
  ui.fb.target, ui.fb.rating, ui.fb.step, ui.fb.msg = target, newRating(), 'form', nil
end

local function fbPickEntry(e)
  local d = byId[e.id]
  if d then return startForm(targetFromDeck(d)) end
  -- Not in the current data (an average deck, or one since replaced): rate it by id.
  local commanders = e.commanders
  if not commanders and e.cmd then
    commanders = {}
    for n in (e.cmd .. ' + '):gmatch('(.-) %+ ') do commanders[#commanders + 1] = n end
  end
  startForm({ id = e.id, title = (e.cmd or '?') .. '  ·  ' .. (e.name or ''),
    sub = e.b and ('Bracket ' .. e.b .. ' ' .. (BRACKET_NAMES[e.b] or '')) or '',
    commanders = commanders or {}, colors = e.c or '', bracket = e.b, strategies = {}, vibes = {} })
end

-- Text inputs survive re-renders (clearButtons leaves them); they are only
-- rebuilt when the set of inputs changes, so typing keeps focus.
local inputSig = nil
local function syncInputs(specs)
  local keys = {}
  for i, s in ipairs(specs) do keys[i] = s.key end
  local sig = table.concat(keys, '|')
  if sig == inputSig then return end
  inputSig = sig
  self.clearInputs()
  local sc = self.getScale()
  for _, s in ipairs(specs) do
    self.createInput({
      input_function = s.fn, function_owner = self, label = s.label, value = s.value or '',
      position = { s.x / (sc.x * MESH), TOP, s.z / (sc.z * MESH) }, scale = { 1 / sc.x, 1, 1 / sc.z },
      width = math.floor(s.w * BUTTON_UNITS), height = math.floor(s.h * BUTTON_UNITS),
      font_size = math.floor(s.font * BUTTON_UNITS), alignment = 2,
      color = { 0.16, 0.18, 0.23 }, font_color = C.text,
    })
  end
end

function onFbSearchInput(_, color, value)
  lastClicker = color
  ui.fb.query = value or ''
  render()
end

function onFbNoteInput(_, color, value)
  ui.fb.rating.note = (value or ''):sub(1, 280)
end

function onFbOther(_, color) lastClicker = color; ui.fb.step, ui.fb.query = 'search', ''; render() end
function onFbBack(_, color)
  lastClicker = color
  local fb = ui.fb
  if fb.step == 'form' and fb.target and fb.target.fromSearch then fb.step = 'which'
  elseif fb.step == 'which' then fb.step = 'search'
  else fb.step = 'pick'; fetchServerRecent(fb.viewer) end
  fb.msg = nil
  render()
end
function onFbAgain(_, color)
  lastClicker = color
  ui.fb.step, ui.fb.msg = 'pick', nil
  fetchServerRecent(ui.fb.viewer)
  render()
end
function onFbNotSure(_, color)
  lastClicker = color
  local c = ui.fb.cmd
  startForm({ deckless = true, fromSearch = true, title = c.key, sub = 'Not one of our listed decks: rate the commander',
    commanders = c.names, colors = c.colors, strategies = {}, vibes = {} })
  render()
end

local function hasRating(r)
  return r.power or r.salt or r.strategy or r.bracket or next(r.vibes) ~= nil or (r.note and r.note ~= '')
end

function onFbSend(_, color)
  lastClicker = color
  local fb = ui.fb
  local t, r = fb.target, fb.rating
  if not t then return end
  local sid = realSteamId(color)
  if not (r.power or r.salt or r.strategy or next(r.vibes) ~= nil or (r.note and r.note ~= '')) then
    fb.msg = 'Pick at least one rating first.'
  elseif feedbackBase == '' then
    fb.msg = 'The feedback service isn\'t set up yet, so ratings can\'t be sent.'
  elseif not sid then
    fb.msg = 'Ratings need a Steam player in that seat.'
  else
    local body = { schema = 1, client_version = VERSION, data_version = dataVersion, steam_id = sid,
      power = r.power, salt = r.salt, strategy = r.strategy }
    if r.note and r.note ~= '' then body.note = r.note end
    if next(r.vibes) ~= nil then body.vibes = r.vibes end
    if t.deckless then
      body.deck = { commanders = t.commanders, bracket = r.bracket, colors = t.colors }
    else
      body.deck_id = t.id
      body.claimed = { bracket = t.bracket, salt = t.salt, strategies = t.strategies, vibes = t.vibes }
    end
    fb.msg = 'Sending...'
    postJson('/feedback', body, function(code, data, err)
      if code == 200 or code == 201 then
        fb.step, fb.msg = 'sent', nil
      elseif code == 429 then
        fb.msg = 'Already rated today, or too many ratings at once. Try again later.'
      elseif code == 426 then
        fb.msg = 'This tablet is out of date: get the latest version to send ratings.'
      elseif code == 400 then
        local why = type(data) == 'table' and type(data.details) == 'table' and tostring(data.details[1]) or ''
        fb.msg = 'The service rejected this rating. ' .. trunc(why, 60)
        log('[DeckPicker] feedback rejected: ' .. JSON.encode(data or {}))
      else
        fb.msg = 'Could not send the rating (' .. tostring(err or code) .. ').'
      end
      if ui.tab == 'feedback' then render() end
    end)
  end
  render()
end

-- One row of choice buttons: a label on the left, options to the right.
local function choiceRow(title, z, options, value, w, onPick)
  label(title, -3.35, z, 0.17, C.dim)
  for i, o in ipairs(options) do
    local fn = bind('onFbChoice_' .. title:gsub('%W', '') .. '_' .. i, function(_, color)
      lastClicker = color
      onPick(value == o[1] and nil or o[1])   -- clicking the chosen one clears it
      render()
    end)
    button(fn, o[2], -0.95 + (i - 1) * (w + 0.12), z, w, 0.42, 0.17, { on = value == o[1], tooltip = o[3] })
  end
end

local function renderFeedback()
  local fb = ui.fb
  local inputs = {}
  if fb.step == 'pick' then
    local who = fb.viewer and Player[fb.viewer]
    local name = who and who.steam_name or fb.viewer or '?'
    label('Rate a deck you played  ·  ' .. trunc(name, 22), -1.3, -2.75, 0.2, C.dim)
    button('onFbOther', 'Other deck...', 3.75, -2.75, 2.1, 0.45, 0.18, { tooltip = 'Find the deck by its commander' })
    local entries = feedbackEntries(fb.viewer)
    local sid = realSteamId(fb.viewer)
    local srv = sid and serverRecent[sid]
    if #entries == 0 then
      label(srv and srv.status == 'loading' and 'Looking up your recent decks...' or 'No recent decks found for you.',
        0, -1.3, 0.28, C.dim)
      label('Use Other deck... to find it by commander.', 0, -0.75, 0.19, C.faint)
    else
      renderRows('feedback', entries, function(e, i)
        local b = e.b and ('B' .. e.b) or (e.p and 'Precon' or '')
        return string.format('%d.  %s   ·   %s   ·   %s   ·   %s', i, trunc(e.cmd ~= '' and e.cmd or e.name or '?', 40),
          IDENTITY_NAMES[e.c or ''] or (e.c or ''), b, ago(e.t))
      end, function(e) fbPickEntry(e) end, function() return false end)
      pager('feedback', #entries, 1.95)
    end
    local note
    if feedbackBase == '' then note = 'The feedback service isn\'t set up yet: showing this tablet\'s memory, and ratings can\'t be sent.'
    elseif srv and srv.status == 'loading' and #entries > 0 then note = 'Looking up your recent decks...'
    elseif srv and srv.status == 'error' then note = 'Couldn\'t reach the feedback service: showing this tablet\'s memory.' end
    if note then label(note, 0, 2.5, 0.15, C.faint) end

  elseif fb.step == 'search' then
    label('Find the deck by its commander', -1.3, -2.75, 0.2, C.dim)
    button('onFbBack', 'Back', 4.15, -2.75, 1.2, 0.45, 0.2)
    inputs[1] = { key = 'search', fn = 'onFbSearchInput', label = 'Type a commander name...', value = fb.query,
      x = 0, z = -2.1, w = 10.2, h = 0.5, font = 0.22 }
    local matches = searchCommanders(fb.query, 7)
    if #normName(fb.query) < 2 then
      label('Type at least two letters of the commander\'s name.', 0, -1.3, 0.19, C.faint)
    elseif #matches == 0 then
      label('No commander in the deck data matches that.', 0, -1.3, 0.19, C.faint)
    end
    for i, e in ipairs(matches) do
      local fn = bind('onFbCmd_' .. i, function(_, color)
        lastClicker = color
        fb.cmd, fb.step, fb.page = e, 'which', 1
        render()
      end)
      button(fn, trunc(e.key, 52) .. '   ·   ' .. (IDENTITY_NAMES[e.colors] or e.colors) .. '   ·   '
        .. #e.decks .. (#e.decks == 1 and ' deck' or ' decks'), 0, -1.45 + (i - 1) * 0.5, 10.2, 0.44, 0.18,
        { palette = { C.row, C.rowHover, C.text } })
    end

  elseif fb.step == 'which' then
    local c = fb.cmd
    label('Which ' .. trunc(c.key, 40) .. ' deck?', -1.3, -2.75, 0.2, C.dim)
    button('onFbBack', 'Back', 4.15, -2.75, 1.2, 0.45, 0.2)
    button('onFbNotSure', 'Not sure, or not listed: rate the commander', 0, -2.15, 10.2, 0.44, 0.18,
      { palette = { C.gray, C.grayHover, C.text } })
    for i, d in ipairs(c.decks) do
      if i > 7 then break end
      local fn = bind('onFbDeck_' .. i, function(_, color)
        lastClicker = color
        local t = targetFromDeck(d)
        t.fromSearch = true
        startForm(t)
        render()
      end)
      local bits = d.precon and ('Precon  ·  ' .. (d.set or '')) or
        ('B' .. tostring(d.bracket or '?') .. '  ·  ' .. trunc(tagList(d.strategies or {}), 34))
      button(fn, trunc(d.name or '?', 44) .. '   ·   ' .. bits, 0, -1.55 + (i - 1) * 0.5, 10.2, 0.44, 0.18,
        { palette = { C.row, C.rowHover, C.text } })
    end
    if #c.decks > 7 then label('(' .. (#c.decks - 7) .. ' more not shown)', 0, 2.0, 0.16, C.faint) end

  elseif fb.step == 'form' then
    local t, r = fb.target, fb.rating
    label(trunc(t.title, 62), -0.6, -2.75, 0.24, C.text)
    button('onFbBack', 'Back', 4.15, -2.75, 1.2, 0.45, 0.2)
    if t.sub ~= '' then label(trunc(t.sub, 90), 0, -2.33, 0.16, C.dim) end
    local z = -1.85
    choiceRow(t.deckless and 'Power' or 'Power for its bracket', z,
      { { 'weaker', 'Weaker', 'Played weaker than its bracket' }, { 'about_right', 'About right' },
        { 'stronger', 'Stronger', 'Played stronger than its bracket' } },
      r.power, 1.7, function(v) r.power = v end)
    z = z + 0.55
    choiceRow('Salt (table annoyance)', z,
      { { 1, '1' }, { 2, '2' }, { 3, '3' }, { 4, '4' }, { 5, '5' } }, r.salt, 0.9, function(v) r.salt = v end)
    z = z + 0.55
    if t.deckless then
      choiceRow('Bracket it played at', z,
        { { 1, '1' }, { 2, '2' }, { 3, '3' }, { 4, '4' }, { 5, '5' } }, r.bracket, 0.9, function(v) r.bracket = v end)
      z = z + 0.55
    elseif #t.strategies > 0 then
      choiceRow('Strategy tags right?', z,
        { { 'yes', 'Yes' }, { 'partly', 'Partly' }, { 'no', 'No' } }, r.strategy, 1.7, function(v) r.strategy = v end)
      z = z + 0.55
    end
    if not t.deckless and #t.vibes > 0 then
      label('Vibes: click to say yes / no', -3.35, z, 0.17, C.dim)
      for i, v in ipairs(t.vibes) do
        if i > 4 then break end
        local state = r.vibes[v]
        local fn = bind('onFbVibe_' .. i, function(_, color)
          lastClicker = color
          if r.vibes[v] == nil then r.vibes[v] = true elseif r.vibes[v] then r.vibes[v] = false else r.vibes[v] = nil end
          render()
        end)
        local text = trunc(tagLabel(v), 12) .. ': ' .. (state == nil and '?' or (state and 'yes' or 'no'))
        button(fn, text, -0.95 + (i - 1) * 1.45, z, 1.35, 0.42, 0.15,
          { on = state ~= nil, tooltip = 'Was "' .. tagLabel(v) .. '" accurate? Click to cycle ? / yes / no' })
      end
      z = z + 0.55
    end
    label('Note (optional)', -3.35, z, 0.17, C.dim)
    inputs[1] = { key = 'note:' .. tostring(t.id or t.title), fn = 'onFbNoteInput', label = 'Anything else? (280 characters)',
      value = r.note or '', x = 1.75, z = z, w = 6.6, h = 0.45, font = 0.18 }
    z = z + 0.75
    button('onFbSend', 'Send rating', 0, z, 4.0, 0.6, 0.28,
      { palette = hasRating(r) and { C.green, C.greenHover, C.text } or { C.off, C.offHover, C.faint },
        tooltip = 'Sends your rating (your Steam ID is hashed by the service, never stored)' })
    if fb.msg then label(fb.msg, 0, z + 0.6, 0.17, { 1.0, 0.72, 0.35 }) end

  elseif fb.step == 'sent' then
    label('Thanks! Your rating was sent.', 0, -1.6, 0.32, C.text)
    label('Ratings are reviewed by a person before any deck tags change.', 0, -1.0, 0.18, C.faint)
    button('onFbAgain', 'Rate another deck', 0, -0.2, 4.0, 0.55, 0.24)
  end
  return inputs
end

-- Testing: what typing into the Feedback search box does.
function dpFbSearch(params)
  if not ui.fb then return nil end
  ui.fb.step, ui.fb.query = 'search', params.q or ''
  render()
  local names = {}
  for i, e in ipairs(searchCommanders(ui.fb.query, 7)) do names[i] = e.key end
  return names
end

-- ---------------------------------------------------------------- Picker commander search

renderCommanderSearch = function(z0)
  label('Find a commander', -1.3, z0, 0.21, C.dim)
  button('onCommanderCancel', 'Cancel', 4.2, z0, 1.3, 0.42, 0.2)
  local query = ui.cmdQuery or ''
  local matches = searchCommanders(query, 6, true)
  if #normName(query) < 2 then
    label('Type at least two letters of the name.', 0, z0 + 1.3, 0.19, C.faint)
  elseif #matches == 0 then
    label('No commander with decks in the Picker matches that.', 0, z0 + 1.3, 0.19, C.faint)
  end
  for i, e in ipairs(matches) do
    local fn = bind('onCmdPick_' .. i, function(_, color)
      lastClicker = color
      filters.commander = e.key
      filters.colors, filters.colorless = {}, false
      ui.chooser, ui.cmdQuery = nil, nil
      recompute(color)
      render()
    end)
    button(fn, trunc(e.key, 52) .. '   ·   ' .. (IDENTITY_NAMES[e.colors] or e.colors) .. '   ·   '
      .. e.pool .. (e.pool == 1 and ' deck' or ' decks'), 0, z0 + 1.15 + (i - 1) * 0.5, 10.2, 0.44, 0.18,
      { palette = { C.row, C.rowHover, C.text } })
  end
  return { { key = 'picker-search', fn = 'onCmdSearchInput', label = 'Type a commander name...', value = query,
    x = 0, z = z0 + 0.55, w = 10.2, h = 0.5, font = 0.22 } }
end

function onOpenCommander(_, color)
  lastClicker = color
  if ui.chooser == 'commander' then ui.chooser = nil
  else ui.chooser, ui.cmdQuery = 'commander', '' end
  render()
end

function onCommanderCancel(_, color)
  lastClicker = color
  ui.chooser, ui.cmdQuery = nil, nil
  render()
end

function onCmdSearchInput(_, color, value)
  lastClicker = color
  ui.cmdQuery = value or ''
  render()
end

function onClearCommander(_, color)
  lastClicker = color
  filters.commander = nil
  recompute(color)
  render()
end

-- Testing: point the online-data check at another server and run it now.
function dpCheckOnline(params)
  setOnlineBase(params.base)
  checkOnlineData()
  return params.base
end

function dpSetFeedbackBase(params)
  feedbackBase = params.url or ''
  serverRecent = {}
  return feedbackBase
end

local function renderActionBar()
  local z = ROW_Z.bar
  button('onCopyLinkClicked', 'Copy link', -3.1, z, 4.0, 0.7, 0.26,
    { palette = { C.gray, C.grayHover, C.text }, tooltip = 'Print the deck\'s source link to you only' })
  button('onSpawnClicked', 'SPAWN DECK', 2.05, z, 5.3, 1.0, 0.46,
    { palette = { C.green, C.greenHover, C.text }, tooltip = 'Spawn the selected deck in front of your seat' })
end

render = function()
  self.clearButtons()
  renderTabs()
  local inputs = {}
  if ui.tab == 'picker' then inputs = renderPicker() or {}
  elseif ui.tab == 'precons' then renderPrecons()
  elseif ui.tab == 'feedback' then inputs = renderFeedback()
  else renderRecent() end
  syncInputs(inputs)
  if ui.tab ~= 'feedback' then renderActionBar() end
end

-- ---------------------------------------------------------------- Click handlers

local function onTab(tab)
  return function(_, color)
    lastClicker = color
    ui.tab = tab
    ui.chooser = nil
    if tab == 'recent' then ui.viewer = color; ui.page.recent = 1 end
    if tab == 'feedback' then
      ui.fb = { step = 'pick', viewer = color, query = '', rating = newRating() }
      ui.page.feedback = 1
      fetchServerRecent(color)
    end
    render()
  end
end
onTab_picker, onTab_precons, onTab_recent = onTab('picker'), onTab('precons'), onTab('recent')
onTab_feedback = onTab('feedback')

local function filterClick(mutate)
  return function(_, color)
    lastClicker = color
    mutate(color)
    recompute(color)
    render()
  end
end

for _, c in ipairs(WUBRG) do
  _G['onColor_' .. c] = filterClick(function()
    filters.colors[c] = not filters.colors[c] or nil
    if filters.colors[c] and filters.mode == 'exact' then filters.colorless = false end
  end)
end
onColor_C = filterClick(function()
  filters.colorless = not filters.colorless
  if filters.colorless then filters.colors = {} end   -- colorless means no colors
end)
onColorMode = filterClick(function()
  local nxt = { exact = 'includes', includes = 'within', within = 'exact' }
  filters.mode = nxt[filters.mode]
end)
onExclude = filterClick(function() filters.exclude = not filters.exclude end)
onResetFilters = filterClick(function()
  filters.colors, filters.colorless, filters.mode = {}, false, 'exact'
  filters.brackets, filters.strategies, filters.vibes = {}, {}, {}
  filters.exclude = false
  filters.commander = nil
end)
for b = 1, 5 do
  _G['onBracket_' .. b] = filterClick(function() filters.brackets[b] = not filters.brackets[b] or nil end)
end

function onOpen_strategies(_, color)
  lastClicker = color
  ui.chooser = ui.chooser ~= 'strategies' and 'strategies' or nil
  render()
end
function onOpen_vibes(_, color)
  lastClicker = color
  ui.chooser = ui.chooser ~= 'vibes' and 'vibes' or nil
  render()
end
function onChooserDone(_, color) lastClicker = color; ui.chooser = nil; render() end
onChooserClear = filterClick(function() if ui.chooser then filters[ui.chooser] = {} end end)

-- ---------------------------------------------------------------- Average decks

-- Turns one list of a downloaded average file into a deck and shows it.
local function showAverage(file, key, colors, from)
  local l = file.lists and file.lists[key]
  if not l then return false end
  local b = tonumber(key:match('^b(%d)$'))
  local theme = key:match('^t:(.+)$')
  local path = (b and ('/' .. EDHREC_BRACKET_SLUGS[b])) or (theme and ('/' .. theme)) or ''
  local deck = normalizeDeck({
    id = 'avg/' .. file.slug .. '/' .. key,
    name = 'EDHREC average: ' .. l.label,
    commanders = file.commanders, colors = colors, bracket = b, list = l.list,
    source = 'https://edhrec.com/average-decks/' .. file.slug .. path,
  }, false)
  if not deck then return false end
  deck.mask = colorMask(deck.colors)
  deck.average = { slug = file.slug, key = key, label = l.label, decks = l.decks }
  select(deck, from or 'average')
  return true
end

-- Fetches (once per commander per session) and shows an average list.
function loadAverage(slug, key, colors, color, from)
  local function done(file)
    if not showAverage(file, key, colors, from) then
      broadcastToColor('Deck Picker: that average list is no longer available.', color, Color.Yellow)
    end
    ui.chooser = nil
    render()
  end
  if avgCache[slug] then return done(avgCache[slug]) end
  if avgBusy then
    broadcastToColor('Deck Picker: still fetching the last average deck, hang on.', color, Color.Yellow)
    return
  end
  avgBusy = true
  WebRequest.get(avgBase .. slug .. '.json', function(req)
    if not req.is_done and req.error == nil then return end
    avgBusy = false
    if req.error ~= nil or (req.response_code and req.response_code >= 400) then
      broadcastToColor('Deck Picker: could not fetch the average deck ('
        .. tostring(req.error or req.response_code) .. ').', color, Color.Red)
      return
    end
    local ok, file = pcall(JSON.decode, req.text or '')
    if not ok or type(file) ~= 'table' or type(file.lists) ~= 'table' then
      broadcastToColor('Deck Picker: the average deck file could not be read.', color, Color.Red)
      return
    end
    avgCache[slug] = file
    done(file)
  end)
end

function onOpenAverage(_, color)
  lastClicker = color
  if ui.chooser == 'average' then ui.chooser = nil
  else ui.chooser, ui.avgFor = 'average', current end
  render()
end

-- The bracket filter's single bracket, if exactly one is on.
local function soleBracket()
  local only = nil
  for b = 1, 5 do
    if filters.brackets[b] then
      if only then return nil end
      only = b
    end
  end
  return only
end

renderAverageChooser = function(z0)
  local base = ui.avgFor
  local entry = avgEntry(base)
  if not entry then ui.chooser = nil; return end
  local slug, options = entry[1], entry[2]
  label('EDHREC average decks:  ' .. trunc(commanderText(base), 38), -1.2, z0, 0.21, C.dim)
  button('onChooserDone', 'Cancel', 4.2, z0, 1.3, 0.42, 0.2)
  label('Each is built from the most-played cards across many decks: a solid, generic take, not one real deck.',
    0, z0 + 0.5, 0.15, C.faint)
  local brackets, themes = {}, {}
  for _, o in ipairs(options) do
    if o[1]:sub(1, 2) == 't:' then themes[#themes + 1] = o else brackets[#brackets + 1] = o end
  end
  local want = soleBracket()
  local rowH = 0.5
  local function row(list, title, z)
    label(title, -4.4, z, 0.17, C.dim)
    for i, o in ipairs(list) do
      local key, name, decks = o[1], o[2], o[3]
      local fn = bind('onAvg_' .. title:sub(1, 1) .. '_' .. i, function(_, color)
        lastClicker = color
        loadAverage(slug, key, base.colors or '', color)
      end)
      local isCurrent = current and current.average and current.average.slug == slug and current.average.key == key
      local suggested = not (current and current.average) and want and key == ('b' .. want)
      local tip = (key:sub(1, 2) == 't:' and ('Average ' .. name .. ' deck, any bracket')
        or (key == 'all' and 'Average deck across every bracket' or ('Average Bracket ' .. key:sub(2) .. ' deck')))
        .. '\nfrom ' .. decks .. ' decks on EDHREC'
      local col, r = (i - 1) % 3, math.floor((i - 1) / 3)
      button(fn, trunc(name, 16) .. '  (' .. decks .. ')', -2.3 + col * 2.6, z + r * rowH, 2.45, 0.42, 0.16,
        { on = isCurrent or suggested, tooltip = tip })
    end
    return z + math.ceil(#list / 3) * rowH
  end
  local z = row(brackets, 'Bracket', z0 + 1.0)
  if #themes > 0 then z = row(themes, 'Theme', z + 0.15) end
  label('Pick one to load it, then Spawn as usual.', 0, z + 0.1, 0.17, C.faint)
end

-- Testing: show a deck by id, as if the picker had landed on it.
function dpSelectId(params)
  local d = byId[params.id]
  if d then select(d, 'picker'); render() end
  return d and d.id or nil
end

function dpSetAvgBase(params)
  avgBase = params.url or avgBase
  avgCache = {}
  return avgBase
end

function onReroll(_, color)
  lastClicker = color
  if filters.exclude then recompute(color) end
  reroll()
  render()
end
function onPrev(_, color) lastClicker = color; step(-1); render() end
function onNext(_, color) lastClicker = color; step(1); render() end

local function pageClick(kind, delta)
  return function(_, color)
    lastClicker = color
    local total = kind == 'precons' and #precons or #(recentFor(ui.viewer))
    local pages = math.max(1, math.ceil(total / ROWS_PER_PAGE))
    ui.page[kind] = ((ui.page[kind] - 1 + delta) % pages) + 1
    render()
  end
end
onPage_precons_prev, onPage_precons_next = pageClick('precons', -1), pageClick('precons', 1)
onPage_recent_prev, onPage_recent_next = pageClick('recent', -1), pageClick('recent', 1)

function onRecentMine(_, color)
  lastClicker = color
  ui.viewer = color
  ui.page.recent = 1
  render()
end

-- Lets you test any list: paste it into this object's Description (right-click > Description).
local function currentDeck()
  local desc = self.getDescription()
  -- Needs a line that starts like "1 Sol Ring", so an ordinary description doesn't count.
  if desc ~= nil and (desc:match('^%s*%d+x?%s+%a') or desc:match('\n%s*%d+x?%s+%a')) then
    return { id = 'custom/description', name = 'Custom list (from description)', commanders = {},
      strategies = {}, vibes = {}, colors = '', how_to_win = nil, list = desc, custom = true }
  end
  return current
end

function onCopyLinkClicked(_, color)
  local deck = currentDeck()
  if not deck then
    broadcastToColor('Deck Picker: pick a deck first.', color, Color.Yellow)
    return
  end
  if deck.source and deck.source ~= '' then
    -- TTS has no clipboard API; the chat log lets players select and copy text.
    printToColor('Deck Picker: ' .. commanderText(deck) .. ' source link:', color, { 0.8, 0.8, 0.8 })
    printToColor(deck.source, color, C.blue)
  else
    printToColor('Deck Picker: no source link for ' .. (deck.name or 'this deck') .. '.', color, { 0.8, 0.8, 0.8 })
  end
end

-- Kept from the proof of concept: prints the list to the clicker.
function onCopyListClicked(_, color)
  local deck = currentDeck()
  if deck and deckList(deck) then printToColor(deck.name .. '\n' .. deckList(deck), color, { 0.8, 0.8, 0.8 }) end
end

-- ---------------------------------------------------------------- Spawning

local busy = false
local NO_ROOM = 'Deck Picker: no free space in front of your seat. Move or delete some piles, then click Spawn again.'
-- The importer request in flight (late answers after a timeout are ignored), and
-- the test switch that skips the importer (dpForceFallback).
local spawnState = { attempt = nil, force = false, timeout = 40 }

local function splitLines(text)
  local lines = {}
  for line in text:gmatch('[^\r\n]+') do lines[#lines + 1] = line end
  return lines
end

function onSpawnClicked(_, color)
  if busy then
    broadcastToColor('Deck Picker: already spawning a deck, hang on.', color, Color.Yellow)
    return
  end
  local player = Player[color]
  local hand = player and player.getHandTransform(1)
  if hand == nil then
    broadcastToColor('Deck Picker: take a seat first so the deck has somewhere to go.', color, Color.Red)
    return
  end

  local deck = currentDeck()
  if not deck then
    broadcastToColor('Deck Picker: no deck selected. Loosen the filters or pick a precon.', color, Color.Yellow)
    return
  end
  local list = deckList(deck)
  if not list then
    broadcastToColor('Deck Picker: the decklist for ' .. tostring(deck.name) .. ' could not be read.', color, Color.Red)
    return
  end
  local body = {
    url = '',
    data = list,
    hand = hand,
    useStates = true,             -- double-faced cards become flippable states
    preferOriginalPrinting = false,
  }

  -- Check for room before asking the importer (deck, commander, tokens).
  local _, room = freePileSlots(hand, 3, color)
  if not room then
    broadcastToColor(NO_ROOM, color, Color.Yellow)
    return
  end

  busy = true
  printToColor('Deck Picker: building ' .. deck.name .. '...', color, Color.Yellow)
  if spawnState.force then
    fallbackSpawn(deck, color, hand, 'forced for testing')
    return
  end

  -- No answer in time: the backup spawner takes over and a late answer is dropped.
  local attempt = { done = false }
  spawnState.attempt = attempt
  Wait.time(function()
    if attempt.done then return end
    attempt.done = true
    fallbackSpawn(deck, color, hand, 'no answer after ' .. spawnState.timeout .. ' s')
  end, spawnState.timeout)

  WebRequest.custom(IMPORTER_URL, 'POST', true, JSON.encode(body), {
    Accept = 'application/x-ndjson',
    ['Content-Type'] = 'application/json',
    ['X-Client-Version'] = IMPORTER_CLIENT_VERSION,
    ['Accept-Language'] = 'en',
    ['X-Client'] = 'tts-deckpicker/' .. VERSION,
  }, function(req)
    if not req.is_done and req.error == nil then return end
    if attempt.done then return end
    attempt.done = true
    busy = false
    onImporterResponse(req, deck, color, hand)
  end)
end

-- Test hook: lets tools/tts.py trigger a spawn without a mouse click.
-- obj.call('testSpawn', { color = 'White' })
function testSpawn(params)
  onSpawnClicked(nil, params.color)
end

-- Where spawned piles go, relative to the player's hand zone. The importer's own
-- placement (about 7 units in front of the hand) lands on the table rail on many tables.
local PILE_FORWARD = 12   -- world units from the hand toward the table center
local PILE_SPACING = 3.2  -- gap between deck / commander / tokens

-- One line, private to the spawner: "Teysa Karlov: Aristocrats. <how to win>"
local function howToWinLine(deck)
  if deck.custom then return nil end
  local head = commanderText(deck)
  if deck.average then
    return head .. ': EDHREC average ' .. deck.average.label .. ' list, from ' .. deck.average.decks
      .. ' decks. The most-played cards, not one tuned deck: find the plan as you go.'
  end
  if deck.strategies and #deck.strategies > 0 then head = head .. ': ' .. tagList(deck.strategies) end
  if deck.how_to_win and deck.how_to_win ~= '' then return head .. '. ' .. deck.how_to_win end
  local bits = {}
  if deck.bracket then bits[#bits + 1] = 'Bracket ' .. deck.bracket .. ' (' .. (BRACKET_NAMES[deck.bracket] or '?') .. ')' end
  if deck.vibes and #deck.vibes > 0 then bits[#bits + 1] = tagList(deck.vibes):lower() end
  if #bits == 0 then return head .. '.' end
  return head .. '. ' .. table.concat(bits, ', ') .. '.'
end

-- Card piles already lying at a spot (decks/cards only; the table and mat don't count).
local function spotTaken(pos)
  local hits = Physics.cast({
    origin = { pos.x, pos.y + 4, pos.z }, direction = { 0, -1, 0 }, type = 3,
    size = { 2.6, 1, 3.6 }, max_distance = 8,
  })
  for _, h in ipairs(hits or {}) do
    local t = h.hit_object and h.hit_object.type
    if t == 'Deck' or t == 'Card' then return true end
  end
  return false
end

-- Spots other tablets (or this one) just spawned into. The piles take a frame
-- or two to exist for Physics.cast, so two spawns at the same moment would
-- otherwise pick the same spot and merge. Kept on the Global script so every
-- tablet on the table sees the others' claims.
local CLAIM_SECONDS = 5
local CLAIM_RADIUS = 2.5
local localClaims = {}   -- used when Global isn't reachable (headless tests)

local function readClaims()
  local ok, t = pcall(function() return Global.getTable('dpPileClaims') end)
  local claims = (ok and type(t) == 'table') and t or localClaims
  local fresh, cutoff = {}, now() - CLAIM_SECONDS
  for _, c in ipairs(claims) do
    if (c.t or 0) >= cutoff then fresh[#fresh + 1] = c end
  end
  return fresh
end

local function claimSpots(row)
  local claims = readClaims()
  for _, pos in ipairs(row) do claims[#claims + 1] = { x = pos.x, z = pos.z, t = now() } end
  localClaims = claims
  pcall(function() Global.setTable('dpPileClaims', claims) end)
end

local function claimed(pos, claims)
  for _, c in ipairs(claims) do
    local dx, dz = pos.x - c.x, pos.z - c.z
    if dx * dx + dz * dz < CLAIM_RADIUS * CLAIM_RADIUS then return true end
  end
  return false
end

local function flatDist2(a, b)
  local dx, dz = a.x - b.x, a.z - b.z
  return dx * dx + dz * dz
end

-- Hand positions of the other seated players: piles must stay nearer to the
-- spawner's own hand than to any of theirs.
local function otherHands(color, myHand)
  local hands = {}
  local ok, seated = pcall(getSeatedPlayers)
  for _, c in ipairs(ok and seated or {}) do
    if c ~= color and Player[c] then
      local okH, h = pcall(function() return Player[c].getHandTransform(1) end)
      -- A color sharing the spawner's hand zone isn't a neighbor.
      if okH and h and flatDist2(h.position, myHand) > 1 then hands[#hands + 1] = h.position end
    end
  end
  return hands
end

-- Positions for `count` piles in a row in front of the hand. If earlier piles
-- are still there, try a little to either side, then rows further toward the
-- table's center, but never into another seated player's area. Returns the
-- row and true, or the first row and false when nothing nearby is free.
local PILE_ROWS = { 0, 4.5, 9 }   -- extra distance forward for each fallback row
function freePileSlots(hand, count, color)
  count = math.max(count, 1)
  local claims, others = readClaims(), otherHands(color, hand.position)
  local first
  for _, ahead in ipairs(PILE_ROWS) do
    local width = count * PILE_SPACING + 1   -- one whole row to either side
    for _, shift in ipairs({ 0, width, -width }) do
      local row, clear = {}, true
      for i = 1, count do
        local offset = shift + (i - (count + 1) / 2) * PILE_SPACING
        local pos = hand.position + hand.forward * (PILE_FORWARD + ahead) + hand.right * offset
        row[i] = pos
        if clear then
          local mine = flatDist2(pos, hand.position)
          for _, o in ipairs(others) do
            if flatDist2(pos, o) <= mine then clear = false; break end
          end
        end
        if clear and (claimed(pos, claims) or spotTaken(pos)) then clear = false end
      end
      first = first or row
      if clear then return row, true end
    end
  end
  return first, false
end

-- After any successful spawn (importer or backup): memory, service log, and the
-- private ready message with the plan.
local function finishSpawn(deck, color)
  if not deck.custom then
    recordRecent(color, deck)
    logSpawn(color, deck)
    remindFeedback(color, deck)
    if ui.tab == 'recent' or filters.exclude then
      if filters.exclude then recompute(color) end
      render()
    end
  end

  -- Private to the player who spawned it (broadcasts also land in their chat log).
  broadcastToColor('Deck Picker: ' .. deck.name .. ' is ready.', color, Color.Green)
  local line = howToWinLine(deck)
  if line then
    broadcastToColor(line, color, C.blue)   -- private; also lands in the chat log, so no separate print
  end
  if deck.backup and deck.backup ~= '' then
    printToColor('Backup plan: ' .. deck.backup, color, C.gold)
  end
end

-- Where a spawn's piles go (importer and backup spawner alike), claimed for
-- other tablets. Room was checked before the deck was built; if the area
-- filled up meanwhile, drop the piles a little above the first row.
local function pilePositions(hand, count, color)
  local slots, room = freePileSlots(hand, count, color)
  if not room then
    for i = 1, #slots do slots[i] = slots[i] + Vector(0, 2, 0) end
    broadcastToColor('Deck Picker: your area filled up while the deck was being built, so it landed on '
      .. 'earlier piles. Check that nothing merged.', color, Color.Yellow)
  end
  claimSpots(slots)
  return slots
end

function onImporterResponse(req, deck, color, hand)
  if req.error ~= nil then
    local msg = tostring(req.error)
    if req.text and req.text:find('"error"') then
      local ok, data = pcall(JSON.decode, req.text)
      if ok and data and data.error then msg = tostring(data.error) end
    end
    print('[DeckPicker] importer error for ' .. color .. ': ' .. tostring(req.error))
    fallbackSpawn(deck, color, hand, 'importer error: ' .. msg)
    return
  end

  local issues, objects = {}, {}
  for _, line in ipairs(splitLines(req.text or '')) do
    if line:match('^{"error":') then
      local ok, data = pcall(JSON.decode, line)
      issues[#issues + 1] = ok and data.error or line
    else
      objects[#objects + 1] = line
    end
  end
  -- Lay the piles out in a row (deck, commander, tokens, in the server's order).
  local spawned = #objects
  local slots = pilePositions(hand, spawned, color)
  for i, line in ipairs(objects) do
    local pos = slots[i]
    spawnObjectJSON({ json = line, position = { pos.x, pos.y - 1, pos.z } })
  end

  print(string.format('[DeckPicker] spawned %d objects, %d issues%s', spawned, #issues,
    #issues > 0 and (': ' .. table.concat(issues, ', ')) or ''))
  if spawned == 0 then
    fallbackSpawn(deck, color, hand, 'the importer sent no cards'
      .. (#issues > 0 and (' (' .. table.concat(issues, ', '):sub(1, 120) .. ')') or ''))
    return
  end
  if #issues > 0 then
    broadcastToColor('Deck Picker: some cards had problems: ' .. table.concat(issues, ', '), color, Color.Red)
  end
  finishSpawn(deck, color)
end

-- ---------------------------------------------------------------- Backup spawner

-- When the importer fails, times out or sends nothing, the tablet builds the deck
-- itself (SPEC §3). Each card is its own CustomDeck on a 1x1 sheet, with its image
-- from the img.klrmngr.com mirror of Scryfall's images (never Scryfall itself);
-- a double-faced card gets its back face as a second state; tokens go in a third
-- pile. The card objects follow the MIT-licensed spawn code of Card Importer
-- (github.com/MrVokerr/tts-card-importer, Copyright (c) 2026 Vokerr).
--
-- Card identity comes from dist/cards.txt (runner/cards.py): one line per card
-- name in our lists, "name<TAB>scryfall id<TAB>flags<TAB>token ids[<TAB>back face]", fetched once
-- per session and searched with plain string finds.
local BACKUP = {
  url = 'https://raw.githubusercontent.com/ZTGallagher/tts-deckpicker/main/dist/cards.txt',
  image = 'https://img.klrmngr.com/display/',
  -- Generic MTG card back, the one Card Importer uses.
  back = 'https://steamusercontent-a.akamaihd.net/ugc/1647720103762682461/35EF6E87970E2A5D6581E7D96A99F8A575B7A15F/',
  backKey = 1000,      -- CustomDeck key offset for back faces (state 2)
  maxTokens = 40,
  text = nil,          -- cards.txt once fetched
  lower = nil,         -- the same, lowercased, for case-insensitive finds
  waiting = nil,       -- callbacks while the fetch is in flight
  last = nil,          -- summary of the last backup spawn (dpLastBackupSpawn)
}

-- Fetches cards.txt once; calls cb(true) or cb(false, reason).
function BACKUP.load(cb)
  if BACKUP.text then return cb(true) end
  if BACKUP.waiting then BACKUP.waiting[#BACKUP.waiting + 1] = cb; return end
  BACKUP.waiting = { cb }
  WebRequest.get(BACKUP.url, function(req)
    if not req.is_done and req.error == nil then return end
    local waiting = BACKUP.waiting
    BACKUP.waiting = nil
    local text = req.text or ''
    local okText = req.error == nil and not (req.response_code and req.response_code >= 400)
      and text:find('^# Deck Picker card table') ~= nil
    if okText then
      BACKUP.text = '\n' .. text
      BACKUP.lower = BACKUP.text:lower()
    end
    for _, f in ipairs(waiting) do
      f(okText, okText and nil or ('card table: ' .. tostring(req.error or req.response_code or 'unreadable')))
    end
  end)
end

local function splitTabs(line)
  local out = {}
  for f in (line .. '\t'):gmatch('([^\t]*)\t') do out[#out + 1] = f end
  return out
end

-- The fields of the table line starting with `key` .. TAB, or nil.
function BACKUP.line(key)
  local t = BACKUP.text
  local needle = '\n' .. key .. '\t'
  local a = t:find(needle, 1, true)
  if not a then a = BACKUP.lower:find(needle:lower(), 1, true) end
  if not a then return nil end
  local e = t:find('\n', a + 1, true) or (#t + 1)
  return splitTabs(t:sub(a + 1, e - 1))
end

local function uuid(hex)
  return hex:sub(1, 8) .. '-' .. hex:sub(9, 12) .. '-' .. hex:sub(13, 16) .. '-' .. hex:sub(17, 20) .. '-' .. hex:sub(21)
end

-- A card by list name: { name, id, dfc, back = back face name, tokens = {hex ids} }, or nil.
function BACKUP.card(name)
  local f = BACKUP.line(name)
  if not f then
    -- Pasted lists may carry "(SET) 123" or foil marks after the name.
    local bare = name:gsub('%s+%*%a%*$', ''):gsub('%s+%(%w+%)%s*%S*$', '')
    if bare ~= name then f = BACKUP.line(bare) end
    -- "Front // Back" written out where our lists have just the front.
    if not f and bare:find(' // ', 1, true) then f = BACKUP.line(bare:match('^(.-) // ')) end
  end
  if not f or not f[2] or #f[2] ~= 32 then return nil end
  local tokens = {}
  for h in (f[4] or ''):gmatch('%x+') do tokens[#tokens + 1] = h end
  return { name = f[1], id = uuid(f[2]), dfc = (f[3] or ''):find('d', 1, true) ~= nil, tokens = tokens,
    back = f[5] ~= '' and f[5] or nil }
end

function BACKUP.token(hex)
  local f = BACKUP.line('*' .. hex)
  if not f then return nil end
  return { name = f[2] or 'Token', id = uuid(hex), dfc = (f[3] or ''):find('d', 1, true) ~= nil }
end

-- "Commander / Deck" sections of an importer-format list.
function BACKUP.parse(list)
  local commanders, main, section = {}, {}, 'deck'
  for raw in (list .. '\n'):gmatch('([^\n]*)\n') do
    local line = raw:gsub('\r', ''):match('^%s*(.-)%s*$')
    local head = line:lower():gsub(':$', '')
    if head == 'commander' or head == 'commanders' then section = 'commander'
    elseif head == 'deck' or head == 'main' or head == 'mainboard' then section = 'deck'
    elseif head == 'sideboard' or head == 'maybeboard' or head == 'considering' then section = 'skip'
    else
      local qty, name = line:match('^(%d+)x?%s+(.+)$')
      if qty and section ~= 'skip' then
        local into = section == 'commander' and commanders or main
        into[#into + 1] = { name = name, qty = tonumber(qty) }
      end
    end
  end
  return commanders, main
end

local function unitTransform()
  return { posX = 0, posY = 0, posZ = 0, rotX = 0, rotY = 0, rotZ = 0, scaleX = 1, scaleY = 1, scaleZ = 1 }
end

function BACKUP.imageUrl(id, side)
  return BACKUP.image .. side .. '/' .. id:sub(1, 1) .. '/' .. id:sub(2, 2) .. '/' .. id .. '.webp'
end

-- One card's spawn data. `key` is its CustomDeck number (one 1x1 sheet per card).
function BACKUP.cardData(card, key)
  local front, back = card.name, card.name
  local a, b = card.name:match('^(.-) // (.+)$')
  if a then front, back = a, b end
  back = card.back or back
  local function face(k, url, nickname)
    return {
      Name = 'Card', Nickname = nickname, Transform = unitTransform(), CardID = k * 100,
      CustomDeck = { [k] = { FaceURL = url, BackURL = BACKUP.back, NumWidth = 1, NumHeight = 1,
        BackIsHidden = true, UniqueBack = false, Type = 0 } },
    }
  end
  local data = face(key, BACKUP.imageUrl(card.id, 'front'), card.dfc and front or card.name)
  if card.dfc then
    data.States = { [2] = face(key + BACKUP.backKey, BACKUP.imageUrl(card.id, 'back'), back) }
  end
  return data
end

-- A pile from card data: the card itself when there is one, else a Deck.
function BACKUP.pile(cards, nickname)
  if #cards == 1 then return cards[1] end
  local deck = { Name = 'Deck', Nickname = nickname, Transform = unitTransform(),
    DeckIDs = {}, CustomDeck = {}, ContainedObjects = {} }
  for i, c in ipairs(cards) do
    deck.DeckIDs[i] = c.CardID
    for k, v in pairs(c.CustomDeck) do deck.CustomDeck[k] = v end
    deck.ContainedObjects[i] = c
  end
  return deck
end

-- Spawn data for a whole list: { deck=, commanders=, tokens=, missing = {names}, count = cards }.
function BACKUP.build(list, deckName)
  local commanders, main = BACKUP.parse(list)
  local key, missing, count = 0, {}, 0
  local tokenIds, tokenSeen = {}, {}
  local function cardsFor(entries)
    local out = {}
    for _, e in ipairs(entries) do
      local card = BACKUP.card(e.name)
      if not card then
        missing[#missing + 1] = e.name
      else
        key = key + 1
        for _ = 1, e.qty do
          out[#out + 1] = BACKUP.cardData(card, key)
          count = count + 1
        end
        for _, t in ipairs(card.tokens) do
          if not tokenSeen[t] then tokenSeen[t] = true; tokenIds[#tokenIds + 1] = t end
        end
      end
    end
    return out
  end
  local cmdCards = cardsFor(commanders)
  local mainCards = cardsFor(main)
  local tokenCards = {}
  for i, hex in ipairs(tokenIds) do
    if i > BACKUP.maxTokens then break end
    local t = BACKUP.token(hex)
    if t then
      key = key + 1
      tokenCards[#tokenCards + 1] = BACKUP.cardData(t, key)
    end
  end
  return {
    deck = #mainCards > 0 and BACKUP.pile(mainCards, deckName) or nil,
    commanders = #cmdCards > 0 and BACKUP.pile(cmdCards, 'Commander') or nil,
    tokens = #tokenCards > 0 and BACKUP.pile(tokenCards, 'Tokens') or nil,
    missing = missing, count = count, mainCount = #mainCards, commanderCount = #cmdCards,
    tokenCount = #tokenCards,
  }
end

-- Builds and spawns `deck` without the importer, in the importer's pile spots.
function fallbackSpawn(deck, color, hand, reason)
  busy = true
  print('[DeckPicker] backup spawner for ' .. color .. ': ' .. tostring(reason))
  printToColor('Deck Picker: the deck importer is unavailable (' .. tostring(reason)
    .. '), so the backup spawner is building this deck.', color, Color.Yellow)
  BACKUP.load(function(ok, err)
    if not ok then
      busy = false
      broadcastToColor('Deck Picker: could not spawn the deck: the importer and the backup spawner both failed ('
        .. tostring(err) .. '). Try again in a minute.', color, Color.Red)
      return
    end
    local list = deckList(deck)
    local okBuild, built = pcall(BACKUP.build, list or '', deck.name)
    if not okBuild or not built or built.count == 0 then
      busy = false
      log('[DeckPicker] backup spawner failed: ' .. tostring(built))
      broadcastToColor('Deck Picker: the backup spawner could not build ' .. tostring(deck.name) .. '.', color, Color.Red)
      return
    end
    -- Same row as the importer's piles: deck, commander(s), tokens.
    local piles = {}
    if built.deck then piles[#piles + 1] = { data = built.deck, faceDown = true } end
    if built.commanders then piles[#piles + 1] = { data = built.commanders } end
    if built.tokens then piles[#piles + 1] = { data = built.tokens } end
    local slots = pilePositions(hand, #piles, color)
    local yaw = (hand.rotation and hand.rotation.y or 0) + 180
    for i, p in ipairs(piles) do
      local pos = slots[i]
      spawnObjectData({ data = p.data, position = { pos.x, pos.y - 1, pos.z },
        rotation = { 0, yaw, p.faceDown and 180 or 0 } })
    end
    BACKUP.last = { deck = deck.id, reason = reason, cards = built.count, main = built.mainCount,
      commanders = built.commanderCount, tokens = built.tokenCount, missing = built.missing, piles = #piles }
    busy = false
    printToColor('Deck Picker: built by the backup spawner (' .. built.count .. ' cards'
      .. (built.tokenCount > 0 and (', ' .. built.tokenCount .. ' tokens') or '') .. ').', color, { 0.8, 0.8, 0.8 })
    if #built.missing > 0 then
      broadcastToColor('Deck Picker: the backup spawner could not find ' .. #built.missing .. ' card'
        .. (#built.missing == 1 and '' or 's') .. ': ' .. table.concat(built.missing, ', '), color, Color.Red)
    end
    finishSpawn(deck, color)
  end)
end

-- Test hooks (tools/tts.py call ...):
--   dpForceFallback {on = true}       skip the importer: every spawn uses the backup spawner
--                   {on = false, timeout = 0.5}   or: ask the importer but give up after 0.5 s
--   dpSetCardsUrl {url = '...'}       read the card table from elsewhere (a local server)
--   dpLastBackupSpawn                 what the last backup spawn built
--   dpBackupBuild {list = '...'}     build a list without spawning (card table must be loaded)
function dpForceFallback(params)
  spawnState.force = not (params and params.on == false)
  if params and tonumber(params.timeout) then spawnState.timeout = tonumber(params.timeout) end
  return spawnState.force
end

function dpSetCardsUrl(params)
  if params and params.url then BACKUP.url = params.url; BACKUP.text, BACKUP.lower = nil, nil end
  return BACKUP.url
end

function dpLastBackupSpawn()
  return BACKUP.last
end

-- Builds (without spawning) a list with the loaded card table: counts and missing names.
function dpBackupBuild(params)
  if not BACKUP.text then return nil end
  local b = BACKUP.build(params.list or '', 'test')
  return { count = b.count, main = b.mainCount, commanderCount = b.commanderCount,
    tokens = b.tokenCount, missing = b.missing }
end

-- ---------------------------------------------------------------- Loading

-- Remote data arrives as one big string. A single gmatch pass splits it into
-- lines; a coroutine then decodes LINES_PER_FRAME deck lines per frame so the
-- game never stalls. Jobs run one at a time.
local LINES_PER_FRAME = 5
local jobs, jobRunning = {}, false

-- Testing: the background parse queue (downloads waiting to be read).
function dpJobs()
  local urls = {}
  for i, j in ipairs(jobs) do urls[i] = j.url end
  return { running = jobRunning, queued = urls }
end

local function runNextJob()
  if jobRunning or #jobs == 0 then return end
  jobRunning = true
  startLuaCoroutine(self, 'dpParseCoroutine')
end

local function parseJob(job)
  local items, bad, t0 = {}, 0, os.clock()
  local lines = {}
  for line in job.text:gmatch('[^\r\n]+') do lines[#lines + 1] = line end
  job.text = nil
  local t1 = os.clock()
  local samples = {}
  for i, line in ipairs(lines) do
    local l = line:match('^%s*(%b{})%s*,?%s*$')
    local d = l and jsonDecode(l)
    if type(d) == 'table' and (d.id or d.name) then
      items[#items + 1] = d
    elseif not line:match('^%s*[%[%]]%s*$') then   -- the array's own brackets aren't entries
      bad = bad + 1
      if #samples < 3 then samples[#samples + 1] = (l and 'undecodable: ' or 'unmatched: ') .. line:sub(1, 90) end
    end
    if i % LINES_PER_FRAME == 0 then coroutine.yield(0) end
  end
  log(string.format('[DeckPicker] %s: %d entries, %d bad lines (split %.2fs, decode %.2fs cpu)',
    job.url, #items, bad, t1 - t0, os.clock() - t1))
  for _, sample in ipairs(samples) do log('[DeckPicker]   bad line ' .. sample) end
  if #items == 0 then
    log('[DeckPicker] ' .. job.url .. ': no deck lines found (needs one deck object per line)')
  else
    job.onItems(items)
  end
end

function dpParseCoroutine()
  local job = table.remove(jobs, 1)
  if job then
    local ok, err = pcall(parseJob, job)
    if not ok then log('[DeckPicker] parsing ' .. tostring(job.url) .. ' failed: ' .. tostring(err)) end
  end
  jobRunning = false
  runNextJob()
  return 1
end

local function fetchLines(url, onItems)
  if not url or url == '' then return end
  WebRequest.get(url, function(req)
    if not req.is_done and req.error == nil then return end
    if req.error ~= nil or (req.response_code and req.response_code >= 400) then
      log('[DeckPicker] ' .. url .. ' unavailable (' .. tostring(req.error or req.response_code) .. ')')
      return
    end
    jobs[#jobs + 1] = { url = url, text = req.text or '', onItems = onItems }
    runNextJob()
  end)
end

-- Fetches the published data version; downloads the data only if it differs
-- from what this tablet has, and applies it only if every file arrives whole.
function checkOnlineData()
  WebRequest.get(VERSION_URL, function(req)
    if not req.is_done and req.error == nil then return end
    if req.error ~= nil or (req.response_code and req.response_code >= 400) then
      log('[DeckPicker] online data check skipped (' .. tostring(req.error or req.response_code) .. ')')
      return
    end
    local ok, info = pcall(JSON.decode, req.text or '')
    if not ok or type(info) ~= 'table' or type(info.version) ~= 'string' then
      log('[DeckPicker] online data check: unreadable version.json')
      return
    end
    if type(info.chart) == 'string' and info.chart:match('^https://') then drawBracketChart(info.chart) end
    if info.version == dataVersion then return end
    log('[DeckPicker] online data ' .. info.version .. ' differs from built-in ' .. dataVersion .. ': updating')
    local got = {}
    local function apply()
      if not (got.decks and got.precons and got.avg) then return end
      if #got.decks ~= tonumber(info.decks) or #got.precons ~= tonumber(info.precons) then
        log(string.format('[DeckPicker] online data incomplete (%d/%s decks, %d/%s precons): keeping built-in',
          #got.decks, tostring(info.decks), #got.precons, tostring(info.precons)))
        return
      end
      local avg = {}
      for _, e in ipairs(got.avg) do
        if e.id and e.slug and type(e.lists) == 'table' then avg[e.id] = { e.slug, e.lists } end
      end
      if ingest({ decks = got.decks, precons = got.precons, avg = avg, version = info.version }, 'online', true) then
        log('[DeckPicker] now using online data ' .. info.version .. ': ' .. #pool .. ' decks')
        recompute(lastClicker)
        render()
      end
    end
    fetchLines(DATA_URL, function(items) got.decks = items; apply() end)
    fetchLines(PRECONS_URL, function(items) got.precons = items; apply() end)
    fetchLines(AVG_URL, function(items) got.avg = items; apply() end)
  end)
end

-- Feeds a JSON string (the deck-per-line format) through the same path as a
-- download. For testing: obj.call('dpIngestText', { text = ..., kind = 'decks' }).
function dpIngestText(params)
  local kind = params.kind or 'decks'
  jobs[#jobs + 1] = { url = 'test:' .. kind, text = params.text or '', onItems = function(items)
    if kind == 'precons' then
      if ingest({ precons = items }, dataSource) then render() end
    elseif ingest({ decks = items }, params.source or 'online') then
      print('[DeckPicker] loaded ' .. #pool .. ' decks')
      recompute(lastClicker)
      render()
    end
  end }
  runNextJob()
end

-- Object UI is sized in hundredths of the object's local size, stretched by its
-- scale. The tablet's scale (14.54 x 9.64) has the chart's aspect (1.51:1), so
-- a 100 x 100 image covers the underside exactly with no distortion.
local chartUrl = nil
drawBracketChart = function(url)
  url = url or BRACKET_CHART_URL
  if url == chartUrl then return end
  chartUrl = url
  self.UI.setCustomAssets({ { name = 'bracketChart', url = url } })
  self.UI.setXml([[<Image image="bracketChart" width="100" height="100" position="0 0 52" rotation="0 180 180" raycastTarget="false"/>]])
end

function onLoad(state)
  math.randomseed(math.floor(now()))
  drawBracketChart()
  restore(state)
  loadEmbedded()
  recompute(nil)
  render()

  checkOnlineData()
end

-- ---------------------------------------------------------------- Test API
-- For tools/tts.py: obj.call('dpClick', { fn = 'onColor_W', color = 'White' })
-- runs a click handler as if `color` pressed it, then returns dpState().

function dpState()
  local recent = {}
  for i, e in ipairs(recentFor(lastClicker or (getSeatedPlayers()[1]))) do
    if i > 5 then break end
    recent[#recent + 1] = e.id
  end
  local function keys(t)
    local out = {}
    for k, v in pairs(t) do if v then out[#out + 1] = tostring(k) end end
    table.sort(out)
    return table.concat(out, ',')
  end
  return {
    tab = ui.tab, chooser = ui.chooser, source = dataSource,
    pool = #pool, precons = #precons, matches = #matches, idx = matchIdx,
    current = current and current.id or nil, from = currentFrom,
    colors = keys(filters.colors) .. (filters.colorless and ' +C' or ''), mode = filters.mode,
    brackets = keys(filters.brackets), strategies = keys(filters.strategies), vibes = keys(filters.vibes),
    exclude = filters.exclude, buttons = #(self.getButtons() or {}), recent = recent,
    note = fallbackNote, cur_colors = current and current.colors or nil,
    cur_bracket = current and current.bracket or nil, load_s = loadSeconds,
  }
end

function dpClick(params)
  local fn = _G[params.fn]
  if type(fn) ~= 'function' then return { error = 'no function ' .. tostring(params.fn) } end
  fn(self, params.color or getSeatedPlayers()[1], params.alt or false)
  return dpState()
end

-- Every button label currently on the tablet (for checking layout text).
function dpLabels()
  local out = {}
  for _, b in ipairs(self.getButtons() or {}) do
    out[#out + 1] = b.click_function .. '=' .. b.label:gsub('\n', ' / ')
  end
  return out
end

-- The selected deck's list, decoded (checks the packed-list path without spawning).
function dpList(params)
  local list = deckList(current)
  return { id = current and current.id, lines = list and #splitLines(list) or 0,
    head = list and ((params and params.full) and list or list:sub(1, 200)) or nil }
end

-- Records the selected deck as spawned by `color` without calling the importer.
function dpRecordRecent(params)
  local color = params.color or getSeatedPlayers()[1]
  if current then recordRecent(color, current) end
  lastClicker = color
  recompute(color)
  render()
  return dpState()
end
