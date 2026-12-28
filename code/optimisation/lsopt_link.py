"""
lsopt_link.py - the connection to LS-OPT. It is used in two ways:

run()     LS-OPT CHOOSES THE DIES
    1  it chooses a round of dies (reduction, angle, entry and exit radius), spread as far apart as possible
    2  every die goes through the chain (point.py -> chain.run_case): Rhino, model, LS-DYNA, LS-PrePost, results
    3  LS-OPT gets back four numbers: load = drawing force / strength of the drawn wire (the limit), highest contact
       pressure, force and uniformity U of the strain (information)
    4  it lays a smooth surface through the tested dies (kriging) and reads the best die from it, also one that was
       never tested: largest reduction with load <= limit. Between dies of equal reduction the lower pressure decides:
       goal = reduction - weight x pressure, with a very small weight
    5  this die is the first one of the next round; the others lie closer around it
    After the last round exit_search.final_die settles the exact diameter with the fine mesh.
    Input: [lsopt] in inputs.ini. Files: lsopt/loop.lsopt, lsopt/history.csv. Pictures and sentences: lsopt_plots.py

learn()   LS-OPT LEARNS FROM THE FINISHED DIES of the study (exit_search.py)
    1  the finished dies are written to dies.csv and imported: no new simulation
    2  LS-OPT fits a quadratic surface load = f(reduction, angle, fillet) and predicts the best die
    3  only this die is tested; then again with the new die, until the predicted die is one that is tested already
    4  the surface also gives the smallest exit diameter of every combination of angle and fillet
    Files: lsopt_learn/try1, try2, ... (learn.lsopt opens in the LS-OPT window), lsopt_learn/table.json

LS-OPT knows nothing about wires: it only sees these numbers. A torn wire is a result, not an error. It has no steady
force, so LS-OPT gets the load of the hand check, at least 1.05: "this die is too hard". U and pressure of a torn wire
come from its pointed end and say nothing about drawing.
Both projects can also be changed and started in the LS-OPT window: point.py then runs every die through the same chain.
Tested with the hand check in place of LS-DYNA: both ways find the best die (selftest.py).
"""
import contextlib
import csv
import datetime as dt
import itertools
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

import common
from common import (ANGLES, D0, EVEN, FILLETS, LSOPT, RESULTS, SAFE, WORK, Case, hand, hand_limit, not_makeable,
                    program, snap)

FOLDER, LEARN = WORK / "lsopt", WORK / "lsopt_learn"
NAMES = ("R", "alpha", "r_in", "r_out")
TOL = 0.005         # in the loop a load up to half a percent above the limit counts as "on the limit": the best die is
                    # expected there. The final die (fine mesh) has to stay below the limit
HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HISTORY = ("round", "die", "reduction [%]", "angle [deg]", "entry radius [mm]", "exit radius [mm]", "result",
           "force [N]", "load [-]", "uniformity U [-]", "highest pressure [MPa]")     # first line of history.csv

MORE = '''        <response name="x_uniformity">response_FILE uniformity</response>
        <response name="x_pressure">response_FILE pressure</response>
'''

POINT = '''# Written by lsopt_link.py. LS-OPT fills in the values and starts this script for every die.
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, r"{code}")
from optimisation import lsopt_link
lsopt_link.{way}({values}, "{mesh}")
'''

PROJECT = '''<?xml version="1.0"?>
<!DOCTYPE lsoptproject SYSTEM "http://www.lstc.com/dtd/lsopt/5_2_0">
<lsoptproject version="5.2.0">
  <head><title>{title}</title></head>
  <variables>
{variables}  </variables>
  <samplings><sampling name="e_dies">
    {design}
    {surface}
    <myvars>{refs}</myvars>
    <stages><stage name="s_die" type="solver_own">
      <command>{python}</command><inputfile>point.py</inputfile><dynaoptions/>
      <scheduling concurrent="1" timeout="0"><resourceref resource="1" units="1"/></scheduling>
      <myvars>{refs}</myvars><histories/>
      <responses>
        <response name="x_load">response_FILE load</response>
        <response name="x_force">response_FILE force</response>
{more}      </responses>
    </stage></stages>{known}<cmp_metamodels/>
  </sampling></samplings>
  <evalmeta>ask.csv</evalmeta>
  <composites><cresponse name="x_goal" type="expression">{goal}</cresponse></composites>
  <objectives goal="maximize"><objective src="x_goal"/></objectives>
  <constraints scaling="off">
    <constraint src="x_load"><bound type="upper" limit="{limit:g}"/></constraint>{even}</constraints>
  <resources><resource name="LSO_EXTRACTOR" limit="4" global="true"/><resource name="1" limit="1"/></resources>
  <task method="metamodel_opt">
    <optopts {strategy}>
      <seqopts toloperator="and" designtol="0.01" objecttol="0.01" iterations="{rounds:.0f}"/><srsmopts/></optopts>
    <optalg type="asa" hybrid="on"><gaopts/><asaopts/><psoopts/><lfopopts/><paretoopts/></optalg><mcopts/>
  </task>
</lsoptproject>
'''
EVEN_RULE = '''
    <constraint src="x_uniformity"><bound type="upper" limit="{:g}"/></constraint>'''
SURFACE = "<metamodel {}><ffnnopts/><rbfopts/><krigingopts/><svropts/><usermmopts/></metamodel>"


# ------------------------------------------------------------------------------------------------- the project file
def write(folder, name, way, mesh, space, start, **rest):
    """The LS-OPT project and its point.py. space = {name: values}: one value is fixed, two are a range, more (and
    always the angles) are the only values allowed."""
    folder.mkdir(parents=True, exist_ok=True)
    rest.setdefault("even", "")
    lines, refs, call = "", "", []
    for n in NAMES:
        v = space[n]
        if len(v) == 1:
            call.append(f"{v[0]:g}")
            continue
        call.append(f"<<{n}>>")
        refs += f'<varref src="x_{n}"/>'
        lines += f'    <variable name="x_{n}" ' + (
            f'type="discrete" value="{start[n]:g}" sampling="discrete">' + "".join(
                f"<dvalue>{x:g}</dvalue>" for x in v) + "</variable>\n" if n == "alpha" or len(v) > 2 else
            f'value="{start[n]:g}" min="{v[0]:g}" max="{v[1]:g}"/>\n')
    (folder / name).write_text(PROJECT.format(variables=lines, refs=refs, **rest, python=Path(
        sys.executable).with_name("python.exe").as_posix()), encoding="utf-8")
    (folder / "point.py").write_text(POINT.format(code=common.CODE, way=way, values=", ".join(call), mesh=mesh),
                                     encoding="utf-8")


def space():
    """The range (or the only values) of every input: [lsopt] and [die] in inputs.ini."""
    return {"R": LSOPT["reduction"], "alpha": ANGLES, "r_in": LSOPT["r_in"], "r_out": LSOPT["r_out"]}


def goal():
    """What LS-OPT maximises: the reduction, minus a very small weight on the contact pressure."""
    weight = LSOPT["pressure"][0]
    return f"R - {weight:g}*pressure" if weight else "R"


def goal_text():
    """The goal in words."""
    weight = LSOPT["pressure"][0]
    return (f"the highest score = reduction − {weight:g} × contact pressure ({1 / weight:g} MPa cost as much as 1 % of "
            "reduction)") if weight else "the largest reduction"


def write_dies(folder, dies, inputs, outputs):
    """dies.csv: finished dies that LS-OPT imports instead of simulating. outputs = {name in LS-OPT: name in a die}."""
    keys = [*inputs, *outputs.values()]
    lines = [",".join(f'"{n}"' for n in (*inputs, *outputs)),
             ",".join(['"dv"'] * len(inputs) + ['"rs"'] * len(outputs))]
    lines += [",".join(f"{d[k]:.8g}" for k in keys) for d in dies]
    (folder / "dies.csv").write_text("\n".join(lines) + "\n")


def questions(folder, **grid):
    """ask.csv: every combination of the values of grid. LS-OPT answers them from its surface after every round."""
    names = [n for n in NAMES if len(grid.get(n, ())) > 1]
    lines = [",".join(f'"{n}"' for n in names), ",".join(['"dv"'] * len(names))]
    lines += [",".join(f"{x:.6g}" for x in v) for v in itertools.product(*(grid[n] for n in names))]
    (folder / "ask.csv").write_text("\n".join(lines) + "\n")


def lsopt(folder, name, *args):
    """Run LS-OPT without its window and wait for the end. RuntimeError if it stops with an error."""
    with open(folder / "lsopt_log.txt", "a") as out:
        code = subprocess.run([str(program("lsopt") / "lsopt.exe"), *args, name], cwd=folder, stdout=out,
                              stderr=subprocess.STDOUT, creationflags=HIDE, check=False).returncode
    if code:
        raise RuntimeError(f"LS-OPT ended with code {code}, see {folder / 'lsopt_log.txt'}")


def write_project(folder=FOLDER):
    """loop.lsopt, point.py and ask.csv from [lsopt] in inputs.ini. The first centre: the die of the hand check."""
    o, a = LSOPT, sorted(ANGLES)[len(ANGLES) // 2]
    centre = min(max(round(hand_limit(a, SAFE), 1), o["reduction"][0]), o["reduction"][1])
    write(folder, "loop.lsopt", "point", o["mesh"], space(),
          {"R": centre, "alpha": a, "r_in": o["r_in"][0], "r_out": o["r_out"][0]},
          title=f"Largest reduction in one pass from {D0:g} mm", limit=SAFE, rounds=o["rounds"][0],
          design=f'<design type="maximin_distance" replicate="1" points="{o["dies"][0]:.0f}"><basis/></design>',
          surface=SURFACE.format('type="kriging"'), strategy='strategy="domainreduction"', known="", more=MORE,
          goal=goal(), even=EVEN_RULE.format(EVEN) if EVEN else "")
    radii = {n: np.linspace(*o[n], 9) if len(o[n]) == 2 else o[n] for n in ("r_in", "r_out")}
    questions(folder, R=np.linspace(*o["reduction"], 21), alpha=ANGLES, **radii)
    (folder / "model_inputs.json").write_text(model_inputs())


def model_inputs():
    """The inputs every die of the loop has in common, as text."""
    varied = ("R", "d1", "alpha", "r_in", "r_out")
    return json.dumps({k: v for k, v in Case(30, 8, mesh=LSOPT["mesh"]).inputs().items() if k not in varied}, indent=1)


# ------------------------------------------------------------------------------------------------- one die for LS-OPT
def answer(c):
    """Make and test die c, write the four numbers LS-OPT reads and one line of history.csv. Returns them in words."""
    import chain
    # started in the LS-OPT window: also only one job at a time
    with contextlib.nullcontext() if os.environ.get("DIE_CHAIN") else chain.OneAtATime():
        r = chain.run_case(c)
    h, drawn = hand(c), r["status"] == "drawn"
    force, load = (r["steady_force"], r["ratio"]) if drawn else (h["force"], max(1.05, h["ratio"]))
    even, p = r["uniformity"], r["pressure_max"]
    for name, v in (("load", load), ("force", force), ("uniformity", even), ("pressure", p)):
        Path(name).write_text(f"{v}\n")
    folder = Path.cwd().parents[1]                              # LS-OPT names the run folder <stage>/round.die
    table = folder / "history.csv"
    if not table.exists():
        table.write_text(",".join(HISTORY) + "\n", encoding="utf-8")
    with open(table, "a", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerow(
            [int(Path.cwd().name.split(".")[0]), c.name, c.R, c.alpha, c.r_in, c.r_out, r["status"], round(force, 1),
             round(load, 4), round(even, 4), round(p, 1)])
    ok = fits({"status": r["status"], "ratio": load, "uniformity": even}, limit_of(folder))
    return (f"LS-OPT gets back: load {100 * load:.1f} %, pressure {p:.0f} MPa, force {force:.0f} N, uniformity "
            f"{even:+.3f} -> {'passes' if ok else 'too hard'}")


def point(R, alpha, r_in, r_out, mesh):
    """run(): one die of the loop, exactly as LS-OPT asked for it (only the final die is rounded to 0.01 mm)."""
    import chain
    from optimisation import lsopt_plots
    folder = Path.cwd().parents[1]
    n, k = map(int, Path.cwd().name.split(".")[:2])
    started_with = folder / "model_inputs.json"
    if started_with.exists() and started_with.read_text() != model_inputs():
        chain.log("inputs.ini was changed while the LS-OPT loop was running: the dies would no longer compare, so the "
                  "loop stops. Change inputs.ini back or start the loop again: finished dies are reused.")
        sys.exit(1)

    def draw():
        """The pictures follow live. A picture must not stop a loop of many hours."""
        try:
            lsopt_plots.draw(folder)
        except Exception as err:
            chain.log(f"The LS-OPT pictures were not drawn this time: {err}")
    if k == 1 and n > 1 and (p := predicted(folder).get(n - 1)):
        draw()
        chain.log(f"LS-OPT has learned from round {n - 1}. It predicts the best die at {die_text(p)}, load "
                  f"{100 * p['ratio']:.1f} %. This die is tested now.")
    if n <= LSOPT["rounds"][0]:
        lo, hi = ranges(folder).get(n, LSOPT["reduction"])
        chain.log(f"LS-OPT round {n}, die {k} of {LSOPT['dies'][0]:.0f} (this round searches {lo:.1f} to {hi:.1f} %)")
    said = answer(Case(round(R, 2), round(alpha, 1), round(r_in, 2), round(r_out, 2), mesh))
    draw()
    chain.log(said)                                             # the window looks for this line
    print("N o r m a l")                                        # the word LS-OPT looks for: this die is finished


def test(R, alpha, r_in, r_out, mesh):
    """learn(): the one die that LS-OPT predicts as the best."""
    import chain
    c = Case(snap(R), round(alpha, 1), round(r_in, 2), round(r_out, 2), mesh)
    chain.log(f"LS-OPT predicts the best die at {R:.2f} %, {alpha:g} deg, exit radius {r_out:g} mm. "
              f"Tested as {c.d1:.2f} mm.")
    chain.log(answer(c))
    print("N o r m a l")


# ------------------------------------------------------------------------------------------------- run(): the loop
def project(folder=FOLDER):
    """(names of the variables, of the responses, load limit) as the LS-OPT project of this folder says."""
    f = next(iter(sorted(folder.glob("*.lsopt"))), None)
    text = f.read_text(encoding="utf-8", errors="replace") if f else ""
    m = re.search(r'type="upper" limit="([\d.eE+-]+)"', text)
    return (re.findall(r'<variable name="x_(\w+)"', text), re.findall(r'<response name="x_(\w+)"', text),
            float(m.group(1)) if m else SAFE)


def limit_of(folder=FOLDER):
    """The load limit a project was started with (inputs.ini may have been changed since)."""
    return project(folder)[2]


def history(folder=FOLDER):
    """The dies LS-OPT tried: [{round, name, R, alpha, r_in, r_out, status, force, ratio, uniformity,
    pressure}, ...]."""
    f = folder / "history.csv"
    keys = ("round", "name", "R", "alpha", "r_in", "r_out", "status", "force", "ratio", "uniformity", "pressure")
    rows = list(csv.reader(f.read_text(encoding="utf-8").splitlines()))[1:] if f.exists() else []
    rows = {(r[0], r[1]): r for r in rows}.values()             # a die that was sent twice counts once
    return [dict(zip(keys, [int(r[0]), r[1], *map(float, r[2:6]), r[6], *map(float, r[7:11])])) for r in rows]


def die_text(r):
    """A die in a few words."""
    return f"{r['R']:.2f} %, {r['alpha']:g} deg, radii {r['r_in']:.2f} / {r['r_out']:.2f} mm"


def ranges(folder=FOLDER):
    """The range of the reduction LS-OPT searched in every round: {round: (from, to)}."""
    out = {}
    for f in folder.glob("SubRegion_*.lsox"):
        v = [float(x) for x in re.findall(r"<value>([^<]+)", f.read_text())]
        if v:
            out[int(f.stem.split("_")[1])] = v[0], v[len(v) // 2]
    return out


def last_round(folder=FOLDER):
    """The number of the last round with a finished surface, 0 before the first one."""
    return max((int(f.stem.split("_")[1]) for f in folder.glob("ExtendedResultsMETA_*.csv")), default=0)


def predicted(folder=FOLDER):
    """The best die LS-OPT predicted after every round, before its test: {round: {R, alpha, r_in, r_out, ratio}}."""
    variables, responses, _ = project(folder)
    out, names = {}, ["", "objective", *variables, *responses]
    for f in folder.glob("OptimumResults.[1-9]*"):
        v = dict(zip(names, map(float, f.read_text().split()[:len(names)])))
        if "load" in v:
            out[int(f.suffix[1:])] = {**{n: LSOPT[n][0] for n in ("r_in", "r_out")}, **v, "ratio": v["load"]}
    return out


def learned(folder=FOLDER):
    """Round by round: what LS-OPT searched, what it predicted and what the test of that prediction gave."""
    rows, guess, out = history(folder), predicted(folder), []
    for n, (lo, hi) in sorted(ranges(folder).items()):
        p, t = guess.get(n), next((r for r in rows if r["round"] == n + 1), None)
        if p and t:
            out.append({"round": n, "from": lo, "to": hi, "dies": sum(r["round"] == n for r in rows),
                        "predicted": p, "tested": t})
    return out


def fits(r, limit):
    """True if this die passes in the loop: not broken, load (and U, if it has a limit) up to the limit (+ TOL)."""
    return (r["status"] not in ("torn", "cracked") and r["ratio"] <= limit + TOL
            and (EVEN is None or r["uniformity"] <= EVEN + TOL))


def best(rows, limit=None):
    """The best die that was really tested: largest reduction with load <= limit."""
    limit = limit_of() if limit is None else limit
    return max((r for r in rows if fits(r, limit)), key=lambda r: r["R"], default=None)


def settings():
    """Everything the loop depends on: stored when it is finished, to see later whether it is still up to date."""
    extra = {"even": EVEN} if EVEN else {}
    return json.dumps({"loop": LSOPT, "limit": SAFE, **extra, "fixed": json.loads(model_inputs()), "angles": ANGLES},
                      indent=1)


def run(log=print, folder=FOLDER):
    """The whole loop. Returns the best tested die. An interrupted loop starts again; its finished dies are reused."""
    done = folder / "finished.json"
    if done.exists() and done.read_text() == settings():
        log("LS-OPT: the loop was already done with these settings")
        return best(history(folder), limit_of(folder))
    if (folder / "history.csv").exists():
        old = folder.with_name(f"{folder.name}_superseded_{dt.datetime.now():%Y-%m-%d_%H%M}")
        try:
            folder.rename(old)
        except OSError:
            raise RuntimeError("the earlier loop is still open in LS-OPT: close it, then start again") from None
        for f in (*RESULTS.glob("lsopt_*"), *RESULTS.glob("checkpoints.*"), WORK / "checkpoints"):
            if f.exists():                                      # its pictures and the test of its surface
                shutil.move(str(f), str(old / f.name))
        log(f"the earlier LS-OPT loop is now in {old.name}")
    write_project(folder)
    log(f"LS-OPT: up to {LSOPT['rounds'][0]:.0f} rounds of {LSOPT['dies'][0]:.0f} dies, "
        f"load <= {100 * SAFE:g} %, {f'U <= {EVEN:g}, ' if EVEN else ''}{LSOPT['mesh']} mesh")
    lsopt(folder, "loop.lsopt")
    rows = history(folder)
    if not rows:
        raise RuntimeError(f"LS-OPT tested no die, see {folder / 'lsopt_log.txt'}")
    b = best(rows, limit_of(folder))
    done.write_text(settings())
    log(f"LS-OPT: {len(rows)} dies in {max(r['round'] for r in rows)} rounds. " + (
        f"Best: {die_text(b)}, load {100 * b['ratio']:.1f} %" if b else "No die stays below the limit"))
    return b


# ------------------------------------------------------------------------------------------------- LS-OPT's surface
class Surface:
    """What LS-OPT's surface says after its last round, read from its answers to ask.csv.
    s("load", R=37, alpha=8, r_in=0, r_out=1) = the load it expects; also for the other answers of the project."""
    def __init__(self, folder):
        """Read the answers of the last round that is finished."""
        from scipy.interpolate import RegularGridInterpolator
        f = folder / f"ExtendedResultsMETA_{last_round(folder)}.csv"
        rows = [r for r in csv.reader(f.read_text().splitlines()) if r]
        i = next(k for k, r in enumerate(rows) if "load" in r)          # names; types; one row for every die of ask.csv
        at = {n: np.array([float(r[k]) for r in rows[i + 2:]]) for k, n in reversed(list(enumerate(rows[i]))) if n}
        self.names = [n for n in NAMES if n in at]
        self.axes = {n: np.unique(at[n]) for n in self.names}
        order, shape = np.lexsort([at[n] for n in reversed(self.names)]), [len(v) for v in self.axes.values()]
        self.f = {n: RegularGridInterpolator(list(self.axes.values()), at[n][order].reshape(shape))
                  for n in ("load", "force", "uniformity", "pressure", "damage") if n in at}

    def __call__(self, what, **die):
        """The value LS-OPT expects for this die (or for arrays of dies)."""
        x = np.broadcast_arrays(*(np.clip(die[n], self.axes[n][0], self.axes[n][-1]) for n in self.names))
        return self.f[what](np.stack(x, axis=-1))

    def largest(self, limit, **shape):
        """The reduction [%] at which the load of this shape (angle, radii) reaches the limit, None = out of range."""
        R = np.linspace(self.axes["R"][0], self.axes["R"][-1], 401)
        L = self("load", R=R, **shape)
        k = next((k for k in range(400) if L[k] <= limit < L[k + 1]), None)
        return None if k is None else float(R[k] + (limit - L[k]) * (R[k + 1] - R[k]) / (L[k + 1] - L[k]))


def surface(folder=FOLDER):
    """The surface of the last round, None before the first round is finished (or while LS-OPT writes the file)."""
    try:
        return Surface(folder)
    except (OSError, ValueError, IndexError, StopIteration):
        return None


# ------------------------------------------------------------------------------------------------- learn()
def known(mesh="fine"):
    """The finished dies LS-OPT can learn from: drawn, sharp entry, an angle and a fillet of the study."""
    from steps.step5_results import all_results
    return [r for r in all_results() if r["status"] == "drawn" and r["mesh"] == mesh and not r["r_in"]
            and r["alpha"] in ANGLES and r["r_out"] in FILLETS]


def surface_limits(folder, fillets):
    """({(angle, fillet): exit diameter at which the surface reaches the load limit}, typical error of its load [%])."""
    s = Surface(folder)
    limits = {(a, r2): D0 * math.sqrt(1 - R / 100) for a in ANGLES for r2 in fillets
              if (R := s.largest(SAFE, alpha=a, r_out=r2))}
    m = re.search(r"^ load +[A-Za-z]\S*" + r" +(\S+)" * 5, (folder / "lsopt_report").read_text(errors="replace"), re.M)
    return limits, float(m.group(5)) if m else None


def learn(log=print, mesh="fine", tries=8):
    """LS-OPT learns from the finished dies and tests its best one, until it predicts a die that is tested already.
    Returns {"limits": {(angle, fillet): exit diameter}, "error": %, "best": die, "dies": n, "tests": n}."""
    for old in LEARN.glob("try*"):
        shutil.rmtree(old, ignore_errors=True)
    for k in range(1, tries + 1):
        dies = known(mesh)
        if len(dies) < 10:
            raise RuntimeError(f"LS-OPT needs at least 10 finished dies to learn from, there are {len(dies)}")
        work = LEARN / f"try{k}"
        if work.exists():                                       # still open in an LS-OPT window
            work = LEARN / f"try{k}_{dt.datetime.now():%H%M%S}"
        lo, hi = min(r["R"] for r in dies) - 0.5, max(r["R"] for r in dies) + 1.5
        near = min(dies, key=lambda r: abs(r["ratio"] - SAFE))
        fillets = tuple(r2 for r2 in FILLETS if not any(not_makeable(Case(lo, a, 0.0, r2)) for a in ANGLES))
        dies = [r for r in dies if r["r_out"] in fillets]
        write(work, "learn.lsopt", "test", mesh, {"R": (lo, hi), "alpha": ANGLES, "r_in": (0.0,), "r_out": fillets},
              {"R": near["R"], "alpha": near["alpha"], "r_out": near["r_out"]},
              title=f"Smallest safe exit diameter from {D0:g} mm, learned from {len(dies)} finished dies", limit=SAFE,
              design=f'<design type="userdefined" points="{len(dies)}" filename="dies.csv" filetype="csv"/>',
              surface=SURFACE.format('type="polynomial" order="quadratic"'), strategy='strategy="singlestage"',
              rounds=1, known="<importresults>dies.csv</importresults>", more="", goal="R")
        write_dies(work, dies, ("R", "alpha", "r_out"), {"load": "ratio", "force": "steady_force"})
        questions(work, R=np.linspace(lo, hi, 61), alpha=ANGLES, r_out=fillets)
        log(f"LS-OPT learns from {len(dies)} finished dies")
        lsopt(work, "learn.lsopt", "--import-points", "--iter=1")
        lsopt(work, "learn.lsopt")
        limits, error = surface_limits(work, fillets)
        b = history(work)[-1]
        if any(r["name"] == b["name"] for r in dies):
            log(f"LS-OPT is sure: its best die {b['name']} is tested already (typical error of its load {error:.1f} %)")
            break
    else:
        log(f"LS-OPT did not settle within {tries} tests: look at {LEARN}")
    out = {"limits": limits, "error": error, "best": b, "dies": len(dies), "tests": k - 1, "folder": work.name}
    (LEARN / "table.json").write_text(json.dumps({**out, "limits": [[*k, d] for k, d in limits.items()]}, indent=1))
    return out


def learn_more(more, log=print, tries=6):
    """After run(): LS-OPT learns from all dies of the loop and from more = [die, ...] of another search with the same
    model, and tests its best one, again and again. Ends when a prediction passes and is no longer better than the best
    die so far. Returns the best tested die that keeps all limits, or None. Files: lsopt_learn/try1, try2, ..."""
    dies = {r["name"]: r for r in (*more, *history(FOLDER)) if r["status"] == "drawn"}
    for k in range(1, tries + 1):
        work, before = LEARN / f"try{k}", best(dies.values(), SAFE)
        start = before or min(dies.values(), key=lambda r: abs(r["ratio"] - SAFE))
        shutil.rmtree(work, ignore_errors=True)
        write(work, "learn.lsopt", "test", LSOPT["mesh"], space(), {n: start[n] for n in NAMES}, limit=SAFE, rounds=1,
              title=f"Largest reduction in one pass, learned from {len(dies)} finished dies", goal=goal(), more=MORE,
              design=f'<design type="userdefined" points="{len(dies)}" filename="dies.csv" filetype="csv"/>',
              surface=SURFACE.format('type="kriging"'), strategy='strategy="singlestage"',
              known="<importresults>dies.csv</importresults>", even=EVEN_RULE.format(EVEN) if EVEN else "")
        write_dies(work, dies.values(), NAMES, {"load": "ratio", "force": "force", "uniformity": "uniformity",
                                                "pressure": "pressure"})
        radii = {n: np.linspace(*LSOPT[n], 9) for n in ("r_in", "r_out")}
        questions(work, R=np.linspace(*LSOPT["reduction"], 21), alpha=ANGLES, **radii)
        log(f"LS-OPT learns from {len(dies)} finished dies")
        lsopt(work, "learn.lsopt", "--import-points", "--iter=1")
        lsopt(work, "learn.lsopt")
        r = history(work)[-1]
        known_already, dies[r["name"]] = r["name"] in dies, r
        if known_already or (fits(r, SAFE) and before and r["R"] <= before["R"] + 0.2):
            break
    b = best(dies.values(), SAFE)
    log("LS-OPT: " + (f"best die with all limits: {die_text(b)}, load {100 * b['ratio']:.1f} %, U {b['uniformity']:.3f}"
                      if b else "no die keeps all limits"))
    return b


def learned_table():
    """The last result of learn(), or None."""
    f = LEARN / "table.json"
    if not f.exists():
        return None
    out = json.loads(f.read_text())
    return {**out, "limits": {(a, r2): d for a, r2, d in out["limits"]}}
