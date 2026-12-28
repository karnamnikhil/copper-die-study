"""
STEP 3 - LS-DYNA runs the model of one die (student licence: one job at a time, at most 128 000 elements).

Input    <run folder>/<name>.k
Output   d3plot, d3plot01 ... (pictures), rcforc (contact force), glstat (energies), solver_log.txt

The run ends at the end of the pull, or earlier by itself when the wire is torn (see step2_model.py).
"""
import contextlib
import json
import os
import re
import subprocess
import time

from common import THREADS, end_time, program

SCRATCH = ("d3dump*", "d3hsp", "matsum", "group_file", "status.out", "bg_switch", "kill_by_pid", "lspost.*")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def busy():
    """True if an LS-DYNA job is running on this computer."""
    out = subprocess.run(["tasklist"], capture_output=True, text=True, check=False, creationflags=NO_WINDOW)
    return any(name in out.stdout.lower() for name in ("ls-dyna", "lsdyna"))


def state(folder):
    """'torn' (LS-DYNA stopped at the break), 'full' (whole pull done), or 'failed' (no normal end)."""
    f = folder / "solver_log.txt"
    log = f.read_text(errors="ignore") if f.exists() else ""
    if "N o r m a l" not in log:
        return "failed"
    end = end_time(json.loads((folder / "inputs.json").read_text())["pull"])
    t = re.findall(r"Problem time\s*=\s*(\S+)", log)
    return "torn" if t and float(t[-1]) < 0.995 * end else "full"


def follow(c):
    """A window with the messages of LS-DYNA, live while it runs. Closing it does not stop LS-DYNA."""
    text = (f"$host.UI.RawUI.WindowTitle = 'LS-DYNA  {c.name}'; Get-Content solver_log.txt -Wait | ForEach-Object "
            "{ $_; if ($_ -match 't e r m i n a t i o n') { break } }")
    subprocess.Popen(["powershell", "-NoLogo", "-NoProfile", "-NoExit", "-Command", text], cwd=c.folder,
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def solve(c, log=print, progress=None, every=5, show=False):
    """Run case c; progress(percent) is called while it runs. Returns state(folder); RuntimeError if it failed.
    show=True: with the live window of follow()."""
    if busy():
        raise RuntimeError("another LS-DYNA job is running (the student licence allows one): wait for it or stop it")
    solver, end = program("lsdyna"), end_time(json.loads((c.folder / "inputs.json").read_text())["pull"])
    t0 = time.time()
    with open(c.folder / "solver_log.txt", "w") as out:
        p = subprocess.Popen([str(solver), f"i={c.name}.k", f"ncpu={THREADS}", "memory=20m"], cwd=c.folder,
                             stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                             env={**os.environ, "LSTC_BINARY": "32ieee"})      # d3plot in 32 bit: half the size
        if show:
            follow(c)
        while p.poll() is None:
            time.sleep(every)
            t = re.findall(r"\st\s+(\d\S+)\s+dt", (c.folder / "solver_log.txt").read_text(errors="ignore"))
            if progress and t:
                progress(min(99, round(100 * float(t[-1]) / end)))
    s = state(c.folder)
    if s == "failed":
        tail = (c.folder / "solver_log.txt").read_text(errors="ignore").strip().splitlines()[-12:]
        raise RuntimeError("LS-DYNA did not end normally:\n" + "\n".join(tail))
    for pattern in SCRATCH:
        for f in c.folder.glob(pattern):
            with contextlib.suppress(OSError):              # open in another program: it may stay
                f.unlink()
    what = "the wire is torn" if s == "torn" else "the whole pull is done"
    log(f"LS-DYNA: {what} ({(time.time() - t0) / 60:.1f} min)")
    return s
