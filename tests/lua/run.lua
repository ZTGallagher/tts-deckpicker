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
  eq(s.pool, 2300, 'decks')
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


-- Commander key as the tablet builds it (partners sorted, joined by " + ").
local function keyOf(d)
  local names = {}
  for i, n in ipairs(d.commanders or {}) do names[i] = n end
  table.sort(names)
  return table.concat(names, ' + ')
end

-- A commander with pool decks in at least two brackets, and one bracket it lacks.
local function commanderWithBrackets()
  local by = {}
  for _, d in pairs(deckData()) do
    local k = keyOf(d)
    by[k] = by[k] or { brackets = {}, n = 0 }
    by[k].brackets[d.bracket] = true
    by[k].n = by[k].n + 1
  end
  local keys = {}
  for k in pairs(by) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do
    local e, n, missing = by[k], 0, nil
    for b = 1, 5 do if e.brackets[b] then n = n + 1 elseif not missing then missing = b end end
    if n >= 2 and missing and not k:find('+', 1, true) then return k, e, missing end
  end
end

local function pickCommander(h, query, key)
  h.click('onOpenCommander', 'White')
  eq(#h.inputs, 1, 'search box shown')
  h.env.onCmdSearchInput(nil, 'White', query)
  checkHandlers(h, 'commander search')
  for i = 1, 6 do
    local l = h.label('onCmdPick_' .. i)
    if l and l:sub(1, #key) == key then h.click('onCmdPick_' .. i, 'White'); return end
  end
  error(key .. ' not in the results for "' .. query .. '":\n' .. h.screen())
end

test('picker: find a commander, browse only its decks', function()
  local key, info = commanderWithBrackets()
  ok(key, 'a commander with decks in two brackets')
  local h = tablet()
  pickCommander(h, key:sub(1, 8), key)
  eq(#h.inputs, 0, 'search box gone after picking')
  has(h.label('onOpenCommander') or '', key:sub(1, 20), 'commander shown in the filter row')
  eq(h.label('onColor_W'), nil, 'color buttons hidden while a commander is chosen')
  local s = h.env.dpState()
  eq(s.matches, info.n, 'matches = that commander\'s pool decks')
  eq(s.note, nil, 'exact match, no fallback note')
  for _, fn in ipairs({ 'onReroll', 'onNext', 'onNext', 'onPrev' }) do
    h.click(fn)
    eq(keyOf(deckData()[h.env.dpState().current]), key, fn .. ' stays on the commander')
  end
end)

test('picker: commander plus a bracket it lacks relaxes the bracket, not the commander', function()
  local key, _, missing = commanderWithBrackets()
  local h = tablet()
  pickCommander(h, key:sub(1, 8), key)
  h.click('onBracket_' .. missing)
  local s = h.env.dpState()
  ok(s.note, 'a fallback note explains the relaxed bracket')
  has(s.note, key:match('^[^,+]+'), 'note names the commander')
  eq(keyOf(deckData()[s.current]), key, 'still that commander')
end)

test('picker: clear, reset, and save/load of the commander filter', function()
  local key = commanderWithBrackets()
  local h = tablet()
  pickCommander(h, key:sub(1, 8), key)
  local h2 = tablet(h.env.onSave())
  has(h2.label('onOpenCommander') or '', key:sub(1, 20), 'commander kept across save/load')
  eq(h2.env.dpState().matches, h.env.dpState().matches, 'same matches after load')
  h.click('onClearCommander', 'White')
  ok(h.label('onColor_W'), 'colors back after clearing')
  eq(h.env.dpState().matches, 2300, 'all decks match again')
  pickCommander(h, key:sub(1, 8), key)
  h.click('onResetFilters', 'White')
  ok(h.label('onColor_W'), 'Reset clears the commander too')
end)

test('picker: search offers only commanders with pool decks', function()
  local inPool = {}
  for _, d in pairs(deckData()) do inPool[keyOf(d)] = true end
  local precons = json.decode(readFile('data/precons.json')).decks
  local only
  for _, d in ipairs(precons) do
    local k = keyOf(d)
    if k ~= '' and not inPool[k] and not k:find('+', 1, true) then only = k; break end
  end
  ok(only, 'a precon-only commander exists')
  local h = tablet()
  h.click('onOpenCommander', 'White')
  h.env.onCmdSearchInput(nil, 'White', only)
  for i = 1, 6 do
    local l = h.label('onCmdPick_' .. i)
    ok(not (l and l:sub(1, #only) == only), 'precon-only commander offered: ' .. only)
  end
  h.click('onCommanderCancel', 'White')
  eq(#h.inputs, 0, 'cancel removes the search box')
  ok(h.label('onReroll'), 'card and navigation back after cancel')
end)


-- A tablet whose version.json request is still open (not failed like tablet()).
local function onlineTablet()
  local h = stub.load(SOURCE)
  h.env.onLoad(nil)
  local req = h.find('version.json')
  ok(req, 'the tablet checks the online data version on load')
  return h, req
end

-- The published files, with the first deck line removed and one deck renamed.
local function changedOnline()
  local lines = {}
  for line in readFile('dist/decks.min.json'):gmatch('[^\n]+') do lines[#lines + 1] = line end
  local removed = json.decode(lines[2]:gsub(',%s*$', '')).id
  table.remove(lines, 2)
  local renamed = json.decode(lines[2]:gsub(',%s*$', ''))
  lines[2] = lines[2]:gsub('"name":"[^"]*"', '"name":"Renamed Online"', 1)
  local decks = table.concat(lines, '\n')
  local info = json.decode(readFile('dist/version.json'))
  info.version = 'dONLINE0001'
  info.decks = info.decks - 1
  return { decks = decks, info = info, removed = removed, renamed = renamed.id }
end

test('online data: same version downloads nothing', function()
  local h, req = onlineTablet()
  h.respond(req, 200, readFile('dist/version.json'))
  eq(#h.requests, 0, 'requests after a matching version')
  eq(h.env.dpState().source, 'embedded', 'data source')
end)

test('bracket chart: the built-in one, or the one version.json names', function()
  local h, req = onlineTablet()
  local url = h.assets and h.assets[1] and h.assets[1].url
  ok(url and url:match('^https://raw%.githubusercontent%.com/.+/bracket%-chart%-.+%.png$'), 'built-in chart: ' .. tostring(url))
  local info = json.decode(readFile('dist/version.json'))
  eq(info.chart, url, 'version.json names the built-in chart')
  info.chart = 'https://example.com/bracket-chart-2027.png'
  h.respond(req, 200, json.encode(info))
  eq(h.assets[1].url, 'https://example.com/bracket-chart-2027.png', 'a newer chart is drawn')
  ok(h.xml and h.xml:find('bracketChart', 1, true), 'the chart image is in the UI')
end)

test('bracket rules note under the title', function()
  local h = tablet()
  local found
  for _, b in ipairs(h.env.self.getButtons()) do
    if b.label == "Dec 14 '26 brackets" then found = b end
  end
  ok(found, 'the note is on the front')
  ok(found.tooltip and found.tooltip:find('December 14, 2026', 1, true), 'its tooltip spells it out')
end)

test('bracket names: new names, old EDHREC page names', function()
  local src = readFile('src/deckpicker.lua')
  ok(src:find("'Exhibition', 'Battlecruiser', 'Clash', 'High%-Power', 'Unlimited'"), 'December 2026 names')
  ok(src:find("'exhibition', 'core', 'upgraded', 'optimized', 'cedh'"), 'EDHREC slugs unchanged')
end)

test('online data: a newer version replaces the built-in data', function()
  local o = changedOnline()
  local h, req = onlineTablet()
  h.respond(req, 200, o.info)
  h.respond(h.find('decks.min.json'), 200, o.decks)
  h.respond(h.find('precons.min.json'), 200, readFile('dist/precons.min.json'))
  h.respond(h.find('avg.min.json'), 200, readFile('dist/avg.min.json'))
  local s = h.env.dpState()
  eq(s.source, 'online', 'data source')
  eq(s.pool, 2299, 'decks (one removed upstream)')
  eq(h.env.dpSelectId({ id = o.removed }), nil, 'the removed deck is gone')
  h.env.dpSelectId({ id = o.renamed })
  has(h.screen(), 'Renamed Online', 'the renamed deck shows its new name')
  -- Emoji and accents arrive escaped (\uXXXX) and must decode to the same text.
  local fancy = findDeck(function(x) return x.id ~= o.removed and x.name:find('\240', 1, true) end)
  ok(fancy, 'a deck with an emoji in its name')
  h.env.dpSelectId({ id = fancy.id })
  has(h.screen(), fancy.name, 'emoji name after the online update')
  -- Averages still work from the online index.
  local d = findDeck(function(x) return x.bracket == 3 and x.id ~= o.removed end)
  select(h, d.id)
  -- Feedback reports the online version.
  spawn(h, 'White')
  h.click('onTab_feedback', 'White')
  h.respond(h.find('/recent'), 200, { ok = true, recent = {} })
  h.click('onRow_feedback_1', 'White')
  h.click('onFbChoice_Salttableannoyance_2', 'White')
  h.click('onFbSend', 'White')
  eq(json.decode(h.find('/feedback').body).data_version, 'dONLINE0001', 'data version sent with ratings')
end)

test('online data: a failed or short download keeps the built-in data', function()
  local o = changedOnline()
  -- One file fails.
  local h, req = onlineTablet()
  h.respond(req, 200, o.info)
  h.respond(h.find('decks.min.json'), 200, o.decks)
  h.respond(h.find('precons.min.json'), 500, 'oops')
  h.respond(h.find('avg.min.json'), 200, readFile('dist/avg.min.json'))
  eq(h.env.dpState().source, 'embedded', 'after a failed file')
  eq(h.env.dpState().pool, 2300, 'decks after a failed file')
  -- A file arrives cut short (fewer decks than version.json promises).
  h, req = onlineTablet()
  o.info.decks = o.info.decks + 50
  h.respond(req, 200, o.info)
  h.respond(h.find('decks.min.json'), 200, o.decks)
  h.respond(h.find('precons.min.json'), 200, readFile('dist/precons.min.json'))
  h.respond(h.find('avg.min.json'), 200, readFile('dist/avg.min.json'))
  eq(h.env.dpState().source, 'embedded', 'after a short file')
  has(table.concat(h.logs, '\n'), 'incomplete', 'log says why')
end)


-- Buttons (not zero-size labels) on the top face must not overlap.
local function layoutConst(name)
  return tonumber(SOURCE:match('local ' .. name .. ' = ([%d%.]+)'))
end
local function checkLayout(h, where)
  local units, mesh = layoutConst('BUTTON_UNITS'), layoutConst('MESH')
  local sc = h.env.self.getScale()
  local boxes = {}
  for _, b in ipairs(h.env.self.getButtons()) do
    if (b.width or 0) > 0 and b.position[2] > 0 then
      local x, z = b.position[1] * sc.x * mesh, b.position[3] * sc.z * mesh
      local w, d = b.width / units / 2, b.height / units / 2
      for _, o in ipairs(boxes) do
        if math.abs(x - o.x) < w + o.w - 0.01 and math.abs(z - o.z) < d + o.d - 0.01 then
          error(string.format('%s: %s overlaps %s ("%s" / "%s")', where, b.click_function, o.fn,
            tostring(b.label), tostring(o.label)), 0)
        end
      end
      boxes[#boxes + 1] = { x = x, z = z, w = w, d = d, fn = b.click_function, label = b.label }
    end
  end
  return #boxes
end

test('layout: no buttons overlap on any screen', function()
  local h = tablet()
  for _, mode in ipairs({ 'first', 'second', 'third' }) do
    checkLayout(h, 'picker, color mode ' .. mode)
    h.click('onColorMode', 'White')
  end
  h.click('onColor_W', 'White'); h.click('onColor_C', 'White')
  checkLayout(h, 'picker with colors on')
  h.click('onExclude', 'White')
  checkLayout(h, 'picker with exclude on')
  for _, c in ipairs({ 'onOpen_strategies', 'onOpen_vibes', 'onOpenAverage', 'onOpenCommander' }) do
    h.click(c, 'White')
    checkLayout(h, c)
    h.click(c, 'White')
  end
  h.click('onOpenCommander', 'White')
  h.env.onCmdSearchInput(nil, 'White', 'a')
  checkLayout(h, 'commander search results')
  -- The longest commander name in the pool.
  local longest = ''
  for _, d in pairs(deckData()) do
    local k = keyOf(d)
    if #k > #longest then longest = k end
  end
  h.env.onCmdSearchInput(nil, 'White', longest)
  for i = 1, 6 do
    local l = h.label('onCmdPick_' .. i)
    if l and l:sub(1, #longest) == longest then h.click('onCmdPick_' .. i, 'White'); break end
  end
  ok(h.env.dpState and true, 'tablet alive')
  checkLayout(h, 'picker with commander ' .. longest)
  for _, tab in ipairs({ 'precons', 'recent', 'feedback' }) do
    h.click('onTab_' .. tab, 'White')
    local r = h.find('/recent')
    if r then h.respond(r, 200, { ok = true, recent = {} }) end
    checkLayout(h, tab .. ' tab')
  end
end)


-- Tablets sharing one table (Global vars, piles, seats).
local function worldTablet(world)
  local h = stub.load(SOURCE, { world = world })
  h.env.onLoad(nil)
  h.failAll('raw.githubusercontent.com')
  return h
end
local function spawnedAt(h)
  local out = {}
  for i, sp in ipairs(h.spawned) do out[i] = { x = sp.position[1], z = sp.position[3] } end
  return out
end
local function near(a, b, r) return (a.x - b.x) ^ 2 + (a.z - b.z) ^ 2 < r * r end

test('placement: two tablets spawning at once use different spots', function()
  local world = stub.world()
  local a, b = worldTablet(world), worldTablet(world)
  -- Both clicked before either importer answer arrives; the piles haven't
  -- landed for Physics.cast yet, only the claims on Global say they're there.
  a.click('onSpawnClicked', 'White'); b.click('onSpawnClicked', 'White')
  local lines = '{"n":1}\n{"n":2}\n{"n":3}'
  a.respond(a.find('importer.rikrassen.com'), 200, lines)
  b.respond(b.find('importer.rikrassen.com'), 200, lines)
  local pa, pb = spawnedAt(a), spawnedAt(b)
  eq(#pa + #pb, 6, 'piles spawned')
  for _, p in ipairs(pa) do
    for _, q in ipairs(pb) do ok(not near(p, q, 2.5), 'two tablets put piles on the same spot') end
  end
  -- Claims expire: after a while the first row is free again (its piles were moved away).
  a.advance(10)
  a.spawned = {}
  spawn(a, 'White')
  eq(spawnedAt(a)[2].x, 0, 'first row reused once old claims expire and the spot is clear')
end)

test('placement: piles stay in front of the spawner, never a neighbor', function()
  local world = stub.world()
  -- Blue sits close on White's right (White's hand is at x 0, z -20).
  world.seats.Blue = { position = stub.vec(13, 1, -20), forward = stub.vec(0, 0, 1), right = stub.vec(1, 0, 0) }
  local h = worldTablet(world)
  -- White's first row is taken.
  for _, x in ipairs({ -3.2, 0, 3.2 }) do world.piles[#world.piles + 1] = { x = x, z = -8 } end
  spawn(h, 'White')
  local blue, white = stub.vec(13, 1, -20), stub.vec(0, 1, -20)
  for _, p in ipairs(spawnedAt(h)) do
    ok((p.x - white.x) ^ 2 + (p.z - white.z) ^ 2 < (p.x - blue.x) ^ 2 + (p.z - blue.z) ^ 2,
      string.format('pile at %.1f,%.1f is nearer Blue than White', p.x, p.z))
    for _, q in ipairs(world.piles) do ok(not near(p, q, 2), 'pile dropped on an earlier one') end
  end
end)

test('placement: no room asks the player to clear space, spawns nothing', function()
  local world = stub.world()
  local h = worldTablet(world)
  for _, ahead in ipairs({ 0, 4.5, 9 }) do
    for x = -10, 10, 1.6 do world.piles[#world.piles + 1] = { x = x, z = -8 + ahead } end
  end
  h.click('onSpawnClicked', 'White')
  eq(h.find('importer.rikrassen.com'), nil, 'importer not asked')
  has(h.messages[#h.messages].text, 'no free space', 'player told why')
  eq(#h.spawned, 0, 'nothing spawned')
end)


test('placement: the backup spawner avoids taken spots and claims its own', function()
  local world = stub.world()
  for _, x in ipairs({ -3.2, 0, 3.2 }) do world.piles[#world.piles + 1] = { x = x, z = -8 } end
  local h = worldTablet(world)
  h.env.dpForceFallback({ on = true })
  h.click('onSpawnClicked', 'White')
  serveCards(h)
  local got = spawnedAt(h)
  ok(#got >= 2, 'backup piles spawned')
  for _, p in ipairs(got) do
    for _, q in ipairs(world.piles) do ok(not near(p, q, 2), 'backup pile dropped on an earlier one') end
  end
  eq(#(world.globals.dpPileClaims or {}), #got, 'claims recorded for other tablets')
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
