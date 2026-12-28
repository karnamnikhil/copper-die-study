"""
selftest.py - tests both searches for the best die WITHOUT Rhino and LS-DYNA (python chain.py check).

simulate() stands in for the simulation: hand check x 0.87, with an invented effect of the exit radius (best at 0.8 mm),
so the exact answer is known. The real programs (chain.py, LS-OPT) work on it in a temporary folder:
    loop_test    the LS-OPT loop and its final die, compared with the exact answer; the test of its surface with new
                 dies; one plot of the LS-OPT Viewer
    exit_test    the search for the smallest diameter: a crash in the middle, a restart, compared with the exact answer
    published_test    the nine published tests: every one runs with its own inputs, table and picture are there
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor

import common
from checks import real_tests
from common import ANGLES, D0, FILLETS, SAFE, STEP_EXIT, case_from_d1, hand
from optimisation import lsopt_viewer
from steps.step5_results import INK


def load_of(c):
    """The made-up load of die c."""
    return hand(c)["ratio"] * 0.87 * (1 - 0.02 * math.sin(math.pi * c.r_out / 1.6))


def simulate(c):
    """A made-up result of die c, stored like a real one. DIE_SIM = "crash N": the N-th new die crashes."""
    f = c.folder / "result.json"
    if f.exists():
        return json.loads(f.read_text())
    n = len(list(common.RUNS.glob("R*/result.json"))) + 1
    if common.SIM.startswith("crash") and n >= int(common.SIM.split()[1]):
        raise RuntimeError(f"{c.name}: LS-DYNA ended without a result (simulated crash)")
    load, h = load_of(c), hand(c)
    torn = load > 1
    corner = 1200 * (1 - 0.2 * c.r_out / 1.2) + 5 * c.alpha
    r = dict(name=c.name, R=c.R, alpha=c.alpha, r_in=c.r_in, r_out=c.r_out, mesh=c.mesh, d1=round(c.d1, 4),
             status="torn" if torn else "drawn", ratio=None if torn else load, peak_force=load * h["capacity"],
             steady_force=None if torn else load * h["capacity"], hand_ratio=h["ratio"],
             uniformity=0.05 + 0.005 * (c.alpha - 6) + 0.02 * c.r_in,
             pressure_max=1200.0 + 150 * c.r_in + 5 * (c.alpha - 6) - 30 * c.r_out,
             pressure_entry=None if torn else 1250.0, pressure_corner=None if torn else corner, damage_max=0.4)
    c.folder.mkdir(parents=True, exist_ok=True)
    (c.folder / "inputs.json").write_text(json.dumps(c.inputs()))
    f.write_text(json.dumps(r))
    return r


def exact():
    """The true smallest safe diameter of every combination, by trying every diameter: {(angle, exit radius): mm}."""
    out = {}
    for a in ANGLES:
        for r2 in FILLETS:
            k = round(D0 / STEP_EXIT)
            while load_of(case_from_d1((k - 1) * STEP_EXIT, a, r_out=r2)) <= SAFE:
                k -= 1
            out[a, r2] = k * STEP_EXIT
    return out


def go(what, work, sim):
    """chain.py <what> with the made-up simulation in the folder work; returns its exit code."""
    return subprocess.run([sys.executable, "-B", str(common.CODE / "chain.py"), what], capture_output=True, check=False,
                          env={**os.environ, "DIE_WORK": str(work), "DIE_SIM": sim, "PYTHONIOENCODING": "utf-8"},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode


def ringed(file):
    """True if the best die is marked in this picture: LS-OPT itself never uses the colour of the ring."""
    return (np.asarray(Image.open(file).convert("RGB")) == ImageColor.getrgb(INK)).all(axis=2).sum() > 200


def loop_test(test):
    """test(name, good, text) reports one check."""
    work = Path(tempfile.mkdtemp(prefix="die_loop_"))
    try:
        code, log = go("lsopt", work, "1"), work / "results/log.txt"
        said = re.findall(r"FINAL DIE: \S+ -> (\S+) mm .*", log.read_text(encoding="utf-8")) if log.exists() else []
        test("the LS-OPT loop ends at the exact best die", code == 0 and said and abs(
            float(said[-1]) - min(exact().values())) < 1e-6, f"{said[-1]} mm" if said else "no final die")
        test("its three pictures are there", len(list(work.glob("results/lsopt_*.png"))) == 3)
        test("the LS-OPT Viewer saves its plots, with the ring", lsopt_viewer.save(
            work / "lsopt", ("load_surface",), work / "pictures") == 1 and ringed(work / "pictures/load_surface.png"))
        code, text = go("checkpoints", work, "1"), log.read_text(encoding="utf-8") if log.exists() else ""
        said = re.search(r"off by at most \S+ points", text)
        test("new dies test its surface, against two other surfaces", code == 0 and said and "Passed." in text
             and "does not depend on the kind of surface" in text, said[0] if said else "no result")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def exit_test(test):
    """The search for the smallest diameter: it is stopped by a crash and started again."""
    work = Path(tempfile.mkdtemp(prefix="die_exit_"))
    try:
        first = go("exit", work, "crash 9")
        half = {f.parent.name: f.stat().st_mtime_ns for f in work.glob("runs/R*/result.json")}
        test("a crash stops the search and is no result", first == 1 and len(half) == 8, f"{len(half)} dies finished")
        second = go("exit", work, "1")
        after = {f.parent.name: f.stat().st_mtime_ns for f in work.glob("runs/R*/result.json")}
        test("restart continues, no die is repeated", second == 0 and all(after.get(k) == v for k, v in half.items()),
             f"{len(after)} dies in all")
        rows = {}
        for line in (work / "results/exit.csv").read_text(encoding="utf-8").splitlines()[1:]:
            v = line.split(",")
            rows[float(v[0]), float(v[1])] = (float(v[2]), v[3])
        true, tested = exact(), [k for k, v in rows.items() if v[1] == "tested"]
        test("tested diameters are the exact ones", all(abs(rows[k][0] - true[k]) < 1e-6 for k in tested),
             f"{len(tested)} combinations")
        off = max(abs(rows[k][0] - true[k]) for k in rows)
        test("LS-OPT's diameters for all combinations", len(rows) == len(true) and off < 0.0101,
             f"largest error {off:.2f} mm")
        least = min(true.values())
        text = (work / "results/log.txt").read_text(encoding="utf-8")
        best = text.split("BEST DIE: ")[-1].splitlines()[0] if "BEST DIE: " in text else "none"
        test("the best die is one of the smallest", best[:4] in (f"{least:.2f}", f"{least + STEP_EXIT:.2f}"), best[:62])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def published_test(test):
    """The nine published tests: every one with its own inputs.ini, in its own folder."""
    work = Path(tempfile.mkdtemp(prefix="die_tests_"))
    try:
        code, table = go("tests", work, "1"), work / "results/tests.csv"
        lines = table.read_text(encoding="utf-8").splitlines()[1:] if table.exists() else []
        own = {json.loads(f.read_text())["yield_"] for f in work.glob("tests/*/runs/R*/inputs.json")}
        test("the published tests run with their own inputs", code == 0 and len(lines) == len(real_tests.TESTS)
             and own == {w["flow"] for w in real_tests.WIRES.values()} and (work / "results/tests.png").exists(),
             f"{len(lines)} tests")
    finally:
        shutil.rmtree(work, ignore_errors=True)
