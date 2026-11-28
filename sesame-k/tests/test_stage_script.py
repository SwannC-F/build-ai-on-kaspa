"""scripts/stage_demo.py: secret scrubbing, replay proof parsing, run.sh wiring (no server, no network)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("stage_demo", ROOT / "scripts" / "stage_demo.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_output_is_scrubbed(capsys):
    m = _load()
    m.SECRETS[:] = ["sup3r-s3cret-token"]
    m.out("header sup3r-s3cret-token end")
    assert "sup3r-s3cret-token" not in capsys.readouterr().out


def test_replay_prints_recorded_explorer_links(capsys):
    m = _load()
    m.replay_proofs()
    o = capsys.readouterr().out
    assert o.count("https://explorer-tn10.kaspa.org/txs/") >= 4


def test_run_sh_wires_stage_and_fallback():
    r = (ROOT / "run.sh").read_text()
    assert "stage)" in r and "stage-replay)" in r and "exec ./run.sh stage-replay" in r
    s = (ROOT / "scripts" / "stage_demo.py").read_text()
    assert "REPLAY / MOCK" in s and "return 10" in s and "SPEND_CAP_KAS = 5.0" in s
