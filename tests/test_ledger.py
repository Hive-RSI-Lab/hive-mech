"""mech.ledger: the product box's design values checked through pcb-flow's eng/.

Needs eng/ (MECH_ENG, or pcb-flow beside this repo; CI checks it out):
skipped without it, as the build is."""
import copy
import json
import types
from pathlib import Path

import pytest

from conftest import ROOT
from mech import ledger
from mech.cli import load_script, main

pytestmark = pytest.mark.skipif(ledger.eng_root() is None, reason="no eng/ (set MECH_ENG)")

ENC = ROOT / "examples" / "product" / "enclosure"


def _script(tmp_path, values, entries=None):
    """A LEDGER on the product's ledger file (or entries of its own) in tmp_path."""
    led = json.loads((ENC / "core_box.calcs.json").read_text())
    if entries is not None:
        led["entries"] = entries(led["entries"])
    (tmp_path / "box.calcs.json").write_text(json.dumps(led))
    mod = types.SimpleNamespace(LEDGER={"file": "box.calcs.json", "values": values})
    return tmp_path / "box.py", mod


def _values():
    import core_box  # noqa: F401  (examples/product/enclosure on sys.path below)
    return copy.deepcopy(core_box.LEDGER["values"])


@pytest.fixture(autouse=True)
def _enc_path(monkeypatch):
    monkeypatch.syspath_prepend(str(ENC))


def _kinds(res):
    return {f["kind"] for f in res["findings"] if f["severity"] == "error"}


@pytest.mark.parametrize("variant", ["lite", "plus", "ultra"])
def test_product_values_all_backed(variant):
    script = ENC / f"{variant}.py"
    res = ledger.check(script, load_script(script))
    assert res["ok"], ledger.summary(res)
    assert res["summary"]["missing"] == 0
    assert res["summary"]["backed_by_calc"] == 1 and res["summary"]["fixed_or_exempt"] == 6
    assert res["values"]["WALL"] == pytest.approx(2.4e-3)
    assert 0 < res["summary"]["min_margin"] < 0.5      # 667 N preload against 850 N


def test_drift_fails(tmp_path):
    v = _values()
    v["WALL"] = (2.0, "mm")                             # the box changed, its entry did not
    res = ledger.check(*_script(tmp_path, v))
    assert not res["ok"] and "value_drift" in _kinds(res)


def test_value_no_entry_backs_is_missing(tmp_path):
    v = _values()
    v["GAP_N"] = (0.6, "mm")
    res = ledger.check(*_script(tmp_path, v))
    assert not res["ok"] and "value_missing" in _kinds(res) and res["summary"]["missing"] == 1


def test_over_torque_breaks_the_strip_limit(tmp_path):
    v = _values()
    v["LID_SCREW_TORQUE"] = (0.6, "N*m")                # 1000 N preload: strips the formed thread

    def retorque(entries):
        for e in entries:
            if e["id"] == "lid-screw":
                e["sets"] = {"LID_SCREW_TORQUE": 0.6}
        return entries
    res = ledger.check(*_script(tmp_path, v, retorque))
    assert not res["ok"] and "margin_negative" in _kinds(res)


def test_unknown_unit_is_an_error(tmp_path):
    v = _values()
    v["WALL"] = (2.4, "inch")
    with pytest.raises(SystemExit, match="unit"):
        ledger.check(*_script(tmp_path, v))


def test_no_ledger_no_check():
    assert ledger.check(ENC / "x.py", types.SimpleNamespace()) is None


def test_cli_ledger(capsys):
    assert main(["ledger", str(ENC / "plus.py")]) == 0
    assert "ledger core_box.calcs.json: ok" in capsys.readouterr().out
