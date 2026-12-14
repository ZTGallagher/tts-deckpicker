-- A headless stand-in for the parts of Tabletop Simulator the Deck Picker
-- tablet uses, so its script can run under plain LuaJIT.
--
-- It records what the script does: buttons and inputs drawn, web requests made,
-- chat messages, spawned objects and timers. Tests answer the web requests
-- themselves (see respond), so nothing here touches the network.
--
-- TTS runs MoonSharp (Lua 5.2); LuaJIT is 5.1 with a few 5.2 extras. Close
-- enough for the tablet's logic; the in-game sweep (task tts:sweep) covers the rest.

local M = {}

-- ------------------------------------------------------------------ JSON
-- Small encoder/decoder. Empty tables encode as [] (the script never sends
-- an empty object where the service expects one).

local json = {}

local escapes = { ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b', ['\f'] = '\\f',
  ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t' }

local function isArray(t)
  local n = 0
  for k in pairs(t) do
    if type(k) ~= 'number' or k < 1 or k % 1 ~= 0 then return false end
    n = n + 1
  end
  for i = 1, n do if t[i] == nil then return false end end
  return true
end

local function encode(v, out)
  local tv = type(v)
  if v == nil or v == json.null then out[#out + 1] = 'null'
  elseif tv == 'boolean' then out[#out + 1] = tostring(v)
  elseif tv == 'number' then
    if v ~= v or v == math.huge or v == -math.huge then error('cannot encode ' .. tostring(v)) end
    out[#out + 1] = (v % 1 == 0 and math.abs(v) < 2^53) and string.format('%d', v) or string.format('%.14g', v)
  elseif tv == 'string' then
    out[#out + 1] = '"' .. v:gsub('[%c"\\]', function(c)
      return escapes[c] or string.format('\\u%04x', c:byte())
    end) .. '"'
  elseif tv == 'table' then
    if isArray(v) then
      out[#out + 1] = '['
      for i, x in ipairs(v) do
        if i > 1 then out[#out + 1] = ',' end
        encode(x, out)
      end
      out[#out + 1] = ']'
    else
      local keys = {}
      for k in pairs(v) do keys[#keys + 1] = tostring(k) end
      table.sort(keys)
      out[#out + 1] = '{'
      for i, k in ipairs(keys) do
        if i > 1 then out[#out + 1] = ',' end
        encode(k, out)
        out[#out + 1] = ':'
        local val = v[k]
        if val == nil then val = v[tonumber(k)] end
        encode(val, out)
      end
      out[#out + 1] = '}'
    end
  else
    error('cannot encode a ' .. tv)
  end
end

function json.encode(v)
  local out = {}
  encode(v, out)
  return table.concat(out)
end

json.null = setmetatable({}, { __tostring = function() return 'null' end })

local function utf8(cp)
  if cp < 0x80 then return string.char(cp)
  elseif cp < 0x800 then return string.char(0xC0 + math.floor(cp / 64), 0x80 + cp % 64)
  elseif cp < 0x10000 then
    return string.char(0xE0 + math.floor(cp / 4096), 0x80 + math.floor(cp / 64) % 64, 0x80 + cp % 64)
  end
  return string.char(0xF0 + math.floor(cp / 262144), 0x80 + math.floor(cp / 4096) % 64,
    0x80 + math.floor(cp / 64) % 64, 0x80 + cp % 64)
end

function json.decode(s)
  local pos = 1
  local function ws() pos = s:find('[^ \t\r\n]', pos) or #s + 1 end
  local function fail(what) error(string.format('JSON: %s at %d', what, pos)) end
  local value
  local function str()
    pos = pos + 1
    local parts = {}
    while true do
      local a, b = s:find('[\\"]', pos)
      if not a then fail('unterminated string') end
      parts[#parts + 1] = s:sub(pos, a - 1)
      if s:sub(a, a) == '"' then pos = a + 1; break end
      local e = s:sub(a + 1, a + 1)
      local simple = { b = '\b', f = '\f', n = '\n', r = '\r', t = '\t', ['"'] = '"', ['\\'] = '\\', ['/'] = '/' }
      if simple[e] then parts[#parts + 1] = simple[e]; pos = a + 2
      elseif e == 'u' then
        local cp = tonumber(s:sub(a + 2, a + 5), 16)
        pos = a + 6
        if cp >= 0xD800 and cp <= 0xDBFF and s:sub(pos, pos + 1) == '\\u' then
          local lo = tonumber(s:sub(pos + 2, pos + 5), 16)
          cp = 0x10000 + (cp - 0xD800) * 1024 + (lo - 0xDC00)
          pos = pos + 6
        end
        parts[#parts + 1] = utf8(cp)
      else fail('bad escape') end
    end
    return table.concat(parts)
  end
  value = function()
    ws()
    local c = s:sub(pos, pos)
    if c == '{' then
      local t = {}
      pos = pos + 1; ws()
      if s:sub(pos, pos) == '}' then pos = pos + 1; return t end
      while true do
        ws()
        if s:sub(pos, pos) ~= '"' then fail('expected key') end
        local k = str(); ws()
        if s:sub(pos, pos) ~= ':' then fail('expected :') end
        pos = pos + 1
        t[k] = value(); ws()
        local d = s:sub(pos, pos); pos = pos + 1
        if d == '}' then return t elseif d ~= ',' then fail('expected , or }') end
      end
    elseif c == '[' then
      local t = {}
      pos = pos + 1; ws()
      if s:sub(pos, pos) == ']' then pos = pos + 1; return t end
      while true do
        t[#t + 1] = value(); ws()
        local d = s:sub(pos, pos); pos = pos + 1
        if d == ']' then return t elseif d ~= ',' then fail('expected , or ]') end
      end
    elseif c == '"' then return str()
    elseif s:sub(pos, pos + 3) == 'true' then pos = pos + 4; return true
    elseif s:sub(pos, pos + 4) == 'false' then pos = pos + 5; return false
    elseif s:sub(pos, pos + 3) == 'null' then pos = pos + 4; return nil
    else
      local num = s:match('^-?%d+%.?%d*[eE]?[-+]?%d*', pos)
      if not num or num == '' then fail('unexpected ' .. c) end
      pos = pos + #num
      return tonumber(num)
    end
  end
  local v = value()
  ws()
  if pos <= #s then fail('trailing data') end
  return v
end

M.json = json

-- ------------------------------------------------------------------ Vector

local Vector = {}
Vector.__index = Vector
local function vec(x, y, z)
  if type(x) == 'table' then return vec(x.x or x[1], x.y or x[2], x.z or x[3]) end
  return setmetatable({ x = x or 0, y = y or 0, z = z or 0 }, Vector)
end
Vector.__add = function(a, b) return vec(a.x + b.x, a.y + b.y, a.z + b.z) end
Vector.__sub = function(a, b) return vec(a.x - b.x, a.y - b.y, a.z - b.z) end
Vector.__mul = function(a, b)
  if type(a) == 'number' then a, b = b, a end
  return vec(a.x * b, a.y * b, a.z * b)
end

-- ------------------------------------------------------------------ the fake game

-- Builds a fresh environment and loads `source` (the tablet script) into it.
-- Returns a handle with the script's globals (`env`) and everything recorded.
M.vec = vec

function M.world()
  return { globals = {}, piles = {}, seats = {} }
end

function M.load(source, opts)
  opts = opts or {}
  local h = {
    buttons = {}, inputs = {}, requests = {}, messages = {}, logs = {}, spawned = {},
    timers = {}, clock = 1800000000, xml = nil,
  }

  local self = {}
  function self.createButton(p) h.buttons[#h.buttons + 1] = p end
  function self.clearButtons() h.buttons = {} end
  function self.getButtons() return h.buttons end
  function self.createInput(p) h.inputs[#h.inputs + 1] = p end
  function self.clearInputs() h.inputs = {} end
  function self.getScale() return vec(14.54, 1, 9.64) end
  function self.getDescription() return opts.description or '' end
  function self.getGUID() return 'dptest' end
  self.UI = {
    setXml = function(x) h.xml = x end,
    setCustomAssets = function(a) h.assets = a end,
  }

  -- opts.world: one table shared by several tablets (Global vars, piles on the
  -- table, extra seats). Without it each tablet gets a world of its own.
  local world = opts.world or M.world()
  h.world = world
  local function hand()
    return { position = vec(0, 1, -20), rotation = vec(0, 0, 0), forward = vec(0, 0, 1), right = vec(1, 0, 0) }
  end
  local players = {
    White = { color = 'White', steam_id = '76561198000000001', steam_name = 'Tester', seated = true,
      getHandTransform = hand },
    -- A hot-seat color: seated, but no Steam account behind it.
    Red = { color = 'Red', steam_id = nil, steam_name = 'Red', seated = true, getHandTransform = hand },
  }
  -- world.seats = { Blue = { position = vec(...), forward = ..., right = ... } }
  for c, tr in pairs(world.seats) do
    players[c] = { color = c, steam_id = '7656119800000' .. (#c + 1000), steam_name = c, seated = true,
      getHandTransform = function() return tr end }
  end

  local env = setmetatable({}, { __index = _G })
  env._G = env   -- the script registers handlers via _G[name]; keep them per tablet
  env.self = self
  env.Player = players
  env.getSeatedPlayers = function()
    local list = { 'White', 'Red' }
    for c in pairs(world.seats) do list[#list + 1] = c end
    return list
  end
  env.Global = {
    getTable = function(k) return world.globals[k] end,
    setTable = function(k, v) world.globals[k] = v end,
  }
  env.JSON = { encode = json.encode, decode = json.decode }
  env.Vector = vec
  env.Color = setmetatable({}, { __index = function(_, k) return { k } end })
  env.log = function(m) h.logs[#h.logs + 1] = tostring(m) end
  env.print = function(m) h.logs[#h.logs + 1] = tostring(m) end
  env.broadcastToColor = function(m, c) h.messages[#h.messages + 1] = { kind = 'broadcast', text = m, to = c } end
  env.printToColor = function(m, c) h.messages[#h.messages + 1] = { kind = 'print', text = m, to = c } end
  env.broadcastToAll = function(m) h.messages[#h.messages + 1] = { kind = 'broadcast', text = m, to = 'all' } end
  env.printToAll = function(m) h.messages[#h.messages + 1] = { kind = 'print', text = m, to = 'all' } end
  env.spawnObjectJSON = function(p) h.spawned[#h.spawned + 1] = p; return {} end
  env.spawnObjectData = function(p) h.spawned[#h.spawned + 1] = p; return {} end
  -- Piles in world.piles ({x, z}) are hit by a downward box cast over them.
  env.Physics = { cast = function(p)
    local hits = {}
    for _, pile in ipairs(world.piles) do
      if math.abs(pile.x - p.origin[1]) < 2 and math.abs(pile.z - p.origin[3]) < 2 then
        hits[#hits + 1] = { hit_object = { type = 'Deck' } }
      end
    end
    return hits
  end }
  env.Wait = {
    time = function(fn, s) h.timers[#h.timers + 1] = { fn = fn, at = h.clock + (s or 0) } end,
    frames = function(fn) fn() end,
    condition = function(fn) fn() end,
  }
  env.WebRequest = {
    get = function(url, cb)
      h.requests[#h.requests + 1] = { method = 'GET', url = url, cb = cb }
    end,
    custom = function(url, method, _, body, headers, cb)
      h.requests[#h.requests + 1] = { method = method, url = url, body = body, headers = headers, cb = cb }
    end,
  }
  env.startLuaCoroutine = function(_, name)
    local co = coroutine.create(env[name])
    repeat
      local ok, err = coroutine.resume(co)
      if not ok then error(err) end
    until coroutine.status(co) == 'dead'
  end
  -- os.time follows the fake clock so "30 minutes later" is instant.
  env.os = setmetatable({ time = function(t) if t then return os.time(t) end return h.clock end },
    { __index = os })

  local chunk, err = loadstring(source, '=deckpicker.lua')
  if not chunk then error(err) end
  setfenv(chunk, env)
  chunk()
  h.env = env
  h.self = self

  -- Answer a recorded request: code, and a body (string, or a table to JSON-encode).
  function h.respond(req, code, body)
    if type(body) == 'table' then body = json.encode(body) end
    local i
    for k, r in ipairs(h.requests) do if r == req then i = k end end
    if i then table.remove(h.requests, i) end
    req.cb({ is_done = true, response_code = code, text = body or '',
      error = (code == 0 or code >= 400) and ('HTTP ' .. code) or nil })
  end

  -- The first open request whose URL contains `pattern` (plain text).
  function h.find(pattern)
    for _, r in ipairs(h.requests) do
      if r.url:find(pattern, 1, true) then return r end
    end
  end

  -- Fail every open request matching `pattern`, as if offline.
  function h.failAll(pattern)
    local again = true
    while again do
      again = false
      local r = h.find(pattern)
      if r then h.respond(r, 404, 'Not Found'); again = true end
    end
  end

  -- Move the fake clock forward and fire any timers that came due.
  function h.advance(seconds)
    h.clock = h.clock + seconds
    local due = {}
    for i = #h.timers, 1, -1 do
      if h.timers[i].at <= h.clock then due[#due + 1] = table.remove(h.timers, i) end
    end
    for _, t in ipairs(due) do t.fn() end
  end

  -- Click a button by its click_function name, as `color`.
  function h.click(fn, color)
    local f = env[fn]
    if type(f) ~= 'function' then error('no click handler ' .. tostring(fn), 2) end
    f(self, color or 'White', false)
  end

  -- The label of the button with this click_function, or nil.
  function h.label(fn)
    for _, b in ipairs(h.buttons) do
      if b.click_function == fn then return b.label end
    end
  end

  -- All button labels joined, for "is this text on screen" checks.
  function h.screen()
    local out = {}
    for _, b in ipairs(h.buttons) do out[#out + 1] = b.label or '' end
    return table.concat(out, '\n')
  end

  -- Messages sent to `color`, as a list of strings.
  function h.chat(color)
    local out = {}
    for _, m in ipairs(h.messages) do
      if m.to == color then out[#out + 1] = m.text end
    end
    return out
  end

  return h
end

return M
