#!/usr/bin/env python3
"""Talk to a running Tabletop Simulator through its External Editor API.

TTS listens on localhost:39999 for commands and sends prints, errors and
return values back to localhost:39998 (each message is a separate TCP
connection carrying one JSON object).

    python3 tools/tts.py exec "return #getAllObjects()"
    python3 tools/tts.py test-spawn          # spawn a test copy of dist/DeckPicker.json and spawn a deck
    python3 tools/tts.py test-spawn --wait 30
    python3 tools/tts.py test-spawn --no-deck   # only (re)spawn the test tablet
    python3 tools/tts.py call dpState           # call a function on the tablet
    python3 tools/tts.py call dpClick '{"fn": "onColor_W"}'   # press a button as the seated player
    python3 tools/tts.py sweep                  # every color identity x bracket through the filter buttons
    python3 tools/tts.py cleanup                # remove the test tablet

test-spawn spawns its own copy with GUID `dptest` (nickname "Deck Picker (test)")
and only ever replaces that copy, so a Deck Picker the user placed is left alone.
`call` and `sweep` use the test copy when it exists, else the user's tablet;
pass --guid to choose.
"""
import argparse
import json
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TTS_PORT = 39999
STARTED = time.time()
EDITOR_PORT = 39998

MESSAGE_NAMES = {0: "push", 1: "load", 2: "print", 3: "error", 4: "custom", 5: "return", 6: "saved", 7: "object-created"}


class Listener:
    """Collects messages TTS sends to the editor port."""

    def __init__(self):
        self.messages = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.bind(("127.0.0.1", EDITOR_PORT))
        except OSError:
            sys.exit(f"Port {EDITOR_PORT} is busy. Close any editor with a TTS plugin (Atom, VS Code) and retry.")
        self.sock.listen(8)
        self.sock.settimeout(0.2)
        self._stop = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(2)
                chunks = []
                try:
                    while True:
                        b = conn.recv(65536)
                        if not b:
                            break
                        chunks.append(b)
                except socket.timeout:
                    pass
            raw = b"".join(chunks).decode("utf-8", "replace").strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                msg = {"messageID": -1, "raw": raw[:500]}
            self.messages.append(msg)
            self.show(msg)

    @staticmethod
    def show(msg):
        kind = MESSAGE_NAMES.get(msg.get("messageID"), str(msg.get("messageID")))
        if kind == "print":
            print(f"[tts print +{time.time() - STARTED:.2f}s] {msg.get('message')}")
        elif kind == "error":
            print(f"[tts ERROR] {msg.get('error')} {msg.get('guid', '')}")
        elif kind == "return":
            print(f"[tts return] {json.dumps(msg.get('returnValue'))}")
        elif kind in ("push", "load"):
            print(f"[tts {kind}] ({len(msg.get('scriptStates', []))} scripts)")
        else:
            print(f"[tts {kind}] {json.dumps(msg)[:300]}")

    def stop(self):
        self._stop = True
        self.thread.join(timeout=1)
        self.sock.close()


def send(payload: dict):
    try:
        with socket.create_connection(("127.0.0.1", TTS_PORT), timeout=3) as s:
            s.sendall(json.dumps(payload).encode("utf-8"))
    except OSError:
        sys.exit("Couldn't reach TTS on localhost:39999. Is Tabletop Simulator open with a game loaded?")


def exec_lua(code: str, guid: str = "-1"):
    # TTS doesn't reliably send return values back, so print the result instead.
    wrapped = (
        "local __ok, __r = pcall(function()\n" + code + "\nend)\n"
        "if not __ok then print('[tts.py] lua error: ' .. tostring(__r))\n"
        "elseif __r ~= nil then print('[tts.py] ' .. (type(__r) == 'table' and JSON.encode(__r) or tostring(__r))) end"
    )
    send({"messageID": 3, "guid": guid, "script": wrapped})


def lua_long_string(s: str) -> str:
    level = 1
    while f"]{'=' * level}]" in s:
        level += 1
    eq = "=" * level
    return f"[{eq}[{s}]{eq}]"


TEST_GUID = "dptest"
TEST_NAME = "Deck Picker (test)"


def test_spawn_lua(spawn_deck: bool = True) -> str:
    saved = json.loads((ROOT / "dist" / "DeckPicker.json").read_text(encoding="utf-8"))
    obj = dict(saved["ObjectStates"][0], GUID=TEST_GUID, Nickname=TEST_NAME)
    obj_json = json.dumps(obj)
    kb = len(obj_json.encode("utf-8")) / 1024
    return f"""
local seated = getSeatedPlayers()
if #seated == 0 then return 'NO_SEATED_PLAYER' end
local color = seated[1]
local hand = Player[color].getHandTransform(1)
-- Only ever replace our own test copy.
local old = getObjectFromGUID('{TEST_GUID}')
if old and old.getName() == '{TEST_NAME}' then destroyObject(old) end
-- Off to the player's left, clear of where the importer drops the deck/commander.
local pos = hand and (hand.position + hand.forward * 13 - hand.right * 12) or {{0, 2, 0}}
local json = {lua_long_string(obj_json)}
local t0 = os.clock()
local tablet
tablet = spawnObjectJSON({{
  json = json,
  position = {{pos.x or pos[1], 2, pos.z or pos[3]}},
  callback_function = function(o)
    local st = o.call('dpState')
    print(string.format('[tts.py] test tablet %s ready: %.2fs cpu from spawn call to callback, '
      .. 'ingest %.3fs, %d decks, %d precons, source %s, object {kb:.0f} KB',
      o.getGUID(), os.clock() - t0, st.load_s or -1, st.pool, st.precons, st.source))
  end,
}})
print(string.format('[tts.py] spawnObjectJSON returned after %.2fs cpu', os.clock() - t0))
if {'true' if spawn_deck else 'false'} then
  Wait.frames(function() tablet.call('testSpawn', {{ color = color }}) end, 30)
end
return 'spawned test tablet ' .. tablet.getGUID() .. (({'true' if spawn_deck else 'false'}) and (', triggering deck spawn for ' .. color) or '')
"""


FIND_TABLET = f"""
local function dpFindTablet(guid)
  if guid ~= '' then return getObjectFromGUID(guid) end
  local t = getObjectFromGUID('{TEST_GUID}')
  if t and t.getName() == '{TEST_NAME}' then return t end
  t = getObjectFromGUID('dp0001')
  if t then return t end
  for _, o in ipairs(getAllObjects()) do
    if o.getName() == 'Deck Picker' then return o end
  end
end
"""


IDENTITIES = ["", "W", "U", "B", "R", "G", "WU", "WB", "WR", "WG", "UB", "UR", "UG", "BR", "BG", "RG",
              "WUB", "WUR", "WUG", "WBR", "WBG", "WRG", "UBR", "UBG", "URG", "BRG",
              "WUBR", "WUBG", "WURG", "WBRG", "UBRG", "WUBRG"]


def sweep_lua(guid: str) -> str:
    """Every identity x bracket through the real click handlers (Reset, colors, bracket),
    a few cells per frame in a Global coroutine so the game keeps running."""
    idents = "{" + ",".join(f"'{i}'" for i in IDENTITIES) + "}"
    return FIND_TABLET + f"""
local t = dpFindTablet('{guid}')
if not t then return 'NO_TABLET' end
local color = getSeatedPlayers()[1] or 'White'
function dpSweepCoroutine()
  local exact, near, none, bad, notes = 0, 0, 0, {{}}, {{}}
  local t0 = os.clock()
  for _, id in ipairs({idents}) do
    for b = 1, 5 do
      t.call('dpClick', {{ fn = 'onResetFilters', color = color }})
      if id == '' then t.call('dpClick', {{ fn = 'onColor_C', color = color }}) end
      for c in id:gmatch('.') do t.call('dpClick', {{ fn = 'onColor_' .. c, color = color }}) end
      local s = t.call('dpClick', {{ fn = 'onBracket_' .. b, color = color }})
      local cell = (id == '' and 'C' or id) .. b
      if not s.current then none = none + 1; bad[#bad + 1] = cell
      elseif s.note then near = near + 1; notes[#notes + 1] = cell .. ': ' .. s.note
      elseif s.cur_colors == id and s.cur_bracket == b then exact = exact + 1
      else bad[#bad + 1] = cell .. '!=' .. tostring(s.cur_colors) .. tostring(s.cur_bracket) end
    end
    coroutine.yield(0)
  end
  t.call('dpClick', {{ fn = 'onResetFilters', color = color }})
  print(string.format('[tts.py] sweep: %d cells exact, %d nearest-fallback, %d empty, %d wrong (%.1fs cpu)',
    exact, near, none, #bad - none, os.clock() - t0))
  for _, n in ipairs(notes) do print('[tts.py]   fallback ' .. n) end
  if #bad > 0 then print('[tts.py]   bad: ' .. table.concat(bad, ' ')) end
  return 1
end
startLuaCoroutine(Global, 'dpSweepCoroutine')
return nil
"""


def cleanup_lua() -> str:
    return f"""
local t = getObjectFromGUID('{TEST_GUID}')
if t and t.getName() == '{TEST_NAME}' then destroyObject(t); return 'removed test tablet' end
return 'no test tablet'
"""


def call_lua(fn: str, params: str | None, guid: str = "") -> str:
    """Call a function on the Deck Picker tablet (test copy first, else the user's)."""
    arg = f"JSON.decode({lua_long_string(params)})" if params else "{}"
    return FIND_TABLET + f"""
local t = dpFindTablet('{guid}')
if not t then return 'NO_TABLET' end
return t.call({json.dumps(fn)}, {arg})
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("exec", help="run Lua in the global script")
    e.add_argument("code")
    e.add_argument("--wait", type=float, default=3)
    t = sub.add_parser("test-spawn", help="spawn the DeckPicker object and trigger a deck spawn")
    t.add_argument("--wait", type=float, default=25)
    t.add_argument("--no-deck", action="store_true", help="only (re)spawn the tablet")
    c = sub.add_parser("call", help="call a function on the tablet and print its result")
    c.add_argument("fn")
    c.add_argument("params", nargs="?", help="JSON object passed as the function's argument")
    c.add_argument("--wait", type=float, default=3)
    c.add_argument("--guid", default="", help="tablet GUID (default: test copy, else the user's)")
    w = sub.add_parser("sweep", help="run every identity x bracket through the filter buttons")
    w.add_argument("--wait", type=float, default=120)
    w.add_argument("--guid", default="")
    k = sub.add_parser("cleanup", help="remove the test tablet spawned by test-spawn")
    k.add_argument("--wait", type=float, default=3)
    args = ap.parse_args()

    listener = Listener()
    try:
        if args.cmd == "exec":
            exec_lua(args.code)
        elif args.cmd == "call":
            exec_lua(call_lua(args.fn, args.params, args.guid))
        elif args.cmd == "sweep":
            exec_lua(sweep_lua(args.guid))
        elif args.cmd == "cleanup":
            exec_lua(cleanup_lua())
        else:
            exec_lua(test_spawn_lua(not args.no_deck))
        deadline = time.time() + args.wait
        while time.time() < deadline:
            time.sleep(0.2)
            if args.cmd in ("call", "cleanup") and any(
                "[tts.py]" in str(m.get("message", "")) for m in listener.messages
            ):
                time.sleep(0.3)
                break
            if args.cmd == "sweep" and any(
                "[tts.py] sweep:" in str(m.get("message", "")) for m in listener.messages
            ):
                time.sleep(1.5)
                break
            if args.cmd == "test-spawn" and args.no_deck and any(
                "ready:" in str(m.get("message", "")) for m in listener.messages
            ):
                break
            if args.cmd == "test-spawn" and any(
                "[DeckPicker]" in str(m.get("message", "")) for m in listener.messages
            ):
                time.sleep(1.5)  # let any trailing errors arrive
                break
    finally:
        listener.stop()
    errors = [m for m in listener.messages if m.get("messageID") == 3]
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
