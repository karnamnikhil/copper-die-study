"""
exit_search.py - the smallest safe exit diameter in one pass, and the die angle and fillet radius that give it.

    load = drawing force / strength of the drawn wire        fillet = radius between the cone and the bearing
    a die PASSES when the wire does not break or crack and the load stays within the limit (inputs.ini, [limits] safe)

    stage 1   sharp corner, every angle: a die that passes sends the search to a smaller diameter, a die that fails to a
              larger one, until a passing and a failing die are one step (0.01 mm) apart. The next try is read from the
              loads of the finished dies, so 2 or 3 tries are enough
    stage 2   every angle with every fillet at ONE diameter (the largest of stage 1): force, load, contact pressure
    stage 3   LS-OPT learns from all these dies, predicts the smallest diameter of every combination and tests its
              best one (lsopt_link.learn). Then the best fillet of every angle and every combination with the smallest
              diameter of all are searched like in stage 1
    result    the smallest diameter. Diameters closer than 0.02 mm count as equal: then the lower contact pressure at
              the corner wins. The winner and the smallest diameter are always tested, not only predicted

The search keeps no notes: it looks at the finished runs, so after a stop it continues by itself. A die whose fillet
does not fit on the cone is "not makeable", never a failed wire. A crash of LS-DYNA stops the search, it is never a
result.
Output: results/exit.png, results/exit.csv and a section in results/report.html.

final_die() uses the same search for the best die of the LS-OPT loop: its angle and radii stay, the exact diameter is
settled with the fine mesh.
"""
import csv
import math

import common
from common import (ANGLES, D0, EQUAL, FILLETS, RESULTS, SAFE, STEP_EXIT, case_from_d1, hand, hand_limit, not_makeable,
                    snap)
from optimisation import lsopt_link
from steps.step5_results import COLOUR, INK, all_results, new_plot, style

MESH = "fine"


def passes(r):
    """True if the wire is drawn and its load stays within the limit."""
    return r["status"] == "drawn" and r["ratio"] <= SAFE


def finished(res, alpha, r2, r1=0.0):
    """{exit diameter in steps: result} of the finished dies of one shape: angle, exit and entry radius (on the 0.01 mm
    grid, fine mesh)."""
    out = {}
    for r in res:
        k = round(r["d1"] / STEP_EXIT)
        same_shape = (r["alpha"], r["r_out"], r["r_in"], r["mesh"]) == (alpha, r2, r1, MESH)
        if same_shape and abs(r["d1"] - k * STEP_EXIT) < 2e-4:
            out[k] = r
    return out


def bracket(q):
    """(smallest passing diameter, largest failing one below it), in steps; None = not known yet."""
    ok = min((k for k, r in q.items() if passes(r)), default=None)
    return ok, max((k for k, r in q.items() if not passes(r) and (ok is None or k < ok)), default=None)


def next_exit(alpha, q):
    """The next exit diameter to try for this combination, None when its smallest safe one is known."""
    ok, bad = bracket(q)
    if ok and bad and ok - bad == 1:
        return None
    near = sorted((abs(r["ratio"] - SAFE), k, r["ratio"]) for k, r in q.items() if r["ratio"])[:2]
    if len(near) == 2 and near[0][2] != near[1][2]:             # a line through the two loads closest to the limit
        (_, a, La), (_, b, Lb) = near
        x = a + (SAFE - La) * (b - a) / (Lb - La)
    else:                                                       # the hand check, scaled to the one finished die
        f = near[0][2] / hand(case_from_d1(near[0][1] * STEP_EXIT, alpha))["ratio"] if near else 0.87
        x = D0 * math.sqrt(1 - hand_limit(alpha, SAFE / f) / 100) / STEP_EXIT
    k = math.ceil(x - 1e-6)
    if k in q:
        k += -1 if passes(q[k]) else 1
    lo, hi = bad or round(0.3 * D0 / STEP_EXIT), ok or round(D0 / STEP_EXIT)
    return min(max(k, lo + 1), hi - 1) * STEP_EXIT


def settle(run, alpha, r2, r1=0.0, first=None):
    """Test diameters of one shape until one die passes and the next smaller one (0.01 mm) fails. first = where to start
    [mm]. Returns the results of these two dies."""
    q = finished(all_results(), alpha, r2, r1)
    d = next_exit(alpha, q) if q or not first else first
    while d:
        run(case_from_d1(round(d, 4), alpha, r_in=r1, r_out=r2, mesh=MESH))
        q = finished(all_results(), alpha, r2, r1)
        d = next_exit(alpha, q)
    ok, bad = bracket(q)
    return q[ok], q[bad]


def order_shape(b):
    """Angle, exit and entry radius of die b as they would be ordered: the radii in steps of 0.1 mm."""
    return b["alpha"], round(b["r_out"], 1), round(b["r_in"], 1)


def final_die(b, run, log=print):
    """The best die b of the LS-OPT loop as a die that can be ordered: fine mesh, exit diameter in steps of 0.01 mm."""
    log(f"FINAL DIE: the best die of LS-OPT with the {MESH} mesh, exit diameter in steps of {STEP_EXIT:g} mm")
    ok, bad = settle(run, *order_shape(b), D0 * math.sqrt(1 - snap(b["R"]) / 100))
    log(f"FINAL DIE: {D0:g} -> {ok['d1']:.2f} mm ({ok['R']:.1f} % reduction), {ok['alpha']:g} deg, radii "
        f"{ok['r_in']:g} / {ok['r_out']:g} mm: load {100 * ok['ratio']:.1f} %, passes. {bad['d1']:.2f} mm fails ("
        + (f"load {100 * bad['ratio']:.1f} %)" if bad["ratio"] else f"{bad['status']})"))
    if common.EVEN:                                             # a larger diameter would be less even: no search needed
        log(f"FINAL DIE: uniformity U = {ok['uniformity']:.3f}, limit {common.EVEN:g}: "
            + ("passes" if ok["uniformity"] <= common.EVEN else "too uneven"))


def final(b):
    """(passing die, next smaller failing die) of the shape of b, if final_die has found them, else None."""
    q = finished(all_results(), *order_shape(b))
    ok, bad = bracket(q)
    return (q[ok], q[bad]) if ok and bad and ok - bad == 1 else None


def common_diameter(res):
    """The one diameter of stage 2: the largest of the smallest safe diameters of the sharp dies [mm]."""
    ok = [bracket(finished(res, a, 0.0))[0] for a in ANGLES]
    return max(ok) * STEP_EXIT if all(ok) else None


def search(run, log=print):
    """The whole search. run(case) makes and tests one die (chain.run_case)."""
    def test(c):
        """Make and test one die, then draw the search again."""
        run(c)
        if not common.SIM:
            plot()                                              # the picture follows live

    log(f"STAGE 1: smallest exit diameter with load <= {100 * SAFE:g} %, sharp corner")
    for a in sorted(ANGLES, key=lambda a: abs(a - sorted(ANGLES)[len(ANGLES) // 2])):
        log(f"SMALLEST SAFE {a:g} deg, sharp corner: {settle(test, a, 0.0)[0]['d1']:.2f} mm")
    d = common_diameter(all_results())
    log(f"STAGE 2: {len(ANGLES)} angles x {len(FILLETS)} fillets at {d:.2f} mm")
    for a in ANGLES:
        for r2 in FILLETS:
            c = case_from_d1(round(d, 4), a, r_out=r2, mesh=MESH)
            if why := not_makeable(c):
                log(f"{c.name}: not makeable, {why}")
            else:
                test(c)
    plot()
    log("STAGE 3: LS-OPT learns from the finished dies")
    lsopt_link.learn(log, MESH)
    for angles in (*((a,) for a in ANGLES), ANGLES):            # the best of every angle, then the best of all:
        while w := untested(table(), angles):                   # tested, not only predicted
            ok, _ = settle(test, w["alpha"], w["r_out"])
            log(f"SMALLEST SAFE {w['alpha']:g} deg, {corner_text(w['r_out'])}: {ok['d1']:.2f} mm")
    plot()
    write_table()
    log("BEST DIE: " + sentence(winner(table())))


# ------------------------------------------------------------------------------------------------- the result
def table():
    """One row per combination of angle and fillet; [] before stage 1 is finished."""
    res, learned = all_results(), lsopt_link.learned_table()
    d = common_diameter(res)
    if not d:
        return []
    rows = []
    for a in ANGLES:
        for r2 in FILLETS:
            q = finished(res, a, r2)
            ok, bad = bracket(q)
            r = q.get(round(d / STEP_EXIT))
            tested = bool(ok and bad and ok - bad == 1)
            guess = learned["limits"].get((a, r2)) if learned else None
            size = ok * STEP_EXIT if tested else math.ceil(guess / STEP_EXIT - 1e-6) * STEP_EXIT if guess else None
            how = "tested" if tested else "LS-OPT" if guess else "open"
            if not tested and not_makeable(case_from_d1(round(d, 4), a, r_out=r2)):
                size, how = None, "not makeable"
            rows.append({"alpha": a, "r_out": r2, "exit": size, "how": how,
                         "R": 100 * (1 - (size / D0) ** 2) if size else None, "at": d,
                         "force": r and r["steady_force"], "load": r and r["ratio"], "entry": r and r["pressure_entry"],
                         "corner": r and r["pressure_corner"], "runs": len(q)})
    return rows


def winner(rows, angles=ANGLES):
    """Smallest exit diameter; those closer than EQUAL to it count as equal: the lower pressure at the corner wins."""
    q = [r for r in rows if r["exit"] and r["corner"] and r["alpha"] in angles]
    if not q:
        return None
    least = min(r["exit"] for r in q)
    return min((r for r in q if r["exit"] - least < EQUAL - 1e-6), key=lambda r: r["corner"])


def untested(rows, angles):
    """The next combination to test: the winner of these angles; with all angles also every one with the smallest
    diameter, because the winner is measured against it. None if they are all tested."""
    least = min((r["exit"] for r in rows if r["exit"]), default=None)
    q = [r for r in rows if r["exit"] and r["exit"] == least] if angles == ANGLES else []
    return next((r for r in (*q, winner(rows, angles)) if r and r["how"] != "tested"), None)


def corner_text(r2):
    """The exit radius in words."""
    return f"exit radius {r2:g} mm" if r2 else "sharp corner"


def sentence(w):
    """One combination of the table in one sentence."""
    return (f"{w['exit']:.2f} mm ({w['R']:.1f} % reduction), {w['alpha']:g} deg, {corner_text(w['r_out'])}, "
            f"{w['how']}; at {w['at']:.2f} mm: force {w['force']:.0f} N, load {100 * w['load']:.1f} %, "
            f"pressure at the corner {w['corner']:.0f} MPa")


def write_table():
    """results/exit.csv."""
    rows = table()
    if rows:
        with open(RESULTS / "exit.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows({k: round(v, 4) if isinstance(v, float) else v for k, v in r.items()} for r in rows)


def text():
    """The section of the overview report; empty as long as no smallest safe exit diameter is known."""
    rows = table()
    if not any(r["exit"] for r in rows) or not (RESULTS / "exit.png").exists():
        return ""
    w, learned, at = winner(rows), lsopt_link.learned_table(), rows[0]["at"]

    def n(v, digits=0):
        """A number as text, a dash if there is none."""
        return f"{v:.{digits}f}" if v else "–"
    body = "".join(
        f"<tr{' style=font-weight:bold' if r is w else ''}><td>{r['alpha']:g}°</td><td>{r['r_out']:g}</td>"
        f"<td>{n(r['exit'], 2)}</td><td>{n(r['R'], 1)}</td><td>{r['how']}</td><td>{n(r['force'])}</td>"
        f"<td>{n(100 * r['load'], 1) if r['load'] else '–'}</td><td>{n(r['entry'])}</td><td>{n(r['corner'])}</td>"
        f"<td>{r['runs']}</td></tr>" for r in rows)
    said = f"<p>Best die: <b>{html_text(sentence(w))}</b>.</p>" if w and w["how"] == "tested" else ""
    ls = (f"<p>LS-OPT learned from {learned['dies']} finished dies. The typical error of its load is "
          f"{learned['error']:.1f} %.</p>") if learned and learned["error"] is not None else ""
    return f"""<h2>Cross-check: smallest safe exit diameter</h2>
<p>Safe = the wire does not break and drawing force / wire strength is at most {100 * SAFE:g} %.</p>{said}
<img src='exit.png' alt='smallest safe exit diameter'>
<table><tr><th>angle</th><th>exit radius [mm]</th><th>smallest safe exit [mm]</th><th>R [%]</th><th>from</th>
<th>force [N]</th><th>load [%]</th><th>pressure, first contact [MPa]</th><th>pressure, corner [MPa]</th>
<th>runs</th></tr>
{body}</table><p class='sub'>Force, load and pressures at {at:.2f} mm for all combinations. "tested": this die passes
and the next smaller one (0.01 mm) fails; "LS-OPT": read from its response surface. Exit diameters closer than
{EQUAL:g} mm count as equal: then the lower pressure at the corner wins.</p>{ls}"""


def html_text(s):
    """The signs of a log text as they are printed."""
    return s.replace("<=", "≤").replace(" deg", "°")


def plot():
    """exit.png: the search; what LS-OPT learned; load and pressure of all combinations at one diameter."""
    rows, res = table(), all_results()
    if not any(finished(res, a, 0.0) for a in ANGLES):
        return
    w = winner(rows)
    plt, fig, ax = new_plot(12, 7.4)
    fig.delaxes(ax)
    plot_search(fig.add_axes((0.085, 0.555, 0.40, 0.39)), res, rows)
    plot_learned(fig.add_axes((0.565, 0.555, 0.40, 0.39)), res, w)
    for x, key, scale, unit, title in ((0.085, "load", 100, "{:.1f}", "Load [%]"),
                                       (0.565, "corner", 1, "{:.0f}", "Contact pressure at the corner [MPa]")):
        plot_grid(fig.add_axes((x, 0.09, 0.40, 0.32)), rows, w, key, scale, unit, title)
    fig.savefig(RESULTS / "exit.png")
    plt.close(fig)


def plot_search(ax, res, rows):
    """Every tested diameter of every angle: passes or fails."""
    lines = []
    for a in ANGLES:                                            # every angle: sharp corner, then its best fillet
        lines.append((f"{a:g}°, sharp", finished(res, a, 0.0)))
        if (b := winner(rows, (a,))) and b["r_out"]:
            lines.append((f"{a:g}°, {b['r_out']:g} mm", finished(res, a, b["r_out"])))
    shown = [k * STEP_EXIT for _, t in lines for k, r in t.items() if r["ratio"]] or [D0]
    lo, hi = min(shown) - 0.02, max(shown) + 0.02
    for y, (_, t) in enumerate(reversed(lines)):
        ax.axhline(y, color="#d5dbe2", lw=2, zorder=1)
        for k, r in t.items():
            if lo < k * STEP_EXIT < hi and r["ratio"]:
                good = passes(r)
                ax.plot(k * STEP_EXIT, y, "o" if good else "X", ms=8.5, color="#0a8f20" if good else "#dc3c3d",
                        mec="white", mew=1.2, zorder=3)
                ax.text(k * STEP_EXIT, y + 0.31, f"{100 * r['ratio']:.1f}", ha="center", fontsize=7.5, color=INK)
        ok, bad = bracket(t)
        if ok and bad and ok - bad == 1:
            ax.plot(ok * STEP_EXIT, y, "o", ms=14, mec=INK, mew=1.4, color="none", zorder=4)
    ax.set_yticks(range(len(lines)), [n for n, _ in reversed(lines)])
    ax.set(xlim=(hi, lo), ylim=(-0.5, len(lines) - 0.3))
    style(ax, "exit diameter [mm]; numbers = load [%]", "", "The search: green passes, red fails, ring = smallest safe")
    ax.grid(axis="y", visible=False)


def plot_learned(ax, res, w):
    """The load on LS-OPT's surface (lines) and the tested dies (points)."""
    learned = lsopt_link.learned_table()
    s = lsopt_link.surface(lsopt_link.LEARN / learned["folder"]) if learned else None
    show = [(a, 0.0) for a in ANGLES] + ([(w["alpha"], w["r_out"])] if w and w["r_out"] else [])
    for a, r2 in show:
        style_of = dict(color=COLOUR.get(a, INK), ls="--" if r2 else "-")
        if s:
            R = s.axes["R"]
            ax.plot(D0 * (1 - R / 100) ** 0.5, 100 * s("load", R=R, alpha=a, r_out=r2), lw=1.8, **style_of)
        t = [(k * STEP_EXIT, 100 * r["ratio"]) for k, r in finished(res, a, r2).items() if r["ratio"]]
        ax.plot([x for x, _ in t], [y for _, y in t], "s" if r2 else "o", ms=7, color=COLOUR.get(a, INK), mec="white",
                mew=1, label=f"{a:g}°, {r2:g} mm" if r2 else f"{a:g}°, sharp")
    ax.axhline(100 * SAFE, color=INK, lw=1.2, ls=":")
    ax.invert_xaxis()
    ax.legend(frameon=False, fontsize=8.5, loc="upper left")
    style(ax, "exit diameter [mm]", "load [%]", "What LS-OPT learned (lines) and the tested dies" if s else
          "The tested dies")


def plot_grid(ax, rows, w, key, scale, unit, title):
    """One number for every angle and fillet, dark = high; the frame marks the best die."""
    grid = [[next((r[key] * scale for r in rows if (r["alpha"], r["r_out"]) == (a, r2) and r[key]), float("nan"))
             for r2 in FILLETS] for a in ANGLES]
    flat = sorted(v for row in grid for v in row if not math.isnan(v)) or [0, 1]
    span = flat[-1] - flat[0] + 1e-9
    ax.imshow(grid, cmap="Blues", aspect="auto", vmin=flat[0] - span, vmax=flat[-1] + 1.6 * span)
    for y, row in enumerate(grid):
        for x, v in enumerate(row):
            best = bool(w) and (ANGLES[y], FILLETS[x]) == (w["alpha"], w["r_out"])
            ax.text(x, y, "–" if math.isnan(v) else unit.format(v), ha="center", va="center", fontsize=11, color=INK,
                    fontweight="bold" if best else "normal")
            if best:
                ax.plot([x - .47, x + .47, x + .47, x - .47, x - .47], [y - .45, y - .45, y + .45, y + .45, y - .45],
                        color=INK, lw=1.8, clip_on=False)
    ax.set_xticks(range(len(FILLETS)), [f"{r2:g} mm" if r2 else "sharp" for r2 in FILLETS])
    ax.set_yticks(range(len(ANGLES)), [f"{a:g}°" for a in ANGLES])
    style(ax, "Exit radius [mm]", "", title + (f" at {rows[0]['at']:.2f} mm" if rows else ""))
    ax.grid(visible=False)
