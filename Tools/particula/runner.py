"""Run Particula without a window, with a time limit, and read what it reports.

    from particula.params import Params
    from particula.runner import run

    p = Params.template().update({"Grain Count Goal": 200})
    r = run(exe, p, workdir, psd={"Mono": [(1.0, 1.0)]}, timeout=180)
    r.exit_code, r.timed_out, r.saved, r.results_path, r.events("LOST")

Before a run starts, the output files of an earlier run in the same save folder (Results.dat,
Results_poured.dat, RunInfo.json) are deleted, so every file found afterwards is this run's.

Two builds are supported (docs/FANG_LAB_SPEC.md):
- the lab build takes `-params` and `-project`, so nothing is written next to the program;
- the 1.3 build reads `<exe>_Data/Parameters.txt` and resolves `./` against the working
  directory. For it the parameter file is copied into `_Data` (pass `legacy=True`), so two
  legacy runs of the same program must not overlap.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field

from .params import Params, fmt_number

OUTPUT_FILES = ("Results.dat", "Results_poured.dat", "RunInfo.json")

EVENT = re.compile(r"^PARTICULA (\w+)\s*(.*)$")


@dataclass
class RunResult:
    exit_code: int | None          # None when the run was killed at the time limit
    timed_out: bool
    seconds: float
    workdir: str
    save_folder: str
    log_path: str
    log_events: list[tuple[str, dict]] = field(default_factory=list)

    @property
    def results_path(self) -> str:
        return os.path.join(self.save_folder, "Results.dat")

    @property
    def run_info_path(self) -> str:
        return os.path.join(self.save_folder, "RunInfo.json")

    @property
    def poured_path(self) -> str:
        return os.path.join(self.save_folder, "Results_poured.dat")

    @property
    def saved(self) -> bool:
        """True when the run ended with exit code 0 and wrote Results.dat."""
        return self.exit_code == 0 and os.path.isfile(self.results_path)

    @property
    def poured_saved(self) -> bool:
        """True when this run wrote Results_poured.dat (it can, validly, after exit 5)."""
        return os.path.isfile(self.poured_path)

    def events(self, kind: str) -> list[dict]:
        return [fields for k, fields in self.log_events if k == kind]

    def log_text(self) -> str:
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except OSError:
            return ""


def parse_events(log_text: str) -> list[tuple[str, dict]]:
    """The `PARTICULA <KIND> key=value ...` lines of a log, in order."""
    out = []
    for line in log_text.splitlines():
        m = EVENT.match(line.strip())
        if not m:
            continue
        fields = {}
        try:
            for token in shlex.split(m.group(2)):
                if "=" in token:
                    k, v = token.split("=", 1)
                    fields[k] = v
        except ValueError:
            fields = {"raw": m.group(2)}
        out.append((m.group(1), fields))
    return out


def write_psd(folder: str, name: str, rows) -> str:
    """Write one PSD file: rows of (diameter, proportion)."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name + ".txt")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for d, p in rows:
            fh.write(f"{fmt_number(d)},{fmt_number(p)}\n")
    return path


def run(exe: str, params: Params | str, workdir: str, *, psd: dict | None = None,
        timeout: float = 600, legacy: bool = False, seed: int | None = None,
        extra_args: list[str] | None = None) -> RunResult:
    """Run the program once in `workdir` and wait for it.

    params: a Params object, or the path of a parameter file.
    psd: {name: [(diameter, proportion), ...]} files to write into the PSD folder first.
    timeout: wall-clock seconds; at the limit the process is killed and timed_out is True.
    """
    exe = os.path.abspath(exe)
    workdir = os.path.abspath(workdir)
    os.makedirs(workdir, exist_ok=True)
    p = params if isinstance(params, Params) else Params.load(params)
    pdf_folder = os.path.join(workdir, p.get("PDF Folder Name", "PDFs"))
    for name, rows in (psd or {}).items():
        write_psd(pdf_folder, name, rows)
    save_folder = os.path.join(workdir, p.get("Save Folder Name", "Output1"))
    log_path = os.path.join(workdir, "run.log")
    for stale in [log_path] + [os.path.join(save_folder, f) for f in OUTPUT_FILES]:
        if os.path.exists(stale):
            os.remove(stale)

    args = [exe, "-batchmode", "-nographics", "-logFile", log_path]
    if legacy:
        data = os.path.splitext(exe)[0] + "_Data"
        p.save(os.path.join(data, "Parameters.txt"))
    else:
        args += ["-params", p.save(os.path.join(workdir, "Parameters.txt")), "-project", workdir + os.sep]
        if seed is not None:
            args += ["-seed", str(seed)]
    args += extra_args or []

    start = time.monotonic()
    proc = subprocess.Popen(args, cwd=workdir)
    timed_out = False
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        code, timed_out = None, True
    result = RunResult(code, timed_out, time.monotonic() - start, workdir, save_folder, log_path)
    result.log_events = parse_events(result.log_text())
    return result
