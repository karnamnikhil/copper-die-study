"""
STEP 1 - Rhino 9 + Grasshopper draw the dies: the sliders of gh/die.gh are set, nothing has to be clicked.

Input    the cases (reduction, angle, radii)
Output   <run folder>/die_profile.csv + die.stp     written by the Grasshopper script itself
         <run folder>/die.png, die.3dm              the die cut open along the wire axis: picture and Rhino model
         <run folder>/die.gh                        only step by step: a copy of gh/die.gh with the sliders of this die

Rhino opens and closes by itself (about 20 s; do not click in it). One start draws any number of dies. gh/die.gh is
not saved, so it stays as it is. Every die is checked against the die equations (common.profile, limit 2 um).
"""
import ctypes
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops

from common import D0, GH, LB, off_profile, profile, program, read_profile, write_profile


def short_path(path):
    """Windows short path without spaces: Rhino reads it as one word."""
    buf = ctypes.create_unicode_buffer(600)
    return buf.value if ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 600) else str(path)


def check(c):
    """Largest distance [mm] between the exported die and the die equations."""
    _, pts = read_profile(c.folder / "die_profile.csv")
    twin = profile(c)[0]
    return max(off_profile(pts, twin), off_profile(twin, pts))


def crop(path, edge=45):
    """Cut the empty background around the die off."""
    im = Image.open(path).convert("RGB")
    box = ImageChops.difference(im, Image.new("RGB", im.size, im.getpixel((3, 3)))).point(lambda v: 255 * (v > 12))
    x0, y0, x1, y1 = box.getbbox() or (0, 0, *im.size)
    im.crop((max(0, x0 - edge), max(0, y0 - edge), min(im.width, x1 + edge), min(im.height, y1 + edge))).save(path)


def draw(cases, log=print, timeout=240, rhino=True, stay=False):
    """Draw the dies of these cases into their run folders. RuntimeError if one is missing or wrong.
    stay=True (one die): Grasshopper shows the sliders and the script, and Rhino stays open."""
    for c in cases:
        profile(c)                                          # ValueError here if the radii do not fit on the cone
        c.folder.mkdir(parents=True, exist_ok=True)
    if not rhino:                                           # without Rhino: the same die from the equations
        for c in cases:
            write_profile(c, c.folder / "die_profile.csv")
        log(f"{len(cases)} die(s) from the equations (Rhino not used)")
        return
    rhino9 = program("rhino")
    for c in cases:
        for f in ("die_profile.csv", "die.stp", "die.png", "die.3dm"):
            (c.folder / f).unlink(missing_ok=True)          # so that an old die is never taken for a new one
    # the job for rhino_inside.py: which dies, which slider values, where to write
    tmp = Path(tempfile.mkdtemp(prefix="die_rhino_"))
    job, report = tmp / "job.json", tmp / "report.txt"
    gh = Path(shutil.copy2(GH / "die.gh", cases[0].folder)) if stay else GH / "die.gh"
    job.write_text(json.dumps({"gh": str(gh), "stay": stay, "report": str(report), "dies": [
        {"name": c.name, "folder": str(c.folder), "sliders":
         {"d0": D0, "R": c.R, "alpha": c.alpha, "Lb": LB, "r_in": c.r_in, "r_out": c.r_out}} for c in cases]}))
    # start Rhino and wait for its report
    show = subprocess.STARTUPINFO()
    show.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    show.wShowWindow = 4                                    # visible (needed for the picture), without the focus
    t0 = time.time()
    canvas = f"-_Grasshopper _Document _Open {short_path(gh)} _Enter " if stay else ""
    p = subprocess.Popen(f'"{rhino9}" /nosplash /runscript="{canvas}-_RunPythonScript '
                         f'{short_path(GH / "rhino_inside.py")}"',
                         startupinfo=show, env={**os.environ, "DIE_JOB": str(job)})
    while p.poll() is None and time.time() - t0 < timeout and not (stay and report.exists()):
        time.sleep(0.5)
    if p.poll() is None and not (stay and report.exists()):         # only the Rhino started here is closed
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, check=False)
    time.sleep(0.5)
    text = report.read_text(encoding="utf-8", errors="replace") if report.exists() else "Rhino wrote no report"
    for f in (job, report):
        f.unlink(missing_ok=True)
    tmp.rmdir()
    if not text.startswith("ok"):
        raise RuntimeError("Rhino / Grasshopper failed:\n" + text)
    # no die is used before it was compared with the die equations
    for c in cases:
        if not (c.folder / "die_profile.csv").exists():
            raise RuntimeError(f"{c.name}: Grasshopper exported no die\n{text}")
        d = check(c)
        if d > 0.002:
            raise RuntimeError(f"{c.name}: the Grasshopper die is {d * 1000:.1f} um off the die equations")
        if (c.folder / "die.png").exists():
            crop(c.folder / "die.png")
        log(f"Rhino: {c.name} drawn, {D0:g} -> {c.d1:.3f} mm ({d * 1000:.2f} um off the equations)")
    log(f"Rhino {'stays open' if stay else 'closed'} ({time.time() - t0:.0f} s)")
