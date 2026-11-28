import json
import sys
import types

import pytest

from sesamek.intel import sesame_bridge as sb
from sesamek.intel.contracts import validate


def _fake_module(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m


class FakeStrategy:
    name = "fake_sesame"

    def decide(self, features):
        return {"action": "sell", "confidence": 0.9, "components": {"momentum": -1, "sentiment": 0, "onchain": 0},
                "explanation": "fake says sell"}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(sb.ENV_VAR, raising=False)
    yield
    for n in [n for n in sys.modules if n.startswith("fake_ext")]:
        del sys.modules[n]


def test_default_is_builtin():
    s = sb.load_strategy()
    assert isinstance(s, sb.FusedStrategy) and isinstance(s, sb.Strategy)


def test_builtin_output_valid_and_bullish():
    b = sb.build_brief(mock=True)
    assert not validate("Brief", b)
    assert b["signal"]["action"] == "BUY"
    assert not validate("FusedSignal", sb.FusedStrategy().decide({"candles": []}))
    assert sb.FusedStrategy().decide({"candles": []})["action"] == "HOLD"


def test_env_loads_external_class(monkeypatch):
    _fake_module("fake_ext_a", Strategy=FakeStrategy)
    monkeypatch.setenv(sb.ENV_VAR, "fake_ext_a")
    s = sb.load_strategy()
    out = s.decide({"candles": []})
    assert s.name == "fake_sesame" and out["action"] == "SELL" and not validate("FusedSignal", out)


def test_env_attr_instance_and_function(monkeypatch):
    _fake_module("fake_ext_b", inst=FakeStrategy(), decide=lambda f: {"action": "BUY", "confidence": 2})
    assert sb.load_strategy("fake_ext_b:inst").decide({})["action"] == "SELL"
    out = sb.load_strategy("fake_ext_b:decide").decide({})
    assert out["action"] == "BUY" and out["confidence"] == 1.0


def test_bad_module_falls_back():
    assert isinstance(sb.load_strategy("fake_ext_missing_zz"), sb.FusedStrategy)


def test_external_exception_and_garbage_become_hold():
    class Boom:
        def decide(self, f):
            raise RuntimeError("x")

    class Junk:
        def decide(self, f):
            return {"action": "YOLO"}

    _fake_module("fake_ext_c", Boom=Boom, Junk=Junk)
    for spec in ("fake_ext_c:Boom", "fake_ext_c:Junk"):
        out = sb.load_strategy(spec).decide({})
        assert out["action"] == "HOLD" and not validate("FusedSignal", out)


def test_contract_adapter():
    _fake_module("fake_ext_d", Strategy=FakeStrategy)
    ad = sb.load_sesame("fake_ext_d")
    r = ad.decide([], {})
    assert r == {"action": "SELL", "confidence": 0.9, "reason": "fake says sell"}
    assert sb.load_sesame().decide([], None)["action"] == "HOLD"


def test_build_brief_uses_env_strategy(monkeypatch):
    _fake_module("fake_ext_e", Strategy=FakeStrategy)
    monkeypatch.setenv(sb.ENV_VAR, "fake_ext_e")
    assert sb.build_brief(mock=True)["signal"]["action"] == "SELL"


def test_cli_demo_default(capsys):
    assert sb.main(["--demo"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["paper"] is True and out["network"] == "testnet-10" and out["action"] in ("BUY", "SELL", "HOLD")


def test_cli_demo_with_paid_brief_file(tmp_path, capsys, monkeypatch):
    f = tmp_path / "brief.json"
    f.write_text(json.dumps(sb.build_brief(mock=True)))
    _fake_module("fake_ext_f", Strategy=FakeStrategy)
    monkeypatch.setenv(sb.ENV_VAR, "fake_ext_f")
    assert sb.main(["--demo", "--brief", str(f)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["strategy"] == "fake_sesame" and out["action"] == "SELL"


def test_cli_rejects_invalid_brief(tmp_path, capsys):
    f = tmp_path / "bad.json"
    f.write_text("{}")
    assert sb.main(["--demo", "--brief", str(f)]) == 2
