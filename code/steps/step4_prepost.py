"""
STEP 4 - LS-PrePost makes the pictures, the plots and the animations of one run, in one start (about 20 s).

Input    the run folder with d3plot + rcforc, and the states / elements chosen by step5_results.analyse
Output   <run folder>/prepost/  strain.png, vonmises.png, axial.png, radial.png   fields at the analysis state
                                end.png          plastic strain at the last state (shows the break)
                                fillet.png       the corner before the bearing with its mesh (dies with an exit radius)
                                animation.gif, animation_stress.gif    the pull: plastic strain, von Mises stress
                                plot_force.png, plot_strain.png, plot_pressure.png, plot_vonmises.png  curves

The model is one half of the section. The animations show it as LS-PrePost has it on the screen, mirrored by LS-PrePost
itself. The pictures are for the reports: finish() mirrors them at the wire axis and gives them a white background and a
large colour scale; the colours are the ones of LS-PrePost.

The same can be done by hand:  fields: Post > FriComp (fringe number below)     states: Post > Anim
                               force:  Post > ASCII > rcforc > Y-force          curves: Post > History > Element
LS-PrePost shows its window while it draws, without taking the keyboard focus, and is closed at the end.
"""
import colorsys
import contextlib
import ctypes
import ctypes.wintypes as W
import math
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

from common import D0, ENTRY_LEN, ENTRY_RISE, RAMP, SPEED, TAG, kf, profile, program
from steps.step2_model import DIE_T

TOP = 100 * math.ceil(kf(1) / 100)                      # end of the stress scales: strength at strain 1, rounded up
FIELDS = {"strain": (7, 0, 1, "strain"), "vonmises": (9, 0, TOP, "MPa"), "axial": (2, -TOP, TOP, "MPa"),
          "radial": (1, -TOP, TOP, "MPa")}
# field: (LS-PrePost fringe number, colour scale from, to, its unit); the same scale for every run, so runs compare
LEVELS = 20                                             # colour steps of the pictures
WIN = (1400, 700)                                       # LS-PrePost graphics window of the pictures [px]
AXIS, HALF = 600, 467                                   # wire axis, about [px from the top]; height of the half picture
CLEAN = (295, 88, 1105, 628)                            # middle of a picture, without the texts of LS-PrePost
MARGIN = (0.6, 1.2)                                     # wire shown before and behind the die [mm]
GREY = (165, 172, 182)                                  # the rigid die
MOVIES = {"animation": "strain", "animation_stress": "vonmises"}         # animation: field
FRAMES = 24                                             # pictures of an animation
CLIP = (900, 620)                                       # LS-PrePost graphics window of the animations [px]
LEGEND = 130                                            # room for the colour scale of LS-PrePost, on the right [px]
CLOSE = 1.4                                             # width of the view of the exit radius [mm]


def camera(c, end, px, y, r):
    """LS-PrePost commands: px pixels per mm, the point (axial y, radius r) in the middle. zoom and pan are absolute
    settings, counted from the view after 'ac' on the die alone."""
    r_lo, r_hi = c.d1 / 2, D0 / 2 + ENTRY_RISE + DIE_T
    fit = 660 / math.hypot(r_hi - r_lo, end + ENTRY_LEN)         # pixels per mm after 'ac'
    return [f"zoom {fit / px:.5f}", f"pan {y - (end - ENTRY_LEN) / 2:.4f} {r - (r_lo + r_hi) / 2:.4f}"]


def view(c, end):
    """LS-PrePost commands: wire axis near the bottom, pull to the right, the die over the whole width."""
    px = WIN[0] / (MARGIN[0] + ENTRY_LEN + end + MARGIN[1])
    return [f"graphicswinsize {WIN[0]}x{WIN[1]}", "showtitle 0", "showtriad 0", "showminmax 0", "showlegend 0",
            f"range level {LEVELS};", "range pal update;",
            "mesh",                                              # switches the mesh lines off (on at every start)
            "top", "rx 180", "rz -90", "m 2", "ac", "+m 1",
            *camera(c, end, px, (end + MARGIN[1] - ENTRY_LEN - MARGIN[0]) / 2, (AXIS - (WIN[1] - 10) / 2) / px)]


def closer(c, end):
    """LS-PrePost commands, after view(): the mesh lines on, the corner before the bearing in the middle."""
    return ["mesh", *camera(c, end, WIN[0] / CLOSE, profile(c)[1]["Lc"], c.d1 / 2)]


def fringe(field):
    """LS-PrePost commands: colour the model by this field, from the lowest to the highest value of its scale."""
    num, lo, hi, _ = FIELDS[field]
    return [f"fringe {num}", "pfringe", f"range userdef {lo:g} {hi:g};"]


def own_look(c, end, pull):
    """LS-PrePost commands for the animations, after the pictures: the look of LS-PrePost on the screen (title, time,
    mesh lines, its colour scale) and the whole wire. The view is as wide as the wire at the end of the pull, which ends
    before the colour scale."""
    left = -ENTRY_LEN - MARGIN[0]
    px = (CLIP[0] - LEGEND) / (end + TAG + pull - left)                                  # pixels per mm
    fit = 0.887 * CLIP[1] / max(D0 + 2 * (ENTRY_RISE + DIE_T), end + ENTRY_LEN)          # the same after 'ac'
    return [f"graphicswinsize {CLIP[0]}x{CLIP[1]}", "showtitle 1", "showtriad 1", "showlegend 1",
            "range level 10;", "range pal update;",
            *([] if c.r_out else ["mesh"]),                      # with an exit radius the mesh lines are on already
            "reflect pl 2",                                      # the other half of the wire and of the die
            "m 2", "ac", "+m 1",
            f"zoom {fit / px:.5f}", f"pan {left + CLIP[0] / 2 / px - (end - ENTRY_LEN) / 2:.4f} 0"]


def in_mm(i, pull):
    """LS-PrePost commands: the x axis of plot i in mm of pull instead of seconds. pull = speed x (time - half the start
    ramp): exact after the ramp, that is after the first 0.25 mm. Only xmin and xmax move the axis to the new range."""
    return [f"xyplot {i} xscale {SPEED:g}", f"xyplot {i} xoffset {-SPEED * RAMP / 2:g}",
            f"xyplot {i} xmin 0", f"xyplot {i} xmax {pull:.4g}", f'xyplot {i} xtitle "pulled length [mm]"']


def png(path):
    """LS-PrePost command: save the graphics window as a picture."""
    return f'print png "{path}" LANDSCAPE nocompress gamma 1.000 opaque enlisted "OGL1x1"'


def windows(pid):
    """(handle, title) of the visible windows of a program."""
    u, found = ctypes.windll.user32, []

    def cb(h, _):
        """Called by Windows for every window."""
        p = W.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            t = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, t, 256)
            found.append((h, t.value))
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)(cb), 0)
    return found


def grab(h, path):
    """The curve area of a plot window as a picture. Works while other windows cover it."""
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-1))    # LS-PrePost draws in unscaled pixels
    try:
        r = W.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        w, hh = r.right - r.left, r.bottom - r.top
        dc = u.GetWindowDC(h)
        mem, bmp = g.CreateCompatibleDC(dc), g.CreateCompatibleBitmap(dc, w, hh)
        g.SelectObject(mem, bmp)
        u.PrintWindow(h, mem, 2)
        head = (ctypes.c_int32 * 10)(40, w, -hh, 1 | 32 << 16, 0, 0, 0, 0, 0, 0)          # BITMAPINFOHEADER
        buf = ctypes.create_string_buffer(w * hh * 4)
        g.GetDIBits(mem, bmp, 0, hh, buf, head, 0)
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        u.ReleaseDC(h, dc)
    finally:
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
    im = Image.frombuffer("RGB", (w, hh), buf, "raw", "BGRX", 0, 1)
    a = np.asarray(im.crop((10, 34, w - 10, hh - 42))).astype(int)                # without title bar and buttons
    low, high = np.sort(a, axis=2)[:, :, 1:].transpose(2, 0, 1)
    line = (high > 90) & (low < high / 4)                         # red, green, blue: a curve. The rest: dark on white
    Image.fromarray(np.where(line[..., None], a, 255 - a.mean(axis=2, keepdims=True)).astype(np.uint8)).save(path)


def pixels(f):
    """A picture as an array of red, green, blue."""
    return np.asarray(Image.open(f).convert("RGB")).copy()


def colours():
    """The colour steps of LS-PrePost, highest value first, as they look on the lit model."""
    return [tuple(round(191 * v + 64) for v in colorsys.hsv_to_rgb(k * 2 / 3 / (LEVELS - 1), 1, 1))
            for k in range(LEVELS)]


def write(im, x, y, text, anchor, bold=False):
    """Dark text on a picture, in the same size relative to its width."""
    font = ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", round(im.width / 41))
    ImageDraw.Draw(im).text((x, y), text, "#22262b", font, anchor=anchor)


def scale(im, lo, hi, unit):
    """Draw the colour scale into the upper right corner: its unit, five values."""
    d, f = ImageDraw.Draw(im), im.width / WIN[0]
    x, y0, step = im.width - 64 * f, 62 * f, 10 * f
    write(im, im.width - 18 * f, 2 * f, unit, "ra", bold=True)
    for k, col in enumerate(colours()):
        d.rectangle((x, y0 + k * step, x + 44 * f, y0 + (k + 1) * step - 1), fill=col)
    for k in range(5):
        y = y0 + k * LEVELS * step / 4
        d.line((x - 8 * f, y, x, y), "#22262b", 2)
        write(im, x - 14 * f, y, f"{hi - (hi - lo) * k / 4:g}", "rm")


def paint(f, mask):
    """A picture of LS-PrePost with white background and grey die. mask = the same view with the die alone."""
    a, die = pixels(f), pixels(mask).max(axis=2) > 40
    a[a.max(axis=2) < 40] = 255
    a[ndimage.binary_closing(die, iterations=2)] = GREY
    return a


def finish(f, mask, axis, field, pulled):
    """The picture of the half model becomes a picture of the whole wire: mirrored at the wire axis (row axis), with
    colour scale and pulled length."""
    half = paint(f, mask)[axis - HALF:axis]
    im = Image.fromarray(np.vstack([half, half[::-1]]))
    scale(im, *FIELDS[field][1:])
    write(im, im.width - 18, im.height - 12, f"pulled {pulled:.1f} mm", "rd")
    im.save(f)


def look(first, name, extra=()):
    """LS-PrePost stays open, for work by hand: the die in the middle, pull to the right. It works in its own folder
    (%TEMP%/die_look_...), so it never holds a file of the run."""
    folder = Path(tempfile.gettempdir()) / f"die_look_{name}"
    folder.mkdir(exist_ok=True)
    f = folder / "look.cfile"
    f.write_text("\n".join([first, "top", "rx 180", "rz -90", "m 2", "ac", "+m 1", *extra]) + "\n", encoding="ascii")
    subprocess.Popen([str(program("lsprepost")), f"c={f}"], cwd=folder)


def look_model(c):
    """The mesh of the .k file (LS-PrePost shows the mesh lines at every start)."""
    look(f'open keyword "{c.folder / c.name}.k"', "model")


def look_run(c, state):
    """The simulated pull: plastic strain at the analysis state."""
    look(f'open d3plot "{c.folder / "d3plot"}"', "run", [f"state {state};", *fringe("strain")])


def make(c, end, state, pulled, curves, log=print, wait=120):
    """All pictures and plots of run c. end = axial end of the die [mm], state = analysis state (1 = first),
    pulled = pulled length of every state [mm],
    curves = {name: (component number, {legend: element}, title)} for the element curves."""
    viewer, out = program("lsprepost"), c.folder / "prepost"
    # 1  the command file: the pictures, the die alone (mask), the exit radius, the animations, the curves
    tmp = Path(tempfile.mkdtemp(prefix="die_prepost_"))
    pictures = {**{f: (f, state) for f in FIELDS}, "end": ("strain", len(pulled))}       # name: field, state
    frames = sorted({1 + round(k * (len(pulled) - 1) / (FRAMES - 1)) for k in range(FRAMES)})
    cmd = [f'open d3plot "{c.folder / "d3plot"}"'] + view(c, end)
    for name, (field, k) in pictures.items():
        cmd += [f"state {k};", *fringe(field), png(tmp / f"{name}.png")]
    cmd += ["m 2", png(tmp / "mask.png"), "+m 1"]
    if c.r_out:
        cmd += [f"state {state};", *closer(c, end), png(tmp / "fillet.png"), "m 2", png(tmp / "mask2.png"), "+m 1"]
    cmd += own_look(c, end, pulled[-1])
    for movie, field in MOVIES.items():
        cmd += fringe(field)
        for k in frames:
            cmd += [f"state {k};", png(tmp / f"{movie}{k:04d}.png")]
    cmd += [f'ascii rcforc open "{c.folder / "rcforc"}" 0', "ascii rcforc plot 2 all",
            'xyplot 1 title "Contact force in pull direction [N per radian]:  x 2 pi = drawing force"',
            'xyplot 1 curvelegend 1/1 "on the wire"', 'xyplot 1 curvelegend 2/2 "on the die"', "xyplot 1 legend on",
            *in_mm(1, pulled[-1]), "xyplot 1 donemenu"]
    for i, (comp, elements, title) in enumerate(curves.values(), 2):
        cmd += ["newplot", "genselect clear", "genselect target element"]
        cmd += [f"genselect element add element {e}/0" for e in elements.values()]
        cmd += [f"etime {comp}", f'xyplot {i} title "{title}"']
        cmd += [f'xyplot {i} curvelegend {k}/{k} "{text}"' for k, text in enumerate(elements, 1)]
        cmd += [f"xyplot {i} legend on", *in_mm(i, pulled[-1]), f"xyplot {i} donemenu"]
    (tmp / "make.cfile").write_text("\n".join(cmd) + "\n", encoding="ascii")
    # 2  LS-PrePost draws; its plot windows are photographed, then it is closed
    show = subprocess.STARTUPINFO()
    show.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    show.wShowWindow = 4                                          # visible (it must draw), without the focus
    names = ["force"] + list(curves)
    t0 = time.time()
    p = subprocess.Popen([str(viewer), f"c={tmp / 'make.cfile'}"], cwd=tmp, startupinfo=show,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        plots = {}
        while time.time() - t0 < wait and p.poll() is None and len(plots) < len(names):
            time.sleep(1)
            plots = {int(t.split("-")[1]): h for h, t in windows(p.pid) if t.startswith("PlotWindow-")}
        time.sleep(2)                                             # the last curves are drawn
        for i, h in plots.items():
            if i <= len(names):
                grab(h, tmp / f"plot_{names[i - 1]}.png")
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, check=False)
        p.wait(20)
    # 3  half pictures become whole ones, with colour scale
    reel = {movie: [tmp / f"{movie}{k:04d}.png" for k in frames] for movie in MOVIES}
    shots = [tmp / f"{n}.png" for n in pictures] + [f for r in reel.values() for f in r]
    made = sum(f.exists() for f in shots)
    if made < len(shots) or not (tmp / "mask.png").exists():
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError(f"LS-PrePost made only {made} of {len(shots)} pictures")
    wire = pixels(tmp / "strain.png")[:, 20:120].max(axis=(1, 2)) > 40               # the wire in front of the die:
    axis = int(np.flatnonzero(wire).max()) - 1                                       # its lower edge is the wire axis
    for name, (field, k) in pictures.items():
        finish(tmp / f"{name}.png", tmp / "mask.png", axis, field, pulled[k - 1])
    # 4  into the run folder
    shutil.rmtree(out, ignore_errors=True)                        # the pictures of an earlier start
    out.mkdir()
    for f in shots[:len(pictures)] + sorted(tmp.glob("plot_*.png")):
        shutil.copy2(f, out / f.name)
    if (tmp / "mask2.png").exists():
        im = Image.fromarray(paint(tmp / "fillet.png", tmp / "mask2.png")).crop(CLEAN)
        scale(im, *FIELDS["strain"][1:])
        im.save(out / "fillet.png")
    for movie, files in reel.items():
        pages = [Image.open(f).convert("RGB").quantize(256, dither=Image.Dither.NONE) for f in files]
        pages[0].save(out / f"{movie}.gif", save_all=True, append_images=pages[1:], loop=0,
                      duration=[160] * (len(pages) - 1) + [1500])
    n_plots = len(list(out.glob("plot_*.png")))
    shutil.rmtree(tmp, ignore_errors=True)
    with contextlib.suppress(OSError):
        (c.folder / "lspost.db").unlink()                         # LS-PrePost leaves it next to the d3plot
    log(f"LS-PrePost: {len(pictures)} pictures, {n_plots} plots, {len(MOVIES)} animations ({time.time() - t0:.0f} s)")
