"""
real_tests.py - is the model right?   (python chain.py tests)

Nine published drawing tests are simulated by this same program. Only the wire, the die and the friction are the ones of
the test. Then the simulated pull is compared with the measured one:
    hard copper wire     Cu-ETP, 11.55 -> 10 mm, four dies       Materials 14 (2021) 4713, Metalurgija 61 (2022) 634
    spring steel wire    VDSiCr, 4.15 -> 3.80 mm, five dies      Heliyon 10 (2024) e39867

    1  prepare()   every test gets its own folder, tests/<name>, with its own inputs.ini: the one of the study with the
                   wire, the die and the friction of the test
    2  run()       chain.py simulates it there like every other die: all tests with the coarse mesh, then all with the
                   fine mesh
    3  results()   measured against simulated; sentences(), write_table() and draw() show it

Passed     (fixed before the first simulation) with the fine mesh every pull is at most 10 % off the measured one.
Size       every test is scaled to the wire of the study: same reduction, same angle, same bearing / diameter. The model
           knows no size effect, so the stress in the wire stays the same:  pull = stress x area of the real wire.
Strength   hard copper: its tensile strength, constant (it was drawn hard before the tests, so it hardly hardens any
           more); spring steel: the straight line that the authors of the tests use.
Friction   copper: the value that the authors of the tests use in their own simulation; steel: one value for all five
           dies, fitted to their pulls before. So the steel tests check the spread, the copper tests the level as well.
Fracture   no wire broke in these tests and the papers give no fracture strain: the wire cannot break here.
"""
import configparser
import csv
import json
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

import common
from common import CODE, D0, INPUTS, RESULTS, WORK, Case, load
from steps.step5_results import BAD, GOOD, INK, SOFT, new_plot, style

FOLDER = WORK / "tests"
ALLOWED = 10                                            # largest error of a pull that counts as passed [%]
MESHES = "coarse", "fine"                               # the mesh of the search and the mesh of the final die
NEVER = [0.0, 1.0, 50.0]                                # fracture strain 50: the wire cannot break
WIRES = {               # d0 = diameter before the die [mm]; flow, slope = start of the flow curve and its slope [MPa]
    "copper": dict(about="hard copper wire", name="Cu-ETP, hard drawn, tensile strength 388 MPa",
                   source="Materials 14 (2021) 4713, Metalurgija 61 (2022) 634",
                   d0=11.55, friction=0.07, flow=388.0, slope=0.0, E=119000.0, nu=0.35, rho=8.9e-9),
    "steel": dict(about="spring steel wire", name="VDSiCr, spring steel, yield stress 1050 MPa",
                  source="Heliyon 10 (2024) e39867",
                  d0=4.15, friction=0.048, flow=1050.0, slope=1511.0, E=206000.0, nu=0.30, rho=7.85e-9)}


@dataclass(frozen=True)
class Test:
    """One published drawing test."""
    wire: str                                           # copper or steel, see WIRES
    number: int                                         # number of the die in the paper
    d1: float                                           # diameter after the die [mm]
    angle: float                                        # full angle of the cone [deg]
    bearing: float                                      # length of the bearing [mm]
    pull: float                                         # measured drawing force [N]

    @property
    def folder(self):
        """The folder of this test."""
        return FOLDER / f"{self.wire}_{self.number}"

    @property
    def scale(self):
        """Diameter of the real wire / diameter in the simulation."""
        return WIRES[self.wire]["d0"] / D0

    def die(self, mesh):
        """The die of the test in the size of the study."""
        return Case(round(100 * (1 - (self.d1 / WIRES[self.wire]["d0"]) ** 2), 4), self.angle / 2, mesh=mesh)

    def values(self):
        """What differs from the inputs of the study, with the names of Case.inputs(). saturation (0, slope) makes the
        flow curve a straight line from the first strain on; K and n then play no role."""
        w = WIRES[self.wire]
        return dict(Lb=round(self.bearing / self.scale, 5), friction=w["friction"], K=w["flow"] + 1, n=0.5,
                    yield_=w["flow"], saturation=[0.0, w["slope"]], fracture=NEVER, E=w["E"], nu=w["nu"], rho=w["rho"])

    def simulated(self, mesh):
        """The simulated pull of the real wire [N]; None if there is no result for these inputs."""
        c = self.die(mesh)
        try:
            _, inputs, r = load(self.folder / "runs" / c.name)
        except (OSError, ValueError, KeyError):
            return None
        return r["steady_force"] * self.scale ** 2 if r and r["steady_force"] and common.same(
            inputs, c, **self.values()) else None


TESTS = (Test("copper", 1, 10.0, 16, 1, 14390), Test("copper", 2, 10.0, 20, 1, 14200),
         Test("copper", 3, 10.0, 20, 3, 13710), Test("copper", 4, 10.0, 24, 1, 13620),
         Test("steel", 1, 3.80, 12.2, 0.35, 4176), Test("steel", 2, 3.81, 12.3, 0.85, 4159),
         Test("steel", 3, 3.80, 12.2, 1.28, 4260), Test("steel", 4, 3.81, 11.7, 1.64, 4201),
         Test("steel", 5, 3.80, 12.0, 2.30, 4310))


# ------------------------------------------------------------------------------------------------- the simulations
def prepare(t):
    """tests/<name>/inputs.ini: a copy of the inputs of the study with the values of test t."""
    ini, v, w = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None), t.values(), WIRES[t.wire]
    ini.optionxform = str
    ini.read(INPUTS, encoding="utf-8-sig")
    ini["die"].update(angles=f"{t.angle / 2:g}", bearing=f"{v['Lb']:g}", friction=f"{v['friction']:g}")
    ini["material"].update({"name": w["name"], "strain_test": "0"} | {
        k.rstrip("_"): ", ".join(f"{x:g}" for x in (q if isinstance(q, list) else [q]))
        for k, q in v.items() if k not in ("Lb", "friction")})
    t.folder.mkdir(parents=True, exist_ok=True)
    with open(t.folder / "inputs.ini", "w", encoding="utf-8", newline="\n") as f:
        f.write(f"; written by real_tests.py: {w['about']}, die {t.number}, scaled from {w['d0']:g} to {D0:g} mm\n"
                f"; {w['source']}\n\n")
        ini.write(f)


def simulate(t, mesh, log):
    """chain.py runs test t in its own folder. Its lines go to the log of the study."""
    c, last = t.die(mesh), ""
    p = subprocess.Popen(
        [sys.executable, "-B", str(CODE / "chain.py"), "run", "--R", f"{c.R:g}", "--alpha", f"{c.alpha:g}", "--mesh",
         mesh, "--no-rhino", "--no-pictures"], cwd=CODE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env={**os.environ, "DIE_INPUTS": str(t.folder / "inputs.ini"), "DIE_WORK": str(t.folder),
             "PYTHONIOENCODING": "utf-8"})
    for line in p.stdout:
        last = line.rstrip() or last
        if last and not last.startswith(("DONE", "STOPPED")):
            log(last)
    if p.wait():
        raise RuntimeError(f"test {t.folder.name}: " + last.removeprefix("STOPPED: "))
    shutil.rmtree(t.folder / "results", ignore_errors=True)     # overview of one test: the study has its own


def run(log=print):
    """All tests; results that exist already are used again. The self-test needs one mesh only."""
    for mesh in MESHES[:1] if common.SIM else MESHES:
        for k, t in enumerate(TESTS, 1):
            log(f"REAL TEST {k} of {len(TESTS)}, {mesh} mesh: {WIRES[t.wire]['about']}, {t.angle:g}°, bearing "
                f"{t.bearing:g} mm")
            if not t.simulated(mesh):
                prepare(t)
                simulate(t, mesh, log)
            f = t.simulated(mesh)
            log(f"REAL TEST {k} of {len(TESTS)}, {mesh} mesh: measured {t.pull:.0f} N, " + (
                f"simulated {f:.0f} N ({100 * (f / t.pull - 1):+.1f} %)" if f else "but the simulated wire breaks"))
            show()
    for text in sentences().values():
        log("REAL TESTS: " + text)


# ------------------------------------------------------------------------------------------------- the comparison
def results():
    """[(Test, {mesh: error of the simulated pull [%]}), ...]; a mesh is missing before its simulation."""
    return [(t, {m: 100 * (f / t.pull - 1) for m in MESHES if (f := t.simulated(m))}) for t in TESTS]


def passed(rows=None):
    """True if all tests are done with the fine mesh and within the allowed error, False if one is not, None before."""
    errors = [e.get("fine") for _, e in rows or results()]
    if any(e is not None and abs(e) > ALLOWED for e in errors):
        return False
    return None if None in errors else True


def sentences(rows=None):
    """What the check says, in words: {"pull", "mesh", "limits"}; {} before the first simulation."""
    rows = rows or results()
    mesh = "fine" if any("fine" in e for _, e in rows) else "coarse"
    errors = [e[mesh] for _, e in rows if mesh in e]
    if not errors:
        return {}
    good, mean, ok = sum(abs(e) <= ALLOWED for e in errors), sum(map(abs, errors)) / len(errors), passed(rows)
    out = {"pull": f"{good} of {len(errors)} simulated pulls ({mesh} mesh) are within {ALLOWED} % of the measured "
                   f"ones: {min(errors):+.1f} to {max(errors):+.1f} %, on average {mean:.1f} % off. " + (
                       "Passed." if ok else "NOT passed." if ok is False else
                       "Verdict after all tests with the fine mesh.")}
    both = [abs((100 + e["coarse"]) / (100 + e["fine"]) - 1) * 100 for _, e in rows if len(e) == 2]
    if both:
        out["mesh"] = f"The coarse mesh of the search gives the same pull as the fine mesh within {max(both):.1f} %."
    out["limits"] = ("Only the pull was measured in these tests, not the pressure, the strain or the damage. The pull "
                     "depends on the friction: 0.01 more raises it by 3 to 5 %.")
    q = sorted((t.angle, t.pull, t.pull * (1 + e[mesh] / 100)) for t, e in rows
               if t.wire == "copper" and t.bearing == 1 and mesh in e)
    if len(q) > 1:                                              # the same bearing: only the angle differs
        (a, m1, s1), (b, m2, s2) = q[0], q[-1]
        out["limits"] += (f" From {a:g} to {b:g}° the measured pull of the copper wire changes by "
                          f"{100 * (m2 / m1 - 1):+.0f} %, the simulated one by {100 * (s2 / s1 - 1):+.0f} %: the best "
                          "angle is less certain than the force.")
    return out


# ------------------------------------------------------------------------------------------------- table and picture
def label(t):
    """The die of test t in a few words."""
    return f"{t.angle:g}°, bearing {t.bearing:g} mm"


def write_table(rows):
    """results/tests.csv: every test with its source, measured and simulated."""
    with open(RESULTS / "tests.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["test", "wire", "source", "diameter before [mm]", "diameter after [mm]", "reduction [%]",
                    "full angle [deg]", "bearing [mm]", "friction [-]", "measured pull [N]", "measured stress [MPa]", *(
                        f"{q}, {m} mesh [{u}]" for m in MESHES for q, u in (("simulated pull", "N"), ("error", "%")))])
        for t, e in rows:
            q, stress = WIRES[t.wire], t.pull / (math.pi * t.d1 ** 2 / 4)
            w.writerow([t.folder.name, q["name"], q["source"], q["d0"], t.d1, f"{t.die('fine').R:.2f}", t.angle,
                        t.bearing, q["friction"], t.pull, f"{stress:.1f}", *(
                            v for m in MESHES for v in ((f"{t.pull * (1 + e[m] / 100):.0f}", f"{e[m]:.2f}")
                                                        if m in e else ("", "")))])


def draw(rows):
    """results/tests.png: how far every simulated pull is off the measured one."""
    plt, fig, ax = new_plot(7.0, 4.6)
    ax.axvspan(-ALLOWED, ALLOWED, color=GOOD, alpha=0.08, lw=0)
    ax.axvline(0, color=INK, lw=1.2)
    y, ticks, top = 0, [], 1.3 * ALLOWED
    for wire, w in WIRES.items():
        y -= 1.25
        ax.text(-0.02, y + 0.12, w["about"], transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=11,
                fontweight="bold", color=INK)
        for t, e in rows:
            if t.wire != wire:
                continue
            y -= 1
            ticks.append((y, label(t)))
            for mesh, v in e.items():
                fine, colour = mesh == "fine", GOOD if abs(v) <= ALLOWED else BAD
                ax.plot(v, y, "o", ms=9 if fine else 6, mec="white" if fine else SOFT, mew=0.8 if fine else 1.3,
                        color=colour if fine else "white", zorder=4 if fine else 3)
                top = max(top, 1.12 * abs(v))
            if e:                                               # the number of the finest mesh, in a column of its own
                ax.text(1.03, y, f"{e.get('fine', e.get('coarse')):+.1f} %", transform=ax.get_yaxis_transform(),
                        va="center", fontsize=11, color=INK, fontweight="bold" if "fine" in e else "normal")
    ax.plot([], [], "o", ms=9, color=GOOD, label="fine mesh")
    ax.plot([], [], "o", ms=6, mec=SOFT, mew=1.3, color="white", label="coarse mesh")
    ax.set(xlim=(-top, top), ylim=(y - 0.7, -0.6))
    style(ax, "Deviation of the simulated drawing force from the measurement [%]", "")
    ax.set_yticks(*zip(*ticks))
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="y", visible=False)
    ax.spines["left"].set_visible(False)
    ax.text(-0.97 * ALLOWED, -0.75, f"allowed: ± {ALLOWED} %", va="top", fontsize=10.5, color=GOOD)
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, frameon=False, fontsize=11, handletextpad=0.2)
    fig.tight_layout()
    fig.savefig(RESULTS / "tests.png")
    plt.close(fig)


def show():
    """Table and picture of what is there so far."""
    rows = results()
    if any(e for _, e in rows):
        RESULTS.mkdir(exist_ok=True)
        write_table(rows)
        draw(rows)


if __name__ == "__main__":
    print(json.dumps({t.folder.name: {"die": t.die("fine").name, **t.values()} for t in TESTS}, indent=1))
