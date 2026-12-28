"""
STEP 2 - the LS-DYNA model (.k) of one die: 2D axisymmetric, the wire is pulled through the rigid die.

Input    <run folder>/die_profile.csv     the die drawn by Grasshopper (step 1)
Output   <run folder>/<name>.k            the keyword file, sections 1-7 with comments
         <run folder>/inputs.json         all inputs of the run
         <run folder>/start.png           the start position

The model
    axes      X = radius, Y = wire axis (symmetry axis); y = 0 is the start of the cone; pull towards +Y
    wire      4-node axisymmetric elements (ELFORM 15, volume weighted). The straight body waits in front of the cone;
              only its pointed end is threaded through, hardened as if swaged: eps_p = 2 ln(r0 / r)
    material  flow curve of the tensile test as a table (MAT_024), rate-free, isothermal
    fracture  GISSMO: fracture strain a exp(-b triaxiality) + c, measured; an element is deleted at damage D = 1
    die       rigid, fixed; contact with Coulomb friction
    pull      the wire end moves at 1 m/s after a 0.25 mm ramp; as long as the force needs to become steady + 40 %
    stop      LS-DYNA ends the run by itself when a whole cross-section of the wire is deleted (= the wire is torn)
"""
import json
import math

import numpy as np

from common import (BELL, D0, E, EPS0, EPS_TEST, FRACTURE, K, LB, MATERIAL, MESH, MU, N, NU, RAMP, RHO, SAT, SLOPE,
                    SPEED, TAG, YIELD, end_time, hand, kf, off_profile, profile, read_profile)

CLR = 0.002                    # start gap wire / die [mm]
DIE_T = 0.5                    # thickness of the rigid die mesh [mm] (only its surface acts)
EPS_TABLE = 4.0                # the flow curve table ends here (the neck strains far beyond the tensile test)
PULL_MAX = 12.0                # longest pull [mm]
ARC = 8                        # die elements on a rounded corner, at least
N_HIS = 6                      # history variables in d3plot: the sixth is the GISSMO damage D


def f10(*vals):
    """One LS-DYNA card: every value right-aligned in 10 characters."""
    return "".join(f"{v:>10}" for v in vals)


def id_list(ids):
    """Cards with eight numbers each (node sets)."""
    return "\n".join(f10(*ids[k:k + 8]) for k in range(0, len(ids), 8))


def stations(points, h):
    """Positions between the break points, about every h, hitting every break point."""
    out = [points[0]]
    for p, q in zip(points, points[1:]):
        n = max(2, math.ceil((q - p) / h - 1e-9))
        out += [p + (q - p) * k / n for k in range(1, n + 1)]
    return out


def die_stations(c, first, end, marks, h):
    """Positions along the die: about every h, and at least ARC elements on every rounded corner."""
    a, ys = math.radians(c.alpha), stations([first, 0.0, marks["Lc"], marks["bear1"], end], h)
    for mid, t, slope_in, slope_out in ((0.0, marks["t_in"], BELL, a), (marks["Lc"], marks["t_out"], a, 0.0)):
        if t:
            p, q = mid - t * math.cos(slope_in), mid + t * math.cos(slope_out)
            n = max(ARC, math.ceil((q - p) / h))
            ys = [y for y in ys if y < p - h / 4 or y > q + h / 4] + [p + (q - p) * k / n for k in range(n + 1)]
    return sorted(ys)


def steady_from(c, marks):
    """Pulled length [mm] after which the force is steady: the wire that sat in the die at the start has left it.
    Cone length x (1 + d0^2 / d1^2) / 2, because the wire moves more slowly in the cone, + bearing + 0.3 mm start-up."""
    return (1 + 1 / (1 - c.R / 100)) / 2 * marks["Lc"] + marks["t_out"] + LB + 0.3


def pull_length(c, marks):
    """How far the wire is pulled [mm]: until the force is steady + 40 %, in steps of 0.5 mm, 4 mm to PULL_MAX."""
    return min(PULL_MAX, max(4.0, math.ceil(2 * 1.4 * steady_from(c, marks)) / 2))


def mesh(c, pts, marks, pull):
    """Nodes (r, y), wire elements, die elements, start strain of every wire element and the node sets."""
    h, nr = MESH[c.mesh]
    r0, r1, y_end = D0 / 2, c.d1 / 2, pts[-1][0]

    def r_die(y):
        """Radius of the die surface at y."""
        if y <= pts[0][0]:
            return pts[0][1]
        for (x0, a), (x1, b) in zip(pts, pts[1:]):
            if y <= x1:
                return a + (b - a) * (y - x0) / (x1 - x0)
        return pts[-1][1]

    def r_wire(y):
        """Radius of the wire at the start: the threaded end follows the die, CLR inside it."""
        return r1 - CLR if y > marks["bear1"] else min(r0, r_die(y) - CLR)

    # wire: rows of nodes from the axis to the skin; the pointed end carries the strain of its swaging
    nodes = []

    def node(r, y):
        """Add a node, return its number."""
        nodes.append((r, y))
        return len(nodes)

    ys = stations([-(pull + 3.0), 0.0, marks["Lc"], marks["bear1"], y_end + TAG], h)
    rows = [[node(r_wire(y) * i / nr, y) for i in range(nr + 1)] for y in ys]
    wire = [(a[i], a[i + 1], b[i + 1], b[i]) for a, b in zip(rows, rows[1:]) for i in range(nr)]
    eps = [2 * math.log(r0 / r_wire((p + q) / 2)) if (p + q) / 2 > 0 else 0.0 for p, q in zip(ys, ys[1:])]
    # die: a strip of two rigid elements behind its surface, half as long as the ones of the wire
    dys = die_stations(c, pts[0][0], y_end, marks, h / 2)
    drows = [[node(r_die(y) + DIE_T * t, y) for t in (0.0, 0.5, 1.0)] for y in dys]
    die = [(a[i], a[i + 1], b[i + 1], b[i]) for a, b in zip(drows, drows[1:]) for i in range(2)]
    return dict(nodes=nodes, wire=wire, die=die, eps=[e for e in eps for _ in range(nr)], nr=nr,
                axis=[r[0] for r in rows], tip=rows[-1], die_line=[(y, r_die(y)) for y in dys])


def fracture_strain(eta):
    """Fracture strain at the stress triaxiality eta; none under compression below eta = -1/3 (50 = never)."""
    a, b, c = FRACTURE
    return 50.0 if eta < -1 / 3 - 1e-9 else min(50.0, a * math.exp(-b * eta) + c)


def keyword(c, m, pull, stop=True):
    """The text of the .k file."""
    t_end = end_time(pull)
    ha = hand(c)
    flow = "\n".join(f"{i / 1000:>20.6f}{kf(i / 1000):>20.4f}" for i in range(round(EPS_TABLE * 1000) + 1))
    etas = [-2.0, -0.34] + [-1 / 3 + 0.02 * k for k in range(118)]
    frac = "\n".join(f"{e:>20.6f}{fracture_strain(e):>20.6f}" for e in etas)
    dense, fine_dt, dt = 0.0008, 0.025 / SPEED, 0.1 / SPEED     # pictures: every 0.025 mm at first, later 0.1 mm
    tested = f"$ the tensile test ends at eps_p = {EPS_TEST:g}, then extrapolated\n" if EPS_TEST else ""
    torn = "" if not stop else f"""*TERMINATION_DELETED_SHELLS
$ stop when a whole cross-section of the wire ({m['nr']} elements) is deleted: the wire is torn
$#     pid       nds
{f10(1, m['nr'])}
"""
    text = f"""*KEYWORD
*TITLE
{c.name}: {D0:g} -> {c.d1:.3f} mm, R {c.R:.1f} %, alpha {c.alpha:g} deg, {c.mesh} mesh
$ ==============================================================================
$  WIRE DRAWING IN ONE PASS                 LS-DYNA, 2D axisymmetric, explicit
$ ==============================================================================
$  Source       written by step2_model.py from die_profile.csv and inputs.ini
$  Units        mm, s, t, N, MPa
$  Axes         X = radius, Y = wire axis = symmetry axis, y = 0: start of cone
$  Movement     the die is fixed, the wire is pulled in +Y
$  Die          {D0:g} -> {c.d1:.3f} mm, half-angle {c.alpha:g} deg, bearing {LB:g} mm,
$               entry radius {c.r_in:g} mm, exit radius {c.r_out:g} mm
$  Forces       rcforc is per radian: drawing force = Y-force x 2 pi
$  Hand check   Siebel: {ha['force']:.0f} N needed, wire strength {ha['capacity']:.0f} N,
$               load {ha['ratio']:.2f} -> {ha['verdict']}
$  Sections     1 control   2 output   3 wire: material, fracture   4 die
$               5 contact, axis, pull   6 mesh   7 start state of the pointed end
$ ==============================================================================
$
$ ---- 1  CONTROL --------------------------------------------------------------
*CONTROL_TERMINATION
$#  endtim    endcyc     dtmin    endeng    endmas
{f10(f"{t_end:.6f}", 0, 0.0, 0.0, 0.0)}
{torn}*CONTROL_TIMESTEP
$#  dtinit    tssfac      isdo    tslimt     dt2ms      lctm     erode     ms1st   (no mass scaling)
{f10(0.0, 0.9, 0, 0.0, 0.0, 0, 0, 0)}
*CONTROL_ENERGY
$#    hgen      rwen    slnten     rylen
{f10(2, 2, 2, 2)}
*CONTROL_SOLUTION
$ lcint = number of points of the flow curve table: every point is kept
$#    soln       nlq     isnan     lcint
{f10(0, 0, 0, round(EPS_TABLE * 1000) + 1)}
$
$ ---- 2  OUTPUT ---------------------------------------------------------------
*DATABASE_BINARY_D3PLOT
$#      dt      lcdt   (lcdt = curve 3: time between two pictures)
{f10(f"{dt:.3e}", 3)}
*DEFINE_CURVE
$ time between two pictures: {fine_dt * SPEED:g} mm of pull at first (a break comes early), later {dt * SPEED:g} mm
{f10(3)}
{0.0:>20.6f}{fine_dt:>20.4e}
{dense:>20.6f}{fine_dt:>20.4e}
{dense + 1e-6:>20.6f}{dt:>20.4e}
{10 * t_end:>20.6f}{dt:>20.4e}
*DATABASE_EXTENT_BINARY
$ per element: stresses, plastic strain, {N_HIS} history variables (the last one = GISSMO damage D)
$#   neiph     neips    maxint    strflg    sigflg    epsflg    rltflg    engflg
{f10(0, N_HIS, 1, 0, 1, 1, 2, 2)}
$#  cmpflg    ieverp    beamip     dcomp      shge     stssz    n3thdt   ialemat
{f10(0, 0, 0, 1, 1, 1, 2, 1)}
*DATABASE_RCFORC
$ contact force, every 0.01 mm of pull
{f10(f"{0.01 / SPEED:.3e}", 1)}
*DATABASE_GLSTAT
{f10(f"{0.01 / SPEED:.3e}", 1)}
$
$ ---- 3  WIRE: ELEMENTS, MATERIAL, FRACTURE -----------------------------------
*PART
WIRE
$#     pid     secid       mid
{f10(1, 1, 1)}
*SECTION_SHELL
$#   secid    elform      shrf       nip     propt   (elform 15 = axisymmetric, volume weighted)
{f10(1, 15, 1.0, 2, 1.0)}
{f10(1.0, 1.0, 1.0, 1.0)}
*MAT_PIECEWISE_LINEAR_PLASTICITY
$ {MATERIAL}
$ Swift: kf = {K:.2f} ({EPS0:.6g} + eps_p)^{N:g} MPa up to eps_p = {SAT:g},
$        beyond it a straight line, + {SLOPE:g} MPa per unit strain
{tested}$#     mid        ro         e        pr      sigy      etan
{f10(1, f"{RHO:.2e}", E, NU, f"{YIELD:.2f}", 0.0)}
$#       c         p      lcss
{f10(0.0, 0.0, 1)}
{f10(*[0.0] * 8)}
{f10(*[0.0] * 8)}
*DEFINE_CURVE
$ flow curve: plastic strain -> flow stress [MPa], every 0.001
{f10(1)}
{flow}
*MAT_ADD_DAMAGE_GISSMO
$ ductile fracture: eps_f = {FRACTURE[0]:g} exp(-{FRACTURE[1]:g} eta) + {FRACTURE[2]:g}, at most 50
$ none below eta = -1/3; an element is deleted at damage D = 1
$#     mid   (empty)      dtyp     refsz    numfip
{f10(1, "", 1, 0.0, 1.0)}
$#   lcsdg     ecrit    dmgexp     dcrit    fadexp
{f10(10, 0.0, 1.0, 0.9, 1.0)}
$#   lcsrs      shrf     biaxf    lcdlim   midfail     hisvn      soft     lp2bi
{f10(*[0.0] * 8)}
*DEFINE_CURVE
$ fracture strain against the stress triaxiality eta = mean stress / von Mises stress
{f10(10)}
{frac}
$
$ ---- 4  DIE: RIGID, FIXED ----------------------------------------------------
*PART
DIE
{f10(2, 2, 2)}
*SECTION_SHELL
{f10(2, 15, 1.0, 2, 1.0)}
{f10(1.0, 1.0, 1.0, 1.0)}
*MAT_RIGID
$#     mid        ro         e        pr
{f10(2, "1.50e-08", 600000.0, 0.22)}
$#     cmo      con1      con2
{f10(1.0, 7, 7)}
{f10(*[0.0] * 6)}
$
$ ---- 5  CONTACT, WIRE AXIS, PULL ---------------------------------------------
*SET_PART_LIST
{f10(1)}
{f10(1)}
*SET_PART_LIST
{f10(2)}
{f10(2)}
*CONTACT_2D_AUTOMATIC_SURFACE_TO_SURFACE
$#   surfa     surfb     sfact      freq        fs        fd        dc
{f10(1, 2, 1.0, 1, MU, MU, 0.0)}
$#  tbirth    tdeath
{f10(0.0, "1.0e+20")}
$#      vc       vdc       ipf     slide    istiff   (ipf 1: no creeping of the wire into the die)
{f10(0.0, 10.0, 1, 0, 0)}
*SET_NODE_LIST
$ wire axis: no radial movement
{f10(1)}
{id_list(m['axis'])}
*BOUNDARY_SPC_SET
$#    nsid       cid      dofx      dofy
{f10(1, 0, 1, 0, 0, 0, 0, 0)}
*SET_NODE_LIST
$ wire end: pulled
{f10(2)}
{id_list(m['tip'])}
*BOUNDARY_PRESCRIBED_MOTION_SET
$#    nsid       dof       vad      lcid        sf   (velocity in y)
{f10(2, 2, 0, 2, SPEED)}
*DEFINE_CURVE
$ pulling speed: ramp, then constant (x {SPEED:g} mm/s)
{f10(2)}
{0.0:>20.6f}{0.0:>20.4f}
{RAMP:>20.6f}{1.0:>20.4f}
{10 * t_end:>20.6f}{1.0:>20.4f}
$
$ ---- 6  MESH: NODES AND ELEMENTS (part 1 = wire, part 2 = die) ---------------
*NODE
"""
    out = [text.rstrip("\n")]
    out += [f"{i:>8}{x:>16.6f}{y:>16.6f}{0.0:>16.6f}{0:>8}{0:>8}" for i, (x, y) in enumerate(m["nodes"], 1)]
    out.append("*ELEMENT_SHELL")
    out += [f"{i:>8}{pid:>8}" + "".join(f"{n:>8}" for n in el) for i, (pid, el) in
            enumerate([(1, e) for e in m["wire"]] + [(2, e) for e in m["die"]], 1)]
    out.append("$\n$ ---- 7  START STATE: PLASTIC STRAIN OF THE POINTED (SWAGED) END --------------\n"
               "*INITIAL_STRESS_SHELL\n"
               "$#     eid    nplane    nthick     nhisv    ntensr     large\n"
               "$#       t     sigxx     sigyy     sigzz     sigxy     sigyz     sigzx       eps")
    out += [f10(i, 1, 1, 0, 0, 0, 0, 0) + "\n" + f10(*[0.0] * 7, f"{e:.6f}")
            for i, e in enumerate(m["eps"], 1) if e > 0]
    return "\n".join(out + ["*END\n"])


def picture(m, path):
    """start.png: the start position, coloured by the start strain; both halves of the section."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    fig, ax = plt.subplots(figsize=(6.3, 4.2), dpi=130)
    y, r = (np.array(v) for v in zip(*m["die_line"]))
    for side in (1, -1):
        pc = PolyCollection([[(m["nodes"][n - 1][1], side * m["nodes"][n - 1][0]) for n in e] for e in m["wire"]],
                            array=m["eps"], cmap="YlOrRd", edgecolors="#00000022", linewidths=0.2)
        pc.set_clim(0, max(m["eps"]))
        ax.add_collection(pc)
        ax.fill_between(y, side * r, side * (r + DIE_T), color="#a5acb6", lw=0)
    ax.set(xlim=(-4, y[-1] + TAG + 0.3), ylim=(-r.max() - DIE_T, r.max() + DIE_T))
    ax.set_xlabel("Position along the wire  y  [mm]", fontsize=12)
    ax.set_ylabel("Radius  r  [mm]", fontsize=12)
    ax.set_aspect("equal")
    ax.spines[["top", "right"]].set_visible(False)
    fig.colorbar(pc, ax=ax, fraction=0.03, pad=0.02).set_label("Strain at the start  [-]", fontsize=12)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def build(c, log=print):
    """Write the model of case c into its run folder. Returns the .k path."""
    _, pts = read_profile(c.folder / "die_profile.csv")        # the die as Grasshopper drew it
    twin, marks = profile(c)                                   # the same die from the equations: a check
    if off_profile(pts, twin) > 0.002 or off_profile(twin, pts) > 0.002:
        raise RuntimeError(f"{c.name}: the Grasshopper die differs from the die equations by more than 2 um")
    pull = pull_length(c, marks)
    m = mesh(c, pts, marks, pull)
    k = c.folder / f"{c.name}.k"
    text = keyword(c, m, pull)
    if "\n\n" in text:
        raise RuntimeError("blank line in the keyword file (LS-DYNA would read it as a card of zeros)")
    k.write_text(text)
    (c.folder / "inputs.json").write_text(json.dumps(
        {**c.inputs(), "pull": pull, "steady_from": round(steady_from(c, marks), 3), "marks": marks}, indent=1))
    picture(m, c.folder / "start.png")
    log(f"{k.name}: {len(m['wire'])} wire + {len(m['die'])} die elements, pull {pull:g} mm")
    return k
