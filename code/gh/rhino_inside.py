#! python3
"""
rhino_inside.py - runs INSIDE Rhino 9 (step1_rhino.py starts it, not by hand).

For every die of the job: the sliders of gh/die.gh are set, 'export' is switched on, Grasshopper computes: its script
writes die_profile.csv and die.stp. Then Rhino shows the die cut open and saves die.png and die.3dm.
die.gh is opened in memory only and never saved.

Step by step ("stay" in the job): a copy of die.gh is open in the Grasshopper window. The same happens there, then Rhino
stays open: every slider can be moved by hand and the die follows. What is exported then goes to <run folder>/exports.
"""
import ctypes
import json
import math
import os
import traceback

import Rhino
import System

G = Rhino.Geometry
lines, doc, rdoc = [], None, Rhino.RhinoDoc.ActiveDoc
with open(os.environ["DIE_JOB"]) as fh:
    job = json.load(fh)


def real(o):
    """The object itself (Rhino hands some Grasshopper objects out as a bare interface)."""
    return getattr(o, "__implementation__", o)


def number(x):
    """A .NET number as a Python number."""
    return float(System.Convert.ToDouble(x))


def cut_open(curve, d):
    """The die and the wire in it as half bodies, cut along the wire axis."""
    axis = G.Line(G.Point3d(0, 0, 0), G.Point3d(1, 0, 0))
    box = curve.GetBoundingBox(True)
    top = box.Max.Y + 0.4                                       # outer radius of the drawn die body
    a, b = curve.PointAtStart, curve.PointAtEnd
    body = G.Curve.JoinCurves([curve, G.PolylineCurve([b, G.Point3d(b.X, top, 0), G.Point3d(a.X, top, 0), a])])[0]
    s = d["sliders"]
    r0 = s["d0"] / 2.0
    r1 = r0 * math.sqrt(1 - s["R"] / 100.0)
    lc = (r0 - r1) / math.tan(math.radians(s["alpha"]))
    wire = G.PolylineCurve([G.Point3d(box.Min.X - 2, 0, 0), G.Point3d(box.Min.X - 2, r0, 0), G.Point3d(0, r0, 0),
                            G.Point3d(lc, r1, 0), G.Point3d(box.Max.X + 2, r1, 0), G.Point3d(box.Max.X + 2, 0, 0)])
    out = []
    for c in (body, wire):
        brep = G.RevSurface.Create(c, axis, math.pi, 2 * math.pi).ToBrep()
        out.append(brep.CapPlanarHoles(0.001) or brep)
    return out


def picture(d, curve):
    """die.png (seen from above the cut face, pull to the right) and die.3dm."""
    ids = []
    for brep, rgb in zip(cut_open(curve, d), ((150, 165, 185), (224, 145, 95))):
        look = Rhino.DocObjects.ObjectAttributes()
        look.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject
        look.ObjectColor = System.Drawing.Color.FromArgb(*rgb)
        ids.append(rdoc.Objects.AddBrep(brep, look))
    view = rdoc.Views.Find("Perspective", False) or rdoc.Views.ActiveView
    rdoc.Views.ActiveView = view
    for m in Rhino.Display.DisplayModeDescription.GetDisplayModes():
        if m.EnglishName == "Shaded":
            view.ActiveViewport.DisplayMode = m
    box = rdoc.Objects.FindId(ids[0]).Geometry.GetBoundingBox(True)
    box.Union(rdoc.Objects.FindId(ids[1]).Geometry.GetBoundingBox(True))
    view.ActiveViewport.SetCameraLocations(box.Center, box.Center + G.Vector3d(0.0, -4.5, 6.0))
    view.ActiveViewport.ZoomBoundingBox(box)
    view.Redraw()
    Rhino.RhinoApp.Wait()
    shot = Rhino.Display.ViewCapture()
    shot.Width, shot.Height, shot.ScaleScreenItems = 1200, 640, False
    shot.DrawAxes = shot.DrawGrid = shot.DrawGridAxes = False
    bmp = shot.CaptureToBitmap(view)
    if bmp is not None:
        bmp.Save(os.path.join(d["folder"], "die.png"), System.Drawing.Imaging.ImageFormat.Png)
    opts = Rhino.FileIO.FileWriteOptions()
    opts.SuppressDialogBoxes = True
    rdoc.Write3dmFile(os.path.join(d["folder"], "die.3dm"), opts)
    for i in ids:
        rdoc.Objects.Delete(i, True)


def side_by_side(gh_doc):
    """Step by step: Grasshopper with all sliders on the left half of the screen, Rhino with the die on the right."""
    import System.Windows.Forms as Forms
    for form in list(Forms.Application.OpenForms):
        if form.Text.startswith("Getting started"):
            form.Close()
    area = Forms.Screen.PrimaryScreen.WorkingArea
    half = area.Width * 56 // 100
    editor, canvas = Grasshopper.Instances.DocumentEditor, Grasshopper.Instances.ActiveCanvas
    editor.WindowState = Forms.FormWindowState.Normal
    editor.SetBounds(area.X, area.Y, half, area.Height)
    main = System.IntPtr(Rhino.RhinoApp.MainWindowHandle())
    user32 = ctypes.windll.user32
    user32.ShowWindow(ctypes.c_void_p(main.ToInt64()), 9)
    user32.MoveWindow(ctypes.c_void_p(main.ToInt64()), area.X + half, area.Y, area.Width - half, area.Height, True)
    rdoc.Views.ActiveView.Maximized = True
    box = [real(o).Attributes.Bounds for o in gh_doc.Objects]
    x0, y0 = min(b.Left for b in box), min(b.Top for b in box)
    x1, y1 = max(b.Right for b in box), max(b.Bottom for b in box)
    canvas.Viewport.Zoom = min(2.0, 0.92 * canvas.Width / (x1 - x0), 0.92 * canvas.Height / (y1 - y0))
    canvas.Viewport.MidPoint = System.Drawing.PointF((x0 + x1) / 2, (y0 + y1) / 2)
    canvas.Refresh()


stay = job.get("stay", False)
try:
    Rhino.RhinoApp.GetPlugInObject("Grasshopper")
    import Grasshopper
    if stay:
        doc = Grasshopper.Instances.ActiveCanvas.Document       # Rhino was started with this file in Grasshopper
        doc.PreviewMode = Grasshopper.Kernel.GH_PreviewMode.Disabled                        # not in the picture
    else:
        io = Grasshopper.Kernel.GH_DocumentIO()
        if not io.Open(job["gh"]):
            raise RuntimeError("cannot open " + job["gh"])
        doc = io.Document
    objs = [real(o) for o in doc.Objects]
    slider = {o.NickName: o for o in objs if o.GetType().Name == "GH_NumberSlider"}
    export = [o for o in objs if o.GetType().Name == "GH_BooleanToggle" and o.NickName == "export"][0]
    script = [o for o in objs if o.GetType().Name == "Python3Component"][0]
    result = {p.NickName: p for p in script.Params.Output}
    for d in job["dies"]:
        doc.Enabled = False                                     # no computing while the sliders move
        for name, v in d["sliders"].items():
            s = slider[name]
            if not number(s.Slider.Minimum) <= v <= number(s.Slider.Maximum):
                raise RuntimeError("%s = %g is outside its slider" % (name, v))
            s.SetSliderValue(System.Decimal(float(v)))          # <- THE SLIDER MOVES
            if abs(number(s.CurrentValue) - v) > 1e-9:
                raise RuntimeError("slider %s took %g instead of %g" % (name, number(s.CurrentValue), v))
        System.Environment.SetEnvironmentVariable("DIE_EXPORT_DIR", d["folder"])
        export.Value = True
        doc.Enabled = True
        doc.NewSolution(True)                                   # <- GRASSHOPPER COMPUTES AND EXPORTS
        errors = list(script.RuntimeMessages(Grasshopper.Kernel.GH_RuntimeMessageLevel.Error))
        if errors:
            raise RuntimeError(d["name"] + ": " + " | ".join(str(e) for e in errors))
        picture(d, list(result["profile"].VolatileData.AllData(True))[0].ScriptVariable())
        lines.append(d["name"] + ": drawn")
    lines.insert(0, "ok")
except Exception:
    lines = ["failed"] + lines + [traceback.format_exc()]
finally:
    if stay and doc is not None:
        System.Environment.SetEnvironmentVariable("DIE_EXPORT_DIR", None)
        export.Value = False                                    # moving a slider by hand exports nothing
        doc.PreviewMode = Grasshopper.Kernel.GH_PreviewMode.Shaded
        doc.NewSolution(True)
        try:
            side_by_side(doc)
        except Exception:
            lines.append("windows not arranged: " + traceback.format_exc())       # only the look, the die is right
    elif doc is not None:
        doc.Enabled = False
        doc.Dispose()                                           # closed without saving
    rdoc.Modified = False
    with open(job["report"], "w") as fh:
        fh.write("\n".join(lines) + "\n")
    if not stay:
        Rhino.RhinoApp.Exit()
