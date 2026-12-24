"""Run Particula without a window, with a time limit, and read what it reports.

    from particula.params import Params
    from particula.runner import run

    p = Params.template().update({"Grain Count Goal": 200})
    r = run(exe, p, workdir, psd={"Mono": [(1.0, 1.0)]}, timeout=180)
    r.exit_code, r.timed_out, r.saved, r.results_path, r.events("LOST")

Before a run starts, run.log in the work folder and the output files of an earlier run in the
same save folder (OUTPUT_FILES: Results.dat, Results_poured.dat, RunInfo.json, Shapes.json,
TapCurve.csv) are deleted, so every file found afterwards is this run's.
Before anything is written or deleted, the save folder, the PSD folder and every PSD file to be
written are resolved (real paths, links followed) and must lie strictly inside the work folder;
a name part the program refuses (ending in a dot or a space, '~' and a digit, a ':' that is not
a drive letter's on Windows) is refused here too. Otherwise run() raises ValueError and nothing
on disk has changed.

The program and everything it starts are stopped with it: at the time limit, when `stop` (a
threading.Event) is set, and when this Python process dies. On Windows each run is started
suspended inside its own job object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (ctypes, no extra
package), so the player's crash handler is in the job too, and the job is ended as a whole.
The command line (`python -m particula card run`, through use_session_job()) also puts its own
Python process in a session job with the same limit, held only there: every process it starts
is in that job from its creation, so a run caught between its suspended start and its own job
ends with the tool too. A library call (run(), card.run_card()) does not, so processes the
caller starts afterwards are not tied to it. On
Linux each run gets its own session and its process group is killed. (PR_SET_PDEATHSIG is not
used: it would need preexec_fn, which is unsafe with the threads that run seeds at once, so on
Linux a parent killed with SIGKILL leaves its runs going until their own Max Run Time.)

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
import signal
import subprocess
import time
from dataclasses import dataclass, field

from .params import Params, fmt_number

OUTPUT_FILES = ("Results.dat", "Results_poured.dat", "RunInfo.json", "Shapes.json", "TapCurve.csv")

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
    interrupted: bool = False      # stopped through `stop` (Ctrl+C in card run)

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


_SHORT_NAME = re.compile(r"~[0-9]")


def ambiguous_part(value: str) -> str | None:
    """The part of a path that Windows would not take at face value, or None (the program's rule,
    FileOperations.AmbiguousPart): a part other than `.` and `..` that ends in a dot or a space or
    holds '~' and a digit; on Windows also a ':' that does not follow a drive letter at the start."""
    for part in re.split(r"[\\/]", value):
        if part in ("", ".", ".."):
            continue
        if part.endswith((".", " ")) or _SHORT_NAME.search(part):
            return part
    if os.name == "nt":
        for k, ch in enumerate(value):
            if ch == ":" and not (k == 1 and value[0].isascii() and value[0].isalpha()):
                return value
    return None


_LONG = "\\\\?\\"            # the Windows prefix \\?\ of a path taken literally
_LONG_UNC = "\\\\?\\UNC\\"


def real_path(path: str) -> str:
    """os.path.realpath without the Windows prefix \\\\?\\ it can leave behind. realpath strips the
    prefix only after it resolves the bare path a second time with the same outcome; when another
    thread or process creates the folder (or its parent) between the two, the outcomes differ and
    the prefix stays, and a ':' check then refuses the path. Seen when eight runs were started at
    the same moment in new folders. A path given with the prefix keeps it."""
    full = os.path.realpath(path)
    if os.name == "nt" and full.startswith(_LONG) and not str(path).startswith(_LONG):
        full = "\\\\" + full[len(_LONG_UNC):] if full.startswith(_LONG_UNC) else full[len(_LONG):]
    return full


def _strictly_inside(child: str, parent: str) -> bool:
    c, p = os.path.normcase(child), os.path.normcase(parent)
    prefix = p if p.endswith(os.sep) else p + os.sep
    return c != p and c.startswith(prefix)


def resolve_inside(base: str, value: str, what: str, suffix: str = "") -> str:
    """The real path of `value` + suffix taken relative to the real folder `base`; ValueError
    unless it is strictly inside `base` and no part of `value` is ambiguous."""
    if value is None or not str(value).strip():
        raise ValueError(f"{what} is empty")
    bad = ambiguous_part(value)
    if bad is not None:
        raise ValueError(f"{what} = {value!r}: {bad!r} ends in a dot or a space, holds '~' and a "
                         "digit, or holds a ':' that is not a drive letter's; the program refuses it")
    full = real_path(os.path.join(base, value + suffix))
    if not _strictly_inside(full, base):
        raise ValueError(f"{what} = {value!r} resolves to {full}, which is not inside {base}")
    return full


def use_session_job():
    """For the command line only: from the next run on, this Python process is in a job that ends
    every process it started when it dies (see the module text). Not for library callers."""
    _Child._session_wanted = True


class _Child:
    """A started program run that can be killed with everything it started (see the module text)."""

    def __init__(self, args, cwd):
        self.job = None
        if os.name == "nt":
            self.proc = self._start_in_job(args, cwd)
        else:
            self.proc = subprocess.Popen(args, cwd=cwd, start_new_session=True)

    _session = None          # this Python's session job (see the module text): None not tried, 0 failed
    _session_wanted = False  # set by use_session_job(): only the command line asks for it

    @classmethod
    def _session_job(cls, k32, make_job):
        if cls._session is None:
            job = make_job()
            if job and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()):
                cls._session = job
            else:
                if job:
                    k32.CloseHandle(job)
                cls._session = 0
        return cls._session

    def _start_in_job(self, args, cwd):
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.GetCurrentProcess.restype = wintypes.HANDLE

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount",
                                                       "OtherOperationCount", "ReadTransferCount",
                                                       "WriteTransferCount", "OtherTransferCount")]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        def make_job():
            j = k32.CreateJobObjectW(None, None)
            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if j and not k32.SetInformationJobObject(j, 9, ctypes.byref(info), ctypes.sizeof(info)):
                k32.CloseHandle(j)
                j = None
            return j

        if _Child._session_wanted:
            self._session_job(k32, make_job)
        job = make_job()
        if not job:
            return subprocess.Popen(args, cwd=cwd)              # no job: started as before
        try:
            proc = subprocess.Popen(args, cwd=cwd, creationflags=0x4)   # CREATE_SUSPENDED
        except BaseException:
            k32.CloseHandle(job)                                 # a failed start leaves no handle behind
            raise
        ok = k32.AssignProcessToJobObject(job, int(proc._handle))
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
        ntdll.NtResumeProcess.restype = ctypes.c_long            # NTSTATUS: 0 or more is success
        status = ntdll.NtResumeProcess(int(proc._handle))
        if status < 0:
            if ok:
                k32.TerminateJobObject(job, 1)
            proc.kill()
            proc.wait()
            k32.CloseHandle(job)
            raise OSError(f"the program could not be started: resuming it failed (NTSTATUS {status & 0xffffffff:#010x})")
        if ok:
            self.job, self._k32 = job, k32
        else:
            k32.CloseHandle(job)
        return proc

    def kill(self):
        """End the run and every process it started."""
        if self.job is not None:
            self._k32.TerminateJobObject(self.job, 1)
        elif os.name != "nt":
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        try:
            self.proc.kill()
        except OSError:
            pass
        self.proc.wait()

    def close(self):
        if self.job is not None:
            self._k32.CloseHandle(self.job)      # KILL_ON_JOB_CLOSE: ends anything still in the job
            self.job = None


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
        extra_args: list[str] | None = None, workers: int | None = 1, stop=None) -> RunResult:
    """Run the program once in `workdir` and wait for it.

    params: a Params object, or the path of a parameter file.
    psd: {name: [(diameter, proportion), ...]} files to write into the PSD folder first.
    timeout: wall-clock seconds; at the limit the process is killed and timed_out is True.
    workers: job worker threads of the Unity player (its -job-worker-count option); None leaves the
        choice to the program. The player starts one worker per logical core, and runs sharing a
        machine then fight over the cores: one worker per run is several times faster and gives the
        same files. The program limits itself to one without a window, but threads the player made
        before that keep running, so the option at start-up is faster still. An explicit
        -job-worker-count in extra_args wins.
    stop: a threading.Event; when it is set the run is killed (with everything it started) and the
        result has interrupted = True. If set before the start, nothing is started.
    """
    exe = os.path.abspath(exe)
    p = params if isinstance(params, Params) else Params.load(params)
    # Every path checked before anything is written or deleted (ValueError leaves the disk as it was)
    workdir = real_path(os.path.abspath(workdir))
    bad = ambiguous_part(workdir)
    if bad is not None:
        raise ValueError(f"work folder {workdir!r}: {bad!r} is a name part the program refuses")
    if os.path.dirname(workdir) == workdir:
        raise ValueError(f"work folder {workdir!r} is a root; the program refuses it")
    pdf_folder = resolve_inside(workdir, p.get("PDF Folder Name", "PDFs"), "PDF Folder Name")
    save_folder = resolve_inside(workdir, p.get("Save Folder Name", "Output1"), "Save Folder Name")
    for name in psd or {}:
        resolve_inside(pdf_folder, name, f"PSD name {name!r}", ".txt")
    os.makedirs(workdir, exist_ok=True)
    for name, rows in (psd or {}).items():
        write_psd(pdf_folder, name, rows)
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
    if workers is not None and "-job-worker-count" not in args:
        args += ["-job-worker-count", str(int(workers))]

    start = time.monotonic()
    if stop is not None and stop.is_set():
        r = RunResult(None, False, 0.0, workdir, save_folder, log_path, interrupted=True)
        return r
    child = _Child(args, workdir)
    timed_out = interrupted = False
    try:
        while True:
            left = timeout - (time.monotonic() - start)
            try:
                code = child.proc.wait(timeout=max(0.0, min(0.5, left)))
                break
            except subprocess.TimeoutExpired:
                if stop is not None and stop.is_set():
                    child.kill()
                    code, interrupted = None, True
                    break
                if left <= 0:
                    child.kill()
                    code, timed_out = None, True
                    break
    except BaseException:
        child.kill()
        raise
    finally:
        child.close()
    result = RunResult(code, timed_out, time.monotonic() - start, workdir, save_folder, log_path,
                       interrupted=interrupted)
    result.log_events = parse_events(result.log_text())
    return result
