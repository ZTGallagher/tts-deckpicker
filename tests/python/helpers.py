"""Shared paths and the luajit round-trip helper."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from tests.python import ROOT  # noqa: F401  (also installs the offline guards)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LUAJIT = shutil.which("luajit")

# Canonical dump of a Lua value: strings as hex bytes, tables as sorted key=value
# pairs. py_dump() below produces the same text for the Python value that
# build_object.lua_literal() was given, so equal dumps mean a lossless round trip.
LUA_DUMP = r"""
local function hex(s) return (s:gsub('.', function(c) return string.format('%02x', c:byte()) end)) end
local function dump(v)
  local t = type(v)
  if t == 'string' then return 's' .. hex(v) .. ';'
  elseif t == 'number' then
    if v == math.floor(v) and math.abs(v) < 2^53 then return 'n' .. string.format('%d', v) .. ';' end
    return 'f' .. string.format('%.17g', v) .. ';'
  elseif t == 'boolean' then return v and 'T;' or 'F;'
  elseif t == 'table' then
    local parts = {}
    for k, x in pairs(v) do parts[#parts + 1] = dump(k) .. '=' .. dump(x) end
    table.sort(parts)
    return '{' .. table.concat(parts, ',') .. '}'
  end
  error('unexpected type ' .. t)
end
"""


def py_dump(v) -> str:
    if isinstance(v, bool):
        return "T;" if v else "F;"
    if isinstance(v, int):
        return f"n{v};"
    if isinstance(v, float):
        return f"n{int(v)};" if v.is_integer() else "f" + format(v, ".17g") + ";"
    if isinstance(v, str):
        return "s" + v.encode("utf-8").hex() + ";"
    if isinstance(v, (list, tuple)):
        items = [x for x in v if x is not None]
        return "{" + ",".join(sorted(py_dump(i + 1) + "=" + py_dump(x) for i, x in enumerate(items))) + "}"
    if isinstance(v, dict):
        return "{" + ",".join(sorted(py_dump(k) + "=" + py_dump(x) for k, x in v.items() if x is not None)) + "}"
    raise TypeError(type(v).__name__)


def run_lua(source: str, timeout: float = 20) -> subprocess.CompletedProcess:
    with tempfile.NamedTemporaryFile("w", suffix=".lua", encoding="utf-8", delete=False) as f:
        f.write(source)
        path = f.name
    try:
        return subprocess.run([LUAJIT, path], capture_output=True, timeout=timeout)
    finally:
        Path(path).unlink(missing_ok=True)


def lua_eval_dump(literal: str) -> str:
    """Evaluate a Lua expression with luajit and return its canonical dump."""
    r = run_lua(LUA_DUMP + "io.write(dump(" + literal + "))")
    if r.returncode != 0:
        raise AssertionError("luajit rejected the literal: " + r.stderr.decode("utf-8", "replace"))
    return r.stdout.decode("ascii")
