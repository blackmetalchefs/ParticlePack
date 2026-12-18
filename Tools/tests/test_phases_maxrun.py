"""Max Run Time cuts a long tap phase short with exit 5 (docs/FANG_LAB_SPEC.md, section 2).

A 150-grain pack reaches the tap phase about 10 s (wall clock) after the start on an idle PC;
10000 taps at the default 0.8 per second would take 12500 simulated seconds. The 120 s cap leaves
a margin of more than ten times for a PC busy with other simulations, and is still far short of
the tap phase's end, so the run ends inside the tap phase.
"""
import os

from particula.params import Params
from particula.runner import run

MONO = {"Mono": [(1.0, 1.0)]}


def test_max_run_time_cuts_a_long_tap_phase(exe, tmp_path):
    p = Params.template().update({"Grain Count Goal": 150, "Estimated Porosity": 0.55,
                                  "Tap Count": 10000, "Save Poured State": True, "Max Run Time": 120})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=400, seed=41)
    assert not r.timed_out, r.log_text()[-3000:]
    assert r.exit_code == 5, r.log_text()[-3000:]
    errors = r.events("ERROR")
    assert len(errors) == 1 and errors[0]["code"] == "5"
    assert [f["name"] for f in r.events("PHASE")] == ["deposit", "settle", "tap"]
    # the poured pack was saved before the taps began; the final pack never was
    assert [s["state"] for s in r.events("SAVED")] == ["poured"]
    assert r.poured_saved and not r.saved
    assert not os.path.isfile(r.results_path)
    assert r.events("DONE") == []
