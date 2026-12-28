"""
STEP 5 - the results of one run: numbers, plots, interpretation, report; and the overview of all runs.

Input    <run folder>/ d3plot (states), rcforc (force), glstat (energies), inputs.json
Output   <run folder>/result.json       every number of the run (the window and LS-OPT read it)
         <run folder>/plots/*.png       force, strain across the wire, contact pressure, damage, three points
         <run folder>/plots/curves.json    the curves in numbers, to compare dies with each other
         <run folder>/report.html       the standard report: verdict, numbers, pictures, plots, interpretation
         results/results.csv, limit.png, angles_*.png, report.html     all runs: breaking limit, angles compared

How the numbers are read
    drawing force   |Y contact force of the die| (rcforc) x 2 pi; steady force = mean after the length steady_from
    ratio           steady force / strength of the drawn wire (flow stress of its strain x area). Above 1 it breaks
    status          drawn = whole pull, no element lost; cracked = whole pull, but elements inside are broken;
                    torn = LS-DYNA stopped because a whole cross-section was lost
    analysis state  drawn wire: the last state (steady); torn wire: the last state before the peak force
    strain          the row across the wire at the end of the bearing; uniformity U = (skin - axis) / mean, 0 = even
    contact pressure     - radial stress of the outer elements in cone and bearing (element centre)
    damage D        GISSMO: 0 = new, 1 = the element breaks; the largest value in the wire
    checks          kinetic / internal energy < 5 % (no inertia effect), hourglass / internal energy < 10 %
"""
import csv
import html
import json
import math
import re
from types import SimpleNamespace

import numpy as np

import common
from common import (ANGLES, D0, EPS_TEST, LB, LSOPT, MATERIAL, MESH, MU, RAMP, RESULTS, RUNS, SAFE, SPEED, YIELD, hand,
                    hand_limit, kf, kf_mean, load, profile, short)
from steps.d3plot import D3plot
from steps.step3_solve import state as run_state

INKS = "#257de0", "#f47230", "#00a37f", "#6b2fa0"              # clearly different, also for colour-blind readers
COLOUR = dict(zip(ANGLES, INKS))                               # one fixed colour per die angle of inputs.ini
USUAL = 25            # reductions per pass of 15 to 25 % are usual for thin wire (sources: README.md)
INK, SOFT, GOOD, BAD = "#22262b", "#6b7480", "#0a8f20", "#dc3c3d"


def pulled(t):
    """Pulled length [mm] at time t [s]: speed ramp, then constant speed."""
    t = np.asarray(t, float)
    return np.where(t < RAMP, SPEED * t ** 2 / (2 * RAMP), SPEED * (t - RAMP / 2))


def force(folder):
    """Times [s] and drawing force [N] of the die contact."""
    rows = re.findall(r"SURFB\s+1\s+time\s+(\S+)\s+x\s+\S+\s+y\s+(\S+)", (folder / "rcforc").read_text(errors="ignore"))
    return np.array([float(a) for a, _ in rows]), 2 * math.pi * np.abs([float(b) for _, b in rows])


def energies(folder):
    """Largest kinetic / internal and hourglass / internal energy [%], from the middle of the speed ramp on: before that
    almost nothing is deformed yet."""
    g = {}
    for line in (folder / "glstat").read_text(errors="ignore").splitlines():
        m = re.match(r"\s*(time|kinetic energy|internal energy|hourglass energy)\s*\.+\s+(\S+)\s*$", line)
        if m:
            g.setdefault(m.group(1), []).append(float(m.group(2)))
    t, ke, ie, hg = (np.array(g[k][:min(map(len, g.values()))]) for k in
                     ("time", "kinetic energy", "internal energy", "hourglass energy"))
    ok = (t >= min(RAMP / 2, t[-1] / 2)) & (ie > 0)
    return 100 * float((ke[ok] / ie[ok]).max()), 100 * float((hg[ok] / ie[ok]).max())


def pressure_along(d, q, skin, states, end, step=0.05):
    """(position, contact pressure) along the die, averaged over the steady part of the pull. One single moment
    scatters by 10 %: it depends on where the elements stand."""
    edges = np.arange(-0.3, end + step, step)
    total, count = np.zeros(len(edges) - 1), np.zeros(len(edges) - 1)
    for i in states:
        a = d.state(i)
        k = np.digitize(a.xy[q[skin]][:, :, 1].mean(axis=1), edges) - 1
        ok = (k >= 0) & (k < len(total)) & a.alive[skin]
        np.add.at(total, k[ok], -a.sig[skin[ok], 0])
        np.add.at(count, k[ok], 1)
    got = count > 0
    return (edges[:-1] + step / 2)[got], total[got] / count[got]


def zone(y, m):
    """The place y [mm] in words; m = break points of the die (common.profile)."""
    return ("before the die" if y < 0 else "in the cone" if y < m["Lc"] else "in the bearing" if y <= m["bear1"] else
            "behind the bearing" if y <= m["end"] else "behind the die")


# ------------------------------------------------------------------------------------------------- the numbers
def analyse(c):
    """(result numbers, data for the plots) of a finished run."""
    f, inp = c.folder, json.loads((c.folder / "inputs.json").read_text())
    nr, marks, ha = MESH[c.mesh][1], profile(c)[1], hand(c)
    torn = run_state(f) == "torn"
    # 1  drawing force over the pulled length
    t, F = force(f)
    s, k = pulled(t), int(np.argmax(F))
    # 2  states: the first, the last and the analysis state (steady, or just before the peak force of a torn wire)
    d = D3plot(f)
    times = np.array(d.times)
    n = int((d.part == 1).sum())                                # wire elements come first
    q = d.quads[:n]
    i = int(np.searchsorted(times, t[k], "right")) - 1 if torn else len(times) - 1
    a, last, first = d.state(i), d.state(len(times) - 1), d.state(0)

    def centre(st):
        """(r, y) of every wire element."""
        return st.xy[q].mean(axis=1)
    pos, sig, eps, alive = centre(a), a.sig[:n], a.eps[:n], a.alive[:n]
    sx, sy, sz, sxy = sig[:, 0], sig[:, 1], sig[:, 2], sig[:, 3]
    vm = np.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * sxy ** 2)
    # 3  strain: the row of elements across the wire, 0.1 mm before the end of the bearing
    rows = np.arange(n).reshape(-1, nr)                         # rows[j] = elements axis ... skin
    row = rows[int(np.argmin(np.abs(pos[rows, 1].mean(axis=1) - (marks["bear1"] - 0.1))))]
    ring = (2 * np.arange(nr) + 1) / nr ** 2                    # area share of every ring
    body = centre(first)[row, 1].mean() < 0                     # True: real wire, drawn through the die
    e_mean = float((eps[row] * ring).sum())
    # 4  contact pressure: the outer elements in cone and bearing, averaged over the steady pull
    skin = rows[:, -1]
    skin = skin[(pos[skin, 1] >= 0) & (pos[skin, 1] <= marks["bear1"]) & alive[skin]]
    p, y_p = -sx[skin], pos[skin, 1]
    p_max = int(skin[int(np.argmax(p))])
    if not torn:
        steady = np.flatnonzero(pulled(times) >= min(inp["steady_from"], 0.75 * s[-1]))
        y_p, p = pressure_along(d, q, rows[:, -1], steady, marks["bear1"])
    corner = (y_p >= marks["Lc"] / 2) & (y_p <= marks["Lc"] + marks["t_out"] + 0.3)
    # 5  places of the highest stresses and of the largest damage
    j_vm, j_sy = (int(np.argmax(np.where(alive, v, -1e9))) for v in (vm, sy))
    inner = rows[:-3].ravel()                                   # without the three rows at the gripped end
    D = np.where(last.alive[:n], last.D[:n], 1.0)
    j_D = int(inner[np.argmax(D[inner])])
    gone = inner[~last.alive[inner]]
    # 6  the numbers of the run
    ke, hg = energies(f)
    r = dict(name=c.name, R=c.R, alpha=c.alpha, r_in=c.r_in, r_out=c.r_out, mesh=c.mesh, d0=D0, d1=round(c.d1, 4),
             status="torn" if torn else "cracked" if len(gone) else "drawn",
             peak_force=float(F.max()), pull=float(s[-1]),
             hand_force=ha["force"], hand_ratio=ha["ratio"], wire_strength=ha["capacity"],
             steady_force=None, drift=None, ratio=None, break_pull=None, break_where=None,
             strain_axis=float(eps[row[0]]), strain_skin=float(eps[row[-1]]), strain_mean=e_mean,
             strain_max=float(eps[row].max()), strain_max_at=float((np.argmax(eps[row]) + 0.5) / nr),
             strain_ideal=ha["phi"], strain_from_drawing=bool(body),
             uniformity=float((eps[row[-1]] - eps[row[0]]) / e_mean) if e_mean else 0.0,
             vonmises_max=float(vm[j_vm]), vonmises_where=zone(pos[j_vm, 1], marks),
             axial_max=float(sy[j_sy]), axial_where=zone(pos[j_sy, 1], marks),
             pressure_max=float(p.max()), pressure_where=zone(y_p[int(np.argmax(p))], marks),
             pressure_entry=None if torn else float(p[y_p < marks["Lc"] / 2].max()),
             pressure_corner=None if torn else float(p[corner].max()),
             damage_max=float(D[j_D]), damage_where=zone(centre(last)[j_D, 1], marks),
             damage_radius=float(centre(last)[j_D, 0] / (c.d1 / 2)), lost_elements=len(gone),
             kinetic=ke, hourglass=hg, steady_from=inp["steady_from"])
    if torn:
        r["break_pull"] = float(pulled(last.t))
        prev = centre(d.state(len(times) - 2))[gone, 1].mean()
        r["break_where"] = zone(prev, marks) + (", in the pointed end" if centre(first)[gone, 1].mean() > 0 else
                                                ", in the drawn wire")
        if len(np.unique(gone % nr)) < 0.8 * nr:                # the lost elements are not one cross-section
            r["break_where"] += ", starting with cracks inside the wire"
    else:
        w = s >= min(inp["steady_from"], 0.75 * s[-1])
        half = s >= (s[w][0] + s[-1]) / 2
        r["steady_force"] = float(F[w].mean())
        r["drift"] = float(100 * (F[half].mean() - F[w & ~half].mean()) / F[w].mean())
        r["wire_strength"] = float((kf(eps[row]) * ring).sum() * math.pi * c.d1 ** 2 / 4)
        r["ratio"] = r["steady_force"] / r["wire_strength"]
    data = SimpleNamespace(s=s, F=F, x=(np.arange(nr) + 0.5) / nr, eps=eps[row], skin_y=y_p, p=p, marks=marks,
                           state=i + 1, n_states=len(times), q=q, last=last, D=D, n=n,
                           elements=dict(row=row + 1, skin=skin + 1, p_max=p_max + 1))
    data.track = track(d, q, curves(data))
    return r, data


def track(d, q, wanted):
    """The curves of curves() in numbers, for the plots: pulled length, position and values of the elements."""
    e = {name: np.array(list(elements.values())) - 1 for name, (_, elements, _) in wanted.items()}
    out = SimpleNamespace(s=[], y=[], strain=[], pressure=[], vonmises=[])
    for i in range(len(d.times)):
        a = d.state(i)
        sx, sy, sz, sxy = a.sig[e["vonmises"]][:, :4].T
        out.s.append(float(pulled(a.t)))
        out.y.append(a.xy[q[e["strain"]]][:, :, 1].mean())
        out.strain.append(a.eps[e["strain"]])
        out.pressure.append(-a.sig[e["pressure"], 0])
        out.vonmises.append(np.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * sxy ** 2))
    return SimpleNamespace(**{k: np.array(v) for k, v in vars(out).items()})


def curves(d):
    """The element curves that LS-PrePost plots over the pull (step 4): elements that end up at interesting places."""
    e, mid = d.elements, len(d.elements["row"]) // 2
    row = {"axis": int(e["row"][0]), "half radius": int(e["row"][mid]), "skin": int(e["row"][-1])}
    cone = e["skin"][len(e["skin"]) // 3]
    skin = {"skin, cone": int(cone), "skin, highest p": e["p_max"], "skin, bearing": int(e["skin"][-3])}
    return {"strain": (7, row, "Plastic strain of three elements across the wire"),
            "pressure": (1, skin, "Radial stress of skin elements [MPa]:  pressure = - value"),
            "vonmises": (9, row, "von Mises stress of three elements across the wire [MPa]")}


# ------------------------------------------------------------------------------------------------- interpretation
def interpret(r):
    """(heading, sentence) for every goal of the study, read from the numbers."""
    out = []

    def say(head, *parts):
        """Add one sentence under its heading."""
        out.append((head, " ".join(parts)))

    drawn, need = r["status"] != "torn", f"{r['hand_force']:.0f} N"
    if drawn:
        say("Result", "The wire is drawn without breaking." if r["status"] == "drawn" else
            f"The wire holds together, but it cracks inside ({r['lost_elements']} elements broken): not usable.",
            f"The steady force is {r['steady_force']:.0f} N,",
            f"{100 * r['ratio']:.0f} % of the strength of the drawn wire",
            f"(safe: up to {100 * SAFE:.0f} %)." if r["ratio"] <= SAFE else
            f"(critical: above {100 * SAFE:.0f} % small disturbances can break it).")
        say("Drawing force", f"Steady {r['steady_force']:.0f} N, peak {r['peak_force']:.0f} N;",
            f"hand check (Siebel) {need}, difference {100 * (r['steady_force'] / r['hand_force'] - 1):+.0f} %.",
            f"Change over the averaged part of the pull: {r['drift']:+.1f} %",
            "(steady)." if abs(r["drift"]) <= 3 else "(NOT steady yet: pull longer).")
    else:
        say("Result", f"The wire breaks. It carries at most {r['peak_force']:.0f} N and tears after",
            f"{r['break_pull']:.2f} mm of pull ({r['break_where']}). By the hand check this die needs {need},",
            f"{r['hand_ratio']:.2f} times the strength of the drawn wire.")
        say("Drawing force", f"The peak of {r['peak_force']:.0f} N is what the {r['d1']:.2f} mm wire can carry,",
            "not the drawing force of the die: the wire tears before the force needed for drawing is reached.")
    strain = f"Across the wire at the end of the bearing: axis {r['strain_axis']:.3f}, skin {r['strain_skin']:.3f}," \
             f" mean {r['strain_mean']:.3f}; ideal strain ln(A0/A1) = {r['strain_ideal']:.3f}."
    if r["strain_from_drawing"]:
        say("Plastic strain", strain, f"The extra {100 * (r['strain_mean'] / r['strain_ideal'] - 1):+.0f} % over the",
            "ideal strain is redundant shearing in the cone.")
        say("Uniformity", f"U = {r['uniformity']:+.3f}: the skin is strained",
            "more" if r["uniformity"] > 0 else "less", f"than the axis, by {abs(100 * r['uniformity']):.0f} % of the",
            f"mean strain (0 % = the same strain everywhere). Highest value {r['strain_max']:.3f} at",
            f"{100 * r['strain_max_at']:.0f} % of the radius.")
    else:
        say("Plastic strain", strain, "This part of the wire is still the pointed end with its start strain: the wire",
            "broke before drawn wire reached the end of the bearing.")
        say("Uniformity", "Not a drawing result here (the wire broke first).")
    say("Stress", f"Highest von Mises stress {r['vonmises_max']:.0f} MPa {r['vonmises_where']}, highest axial tension",
        f"{r['axial_max']:.0f} MPa {r['axial_where']}. The wire flows plastically above {YIELD:.0f} MPa and hardens.")
    say("Contact pressure", f"Highest {r['pressure_max']:.0f} MPa {r['pressure_where']}: the place where the die wears",
        "first." + (f" Average over the steady pull: {r['pressure_entry']:.0f} MPa where the wire first touches the "
                    f"die, {r['pressure_corner']:.0f} MPa at the corner before the bearing." if drawn else ""))
    if drawn:
        q = r["damage_radius"]
        place = "near the axis" if q < 0.35 else "near the skin" if q > 0.75 else "between axis and skin"
        say("Damage", f"Largest damage D = {r['damage_max']:.2f} {place}, {r['damage_where']}",
            "(an element breaks at 1).")
    say("Checks", f"Kinetic / internal energy {r['kinetic']:.1f} % (limit 5), hourglass / internal energy",
        f"{r['hourglass']:.1f} % (limit 10):", "fine." if r["kinetic"] < 5 and r["hourglass"] < 10 else
        "LIMIT EXCEEDED, look at this run.")
    return out


# ------------------------------------------------------------------------------------------------- topics of one die
CAPTION = {                                                # headings of the pictures in the window and in the report
    "die.png": "The die, cut open (Rhino)", "start.png": "Start position of the model",
    "prepost/animation.gif": "The pull in LS-PrePost: plastic strain",
    "prepost/animation_stress.gif": "The pull in LS-PrePost: von Mises stress",
    "prepost/strain.png": "Plastic strain in the wire", "prepost/vonmises.png": "von Mises stress in the wire",
    "prepost/axial.png": "Axial stress, + = tension", "prepost/radial.png": "Radial stress, − = pressure",
    "prepost/fillet.png": "The exit radius with the mesh", "prepost/end.png": "End of the run: plastic strain",
    "prepost/plot_force.png": "Force in LS-PrePost, per radian", "prepost/plot_strain.png": "Strain in LS-PrePost",
    "prepost/plot_vonmises.png": "Stress in LS-PrePost", "prepost/plot_pressure.png": "Pressure in LS-PrePost",
    "plots/force.png": "Drawing force over the pull", "plots/uniformity.png": "Strain across the wire",
    "plots/pressure.png": "Contact pressure along the die", "plots/damage.png": "Damage in the wire",
    "plots/over_strain.png": "Strain of three points", "plots/over_vonmises.png": "Stress of three points",
    "plots/over_pressure.png": "Pressure on three points"}
TOPICS = {      # one question each: pictures on the left and on the right as (small name, file), headings of
                # interpret(), how to read it, good sign
    "Overview": (
        (("strain", "prepost/animation.gif"), ("stress", "prepost/animation_stress.gif")),
        (("force", "plots/force.png"), ("strain", "plots/uniformity.png"), ("pressure", "plots/pressure.png")),
        ("Result", "Checks"),
        "The wire is pulled to the right through the fixed die. The die stays blue: it is rigid in the model, without "
        "strain and stress of its own. Every other topic answers one question.",
        "force steady, load in the safe range, no crack."),
    "Drawing force": (
        (("", "plots/force.png"),), (("", "prepost/plot_force.png"),), ("Drawing force",),
        "Left the force to pull the whole wire. Right the original curve of the model: it is calculated for 1 radian "
        "of the round wire, × 2π = left. Its x axis is exact after the first 0.25 mm (start ramp).",
        "a flat line far below the red one, where the drawn wire breaks."),
    "Strain, uniformity": (
        (("", "prepost/strain.png"),),
        (("across", "plots/uniformity.png"), ("over the pull", "plots/over_strain.png"),
         ("LS-PrePost", "prepost/plot_strain.png")), ("Uniformity", "Plastic strain"),
        "Is the wire deformed equally from the axis to the skin? The plot is a cut across the wire at the end of the "
        "bearing.",
        "a flat line close to the ideal strain (U near 0)."),
    "Stress": (
        (("von Mises", "prepost/vonmises.png"), ("axial", "prepost/axial.png"), ("radial", "prepost/radial.png"),
         ("moving", "prepost/animation_stress.gif")),
        (("over the pull", "plots/over_vonmises.png"), ("LS-PrePost", "prepost/plot_vonmises.png")), ("Stress",),
        "von Mises: how hard the material works. Axial: tension that pulls the wire apart. Radial: squeezing by the "
        "die.",
        "highest stress inside the die; behind the die no more flow, or the wire would neck."),
    "Contact pressure": (
        (("in the wire", "prepost/radial.png"), ("exit radius", "prepost/fillet.png")),
        (("along", "plots/pressure.png"), ("over the pull", "plots/over_pressure.png"),
         ("LS-PrePost", "prepost/plot_pressure.png")), ("Contact pressure",),
        "How hard the wire presses on the die: first peak at the entry, second peak at the corner before the bearing.",
        "low, wide peaks: the die wears more slowly there."),
    "Fracture": (
        (("", "plots/damage.png"),), (("", "prepost/end.png"),), ("Damage",),
        "Damage D grows with the strain. At D = 1 the material breaks and the element disappears.",
        "D well below 1 everywhere. The fracture strain was measured in tension, not under pressure."),
    "Die and model": (
        (("", "die.png"),), (("start position", "start.png"), ("exit radius", "prepost/fillet.png")), (),
        "Left the die from Rhino. Right the LS-DYNA model: only one half is calculated, because wire and die are "
        "round.",
        "die contour and model agree; the pointed end sits in the bearing.")}


# ------------------------------------------------------------------------------------------------- plots of one run
def style(ax, x, y, title=""):
    """The common look of all plots: axis texts, light grid, no frame."""
    ax.set_xlabel(x, color=INK, fontsize=12)
    ax.set_ylabel(y, color=INK, fontsize=12)
    if title:
        ax.set_title(title, fontsize=13, loc="left", color=INK, fontweight="bold")
    ax.grid(color="#e4e7eb", lw=0.8)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color("#b9c0c8")
    ax.tick_params(colors=INK, labelsize=11)


PAPER = dict(facecolor="white", alpha=0.75, edgecolor="none", pad=1.5)          # behind a text on a curve
SHAPE = (6.3, 4.2)                                                             # of every plot of a die [inch]


def new_plot(w=SHAPE[0], h=SHAPE[1]):
    """(pyplot, figure, axes) of w x h inches."""
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["font.family"] = ["Segoe UI", "Segoe UI Symbol", "DejaVu Sans"]
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(w, h), dpi=130)
    return plt, fig, ax


def plots(c, r, d):
    """All plots of one run, <run folder>/plots."""
    out = c.folder / "plots"
    out.mkdir(exist_ok=True)
    col = COLOUR.get(c.alpha, "#7a7a7a")

    def save(plt, fig, name):
        """Write the picture and close it."""
        fig.tight_layout()
        fig.savefig(out / f"{name}.png")
        plt.close(fig)

    drawn = r["status"] == "drawn"
    # force.png: drawing force over the pull, hand check, strength of the drawn wire
    plt, fig, ax = new_plot()
    ax.plot(d.s, d.F, color=col, lw=2.4)
    ax.axhline(r["hand_force"], color=SOFT, ls="--", lw=1.2)
    ax.axhline(r["wire_strength"], color="#c0392b", ls=":", lw=1.8)
    top = max(r["hand_force"], r["wire_strength"], d.F.max()) * 1.2
    for v, t, ink in ((r["hand_force"], f" hand check: {r['hand_force']:.0f} N needed", SOFT),
                      (r["wire_strength"], f" the drawn wire breaks at {r['wire_strength']:.0f} N", "#c0392b")):
        ax.annotate(t, (0.02 * d.s[-1], v), (0, 2), textcoords="offset points", va="bottom", fontsize=11, color=ink)
    if drawn:
        ax.axvspan(r["steady_from"], d.s[-1], color="#eef2f6", zorder=0)
        ax.text((r["steady_from"] + d.s[-1]) / 2, 0.03 * top, "steady part\n(averaged)", ha="center", fontsize=10,
                color=SOFT)
        ax.text(0.02 * d.s[-1], r["steady_force"] - 0.02 * top, f" LS-DYNA: steady force F = {r['steady_force']:.0f} N",
                va="top", fontsize=11, color=INK, fontweight="bold", bbox=PAPER)
    else:
        ax.annotate(f"the wire tears after {r['break_pull']:.2f} mm,\nhighest force {r['peak_force']:.0f} N ",
                    (d.s[-1], d.F[-1]), (0, -8), textcoords="offset points", ha="right", va="top", fontsize=11,
                    color=INK, fontweight="bold")
    ax.set_ylim(0, top)
    ax.set_xlim(0, d.s[-1] * 1.02)
    style(ax, "Pulled length  s  [mm]", "Drawing force  F  [N]")
    save(plt, fig, "force")

    # uniformity.png: strain from the axis to the skin
    plt, fig, ax = new_plot()
    ax.plot(d.x, d.eps, "o-", color=col, lw=2.4, ms=5)
    ax.axhline(r["strain_ideal"], color=SOFT, ls="--", lw=1.2)
    lo, hi = min(d.eps.min(), r["strain_ideal"]), max(d.eps.max(), r["strain_ideal"])
    above = d.eps[-1] > r["strain_ideal"]
    ax.annotate(f"perfectly uniform: ln(A0/A1) = {r['strain_ideal']:.2f}", (0.98, r["strain_ideal"]),
                (0, -3 if above else 3), textcoords="offset points", ha="right", fontsize=11, color=SOFT,
                va="top" if above else "bottom")
    ax.text(0.02, 0.96, f"axis {r['strain_axis']:.2f}     surface {r['strain_skin']:.2f}     "
            f"U = (surface - axis) / mean = {r['uniformity']:+.3f}", transform=ax.transAxes, va="top", fontsize=11,
            color=INK, fontweight="bold")
    ax.set_ylim(max(0, lo - 0.15 * hi), hi + 0.25 * hi)
    ax.set_xlim(0, 1)
    style(ax, "Position in the wire  r / R  [-]     (0 = axis,  1 = surface)", "Plastic strain  \u03c6  [-]" + (
        "" if r["strain_from_drawing"] else "   (pointed end)"))
    save(plt, fig, "uniformity")

    # pressure.png: contact pressure along cone and bearing
    plt, fig, ax = new_plot()
    ax.plot(d.skin_y, d.p, color=col, lw=2.4)
    top, lc, m = max(d.p.max(), 1) * 1.3, d.marks["Lc"], d.marks
    ax.axvspan(m["bear0"], m["bear1"], color="#eef2f6", zorder=0)
    for v, t in ((lc / 2, "CONE"), ((m["bear0"] + m["bear1"]) / 2, "BEARING")):
        ax.text(v, 0.985 * top, t, ha="center", va="top", fontsize=11, color=SOFT, fontweight="bold")
    if drawn:
        for part in (d.skin_y < lc / 2, (d.skin_y >= lc / 2) & (d.skin_y <= lc + m["t_out"] + 0.3)):
            k = np.flatnonzero(part)[int(np.argmax(d.p[part]))]
            ax.annotate(f"{d.p[k]:.0f} MPa", (d.skin_y[k], d.p[k]), (0, 5), textcoords="offset points", ha="center",
                        fontsize=11, color=INK, fontweight="bold")
    ax.axhline(0, color="#b9c0c8", lw=1)
    ax.set_ylim(min(0, d.p.min()) - 0.03 * top, top)
    style(ax, "Position along the die  y  [mm]     (0 = start of the cone)", "Contact pressure  p  [MPa]")
    save(plt, fig, "pressure")

    # over_strain, over_vonmises, over_pressure.png: three points followed over the pull
    three, ends = ("axis", "half radius", "surface"), ("ends in the cone", "ends at the peak", "ends in the bearing")
    for name, y, legend in (("strain", "Plastic strain  \u03c6  [-]", three),
                            ("vonmises", "von Mises stress  \u03c3v  [MPa]", three),
                            ("pressure", "Contact pressure  p  [MPa]", ends)):
        plt, fig, ax = new_plot()
        t, v = d.track, getattr(d.track, name)
        for k, (label, ink) in enumerate(zip(legend, ("#22262b", "#8e44ad", "#d9480f"))):
            ax.plot(t.s, v[:, k], color=ink, lw=2.2, label=label)
        lo, hi = min(0, v.min()), v.max()
        if name == "strain" and v.min() > 0.5 * hi:                     # the pointed end starts with its strain
            lo = v.min() - 0.3 * (hi - v.min())
        top = hi + 0.3 * (hi - lo)
        if legend is three:                                             # where the three points are at that time
            for a, b, zone_name, fill in ((0, m["Lc"], "IN THE CONE", "#fdf3e7"),
                                          (m["Lc"], m["bear1"], "IN THE BEARING", "#eef2f6")):
                inside = t.s[(t.y >= a) & (t.y <= b)]
                if len(inside) > 1:
                    ax.axvspan(inside[0], inside[-1], color=fill, zorder=0)
                    if inside[-1] - inside[0] > 0.15 * t.s[-1]:
                        ax.text((inside[0] + inside[-1]) / 2, top - 0.02 * (top - lo), zone_name, ha="center",
                                va="top", fontsize=10, color=SOFT, fontweight="bold")
        ax.set_ylim(lo - 0.03 * (top - lo) * (lo < 0), top)
        ax.set_xlim(0, t.s[-1])
        ax.legend(frameon=False, fontsize=11, **(dict(loc="upper left", bbox_to_anchor=(0, 0.93)) if drawn else
                                                 dict(loc="center right" if name == "pressure" else "lower center")))
        style(ax, "Pulled length  s  [mm]", y)
        save(plt, fig, f"over_{name}")

    # damage.png: damage at the end of the run, elements that broke are missing
    from matplotlib.collections import PolyCollection
    plt, fig, ax = new_plot()
    xy, ok = d.last.xy, d.last.alive[:d.n]
    px, py = (np.array(v) for v in zip(*profile(c)[0]))
    for side in (1, -1):                                                # both halves of the section
        pc = PolyCollection(np.stack([xy[d.q[ok]][:, :, 1], side * xy[d.q[ok]][:, :, 0]], axis=2), array=d.D[ok],
                            cmap="YlOrRd", edgecolors="face", linewidths=0.2)
        pc.set_clim(0, 1)
        ax.add_collection(pc)
        ax.fill_between(px, side * py, side * (py + 0.5), color="#a5acb6", lw=0)
    x0, x1 = -2.6, max(m["end"] + 1.2, min(xy[:, 1].max(), m["end"] + 4))
    high = min(D0 / 2 + 1.6, (x1 - x0) / 2.8)
    ax.set(xlim=(x0, x1), ylim=(-high, high))
    ax.set_aspect("equal")
    fig.colorbar(pc, ax=ax, fraction=0.03, pad=0.02).ax.tick_params(labelsize=11, colors=INK)
    style(ax, "Position along the wire  y  [mm]", "Radius  r  [mm]")
    ax.grid(False)
    save(plt, fig, "damage")

    # curves.json: the curves in numbers, for compare()
    thin = np.unique(np.linspace(0, len(d.s) - 1, 400).astype(int))
    curve = dict(s=d.s[thin], F=d.F[thin], x=d.x, strain=d.eps, y=np.asarray(d.skin_y) - m["bear0"], p=d.p)
    (out / "curves.json").write_text(json.dumps({k: np.round(v, 5).tolist() for k, v in curve.items()}))


# ------------------------------------------------------------------------------------------------- dies side by side
def labels(runs):
    """A short name for every die: only what is different between them."""
    parts = [[f"{r['R']:.1f} %", f"{r['alpha']:g}°", f"radii {r['r_in']:g} / {r['r_out']:g}" if r["r_in"] or r["r_out"]
              else "sharp"] for r in runs]
    differ = [k for k in range(3) if len({p[k] for p in parts}) > 1]
    return [", ".join(p[k] for k in differ) or f"{p[1]}, {r['mesh']} mesh" for p, r in zip(parts, runs)]


def lowest(runs, names, value, near):
    """The names of the dies with the lowest value; a difference below near counts as equal."""
    low = min(map(value, runs))
    best = [n for r, n in zip(runs, names) if value(r) - low < near]
    return "no real difference" if len(best) == len(runs) else " and ".join(best)


COMPARED = {"force": "Drawing force", "strain": "Strain across the wire", "pressure": "Contact pressure along the die"}


def compare(runs, stem):
    """results/<stem>_force.png, _strain.png, _pressure.png: up to four dies in one plot each. Returns one sentence:
    which die is best in what."""
    runs = [r for r in runs if (RUNS / r["name"] / "plots/curves.json").exists()][:len(INKS)]
    if not runs:
        return ""
    names, data = labels(runs), [json.loads((RUNS / r["name"] / "plots/curves.json").read_text()) for r in runs]
    ink = [COLOUR.get(r["alpha"], SOFT) for r in runs]
    ink = ink if len(set(ink)) == len(runs) else INKS
    drawn = [(r, n) for r, n in zip(runs, names) if r["status"] == "drawn"]
    for what, x, y, across, up in (
            ("force", "s", "F", "Pulled length  s  [mm]", "Drawing force  F  [N]"),
            ("strain", "x", "strain", "Position in the wire  r / R  [-]     (0 = axis,  1 = surface)",
             "Plastic strain  \u03c6  [-]"),
            ("pressure", "y", "p", "Position along the die [mm]     (0 = start of the bearing)",
             "Contact pressure  p  [MPa]")):
        plt, fig, ax = new_plot()
        shown = list(zip(runs, names, data, ink))
        if what != "force":                                             # a torn wire: only its force is a result
            shown = [v for v in shown if v[0]["strain_from_drawing"]] or shown
        for r, n, q, col in shown:
            said = {"force": f"{r['steady_force']:.0f} N, load {100 * r['ratio']:.0f} %" if r["ratio"] else
                    f"tears at {r['peak_force']:.0f} N", "strain": f"U {r['uniformity']:+.3f}",
                    "pressure": f"highest {r['pressure_max']:.0f} MPa"}[what]
            ax.plot(q[x], q[y], color=col, lw=2.4, label=f"{n}:  {said}")
        top, low = max(max(v[2][y]) for v in shown), min(min(v[2][y]) for v in shown)
        if what == "strain":
            low, top = max(0, low - 0.25 * top), 1.3 * top
        else:
            low, top = 0 if what == "force" else -0.05 * top, (1.15 if what == "force" else 1.35) * top
        if what == "pressure":
            ax.axvspan(0, LB, color="#eef2f6", zorder=0)
            ax.text(LB / 2, 0.02 * top, "BEARING", ha="center", fontsize=11, color=SOFT, fontweight="bold")
            ax.text(-0.1, 0.02 * top, "CONE", ha="right", fontsize=11, color=SOFT, fontweight="bold")
        ax.set_ylim(low, top)
        if what != "pressure":
            ax.set_xlim(0, max(max(q[x]) for q in data) if what == "force" else 1)
        ax.legend(frameon=False, fontsize=12, loc="lower right" if what == "force" else "upper left")
        style(ax, across, up)
        fig.tight_layout()
        fig.savefig(RESULTS / f"{stem}_{what}.png")
        plt.close(fig)
    if len(drawn) < 2:
        return "The other dies tear the wire." if drawn and len(runs) > 1 else ""
    ok, name = zip(*drawn)
    if len({r["R"] for r in ok}) == 1:                                  # one reduction: the forces compare directly
        first = "Lowest force: " + lowest(ok, name, lambda r: r["steady_force"], 20)
    else:
        first = "Lowest load: " + lowest(ok, name, lambda r: r["ratio"], 0.01)
    return (f"{first}.   Most even strain: {lowest(ok, name, lambda r: abs(r['uniformity']), 0.01)}."
            f"   Lowest contact pressure: {lowest(ok, name, lambda r: r['pressure_max'], 25)}.")


def every_angle(res):
    """The drawn dies of one reduction at every angle (the light pass of the study), [] if there are none."""
    groups = {}
    for r in res:
        if r["status"] == "drawn":
            groups.setdefault((r["R"], r["r_in"], r["r_out"], r["mesh"]), {})[r["alpha"]] = r
    full = [g for g in groups.values() if len(g) == len(ANGLES) > 1]
    return list(max(full, key=lambda g: next(iter(g.values()))["R"]).values()) if full else []


# ------------------------------------------------------------------------------------------------- report of one run
CSS = """body{font:15px/1.55 Segoe UI,Arial,sans-serif;max-width:1040px;margin:24px auto;padding:0 18px;color:#22262b}
h1{font-size:24px;margin:0 0 4px}
h2{font-size:18px;margin:30px 0 8px;border-bottom:1px solid #e4e7eb;padding-bottom:4px}
img{max-width:100%;border:1px solid #e4e7eb;border-radius:6px;margin:6px 0}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px} .two p{margin:0;font-size:13px;color:#6b7480}
table{border-collapse:collapse;font-size:14px;width:100%}
td,th{border-bottom:1px solid #e4e7eb;padding:6px 8px;text-align:right} td:first-child,th:first-child{text-align:left}
th{color:#6b7480;font-weight:600} .torn{background:#fdecea;border-left:5px solid #c0392b}
.cracked,.critical{background:#fff1cc;border-left:5px solid #e0a100}
.drawn{background:#e8f6ee;border-left:5px solid #0a8f20} .verdict{padding:10px 14px;margin:14px 0;font-size:16px}
.sub{color:#6b7480;margin:0 0 10px} .two p.says{font-size:14px;color:#22262b;min-height:88px} .limit{color:#a86500}
h3{font-size:16px;margin:22px 0 6px} li{margin:3px 0}
dl{display:grid;grid-template-columns:150px 1fr;gap:6px 14px} dt{font-weight:600}
dd{margin:0} a{color:#1c63b7} @media(max-width:700px){.two{grid-template-columns:1fr}dl{grid-template-columns:1fr}}"""


def page(title, body):
    """A complete HTML page."""
    return f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{html.escape(title)}</title>" \
           f"<meta name='viewport' content='width=device-width'><style>{CSS}</style></head><body>{body}</body></html>"


def title_of(r):
    """The die in one line."""
    radii = f", entry radius {r['r_in']:g} mm, exit radius {r['r_out']:g} mm" if r["r_in"] or r["r_out"] else ""
    return f"{r['d0']:g} → {r['d1']:.2f} mm, reduction {r['R']:.1f} %, {r['alpha']:g}°{radii}"


def report(c, r):
    """report.html of one run: the result, then every topic with its interpretation and pictures."""
    text, f = dict(interpret(r)), c.folder
    look = "critical" if r["status"] == "drawn" and r["ratio"] > SAFE else r["status"]
    sharp = "sharp corners" if not (c.r_in or c.r_out) else f"radii {c.r_in:g} / {c.r_out:g} mm"
    table = [("reduction R = 1 − (d1/d0)²", f"{r['R']:.2f} %"),
             ("die", f"{c.alpha:g}°, bearing {LB:g} mm, {sharp}"),
             ("material", f"{MATERIAL}; friction {MU:g} (assumed)"),
             ("mesh", f"{c.mesh}: {MESH[c.mesh][1]} elements across the radius")]

    def section(topic):
        """One topic: its interpretation, how to read it, its pictures."""
        left, right, heads, how, good = TOPICS[topic]
        files = [p for _, p in (left if topic == "Overview" else left + right) if (f / p).exists()]
        said = "".join(f"<dt>{h}</dt><dd>{html.escape(text[h])}</dd>" for h in heads if h in text and h != "Result")
        pictures = "".join(f"<div><p>{CAPTION[p]}</p><img src='{p}' alt='{CAPTION[p]}'></div>" for p in files)
        return (f"<h2>{topic}</h2><dl>{said}</dl><p class='sub'>{how} Good sign: {good}</p>"
                f"<div class='two'>{pictures}</div>")

    body = f"""<h1>{title_of(r)}</h1><p class='sub'>{r['name']} · LS-DYNA 2D axisymmetric</p>
<div class='verdict {look}'>{html.escape(text['Result'])}</div>
<table>{''.join(f'<tr><td>{a}</td><td>{html.escape(b)}</td></tr>' for a, b in table)}</table>
{''.join(section(topic) for topic in TOPICS)}"""
    (f / "report.html").write_text(page(r["name"], body), encoding="utf-8")


def write(c, r, d, log=print):
    """Plots, report and result.json of one run."""
    plots(c, r, d)
    report(c, r)
    (c.folder / "result.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    log(f"RESULT {c.name}: " + dict(interpret(r))["Result"])


# ------------------------------------------------------------------------------------------------- all runs
def all_results(current=True):
    """Results of every finished run (current = only runs made with the inputs of today's inputs.ini)."""
    out = []
    for f in sorted(RUNS.glob("R*/result.json")):
        c, inp, r = load(f.parent)
        r["current"] = common.same(inp, c)
        if r["current"] or not current:
            out.append(r)
    return sorted(out, key=lambda r: (r["R"], r["alpha"], r["r_in"], r["r_out"], r["mesh"]))


def u_text(r):
    """Uniformity U as text; a dash if the wire broke before a drawn piece came out of the die."""
    return f"{r['uniformity']:+.3f}" if r["strain_from_drawing"] else "–"


def limits(res, mesh=None, sharp=True):
    """Per angle: largest drawn and smallest torn reduction [%], of the sharp dies only or of all dies."""
    out = {}
    for a in sorted({r["alpha"] for r in res}):
        q = [r for r in res if r["alpha"] == a and mesh in (None, r["mesh"])
             and not (sharp and (r["r_in"] or r["r_out"]))]
        drawn, torn = ([r["R"] for r in q if (r["status"] == "drawn") == good] for good in (True, False))
        if q:
            out[a] = (max(drawn, default=None), min(torn, default=None))
    return out


HEADINGS = dict(                                        # columns of results/results.csv: the main numbers first
    name="die", R="reduction [%]", alpha="half-angle [deg]", r_in="entry radius [mm]", r_out="exit radius [mm]",
    mesh="mesh", d0="diameter before [mm]", d1="diameter after [mm]", status="result", steady_force="drawing force [N]",
    wire_strength="strength of the drawn wire [N]", ratio="load [-]", uniformity="uniformity U [-]",
    pressure_max="highest contact pressure [MPa]", damage_max="largest damage D [-]",
    hand_force="force by the hand check [N]", hand_ratio="load by the hand check [-]",
    peak_force="peak force [N]", drift="change of the steady force [%]", pull="pulled length [mm]",
    steady_from="steady from [mm]", break_pull="pulled length at fracture [mm]", break_where="place of fracture",
    strain_axis="strain at the axis [-]", strain_skin="strain at the skin [-]", strain_mean="mean strain [-]",
    strain_ideal="ideal strain ln(A0/A1) [-]", strain_max="largest strain [-]",
    strain_max_at="r/R of the largest strain [-]", strain_from_drawing="strain made by the die (not by the pointing)",
    vonmises_max="highest von Mises stress [MPa]", vonmises_where="place of the highest von Mises stress",
    axial_max="highest axial stress [MPa]", axial_where="place of the highest axial stress",
    pressure_where="place of the highest pressure", pressure_entry="pressure peak at the start of the cone [MPa]",
    pressure_corner="pressure peak at the end of the cone [MPa]", damage_where="place of the largest damage",
    damage_radius="r/R of the largest damage [-]", lost_elements="deleted elements [-]",
    kinetic="kinetic / internal energy [%]", hourglass="hourglass / internal energy [%]")


def overview(log=print):
    """results/: the table of all runs, the limit plot and the overview report."""
    from optimisation import exit_search, summary
    res = all_results()
    if not res:
        return
    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / "results.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(HEADINGS), extrasaction="ignore")
        w.writerow(HEADINGS)
        w.writerows({k: round(v, 4) if isinstance(v, float) else v for k, v in r.items()} for r in res)
    limit_plot(res)
    lim = limits(res, sharp=False)
    said = []
    for a, (lo, hi) in lim.items():
        d = {k: f"{v:.1f} % (d1 {D0 * math.sqrt(1 - v / 100):.2f} mm)" for k, v in (("lo", lo), ("hi", hi)) if v}
        said.append(f"<tr><td>{a:g}°</td><td>{d.get('lo', '–')}</td><td>{d.get('hi', '–')}</td>"
                    f"<td>{hand_limit(a):.1f} %</td></tr>")
    row = "".join(
        f"<tr><td><a href='../runs/{r['name']}/report.html'>{r['name']}</a></td><td>{r['d1']:.2f}</td>"
        f"<td>{r['R']:.1f}</td><td>{r['alpha']:g}</td><td>{r['r_in']:g} / {r['r_out']:g}</td><td>{r['status']}</td><td>"
        f"{r['steady_force'] or r['peak_force']:.0f}{'' if r['steady_force'] else ' (peak)'}</td>"
        f"<td>{'%.1f' % (100 * r['ratio']) if r['ratio'] else '–'}</td>"
        f"<td>{100 * r['hand_ratio']:.1f}</td><td>{u_text(r)}</td>"
        f"<td>{r['pressure_max']:.0f}</td><td>{r['damage_max']:.2f}</td></tr>" for r in res)
    body = f"""<h1>Largest reduction in one pass from {D0:g} mm</h1>
<p class='sub'>LS-DYNA 2D axisymmetric · {MATERIAL} · bearing {LB:g} mm · friction {MU:g}</p>
{summary.text()}
{loop_text()}
{tests_text()}
{angles_text(res)}
<h2>All dies and the breaking limit</h2>
<img src='limit.png' alt='drawn and torn runs'>
<h3>Where the wire starts to break</h3>
<p class='sub'>All tested dies, with any radii.</p>
<table><tr><th>angle</th><th>largest reduction drawn</th><th>smallest reduction torn</th>
<th>hand check: breaks from</th></tr>
{''.join(said)}</table>
{exit_search.text()}
<h2>All runs</h2>
<table><tr><th>run</th><th>d1 [mm]</th><th>R [%]</th><th>angle [°]</th><th>radii in / out [mm]</th>
<th>result</th><th>force [N]</th><th>load [%]</th><th>hand check [%]</th><th>U</th><th>max pressure [MPa]</th>
<th>max damage</th></tr>
{row}</table>{limitations()}"""
    (RESULTS / "report.html").write_text(page("Largest reduction in one pass", body), encoding="utf-8")
    log(f"overview of {len(res)} runs: results/report.html")


def loop_text():
    """The LS-OPT loop in the overview report: the best die, one picture and one sentence per question, LS-OPT's own
    plots, the test with new dies."""
    from optimisation import lsopt_link, lsopt_plots, summary
    said, found = lsopt_plots.sentences(), lsopt_plots.answer()
    if not said:
        return ""
    best = (f"<p>{found[0]}: <b>{found[1]}</b></p><table>" + "".join(
        f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in found[2]) + "</table>") if found else \
        "<p>No die stays below the limit yet.</p>"
    top = next(iter(summary.finals("")), None)
    if found and top and top[0]["name"] != found[3]:
        best += (f"<p>This is the best die that passed inside the loop. A separate search with the fine mesh found a "
                 f"larger reduction afterwards: {top[0]['d1']:.2f} mm = {top[0]['R']:.1f} %, see the answer above.</p>")
    pictures = "".join(f"<h3>{q}</h3><p>{said[k]}</p><img src='lsopt_{k}.png' alt='{q}'>"
                       for k, q in lsopt_plots.QUESTION.items() if k in said)
    steps = "".join(f"<tr><td>{s['round']}</td><td>{s['dies']}</td><td>{lsopt_link.die_text(s['predicted'])}</td>"
                    f"<td>{100 * s['predicted']['ratio']:.1f}</td><td>{100 * s['tested']['ratio']:.1f}</td></tr>"
                    for s in lsopt_link.learned())
    even = f", uniformity U ≤ {common.EVEN:g}" if common.EVEN else ""
    return f"""<h2>LS-OPT: the largest reduction</h2>
<p class='sub'>Load = drawing force / strength of the drawn wire ≤ {100 * lsopt_link.limit_of():g} %{even};
{LSOPT['mesh']} mesh in the loop, fine mesh for the final die.
LS-OPT looks for {lsopt_link.goal_text()}.</p>{best}{pictures}
<h3>Every guess was tested</h3>
<table><tr><th>round</th><th>dies</th><th>best die predicted by LS-OPT</th><th>predicted load [%]</th>
<th>simulated load [%]</th></tr>{steps}</table>{original_text()}{checkpoint_text()}"""


def tests_text():
    """The nine published drawing tests in the overview report; empty before they are done."""
    from checks import real_tests
    rows = real_tests.results()
    said = real_tests.sentences(rows)
    if not said:
        return ""
    table = "".join(
        f"<tr><td>{real_tests.WIRES[t.wire]['about']}, {real_tests.label(t)}</td><td>{t.pull / 1000:.2f}</td>"
        + "".join(f"<td>{t.pull * (1 + e[m] / 100) / 1000:.2f}</td><td>{e[m]:+.1f}</td>" if m in e else
                  "<td>–</td><td>–</td>" for m in real_tests.MESHES) + "</tr>" for t, e in rows)
    sources = "; ".join(f"{w['about']}: {w['source']}" for w in real_tests.WIRES.values())
    return f"""<h2>Is the model right? Nine published drawing tests</h2><p>{said['pull']} {said.get('mesh', '')}</p>
<table><tr><th>test</th><th>measured [kN]</th><th>coarse mesh [kN]</th><th>error [%]</th><th>fine mesh [kN]</th>
<th>error [%]</th></tr>{table}</table><img src='tests.png' alt='error of the simulated pull in every test'>
<p class='limit'>Limitation: {said['limits']}</p><p class='sub'>Sources: {sources}</p>"""


def original_text():
    """LS-OPT's own plots in the overview report: what every plot says and what it cannot say."""
    from optimisation.lsopt_viewer import ORIGINAL, VIEWS, texts
    said, out = texts(), ""
    for view, (question, cards) in VIEWS.items():
        figures = "".join(
            f"<div><p class='says'><b>{said[p][0]}</b><br>{said[p][1]}<br><span class='limit'>Limitation: {said[p][2]}"
            f"</span></p><img src='{ORIGINAL.name}/{p}.png' alt='{said[p][0]}'></div>"
            for card in cards for p in card if p in said and (ORIGINAL / f"{p}.png").exists())
        out += f"<h3>{view}: {question}</h3><div class='two'>{figures}</div>" if figures else ""
    return (f"<h2>Original plots of LS-OPT</h2><p class='sub'>Saved by the LS-OPT Viewer; the ring marks the best "
            f"die.</p>{out}") if out else ""


def checkpoint_text():
    """The test of LS-OPT's surface with new dies in the overview report; empty before it is done."""
    from checks import checkpoints
    from optimisation.lsopt_viewer import ORIGINAL, pressure_picture
    rows = checkpoints.results()
    said = checkpoints.sentences(rows)
    if not said:
        return ""
    table = "".join(
        f"<tr><td>{title_of(common.load(r['die'].folder)[2])}</td><td>{100 * e['load']:.1f}</td>"
        f"<td>{100 * t['load']:.1f}</td><td>{100 * (e['load'] - t['load']):+.1f}</td><td>{e['uniformity']:.3f}</td>"
        f"<td>{t['uniformity']:.3f}</td><td>{e['pressure']:.0f}</td><td>{t['pressure']:.0f}</td></tr>"
        for r in rows if (t := r["simulated"]) and (e := r["expected"]["kriging"]))
    waves = "".join(
        f"<div><p>{about}</p><img src='{ORIGINAL.name}/{f.name}' alt='pressure surface, {k}'></div>"
        for k, about in checkpoints.ABOUT.items() if (f := pressure_picture(k)).exists())
    return f"""<h2>Checkpoints: how good is the surface at dies it has never seen?</h2><p>{said['load']}</p>
<table><tr><th>new die</th><th>load expected [%]</th><th>simulated</th><th>error [points]</th><th>U expected</th>
<th>simulated</th><th>pressure expected [MPa]</th><th>simulated</th></tr>{table}</table>
<h3>The same dies with other kinds of surface</h3><p>{said.get('surfaces', '')} {said.get('pressure', '')}</p>
<img src='checkpoints.png' alt='error of every surface at every new die'><div class='two'>{waves}</div>
<p class='limit'>Limitation: {said['limits']}</p>"""


def limitations():
    """What the results do not say, at the end of the overview report."""
    from optimisation import lsopt_plots, summary
    found = lsopt_plots.answer()
    r = next((q for q in all_results() if found and q["name"] == found[3]), None)
    out = [f"Friction {MU:g} is assumed: no measured value for CuCrZr wire was found. The force depends on it.",
           f"The flow curve was measured on bars, not on thin wire, up to a plastic strain of {EPS_TEST:g}"
           + (f"; the best die needs {r['strain_ideal']:.2f} on average." if r else "."),
           "The fracture strain was measured in tension. Under pressure, as in most of the die, it is extrapolated.",
           "Speed and heat are not in the model. Fast drawing makes this copper about 7 % stronger (at 1000 1/s).",
           "The surface of LS-OPT between the tested dies is an estimate. The waves in its pictures are not physics.",
           "Uniformity was evaluated, not optimised. The contact pressure only decided between equal reductions."]
    if any(q[0]["alpha"] == max(ANGLES) for q in summary.finals("")):
        out.append(f"The best angle, {max(ANGLES):g}°, is the largest of the study. Larger ones were not simulated.")
    out.append("The results are not yet confirmed by a drawing test with a real wire.")
    return "<h2>Limitations</h2><ul>" + "".join(f"<li>{q}</li>" for q in out) + "</ul>"


def angles_text(res):
    """The die angles at one reduction next to each other in the overview report; empty before they are done."""
    runs = every_angle(res)
    if not runs:
        return ""
    said = compare(runs, "angles")
    pictures = "".join(f"<div><p>{head}</p><img src='angles_{what}.png' alt='{head}'></div>"
                       for what, head in COMPARED.items())
    return f"""<h2>The die angles at the same reduction ({runs[0]['R']:.1f} %)</h2><p>{said}</p>
<div class='two'>{pictures}</div>"""


def theory_limit():
    """Reduction [%] of a perfect die, without friction and shearing, that loads the drawn wire to 100 %."""
    lo, hi = 0.1, 4.0
    for _ in range(50):
        phi = (lo + hi) / 2
        lo, hi = (phi, hi) if kf_mean(phi) * phi < kf(phi) else (lo, phi)
    return 100 * (1 - math.exp(-lo))


def limit_plot(res):
    """limit.png: load against the reduction, for every run and as the hand check says."""
    from common import Case
    plt, fig, ax = new_plot(10, 5)
    top, safe = 190, 100 * SAFE
    ax.axhspan(0, safe, color="#0a8f20", alpha=0.06, lw=0)
    ax.axhspan(safe, 100, color="#e0a100", alpha=0.12, lw=0)
    ax.axhspan(100, top, color="#c0392b", alpha=0.06, lw=0)
    x = np.linspace(15, 88, 200)
    for a in ANGLES:
        col = COLOUR.get(a, "#7a7a7a")
        ax.plot(x, [100 * hand(Case(v, a))["ratio"] for v in x], color=col, lw=1.2, ls="--", alpha=0.8)
        q = [r for r in res if r["alpha"] == a]
        dr, to = [r for r in q if r["status"] == "drawn"], [r for r in q if r["status"] != "drawn"]
        ax.plot([r["R"] for r in dr], [100 * r["ratio"] for r in dr], "o", ms=9, color=col, mec="white", mew=1.2,
                zorder=4, label=f"{short(a)}°")
        ax.plot([r["R"] for r in to], [100 + 5 * (1 + ANGLES.index(a))] * len(to), "X", ms=10, color=col,
                mec="white", mew=1.2, zorder=4)
    for v, t in ((USUAL, f"usual for \nthin wire: \nup to {USUAL} % "),
                 (theory_limit(), f"theory limit {theory_limit():.0f} % \n(no friction, \nno shearing) ")):
        ax.axvline(v, color="#9aa3ad", lw=1)
        ax.text(v, top * 0.985, t, va="top", ha="right", fontsize=11, color=SOFT)
    for y, t in ((5, f"safe: up to {safe:g} %"), (safe + 3, "critical"), (105, "the wire breaks")):
        ax.text(15.5, y, t, fontsize=12, color=SOFT)
    ax.set(xlim=(15, 88), ylim=(0, top))
    style(ax, "Reduction in one pass [%]", "Load = force / strength of the drawn wire [%]")
    ax.legend(frameon=False, loc="lower right", title="die angle", fontsize=11, title_fontsize=11)
    fig.text(0.01, 0.018, "● drawn    ✖ torn: no steady force, placed just above 100 %    – – hand check (Siebel)",
             fontsize=11, color=SOFT, fontfamily="Segoe UI Symbol")
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(RESULTS / "limit.png")
    plt.close(fig)
