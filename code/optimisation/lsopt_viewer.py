"""
lsopt_viewer.py - LS-OPT's own plots of the loop, drawn and saved by the LS-OPT Viewer itself.

    view      question                         plot                                      group in LS-OPT
    Limit     how far can one pass go?         Surface and 2D Interpolator: load         Metamodel
    Answer    which die is the best?           History, Variables                        Optimization
    Price     what does the best die cost?     Surface: pressure, uniformity, damage     Metamodel
    Trust     does the surface fit?            Sensitivity, Accuracy                     Metamodel

save()     The Viewer is started once for every plot with a setup file (-l), an image format (-f) and a file name (-n).
           It saves the picture and closes itself. It works on a copy of the loop whose start values are the best die:
           so every plot shows this die, and the folder of the loop stays exactly as LS-OPT left it.
ring()     Marks the best die on a 3D surface: the only thing in these pictures that LS-OPT did not draw.
damage     It is no answer of the loop: LS-OPT lays a surface through the damage of the same dies in a project of its
           own (checkpoints/damage), without a new simulation.
view()     Opens one of these plots in the Viewer, on such a copy: the same plot with the same numbers.
texts()    What every plot says and what it cannot say, with the numbers of this loop.

By hand: open the project in LS-OPT, then Viewer > New plot.
"""
import re
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from checks import checkpoints
from common import ANGLES, RESULTS, RUNS, SAFE, hand_limit, load, program
from optimisation.lsopt_link import FOLDER, best, history, last_round, learned, limit_of, predicted, ranges, surface
from optimisation.lsopt_plots import INPUT, shape_of
from steps.step5_results import INK

ORIGINAL = RESULTS / "lsopt_original"
DAMAGE = checkpoints.TEST / "damage"
CUBE, HIGH, LOW = (1100, 860), (900, 720), (900, 560)   # window of the Viewer [px]: 3D surfaces; plots; a few bars
NAME = {"R": ("reduction", " %"), **INPUT}


def cube(x, y, z, **more):
    """Settings of a 3D surface: response z over the inputs x and y."""
    return {"selectedentity.x": f"variable.{x}", "selectedentity.y": f"variable.{y}",
            "selectedentity.z": f"response.{z}", "viewangle.x": 0.543, "viewangle.y": -0.816, "viewangle.z": 0.199,
            "showgridlines": 1, "alpha": 1, "range_mode": "autoall", "statistics": "mean", "dimensions": 3, **more}


PLOTS = {                                               # name of the picture: (plot of LS-OPT, window, settings)
    "load_surface": ("surface", CUBE, cube("R", "alpha", "load")),
    "load_limit": ("surface", CUBE, cube("R", "alpha", "load", showconstraints=1)),
    "load_interpolator": ("interpol", HIGH, {"transpose": 1, "showconstraints": 1, "showinterpolatedvalue": 1,
                                             "variable.R.selected": 1, "response.load.selected": 1}),
    "pressure_surface": ("surface", CUBE, cube("R", "r_in", "pressure")),
    "uniformity_surface": ("surface", CUBE, cube("R", "alpha", "uniformity")),
    "damage_surface": ("surface", CUBE, cube("R", "alpha", "damage", **{        # from the other side: it rises with
        "viewangle.x": -0.7, "viewangle.y": -0.65, "viewangle.z": 0.3})),       # both inputs
    "load_sensitivity": ("sensitivities", LOW, {"response.load.checked": 1, "sensitivity_type": "anova",
                                                "total_contribution": 1, "sort": 1}),
    "load_accuracy": ("accuracy", HIGH, {"selectedentity": "response.load", "showfeasible": 1, "showinfeasible": 1,
                                         "color_mode": "feasability"}),
    "history_R": ("opthist", HIGH, {"selectedentity": "variable.R|", "range_mode": "auto", "showoptimal": 1}),
    "best_die_variables": ("variable", LOW, {f"variable.{n}.selected": 1 for n in NAME})}

VIEWS = {       # the story: one question after the other, each with two cards {plot: its small name on the card}
    "Limit": ("How far can one pass go?", ({"load_surface": "load", "load_limit": "limit"}, {"load_interpolator": ""})),
    "Answer": ("Which die is the best, and has the answer settled?", ({"history_R": ""}, {"best_die_variables": ""})),
    "Price": ("What does the best die cost?", (
        {"pressure_surface": ""}, {"uniformity_surface": "strain", "damage_surface": "damage"})),
    "Trust": ("What moves the load, and does the surface fit?", ({"load_sensitivity": ""}, {"load_accuracy": ""}))}

# the setup file of the Viewer: the plot alone, without the panels beside it
SETUP = (
    '<lsou_viewer_state><viewer width="{w}" height="{h}" posx="0" posy="0"><auiperspective value="layout2|name=0plot;'
    'caption=PlotArea ;state=17404;dir=5;layer=0;row=0;pos=0;prop=100000;bestw=20;besth=20;minw=-1;minh=-1;'
    'maxw=-1;maxh=-1;floatx=-1;floaty=-1;floatw=-1;floath=-1|dock_size(5,0,0)=22|"/>'
    '<splitwindow orient="vertical" width="{w}" height="{h}"><plot type="{kind}" height="{h}" width="{w}">'
    '<panels></panels><variables>{values}</variables></plot></splitwindow></viewer></lsou_viewer_state>')


# ------------------------------------------------------------------------------------------------- the pictures
def start_at(project, die):
    """The text of an LS-OPT project with this die as its start value: the Viewer takes the inputs that are not on an
    axis from there. It ignores the start value of a list of values, so a list becomes a range."""
    def one(m):
        """One <variable>."""
        text, n = m.group(0), m.group(1)
        if v := [float(x) for x in re.findall(r"<dvalue>([^<]+)", text)]:
            return f'<variable name="x_{n}" value="{die[n]:g}" min="{min(v):g}" max="{max(v):g}"/>'
        return re.sub(r'value="[^"]*"', f'value="{die[n]:g}"', text, count=1)
    return re.sub(r'<variable name="x_(\w+)"(?:[^>]*/>|.*?</variable>)', one, project, flags=re.DOTALL)


def copy_at(folder, to, die):
    """A copy of an LS-OPT folder with this die as its start value (None: as it is). Returns its project file."""
    shutil.copytree(folder, to, ignore=shutil.ignore_patterns("die"))
    project = next(iter(sorted(to.glob("*.lsopt"))))
    if die:
        project.write_text(start_at(project.read_text(encoding="utf-8"), die), encoding="utf-8")
    return project


def view(folder, plot):
    """Open a plot (surface, accuracy, opthist, ...) in the Viewer with its panels, on a copy that starts at the best
    die. The copy is deleted when the Viewer is closed."""
    place = Path(tempfile.mkdtemp(prefix="die_look_"))
    try:
        project = copy_at(folder, place / folder.name, best(history(folder), limit_of(folder)))
    except OSError:                                             # LS-OPT is writing there: open the folder itself
        project = next(iter(sorted(folder.glob("*.lsopt"))))
    p = subprocess.Popen([str(program("lsopt") / "viewer.exe"), "-p", plot, project.name], cwd=project.parent)
    threading.Thread(target=lambda: (p.wait(), shutil.rmtree(place, ignore_errors=True))).start()


def box(picture, high_x=True):
    """The box of a 3D plot in its picture [px]: its corner at the lowest values, then the ways along x, y and z. LS-OPT
    draws it without perspective: three upright edges, black and equally long, the lowest one in front. high_x: seen
    from the side of the high x values. None if the box is not found."""
    dark, edges = np.asarray(picture).max(axis=2) < 60, []
    for x, column in enumerate(dark.T):
        y = np.flatnonzero(column)                              # its black pixels; a grid line may break an edge
        lines = [q for q in np.split(y, np.flatnonzero(np.diff(y) > 5) + 1) if len(q)]
        a, b = max(((q[0], q[-1] + 1) for q in lines), key=lambda q: q[1] - q[0], default=(0, 0))
        if b - a > 0.4 * len(dark) and not (edges and x - edges[-1][0] < 5):
            edges.append((x, int(a), int(b)))
    edges = [e for e in edges if abs((e[2] - e[1]) - (edges[0][2] - edges[0][1])) <= 3]     # without the colour bar
    if len(edges) < 3:
        return None
    left, front, right = (np.array(e)[[0, 2]] for e in (edges[0], max(edges, key=lambda e: e[2]), edges[-1]))
    corner, x, y = (left, front - left, right - front) if high_x else (front, right - front, left - front)
    return np.array([corner, x, y, (0, edges[0][1] - edges[0][2])], float)


def ring(file, values, die, s):
    """Mark this die on the picture of a 3D surface s with the settings values. False if the box was not found."""
    x, y, z = (values[f"selectedentity.{q}"].split(".")[1] for q in "xyz")
    picture = Image.open(file).convert("RGB")
    at = box(picture, values["viewangle.x"] > 0)
    if at is None or s is None:
        return False
    ends = [(s.axes[n][0], s.axes[n][-1]) for n in (x, y)]
    all_z = s(z, **{**die, **dict(zip((x, y), np.meshgrid(*(np.linspace(*e, 201) for e in ends))))})
    part = [(v - lo) / (hi - lo) for v, (lo, hi) in zip(
        (die[x], die[y], s(z, **die).item()), (*ends, (all_z.min(), all_z.max())))]
    (px, py), draw, r = at[0] + part @ at[1:], ImageDraw.Draw(picture), 15
    font, middle = ImageFont.truetype("segoeuib.ttf", 23), (px, py - r - 26)
    for q, colour, width in ((r + 3, "white", 11), (r, INK, 5)):
        draw.ellipse((px - q, py - q, px + q, py + q), outline=colour, width=width)
    a, b, c, d = draw.textbbox(middle, "best die", font, anchor="mm")
    draw.rounded_rectangle((a - 7, b - 6, c + 7, d + 6), 6, fill="white", outline=INK, width=2)
    draw.text(middle, "best die", INK, font, anchor="mm")
    picture.save(file)
    return True


def save(folder, plots, to=ORIGINAL, die=None, ending=""):
    """The Viewer saves these plots of an LS-OPT folder as <to>/<plot><ending>.png. Returns the number of pictures.
    die = the die they show (nothing: the best tested one of this folder)."""
    n, die = last_round(folder), die or best(history(folder), limit_of(folder))
    if not n or not die:
        return 0
    viewer, tmp, s = program("lsopt") / "viewer.exe", Path(tempfile.mkdtemp(prefix="die_viewer_")), surface(folder)
    quiet = subprocess.STARTUPINFO()
    quiet.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    quiet.wShowWindow = 4                                       # its window appears without taking the focus

    def one(name):
        """One start of the Viewer = one picture."""
        kind, (w, h), values = PLOTS[name]
        values = {"iteration": n + (kind == "variable"), **values}
        setup, picture = tmp / f"{name}.plot", tmp / f"{name}.png"
        setup.write_bytes(SETUP.format(kind=kind, w=w, h=h, values="".join(
            f'<variable name="{k}" value="{v}"/>' for k, v in values.items())).encode("utf-16-le"))
        try:
            subprocess.run([str(viewer), "-l", str(setup), "-f", "png", "-n", str(picture), project.name],
                           cwd=project.parent, startupinfo=quiet, timeout=90, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return False
        if not picture.exists() or picture.stat().st_size < 6000:           # an empty picture has 5 kB
            return False
        if kind == "surface":
            ring(picture, values, die, s)
        shutil.copy2(picture, to / f"{name}{ending}.png")
        return True
    try:
        project = copy_at(folder, tmp / "loop", die)
        to.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(4) as pool:
            return sum(pool.map(one, plots))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def pressure_picture(kind):
    """The picture of the pressure on this kind of surface (kriging, polynomial, rbf)."""
    return ORIGINAL / f"pressure_surface{'' if kind == 'kriging' else '_' + kind}.png"


def damage(name):
    """The highest damage in the wire of a finished die; 1 = the material breaks."""
    r = load(RUNS / name)[2]
    return r["damage_max"] if r["status"] == "drawn" else 1.0


def save_all(log=print, again=False):
    """All plots of the loop, its damage, and the pressure on the other kinds of surface (checkpoints.py): the missing
    ones, or again=True all of them. A missing picture never stops the study: the numbers do not need the Viewer."""
    def missing(plots, ending=""):
        """The plots that have to be drawn."""
        return [p for p in plots if again or not (ORIGINAL / f"{p}{ending}.png").exists()]

    def pictures(folder, plots, die, ending):
        """The plots of one folder; the surface of the damage is made first if it is not there yet."""
        if folder == DAMAGE and rows and last_round() and not last_round(DAMAGE):
            checkpoints.project(DAMAGE, "damage.lsopt", "The dies of the loop with the damage of the wire",
                                'type="kriging"', extra=("damage", damage))
            checkpoints.learn(DAMAGE, "damage.lsopt")
        return save(folder, plots, die=die, ending=ending) if plots else 0
    try:
        rows = history()
        todo = [(FOLDER, missing(p for p in PLOTS if p != "damage_surface"), None, ""),
                (DAMAGE, missing(["damage_surface"]), best(rows, limit_of()) if rows else None, "")] + [
            (checkpoints.TEST / k, missing(["pressure_surface"], f"_{k}"), die, f"_{k}")
            for k, die in checkpoints.best_dies().items() if k != "kriging"]
        with ThreadPoolExecutor(len(todo)) as pool:
            made = sum(pool.map(lambda q: pictures(*q), todo))
        if wanted := sum(len(plots) for _, plots, _, _ in todo):
            log(f"LS-OPT Viewer: {made} of {wanted} original plots saved in results/{ORIGINAL.name}" + (
                "" if made == wanted else ". Later: python chain.py results --pictures"))
    except (RuntimeError, OSError, KeyError, TypeError) as err:
        log(f"The original plots of LS-OPT were not saved: {err!r}")


# ------------------------------------------------------------------------------------------------- in words
def effects(what):
    """LS-OPT's sensitivity analysis (ANOVA) of one response: {input: (change of the response over the range of this
    input, half width of its 95 % interval)}."""
    lines = [ln.split() for ln in (FOLDER / "dies" / f"ANOVA.{last_round()}").read_text().splitlines()]
    i = next(k for k, q in enumerate(lines) if len(q) == 3 and q[0].isdigit() and q[1] == what)
    return {n: (float(v), float(half)) for n, v, half in lines[i + 1:i + 1 + int(lines[i][2])]}


def names(inputs, article="the "):
    """'the entry radius and the exit radius'."""
    return " and ".join(f"{article}{NAME[n][0]}" for n in inputs)


def damage_text(b, shape, new):
    """The entry of the damage in texts(): b = best die, shape = its angle and radii, new = the dies that test the
    surface. {} before this surface is there."""
    s = surface(DAMAGE)
    if s is None:                                               # it is made after the loop
        return {}
    try:
        place = "the core" if load(RUNS / b["name"])[2].get("damage_radius", 0) < 0.5 else "the skin"
        off = [abs(s("damage", **vars(r["die"])).item() - damage(r["die"].name)) for r in new]
    except (OSError, TypeError, AttributeError, KeyError):      # no surface yet, or a run was deleted
        return {}
    says = ", ".join(f"{s('damage', R=b['R'], **{**shape, 'alpha': a}).item():.2f} at {a:g}°"
                     for a in (min(ANGLES), max(ANGLES)))
    return {"damage_surface": (
        "Surface: damage over reduction and angle",
        f"What a steep die costs {place} of the wire: damage {says} at the best reduction. 1 = the material breaks.",
        "The fracture strain was measured in tension only: the values compare dies, they do not predict a crack." + (
            f" At new dies this surface is off by {sum(off) / len(off):.2f} on average." if off else ""))}


def texts():
    """{plot: (heading, what it says, its limitation)} with the numbers of the loop; {} before its first round."""
    rows, limit, s = history(), limit_of(), surface()
    b = best(rows, limit) if rows else None
    if not (b and s):
        return {}
    try:
        moves, press = effects("load"), effects("pressure")
    except (OSError, ValueError, StopIteration):
        return {}
    shape, (lo, hi) = shape_of(b), s.axes["R"][[0, -1]]
    strong, weak = ([n for n in sorted(moves, key=lambda n: -abs(moves[n][0]))
                     if (abs(moves[n][0]) > moves[n][1]) == yes] for yes in (True, False))
    proven = [n for n, (v, half) in press.items() if abs(v) > half]
    top = {a: R for a in ANGLES if (R := s.largest(limit, **{**shape, "alpha": a}))}
    rise = 100 * (s("load", R=hi, **shape) - s("load", R=lo, **shape)).item() / (hi - lo)
    r_in = s.axes.get("r_in", (b["r_in"],))
    p0, p1 = (s("pressure", R=b["R"], **{**shape, "r_in": v}).item() for v in (r_in[0], r_in[-1]))
    even = {a: s("uniformity", R=b["R"], **{**shape, "alpha": a}).item() for a in (min(ANGLES), max(ANGLES))}
    new, steps, area = [r for r in checkpoints.results() if r["simulated"]], learned(), ranges()
    off = 100 * max([abs(e) for e in checkpoints.errors(new, "kriging", "load")]
                    + [abs(q["predicted"]["ratio"] - q["tested"]["ratio"]) for q in steps], default=0)
    p_off = [abs(e) for e in checkpoints.errors(new, "kriging", "pressure")]
    a0, a1 = area[max(area)]
    ends = [n for n in s.names if b[n] in (s.axes[n][0], s.axes[n][-1])]
    border = ", ".join(f"{R:.1f} % ({a:g}°)" for a, R in top.items())
    waves = (f"The small waves are not physics. In the tests the load was off by up to {off:.1f} points, so the border "
             f"is exact to about {off / rise:.1f} % of reduction.")
    more = max(hand_limit(b["alpha"] + k, SAFE) for k in (1, 2, 3)) - hand_limit(b["alpha"], SAFE)
    return {
        "load_surface": (
            "Surface: load over reduction and angle",
            "Colour = load, from blue (low) to red (high), for the radii of the best die. It reaches the limit of "
            f"{100 * limit:g} % at {border}.", waves),
        "load_limit": (
            "The same surface with the limit",
            f"Where the limit is: green = load up to {100 * limit:g} %, red = too hard. The border lies at {border}.",
            waves),
        "load_interpolator": (
            "2D Interpolator: load over reduction",
            f"How the load rises for the shape of the best die: {rise:.1f} points for every 1 % more reduction. The "
            "cross is the best die, on the border between green and red.",
            f"Valid only for this shape: {b['alpha']:g}°, radii {b['r_in']:g} / {b['r_out']:g} mm."),
        "pressure_surface": (
            "Surface: pressure over reduction and entry radius",
            f"What a round entry costs: from {r_in[0]:g} to {r_in[-1]:g} mm entry radius the contact pressure rises "
            f"from {p0:.0f} to {p1:.0f} MPa.",
            "The waves along the reduction follow the scatter of single dies, not the physics." + (
                f" At new dies this surface is off by {sum(p_off) / len(p_off):.0f} MPa on average." if p_off else "")
            + (f" Proven effect: only {names(proven)}." if proven else "")),
        "uniformity_surface": (
            "Surface: uniformity over reduction and angle",
            "What a steep die costs: " + ", ".join(f"U = {u:.3f} at {a:g}°" for a, u in even.items())
            + " at the best reduction. U = 0: the same strain from the axis to the skin.",
            "Uniformity was evaluated, not optimised. The slope counts, not the waves."),
        **damage_text(b, shape, new),
        "load_sensitivity": (
            "Sensitivity: what moves the load",
            "Change of the load from the lowest to the highest value of an input (+ = more load): "
            + ", ".join(f"{NAME[n][0]} {moves[n][0]:+.2f}" for n in strong) + ".",
            "Red = 95 % interval." + (
                f" It contains 0 for {names(weak)}: no proven effect on the load." if weak else "")),
        "load_accuracy": (
            "Accuracy: predicted against simulated load",
            f"All {sum(r['round'] <= last_round() for r in rows)} dies lie on the line: the surface passes through "
            "every die it was made from.",
            "This alone proves nothing: a kriging surface always does that. The real test is a new die: see "
            "Checkpoints."),
        "history_R": (
            "History: the best reduction after every round",
            "Red = best die: " + ", ".join(f"{p['R']:.2f}" for _, p in sorted(predicted().items())) + " % after round "
            + ", ".join(str(k) for k in sorted(predicted())) + ". Blue = the searched range closes in on it.",
            f"Only {len(area)} rounds, and the last one still searched {a0:.0f} to {a1:.0f} %."),
        "best_die_variables": (
            "Variables: the best die in its range",
            "0 and 1 are the ends of the range. Best die: "
            + ", ".join(f"{NAME[n][0]} {b[n]:.4g}{NAME[n][1]}" for n in s.names) + ".",
            (f"At the end of the range: {names(ends)}. " if ends else "No input lies at the end of its range. ")
            + ("Larger angles were not simulated; the hand check expects "
               + (f"{more:.1f} % more reduction" if more >= 0.1 else "no more reduction") + " from them."
               if b["alpha"] == max(ANGLES) else ""))}
