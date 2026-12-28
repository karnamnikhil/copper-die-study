"""
summary.py - the answer of the whole study: the largest safe reduction, for every final die and every variant.

Input    the finished runs of the study and of variants/<name> (variants.py), the LS-OPT surfaces
Output   results/limit_chart.png, even_chart.png, results/summary.csv and the first section of results/report.html

A final die is a die with the fine mesh that passes while the next smaller one (0.01 mm) fails. The strength of the wire
is calculated with the diameter of the die. The drawn wire is a little thinner or thicker than the die, so the load is
also given for its real diameter, measured in the simulation.
"""
import csv
import json
import math
import warnings

import numpy as np

from common import ANGLES, D0, E, MU, NU, RESULTS, SAFE, STEP_EXIT, WORK, kf, kf_mean
from optimisation import lsopt_link
from steps.d3plot import D3plot
from steps.step5_results import INK, SOFT, new_plot, style

ABOUT = {"": "main study", "friction_006": "very good lubrication",
         "even_wire": "second condition U ≤ 0.08", "as_steel": "die and friction of the steel study",
         "strong_wire": "wire that starts stronger (420 MPa)"}
SEARCHED = ("", "friction_006")                                        # the folders with a whole LS-OPT search
LINES = {"": "#c2571a", "friction_006": "#1c63b7"}
CACHE = RESULTS / "real_diameter.json"


def folder(name):
    """The folder of the study ("") or of a variant."""
    return WORK / "variants" / name if name else WORK


def runs(name):
    """[(result, inputs, run folder)] of the fine-mesh runs of one folder."""
    out = []
    for f in sorted((folder(name) / "runs").glob("R*/result.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        if r["mesh"] == "fine":
            out.append((r, json.loads((f.parent / "inputs.json").read_text(encoding="utf-8")), f.parent))
    return out


def finals(name):
    """[(passing die, next smaller failing die, run folder)] of every shape whose exact limit is known."""
    shapes = {}
    for r, _, f in runs(name):
        shapes.setdefault((r["alpha"], r["r_in"], r["r_out"]), {})[round(r["d1"] / STEP_EXIT)] = r, f
    out = []
    for q in shapes.values():
        good = {k for k, (r, _) in q.items() if r["status"] == "drawn" and r["ratio"] <= SAFE}
        out += [(q[k][0], q[k - 1][0], q[k][1]) for k in good if k - 1 in q and k - 1 not in good]
    return sorted(out, key=lambda v: -v[0]["R"])


def real_diameter(f, r):
    """Diameter [mm] of the unloaded drawn wire, 0.2 to 0.8 mm behind the bearing, mean of the last quarter of the
    pull. Kept in a file: reading the simulation takes a second."""
    known = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    key = f"{f.parent.parent.name}/{f.name}/{(f / 'result.json').stat().st_mtime:.0f}"
    if key not in known:
        d = D3plot(f)
        n = int((d.part == 1).sum())
        quads = d.quads[:n]
        across = d.state(0).xy[quads].mean(axis=1)[:, 0]                # rows of elements: axis ... skin
        skin = quads[np.arange(n).reshape(-1, int(np.argmax(np.diff(across) < 0)) + 1)[:, -1]]
        profile = [[float(v) for v in line.split(",")] for line in (f / "die_profile.csv").read_text().splitlines()
                   if line[:1] in "-0123456789"]
        end = max(x for x, y in profile if y - min(p[1] for p in profile) < 1e-5)
        radii = []
        for i in range(3 * len(d.times) // 4, len(d.times)):
            xy = d.state(i).xy[skin]
            y = xy[:, :, 1].mean(axis=1)
            here = (y > end + 0.2) & (y < end + 0.8)
            if here.any():
                radii.append(np.sort(xy[here][:, :, 0], axis=1)[:, 2:].mean())
        radius = float(np.mean(radii))
        stretched = NU * r["steady_force"] / (math.pi * radius ** 2) / E       # the pull makes the wire thinner
        known[key] = 2 * radius / (1 - stretched)
        CACHE.write_text(json.dumps(known, indent=1), encoding="utf-8")
    return known[key]


def table():
    """One row per final die of the study and its variants; [] before the first one is known."""
    out = []
    for name, about in ABOUT.items():
        for ok, bad, f in finals(name):
            inp = json.loads((f / "inputs.json").read_text(encoding="utf-8"))
            real = real_diameter(f, ok)
            out.append({"case": about, "friction [-]": inp["friction"], "half-angle [deg]": ok["alpha"],
                        "entry radius [mm]": ok["r_in"], "exit radius [mm]": ok["r_out"],
                        "smallest safe diameter [mm]": ok["d1"], "reduction [%]": ok["R"],
                        "force [N]": ok["steady_force"], "load [%]": 100 * ok["ratio"],
                        "load with the real wire diameter [%]": 100 * ok["ratio"] * (ok["d1"] / real) ** 2,
                        "load of the next smaller die [%]": 100 * bad["ratio"] if bad["ratio"] else None,
                        "uniformity U [-]": ok["uniformity"], "highest pressure [MPa]": ok["pressure_max"],
                        "largest damage D [-]": ok["damage_max"], "folder": name})
    return out


def plain(v):
    """A value of the table for summary.csv: four digits, and signs that every program reads."""
    if isinstance(v, float):
        return f"{v:.4g}" if abs(v) < 1000 else f"{v:.0f}"
    return v.replace("≤", "<=") if isinstance(v, str) else v


def surface_limits(name):
    """{angle: largest reduction [%] at the load limit, with the best radii} on the LS-OPT surface of a search."""
    s = lsopt_link.surface(folder(name) / "lsopt")
    out = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        for a in ANGLES if s else ():
            found = [R for x in s.axes["r_in"] for y in s.axes["r_out"]
                     if (R := s.largest(SAFE, alpha=a, r_in=x, r_out=y))]
            if found:
                out[a] = max(found)
    return out


def by_hand(alpha, friction):
    """Reduction [%] at which the hand check (Siebel) reaches the load limit."""
    a, lo, hi = math.radians(alpha), 0.01, 3.0
    for _ in range(50):
        phi = (lo + hi) / 2
        load = kf_mean(phi) * (phi * (1 + friction / a) + 2 / 3 * a) / kf(phi)
        lo, hi = (phi, hi) if load < SAFE else (lo, phi)
    return 100 * (1 - math.exp(-lo))


def chart(rows):
    """limit_chart.png: the largest safe reduction over the die angle for both frictions."""
    plt, fig, ax = new_plot(9, 5)
    x = np.linspace(min(ANGLES), max(ANGLES), 40)
    for name in SEARCHED:
        q = [r for r in rows if r["folder"] == name]
        limit = surface_limits(name)
        if not q or not limit:
            continue
        mu, col = q[0]["friction [-]"], LINES[name]
        ax.plot(list(limit), list(limit.values()), "-", color=col, lw=2.4, label=f"friction {mu:g}: LS-OPT surface")
        ax.plot(x, [by_hand(a, mu) for a in x], "--", color=col, lw=1.3, label=f"friction {mu:g}: Siebel formula")
        q = {r["half-angle [deg]"]: r for r in reversed(q)}.values()          # one dot per angle: the best die there
        ax.plot([r["half-angle [deg]"] for r in q], [r["reduction [%]"] for r in q], "o", ms=11, color=col, mec="white",
                mew=1.5, zorder=4, label=f"friction {mu:g}: final die, fine mesh")
        for r in q:
            ax.annotate(f"{r['reduction [%]']:.1f} %\n{r['smallest safe diameter [mm]']:.2f} mm",
                        (r["half-angle [deg]"], r["reduction [%]"]), (0, -13), textcoords="offset points", ha="center",
                        va="top", fontsize=11, color=INK, fontweight="bold")
    ax.axhline(25, color="#9aa3ad", lw=1)
    ax.text(min(ANGLES), 25.3, "usual for thin wire: up to 25 %", fontsize=11, color=SOFT)
    ax.set(xlim=(min(ANGLES) - 0.4, max(ANGLES) + 0.8), ylim=(22, 48))
    ax.set_xticks(ANGLES, [f"{a:g}°" for a in ANGLES])
    ax.legend(frameon=False, fontsize=10.5, ncols=2, loc="upper left")
    style(ax, "Die half-angle", f"Largest reduction at a load of {100 * SAFE:g} % [%]")
    fig.tight_layout()
    fig.savefig(RESULTS / "limit_chart.png")
    plt.close(fig)


def tested():
    """Every die of the two searches with the friction of the study that keeps the load limit: [(R, U), ...]."""
    even = folder("even_wire")
    logs = [WORK / "lsopt/history.csv", even / "lsopt/history.csv", *even.glob("lsopt_learn/try*/history.csv")]
    dies = {r["name"]: r for f in logs for r in lsopt_link.history(f.parent)}
    return [(r["R"], r["uniformity"]) for r in dies.values() if r["status"] == "drawn" and r["ratio"] <= SAFE]


def even_chart(rows):
    """even_chart.png: what an even strain costs. False if the variant with the second condition is not finished."""
    if not any(r["folder"] == "even_wire" for r in rows):
        return False
    plt, fig, ax = new_plot(9, 5)
    limit = json.loads((folder("even_wire") / "lsopt/finished.json").read_text())["even"]
    ax.axhspan(0.05, limit, color="#1a7f37", alpha=0.10, lw=0)
    ax.axhline(limit, color="#1a7f37", lw=1.3, ls="--")
    ax.text(25.2, limit - 0.003, f"second condition: U ≤ {limit:g}", fontsize=11, color=INK, va="top")
    ax.plot(*zip(*tested()), "o", ms=6, color="#9aa3ad", mec="white", mew=0.8, label="tested dies, coarse mesh")
    q = [r for r in rows if r["folder"] in ("", "even_wire")]
    ax.plot([r["reduction [%]"] for r in q], [r["uniformity U [-]"] for r in q], "o", ms=11, color=LINES[""],
            mec="white", mew=1.5, zorder=4, label="final dies, fine mesh")
    for r in q:
        ax.annotate(f"{r['smallest safe diameter [mm]']:.2f} mm, {r['half-angle [deg]']:g}°",
                    (r["reduction [%]"], r["uniformity U [-]"]), (10, 0), textcoords="offset points", va="center",
                    fontsize=11, color=INK, fontweight="bold")
    ax.set(xlim=(25, 40), ylim=(0.05, 0.20))
    ax.legend(frameon=False, fontsize=10.5, loc="upper right")
    style(ax, "Area reduction in one pass [%]", "Uniformity U of the strain [-]     0 = uniform")
    fig.tight_layout()
    fig.savefig(RESULTS / "even_chart.png")
    plt.close(fig)
    return True


def text():
    """The first section of the overview report, with its chart and table; empty before a variant is finished."""
    if not (WORK / "variants").exists() or not (rows := table()):
        return ""
    with open(RESULTS / "summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, [k for k in rows[0] if k != "folder"], extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows({k: plain(v) for k, v in r.items()} for r in rows)
    chart(rows)
    even = "" if not even_chart(rows) else (
        "<h3>What an even strain costs</h3><img src='even_chart.png' alt='uniformity over reduction'>"
        f"<p class='sub'>Friction {MU:g}, only dies with a load up to {100 * SAFE:g} %.</p>")
    body = "".join(
        f"<tr><td>{r['case']}</td><td>{r['friction [-]']:g}</td><td>{r['half-angle [deg]']:g}°</td>"
        f"<td>{r['entry radius [mm]']:g} / {r['exit radius [mm]']:g}</td>"
        f"<td><b>{r['smallest safe diameter [mm]']:.2f}</b></td><td><b>{r['reduction [%]']:.1f}</b></td>"
        f"<td>{r['force [N]']:.0f}</td><td>{r['load [%]']:.1f}</td>"
        f"<td>{r['load with the real wire diameter [%]']:.1f}</td><td>{r['uniformity U [-]']:.3f}</td>"
        f"<td>{r['highest pressure [MPa]']:.0f}</td><td>{r['largest damage D [-]']:.2f}</td></tr>" for r in rows)
    first = next((r for r in rows if not r["folder"]), None)
    said = (f"<p>With a friction of {first['friction [-]']:g}, one die can draw the wire from {D0:g} to "
            f"<b>{first['smallest safe diameter [mm]']:.2f} mm = {first['reduction [%]']:.1f} %</b> "
            f"(half-angle {first['half-angle [deg]']:g}°).</p>") if first else ""
    over = [r for r in rows if r["load with the real wire diameter [%]"] > 100 * SAFE]
    note = "".join(f" The die of {r['smallest safe diameter [mm]']:.2f} mm ({r['case']}) is just above the limit with "
                   "the real diameter: its safe size is 0.01 mm larger or more." for r in over)
    return f"""<h2>Answer: the largest safe reduction in one pass</h2>{said}
<img src='limit_chart.png' alt='largest safe reduction over the die angle for two frictions'>
<table><tr><th>case</th><th>friction</th><th>angle</th><th>radii in / out [mm]</th><th>smallest safe d1 [mm]</th>
<th>R [%]</th><th>force [N]</th><th>load [%]</th><th>load, real wire diameter [%]</th><th>U</th>
<th>max pressure [MPa]</th><th>max damage</th></tr>{body}</table>
<p class='sub'>Fine mesh. Every die passes and the next smaller one (0.01 mm) fails. The drawn wire is not exactly as
thick as the die, therefore the second load.{note}</p>{even}"""
