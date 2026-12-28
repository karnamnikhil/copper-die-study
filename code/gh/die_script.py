# =====================================================================================================
#  THE DIE - script of the Python component in die.gh (this file is a readable copy of it)
#
#  sliders (inputs)
#    d0      wire before the die [mm]
#    R       area reduction in this die [%]       R = 1 - (d1 / d0)^2
#    alpha   half-angle of the reduction cone [deg]
#    Lb      straight bearing length [mm]
#    r_in    entry radius: rounds the corner funnel -> cone [mm]      (0 = sharp corner)
#    r_out   exit radius: rounds the corner cone -> bearing [mm]      (0 = sharp corner)
#    export  True = write die_profile.csv + die.stp (into gh/exports, or where the automatic run asks for)
#  outputs
#    profile the profile curve, die the 3D die surface, info the sizes
# =====================================================================================================
import math
import os

import Rhino
import Rhino.Geometry as rg
import System

ENTRY_LEN, ENTRY_RISE = 2.0, 1.0        # entry funnel [mm]
EXIT_LEN, EXIT_RISE = 1.0, 0.5          # exit relief [mm]

# ---- 1. SLIDERS -> SIZES
d0, R, alpha, Lb = float(d0), float(R), float(alpha), float(Lb)          # noqa: F821
r_in, r_out = float(r_in or 0), float(r_out or 0)                        # noqa: F821
a = math.radians(alpha)                              # <- slider alpha
r0 = d0 / 2.0                                        # <- slider d0
r1 = r0 * math.sqrt(1.0 - R / 100.0)                 # <- slider R: radius of the drawn wire
Lc = (r0 - r1) / math.tan(a)                         # cone length
bell = math.atan(ENTRY_RISE / ENTRY_LEN)             # slope of the funnel
t_in = r_in * math.tan((bell - a) / 2.0)             # length each radius takes from the cone
t_out = r_out * math.tan(a / 2.0)
if t_in + t_out > Lc / math.cos(a):
    raise ValueError("radii too large: they need %.2f mm, the cone has %.2f mm" % (t_in + t_out, Lc / math.cos(a)))

# ---- 2. SIZES -> CORNER POINTS (x along the wire, y = radius)
b0 = Lc + t_out                                      # the bearing keeps its full length after the rounded corner
P1 = rg.Point3d(-ENTRY_LEN, r0 + ENTRY_RISE, 0)      # funnel start
P2 = rg.Point3d(0, r0, 0)                            # funnel -> cone
P3 = rg.Point3d(Lc, r1, 0)                           # cone -> bearing
P4 = rg.Point3d(b0 + Lb, r1, 0)                      # bearing end
P5 = rg.Point3d(b0 + Lb + EXIT_LEN, r1 + EXIT_RISE, 0)


# ---- 3. POINTS -> PROFILE CURVE (corners rounded by the radii)
def corner(A, B, C, rad):
    """(end of the line A-B, arc or None, start of the line B-C)"""
    if rad <= 0:
        return B, None, B
    u, v = B - A, C - B
    u.Unitize()
    v.Unitize()
    t = rad * math.tan(math.acos(max(-1.0, min(1.0, u * v))) / 2.0)
    return B - u * t, rg.ArcCurve(rg.Arc(B - u * t, u, B + v * t)), B + v * t


e1, arc_in, s1 = corner(P1, P2, P3, r_in)
e2, arc_out, s2 = corner(P2, P3, P4, r_out)
pieces = [rg.LineCurve(P1, e1), arc_in, rg.LineCurve(s1, e2), arc_out, rg.LineCurve(s2, P4), rg.LineCurve(P4, P5)]
profile = rg.Curve.JoinCurves([p for p in pieces if p is not None])[0]

# ---- 4. PROFILE -> 3D DIE (turned round the wire axis)
die = rg.RevSurface.Create(profile, rg.Line(rg.Point3d(0, 0, 0), rg.Point3d(1, 0, 0)))

info = "d0 %.3f -> d1 %.4f mm   R %.2f %%\nalpha %g deg   cone %.3f mm   bearing %g mm\nr_in %g   r_out %g mm" % (
    d0, 2 * r1, R, alpha, Lc, Lb, r_in, r_out)

# ---- 5. EXPORT: the profile (csv) for LS-DYNA, the 3D die (STEP) for CAD
if export:                                                               # noqa: F821
    folder = System.Environment.GetEnvironmentVariable("DIE_EXPORT_DIR")      # set by the automatic run
    if not folder:
        folder = os.path.join(os.path.dirname(ghenv.Component.OnPingDocument().FilePath), "exports")   # noqa: F821
    if not os.path.isdir(folder):
        os.makedirs(folder)
    pts = []
    for p in pieces:                                 # lines: their ends; arcs: a point every 0.01 mm
        if p is None:
            continue
        n = 1 if isinstance(p, rg.LineCurve) else max(4, int(math.ceil(p.GetLength() / 0.01)))
        q = [p.PointAt(p.Domain.ParameterAt(float(k) / n)) for k in range(n + 1)]
        pts += q if not pts else q[1:]
    with open(os.path.join(folder, "die_profile.csv"), "w") as f:
        f.write("# d0=%g R=%.10g alpha=%g Lb=%g r_in=%g r_out=%g\nx_mm,r_mm\n" % (d0, R, alpha, Lb, r_in, r_out))
        f.write("".join("%.6f,%.6f\n" % (p.X, p.Y) for p in pts))
    step = os.path.join(folder, "die.stp")
    tmp = Rhino.RhinoDoc.CreateHeadless(None)
    tmp.ModelUnitSystem = Rhino.UnitSystem.Millimeters
    tmp.Objects.AddSurface(die)
    ok = tmp.Export(step)
    tmp.Dispose()
    info += "\nexported to " + folder + ("" if ok else "   (STEP failed)")
print(info)
