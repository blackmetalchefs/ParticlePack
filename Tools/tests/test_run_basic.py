"""A small pack runs without a window, saves and exits. Passes on the 1.3 build and the lab build."""
from particula.params import Params
from particula.runner import parse_events, run


def test_parse_events():
    log = 'noise\nPARTICULA LOST name=B1-G1-I7 d=0.5 exit=wall phase=deposit\nPARTICULA ERROR code=2 msg="duplicate key A"\n'
    assert parse_events(log) == [("LOST", {"name": "B1-G1-I7", "d": "0.5", "exit": "wall", "phase": "deposit"}),
                                 ("ERROR", {"code": "2", "msg": "duplicate key A"})]


def test_small_pack_saves_and_exits(exe, legacy, tmp_path):
    p = Params.template().update({"Grain Count Goal": 150})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, legacy=legacy)
    assert not r.timed_out, r.log_text()[-2000:]
    assert r.exit_code == 0
    assert r.saved
    with open(r.results_path) as fh:
        rows = fh.read().splitlines()
    assert rows[0].split()[:4] == ["Name", "PositionX", "PositionY", "PositionZ"]
    assert 100 <= len(rows) - 1 <= 150
