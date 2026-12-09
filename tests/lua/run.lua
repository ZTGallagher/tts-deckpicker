-- Headless tests for the Deck Picker tablet script.
--
--   luajit tests/lua/run.lua                 run all tests against dist/DeckPicker.json
--   luajit tests/lua/run.lua feedback        only tests whose name contains "feedback"
--
-- A full passing run also writes worker/test/fixtures/tablet-requests.json: the
-- exact bodies the tablet sends, which the worker's tests check against its
-- validator (worker/test/contract.test.ts). Commit it when it changes.
--
-- Run from the repo root. Each test gets a fresh tablet, loaded from the built
-- object (the exact script players get, embedded data included).

package.path = 'tests/lua/?.lua;' .. package.path
local stub = require('tts_stub')
local json = stub.json

local args = { ... }
local filter = args[1]

local function readFile(path)
  local f = assert(io.open(path, 'rb'), 'cannot open ' .. path)
  local s = f:read('*a')
  f:close()
  return s
end

local object = json.decode(readFile('dist/DeckPicker.json'))
local SOURCE = object.ObjectStates[1].LuaScript

-- A loaded tablet with onLoad run and its two startup downloads failed (offline).
local function tablet(state)
  local h = stub.load(SOURCE)
  h.env.onLoad(state)
  h.failAll('raw.githubusercontent.com')
  return h
end

-- ------------------------------------------------------------------ tiny test runner

local tests = {}
local function test(name, fn) tests[#tests + 1] = { name = name, fn = fn } end

local function fmt(v)
  if type(v) == 'string' then return string.format('%q', v) end
  if type(v) == 'table' then
    local ok, s = pcall(json.encode, v)
    return ok and s or tostring(v)
  end
  return tostring(v)
end
local function eq(actual, expected, what)
  if actual ~= expected then
    error(string.format('%s: expected %s, got %s', what or 'value', fmt(expected), fmt(actual)), 2)
  end
end
local function ok(cond, what) if not cond then error(what or 'assertion failed', 2) end end
local function has(haystack, needle, what)
  if not tostring(haystack):find(needle, 1, true) then
    error(string.format('%s: %s not found in %s', what or 'text', fmt(needle), fmt(haystack):sub(1, 400)), 2)
  end
end

local contract = {}   -- request bodies the worker's tests check against its validator

-- ------------------------------------------------------------------ tests

test('loads the embedded data', function()
  local h = tablet()
  local s = h.env.dpState()
  eq(s.pool, 2297, 'decks')
  eq(s.precons, 178, 'precons')
  eq(s.source, 'embedded', 'data source')
  ok(s.current, 'a deck is selected on load')
  ok(#h.buttons > 20, 'buttons drawn')
end)


-- Every subset of WUBRG, in WUBRG order ('' = colorless): the 32 identities.
local IDENTITIES = {}
for mask = 0, 31 do
  local id = ''
  for i, c in ipairs({ 'W', 'U', 'B', 'R', 'G' }) do
    if math.floor(mask / 2 ^ (i - 1)) % 2 == 1 then id = id .. c end
  end
  IDENTITIES[#IDENTITIES + 1] = id
end

-- Every button on screen must call a handler that exists.
local function checkHandlers(h, where)
  for _, b in ipairs(h.buttons) do
    ok(type(b.label) == 'string', where .. ': button without a label (' .. tostring(b.click_function) .. ')')
    if b.click_function ~= 'noop' then
      ok(type(h.env[b.click_function]) == 'function',
        where .. ': button "' .. b.label .. '" calls missing handler ' .. tostring(b.click_function))
    end
  end
  for _, i in ipairs(h.inputs) do
    ok(type(h.env[i.input_function]) == 'function', where .. ': input calls missing ' .. tostring(i.input_function))
  end
end

local decksById
local function deckData()
  if not decksById then
    decksById = {}
    for _, d in ipairs(json.decode(readFile('data/decks.json'))) do decksById[d.id] = d end
  end
  return decksById
end

-- A pool deck matching `pred(deck)`, by the committed data.
local function findDeck(pred)
  local ids = {}
  for id in pairs(deckData()) do ids[#ids + 1] = id end
  table.sort(ids)
  for _, id in ipairs(ids) do
    if pred(deckData()[id]) then return deckData()[id] end
  end
end

local function select(h, id)
  eq(h.env.dpSelectId({ id = id }), id, 'selected deck')
end

-- Spawn the current deck as `color` and answer the importer with `objects` piles.
local function spawn(h, color, objects)
  h.click('onSpawnClicked', color)
  local req = h.find('importer.rikrassen.com')
  ok(req, 'spawn calls the importer')
  local lines = {}
  for i = 1, objects or 3 do lines[i] = '{"Name":"Deck","n":' .. i .. '}' end
  h.respond(req, 200, table.concat(lines, '\n'))
  return req
end

test('every identity x bracket cell finds an exact deck', function()
  local h = tablet()
  local bad = {}
  for _, id in ipairs(IDENTITIES) do
    for b = 1, 5 do
      h.click('onResetFilters')
      if id == '' then h.click('onColor_C') end
      for c in id:gmatch('.') do h.click('onColor_' .. c) end
      h.click('onBracket_' .. b)
      local s = h.env.dpState()
      local cell = (id == '' and 'C' or id) .. b
      if not s.current then bad[#bad + 1] = cell .. ':none'
      elseif s.note then bad[#bad + 1] = cell .. ':fallback'
      elseif s.cur_colors ~= id or s.cur_bracket ~= b then bad[#bad + 1] = cell .. ':wrong' end
    end
  end
  eq(#bad, 0, 'cells without an exact deck (' .. table.concat(bad, ' ') .. ')')
end)

test('every button calls a real handler, on every screen', function()
  local h = tablet()
  checkHandlers(h, 'picker')
  h.click('onOpen_strategies'); checkHandlers(h, 'strategies chooser')
  h.click('onChooserDone')
  h.click('onOpen_vibes'); checkHandlers(h, 'vibes chooser')
  h.click('onChooserDone')
  for _, tab in ipairs({ 'precons', 'recent', 'feedback', 'picker' }) do
    h.click('onTab_' .. tab); checkHandlers(h, tab .. ' tab')
  end
  local d = findDeck(function(x) return x.bracket == 3 end)
  select(h, d.id)
  h.click('onOpenAverage'); checkHandlers(h, 'average chooser')
end)

test('reroll and next/prev stay inside the filters', function()
  local h = tablet()
  h.click('onResetFilters')
  h.click('onColor_B'); h.click('onColor_R'); h.click('onBracket_3')
  local seen = {}
  for _, fn in ipairs({ 'onReroll', 'onNext', 'onNext', 'onPrev', 'onReroll' }) do
    h.click(fn)
    local s = h.env.dpState()
    eq(s.cur_colors, 'BR', fn .. ' colors')
    eq(s.cur_bracket, 3, fn .. ' bracket')
    seen[s.current] = true
  end
  local n = 0
  for _ in pairs(seen) do n = n + 1 end
  ok(n > 1, 'moving through matches shows more than one deck')
end)

test('every deck list decodes to a legal 100-card deck', function()
  local h = tablet()
  local bad = {}
  for id in pairs(deckData()) do
    h.env.dpSelectId({ id = id })
    local list = h.env.dpList({ full = true }).head or ''
    local cards = 0
    for n in list:gmatch('%f[%d](%d+) [^\n]+') do cards = cards + tonumber(n) end
    if cards ~= 100 then bad[#bad + 1] = id .. '=' .. cards end
  end
  table.sort(bad)
  eq(#bad, 0, 'decks that are not 100 cards (' .. table.concat(bad, ' ', 1, math.min(#bad, 10)) .. ')')
end)

test('spawn: one private ready message, plan line, service log, reminder', function()
  local h = tablet()
  local d = findDeck(function(x) return x.bracket == 2 end)
  select(h, d.id)
  local req = spawn(h, 'White', 3)
  local body = json.decode(req.body)
  ok(#body.data > 200, 'deck list sent to the importer')
  eq(#h.spawned, 3, 'piles spawned')

  local chat = h.chat('White')
  local ready = 0
  for _, m in ipairs(chat) do if m:find('is ready', 1, true) then ready = ready + 1 end end
  eq(ready, 1, 'ready messages')
  eq(#h.chat('Red'), 0, 'messages to other players')
  eq(#h.chat('all'), 0, 'messages to everyone')

  local log = h.find('/spawn')
  ok(log, 'spawn logged to the feedback service')
  local sent = json.decode(log.body)
  eq(sent.steam_id, '76561198000000001', 'steam id')
  eq(sent.deck.id, d.id, 'logged deck')
  contract.spawn = sent
  h.respond(log, 201, { ok = true })

  local before = #h.chat('White')
  h.advance(1799)
  eq(#h.chat('White'), before, 'no reminder before 30 minutes')
  h.advance(2)
  eq(#h.chat('White'), before + 1, 'one reminder after 30 minutes')
  has(h.chat('White')[before + 1], 'Feedback tab', 'reminder')
end)

test('spawn: Bracket 1 decks show their backup plan', function()
  local htw = json.decode(readFile('data/how_to_win.json'))
  local d = findDeck(function(x) return x.bracket == 1 and type(htw[x.id]) == 'table' and htw[x.id].backup end)
  ok(d, 'a Bracket 1 deck with a backup plan exists')
  local h = tablet()
  select(h, d.id)
  spawn(h, 'White')
  local all = table.concat(h.chat('White'), '\n')
  has(all, 'Backup plan: ' .. htw[d.id].backup, 'chat')
end)

test('spawn: a hot-seat player is not logged to the service', function()
  local h = tablet()
  spawn(h, 'Red')
  eq(h.find('/spawn'), nil, 'spawn log request')
  ok(#h.chat('Red') > 0, 'the hot-seat player still gets messages')
end)

-- ------------------------------------------------------------------ backup spawner

local CARDS_TXT
local function cardsText()
  CARDS_TXT = CARDS_TXT or readFile('dist/cards.txt')
  return CARDS_TXT
end

-- Answers the backup spawner's card-table download.
local function serveCards(h)
  local req = h.find('/dist/cards.txt')
  ok(req, 'backup spawner fetches the card table')
  h.respond(req, 200, cardsText())
end

-- Every card in a spawned pile (a Card, or a Deck's contained cards).
local function pileCards(p)
  local d = p.data
  if d.Name == 'Card' then return { d } end
  return d.ContainedObjects
end

-- Checks the structure of every card object; returns the number of cards.
local function checkPile(p, what)
  local d = p.data
  ok(d, what .. ': spawned with spawnObjectData')
  local cards = pileCards(p)
  if d.Name == 'Deck' then
    eq(#d.DeckIDs, #cards, what .. ': DeckIDs')
    for i, c in ipairs(cards) do
      eq(d.DeckIDs[i], c.CardID, what .. ': DeckIDs order')
      local key = c.CardID / 100
      ok(d.CustomDeck[key], what .. ': deck lists CustomDeck ' .. key)
    end
  end
  for _, c in ipairs(cards) do
    eq(c.Name, 'Card', what .. ': object type')
    local key = c.CardID / 100
    local cd = c.CustomDeck[key]
    ok(cd, what .. ': card has its own CustomDeck')
    eq(cd.NumWidth, 1, what .. ': 1x1 sheet')
    eq(cd.NumHeight, 1, what .. ': 1x1 sheet')
    ok(cd.FaceURL:match('^https://img%.klrmngr%.com/display/front/%x/%x/%x+%-%x+%-%x+%-%x+%-%x+%.webp$'),
      what .. ': front image URL ' .. cd.FaceURL)
    ok(not cd.FaceURL:find('scryfall', 1, true), what .. ': never Scryfall')
    ok(cd.BackURL:find('^https://'), what .. ': card back')
    if c.States then
      local b = c.States[2]
      ok(b, what .. ': back face is state 2')
      local bcd = b.CustomDeck[b.CardID / 100]
      ok(bcd and bcd.FaceURL:find('/display/back/', 1, true), what .. ': back face image')
      ok(b.Nickname ~= c.Nickname, what .. ': back face has its own name (' .. c.Nickname .. ')')
    end
  end
  return #cards
end

-- A backup spawn of the current deck; returns the spawned piles and the summary.
local function backupPiles(h)
  local piles = {}
  for _, p in ipairs(h.spawned) do if p.data then piles[#piles + 1] = p end end
  return piles, h.env.dpLastBackupSpawn()
end

test('backup: importer error spawns the deck itself, privately noted', function()
  local h = tablet()
  local d = findDeck(function(x) return x.bracket == 2 and #x.commanders == 1 end)
  select(h, d.id)
  h.click('onSpawnClicked', 'White')
  h.respond(h.find('importer.rikrassen.com'), 500, '{"error":"server sad"}')
  eq(#h.spawned, 0, 'nothing spawned before the card table arrives')
  serveCards(h)
  local piles, last = backupPiles(h)
  ok(last, 'backup summary')
  eq(#last.missing, 0, 'cards not found (' .. table.concat(last.missing, ', ') .. ')')
  eq(last.cards, 100, 'cards incl. commander')
  ok(#piles >= 2, 'deck and commander piles')
  eq(checkPile(piles[1], 'deck'), 99, 'main deck')
  eq(piles[1].rotation[3], 180, 'main deck face down')
  eq(checkPile(piles[2], 'commander'), 1, 'commander pile')
  eq(piles[2].data.Nickname, d.commanders[1], 'commander card name')
  if piles[3] then checkPile(piles[3], 'tokens') end

  local chat = table.concat(h.chat('White'), '\n')
  has(chat, 'backup spawner', 'private note')
  has(chat, 'server sad', 'the importer error is passed on')
  has(chat, 'is ready', 'ready message')
  eq(#h.chat('Red'), 0, 'messages to other players')
  eq(#h.chat('all'), 0, 'messages to everyone')
  ok(h.find('/spawn'), 'spawn logged like any other')
  h.click('onSpawnClicked', 'White')
  ok(h.find('importer.rikrassen.com'), 'the next spawn tries the importer again')
end)

test('backup: double-faced cards get their back face as a state; tokens spawn', function()
  local h = tablet()
  -- A deck with a transform/MDFC card and a token maker, by the card table.
  local dfc, tok = {}, {}
  for line in cardsText():gmatch('[^\n]+') do
    local name, _, flags, tokens = line:match('^([^*#][^\t]*)\t(%x+)\t(%a*)\t([^\t]*)')
    if name and flags == 'd' then dfc[name] = true end
    if name and tokens ~= '' then tok[name] = true end
  end
  local d = findDeck(function(x)
    local hasD, hasT = false, false
    for n in x.list:gmatch('\n%d+ ([^\n]+)') do hasD = hasD or dfc[n]; hasT = hasT or tok[n] end
    return hasD and hasT and #x.commanders == 1
  end)
  ok(d, 'a deck with a double-faced card and a token maker')
  h.env.dpForceFallback({ on = true })
  select(h, d.id)
  h.click('onSpawnClicked', 'White')
  eq(h.find('importer.rikrassen.com'), nil, 'forced: importer skipped')
  serveCards(h)
  local piles, last = backupPiles(h)
  eq(last.cards, 100, 'cards')
  eq(#piles, 3, 'deck, commander, tokens')
  local states = 0
  for i = 1, 2 do
    for _, c in ipairs(pileCards(piles[i])) do if c.States then states = states + 1 end end
  end
  ok(states >= 1, 'a double-faced card has two states')
  ok(checkPile(piles[3], 'tokens') >= 1, 'token pile')
  eq(piles[3].rotation[3], 0, 'tokens face up')
  has(table.concat(h.chat('White'), '\n'), 'forced for testing', 'reason')
end)

test('backup: no answer in time, or an empty answer, also falls back', function()
  local h = tablet()
  h.click('onSpawnClicked', 'White')
  local imp = h.find('importer.rikrassen.com')
  h.advance(39)
  eq(h.find('/dist/cards.txt'), nil, 'still waiting for the importer')
  h.advance(2)
  serveCards(h)
  local piles = backupPiles(h)
  ok(#piles >= 2, 'backup piles after the timeout')
  local n = #h.spawned
  h.respond(imp, 200, '{"Name":"Deck"}')
  eq(#h.spawned, n, 'a late importer answer is ignored')

  local h2 = tablet()
  h2.click('onSpawnClicked', 'White')
  h2.respond(h2.find('importer.rikrassen.com'), 200, '{"error":"Card not found: X"}')
  serveCards(h2)
  local after = #backupPiles(h2)
  ok(after >= 2, 'backup piles after an answer with no cards')
  h2.advance(60)
  eq(h2.find('/dist/cards.txt'), nil, 'no second backup run from the timeout')
  eq(#backupPiles(h2), after, 'the timeout does nothing after an answer')
end)

test('backup: precons and EDHREC average decks', function()
  local h = tablet()
  h.env.dpForceFallback({ on = true })
  local p = json.decode(readFile('data/precons.json')).decks[1]
  local id = h.env.dpSelectId({ id = p.id })
  ok(id, 'precon selected')
  h.click('onSpawnClicked', 'White')
  serveCards(h)
  local _, last = backupPiles(h)
  eq(#last.missing, 0, 'precon cards not found')
  eq(last.cards, 100, 'precon cards')

  local index = json.decode(readFile('dist/avg/index.json'))
  local d = findDeck(function(x)
    local names = {}
    for i, n in ipairs(x.commanders or {}) do names[i] = n end
    table.sort(names)
    return index[table.concat(names, ' + ')] ~= nil
  end)
  select(h, d.id)
  h.click('onOpenAverage', 'White')
  h.click('onAvg_B_1', 'White')
  local req = h.find('/avg/')
  local slug = req.url:match('/avg/(.-)%.json$')
  h.respond(req, 200, readFile('dist/avg/' .. slug .. '.json'))
  local n = #h.spawned
  h.click('onSpawnClicked', 'White')
  eq(h.find('/dist/cards.txt'), nil, 'card table fetched once per session')
  last = h.env.dpLastBackupSpawn()
  has(last.deck, 'avg/' .. slug, 'average deck spawned')
  eq(#last.missing, 0, 'average cards not found')
  eq(last.cards, 100, 'average deck cards')
  ok(#h.spawned > n, 'average piles spawned')
end)

test('backup: card table unreachable is reported and the tablet recovers', function()
  local h = tablet()
  h.click('onSpawnClicked', 'White')
  h.respond(h.find('importer.rikrassen.com'), 500, '{"error":"server sad"}')
  h.respond(h.find('/dist/cards.txt'), 404, 'Not Found')
  eq(#h.spawned, 0, 'piles spawned')
  has(table.concat(h.chat('White'), '\n'), 'both failed', 'error message')
  h.click('onSpawnClicked', 'White')
  ok(h.find('importer.rikrassen.com'), 'a second spawn is allowed after the failure')
end)

test('backup: list parsing handles pasted lists', function()
  local h = tablet()
  h.click('onSpawnClicked', 'White')   -- any spawn, to get the table loaded
  h.respond(h.find('importer.rikrassen.com'), 500, '')
  serveCards(h)
  local b = h.env.dpBackupBuild({ list = 'Commander:\n1 Teysa Karlov\n\nDeck\n1x Sol Ring\n2 Swamp (DMU) 271\n'
    .. '1 esika, god of the tree // the prismatic bridge\n1 Not A Real Card\n\nSideboard\n1 Plains\n' })
  eq(b.count, 5, 'cards built')
  eq(b.commanderCount, 1, 'commander')
  eq(#b.missing, 1, 'missing cards')
  eq(b.missing[1], 'Not A Real Card', 'missing name')
end)

test('recent decks survive save and load', function()
  local h = tablet()
  local d = findDeck(function(x) return x.bracket == 4 end)
  select(h, d.id)
  spawn(h, 'White')
  local saved = h.env.onSave()
  local h2 = tablet(saved)
  h2.env.lastClicker = 'White'
  h2.click('onTab_recent', 'White')
  has(h2.screen(), d.commanders[1], 'recent tab after reload')
end)

test('average: chooser, download, spawn', function()
  local index = json.decode(readFile('dist/avg/index.json'))
  local d = findDeck(function(x)
    local names = {}
    for i, n in ipairs(x.commanders or {}) do names[i] = n end
    table.sort(names)
    local e = index[table.concat(names, ' + ')]
    return e and #e[2] >= 3
  end)
  ok(d, 'a deck whose commander has average lists')
  local h = tablet()
  select(h, d.id)
  h.click('onOpenAverage', 'White')
  ok(h.label('onAvg_B_1'), 'average chooser shows options')
  h.click('onAvg_B_1', 'White')
  local req = h.find('/avg/')
  ok(req, 'average file requested')
  local slug = req.url:match('/avg/(.-)%.json$')
  h.respond(req, 200, readFile('dist/avg/' .. slug .. '.json'))
  local s = h.env.dpState()
  has(s.current, 'avg/' .. slug .. '/', 'selected average deck')
  spawn(h, 'White')
  has(table.concat(h.chat('White'), '\n'), 'EDHREC average', 'spawn message')
end)

test('average: a failed download says so and changes nothing', function()
  local h = tablet()
  local d = findDeck(function(x) return x.bracket == 3 end)
  select(h, d.id)
  h.click('onOpenAverage', 'White')
  if not h.label('onAvg_B_1') then return end   -- this deck has no averages
  h.click('onAvg_B_1', 'White')
  h.respond(h.find('/avg/'), 404, 'Not Found')
  eq(h.env.dpState().current, d.id, 'selection after a failed download')
  has(table.concat(h.chat('White'), '\n'), 'could not fetch', 'message')
end)

test('feedback: commander search finds what people type', function()
  local h = tablet()
  h.click('onTab_feedback', 'White')
  local cases = {
    { 'atraxa', 'Atraxa' }, { 'ur dragon', 'The Ur-Dragon' }, { 'ur-dragon', 'The Ur-Dragon' },
    { 'clavileno', 'Clavileño' }, { 'praetors voice', "Atraxa, Praetors' Voice" },
    { 'teysa', 'Teysa' }, { 'krenko mob', 'Krenko, Mob Boss' },
  }
  for _, c in ipairs(cases) do
    local names = h.env.dpFbSearch({ q = c[1] })
    ok(names[1], 'no results for ' .. c[1])
    has(names[1], c[2], 'top result for "' .. c[1] .. '"')
  end
  eq(#h.env.dpFbSearch({ q = 'a' }), 0, 'one letter returns nothing')
  eq(#h.env.dpFbSearch({ q = 'zzqxj' }), 0, 'nonsense returns nothing')
end)

test('feedback: server recent decks, rating form, send', function()
  local h = tablet()
  local d = findDeck(function(x) return x.bracket == 2 and #(x.vibes or {}) > 0 and #(x.strategies or {}) > 0 end)
  h.click('onTab_feedback', 'White')
  local req = h.find('/recent')
  ok(req, 'asks the service for recent decks')
  local body = json.decode(req.body)
  eq(body.steam_id, '76561198000000001', 'steam id')
  contract.recent = body
  h.respond(req, 200, { ok = true, recent = {
    { deck_id = d.id, name = d.name, commanders = d.commanders, bracket = d.bracket, colors = d.colors,
      spawned_at = '2026-12-01T20:00:00.000Z' },
  } })
  has(h.label('onRow_feedback_1') or '', d.commanders[1], 'server deck listed')
  checkHandlers(h, 'feedback list')

  h.click('onRow_feedback_1', 'White')
  checkHandlers(h, 'feedback form')
  h.click('onFbSend', 'White')
  has(h.screen() .. table.concat(h.logs, '\n'), '', 'form')   -- (nothing sent yet)
  eq(h.find('/feedback'), nil, 'an empty rating is not sent')

  h.click('onFbChoice_Powerforitsbracket_3', 'White')
  h.click('onFbChoice_Salttableannoyance_2', 'White')
  h.click('onFbChoice_Strategytagsright_1', 'White')
  h.click('onFbVibe_1', 'White')
  h.env.onFbNoteInput(nil, 'White', 'Fun deck "with quotes" \\ and a newline\nhere')
  h.click('onFbSend', 'White')
  local fb = h.find('/feedback')
  ok(fb, 'rating sent')
  local sent = json.decode(fb.body)
  eq(sent.deck_id, d.id, 'deck id')
  eq(sent.power, 'stronger', 'power')
  eq(sent.salt, 2, 'salt')
  eq(sent.strategy, 'yes', 'strategy')
  eq(sent.vibes[d.vibes[1]], true, 'first vibe')
  eq(sent.claimed.bracket, 2, 'claimed bracket')
  has(sent.data_version, 'd', 'data version')
  ok(sent.note:find('quotes', 1, true), 'note')
  contract.feedback = sent
  h.respond(fb, 201, { ok = true })
  has(h.screen(), 'Rate another deck', 'thanks screen')
end)

test('feedback: rate-limit and outdated replies are explained', function()
  for _, case in ipairs({ { 429, 'Already rated' }, { 426, 'out of date' }, { 500, 'Could not send' } }) do
    local h = tablet()
    local d = findDeck(function(x) return x.bracket == 3 end)
    select(h, d.id)
    spawn(h, 'White')
    h.click('onTab_feedback', 'White')
    h.respond(h.find('/recent'), 200, { ok = true, recent = {} })
    h.click('onRow_feedback_1', 'White')
    h.click('onFbChoice_Salttableannoyance_1', 'White')
    h.click('onFbSend', 'White')
    h.respond(h.find('/feedback'), case[1], { error = 'x' })
    has(h.screen(), case[2], 'reply ' .. case[1])
  end
end)

test('feedback: rate a commander when the deck is unknown', function()
  local h = tablet()
  h.click('onTab_feedback', 'White')
  h.respond(h.find('/recent'), 200, { ok = true, recent = {} })
  has(h.screen(), 'No recent decks', 'empty list message')
  h.click('onFbOther', 'White')
  eq(#h.inputs, 1, 'search box shown')
  h.env.onFbSearchInput(nil, 'White', 'ur dragon')
  checkHandlers(h, 'search results')
  has(h.label('onFbCmd_1'), 'The Ur-Dragon', 'first match')
  h.click('onFbCmd_1', 'White')
  checkHandlers(h, 'which deck')
  h.click('onFbNotSure', 'White')
  h.click('onFbChoice_Power_1', 'White')
  h.click('onFbChoice_Bracketitplayedat_3', 'White')
  h.click('onFbSend', 'White')
  local sent = json.decode(h.find('/feedback').body)
  eq(sent.deck_id, nil, 'deck id')
  eq(sent.deck.commanders[1], 'The Ur-Dragon', 'commander')
  eq(sent.deck.bracket, 3, 'bracket')
  eq(sent.power, 'weaker', 'power')
  contract.feedback_deckless = sent
  h.click('onFbBack', 'White')
end)

test('feedback: works offline from local memory, says it cannot send', function()
  local h = tablet()
  h.env.dpSetFeedbackBase({ url = '' })
  local d = findDeck(function(x) return x.bracket == 5 end)
  select(h, d.id)
  spawn(h, 'White')
  eq(h.find('/spawn'), nil, 'no service, no spawn log')
  h.click('onTab_feedback', 'White')
  eq(h.find('/recent'), nil, 'no service, no recent request')
  has(h.label('onRow_feedback_1') or '', d.commanders[1], 'local memory listed')
  has(h.screen(), "isn't set up", 'note')
  h.click('onRow_feedback_1', 'White')
  h.click('onFbChoice_Salttableannoyance_3', 'White')
  h.click('onFbSend', 'White')
  has(h.screen(), "can't be sent", 'send message')
end)

test('feedback: the service being down falls back to local memory', function()
  local h = tablet()
  local d = findDeck(function(x) return x.bracket == 1 end)
  select(h, d.id)
  spawn(h, 'White')
  h.click('onTab_feedback', 'White')
  h.respond(h.find('/recent'), 0, '')
  has(h.label('onRow_feedback_1') or '', d.commanders[1], 'local memory listed')
  has(h.screen(), "Couldn't reach", 'note')
end)

-- ------------------------------------------------------------------ run

local passed, failed = 0, 0
local t0 = os.clock()
for _, t in ipairs(tests) do
  if not filter or t.name:find(filter, 1, true) then
    local okRun, err = xpcall(t.fn, debug.traceback)
    if okRun then
      passed = passed + 1
      io.write('  ok    ', t.name, '\n')
    else
      failed = failed + 1
      io.write('  FAIL  ', t.name, '\n        ', tostring(err):gsub('\n', '\n        '), '\n')
    end
  end
end

if not filter and failed == 0 then
  -- The data version changes with every data refresh; pin it so the file
  -- only changes when the request shapes do.
  for _, body in pairs(contract) do
    if body.data_version then body.data_version = 'd0000000000' end
  end
  local path = 'worker/test/fixtures/tablet-requests.json'
  local f = io.open(path, 'rb')
  local old = f and f:read('*a')
  if f then f:close() end
  local new = json.encode(contract) .. '\n'
  if new ~= old then
    f = assert(io.open(path, 'wb'))
    f:write(new)
    f:close()
    io.write('updated ', path, ' (commit it)\n')
  end
end

io.write(string.format('%d passed, %d failed (%.1fs)\n', passed, failed, os.clock() - t0))
os.exit(failed == 0 and 0 or 1)
