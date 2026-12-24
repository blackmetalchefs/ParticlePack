"""One command for powder cards: `python -m particula <subcommand>` (run from Tools/).

    python -m particula import FILE [--format F] [--basis volume|number] [--sizes edges|centres]
                                    [--edge-side upper|lower] [--sheet S] [--column C] [--json]
    python -m particula library add FILE --library DIR --name NAME --material M --density RHO
                                    --density-source SRC [--size-source S] [--date YYYY-MM-DD]
    python -m particula library list  --library DIR
    python -m particula library check --library DIR
    python -m particula card check CARD [--library DIR] [--allow-outside]
    python -m particula card run   CARD [--library DIR] [--exe EXE] [--out DIR] [--parallel N]
                                        [--allow-outside]
    python -m particula report FOLDER [--json]
    (any command: --traceback shows the Python traceback of an unexpected error)

One entry point with subcommands, because a student should have to remember one command, not
five module names; the modules' own commands (`python -m particula.psd`, `.density`) stay for
the lower-level jobs. The program is found from --exe or the environment variable
PARTICULA_EXE; the library from --library (relative to the current folder), else the card's
`library` key (relative to the card's folder), else PARTICULA_LIBRARY (relative to the current
folder).
Files a card names must lie inside the card's folder or the --library folder; --allow-outside
(command line only, never a card key) lifts that for cards you wrote yourself.
Exit codes: 0 done; 1 a run failed, a seed has no pack, or a check found problems; 2 bad input
(the message names the file, the key or the line); 3 an unexpected error in the tool (a bug: run
again with --traceback and report it); 130 stopped with Ctrl+C (a card run writes the report for
the seeds that finished and stops the program runs it started); a card run stopped with SIGTERM
exits 143 and with SIGHUP 129, after doing the same. Killed outright (SIGKILL) on Linux, its runs
go on until their time limit.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import json
import os
import sys
from xml.etree.ElementTree import ParseError

# input that cannot be parsed: exit 2 with one line (the readers turn most of these into
# ValueError with the file and line named; this is the last resort)
INPUT_ERRORS = (ValueError, OSError, RecursionError, csv.Error, ParseError, UnicodeError)


def _safe_streams():
    """Print characters the console cannot show as escapes instead of failing (a cp1252 console
    and a header with µ or α)."""
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError, OSError):
            pass


def _import_options(a):
    cols = None
    if a.columns:
        cols = {}
        for item in a.columns:
            if "=" not in item:
                raise ValueError(f"--columns {item!r}: give role=header, e.g. --columns \"size=Size (um)\"")
            k, v = item.split("=", 1)
            cols[k.strip()] = int(v) if v.strip().isdigit() else v.strip()
    mesh = None if a.mesh is None else (a.mesh == "yes")
    wc = a.weight_column
    return {"basis": a.basis, "sizes": a.sizes, "edge_side": a.edge_side, "sheet": a.sheet,
            "column": (int(a.column) if a.column and a.column.isdigit() else a.column),
            "columns": cols, "mesh": mesh, "pan_lower_um": a.pan_lower_um, "unit_um": a.unit_um,
            "weight_column": (int(wc) if wc and wc.isdigit() else wc)}


def _import_cmd(a):
    from . import importers
    if a.to_plain is not None:
        if not a.to_plain.strip():
            raise ValueError("--to-plain needs a file name")
        if a.pan_lower_um is not None:
            raise ValueError("--to-plain cannot carry --pan-lower-um: a plain sieve file states the pan's lower "
                             "edge in its own first row (lower_um above 0 instead of 0, and that row is then read "
                             "as a class whose sizes are known). Leave out --pan-lower-um and edit that row of "
                             "the written file instead")
    sd = importers.read(a.file, a.format, **_import_options(a))
    if a.to_plain is not None:
        layout = importers.write_plain(sd, a.to_plain)
        print(f"wrote {a.to_plain} ({layout}); check it against the instrument's own report", file=sys.stderr)
    if a.json:
        print(json.dumps(sd.as_dict(), indent=2))
    else:
        print(sd.summary())
    return 0


def _library_cmd(a):
    from .library import Library
    lib_dir = a.library or os.environ.get("PARTICULA_LIBRARY")
    if not lib_dir:
        raise ValueError("give --library DIR or set PARTICULA_LIBRARY")
    lib = Library(lib_dir)
    if a.lcmd == "add":
        p = lib.add(a.name, a.file, material=a.material, density_g_cm3=a.density,
                    density_source=a.density_source, size_source=a.size_source, date=a.date,
                    format=a.format, **_import_options(a))
        print(f"added {p.name} to {lib.folder}")
        print(p.size.summary())
        return 0
    if a.lcmd == "list":
        rows = lib.list()
        if not rows:
            print(f"{lib.folder}: no powders")
        for r in rows:
            if r.get("problem"):
                print(f"{r['name']:<24} PROBLEM: {r['problem']}")
            else:
                print(f"{r['name']:<24} {r['material']:<22} {r['density_g_cm3']:>6.3g} g/cm3  {r['kind']:<12} "
                      f"{r['basis']:<6} basis, volume {r['percentiles']} as read  {r['date']}")
        return 0
    problems = lib.check()
    for pr in problems:
        print(pr)
    print(f"{len(lib.names())} powders, {len(problems)} problems")
    return 1 if problems else 0


def _card_cmd(a):
    from . import card, report
    c = card.read_card(a.card, a.library, allow_outside=a.allow_outside)
    plan = card.plan_card(c)
    if a.ccmd == "check" or not a.out:
        card.check_run_folder(a.card)
    if a.ccmd == "check":
        print(plan.choices_text(), end="")
        print("\nParameter file that would be written:\n")
        print(plan.params.text(), end="")
        print("\n" + card.summary_line(plan))
        print("Nothing has been run. Run it with: python -m particula card run "
              f"{a.card} --exe <Particula program>")
        return 0
    exe = a.exe or os.environ.get("PARTICULA_EXE")
    if not exe or not os.path.isfile(exe):
        raise ValueError("give --exe <Particula program> or set PARTICULA_EXE")
    if a.parallel is not None:
        if a.parallel < 1:
            raise ValueError(f"--parallel {a.parallel}: give 1 or more")
        card.check_parallel(a.parallel, "--parallel")
    out = card.check_out(a.out) if a.out else None
    _say(plan.choices_text())
    _say(card.summary_line(plan))
    from . import runner
    runner.use_session_job()         # the tool's own process: its runs end with it, however it ends
    with _stop_signals():            # SIGTERM / SIGHUP stop the card run as Ctrl+C does
        rep = card.run_plan(plan, out, exe, parallel=a.parallel, card_path=a.card,
                            log=lambda m: _say(m, flush=True))
        _say(report.text(rep), end="")
        if rep.get("interrupted"):
            how = rep.get("stopped_by", "Ctrl+C")
            _say(f"stopped with {how}: the report covers the seeds that finished", file=sys.stderr)
            return STOP_EXIT.get(how, 130)
    return 0 if all(r["saved"] for r in rep["seeds"]) else 1


def _say(*args, file=None, **kw):
    """print() for `card run`: a closed terminal or pipe (OSError, a closed stream) must not stop
    the run, the report or the exit code. The dead stream is then pointed at the null device, so
    that Python's own flush at exit does not fail (exit 120) either."""
    stream = sys.stdout if file is None else file
    kw.setdefault("flush", True)                 # a dead pipe is found here, not at Python's exit
    try:
        print(*args, file=stream, **kw)
    except (OSError, ValueError):
        _silence(stream)


def _silence(stream):
    try:
        fd = stream.fileno()
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, fd)
        os.close(null)
    except (OSError, ValueError, AttributeError):
        pass
    try:
        stream.flush()
    except (OSError, ValueError):
        pass


STOP_EXIT = {"Ctrl+C": 130, "SIGTERM": 143, "SIGHUP": 129}


class _Stopped(KeyboardInterrupt):
    """A stop signal, raised in the main thread so that card.run_plan handles it as Ctrl+C."""

    def __init__(self, how):
        super().__init__(how)
        self.how = how


@contextlib.contextmanager
def _stop_signals():
    """For `card run` on the command line only: Ctrl+C (SIGINT), SIGTERM and SIGHUP (where it
    exists) raise _Stopped in the main thread, which card.run_plan handles as Ctrl+C. Only the
    first one does: later ones are absorbed, so that the runs are all killed and the report is
    written, and the exit code is the first signal's. A signal inherited as ignored (SIG_IGN, as
    under nohup) is left ignored. The previous handlers are put back afterwards. Not installed on
    import nor by card.run_card or runner.run."""
    import signal
    import threading
    names = [n for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]
    old = {}
    fired = []
    if threading.current_thread() is threading.main_thread():
        def handler(signum, frame):
            if fired:
                return                    # a later stop: the first one is being carried out
            fired.append(signum)
            raise _Stopped("Ctrl+C" if signum == signal.SIGINT else signal.Signals(signum).name)
        for n in names:
            if signal.getsignal(getattr(signal, n)) is signal.SIG_IGN:
                continue
            old[n] = signal.signal(getattr(signal, n), handler)
    try:
        yield
    finally:
        for n, h in old.items():
            signal.signal(getattr(signal, n), h)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m particula",
                                 description="Powder cards for Particula: import size data, keep a powder "
                                             "library, check and run cards, print reports.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def import_opts(p):
        p.add_argument("--format", default="auto", help="auto, sald_dat, sald_csv, sald_xlsx, ls230, table, sieve, diameters")
        p.add_argument("--basis", choices=["volume", "number"])
        p.add_argument("--sizes", choices=["edges", "centres"])
        p.add_argument("--edge-side", choices=["upper", "lower"])
        p.add_argument("--sheet")
        p.add_argument("--pan-lower-um", type=float)
        p.add_argument("--column", help="diameter column (header text or 0-based index)")
        p.add_argument("--columns", action="append", metavar="ROLE=HEADER",
                       help="table column for a role (size, lower, upper, cum, cum_over, diff); repeat")
        p.add_argument("--mesh", choices=["yes", "no"], help="sieve sizes are mesh numbers (yes) or openings (no)")
        p.add_argument("--weight-column", help="sieve amount column (header text or 0-based index)")
        p.add_argument("--unit-um", type=float, help="microns per value of a diameter list whose header names no unit")

    i = sub.add_parser("import", help="read a size-data file and show what was read")
    i.add_argument("file")
    import_opts(i)
    i.add_argument("--json", action="store_true")
    i.add_argument("--to-plain", metavar="OUT.csv",
                   help="also write what was read as a plain size file (README, 'Plain size files'); never overwrites")

    lb = sub.add_parser("library", help="powder library")
    ls = lb.add_subparsers(dest="lcmd", required=True)
    add = ls.add_parser("add", help="add a powder from a size-data file")
    add.add_argument("file")
    add.add_argument("--library")
    add.add_argument("--name", required=True)
    add.add_argument("--material", required=True)
    add.add_argument("--density", type=float, required=True, help="true density, g/cm3")
    add.add_argument("--density-source", required=True, help="pycnometer, handbook, supplier ...")
    add.add_argument("--size-source")
    add.add_argument("--date", help="date of the size measurement, YYYY-MM-DD")
    import_opts(add)
    lib_help = "library folder (relative to the current folder; else $PARTICULA_LIBRARY)"
    add.set_defaults()
    for name in ("list", "check"):
        x = ls.add_parser(name)
        x.add_argument("--library", help=lib_help)

    cd = sub.add_parser("card", help="powder cards")
    cs = cd.add_subparsers(dest="ccmd", required=True)
    ck = cs.add_parser("check", help="read a card and show every automatic choice")
    ck.add_argument("card")
    ck.add_argument("--library", help="library folder, relative to the current folder (overrides the "
                    "card's own library key, which is relative to the card's folder)")
    rn = cs.add_parser("run", help="run a card")
    rn.add_argument("card")
    rn.add_argument("--library", help="library folder, relative to the current folder (overrides the "
                    "card's own library key, which is relative to the card's folder)")
    rn.add_argument("--exe")
    rn.add_argument("--out")
    rn.add_argument("--parallel", type=int)
    for x in (ck, rn):
        x.add_argument("--allow-outside", action="store_true",
                       help="let the card name files outside its folder and the --library folder, and "
                            "network paths (only for cards you trust)")

    rp = sub.add_parser("report", help="report of a card run")
    rp.add_argument("folder")
    rp.add_argument("--json", action="store_true")

    _safe_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    show_tb = "--traceback" in argv          # accepted anywhere on the line
    argv = [x for x in argv if x != "--traceback"]
    a = ap.parse_args(argv)
    a.traceback = show_tb
    try:
        if a.cmd == "import":
            return _import_cmd(a)
        if a.cmd == "library":
            return _library_cmd(a)
        if a.cmd == "card":
            return _card_cmd(a)
        from . import report
        return report.main([a.folder] + (["--json"] if a.json else []))
    except KeyboardInterrupt as exc:
        how = getattr(exc, "how", "Ctrl+C")
        _say(f"stopped with {how}", file=sys.stderr)
        return STOP_EXIT.get(how, 130)
    except INPUT_ERRORS as exc:
        if a.traceback:
            raise
        msg = " ".join(str(exc).split()) or type(exc).__name__
        print(f"error: {msg}", file=sys.stderr)
        return 2
    except Exception as exc:          # a bug in the tool: one line, the traceback on request
        if a.traceback:
            raise
        print(f"error: unexpected {type(exc).__name__}: {' '.join(str(exc).split())[:300]}; "
              "run with --traceback for details", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
