"""
lsopt_plots.py - what the LS-OPT loop found: three pictures, one question each, and the sentences that belong to them.

    tried     What did it try?                  results/lsopt_tried.png     every tested die, round by round
    learned   What did it learn?                results/lsopt_learned.png   load against reduction, for every angle
    shape     What does the die shape change?   results/lsopt_shape.png     influence of the angle and of both radii
    answer    Best die so far                   in words: the best die, predicted and simulated, the final die

The curves and the influences are LS-OPT's own numbers: its surface after the last round (lsopt_link.Surface). The
window and the overview report show the same pictures and sentences.
"""
import math

import numpy as np

from common import ANGLES, D0, LSOPT, RESULTS
from optimisation import exit_search
from optimisation.lsopt_link import FOLDER, best, fits, history, learned, limit_of, ranges, surface
from steps.step5_results import BAD, COLOUR, GOOD, INK, SOFT, new_plot, style

QUESTION = {"tried": "What did it try?", "learned": "What did it learn?",
            "shape": "What does the die shape change?", "answer": "Best die so far"}
INPUT = {"alpha": ("die angle", "°"), "r_in": ("entry radius", " mm"), "r_out": ("exit radius", " mm")}
MEASURE = {         # name, title, factor, decimals, a smaller change than this is no real influence
    "load": ("load", "Load [% points]", 100, 1, 0.5),
    "uniformity": ("uniformity", "Uniformity U [-]", 1, 3, 0.005),
    "pressure": ("contact pressure", "Contact pressure [MPa]", 1, 0, 25)}


def influence(s, b):
    """{(measure, input): (largest change over the range of this input, its best value)}, all other inputs as in die b.
    Best = lowest load, lowest pressure, U closest to 0."""
    out = {}
    for what, (_, _, factor, _, _) in MEASURE.items():
        for n in s.names[1:]:
            v = factor * s(what, **{**{k: b[k] for k in s.names}, n: s.axes[n]})
            out[what, n] = float(v.max() - v.min()), float(s.axes[n][int(np.argmin(np.abs(v)))])
    return out


def shape_of(b):
    """Angle and radii of a die, without its reduction."""
    return {n: b[n] for n in ("alpha", "r_in", "r_out")}


# ------------------------------------------------------------------------------------------------- in words
def sentences(folder=FOLDER):
    """One short text for every question; {} before the first die."""
    rows, limit, area = history(folder), limit_of(folder), ranges(folder)
    if not rows:
        return {}
    b, s, n = best(rows, limit), surface(folder), max(r["round"] for r in rows)
    out = {"tried": f"{len(rows)} dies, {sum(fits(r, limit) for r in rows)} pass."}
    if len(area) > 1:
        (a0, a1), (z0, z1) = area[min(area)], area[max(area)]
        out["tried"] += f" The search closed in from {a0:.0f} - {a1:.0f} % to {z0:.0f} - {z1:.0f} %."
    elif n == 1:
        out["tried"] += " The first round is spread over the whole range."
    if b and s:
        top = {a: R for a in ANGLES if (R := s.largest(limit, **{**shape_of(b), "alpha": a}))}
        if top:
            out["learned"] = (f"The load reaches {100 * limit:g} % at " + ", ".join(
                f"{R:.1f} % ({a:g}°)" for a, R in top.items()) + f": {max(top, key=top.get):g}° allows the most.")
        said = influence(s, b)
        most = {w: max((said[w, n][0], n) for n in s.names[1:]) for w in MEASURE}
        out["shape"] = "Most important for the " + "; for the ".join(
            f"{MEASURE[w][0]}: {INPUT[n][0]} (best {said[w, n][1]:g}{INPUT[n][1]})" if d >= MEASURE[w][4] else
            f"{MEASURE[w][0]}: nothing" for w, (d, n) in most.items()) + "."
    return out


def answer(folder=FOLDER):
    """(title, headline, [(name, value), ...], name of its run) of the best die; None before a die passes. It is "the
    best die" only after its check with the fine mesh."""
    from optimisation import summary
    rows = history(folder)
    b = best(rows, limit_of(folder)) if rows else None
    if not b:
        return None
    done, steps = exit_search.final(b), learned(folder)
    r = done[0] if done else b
    d1 = done[0]["d1"] if done else D0 * math.sqrt(1 - b["R"] / 100)
    out = [("shape", f"{r['alpha']:g}°, entry radius {r['r_in']:g} mm{'' if r['r_in'] else ' (sharp)'}, exit radius "
            f"{r['r_out']:g} mm"),
           ("force, load", f"{(r['steady_force'] if done else r['force']):.0f} N, {100 * r['ratio']:.1f} % of the "
            "strength of the drawn wire"),
           ("strain, pressure", f"U {r['uniformity']:+.3f}, highest pressure "
            f"{(r['pressure_max'] if done else r['pressure']):.0f} MPa")]
    if steps:
        p, t = steps[-1]["predicted"], steps[-1]["tested"]
        out.append(("last prediction", f"load {100 * p['ratio']:.1f} %, simulated {100 * t['ratio']:.1f} %"))
    out.append(("fine mesh", f"{done[0]['d1']:.2f} mm passes, {done[1]['d1']:.2f} mm fails" + (
        f" ({100 * done[1]['ratio']:.1f} %)" if done[1]["ratio"] else "") if done else
        "not checked yet, it follows after the loop"))
    top = next(iter(summary.finals("")), None) if folder == FOLDER else None
    if done and top and top[0]["R"] > r["R"]:                   # found by a separate search, not by the loop
        out = [v for v in out if v[0] != "last prediction"]     # the card of the window has room for five lines
        out.append(("larger, found later", f"{top[0]['d1']:.2f} mm = {top[0]['R']:.1f} % at {top[0]['alpha']:g}°, load "
                    f"{100 * top[0]['ratio']:.1f} %"))
    return ("The best die" if done else QUESTION["answer"], f"{D0:g} → {d1:.2f} mm  =  {r['R']:.1f} % in one pass", out,
            r["name"])


# ------------------------------------------------------------------------------------------------- the pictures
def draw(folder=FOLDER, to=RESULTS):
    """Every picture that is possible so far: the second and third need a finished round."""
    rows, limit = history(folder), limit_of(folder)
    if not rows:
        return
    b, s = best(rows, limit), surface(folder)
    draw_tried(rows, b, limit, ranges(folder), to / "lsopt_tried.png")
    if b and s:
        draw_learned(rows, b, limit, s, to / "lsopt_learned.png")
        draw_shape(influence(s, b), s.names[1:], to / "lsopt_shape.png")


def save(plt, fig, path):
    """Write the picture and close it."""
    fig.savefig(path)
    plt.close(fig)


def key(ax, columns):
    """The legend above the plot."""
    wide = columns < 4                                          # four angles need shorter lines to fit into the picture
    ax.legend(loc="lower left", bbox_to_anchor=(-0.01, 0.99), ncol=columns, frameon=False, fontsize=11, borderpad=0,
              handletextpad=0.4, handlelength=2 if wide else 1.1, columnspacing=1.6 if wide else 1.1)


def draw_tried(rows, b, limit, area, path):
    """Every tested die, round by round, and the range LS-OPT searched."""
    plt, fig, ax = new_plot(7.0, 2.9)
    last = int(LSOPT["rounds"][0]) + 1
    ax.set_position((0.095, 0.12, 0.895, 0.76))
    for n, (lo, hi) in area.items():
        ax.fill_between((n - 0.42, n + 0.42), lo, hi, color="#dceafc", lw=0, zorder=0,
                        label="searched range" if n == min(area) else None)
    k = {}
    for r in rows:
        n, good = r["round"], fits(r, limit)
        k[n] = k.get(n, 0) + 1
        x = n + (0.64 * ((k[n] - 1) / (LSOPT["dies"][0] - 1) - 0.5) if n < last else 0)
        ax.plot(x, r["R"], "o" if good else "X", ms=9, color=GOOD if good else BAD, mec="white", mew=0.8, zorder=3)
        if r is b:
            ax.plot(x, r["R"], "o", ms=17, mec=INK, mew=1.6, color="none", zorder=4)
            ax.annotate(f"best: {r['R']:.2f} %", (x, r["R"]), (0, -14 if n == last else 14), textcoords="offset points",
                        ha="center", va="top" if n == last else "bottom", fontsize=12, fontweight="bold", color=INK,
                        bbox=dict(facecolor="white", alpha=0.75, edgecolor="none", pad=1), zorder=5)
    ax.plot([], [], "o", ms=9, color=GOOD, label="passes")
    ax.plot([], [], "X", ms=9, color=BAD, label="too hard")
    lo, hi = LSOPT["reduction"]
    ax.set(xlim=(0.5, last + 0.5), ylim=(lo - 0.12 * (hi - lo), hi + 0.06 * (hi - lo)))
    style(ax, "", "Reduction [%]")
    ax.set_xticks(range(1, last + 1), [*(f"round {n}" for n in range(1, last)), "last test"])
    ax.grid(axis="x", visible=False)
    key(ax, 3)
    save(plt, fig, path)


def draw_learned(rows, b, limit, s, path):
    """Load over reduction: the surface of LS-OPT (lines, radii of the best die) and the tested dies (points)."""
    plt, fig, ax = new_plot(7.0, 2.9)
    ax.set_position((0.095, 0.185, 0.88, 0.695))
    R, seen = s.axes["R"], []
    for a in ANGLES:
        col, at = COLOUR.get(a, SOFT), {**shape_of(b), "alpha": a}
        L, top = 100 * s("load", R=R, **at), s.largest(limit, **at)
        ax.plot(R, L, color=col, lw=2.4, label=f"{a:g}°: up to {top:.1f} %" if top else f"{a:g}°")
        ax.plot([r["R"] for r in rows if r["alpha"] == a], [100 * r["ratio"] for r in rows if r["alpha"] == a], "o",
                ms=6.5, color=col, mec="white", mew=0.8, zorder=3)
        if top:
            ax.plot(top, 100 * limit, "o", ms=11, mec=col, mew=2.2, color="white", zorder=4)
        seen += [L.min(), L.max()]
    lo, hi = min(seen) - 5, min(110, max(seen) + 5)
    ax.axhspan(lo, 100 * limit, color=GOOD, alpha=0.07, lw=0)
    ax.axhline(100 * limit, color=INK, lw=1.3, ls="--")
    ax.text(R[-1], 100 * limit, f"limit {100 * limit:g} % ", ha="right", va="bottom", fontsize=11, color=INK)
    ax.text(R[-1], lo, "safe ", ha="right", va="bottom", fontsize=11, color=GOOD)
    ax.set(xlim=(R[0], R[-1]), ylim=(lo, hi), xticks=np.arange(math.ceil(R[0] / 5) * 5, R[-1] + 0.1, 5))
    style(ax, "Reduction [%]", "Load [%]")
    key(ax, len(ANGLES))
    save(plt, fig, path)


def draw_shape(said, names, path):
    """How much angle and radii change load, uniformity and pressure."""
    plt, fig, ax = new_plot(7.0, 2.9)
    fig.delaxes(ax)
    for k, (what, (_, title, _, digits, least)) in enumerate(MEASURE.items()):
        ax = fig.add_axes((0.165 + 0.283 * k, 0.03, 0.262, 0.83))
        top = max(max(said[what, n][0] for n in names), least)
        for y, n in enumerate(reversed(names)):
            d, v = said[what, n]
            ax.barh(y, d, height=0.46, color="#257de0" if d >= least else "#c5ccd4")
            text = f"{d:.{digits}f}\nbest {v:g}{INPUT[n][1]}" if d >= least else "no real\ninfluence"
            ax.text(d + 0.03 * top, y, text, va="center", fontsize=11, color=INK, linespacing=1.15)
        ax.set(xlim=(0, 2.05 * top), ylim=(-0.5, len(names) - 0.4), xticks=[])        # room for the numbers
        ax.set_yticks(range(len(names)), [INPUT[n][0] for n in reversed(names)] if k == 0 else [])
        ax.tick_params(length=0, labelsize=12, colors=INK)
        ax.set_title(title, fontsize=12, loc="left", color=INK, fontweight="bold")
        ax.spines[["top", "right", "bottom"]].set_visible(False)
        ax.spines["left"].set_color("#b9c0c8")
    save(plt, fig, path)
