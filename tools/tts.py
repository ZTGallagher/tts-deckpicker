#!/usr/bin/env python3
"""Talk to a running Tabletop Simulator through its External Editor API.

TTS listens on localhost:39999 for commands and sends prints, errors and
return values back to localhost:39998 (each message is a separate TCP
connection carrying one JSON object).

    python3 tools/tts.py exec "return #getAllObjects()"
    python3 tools/tts.py test-spawn          # spawn dist/DeckPicker.json and trigger a deck spawn
    python3 tools/tts.py test-spawn --wait 30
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
            print(f"[tts print] {msg.get('message')}")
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


def test_spawn_lua(spawn_deck: bool = True) -> str:
    saved = json.loads((ROOT / "dist" / "DeckPicker.json").read_text(encoding="utf-8"))
    obj = saved["ObjectStates"][0]
    obj_json = json.dumps(obj)
    return f"""
local seated = getSeatedPlayers()
if #seated == 0 then return 'NO_SEATED_PLAYER' end
local color = seated[1]
local hand = Player[color].getHandTransform(1)
local old = getObjectFromGUID('{obj['GUID']}')
if old then destroyObject(old) end
-- Off to the player's left, clear of where the importer drops the deck/commander.
local pos = hand and (hand.position + hand.forward * 13 - hand.right * 12) or {{0, 2, 0}}
local tablet = spawnObjectJSON({{
  json = {lua_long_string(obj_json)},
  position = {{pos.x or pos[1], 2, pos.z or pos[3]}},
}})
if {'true' if spawn_deck else 'false'} then
  Wait.frames(function() tablet.call('testSpawn', {{ color = color }}) end, 30)
end
return 'spawned tablet ' .. tablet.getGUID() .. ', triggering deck spawn for ' .. color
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
    args = ap.parse_args()

    listener = Listener()
    try:
        if args.cmd == "exec":
            exec_lua(args.code)
        else:
            exec_lua(test_spawn_lua(not args.no_deck))
        deadline = time.time() + args.wait
        while time.time() < deadline:
            time.sleep(0.2)
            if args.cmd == "test-spawn" and args.no_deck and listener.messages:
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
