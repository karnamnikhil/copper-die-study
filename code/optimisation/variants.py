"""
variants.py - the study again with other inputs, after "chain.py all". Every variant has its own folder variants/<name>
with its own inputs.ini, runs and results; the study itself is not changed.

    python -m optimisation.variants                    all variants, one after another; finished dies are not run again
    python -m optimisation.variants friction_006       only this one

    friction_006    the whole LS-OPT search, final die and new dies with very good lubrication
    even_wire       the whole LS-OPT search with a second condition: uniformity U of the strain at most 0.08
    as_steel        die and friction of the steel study: 2.1 mm at 6, 8, 10 deg, then the smallest safe diameter
                    at 10 deg with exit radius 1.3 mm. Only the material differs
    level_up        control run: 2.1 mm at 10 deg as in as_steel, the whole strength curve 20 % higher. The load should
                    stay the same
    strong_wire     a wire that starts with 420 MPa instead of 233 MPa: smallest safe diameter of the final shape
    finer_mesh      the final die with half the element length (about 1.5 h)
"""
import configparser
import json
import os
import subprocess
import sys

import chain
import common
from common import CODE, INPUTS, RESULTS, WORK, Case, case_from_d1
from optimisation import exit_search, lsopt_link

CHANGES = {"friction_006": {"die": {"friction": "0.06"}, "lsopt": {"reduction": "30, 50"}},
           "even_wire": {"limits": {"even": "0.08"}},
           "as_steel": {"die": {"friction": "0.06", "bearing": "1.5", "angles": "6, 8, 10"}},
           "level_up": {"die": {"friction": "0.06", "bearing": "1.5", "angles": "6, 8, 10"},
                        "material": {"yield": "279.36", "K": "818.04", "saturation": "0.9, 51.6"}},
           "strong_wire": {"material": {"yield": "420"}},
           "finer_mesh": {}}
STEEL_BEST = {"R": 37.27, "alpha": 10.0, "r_in": 0.0, "r_out": 1.3}                       # final die of the steel study


def prepare(name):
    """variants/<name>/inputs.ini: the inputs of the study with the changes of this variant. Returns the folder."""
    folder = WORK / "variants" / name
    ini = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    ini.optionxform = str
    ini.read(INPUTS, encoding="utf-8-sig")
    for section, values in CHANGES[name].items():
        ini[section].update(values)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "inputs.ini", "w", encoding="utf-8", newline="\n") as f:
        f.write(f"; written by variants.py. Changed against the study: {CHANGES[name] or 'nothing, only the mesh'}\n\n")
        ini.write(f)
    return folder


def final_shape():
    """The final die of the study, None if there is none yet."""
    try:
        b = lsopt_link.best(lsopt_link.history(), lsopt_link.limit_of())
        ok = exit_search.final(b)[0] if b else None
    except (OSError, TypeError, ValueError):
        return None
    return {k: ok[k] for k in ("R", "alpha", "r_in", "r_out", "d1")} if ok else None


def work(name, die):
    """Inside the folder of the variant (DIE_WORK, DIE_INPUTS): its simulations."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    common.RUNS.mkdir(parents=True, exist_ok=True)
    with chain.OneAtATime():
        if name == "friction_006":
            chain.lsopt()
            chain.test_surface()
        elif name == "even_wire":
            chain.lsopt()
            study = lsopt_link.history(CODE.parent / "lsopt")               # same model, only without the second limit
            if b := lsopt_link.learn_more(study, chain.log):
                exit_search.final_die(b, chain.run_case, chain.log)
        elif name == "as_steel":
            for a in common.ANGLES:
                chain.run_case(case_from_d1(2.1, a))
            exit_search.final_die(STEEL_BEST, chain.run_case, chain.log)
        elif name == "level_up":
            chain.run_case(case_from_d1(2.1, 10.0))
        elif name == "strong_wire":
            exit_search.final_die(die, chain.run_case, chain.log)
        else:
            chain.run_case(Case(die["R"], die["alpha"], r_in=die["r_in"], r_out=die["r_out"], mesh="check"))


def run(name):
    """One variant as a child with its own inputs. Its lines go to the log of the study as well."""
    die = final_shape() if name in ("strong_wire", "finer_mesh") else None
    if name in ("strong_wire", "finer_mesh") and not die:
        return chain.log(f"VARIANT {name}: left out, the study has no final die yet")
    chain.log(f"VARIANT {name}: start")
    folder = prepare(name)
    p = subprocess.Popen(
        [sys.executable, "-B", "-m", "optimisation.variants", "--inside", name, json.dumps(die)], cwd=CODE, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env={**os.environ, "DIE_INPUTS": str(folder / "inputs.ini"), "DIE_WORK": str(folder),
             "PYTHONIOENCODING": "utf-8"})
    for line in p.stdout:
        if line.strip():
            chain.log(line.rstrip())
    return chain.log(f"VARIANT {name}: " + ("FAILED, see the lines above" if p.wait() else "finished"))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        work(sys.argv[2], json.loads(sys.argv[3]))
    elif set(sys.argv[1:]) <= set(CHANGES):
        with chain.OneAtATime():
            for variant in sys.argv[1:] or CHANGES:                  # a variant that fails does not stop the others
                run(variant)
            chain.log("DONE")
    else:
        sys.exit(__doc__)
