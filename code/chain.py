"""
chain.py - the whole sequence with one command:  Rhino -> model (.k) -> LS-DYNA -> LS-PrePost -> results.

    python chain.py run --d1 2.1 --alpha 9     one die (or the reduction: --R 29.4; also --r_in --r_out --mesh coarse)
    python chain.py step --n 1 --d1 2.1        only one step of a die (1 to 5), then its program stays open to look
    python chain.py all                        the whole study:  1  nine published tests: is the model right?
                                                                2  does 2.5 -> 1.0 mm break?  at every angle
                                                                3  a light pass: the angles compared
                                                                4  the LS-OPT loop: the largest reduction
                                                                5  the final die: fine mesh, exact diameter
                                                                6  new dies: how good is LS-OPT's surface?
    python chain.py tests                      only 1 (real_tests.py)
    python chain.py lsopt                      only 4 and 5 ([lsopt] in inputs.ini, lsopt_link.py)
    python chain.py checkpoints                only 6 (checkpoints.py)
    python chain.py exit                       cross-check on another way: smallest exit diameter (exit_search.py)
    python chain.py breaking                   where the wire really breaks, for every angle (sharp corner)
    python chain.py results                    numbers, plots and reports of all runs again, without a new simulation
    python chain.py results --pictures         ... and the pictures of LS-PrePost (25 s per run) and LS-OPT as well
    python chain.py check                      self-test, 3 minutes: programs, die, model, search, LS-OPT, simulation

Every line goes to the screen and to results/log.txt; the window (START.bat) follows that file. A die that was already
run with the same inputs is not run again. A run made with other inputs (inputs.ini was changed) is moved to
runs/_superseded_<date>/ and never deleted.
"""
import argparse
import ctypes
import datetime as dt
import math
import msvcrt
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import common
from checks import checkpoints, real_tests, selftest
from common import ANGLES, D0, MIDDLE, PROGRAMS, RESULTS, START, STEP_D1, Case, case_from_d1, hand, hand_limit
from optimisation import exit_search, lsopt_link, lsopt_plots, lsopt_viewer
from steps import step1_rhino, step2_model, step3_solve, step4_prepost, step5_results

LOG, LOCK = RESULTS / "log.txt", RESULTS / "running.lock"
OUTPUT = ("d3plot*", "rcforc", "glstat", "messag", "solver_log.txt", "result.json")     # of an interrupted run


def log(text):
    """One line to the screen and, with the time, to results/log.txt."""
    print(text, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now():%d.%m. %H:%M:%S}  {text}\n")


_last = [""]


def mark(n, state, c, extra=""):
    """One line for the window: step number, run / done / warn / fail, the die. The same line is not repeated."""
    line = f">> {n} {state} {c.name} {extra}".rstrip()
    if line != _last[0]:
        log(line)
    _last[0] = line


def overview():
    """The overview report. An error in it is written to the log and stops neither the die nor the search."""
    try:
        step5_results.overview(log)
    except Exception:
        log("WARNING: the overview report was not written, the numbers are stored\n" + traceback.format_exc())


# ------------------------------------------------------------------------------------------------- one die
def same_inputs(c):
    """True if the stored run of die c was made with the inputs of today."""
    try:
        inp = common.load(c.folder)[1]
    except (OSError, ValueError, KeyError):
        return False
    return common.same(inp, c)


def run_case(c, rhino=True, pictures=True):
    """All steps for one die, continued where an earlier start ended. Returns its result numbers."""
    if common.SIM:
        return selftest.simulate(c)
    same = same_inputs(c)
    if same and (r := common.load(c.folder)[2]):
        log(f"{c.name}: already run with these inputs, {r['status']}")
        return r
    h = hand(c)
    log(f"--- {c.name}: {D0:g} -> {c.d1:.3f} mm, reduction {c.R:.1f} %, {c.alpha:g} deg. "
        f"Hand check: {h['force']:.0f} N, {h['ratio']:.2f} x wire strength -> {h['verdict']}")
    n = 1
    try:
        if not (same and step3_solve.state(c.folder) != "failed"):
            if (c.folder / "inputs.json").exists() and not same:
                put_aside(c)
            for pattern in OUTPUT:
                for f in c.folder.glob(pattern):
                    f.unlink()
            mark(1, "run", c)
            step1_rhino.draw([c], log, rhino=rhino)
            mark(1, "done", c)
            n = 2
            mark(2, "run", c)
            step2_model.build(c, log)
            mark(2, "done", c)
            n = 3
            mark(3, "run", c, "0 %")
            step3_solve.solve(c, log, lambda p: mark(3, "run", c, f"{p} %"), every=15)
            mark(3, "done", c)
        n = 5
        r, d = step5_results.analyse(c)
        if pictures:
            mark(4, "run", c)
            mark(4, "done" if prepost(c, d) else "warn", c)
        mark(5, "run", c)
        step5_results.write(c, r, d, log)
        overview()
        mark(5, "done", c)
    except Exception:
        mark(n, "fail", c)
        raise
    return r


def single_step(n, c):
    """Only step n of one die, by hand: then the program of this step stays open with the result."""
    if k := common.first_needed(n, c):
        raise RuntimeError(f"step {n} needs the result of step {k}: do step {k} first")
    if n > 2 and not same_inputs(c):
        raise RuntimeError("inputs.ini was changed after this model was made: start again with step 1")
    mark(n, "run", c, "0 %" if n == 3 else "")
    try:
        if n == 1:
            if (c.folder / "inputs.json").exists() and not same_inputs(c):
                put_aside(c)
            step1_rhino.draw([c], log, stay=True)
        elif n == 2:
            k = step2_model.build(c, log)
            subprocess.Popen(["notepad.exe", str(k)])
            step4_prepost.look_model(c)
        elif n == 3 and step3_solve.state(c.folder) != "failed":
            log(f"{c.name}: already simulated, this is the record of LS-DYNA")
            step3_solve.follow(c)
        elif n == 3:
            step3_solve.solve(c, log, lambda p: mark(3, "run", c, f"{p} %"), show=True)
        else:
            r, d = step5_results.analyse(c)
            if n == 4:
                prepost(c, d)
                step4_prepost.look_run(c, d.state)
            else:
                step5_results.write(c, r, d, log)
                overview()
                if r["ratio"]:
                    log(f"To LS-OPT go four numbers: load {100 * r['ratio']:.1f} %, pressure "
                        f"{r['pressure_max']:.0f} MPa, force {r['steady_force']:.0f} N, uniformity "
                        f"{r['uniformity']:+.3f}")
                os.startfile(c.folder / "report.html")
        mark(n, "done", c)
    except Exception:
        mark(n, "fail", c)
        raise


def prepost(c, d):
    """Step 4. A missing picture never stops the study: the numbers do not need LS-PrePost."""
    for attempt in (1, 2):
        try:
            step4_prepost.make(c, d.marks["end"], d.state, d.track.s, step5_results.curves(d), log)
            return True
        except (RuntimeError, OSError) as err:
            log(f"LS-PrePost, attempt {attempt}: {err}")
    log("No LS-PrePost pictures for this run. Later: python chain.py results --pictures")
    return False


def put_aside(c):
    """Move a run that was made with other inputs to runs/_superseded_<date>/."""
    old = common.RUNS / f"_superseded_{dt.datetime.now():%Y-%m-%d_%H%M}"
    old.mkdir(parents=True, exist_ok=True)
    shutil.move(str(c.folder), str(old / c.name))
    log(f"{c.name}: the run made with other inputs is now in runs/{old.name}")


# ------------------------------------------------------------------------------------------------- the study
def next_d1(alpha, res, mesh="fine"):
    """The next drawn diameter to try at this angle, None when the limit is found: first the hand limit, then outwards
    with growing steps, then halving, until a drawn and a torn die are STEP_D1 apart. Counted in steps of STEP_D1."""
    q = [r for r in res if r["alpha"] == alpha and r["mesh"] == mesh and not r["r_in"] and not r["r_out"]]
    torn = max((round(r["d1"] / STEP_D1) for r in q if r["status"] != "drawn"), default=round(0.3 * D0 / STEP_D1))
    drawn = min((round(r["d1"] / STEP_D1) for r in q if r["status"] == "drawn"), default=round(D0 / STEP_D1))
    if drawn - torn <= 1:
        return None
    guess = round(D0 * math.sqrt(1 - hand_limit(alpha) / 100) / STEP_D1)
    if guess <= torn:
        guess = min(torn + 1 + torn - guess, (torn + drawn) // 2)
    elif guess >= drawn:
        guess = max(drawn - 1 - (guess - drawn), (torn + drawn + 1) // 2)
    return guess * STEP_D1


ORDER = sorted(ANGLES, key=lambda a: abs(a - MIDDLE))                                         # the middle angle first


def published_tests():
    """Is the model right? Nine published drawing tests, simulated like every other die (real_tests.py)."""
    real_tests.run(log)
    if not common.SIM:
        overview()


def first_dies():
    """[study] start in inputs.ini: the goal (does the wire break?) and a light pass, at every angle."""
    for d1 in START:
        for a in ORDER:
            run_case(case_from_d1(d1, a))


def breaking(mesh="fine"):
    """Where the wire really breaks: a drawn and a torn die STEP_D1 apart, for every angle."""
    for a in ORDER:
        while d1 := next_d1(a, step5_results.all_results(), mesh):
            run_case(case_from_d1(round(d1, 4), a, mesh=mesh))
        lo, hi = step5_results.limits(step5_results.all_results(), mesh)[a]
        log(f"LIMIT {a:g} deg: drawn up to {lo or 0:.1f} %, torn from {hi or 100:.1f} % "
            f"(hand check: {hand_limit(a):.1f} %)")
    overview()


def lsopt():
    """The LS-OPT loop, then its best die as a die that can be ordered: fine mesh, exact diameter."""
    b = lsopt_link.run(log)
    lsopt_plots.draw()
    if not common.SIM:
        lsopt_viewer.save_all(log)
    if b:
        exit_search.final_die(b, run_case, log)
    if not common.SIM:
        overview()


def test_surface():
    """New dies test the surface of LS-OPT (checkpoints.py)."""
    checkpoints.run(run_case, log)
    if not common.SIM:
        lsopt_viewer.save_all(log)
        overview()


def smallest_exit():
    """The cross-check on another way: the smallest safe exit diameter (exit_search.py)."""
    exit_search.search(run_case, log)
    if not common.SIM:
        overview()


def everything():
    """The whole study: published tests, first dies, LS-OPT loop, final die, test of the surface."""
    published_tests()
    first_dies()
    lsopt()
    test_surface()


def results(pictures=False):
    """Step 5 of every finished run again, with pictures=True step 4 and all plots of LS-OPT as well."""
    for f in sorted(common.RUNS.glob("R*/inputs.json")):
        c = common.load(f.parent)[0]
        if step3_solve.state(c.folder) == "failed":
            continue
        r, d = step5_results.analyse(c)
        if pictures:
            prepost(c, d)
        step5_results.write(c, r, d, log)
    if (lsopt_link.FOLDER / "history.csv").exists():
        lsopt_plots.draw()
        checkpoints.show()
        lsopt_viewer.save_all(log, again=pictures)
    exit_search.plot()
    exit_search.write_table()
    real_tests.show()
    overview()


# ------------------------------------------------------------------------------------------------- self-test
def check():
    """True if everything needed works. The short simulation uses the coarse mesh and a temporary folder."""
    ok = []

    def test(name, good, text=""):
        """Log one check and remember its result."""
        ok.append(bool(good))
        log(f"  {'ok  ' if good else 'FAIL'}  {name}{': ' + str(text) if text else ''}")
    # 1  programs and formulas
    for k, p in PROGRAMS.items():
        test(f"program {k}", p.exists(), p if not p.exists() else "")
    c = Case(84, 9, mesh="coarse")
    if (common.K, common.N, common.MU) == (681.7, 0.2657, 0.12):              # the inputs of the known numbers
        h = hand(c)
        test("hand check 84 %, 9 deg", abs(h["force"] - 1601.7) < 0.5 and abs(h["ratio"] - 2.887) < 0.001,
             f"{h['force']:.1f} N, ratio {h['ratio']:.3f}")
    # 2  the model of a sharp and of a rounded die; 3  both searches; 4  one short real simulation
    keep, common.RUNS = common.RUNS, Path(tempfile.mkdtemp(prefix="die_check_"))
    try:
        rounded = Case(35, 9, 1.0, 0.5, mesh="coarse")
        for q in (c, rounded):
            step1_rhino.draw([q], lambda _: None, rhino=False)
            text = step2_model.build(q, lambda _: None).read_text()
            test(f"model {q.name}", text.startswith("*KEYWORD") and text.rstrip().endswith("*END"))
        with ThreadPoolExecutor() as pool:                                   # side by side: none needs another one
            tests = [pool.submit(q, test) for q in (selftest.loop_test, selftest.exit_test, selftest.published_test)]
            if step3_solve.busy():
                log("  --    short simulation left out: LS-DYNA is running")
            else:
                s = step3_solve.solve(c, lambda _: None)
                r = step5_results.analyse(c)[0]
                test("short simulation 2.5 -> 1.0 mm: the wire tears", s == "torn" and r["status"] == "torn",
                     f"peak {r['peak_force']:.0f} N, wire strength {r['wire_strength']:.0f} N")
                test("energy checks", r["kinetic"] < 5 and r["hourglass"] < 10,
                     f"kinetic {r['kinetic']:.1f} %, hourglass {r['hourglass']:.1f} %")
            for q in tests:
                q.result()                                                       # an error in a test comes up here
    finally:
        shutil.rmtree(common.RUNS, ignore_errors=True)
        common.RUNS = keep
    log("CHECK " + ("passed" if all(ok) else "FAILED"))
    return all(ok)


# ------------------------------------------------------------------------------------------------- start
class OneAtATime:
    """Holds results/running.lock while a chain runs (Windows frees it if the program dies). The file names its pid."""
    def __enter__(self):
        """Take the lock; stop here if another chain has it."""
        self.f = open(LOCK, "a+")
        self.f.seek(1000)
        try:
            msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.f.close()
            sys.exit("A chain is already running (see results/log.txt). Wait for it, or stop it in the window.")
        self.f.truncate(0)
        self.f.write(str(os.getpid()))
        self.f.flush()
        os.environ["DIE_CHAIN"] = "1"                                        # LS-OPT and point.py belong to this chain
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)           # the computer does not fall asleep

    def __exit__(self, *_):
        """Free the lock."""
        self.f.truncate(0)
        self.f.close()


def main():
    """Read the command line and do what it asks for."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("run", "step", "all", "tests", "lsopt", "checkpoints", "exit", "breaking",
                                     "results", "check"))
    ap.add_argument("--n", type=int, choices=(1, 2, 3, 4, 5), help="step: the number of the step")
    ap.add_argument("--R", type=float, help="area reduction [%%]")
    ap.add_argument("--d1", type=float, help="drawn diameter [mm], instead of --R")
    ap.add_argument("--alpha", type=float, default=MIDDLE, help=f"die half-angle [deg], default {MIDDLE:g}")
    ap.add_argument("--r_in", type=float, default=0.0, help="entry radius [mm]")
    ap.add_argument("--r_out", type=float, default=0.0, help="exit radius [mm]")
    ap.add_argument("--mesh", choices=tuple(common.MESH), default="fine")
    ap.add_argument("--pictures", action="store_true", help="results: the LS-PrePost pictures as well")
    ap.add_argument("--no-rhino", action="store_true", help="run: die from the equations, Rhino is not started")
    ap.add_argument("--no-pictures", action="store_true", help="run: without LS-PrePost, only numbers and plots")
    a = ap.parse_args()
    if a.what in ("run", "step") and (a.R is None) == (a.d1 is None):
        ap.error("give the reduction --R or the drawn diameter --d1")
    if a.what == "step" and a.n is None:
        ap.error("give the number of the step --n")
    RESULTS.mkdir(parents=True, exist_ok=True)
    common.RUNS.mkdir(parents=True, exist_ok=True)
    with OneAtATime():
        try:
            if a.what in ("run", "step"):
                radii = dict(r_in=a.r_in, r_out=a.r_out, mesh=a.mesh)
                c = Case(a.R, a.alpha, **radii) if a.d1 is None else case_from_d1(a.d1, a.alpha, **radii)
                if a.what == "run":
                    run_case(c, rhino=not a.no_rhino, pictures=not a.no_pictures)
                else:
                    single_step(a.n, c)
            elif a.what == "check":
                if not check():
                    sys.exit(1)
            elif a.what == "results":
                results(a.pictures)
            else:
                {"all": everything, "tests": published_tests, "lsopt": lsopt, "checkpoints": test_surface,
                 "exit": smallest_exit, "breaking": breaking}[a.what]()
            log("DONE")
        except (RuntimeError, ValueError) as err:                        # an expected problem: its text says what to do
            log(f"STOPPED: {err}")
            sys.exit(1)
        except Exception:
            log("STOPPED by an error in the program:\n" + traceback.format_exc())
            sys.exit(1)


if __name__ == "__main__":
    main()
