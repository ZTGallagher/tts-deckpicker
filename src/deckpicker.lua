-- TTS Deck Picker: proof of concept
-- Spawns a hard-coded (or description-supplied) decklist through rikrassen's
-- MTG Deck Importer server, then privately tells the spawning player how to win.
-- https://github.com/ZTGallagher/tts-deckpicker

local VERSION = '0.1.0'
local IMPORTER_URL = 'https://importer.rikrassen.com/build'
-- The importer server checks this to decide which response format to send.
local IMPORTER_CLIENT_VERSION = 'v0.11.0'

-- Placeholder deck until decks.min.json exists. Same text format the importer
-- accepts in its "paste a decklist" box: a "Commander" section and a "Deck" section.
local TEST_DECK = {
  name = 'Teysa Death Triggers (PoC sample)',
  how_to_win = 'Make tokens, sacrifice them for value, and let Teysa double every '
    .. 'Blood Artist drain until the table runs out of life.',
  list = [[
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
]],
}

-- ---------------------------------------------------------------- UI

-- Buttons are laid out in world units, then divided by the object's scale so
-- a non-uniform scale (the tablet is wider than it is deep) doesn't stretch them.
local BUTTON_UNITS = 600   -- button width/height units per world unit (tuned in-game)
local TOP = 0.51           -- just above the top face (local y; the block is 1 unit tall)
local MESH = 0.83          -- BlockSquare's mesh is ~0.83 world units per local unit

local function addButton(spec)
  local s = self.getScale()
  spec.function_owner = self
  spec.position = { spec.x / (s.x * MESH), TOP, spec.z / (s.z * MESH) }
  spec.scale = { 1 / s.x, 1, 1 / s.z }
  spec.width = math.floor((spec.w or 0) * BUTTON_UNITS)
  spec.height = math.floor((spec.h or 0) * BUTTON_UNITS)
  spec.font_size = math.floor((spec.font or 0.3) * BUTTON_UNITS)
  spec.x, spec.z, spec.w, spec.h, spec.font = nil, nil, nil, nil, nil
  self.createButton(spec)
end

-- Local +x is the seated player's right, local +z is toward the player.
function onLoad()
  addButton({
    click_function = 'noop', label = 'DECK PICKER',
    x = 0, z = -2.35, w = 0, h = 0, font = 0.5,
    font_color = { 0.95, 0.85, 0.55 },
  })
  addButton({
    click_function = 'noop', label = TEST_DECK.name,
    x = 0, z = -1.2, w = 0, h = 0, font = 0.36,
    font_color = { 1, 1, 1 },
  })
  addButton({
    click_function = 'noop', label = 'proof of concept v' .. VERSION,
    x = 0, z = -0.55, w = 0, h = 0, font = 0.22,
    font_color = { 0.6, 0.65, 0.75 },
  })
  addButton({
    click_function = 'onCopyListClicked', label = 'Decklist',
    tooltip = 'Print the decklist to you only',
    x = -2.85, z = 1.95, w = 1.6, h = 0.6, font = 0.26,
    color = { 0.42, 0.44, 0.48 }, hover_color = { 0.52, 0.54, 0.58 },
    font_color = { 1, 1, 1 },
  })
  addButton({
    click_function = 'onSpawnClicked', label = 'SPAWN DECK',
    tooltip = 'Spawn the deck in front of your seat',
    x = 1.0, z = 1.95, w = 4.6, h = 1.0, font = 0.46,
    color = { 0.16, 0.62, 0.30 }, hover_color = { 0.20, 0.72, 0.36 },
    font_color = { 1, 1, 1 },
  })
end

function noop() end

-- Lets you test any list: paste it into this object's Description (right-click > Description).
local function currentDeck()
  local desc = self.getDescription()
  if desc ~= nil and desc:match('%d+%s+%S') then
    return { name = 'Custom list (from description)', how_to_win = nil, list = desc }
  end
  return TEST_DECK
end

function onCopyListClicked(_, color)
  local deck = currentDeck()
  printToColor(deck.name .. '\n' .. deck.list, color, { 0.8, 0.8, 0.8 })
end

-- ---------------------------------------------------------------- Spawning

local busy = false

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
  local body = {
    url = '',
    data = deck.list,
    hand = hand,
    useStates = true,             -- double-faced cards become flippable states
    preferOriginalPrinting = false,
  }

  busy = true
  broadcastToColor('Deck Picker: building ' .. deck.name .. '...', color, Color.Yellow)

  WebRequest.custom(IMPORTER_URL, 'POST', true, JSON.encode(body), {
    Accept = 'application/x-ndjson',
    ['Content-Type'] = 'application/json',
    ['X-Client-Version'] = IMPORTER_CLIENT_VERSION,
    ['Accept-Language'] = 'en',
    ['X-Client'] = 'tts-deckpicker/' .. VERSION,
  }, function(req)
    if not req.is_done and req.error == nil then return end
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

function onImporterResponse(req, deck, color, hand)
  if req.error ~= nil then
    local msg = 'the importer server had a problem, try again later'
    if req.text and req.text:find('"error"') then
      local ok, data = pcall(JSON.decode, req.text)
      if ok and data and data.error then msg = data.error end
    end
    broadcastToColor('Deck Picker: ' .. msg, color, Color.Red)
    print('[DeckPicker] importer error for ' .. color .. ': ' .. tostring(req.error))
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
  for i, line in ipairs(objects) do
    local offset = (i - (spawned + 1) / 2) * PILE_SPACING
    local pos = hand.position + hand.forward * PILE_FORWARD + hand.right * offset
    spawnObjectJSON({ json = line, position = { pos.x, pos.y - 1, pos.z } })
  end

  print(string.format('[DeckPicker] spawned %d objects, %d issues%s', spawned, #issues,
    #issues > 0 and (': ' .. table.concat(issues, ', ')) or ''))
  if #issues > 0 then
    broadcastToColor('Deck Picker: some cards had problems: ' .. table.concat(issues, ', '), color, Color.Red)
  end
  if spawned == 0 then
    broadcastToColor('Deck Picker: nothing came back from the importer.', color, Color.Red)
    return
  end

  -- Private to the player who spawned it.
  broadcastToColor('Deck Picker: ' .. deck.name .. ' is ready.', color, Color.Green)
  if deck.how_to_win then
    broadcastToColor('How to win: ' .. deck.how_to_win, color, { 0.55, 0.85, 1 })
    printToColor('How to win: ' .. deck.how_to_win, color, { 0.55, 0.85, 1 })
  end
end
