"""An enclosure's design values checked through pcb-flow's eng/ ledger.

A script (or a module it imports, like the product's core_box.py) names
its design values and the ledger that backs them:

    LEDGER = {
        "file": "core_box.calcs.json",            # relative to the script
        "values": {"WALL": (WALL, "mm"),          # name -> (value, unit)
                   "LID_SCREW_TORQUE": (0.4, "N*m")},
    }

The ledger is eng-ledger/1 (pcb-flow's eng/ledger.py: an entry per value,
backed by a calc with limits or fixed by a written rule), in SI. mech hands
it the values converted to SI and asks eng to check them: a value no entry
sets is value_missing, a value off what its entry says is value_drift, a
calc whose result breaks its limit is margin_negative. `mech build` and
`mech fit` run it after the fit check and fail on any error; `mech ledger`
runs it alone. build writes out/ledger.json (the SI values and eng's
findings).

eng/ is pure Python with no KiCad in it; mech finds it in MECH_ENG (a
directory with eng/ in it, e.g. a hive-pcb-flow checkout), else beside
this module as the pcb-flow (or hwde) module. Not found, the check is
skipped with a warning and nothing fails.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# unit -> factor to SI; the ledger is in SI, mech's scripts in mm
UNITS = {"mm": 1e-3, "m": 1.0, "deg": 1.0, "N": 1.0, "N*m": 1.0, "MPa": 1e6, "1": 1.0}


def eng_root() -> Path | None:
    """The directory holding eng/ (see the module doc), or None."""
    env = os.environ.get("MECH_ENG")
    cands = [Path(env)] if env else [ROOT.parent / "pcb-flow", ROOT.parent / "hwde"]
    for c in cands:
        if (c / "eng" / "ledger.py").is_file():
            return c.resolve()
    if env:
        raise SystemExit(f"MECH_ENG={env}: no eng/ledger.py there")
    return None


def _eng_ledger(root: Path):
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return importlib.import_module("eng.ledger")


def values(spec: dict) -> dict:
    """LEDGER["values"] in SI: name -> float."""
    out = {}
    for name, v in spec["values"].items():
        try:
            val, unit = v
        except (TypeError, ValueError):
            raise SystemExit(f"LEDGER value {name}: give (value, unit), got {v!r}") from None
        if unit not in UNITS:
            raise SystemExit(f"LEDGER value {name}: unit {unit!r} is not one of {', '.join(UNITS)}")
        out[name] = float(val) * UNITS[unit]
    return out


def check(script: Path, mod) -> dict | None:
    """Check the script's LEDGER; None when it has none or eng/ isn't found.

    The result is eng's check() result plus "ledger" (the file), "eng" (where
    eng came from), "values" (SI) and "ok" (no error finding)."""
    spec = getattr(mod, "LEDGER", None)
    if not spec:
        return None
    path = Path(script).parent / spec["file"]
    if not path.is_file():
        raise SystemExit(f"{script}: LEDGER file {path} not found")
    vals = values(spec)
    root = eng_root()
    if root is None:
        print(f"warning: ledger {path.name} not checked: eng/ not found (set MECH_ENG to a "
              "hive-pcb-flow checkout)", file=sys.stderr)
        return None
    L = _eng_ledger(root)
    res = L.check(L.load(path), vals, list(vals))
    res.update(ledger=str(path), eng=str(root), values=vals,
               ok=not any(f["severity"] == "error" for f in res["findings"]))
    return res


def summary(res: dict) -> str:
    s = res["summary"]
    head = (f"ledger {Path(res['ledger']).name}: {'ok' if res['ok'] else 'FAIL'}, "
            f"{len(res['values'])} values, {s.get('backed_by_calc', 0)} by calc, "
            f"{s.get('fixed_or_exempt', 0)} fixed, {s.get('missing', 0)} missing")
    if s.get("min_margin") is not None:
        head += f", min margin {s['min_margin']:.0%}"
    lines = [head]
    for f in res["findings"]:
        if f["severity"] in ("error", "warn"):
            lines.append(f"  {f['severity']}: {f['kind']} {f.get('target') or f.get('id') or ''}: {f['msg']}")
    return "\n".join(lines)


def write(res: dict, out: Path) -> Path:
    p = Path(out) / "ledger.json"
    p.write_text(json.dumps(res, indent=1, default=str) + "\n", encoding="utf-8")
    return p
