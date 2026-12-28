"""
checkpoints.py - how far can the surface of LS-OPT be trusted?   (python chain.py checkpoints)

A kriging surface passes through every die it was made from, so it always looks perfect there. The honest test is a die
it has never seen:
    1  choose()    new dies: one near the load limit at every angle, two more in the largest gaps between the tested
                   dies
    2  predict()   what the surface expects for them is written down BEFORE the first simulation
    3  run()       simulates them like every other die
    4  compare()   LS-OPT lays two other kinds of surface through the same dies of the loop, without a simulation: a
                   quadratic polynomial and radial basis functions (RBF). They never see the new dies either
    5  results()   expected against simulated, for all three surfaces; sentences() and draw() show it

Passed (fixed before the first simulation): the load is off by at most 2 points near the limit, 5 points elsewhere.
Files: checkpoints/predicted.csv, checkpoints/polynomial and rbf (LS-OPT projects), results/checkpoints.csv and .png
"""
import csv
import datetime as dt
import itertools
import re
import shutil
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import common
from common import ANGLES, LSOPT, RESULTS, WORK, Case
from optimisation.lsopt_link import (FOLDER, MORE, NAMES, SURFACE, goal, history, last_round, limit_of, lsopt,
                                     predicted, space, surface, write, write_dies)
from steps.step5_results import INK, SOFT, new_plot, style

TEST = WORK / "checkpoints"
CHECK = TEST / "lsopt_check"                # the same test as a project to look at in LS-OPT
COUNT = len(ANGLES) + 2                     # new dies
NEAR = 0.03                                 # "near the limit": the expected load is at most 3 points away from it
ALLOWED = 0.02, 0.05                        # allowed error of the load: near the limit, elsewhere
ASKED = {"load": "ratio", "force": "steady_force", "uniformity": "uniformity", "pressure": "pressure_max"}
OTHERS = {"polynomial": 'type="polynomial" order="quadratic"', "rbf": 'type="rbf"'}
KINDS = {"kriging": "kriging", "polynomial": "polynomial", "rbf": "RBF"}               # names in texts and plots
ABOUT = {"kriging": "Kriging (used in the loop) passes exactly through every die and swings between them: waves.",
         "polynomial": "A quadratic polynomial through the same dies: one smooth bend that comes close to every die.",
         "rbf": "RBF through the same dies: a sum of smooth bumps that comes close to every die."}
LOOK = {"kriging": ("#22262b", "o"), "polynomial": ("#8a5cd6", "s"), "rbf": ("#c08a00", "D")}   # colour, marker


# ------------------------------------------------------------------------------------------------- the new dies
def choose(s, rows, limit):
    """The new dies: [{R, alpha, r_in, r_out}, ...]. All are questions of ask.csv, so LS-OPT has answered them already.
    Each one lies as far as possible from the tested dies and from the ones chosen before (every input counted from 0
    to 1 over its range), but not on the edge of the range."""
    dies = np.array(list(itertools.product(*s.axes.values())))
    ends = {n: (v[0], v[-1]) for n, v in s.axes.items()}
    width = np.array([hi - lo or 1 for lo, hi in ends.values()])
    load = s("load", **{n: dies[:, k] for k, n in enumerate(s.names)})
    angle = dies[:, s.names.index("alpha")]
    inside = np.all([(dies[:, k] > ends[n][0]) & (dies[:, k] < ends[n][1])
                     for k, n in enumerate(s.names) if n != "alpha"], axis=0)
    near = np.abs(load - limit) <= NEAR
    known, out = np.array([[r[n] for n in s.names] for r in rows]) / width, []
    for wanted in [*(inside & near & (angle == a) for a in ANGLES), *[inside] * (COUNT - len(ANGLES))]:
        gap = np.min(np.linalg.norm((dies / width)[:, None] - known[None], axis=2), axis=1)
        k = int(np.argmax(np.where(wanted, gap, -1)))
        known = np.vstack([known, dies[k] / width])
        out.append({**{n: LSOPT[n][0] for n in ("r_in", "r_out")}, **dict(zip(s.names, map(float, dies[k])))})
    return out


def predict():
    """Write checkpoints/predicted.csv: the new dies and what the surface expects. An existing file is never changed."""
    f, s = TEST / "predicted.csv", surface()
    if f.exists():
        return
    if s is None:
        raise RuntimeError("the checkpoints test the surface of LS-OPT: run the LS-OPT loop first")
    lines = [["die", *NAMES, *(f"expected {q}" for q in ASKED), "written at"]]
    for d in choose(s, history(), limit_of()):
        lines.append([Case(**d, mesh=LSOPT["mesh"]).name, *(f"{d[n]:g}" for n in NAMES),
                      *(f"{s(q, **d).item():.6g}" for q in ASKED), f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}"])
    TEST.mkdir(parents=True, exist_ok=True)
    with open(f, "w", newline="", encoding="utf-8") as out:
        csv.writer(out, lineterminator="\n").writerows(lines)


def dies():
    """The new dies and what the surface expected: [(Case, {load, force, uniformity, pressure}), ...]; [] before."""
    f = TEST / "predicted.csv"
    rows = list(csv.DictReader(f.read_text(encoding="utf-8").splitlines())) if f.exists() else []
    return [(Case(*(float(r[n]) for n in NAMES), LSOPT["mesh"]), {q: float(r[f"expected {q}"]) for q in ASKED})
            for r in rows]


# ------------------------------------------------------------------------------------------------- the other surfaces
def project(work, name, title, kind, more="", extra=None):
    """An LS-OPT project with one round: the finished dies of the loop as imported results, this kind of surface.
    extra = one more answer of these dies: (its name, function that gives it for the name of a die)."""
    known, values = [r for r in history() if r["round"] <= last_round()], space()
    answers, lines = {"load": "ratio", "force": "force", "uniformity": "uniformity", "pressure": "pressure"}, MORE
    if extra:
        q, of = extra
        known, answers[q] = [{**r, q: of(r["name"])} for r in known], q
        lines += f'        <response name="x_{q}">response_FILE {q}</response>\n'
    write(work, name, "point", LSOPT["mesh"], values, {n: v[0] for n, v in values.items()}, title=title,
          limit=limit_of(), rounds=1, surface=SURFACE.format(kind), strategy='strategy="singlestage" verify="0"',
          design=f'<design type="userdefined" points="{len(known)}" filename="dies.csv" filetype="csv"/>',
          known="<importresults>dies.csv</importresults>" + more, more=lines, goal=goal())
    write_dies(work, known, [n for n in NAMES if len(values[n]) > 1], answers)
    shutil.copy2(FOLDER / "ask.csv", work)


def learn(work, name):
    """LS-OPT reads the dies and lays the surface. Nothing is simulated."""
    lsopt(work, name, "--import-points", "--iter=1")
    lsopt(work, name)


def in_lsopt(rows, log=print):
    """checkpoints/lsopt_check: the whole test as one LS-OPT project, to look at in its window: the new dies as
    checkpoints, the other surfaces as comparison metamodels. LS-OPT writes its own errors to lsopt_report."""
    if last_round(CHECK) or not all(r["simulated"] for r in rows):
        return
    try:
        project(CHECK, "verify.lsopt", f"The dies of the loop, checked with {len(rows)} new dies and other surfaces",
                'type="kriging"', "<checkpoints>checkpoints.csv</checkpoints>")
        f = CHECK / "verify.lsopt"
        others = "".join(SURFACE.format(f'name="m_{k}" {v}').replace("metamodel", "cmp_metamodel")
                         for k, v in OTHERS.items())
        f.write_text(f.read_text(encoding="utf-8").replace(
            "<cmp_metamodels/>", f"<cmp_metamodels>{others}</cmp_metamodels>"), encoding="utf-8")
        names = [n for n in NAMES if len(space()[n]) > 1]
        lines = [[f'"{n}"' for n in (*names, *ASKED)], ['"dv"'] * len(names) + ['"rs"'] * len(ASKED)]
        lines += [[f"{v:.6g}" for v in (*(getattr(r["die"], n) for n in names), *r["simulated"].values())]
                  for r in rows]
        (CHECK / "checkpoints.csv").write_text("\n".join(map(",".join, lines)) + "\n")
        (CHECK / "point.py").write_text('import sys\nsys.exit("This project only shows the check: no new dies.")\n')
        learn(CHECK, "verify.lsopt")
        lsopt(CHECK, "verify.lsopt", "--eval-mm", "--iter=1")
    except (RuntimeError, OSError) as err:                      # only for looking: the test itself does not need it
        log(f"The check inside LS-OPT is missing: {err}")


def compare(log=print):
    """LS-OPT lays the other surfaces through the dies its own surface was made from. Nothing is simulated."""
    def one(kind):
        """One LS-OPT project with this kind of surface."""
        if not last_round(TEST / kind):
            project(TEST / kind, "compare.lsopt", f"The dies of the loop with another surface: {KINDS[kind]}",
                    OTHERS[kind])
            learn(TEST / kind, "compare.lsopt")
    try:
        with ThreadPoolExecutor(len(OTHERS)) as pool:
            list(pool.map(one, OTHERS))
    except (RuntimeError, OSError) as err:                      # the test of the loop's own surface does not need them
        log(f"The other surfaces are missing: {err}")


def surfaces():
    """{kind: its surface}: the one of the loop and the others that are finished."""
    out = {"kriging": surface(), **{k: surface(TEST / k) for k in OTHERS}}
    return {k: s for k, s in out.items() if s}


def best_dies():
    """{kind: the best die on this surface}."""
    out = {"kriging": predicted().get(last_round()), **{k: predicted(TEST / k).get(1) for k in OTHERS}}
    return {k: b for k, b in out.items() if b}


def cross_check(kind, what):
    """LS-OPT's own estimate of the error of a surface: every die is left out once and predicted from the others (PRESS,
    square root). None if its report has no such line."""
    report = (FOLDER if kind == "kriging" else TEST / kind) / "lsopt_report"
    lines = re.findall(rf"^ {what} +[A-Za-z].*$", report.read_text(errors="replace"), re.M) if report.exists() else []
    return float(lines[-1].split()[-4]) if lines else None      # columns: ..., PRESS, PRESS in %, R2, R2 predicted


# ------------------------------------------------------------------------------------------------- the comparison
def results():
    """[{"die": Case, "expected": {kind: {load, ...}}, "simulated": {load, ...} or None}, ...]. None = not simulated
    yet, or a torn wire (it has no steady load)."""
    others, out = {k: s for k, s in surfaces().items() if k != "kriging"}, []
    for c, expected in dies():
        try:
            inputs, r = common.load(c.folder)[1:]
            r = r if common.same(inputs, c) and r and r["status"] == "drawn" else None
        except (OSError, ValueError, KeyError):
            r = None
        at = {n: getattr(c, n) for n in NAMES}
        out.append({"die": c, "simulated": r and {q: r[k] for q, k in ASKED.items()}, "expected": {
            "kriging": expected, **{k: {q: s(q, **at).item() for q in ASKED} for k, s in others.items()}}})
    return out


def errors(rows, kind, what):
    """Expected - simulated of every new die that was simulated."""
    return [r["expected"][kind][what] - r["simulated"][what] for r in rows if r["simulated"]]


def typical(rows, kind, what):
    """The mean error of one surface at the new dies, without its sign."""
    e = errors(rows, kind, what)
    return sum(map(abs, e)) / len(e)


def allowed(row):
    """The allowed error of the load of this die."""
    return ALLOWED[0 if abs(row["expected"]["kriging"]["load"] - limit_of()) <= NEAR else 1]


def passed(rows):
    """True if every simulated new die lies within the allowed error."""
    return all(abs(r["expected"]["kriging"]["load"] - r["simulated"]["load"]) <= allowed(r)
               for r in rows if r["simulated"])


def sentences(rows=None):
    """What the test says, in words: {"load", "surfaces", "pressure", "limits"}; {} before the first new die."""
    rows, best = rows or results(), best_dies()
    done = [r for r in rows if r["simulated"]]
    if not done:
        return {}
    kinds = [k for k in KINDS if k in done[0]["expected"]]
    worst = 100 * max(map(abs, errors(done, "kriging", "load")))
    near, far = (f"{100 * v:g}" for v in ALLOWED)
    out = {"load": f"{len(done)} new dies, predicted before they were simulated: the load was off by at most "
                   f"{worst:.1f} points (allowed: {near} near the limit, {far} elsewhere). "
                   + ("Passed." if passed(rows) else "NOT passed: the surface needs more dies.")}
    if len(kinds) > 1:
        R, angle = [best[k]["R"] for k in kinds], {best[k]["alpha"] for k in kinds}
        same = f" and {angle.pop():g}°" if len(angle) == 1 else ", but at different angles"
        out["surfaces"] = (f"{len(kinds)} kinds of surface through the same dies: the best die lies at {min(R):.2f} to "
                           f"{max(R):.2f} %{same}. The answer does not depend on the kind of surface."
                           if max(R) - min(R) < 1 and same.startswith(" and") else
                           f"{len(kinds)} kinds of surface through the same dies disagree: the best die lies at "
                           f"{min(R):.2f} to {max(R):.2f} %{same}.")
        off, own = ({k: q(k) for k in kinds} for q in (
            lambda k: typical(done, k, "pressure"), lambda k: cross_check(k, "pressure")))
        out["pressure"] = "The pressure is less certain. Mean error at the new dies: " + ", ".join(
            f"{KINDS[k]} {v:.0f}" for k, v in off.items()) + " MPa."
        if all(own.values()):
            out["pressure"] += (" LS-OPT's own cross-check (one die left out): "
                                + ", ".join(f"{v:.0f}" for v in own.values()) + " MPa. " + (
                                    "Both put the same surface first." if min(off, key=off.get) == min(own, key=own.get)
                                    else "Which surface is best for it stays open."))
    out["limits"] = (f"{len(done)} dies are a spot check, not a proof for the whole range. They compare the surface "
                     "with LS-DYNA, not with a real wire.")
    return out


# ------------------------------------------------------------------------------------------------- table and picture
def write_table(rows):
    """results/checkpoints.csv: expected and simulated values of every new die, for every surface."""
    with open(RESULTS / "checkpoints.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["die", "reduction [%]", "angle [deg]", "entry radius [mm]", "exit radius [mm]", "surface", *(
            f"{t} {q} [{u}]" for q, u in zip(ASKED, ("-", "N", "-", "MPa")) for t in ("expected", "simulated"))])
        for r in rows:
            for k, v in r["expected"].items():
                w.writerow([r["die"].name, *(getattr(r["die"], n) for n in NAMES), KINDS[k], *(
                    f"{x[q]:.5g}" if x else "" for q in ASKED for x in (v, r["simulated"]))])


def draw(rows):
    """results/checkpoints.png: the error of every surface at every new die."""
    done = [r for r in rows if r["simulated"]]
    if not done:
        return
    plt, fig, ax = new_plot(7.0, 5.2)
    fig.delaxes(ax)
    for k, (what, title, factor, least) in enumerate((("load", "Load [% points]", 100, 100 * ALLOWED[0] * 1.15),
                                                      ("uniformity", "Uniformity U [-]", 1, 0.01),
                                                      ("pressure", "Pressure [MPa]", 1, 50))):
        ax = fig.add_axes((0.165 + 0.283 * k, 0.09, 0.255, 0.79))
        top = least
        for j, kind in enumerate(done[0]["expected"]):
            e = [factor * v for v in errors(done, kind, what)]
            ax.plot(e, [y + 0.2 * (1 - j) for y in range(len(e), 0, -1)], LOOK[kind][1], ms=8, color=LOOK[kind][0],
                    mec="white", mew=0.8, zorder=3, label=KINDS[kind])
            top = max(top, *(1.15 * abs(v) for v in e))
        if what == "load":
            ax.axvspan(-100 * ALLOWED[0], 100 * ALLOWED[0], color="#0a8f20", alpha=0.08, lw=0)
            ax.text(-96 * ALLOWED[0], len(done) + 0.5, "allowed", va="top", fontsize=9.5, color="#0a8f20")
        ax.axvline(0, color=INK, lw=1.2)
        ax.set(xlim=(-top, top), ylim=(0.45, len(done) + 0.55))
        style(ax, "", "")
        ax.set_yticks(range(len(done), 0, -1), [
            f"{r['die'].R:g} %, {r['die'].alpha:g}°\n{r['die'].r_in:g} / {r['die'].r_out:g} mm" for r in done]
            if k == 0 else [])
        ax.tick_params(length=0, labelsize=10.5)
        ax.locator_params(axis="x", nbins=5)
        ax.set_title(title, fontsize=11.5, loc="left", color=INK, fontweight="bold")
        ax.spines["left"].set_visible(False)
        if k == 0:
            handles = ax.get_legend_handles_labels()
    fig.legend(*handles, loc="upper left", bbox_to_anchor=(0.155, 1.015), ncol=3, frameon=False, fontsize=11,
               handletextpad=0.2, columnspacing=1.6)
    fig.text(0.985, 0.015, "0 = exactly as simulated", ha="right", fontsize=10, color=SOFT)
    fig.savefig(RESULTS / "checkpoints.png")
    plt.close(fig)


def show():
    """Table and picture of what is there so far."""
    if rows := results():
        write_table(rows)
        draw(rows)


def run(run_case, log=print):
    """The whole test; everything that exists already is reused. run_case = chain.run_case."""
    predict()
    todo = dies()
    log(f"CHECKPOINTS: {len(todo)} new dies test the surface of LS-OPT")
    for k, (c, e) in enumerate(todo, 1):
        log(f"CHECKPOINT {k} of {len(todo)}: LS-OPT expects a load of {100 * e['load']:.1f} %")
        r = run_case(c)
        log(f"CHECKPOINT {k} of {len(todo)}: expected {100 * e['load']:.1f} %, " + (
            f"simulated {100 * r['ratio']:.1f} %" if r["status"] == "drawn" else "but the wire breaks"))
    compare(log)
    show()
    in_lsopt(results(), log)
    for text in sentences().values():
        log("CHECKPOINTS: " + text)
