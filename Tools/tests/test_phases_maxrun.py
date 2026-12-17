"""Max Run Time cuts a long tap phase short with exit 5 (docs/FANG_LAB_SPEC.md, section 2).

A 150-grain pack reaches the tap phase about 10 s (wall clock) after the start; 10000 taps at
2 per second would take 5000 simulated seconds, so the 40 s cap ends the run inside the tap phase.
"""
import os

from particula.params import Params
from particula.runner import run

MONO = {"Mono": [(1.0, 1.0)]}


def test_max_run_time_cuts_a_long_tap_phase(exe, tmp_path):
    p = Params.template().update({"Grain Count Goal": 150, "Estimated Porosity": 0.55,
                                  "Tap Count": 10000, "Save Poured State": True, "Max Run Time": 40})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=180, seed=41)
    assert not r.timed_out, r.log_text()[-3000:]
    assert r.exit_code == 5, r.log_text()[-3000:]
    errors = r.events("ERROR")
    assert len(errors) == 1 and errors[0]["code"] == "5"
    assert [f["name"] for f in r.events("PHASE")] == ["deposit", "settle", "tap"]
    # the poured pack was saved before the taps began; the final pack never was
    assert [s["state"] for s in r.events("SAVED")] == ["poured"]
    assert os.path.isfile(os.path.join(r.save_folder, "Results_poured.dat"))
    assert not os.path.isfile(r.results_path)
    assert r.events("DONE") == []
