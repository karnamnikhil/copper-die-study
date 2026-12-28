"""
common.py - what every step shares: the fixed inputs, one die case, the die equations, the material, the hand check.

    c = Case(R=84, alpha=8)        one die: area reduction [%], half-angle [deg], radii r_in, r_out [mm], mesh
    c.d1, c.name, c.folder         drawn diameter [mm], run name (R84_a08), run folder
    profile(c)                     the die profile: points (x along the wire, r) and its break points
    hand(c)                        hand check after Siebel: force [N], ratio = drawing stress / wire strength

DIE_INPUTS (another inputs.ini) and DIE_WORK (another folder for runs and results) are environment variables: with them
the same program simulates other wires, for example the published drawing tests of real_tests.py.

Units: mm, s, t, N, MPa; angles in degrees. x = 0 is the start of the reduction cone, pull towards +x.
"""
import configparser
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

CODE = Path(__file__).resolve().parent
ROOT = CODE.parent
WORK = Path(os.environ.get("DIE_WORK", ROOT))         # the self-test works in another folder ...
SIM = os.environ.get("DIE_SIM", "")                   # ... with a simulated solver (selftest.py)
RUNS, RESULTS, GH = WORK / "runs", WORK / "results", CODE / "gh"
INPUTS = Path(os.environ.get("DIE_INPUTS", ROOT / "inputs.ini"))


# ------------------------------------------------------------------------------------------------- inputs.ini
_ini = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
_ini.optionxform = str                                # capital letters count: K is not k
try:
    _ini.read(INPUTS, encoding="utf-8-sig")
except configparser.Error as err:
    raise ValueError("inputs.ini cannot be read: " + " ".join(str(err).split())) from None


def entry(section, key):
    """The text of one line of inputs.ini, without its comment."""
    try:
        return _ini[section][key]
    except KeyError:
        raise ValueError(f"inputs.ini: [{section}] {key} is missing") from None


def numbers(section, key):
    """The numbers of one line of inputs.ini."""
    text = entry(section, key)
    try:
        return tuple(float(x) for x in text.split(","))
    except ValueError as err:
        raise ValueError(f"inputs.ini: [{section}] {key}: {err}") from None


def value(section, key):
    """The one number of a line of inputs.ini."""
    v = numbers(section, key)
    if len(v) != 1:
        raise ValueError(f"inputs.ini: [{section}] {key} must be one number, with a decimal point (2.5, not 2,5)")
    return v[0]


# wire and die
D0, D_GOAL = value("wire", "d0"), value("wire", "d_goal")               # diameter before the die, end goal [mm]
ANGLES = numbers("die", "angles")                                       # half-angles that may be made [deg]
MIDDLE = sorted(ANGLES)[(len(ANGLES) - 1) // 2]                         # the middle one: tested first
LB, MU = value("die", "bearing"), value("die", "friction")              # bearing length [mm], friction [-]
FILLETS = numbers("die", "fillets")                                     # exit radii of the cross-check [mm]
# material: Swift curve kf = K (EPS0 + eps)^N, beyond the strain SAT a straight line with the slope SLOPE [MPa]
MATERIAL = entry("material", "name")
K, N, E = value("material", "K"), value("material", "n"), value("material", "E")
YIELD, NU, RHO = value("material", "yield"), value("material", "nu"), value("material", "rho")
EPS_TEST, SATURATION = value("material", "strain_test"), numbers("material", "saturation")
FRACTURE = numbers("material", "fracture")                              # a, b, c: fracture strain a exp(-b eta) + c
EPS0 = (YIELD / K) ** (1 / N)                                           # so that kf(0) = yield stress
# model
SPEED, TAG, THREADS = value("model", "speed"), value("model", "tag"), int(value("model", "threads"))
RAMP = 0.0005                                                           # the pulling speed rises over this time [s]
MESH = {}                                                               # mesh: (element length [mm], elements on r)
for _m in ("fine", "coarse", "check"):
    _h, _nr = numbers("model", _m)
    MESH[_m] = _h, int(_nr)
# limits, study, LS-OPT, programs
SAFE, STEP_D1 = value("limits", "safe"), value("limits", "step_d1")
EVEN = value("limits", "even") if _ini.has_option("limits", "even") else None    # optional: largest uniformity U [-]
STEP_EXIT, EQUAL = value("limits", "step_exit"), value("limits", "equal")
START = numbers("study", "start")
LSOPT = {k: numbers("lsopt", k) for k in ("reduction", "r_in", "r_out", "dies", "rounds", "pressure")}
LSOPT["mesh"] = entry("lsopt", "mesh")
PROGRAMS = {k: Path(entry("programs", k)) for k in ("rhino", "lsdyna", "lsprepost", "lsopt")}


def check_inputs():
    """ValueError with a clear text if a value of inputs.ini cannot work."""
    R = LSOPT["reduction"]
    for good, text in (
            (0 < D_GOAL < D0, "[wire] d_goal must be smaller than d0"),
            (all(0 < d < D0 for d in START), "[study] start: every diameter must be smaller than d0"),
            (all(1 <= a <= 25 for a in ANGLES), "[die] angles: 1 to 25 deg (the entry funnel has 26.6 deg)"),
            (LB > 0 and 0 <= MU < 0.5, "[die] bearing must be above 0 and friction between 0 and 0.5"),
            (0 < YIELD < K and 0 < N < 1, "[material] the flow curve needs 0 < yield < K and 0 < n < 1"),
            (len(SATURATION) == 2 and min(SATURATION) >= 0, "[material] saturation: two values, strain and slope"),
            (len(FRACTURE) == 3 and min(FRACTURE) >= 0 and FRACTURE[0] + FRACTURE[2] > 0,
             "[material] fracture: three values a, b, c for the fracture strain a exp(-b eta) + c"),
            (min(E, RHO, SPEED) > 0, "[material] E, rho and [model] speed must be above 0"),
            (0 < SAFE <= 1, "[limits] safe must be above 0 and at most 1"),
            (EVEN is None or 0 < EVEN < 1, "[limits] even must be between 0 and 1"),
            (len(R) == 2 and 1 <= R[0] < R[1] <= 95, "[lsopt] reduction must be a range within 1 to 95 %"),
            (min(LSOPT["r_in"] + LSOPT["r_out"]) >= 0, "[lsopt] r_in, r_out: a radius cannot be negative"),
            (LSOPT["dies"][0] >= 5 and LSOPT["rounds"][0] >= 1, "[lsopt] at least 5 dies and 1 round are needed"),
            (LSOPT["mesh"] in MESH, f"[lsopt] mesh must be one of: {', '.join(MESH)}")):
        if not good:
            raise ValueError("inputs.ini: " + text)


check_inputs()
SAT, SLOPE = SATURATION


def program(name):
    """The path of a program of [programs]; RuntimeError if it is not on this computer."""
    if not PROGRAMS[name].exists():
        raise RuntimeError(f"inputs.ini, [programs] {name}: {PROGRAMS[name]} does not exist on this computer")
    return PROGRAMS[name]


def end_time(pull):
    """End time [s] of a simulation that pulls the wire this far [mm] (half the speed on average during the ramp)."""
    return pull / SPEED + RAMP / 2


# fixed shape of the die (the study's die): entry funnel 2 mm long, 1 mm high; exit relief 1 mm long, 0.5 mm high
ENTRY_LEN, ENTRY_RISE, EXIT_LEN, EXIT_RISE = 2.0, 1.0, 1.0, 0.5
BELL = math.atan(ENTRY_RISE / ENTRY_LEN)              # slope of the entry funnel [rad]


# ------------------------------------------------------------------------------------------------- one die case
def short(x, digits=2):
    """12.50 -> '12p5', 84.0 -> '84' (for folder names)."""
    return f"{x:.{digits}f}".rstrip("0").rstrip(".").replace(".", "p")


@dataclass(frozen=True)
class Case:
    """One die."""
    R: float                                          # area reduction [%]
    alpha: float                                      # die half-angle [deg]
    r_in: float = 0.0                                 # entry radius, funnel -> cone [mm]
    r_out: float = 0.0                                # exit radius, cone -> bearing [mm]
    mesh: str = "fine"

    @property
    def d1(self):
        """Drawn diameter [mm]."""
        return D0 * math.sqrt(1 - self.R / 100)

    @property
    def name(self):
        """Name of the run, for example R84_a08 or R37p27_a10_ro0p8_coarse."""
        a = f"{self.alpha:04.1f}".replace(".0", "").replace(".", "p")
        radii = (f"_ri{short(self.r_in)}" if self.r_in else "") + (f"_ro{short(self.r_out)}" if self.r_out else "")
        return f"R{short(self.R)}_a{a}{radii}" + ("" if self.mesh == "fine" else f"_{self.mesh}")

    @property
    def folder(self):
        """Run folder of this die."""
        return RUNS / self.name

    def inputs(self):
        """Everything that defines the run: stored with it, to see later whether it is still up to date."""
        h, nr = MESH[self.mesh]
        return dict(R=round(self.R, 4), alpha=self.alpha, r_in=self.r_in, r_out=self.r_out, d0=D0, d1=round(self.d1, 5),
                    Lb=LB, friction=MU, K=K, n=N, yield_=YIELD, saturation=list(SATURATION), fracture=list(FRACTURE),
                    E=E, nu=NU, rho=RHO, speed=SPEED, tag=TAG, mesh=self.mesh, h=h, nr=nr)


def case_from_d1(d1, alpha, **kw):
    """The die that draws the wire to the diameter d1 [mm]."""
    return Case(R=round(100 * (1 - (d1 / D0) ** 2), 4), alpha=alpha, **kw)


def not_makeable(c):
    """The reason if the radii of this die do not fit on its cone, else an empty text."""
    try:
        profile(c)
    except ValueError as err:
        return str(err)
    return ""


def same(inputs, c, **other):
    """True if these stored inputs are the ones of case c today (exit diameter within 0.2 um). other = values that
    differ from inputs.ini (real_tests.py)."""
    now = {**c.inputs(), **other}
    return abs(inputs.get("R", -9) - c.R) < 0.006 and all(inputs.get(k) == v for k, v in now.items()
                                                         if k not in ("R", "d1"))


def first_needed(n, c):
    """The step that has to be done before step n of die c can start, None if nothing is missing."""
    files = ((1, "die_profile.csv"), (2, f"{c.name}.k"), (3, "d3plot"))
    return next((k for k, f in files if k < n and not (c.folder / f).exists()), None)


def snap(R):
    """The reduction of the next larger exit diameter on the 0.01 mm grid: a die that can be ordered."""
    d1 = math.ceil(D0 * math.sqrt(1 - R / 100) / STEP_EXIT - 1e-6) * STEP_EXIT
    return round(100 * (1 - (d1 / D0) ** 2), 4)


def load(folder):
    """(Case, inputs, result) of a run folder; result is None if the run has none."""
    folder = Path(folder)
    i = json.loads((folder / "inputs.json").read_text())
    f = folder / "result.json"
    return (Case(i["R"], i["alpha"], i["r_in"], i["r_out"], i["mesh"]), i,
            json.loads(f.read_text(encoding="utf-8")) if f.exists() else None)


# ------------------------------------------------------------------------------------------------- the die
def profile(c, step=0.01):
    """Die profile of a case, the twin of the Grasshopper script (gh/die_script.py).

        P1 -> P2   entry funnel down to the wire radius r0 at x = 0     r_in rounds P2
        P2 -> P3   reduction cone, half-angle alpha, length Lc          r_out rounds P3
        P3 -> P4   straight bearing: its full length Lb follows the rounded corner
        P4 -> P5   exit relief

    Returns (points, marks): points [(x, r), ...]; marks = Lc, bear0, bear1, end (x of the break points), t_in, t_out
    (tangent lengths of the radii). ValueError if the radii do not fit on the cone."""
    a, r0, r1 = math.radians(c.alpha), D0 / 2, c.d1 / 2
    Lc = (r0 - r1) / math.tan(a)
    t_in, t_out = c.r_in * math.tan((BELL - a) / 2), c.r_out * math.tan(a / 2)
    if t_in + t_out > Lc / math.cos(a):
        raise ValueError(f"the radii need {t_in + t_out:.2f} mm, the cone is only {Lc / math.cos(a):.2f} mm long")
    bear0 = Lc + t_out
    P = [(-ENTRY_LEN, r0 + ENTRY_RISE), (0.0, r0), (Lc, r1), (bear0 + LB, r1), (bear0 + LB + EXIT_LEN, r1 + EXIT_RISE)]
    pts = [P[0]] + corner(P[0], P[1], P[2], c.r_in, step) + corner(P[1], P[2], P[3], c.r_out, step) + P[3:]
    return pts, dict(Lc=Lc, bear0=bear0, bear1=bear0 + LB, end=P[4][0], t_in=t_in, t_out=t_out)


def corner(A, B, C, rad, step):
    """The corner B between A and C: B itself, or the points of a tangent arc of radius rad."""
    if rad <= 0:
        return [B]
    u1 = ((B[0] - A[0]) / math.dist(A, B), (B[1] - A[1]) / math.dist(A, B))
    u2 = ((C[0] - B[0]) / math.dist(B, C), (C[1] - B[1]) / math.dist(B, C))
    turn = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1])))
    t = rad * math.tan(turn / 2)
    T1, side = (B[0] - u1[0] * t, B[1] - u1[1] * t), math.copysign(1, u1[0] * u2[1] - u1[1] * u2[0])
    M = (T1[0] - side * u1[1] * rad, T1[1] + side * u1[0] * rad)          # centre of the arc
    n = max(4, math.ceil(rad * turn / step))
    out = []
    for k in range(n + 1):
        w = side * turn * k / n
        dx, dy = T1[0] - M[0], T1[1] - M[1]
        out.append((M[0] + dx * math.cos(w) - dy * math.sin(w), M[1] + dx * math.sin(w) + dy * math.cos(w)))
    return out


def read_profile(path):
    """(header values, points) of a die_profile.csv written by Grasshopper."""
    lines = Path(path).read_text().splitlines()
    head = {k: float(v) for k, v in (w.split("=") for w in lines[0].lstrip("# ").split())}
    return head, [tuple(map(float, ln.split(","))) for ln in lines[2:] if ln.strip()]


def write_profile(c, path):
    """The die from the equations, in the format of the Grasshopper export (only used without Rhino)."""
    head = f"# d0={D0:g} R={c.R:g} alpha={c.alpha:g} Lb={LB:g} r_in={c.r_in:g} r_out={c.r_out:g}"
    Path(path).write_text("\n".join([head, "x_mm,r_mm"] + [f"{x:.6f},{r:.6f}" for x, r in profile(c)[0]]) + "\n")


def off_profile(pts, line):
    """Largest distance [mm] of the points pts from the polyline line (Grasshopper die against the equations)."""
    def dist(p, a, b):
        """Distance of the point p from the line a - b."""
        L2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
        t = 0 if L2 == 0 else max(0, min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L2))
        return math.dist(p, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return max(min(dist(p, a, b) for a, b in zip(line, line[1:])) for p in pts)


# ------------------------------------------------------------------------------------- material + hand check
def kf(eps):
    """Flow stress [MPa] at the plastic strain eps (number or array): Swift curve, beyond SAT a straight line."""
    over = (eps - SAT) * (eps > SAT)
    return K * (EPS0 + eps - over) ** N + SLOPE * over


def kf_mean(phi):
    """Mean flow stress [MPa] over the strain 0 ... phi: the area under both parts of the curve / phi."""
    m = min(phi, SAT)
    swift = K * ((EPS0 + m) ** (N + 1) - EPS0 ** (N + 1)) / (N + 1)
    return (swift + kf(m) * (phi - m) + SLOPE * (phi - m) ** 2 / 2) / phi


def hand(c):
    """Hand check (Siebel): drawing stress = kf_mean [phi (1 + mu / alpha) + 2/3 alpha], phi = ln(A0 / A1).
    ratio = drawing stress / kf(phi): the drawn wire must carry the pull. The radii are not in the formula."""
    phi, a = -math.log(1 - c.R / 100), math.radians(c.alpha)
    s = kf_mean(phi) * (phi * (1 + MU / a) + 2 / 3 * a)
    ratio = s / kf(phi)
    area = math.pi * c.d1 ** 2 / 4
    return dict(phi=phi, stress=s, force=s * area, ratio=ratio, capacity=kf(phi) * area,
                verdict="safe" if ratio <= SAFE else "critical" if ratio <= 1 else "breaks")


def hand_limit(alpha, ratio=1.0):
    """Area reduction [%] at which the hand check reaches this ratio."""
    lo, hi = 1.0, 95.0
    for _ in range(50):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if hand(Case(m, alpha))["ratio"] < ratio else (lo, m)
    return lo
