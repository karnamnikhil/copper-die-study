"""
window.py - the window of the tool (START.bat).

    left     the sequence: which step is running. A click on a box = only this step of the die, by hand: its program
             stays open with the result. Below: the whole study; stop
    pages    This die            the inputs of one die, its numbers, then one topic per question: picture, plot, text
             Real tests          is the model right? nine published drawing tests, measured and simulated
             LS-OPT              the loop in five cards that show where it is; what it found; the original plots of
                                 LS-OPT with their meaning and limitation; the test of its surface with new dies
             Compare dies        all runs, up to four side by side; at first one reduction at every angle
             Smallest diameter   the cross-check on another way
             Log

The work is done by chain.py in its own process. The window only starts it and follows results/log.txt, so it can be
closed and opened again while a run goes on.

    follow_loop               where the LS-OPT loop is, read from the lines of the log
    Picture, Card, Stage      a picture that fits its space; a white card around it; several cards side by side
    Window                    parts of the window, pages, inputs, start and stop, following the run, results, files
"""
import contextlib
import ctypes
import msvcrt
import os
import re
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageSequence, ImageTk

try:
    import common
    from checks import checkpoints, real_tests
    from common import (ANGLES, CODE, D0, D_GOAL, FILLETS, INPUTS, LB, LSOPT, MATERIAL, MIDDLE, MU, RESULTS, RUNS, SAFE,
                        STEP_EXIT, Case, hand, hand_limit, program, short)
    from optimisation import exit_search, lsopt_link, lsopt_plots, lsopt_viewer
    from steps import step5_results
    from steps.step5_results import CAPTION, TOPICS
except ValueError as err:                                               # a mistake in inputs.ini: say it in a window
    tk.Tk().withdraw()
    messagebox.showerror("Mistake in the inputs", str(err))
    raise SystemExit(1) from None

FONT = "Segoe UI"
WHITE, BAR, SIDE, LINE, INK, SOFT = "#ffffff", "#eef2f7", "#f7f8fa", "#d5dbe2", "#22262b", "#5d6671"
PAGE = "#f4f6f9"                                                        # behind the white cards
OK, WARN, BAD, RUN = "#0a8f20", "#b97700", "#dc3c3d", "#257de0"
GREY = "#9aa3ad"                                                        # a line that is not active
BOX = {"todo": ("#eceff2", "#c5ccd4", SOFT), "run": ("#dceafc", RUN, RUN), "done": ("#e4f5e7", OK, OK),
       "warn": ("#fff1cc", "#e0a100", WARN), "fail": ("#fde4e4", BAD, BAD)}               # fill, border, text
STEPS = (("1  Die", "Rhino + Grasshopper"), ("2  Model", "LS-DYNA .k file"), ("3  Simulation", "LS-DYNA"),
         ("4  Pictures, plots", "LS-PrePost"), ("5  Results", "numbers + report"))
HAND = "by hand: click a box = only this step"                          # under the heading THE LOOP, if nothing runs
HELP = (                                                # after step 1, 2 ... by hand: what it did, what to look at
    "Rhino and Grasshopper are open with this die. The sliders d0, R, alpha, Lb, r_in, r_out are set; the script "
    "draws the contour and turns it round the wire axis.\n\nTry it: move a slider, the die follows. Double click the "
    "script to read it. It is a copy, nothing can break.\n\nFiles: die_profile.csv (contour for LS-DYNA), die.stp.",
    "Python has read die_profile.csv and written the .k file. It is open in Notepad, in sections with comments: "
    "1 control, 2 output, 3 wire (material, fracture), 4 die, 5 contact and pull, 6 mesh, 7 start state.\n\n"
    "LS-PrePost shows its mesh: the wire waits in front of the cone, its pointed end is already threaded through the "
    "rigid die.",
    "LS-DYNA has pulled the wire. Its window shows the time t and the time step dt. At the end stands 'N o r m a l  "
    "t e r m i n a t i o n' = it ended well.\n\nFiles: d3plot (pictures over time), rcforc (contact force), glstat "
    "(energies).",
    "LS-PrePost is open with the pull. ▶ in its small window 'Animate': the wire moves. Post > FriComp: other stresses "
    "and strains.\n\nThe pictures on the left were made by LS-PrePost in the same way, automatically.")
STUDY = (f"{len(real_tests.TESTS)} real tests: is the model right?", f"{D0:g} → {D_GOAL:g} mm: does it break?",
         f"light pass at {', '.join(f'{a:g}' for a in ANGLES)}°",
         "LS-OPT loop: largest reduction", "final die, fine mesh", f"{checkpoints.COUNT} new dies test LS-OPT")
SHOW = {1: "Die and model", 2: "Die and model", 4: "Overview", 5: "Overview"}              # the topic after each step
CARDS = (                   # the loop of LS-OPT: title, small line, box in the LS-OPT window, explanation
    ("1  Choose dies", f"{LSOPT['dies'][0]:.0f} per round", "Setup, Sampling dies",
     "LS-OPT may change four numbers: reduction, die angle, entry radius, exit radius. It places the dies of a round "
     "as far apart as possible, so that a few dies tell as much as possible."),
    ("2  Test each die", "the five steps on the left", "die",
     "Every die runs through the five steps on the left. LS-OPT gets back four numbers: load (must stay below the "
     "limit), contact pressure, force and uniformity U."),
    ("3  Learn", "kriging: a smooth surface", "Build Metamodels",
     "Kriging: the tested dies stand like nails, LS-OPT stretches a smooth skin over them. Close to a nail the skin is "
     "reliable, far away it is a guess. So it can estimate every die without a simulation."),
    ("4  Find the best", f"load ≤ {100 * SAFE:g} %", "Optimization",
     f"On this skin it looks for {lsopt_link.goal_text()}. The load must stay below the limit. That takes a second and "
     "no simulation."),
    ("5  Search closer", f"up to {LSOPT['rounds'][0]:.0f} rounds", "Termination, Domain reduction",
     "The predicted best die is tested first in the next round: an honest check of the guess. The other dies lie "
     "closer around it. After the last round the fine mesh settles the exact diameter."))
LOOKS = ("Overview", *lsopt_viewer.VIEWS, "Checkpoints")                                   # of the page LS-OPT
GROUPS = {"Limit": "Question:", "Answer": "Result:", "Trust": "Proof:"}                    # their story
VIEWS = {"Curves": (), "Strain": (("", "strain"),),                                        # of the page Compare dies
         "Stress": (("von Mises", "vonmises"), ("axial", "axial"), ("radial", "radial")), "Breaking limit": ()}
D1_LIST = ["1.0", "1.5", "1.7", "1.75", "1.8", "1.85", "1.9", "1.95", "2.0", "2.05", "2.1", "2.2"]
# lines of the log after which there are new pictures
NEWS = ("LS-OPT: up to", "LS-OPT gets back", "LS-OPT has learned", "LS-OPT Viewer", "CHECKPOINTS", "REAL TEST")
LOG, LOCK = RESULTS / "log.txt", RESULTS / "running.lock"
HIDE = subprocess.CREATE_NO_WINDOW


def running():
    """The process id of the chain that is running now, else None (the chain holds a lock on its file)."""
    try:
        with open(LOCK, "r+") as f:
            f.seek(1000)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                f.seek(1000)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                return None
            except OSError:
                f.seek(0)
                return int(f.read().strip() or 0) or None
    except (OSError, ValueError):
        return None


def follow_loop(text, now):
    """Where the LS-OPT loop is after this line of the log: (card 0 to 4, its small line, round); None = it does not
    run. now = where it was before this line."""
    if m := re.match(r"LS-OPT round (\d+), die (\d+) of (\d+)", text):
        return 1, f"die {m[2]} of {m[3]}", int(m[1])
    if text.startswith("LS-OPT: up to"):
        return 0, "choosing the dies", 1
    if text.startswith("LS-OPT gets back") and now and now[0] == 1:
        k, of = re.findall(r"\d+", now[1])
        return (2, "learning from this round", now[2]) if k == of else now
    if m := re.match(r"LS-OPT has learned from round (\d+)", text):        # another round follows at once, or none
        return 4, "last test: the best die", int(m[1])
    if text.startswith("FINAL DIE"):
        return 4, "final die, fine mesh", now[2] if now else 0
    return None if text.startswith(("DONE", "STOPPED", "CHECKPOINTS")) else now


def on_battery():
    """True if the computer is not plugged in: the processor then runs at about half speed."""
    status = (ctypes.c_byte * 12)()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(status)) and status[0] == 0


def span(v):
    """A setting of [lsopt] in words: one value is fixed, two are a range, more are the only values allowed."""
    return f"{v[0]:g} (fixed)" if len(v) == 1 else f"{v[0]:g} to {v[1]:g}" if len(v) == 2 else ", ".join(
        f"{x:g}" for x in v)


class Picture(tk.Label):
    """Shows a picture or an animation, fitted into its space."""
    def __init__(self, parent, **kw):
        """An empty place for a picture."""
        super().__init__(parent, bg=WHITE, anchor="center", **kw)
        self.path, self.frames, self.job, self.k, self.wait = None, [], None, 0, None
        self.bind("<Configure>", lambda _: self.later())
        self.bind("<Destroy>", lambda _: [self.after_cancel(j) for j in (self.job, self.wait) if j])

    def later(self):
        """Draw once when the size no longer changes."""
        if self.wait:
            self.after_cancel(self.wait)
        self.wait = self.after(60, self.draw)

    def show(self, path):
        """Show this file, None = nothing."""
        self.path = path
        self.draw()

    def draw(self):
        """Read the file and fit it into the space there is now."""
        self.wait = None
        if self.job:
            self.after_cancel(self.job)
            self.job = None
        w, h = self.winfo_width() - 8, self.winfo_height() - 8
        if not self.path or w < 50 or h < 50:
            self.config(image="")
            return
        try:
            with Image.open(self.path) as im:
                pages = [(q.convert("RGB"), q.info.get("duration", 160)) for q in ImageSequence.Iterator(im)]
            f = min(w / pages[0][0].width, h / pages[0][0].height, 1.6)
            size = (max(1, round(pages[0][0].width * f)), max(1, round(pages[0][0].height * f)))
            self.frames = [(ImageTk.PhotoImage(q.resize(size, Image.LANCZOS)), ms) for q, ms in pages]
        except OSError:                                                    # the file is just being written
            self.config(image="")
            return
        self.k = 0
        self.step()

    def step(self):
        """The next picture of an animation."""
        image, ms = self.frames[self.k]
        self.config(image=image)
        if len(self.frames) > 1:
            self.k = (self.k + 1) % len(self.frames)
            self.job = self.after(int(ms), self.step)


class Card(tk.Frame):
    """A white card: heading, a line of text, a picture, its limitation. Small names on the right change between several
    pictures."""
    def __init__(self, stage, files, note, key, limit):
        """files = [(heading, small name, path), ...], a picture with its own note and limitation has them as fourth and
        fifth entry; note = line of text; limit = what the picture cannot say; key: see Stage.add."""
        n = stage.n
        super().__init__(stage, bg=WHITE, highlightthickness=1, highlightbackground=LINE)
        self.files, self.key, self.names = files, key, []
        line = tk.Frame(self, bg=WHITE)
        line.pack(fill="x", padx=n(10), pady=(n(5), 0))
        self.head = tk.Label(line, bg=WHITE, fg=INK, font=(FONT, 11, "bold"), anchor="w")
        self.head.pack(side="left")
        self.head.bind("<Button-1>", lambda _: stage.alone(self))
        for k, file in enumerate(files if len(files) > 1 else ()):
            q = tk.Label(line, text=file[1], bg=WHITE, cursor="hand2")
            q.bind("<Button-1>", lambda _, k=k: stage.choose(key, k))
            self.names.append(q)
        for q in reversed(self.names):
            q.pack(side="right", padx=(n(9), 0))
        self.note, self.limit = (tk.Label(self, text=text, bg=WHITE, fg=c, font=(FONT, 10), justify="left", anchor="w")
                                 for text, c in ((note, INK), (limit, WARN)))
        for q in (self.note, self.limit):
            q.bind("<Configure>", lambda e, q=q: q.config(wraplength=e.width - 4))
        if note:
            self.note.pack(fill="x", padx=n(10))
        if limit:
            self.limit.pack(side="bottom", fill="x", padx=n(10), pady=(0, n(5)))
        if files[0][2]:
            self.pic = Picture(self, cursor="hand2")
            self.pic.pack(fill="both", expand=True)
            self.pic.bind("<Button-1>", lambda _: stage.alone(self))

    def show(self, k=0):
        """Show picture k of this card."""
        heading, _, path, *own = self.files[k]
        self.head.config(text=heading)
        for q, text in zip((self.note, self.limit), own):
            q.config(text=text)
        for i, q in enumerate(self.names):
            q.config(fg=RUN if i == k else SOFT, font=(FONT, 10, "bold" if i == k else "normal"))
        if path:
            self.pic.show(path if Path(path).exists() else None)


class Stage(tk.Frame):
    """Cards side by side. A click on a picture shows its card alone, the next click all of them again."""
    def __init__(self, parent, n, cols=2):
        """n = function that scales pixels, cols = cards in one row."""
        super().__init__(parent, bg=PAGE)
        self.n, self.cols, self.cards, self.picked, self.one = n, cols, [], {}, None

    def clear(self):
        """Take all cards away."""
        for q in self.winfo_children():
            q.destroy()
        self.cards, self.one = [], None

    def add(self, files, note="", key=None, limit=""):
        """A card with the pictures files = [(heading, small name, path), ...]. Cards with the same key change together,
        and the choice is remembered."""
        q = Card(self, files, note, key, limit)
        self.cards.append(q)
        q.show(min(self.picked.get(key, 0), len(files) - 1))
        self.arrange()
        return q

    def say(self, text):
        """A line of text in the place of the cards."""
        self.clear()
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        tk.Label(self, text=text, bg=PAGE, fg=SOFT, font=(FONT, 11)).grid(row=0, column=0)

    def choose(self, key, k):
        """Picture k on every card with this key."""
        self.picked[key] = k
        for q in self.cards:
            if q.key == key:
                q.show(min(k, len(q.files) - 1))

    def alone(self, card):
        """This card alone, or all of them again."""
        self.one = None if self.one else card
        self.arrange()

    def arrange(self):
        """Put the cards into rows of equal size."""
        cols, gap = min(self.cols, len(self.cards)), self.n(6)
        rows = -(-len(self.cards) // cols)
        for i in range(4):
            self.rowconfigure(i, weight=int(i < rows), uniform="r" if i < rows else "")
            self.columnconfigure(i, weight=int(i < cols), uniform="c" if i < cols else "")
        for i, q in enumerate(self.cards):
            y, x = divmod(i, cols)
            if self.one is None:
                q.grid(row=y, column=x, rowspan=1, columnspan=1, sticky="nsew", padx=(gap if x else 0, 0),
                       pady=(gap if y else 0, 0))
            elif q is self.one:
                q.grid(row=0, column=0, rowspan=rows, columnspan=cols, sticky="nsew", padx=0, pady=0)
            else:
                q.grid_remove()


class Window(tk.Tk):
    """The window: sidebar with the loop, six pages, status bar."""
    def __init__(self):
        """Build the window, show the newest run, start following the log."""
        super().__init__()
        self.title("COPPER_DIE_OPT: largest reduction of a copper wire in one pass")
        self.px = self.winfo_fpixels("1i") / 96
        room = min(self.winfo_screenwidth() / self.n(1500), self.winfo_screenheight() / self.n(860))
        if room < 1:                                            # a small screen: everything smaller, so that it fits
            self.px *= room
            self.tk.call("tk", "scaling", self.px * 96 / 72)
        self.geometry(f"{self.n(1360)}x{self.n(860)}")
        self.minsize(self.n(1120), self.n(700))
        self.state("zoomed")
        self.configure(bg=WHITE)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=(FONT, 10), background=WHITE, foreground=INK)
        style.configure("Treeview", rowheight=self.n(26), fieldbackground=WHITE, borderwidth=0)
        style.configure("Small.Treeview", rowheight=self.n(21), font=(FONT, 9))
        style.configure("Small.Treeview.Heading", font=(FONT, 8, "bold"))
        style.configure("Treeview.Heading", font=(FONT, 9, "bold"), background=BAR, foreground=SOFT, relief="flat")
        style.map("Treeview", background=[("selected", "#dceafc")], foreground=[("selected", INK)])
        style.map("TCombobox", fieldbackground=[("readonly", WHITE)], selectbackground=[("readonly", WHITE)],
                  selectforeground=[("readonly", INK)])
        self.option_add("*TCombobox*Listbox.font", (FONT, 10))
        self.pos, self.pid, self.shown, self.lock = 0, None, None, False
        self.steps, self.percent = ["todo"] * 5, ""             # state of the five boxes; percent of the running one
        self.busy_with, self.where = "", ""                     # die and step; what runs now, in a few words
        self.loop, self.rest = None, (None, {}, "", LINE)       # the LS-OPT loop: where it is now; at rest
        self.looking, self.chosen = "Overview", 0               # page LS-OPT: open view, explained card
        self.front, self.stale = "", True                       # page in front; dies must be compared again
        self.result, self.help, self.exact = None, None, None   # numbers of the die; help before that; exact R [%]
        self.start_up, self.redo = True, False                  # log not read yet; results to be read again
        self.told = set()                                       # errors shown already
        self.inputs_of = INPUTS.stat().st_mtime
        self.statusbar()
        self.head()
        self.sidebar()
        self.pages()
        self.from_d1()
        self.refresh(first=True)
        self.after(100, self.follow)

    def n(self, x):
        """x pixels at the scaling of this screen."""
        return round(x * self.px)

    # ------------------------------------------------------------------------------------------- parts
    def button(self, parent, text, command, kind="plain", size=10):
        """A flat button: main (blue), plain or stop (red text)."""
        bg, fg, on = {"main": (RUN, WHITE, "#1c63b7"), "plain": (WHITE, INK, BAR),
                      "stop": (WHITE, BAD, "#fde4e4")}[kind]
        b = tk.Label(parent, text=text, bg=bg, fg=fg, font=(FONT, size, "bold" if kind == "main" else "normal"),
                     padx=self.n(14), pady=self.n(7), cursor="hand2", highlightthickness=1,
                     highlightbackground=RUN if kind == "main" else LINE)
        b.bind("<Button-1>", lambda _: command())
        b.bind("<Enter>", lambda _: b.config(bg=on))
        b.bind("<Leave>", lambda _: b.config(bg=bg))
        return b

    def head(self):
        """The line at the top: title and fixed inputs."""
        f = tk.Frame(self, bg=WHITE)
        f.pack(fill="x", padx=self.n(18), pady=(self.n(10), self.n(6)))
        tk.Label(f, text="Copper wire: largest reduction in one pass", font=(FONT, 15, "bold"), bg=WHITE, fg=INK).pack(
            side="left")
        tk.Label(f, text=f"{MATERIAL.split(',')[0]}   ·   bearing {LB:g} mm   ·   friction {MU:g} (assumed)", bg=WHITE,
                 fg=SOFT, font=(FONT, 10)).pack(side="left", padx=self.n(18), pady=(4, 0))
        self.button(f, "Fixed inputs", lambda: self.open(INPUTS)).pack(side="right")

    def sidebar(self):
        """The loop with its five steps, the whole study, stop."""
        f = tk.Frame(self, bg=SIDE, width=self.n(236))
        f.pack(side="left", fill="y")
        f.pack_propagate(False)
        tk.Label(f, text="THE LOOP", font=(FONT, 12, "bold"), bg=SIDE, fg=INK).pack(
            anchor="w", padx=self.n(18), pady=(self.n(14), 0))
        self.hint = tk.Label(f, text=HAND, bg=SIDE, fg=SOFT, font=(FONT, 9))
        self.hint.pack(anchor="w", padx=self.n(18))
        self.canvas = tk.Canvas(f, bg=SIDE, height=self.n(366), highlightthickness=0)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Button-1>", lambda e: (k := self.box_at(e)) and self.start_step(k))
        self.canvas.bind("<Motion>", lambda e: self.canvas.config(cursor="hand2" if self.box_at(e) else ""))
        self.button(f, "▶  Whole study", self.start_study).pack(fill="x", padx=self.n(16), pady=(self.n(4), 0))
        tk.Label(f, text="\n".join(f"{k}  {q}" for k, q in enumerate(STUDY, 1)), bg=SIDE, fg=SOFT, font=(FONT, 9),
                 justify="left").pack(anchor="w", padx=self.n(18), pady=self.n(4))
        self.button(f, "■  Stop", self.stop, "stop").pack(fill="x", padx=self.n(16), pady=self.n(6))
        self.boxes()

    def box_at(self, e):
        """The number of the step box under the mouse, else None."""
        n = self.n
        return next((i + 1 for i in range(5) if n(16) <= e.x <= n(188) and 0 <= e.y - n(12) - i * n(73) <= n(54)), None)

    def boxes(self):
        """Draw the five steps with their state, the arrows and the way back through LS-OPT."""
        c, n = self.canvas, self.n
        c.delete("all")
        x0, x1, h, gap = n(16), n(188), n(54), n(19)
        for i, ((name, tool), state) in enumerate(zip(STEPS, self.steps)):
            y = n(12) + i * (h + gap)
            fill, edge, text = BOX[state]
            c.create_rectangle(x0, y, x1, y + h, fill=fill, outline=edge, width=2 if state == "run" else 1)
            c.create_text(x0 + n(12), y + n(18), text=name, anchor="w", font=(FONT, 11, "bold"), fill=text)
            c.create_text(x0 + n(12), y + n(38), text=tool, anchor="w", font=(FONT, 9), fill=SOFT)
            c.create_text(x1 - n(10), y + n(18), anchor="e", font=(FONT, 11, "bold"), fill=text,
                          text={"done": "✓", "fail": "✕", "warn": "!", "run": self.percent or "…"}.get(state, ""))
            if i < 4:
                c.create_line((x0 + x1) / 2, y + h + 2, (x0 + x1) / 2, y + h + gap - 2, arrow="last", width=2,
                              fill=OK if state == "done" else GREY)
        top, bottom, x = n(12) + h / 2, n(12) + 4 * (h + gap) + h / 2, n(206)
        on = self.loop and "fine mesh" not in self.loop[1]                      # LS-OPT is choosing the dies now
        c.create_line(x1 + 3, bottom, x, bottom, x, top, x1 + 3, top, arrow="last", fill=RUN if on else GREY, width=2,
                      dash=(5, 3))
        c.create_text(x + n(12), (top + bottom) / 2, text="LS-OPT chooses the next die", angle=90,
                      fill=RUN if on else SOFT, font=(FONT, 9, "bold" if on else "normal"))

    def inputs(self, p):
        """The inputs of one die, the hand check, one button: Rhino ... report, all by itself."""
        f = tk.Frame(p, bg=BAR)
        f.pack(fill="x", pady=(self.n(2), 0))
        a, b = tk.Frame(f, bg=BAR), tk.Frame(f, bg=BAR)
        a.pack(fill="x", padx=self.n(12), pady=(self.n(8), 0))
        b.pack(fill="x", padx=self.n(12), pady=(self.n(3), self.n(7)))
        self.var = {k: tk.StringVar(value=v) for k, v in
                    dict(d1="1.0", R="84", alpha=f"{MIDDLE:g}", r_in="0", r_out="0", mesh="fine").items()}

        def field(label, key, values, width=7):
            """One input with its name above it."""
            q = tk.Frame(a, bg=BAR)
            q.pack(side="left", padx=(0, self.n(14)))
            tk.Label(q, text=label, bg=BAR, fg=SOFT, font=(FONT, 9)).pack(anchor="w")
            w = ttk.Combobox(q, textvariable=self.var[key], values=values, width=width) if values else \
                ttk.Entry(q, textvariable=self.var[key], width=width)
            if key in ("alpha", "mesh"):
                w.config(state="readonly")
            w.pack()
        q = tk.Frame(a, bg=BAR)
        q.pack(side="left", padx=(0, self.n(8)))
        tk.Label(q, text="wire", bg=BAR, fg=SOFT, font=(FONT, 9)).pack(anchor="w")
        tk.Label(q, text=f"{D0:g} mm  →", bg=BAR, fg=INK, font=(FONT, 11, "bold")).pack()
        field("drawn wire [mm]", "d1", D1_LIST)
        field("or reduction [%]", "R", None)
        field("die angle α [°]", "alpha", [f"{x:g}" for x in ANGLES], 5)
        field("entry radius [mm]", "r_in", ["0", "0.5", "1", "1.5", "2"])
        field("exit radius [mm]", "r_out", [f"{r:g}" for r in FILLETS])
        field("mesh", "mesh", list(common.MESH))
        self.go = self.button(a, "▶   RUN THIS DIE", self.start_die, "main", 12)
        self.go.pack(side="right")
        self.pill = tk.Label(b, bg=BAR, font=(FONT, 10, "bold"), padx=self.n(10), pady=self.n(2))
        self.pill.pack(side="left")
        self.hand = tk.Label(b, bg=BAR, fg=INK, font=(FONT, 10))
        self.hand.pack(side="left", padx=self.n(10))
        self.var["d1"].trace_add("write", lambda *_: self.from_d1())
        self.var["R"].trace_add("write", lambda *_: self.from_R())
        for k in ("alpha", "r_in", "r_out", "mesh"):
            self.var[k].trace_add("write", lambda *_: self.check_inputs())

    def pages(self):
        """The tabs and their pages."""
        main = tk.Frame(self, bg=PAGE)
        main.pack(fill="both", expand=True)
        bar = tk.Frame(main, bg=PAGE)
        bar.pack(fill="x", padx=self.n(8), pady=(self.n(4), 0))
        self.tabs, self.page = {}, {}
        body = tk.Frame(main, bg=PAGE)
        body.pack(fill="both", expand=True, padx=self.n(16), pady=(self.n(2), self.n(6)))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        for name in ("This die", "Real tests", "LS-OPT", "Compare dies", "Smallest diameter", "Log"):
            t = tk.Label(bar, text=name, bg=PAGE, font=(FONT, 11), padx=self.n(12), pady=self.n(5), cursor="hand2")
            t.pack(side="left")
            t.bind("<Button-1>", lambda _, q=name: self.turn(q))
            self.tabs[name] = t
            self.page[name] = p = tk.Frame(body, bg=WHITE)
            p.grid(row=0, column=0, sticky="nsew")
        self.page_die(self.page["This die"])
        self.page_tests(self.page["Real tests"])
        self.page_exit(self.page["Smallest diameter"])
        self.page_compare(self.page["Compare dies"])
        self.page_lsopt(self.page["LS-OPT"])
        self.logtext = tk.Text(self.page["Log"], bg=WHITE, fg=INK, font=("Consolas", 10), relief="flat", wrap="word")
        self.logtext.pack(fill="both", expand=True)
        self.turn("This die")

    def turn(self, name):
        """Bring this page to the front."""
        for k, t in self.tabs.items():
            t.config(fg=RUN if k == name else SOFT, font=(FONT, 11, "bold" if k == name else "normal"))
        self.page[name].tkraise()
        self.front = name
        if name == "Compare dies" and self.stale:
            self.show_compare()

    def card(self, parent, **kw):
        """An empty white card."""
        return tk.Frame(parent, bg=WHITE, highlightthickness=1, highlightbackground=LINE, **kw)

    def page_die(self, p):
        """Page This die: inputs, numbers, topics, pictures, text."""
        p.config(bg=PAGE)
        self.inputs(p)
        top = tk.Frame(p, bg=PAGE)
        top.pack(fill="x", pady=(self.n(6), 0))
        tk.Label(top, text="die", bg=PAGE, fg=SOFT, font=(FONT, 9)).pack(side="left", padx=(self.n(2), self.n(6)))
        self.run_box = ttk.Combobox(top, state="readonly", height=20, width=32)
        self.run_box.pack(side="left")
        self.run_box.bind("<<ComboboxSelected>>", lambda _: self.choose(self.run_box.get()))
        self.name = tk.Label(top, bg=PAGE, fg=INK, font=(FONT, 11, "bold"))
        for text, what in (("Folder", "."), ("Rhino", "die.3dm"), ("LS-PrePost", "d3plot"), ("Report", "report.html")):
            self.button(top, text, lambda q=what: self.open_run(q), size=9).pack(side="right", padx=(self.n(4), 0))
        self.name.pack(side="left", padx=self.n(12))
        row, self.tiles = tk.Frame(p, bg=PAGE), []
        row.pack(fill="x", pady=self.n(6))
        for i in range(6):
            row.columnconfigure(i, weight=1, uniform="tile")
            t = self.card(row)
            t.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else self.n(6), 0))
            self.tiles.append([tk.Label(t, bg=WHITE, fg=c, font=(FONT, size, weight), anchor="w") for c, size, weight in
                               ((SOFT, 9, "normal"), (INK, 15, "bold"), (SOFT, 9, "normal"))])
            for q in self.tiles[-1]:
                q.pack(fill="x", padx=self.n(10), pady=0)
        self.topic = "Overview"
        bar, self.pills = self.pill_bar(p, TOPICS, self.show_topic)
        bar.pack(fill="x", pady=(0, self.n(6)))
        right = self.card(p, width=self.n(300))
        right.pack(side="right", fill="y", padx=(self.n(8), 0))
        right.pack_propagate(False)
        self.text = tk.Text(right, wrap="word", font=(FONT, 10), bg=WHITE, fg=INK, relief="flat", spacing3=self.n(3),
                            padx=self.n(12), pady=self.n(6))
        self.text.pack(fill="both", expand=True)
        self.text.tag_config("h", font=(FONT, 10, "bold"), foreground=INK, spacing1=self.n(9))
        self.text.tag_config("soft", foreground=SOFT)
        for tag, colour in (("torn", BAD), ("drawn", OK), ("cracked", WARN), ("critical", WARN)):
            self.text.tag_config(tag, foreground=colour, font=(FONT, 11, "bold"))
        self.stage = Stage(p, self.n)
        self.stage.pack(fill="both", expand=True)

    def pill_bar(self, parent, names, command):
        """A row of small buttons, one of them is on (light). Returns the row and the buttons."""
        bar, pills = tk.Frame(parent, bg=PAGE), {}
        for name in names:
            pills[name] = t = tk.Label(bar, text=name, font=(FONT, 10), padx=self.n(12), pady=self.n(4), cursor="hand2",
                                       highlightthickness=1)
            t.pack(side="left", padx=(0, self.n(5)))
            t.bind("<Button-1>", lambda _, q=name: command(q))
        return bar, pills

    @staticmethod
    def light(pills, on):
        """Mark the small button that is on."""
        for name, t in pills.items():
            t.config(bg=RUN if name == on else WHITE, fg=WHITE if name == on else INK,
                     highlightbackground=RUN if name == on else LINE)

    def show_topic(self, topic):
        """One topic: the simulation on the left, the curve on the right, the meaning beside them."""
        self.topic = topic
        self.light(self.pills, topic)
        self.stage.clear()
        *sides, heads, how, good = TOPICS[topic]
        for k, side in enumerate(sides):
            have = [(CAPTION[f], name, self.shown / f) for name, f in side if self.shown and (self.shown / f).exists()]
            if have:
                self.stage.add(have, key=(topic, k))
        if not self.stage.cards:
            self.stage.say("The pictures of this topic come with step 4." if self.shown else
                           "No die yet: RUN THIS DIE makes the first one.")
        self.explain(heads, how, good)

    def explain(self, heads, how, good):
        """The text column: what this die shows, how to read the pictures, what is good."""
        t, r = self.text, self.result
        t.config(state="normal")
        t.delete("1.0", "end")
        if r:
            said = dict(step5_results.interpret(r))
            for head in heads:
                if head in said:
                    colour = "critical" if r["status"] == "drawn" and r["ratio"] > SAFE else r["status"]
                    t.insert("end", head + "\n", "h", said[head] + "\n", colour if head == "Result" else ())
        elif self.help:
            t.insert("end", self.help[0] + "\n", "h", self.help[1] + "\n")
        t.insert("end", "How to read it\n", "h", how + "\n", "soft", "Good sign\n", "h",
                 good[0].upper() + good[1:] + "\n", "soft")
        t.insert("end", "\nClick a picture: larger. The model is one half of the wire, the picture shows both.\n",
                 "soft")
        t.config(state="disabled")

    def fill_tiles(self, r):
        """The six most important numbers of the die, with their judgement."""
        if not r:
            values = [(h, "–", "no result yet", INK) for h in ("Reduction", "Drawing force", "Load", "Uniformity U",
                                                               "Contact pressure", "Damage")]
        else:
            drawn = r["status"] != "torn"
            safe = drawn and r["ratio"] <= SAFE
            limit = f"{100 * SAFE:.0f} %"
            load = f"needs {r['hand_ratio']:.1f} x its strength" if not drawn else f"safe: up to {limit}" if safe else \
                f"above the {limit} limit"
            values = [("Reduction", f"{r['R']:.1f} %", f"{r['d0']:g} → {r['d1']:.2f} mm, {r['alpha']:g}°", INK),
                      ("Drawing force", f"{r['steady_force'] if drawn else r['peak_force']:.0f} N",
                       "steady" if drawn else f"then it tears; needed {r['hand_force']:.0f} N", INK if drawn else BAD),
                      ("Load (force / strength)", f"{100 * r['ratio']:.0f} %" if drawn else "breaks",
                       load, OK if safe else WARN if drawn else BAD),
                      ("Uniformity U", step5_results.u_text(r),
                       "0 = same strain everywhere" if r["strain_from_drawing"] else "the wire broke first", INK),
                      ("Contact pressure", f"{r['pressure_max']:.0f} MPa", f"highest, {r['pressure_where']}", INK),
                      ("Damage", f"{r['damage_max']:.2f}", "1 = the material breaks",
                       INK if r["damage_max"] < 0.9 and drawn else BAD)]
        for labels, (head, value, note, colour) in zip(self.tiles, values):
            for q, text in zip(labels, (head, value, note)):
                q.config(text=text)
            labels[1].config(fg=colour)

    def table(self, p, columns):
        """A table with columns = ((heading, width), ...)."""
        t = ttk.Treeview(p, columns=[c for c, _ in columns], show="headings", selectmode="browse", height=8)
        for c, w in columns:
            side = "w" if c in ("run", "wire", "die") else "center" if c in ("mesh", "result", "angle") else "e"
            t.heading(c, text=c, anchor=side)
            t.column(c, width=self.n(w), anchor=side)
        t.tag_configure("torn", foreground=BAD)
        t.tag_configure("cracked", foreground=WARN)
        t.tag_configure("old", foreground="#9aa3ad")
        t.bind("<Double-1>", lambda _: t.selection() and (self.choose(t.item(t.selection()[0])["values"][0]),
                                                          self.turn("This die")))
        return t

    def page_compare(self, p):
        """Page Compare dies: up to four dies side by side, below them the table of all runs."""
        p.config(bg=PAGE)
        self.view, self.picked, self.by_hand = "Curves", [], False
        top, self.views = self.pill_bar(p, VIEWS, self.show_view)
        top.pack(fill="x", pady=(self.n(6), self.n(6)))
        self.verdict = tk.Label(top, bg=PAGE, fg=INK, font=(FONT, 11, "bold"))
        self.verdict.pack(side="left", padx=self.n(10))
        self.button(top, "Report of all runs", lambda: self.open(RESULTS / "report.html"), size=9).pack(side="right")
        self.runs = self.table(p, (("run", 220), ("R [%]", 60), ("d1 [mm]", 65), ("angle", 50), ("radii in / out", 90),
                                   ("mesh", 60), ("result", 65), ("force [N]", 90), ("load [%]", 65), ("U", 60),
                                   ("pressure [MPa]", 105), ("damage", 65), ("LS-OPT round", 95)))
        self.runs.config(height=7, selectmode="none")
        self.runs.pack(side="bottom", fill="x")
        self.runs.bind("<Button-1>", lambda e: self.pick_run(self.runs.identify_row(e.y)))
        self.runs.bind("<Double-1>", lambda e: (name := self.runs.identify_row(e.y)) and (
            self.choose(name), self.turn("This die")))
        tk.Label(p, text="Click up to four dies to compare them.   Double click: show this die.   Grey: made with "
                 "other inputs than inputs.ini now.", bg=PAGE, fg=SOFT, font=(FONT, 9)).pack(
                     side="bottom", anchor="w", pady=(self.n(5), self.n(2)))
        self.beside = Stage(p, self.n, 4)
        self.beside.pack(fill="both", expand=True)

    def show_view(self, view):
        """Curves, strain, stress or the breaking limit."""
        self.view = view
        self.show_compare()

    def pick_run(self, name):
        """A click on a row takes this die into the comparison, or out of it."""
        if name:
            self.by_hand = True
            self.picked = [q for q in self.picked if q != name] if name in self.picked else [*self.picked[-3:], name]
            self.show_compare()

    def show_compare(self):
        """The chosen dies next to each other."""
        self.stale = False
        self.light(self.views, self.view)
        self.runs.selection_set([q for q in self.picked if self.runs.exists(q)])
        res = {r["name"]: r for r in step5_results.all_results(current=False)}
        runs, s = [res[q] for q in self.picked if q in res], self.beside
        said = step5_results.compare(runs, "compare") if runs and self.view == "Curves" else ""
        self.verdict.config(text=said)
        s.clear()
        if self.view == "Breaking limit":
            if (RESULTS / "limit.png").exists():
                s.add([("All dies and the breaking limit", "", RESULTS / "limit.png")])
            else:
                s.say("No finished die yet.")
        elif not runs:
            s.say("No finished die yet.")
        elif self.view == "Curves":
            for what, head in step5_results.COMPARED.items():
                s.add([(head, "", RESULTS / f"compare_{what}.png")])
        else:
            for r, name in zip(runs, step5_results.labels(runs)):
                s.add([(name, small, RUNS / r["name"] / f"prepost/{f}.png") for small, f in VIEWS[self.view]],
                      key="field")

    def side(self, p, texts):
        """The explaining column of a page."""
        left = tk.Frame(p, bg=WHITE, width=self.n(330))
        left.pack(side="left", fill="y", padx=(0, self.n(12)))
        left.pack_propagate(False)
        for head, text in texts:
            tk.Label(left, text=head, bg=WHITE, fg=INK, font=(FONT, 10, "bold")).pack(anchor="w", pady=(self.n(8), 0))
            tk.Label(left, text=text, bg=WHITE, fg=INK, font=(FONT, 10), justify="left",
                     wraplength=self.n(320)).pack(anchor="w")
        return left

    def page_tests(self, p):
        """Page Real tests: is the model right? Nine published drawing tests, measured and simulated."""
        limit, wires = real_tests.ALLOWED, {k: [t for t in real_tests.TESTS if t.wire == k] for k in real_tests.WIRES}
        left = self.side(p, (
            ("Question", "Does the model need the same pull as a real drawing machine?"),
            ("The tests", "\n".join(
                f"{len(ts)} dies, {real_tests.WIRES[k]['about']}: {real_tests.WIRES[k]['d0']:g} → about {ts[0].d1:g} mm"
                for k, ts in wires.items()) + "\nThe pulls were measured by others and published in journals."),
            ("How it works", "The same program simulates every test. Only the wire, the die and the friction are the "
             "ones of the test. First all tests with the coarse mesh, then all with the fine mesh."),
            ("Passed", f"if every pull of the fine mesh is at most {limit} % off the measured one. This rule was fixed "
             "before the first simulation.")))
        self.button(left, f"▶  Simulate the {len(real_tests.TESTS)} tests", self.start_tests, "main").pack(
            fill="x", pady=(self.n(12), self.n(8)))
        self.tests_limit = tk.Label(left, bg=WHITE, fg=WARN, font=(FONT, 10), justify="left", wraplength=self.n(320))
        self.tests_limit.pack(anchor="w", pady=(self.n(6), 0))
        self.tests_said = tk.Label(p, bg=WHITE, fg=INK, font=(FONT, 11, "bold"), justify="left", anchor="w")
        self.tests_said.pack(fill="x", pady=(self.n(8), self.n(4)))
        self.tests_said.bind("<Configure>", lambda e: self.tests_said.config(wraplength=e.width - 8))
        self.tests = self.table(p, (("wire", 150), ("die", 170), ("measured [kN]", 110), ("simulated [kN]", 115),
                                    ("error [%]", 85), ("coarse mesh [kN]", 130), ("its error [%]", 100)))
        self.tests.config(height=len(real_tests.TESTS))
        self.tests.pack(side="bottom", fill="x", pady=(0, self.n(6)))
        self.tests.bind("<Double-1>", lambda e: self.open_test(self.tests.identify_row(e.y)))
        tk.Label(p, text="Double click a test: its report with force, strain and pressure.", bg=WHITE, fg=SOFT,
                 font=(FONT, 9)).pack(side="bottom", anchor="w", pady=(self.n(4), self.n(2)))
        self.tests_picture = Picture(p, text="Not started yet", fg=SOFT, font=(FONT, 11))
        self.tests_picture.pack(fill="both", expand=True)

    def fill_tests(self):
        """The nine tests: verdict, picture and table."""
        rows, file = real_tests.results(), RESULTS / "tests.png"
        said, ok = real_tests.sentences(rows), real_tests.passed(rows)
        self.tests_said.config(text=" ".join(said[k] for k in ("pull", "mesh") if k in said),
                               fg={True: OK, False: BAD, None: INK}[ok])
        self.tests_limit.config(text="Limitation: " + said["limits"] if said else "")
        self.tests_picture.show(file if file.exists() else None)
        self.tests.delete(*self.tests.get_children())
        for t, e in rows:
            cells = [v for m in ("fine", "coarse") for v in (
                (f"{t.pull * (1 + e[m] / 100) / 1000:.2f}", f"{e[m]:+.1f}") if m in e else ("–", "–"))]
            bad = abs(e.get("fine", 0)) > real_tests.ALLOWED
            self.tests.insert("", "end", iid=t.folder.name, tags=("torn",) if bad else (), values=(
                real_tests.WIRES[t.wire]["about"], real_tests.label(t), f"{t.pull / 1000:.2f}", *cells))

    def open_test(self, name):
        """The report of one test, of the finest mesh there is."""
        if name:
            t = next(q for q in real_tests.TESTS if q.folder.name == name)
            files = [t.folder / "runs" / t.die(m).name / "report.html" for m in ("fine", "coarse")]
            self.open(next((f for f in files if f.exists()), files[0]))

    def page_exit(self, p):
        """Page Smallest diameter: the cross-check on another way (exit_search.py)."""
        left = self.side(p, (
            ("Question", f"The smallest diameter from {D0:g} mm in one pass?\nload = force / wire strength ≤ "
             f"{100 * SAFE:g} %, no crack"),
            ("Search", f"1  sharp corner at {', '.join(short(a) for a in ANGLES)}°, steps of {STEP_EXIT:g} mm\n"
             "2  all exit radii at one diameter\n3  LS-OPT learns from all dies, tests its best one")))
        self.button(left, "▶  Find the smallest diameter", self.start_exit, "main").pack(
            fill="x", pady=(self.n(10), self.n(8)))
        self.lsopt_buttons(left, self.learned_folder, ("surface", "accuracy")).pack(side="bottom", fill="x")
        self.combos = self.table(left, (("angle", 48), ("radius", 48), ("smallest", 66), ("from", 64), ("load %", 52),
                                        ("MPa", 50)))
        self.combos.config(height=len(ANGLES) * len(FILLETS), style="Small.Treeview")
        self.combos.pack(fill="x")
        self.combos.unbind("<Double-1>")
        self.combos.tag_configure("best", font=(FONT, 9, "bold"), background="#e4f5e7")
        self.exit = Picture(p, text="Not started yet", fg=SOFT, font=(FONT, 11))
        self.exit.pack(fill="both", expand=True)

    def page_lsopt(self, p):
        """Page LS-OPT: the loop in five cards, the explanation of one card, one view of what the loop found."""
        p.config(bg=PAGE)
        n = self.n
        self.flow = tk.Canvas(p, bg=PAGE, height=n(94), highlightthickness=0)
        self.flow.pack(fill="x", pady=(n(6), 0))
        self.flow.bind("<Configure>", lambda _: self.draw_flow())
        self.flow.bind("<Button-1>", lambda e: self.pick_card(self.card_at(e.x)))
        self.flow.bind("<Motion>", lambda e: self.flow.config(cursor="hand2" if self.card_at(e.x) is not None else ""))
        bar, self.looks = self.pill_bar(p, LOOKS, self.show_look)
        bar.pack(fill="x", pady=(n(2), n(2)))
        for name, group in GROUPS.items():
            tk.Label(bar, text=group, bg=PAGE, fg=SOFT, font=(FONT, 9)).pack(
                side="left", padx=(n(8), n(5)), before=self.looks[name])
        self.question = tk.Label(bar, bg=PAGE, fg=INK, font=(FONT, 11, "bold"), anchor="w")
        self.question.pack(side="left", padx=n(10))
        left = self.card(p, width=n(300))
        left.pack(side="left", fill="y", padx=(0, n(6)), pady=(n(4), 0))
        left.pack_propagate(False)
        foot = tk.Frame(left, bg=WHITE)
        foot.pack(side="bottom", fill="x", padx=n(12), pady=n(10))
        self.button(foot, "▶  Start the LS-OPT loop", self.start_lsopt, "main").pack(fill="x")
        self.button(foot, "Settings", lambda: self.open(INPUTS), size=9).pack(fill="x", pady=n(6))
        self.lsopt_buttons(foot, self.loop_folder, ("opthist", "surface")).pack(fill="x")
        self.said = tk.Text(left, wrap="word", font=(FONT, 10), bg=WHITE, fg=INK, relief="flat", spacing3=n(3),
                            padx=n(12), pady=n(4), height=4)
        self.said.pack(fill="both", expand=True)
        self.said.tag_config("h", font=(FONT, 12, "bold"), spacing1=n(4))
        self.said.tag_config("b", font=(FONT, 10, "bold"), spacing1=n(7))
        self.said.tag_config("soft", foreground=SOFT)
        self.finds = Stage(p, n)
        self.finds.pack(side="left", fill="both", expand=True, pady=(n(4), 0))
        self.show_look("Overview")

    def show_look(self, name):
        """One view of the loop: its four answers, original plots of LS-OPT, or the test with new dies."""
        self.looking, s = name, self.finds
        self.light(self.looks, name)
        self.question.config(text={**{k: q for k, (q, _) in lsopt_viewer.VIEWS.items()}, "Overview":
                                   "Read from left to right: question, result, proof.", "Checkpoints":
                                   "How good is the surface at dies it has never seen?"}[name])
        s.clear()
        self.pick_card({"Limit": 2, "Answer": 3, "Price": 3, "Trust": 2, "Checkpoints": 4}.get(
            name, self.chosen))                                 # the text on the left belongs to the view
        if name == "Overview":
            self.found = {k: s.add([(q, "", None)]) if k == "answer" else s.add(
                [(q, "", RESULTS / f"lsopt_{k}.png")], note=" ") for k, q in lsopt_plots.QUESTION.items()}
            self.fill_overview()
        elif name == "Checkpoints":
            self.show_checkpoints()
        else:
            said = lsopt_viewer.texts()
            for card in lsopt_viewer.VIEWS[name][1]:
                there = [k for k in card if k in said and (lsopt_viewer.ORIGINAL / f"{k}.png").exists()]
                if there:
                    s.add([(said[k][0], card[k], lsopt_viewer.ORIGINAL / f"{k}.png", said[k][1],
                            "Limitation: " + said[k][2]) for k in there], note=" ", key=there[0], limit=" ")
            if not s.cards:
                s.say("The original plots of LS-OPT come when the loop is finished.")

    def show_found(self):
        """New results: fill the view of the loop that is open. A card that was made larger stays large."""
        if self.looking == "Overview":
            self.fill_overview()
        elif not self.finds.one:
            self.show_look(self.looking)

    def inside(self, card):
        """An empty frame for texts inside a card without a picture; an earlier one is taken away."""
        for w in card.winfo_children():
            if isinstance(w, tk.Frame) and getattr(w, "own", False):
                w.destroy()
        f = tk.Frame(card, bg=WHITE)
        f.own = True
        f.pack(fill="both", expand=True, padx=self.n(10))
        return f

    def rows(self, parent, rows, wrap=False):
        """A small table: rows of texts, or of (text, colour). wrap: the last column is text and takes the room."""
        f = tk.Frame(parent, bg=WHITE)
        for y, row in enumerate(rows):
            for x, q in enumerate(row):
                text, colour = q if isinstance(q, tuple) else (q, INK)
                last = wrap and x == len(row) - 1
                w = tk.Label(f, text=text, bg=WHITE, fg=colour, font=(FONT, 10), anchor="w",
                             justify="left" if last else "right")
                w.grid(row=y, column=x, sticky="new" if last else "nw" if x == 0 else "ne", pady=self.n(2),
                       padx=(0 if x == 0 else self.n(11), 0))
                if last:
                    f.columnconfigure(x, weight=1)
                    w.bind("<Configure>", lambda e, w=w: w.config(wraplength=e.width - 4))
        return f

    def fill_overview(self):
        """What the loop found so far: four questions, four short answers."""
        said, n, best = lsopt_plots.sentences(), self.n, self.found["answer"]
        later = {"tried": "The first die is on its way." if self.loop else "The loop has not been started yet."}
        for k, q in self.found.items():
            q.note.config(text=said.get(k, later.get(k, "This picture comes after the first round.")))
            q.show()
        f, found = self.inside(best), lsopt_plots.answer()
        if not found:
            return tk.Label(f, text="No die stays below the limit yet." if said else "", bg=WHITE, fg=SOFT,
                            font=(FONT, 10)).pack(anchor="w")
        title, head, rows, name = found
        best.head.config(text=title)
        tk.Label(f, text=head, bg=WHITE, fg=OK, font=(FONT, 15, "bold"), anchor="w").pack(fill="x", pady=(0, n(4)))
        self.rows(f, [((a, SOFT), b) for a, b in rows], wrap=True).pack(fill="x")
        self.button(f, "Show this die", lambda: (self.choose(name), self.turn("This die")), size=9).pack(
            anchor="w", pady=n(6))

    def show_checkpoints(self):
        """The new dies: expected and simulated, then the same test for the other kinds of surface."""
        n, s, rows = self.n, self.finds, checkpoints.results()
        said, done = checkpoints.sentences(rows), [r for r in rows if r["simulated"]]
        card = s.add([(f"{len(rows) or checkpoints.COUNT} new dies: expected and simulated", "", None)], limit=said and
                     "Limitation: " + said["limits"], note=said.get("load") or (
                         "The surface passes through every die it was made from, so there it always looks perfect. The "
                         f"honest test is a die it has never seen: {checkpoints.COUNT} new dies are predicted first, "
                         "then simulated, then compared."))
        f = self.inside(card)
        if done:
            table = [[(q, SOFT) for q in ("new die", "load [%]\nexpected", "\nsimulated", "\nerror", "error\nof U",
                                          "error of\npressure")]]
            for r in rows:
                c, e, x = r["die"], r["expected"]["kriging"], r["simulated"]
                table.append([f"{c.R:g} %, {c.alpha:g}°, {c.r_in:g} / {c.r_out:g}", f"{100 * e['load']:.1f}"])
                if x:
                    off = {q: e[q] - x[q] for q in x}
                    good = abs(off["load"]) <= checkpoints.allowed(r)
                    table[-1] += [f"{100 * x['load']:.1f}", (f"{100 * off['load']:+.1f}", OK if good else BAD),
                                  f"{off['uniformity']:+.3f}", f"{off['pressure']:+.0f} MPa"]
            self.rows(f, table).pack(anchor="w", pady=(n(6), 0))
        if len(done) < checkpoints.COUNT:
            self.button(f, f"▶  Test {checkpoints.COUNT} new dies", self.start_checkpoints, "main").pack(
                anchor="w", pady=n(10))
        kinds, best = list(done[0]["expected"]) if done else [], checkpoints.best_dies()
        if len(kinds) < 2:
            return
        tk.Label(f, text="The same dies of the loop with other kinds of surface", bg=WHITE, fg=INK, anchor="w",
                 font=(FONT, 11, "bold")).pack(fill="x", pady=(n(14), 0))
        table = [[(q, SOFT) for q in ("surface", "best die", "mean error\nof the load", "\nof U", "\nof pressure")]]
        for k in kinds:
            load, even, p = (checkpoints.typical(done, k, q) for q in ("load", "uniformity", "pressure"))
            table.append([checkpoints.KINDS[k] + (" (loop)" if k == "kriging" else ""),
                          f"{best[k]['R']:.2f} %, {best[k]['alpha']:g}°" if k in best else "–",
                          f"{100 * load:.2f} points", f"{even:.3f}", f"{p:.0f} MPa"])
        self.rows(f, table).pack(anchor="w", pady=(n(4), 0))
        s.add([("Error at the new dies", "all errors", RESULTS / "checkpoints.png", said["surfaces"])] + [
            ("Surface: pressure", checkpoints.KINDS[k], lsopt_viewer.pressure_picture(k), checkpoints.ABOUT[k])
            for k in kinds], note=" ", key="kinds", limit="Limitation: " + said["pressure"])

    def cards(self):
        """(x of the first card, width of a card, gap) of the loop drawn on the LS-OPT page."""
        w, gap = self.flow.winfo_width(), self.n(30)
        return 2, (w - 4 - 4 * gap) / 5, gap

    def card_at(self, x):
        """The number of the loop card at x, None between two cards."""
        x0, w, gap = self.cards()
        i = int((x - x0) // (w + gap))
        return i if 0 <= i < 5 and (x - x0) % (w + gap) <= w else None

    def loop_at_rest(self):
        """The loop when it does not run, read from its files: (state of the cards, {card: small line}, text and colour
        of the way back)."""
        done, rows = lsopt_link.FOLDER / "finished.json", lsopt_link.history()
        usual = "next round: the best die is tested, new dies closer around it"
        if not rows:
            return None, {}, usual, GREY
        last = max(r["round"] for r in rows)
        if not done.exists():
            return ["todo"] * 5, {1: f"stopped after {len(rows)} dies"}, (
                f"stopped in round {last}: a new start uses the finished dies again"), WARN
        if done.read_text() != lsopt_link.settings():
            return ["todo"] * 5, {}, "this loop was made with other inputs than inputs.ini now", WARN
        b = lsopt_link.best(rows, lsopt_link.limit_of())
        end = exit_search.final(b) if b else None
        return ["done"] * 5, {1: f"{len(rows)} dies tested", 4: f"finished: {end[0]['d1']:.2f} mm" if end else
                              "finished, final die is missing"}, (
            f"{lsopt_link.last_round()} rounds done: every predicted best die was tested"), OK

    def draw_flow(self):
        """Draw the loop of LS-OPT: five cards with their state, the lines between them, the way back. Blue = now, green
        = done in this round, grey = later. The card with the dark line is explained on the left."""
        c, n = self.flow, self.n
        x0, w, gap = self.cards()
        states, small, back, colour = self.rest
        if self.loop:
            at, now, k = self.loop
            states, small = ["done"] * at + ["run"] + ["todo"] * (4 - at), {at: now}
            back, colour = (f"round {k} of {LSOPT['rounds'][0]:.0f}: the best die is tested first, new dies closer "
                            "around it", RUN) if k > 1 and at < 4 else (
                "now the fine mesh: exact diameter in steps of %g mm" % STEP_EXIT if "fine mesh" in now else
                "after the last round: the best die is tested once more" if at == 4 else
                "next round: the best die is tested, new dies closer around it", GREY)
        big, little = (12, 9) if w > n(170) else (10, 8)        # narrow cards need smaller letters
        c.delete("all")
        for i, (title, line, _, _) in enumerate(CARDS):
            x, state = x0 + i * (w + gap), states[i] if states else ""
            fill, edge, ink = BOX.get(state, (WHITE, LINE, INK))
            c.create_rectangle(x, 2, x + w, n(54), fill=fill, outline=edge, width=2 if state == "run" else 1)
            c.create_text(x + n(12), n(17), text=title, anchor="w", font=(FONT, big, "bold"), fill=ink)
            c.create_text(x + n(12), n(38), text=small.get(i, line), anchor="w", fill=ink if i in small else SOFT,
                          font=(FONT, little, "bold" if i in small else "normal"))
            c.create_text(x + w - n(10), n(17), text={"done": "✓", "run": "…"}.get(state, ""), anchor="e",
                          font=(FONT, big, "bold"), fill=ink)
            if i == self.chosen:
                c.create_line(x, n(56), x + w, n(56), fill=INK, width=n(3))
            if i < 4:
                c.create_line(x + w + 4, n(28), x + w + gap - 4, n(28), arrow="last", width=2,
                              fill=OK if state == "done" else GREY)
        a, b = x0 + 4.5 * w + 4 * gap, x0 + w / 2
        c.create_line(a, n(60), a, n(74), b, n(74), b, n(60), arrow="last", fill=colour, width=2, dash=(5, 3))
        c.create_text((a + b) / 2, n(85), text=back, fill=SOFT if colour == GREY else colour,
                      font=(FONT, 9, "normal" if colour == GREY else "bold"))

    def pick_card(self, i):
        """Explain one card of the loop with the numbers of this project."""
        if i is None:
            return
        self.chosen, o, t = i, LSOPT, self.said
        rows, steps, limit = lsopt_link.history(), lsopt_link.learned(), lsopt_link.limit_of()
        best, weight = lsopt_link.best(rows, limit) if rows else None, o["pressure"][0]
        now = (f"reduction {span(o['reduction'])} %, angle {', '.join(map(short, ANGLES))}°\nentry radius "
               f"{span(o['r_in'])} mm, exit radius {span(o['r_out'])} mm",
               f"{len(rows)} dies tested, {o['mesh']} mesh" + (
                   f". The last one: {lsopt_link.die_text(rows[-1])} → load {100 * rows[-1]['ratio']:.1f} %" if rows
                   else ""),
               "\n".join(f"Round {q['round']}: predicted load {100 * q['predicted']['ratio']:.1f} %, simulated "
                         f"{100 * q['tested']['ratio']:.1f} %" for q in steps) or "no finished round yet",
               f"Best tested die: {lsopt_link.die_text(best)}, load {100 * best['ratio']:.1f} %" + (
                   f"\nIts score: {best['R']:.2f} − {weight:g} × {best['pressure']:.0f} = "
                   f"{best['R'] - weight * best['pressure']:.2f}" if weight else "") if best
               else "no die below the limit yet",
               "\n".join(f"Round {k}: {a:.1f} to {b:.1f} %" for k, (a, b) in sorted(lsopt_link.ranges().items())) or
               "no round yet")[i]
        title, _, where, text = CARDS[i]
        t.config(state="normal")
        t.delete("1.0", "end")
        t.insert("end", title + "\n", "h", text + "\n", (), "In this project\n" if i == 0 else "In this loop\n", "b",
                 now + "\n", (), "In the LS-OPT window\n", "b", f"box {where}\n", "soft")
        if rows and abs(limit - SAFE) > 1e-6:
            t.insert("end", f"This loop was searched with the limit {100 * limit:g} %. A new start uses "
                     f"{100 * SAFE:g} %.\n", "soft")
        t.config(state="disabled")
        self.draw_flow()

    def statusbar(self):
        """The line at the bottom: what is running, last line of the log."""
        f = tk.Frame(self, bg=BAR)
        f.pack(side="bottom", fill="x", ipady=self.n(3))
        self.dot = tk.Label(f, text="●", bg=BAR, fg="#8a939e", font=(FONT, 11))
        self.dot.pack(side="left", padx=(self.n(14), self.n(4)))
        self.state_text = tk.Label(f, text="ready", bg=BAR, fg=INK, font=(FONT, 10))
        self.state_text.pack(side="left")
        self.last = tk.Label(f, text="", bg=BAR, fg=SOFT, font=(FONT, 9))
        self.last.pack(side="right", padx=self.n(14))

    # ------------------------------------------------------------------------------------------- inputs
    def number(self, key):
        """The number in an input field; a decimal comma is allowed."""
        return float(self.var[key].get().replace(",", "."))

    def from_d1(self):
        """The reduction field follows the diameter field. A wrong number empties it, so nothing old can be started."""
        if self.lock:
            return
        try:
            self.exact = common.case_from_d1(self.number("d1"), 8).R
        except ValueError:
            self.exact = None
        self.fill("R", self.exact, 2)

    def from_R(self):
        """The diameter field follows the reduction field."""
        if self.lock:
            return
        try:
            self.exact = self.number("R")
            d1 = D0 * (1 - self.exact / 100) ** 0.5 if self.exact < 100 else None
        except ValueError:
            self.exact = d1 = None
        self.fill("d1", d1, 3)

    def fill(self, key, x, digits):
        """Write a number into a field without starting its own reaction."""
        self.lock = True
        self.var[key].set("" if x is None else f"{x:.{digits}f}".rstrip("0").rstrip("."))
        self.lock = False
        self.check_inputs()

    def case(self):
        """The die of the input fields; ValueError with a clear text if a value is not possible."""
        if self.exact is None:
            raise ValueError("please enter numbers")
        c = Case(self.exact, self.number("alpha"), self.number("r_in"), self.number("r_out"), self.var["mesh"].get())
        if not 1 <= c.R <= 95:
            raise ValueError(f"the drawn wire must be thinner than {D0:g} mm (reduction 1 to 95 %)")
        if c.r_in < 0 or c.r_out < 0:
            raise ValueError("a radius cannot be negative")
        common.profile(c)
        return c

    def check_inputs(self):
        """The hand check of the die in the fields, live."""
        try:
            c = self.case()
        except ValueError as err:
            text = str(err)
            self.pill.config(text="CHECK THE INPUTS", bg="#fff1cc", fg=WARN)
            self.hand.config(text="please enter numbers" if "could not convert" in text else text)
            return
        h = hand(c)
        bg, fg = {"safe": ("#e4f5e7", OK), "critical": ("#fff1cc", WARN), "breaks": ("#fde4e4", BAD)}[h["verdict"]]
        self.pill.config(text={"safe": "SAFE", "critical": "CRITICAL", "breaks": "THE WIRE SHOULD BREAK"}[h["verdict"]],
                         bg=bg, fg=fg)
        self.hand.config(text=f"Hand check: {h['force']:.0f} N needed = {100 * h['ratio']:.0f} % of the strength of "
                         f"the drawn wire. At {c.alpha:g}° it breaks from {hand_limit(c.alpha):.1f} % reduction.")

    # ------------------------------------------------------------------------------------------- start, stop
    def start(self, *args):
        """Start chain.py with these words, in its own process."""
        if running():
            return messagebox.showinfo("A run is going on", "One run at a time: the LS-DYNA student licence allows one "
                                       "job.\nWait for the end or press Stop.")
        python, none = str(Path(sys.executable).with_name("python.exe")), subprocess.DEVNULL
        test = subprocess.run([python, "-B", "-c", "import common"], cwd=CODE, capture_output=True, text=True,
                              check=False, creationflags=HIDE)
        if test.returncode:                                     # inputs.ini was changed and has a mistake
            text = test.stderr.strip().splitlines()[-1]
            return messagebox.showerror("Mistake in the inputs", text.removeprefix("ValueError: "))
        subprocess.Popen([python, "-B", str(CODE / "chain.py"), *args], cwd=CODE, stdin=none, stdout=none, stderr=none,
                         creationflags=HIDE, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.steps, self.percent, self.where = ["todo"] * 5, "", ""
        self.boxes()

    def start_die(self):
        """RUN THIS DIE: all five steps of the die in the input fields."""
        try:
            c = self.case()
        except ValueError as err:
            return messagebox.showwarning("Check the inputs", str(err))
        self.start("run", *self.words(c))

    @staticmethod
    def words(c):
        """Die c as words of the command line."""
        return ("--R", f"{c.R:g}", "--alpha", f"{c.alpha:g}", "--r_in", f"{c.r_in:g}", "--r_out", f"{c.r_out:g}",
                "--mesh", c.mesh)

    def start_step(self, n):
        """Only step n of the die in the input fields."""
        try:
            c = self.case()
        except ValueError as err:
            return messagebox.showwarning("Check the inputs", str(err))
        if not running() and (k := common.first_needed(n, c)):
            return messagebox.showinfo("One step earlier first", f"Step {n} needs the result of step {k} of this die.\n"
                                       f"Click box {k} first.")
        self.turn("This die")
        self.start("step", "--n", f"{n}", *self.words(c))

    def start_tests(self):
        """The nine published drawing tests."""
        if running() or messagebox.askokcancel(
                "Real tests", f"{len(real_tests.TESTS)} tests, each with the coarse and with the fine mesh, about "
                "70 minutes with the charger plugged in.\nTests that are already done are not run again."):
            self.start("tests")

    def start_study(self):
        """Published tests, first dies, LS-OPT loop, final die, test with new dies."""
        if running() or messagebox.askokcancel(
                "Whole study", "\n".join(f"{k}  {q}" for k, q in enumerate(STUDY, 1)) + "\n\nAbout 4 hours with "
                "the charger plugged in. Dies that are already done are not run again."):
            self.start("all")

    def start_exit(self):
        """The cross-check: search for the smallest diameter."""
        if running() or messagebox.askokcancel(
                "Smallest diameter", "About 25 dies of 10 to 15 minutes each.\nStop at any time: the next start "
                "continues, dies that are already done are not run again."):
            self.start("exit")

    def start_lsopt(self):
        """The LS-OPT loop and its final die."""
        if running() or messagebox.askokcancel(
                "LS-OPT loop", f"Up to {LSOPT['rounds'][0] * LSOPT['dies'][0] + 1:.0f} dies with the {LSOPT['mesh']} "
                "mesh, then the final die with the fine mesh (2 or 3 runs). About 2 hours."):
            self.start("lsopt")

    def start_checkpoints(self):
        """New dies test the surface of LS-OPT."""
        if lsopt_link.surface() is None:
            messagebox.showinfo("Not yet", "The new dies test the surface of LS-OPT: start the loop first.")
        elif running() or messagebox.askokcancel(
                "New dies", f"{checkpoints.COUNT} dies with the {LSOPT['mesh']} mesh, about 20 minutes.\nWhat LS-OPT "
                "expects for them is written down before the first one is simulated."):
            self.start("checkpoints")

    def stop(self):
        """End the chain and every program it started."""
        pid = running()
        if pid and messagebox.askokcancel("Stop", "Stop the run? The die that is running now must be started again."):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False,
                           creationflags=HIDE)
            self.steps = ["fail" if s == "run" else s for s in self.steps]
            self.boxes()

    # ------------------------------------------------------------------------------------------- follow the run
    def follow(self):
        """Twice a second: look what is new. A file that is just being written must not end this for good."""
        try:
            self.look()
        except (OSError, ValueError, KeyError, IndexError, tk.TclError):
            self.redo = True                                    # the next look reads the results again
        self.after(500, self.follow)

    def look(self):
        """Read the new lines of the log, show the running step."""
        if self.redo:
            self.redo = False
            self.refresh()
        if LOG.exists():
            if LOG.stat().st_size < self.pos:
                self.pos = 0
            with open(LOG, "rb") as f:
                f.seek(self.pos)
                new = f.read()
            cut = new.rfind(b"\n") + 1
            self.pos += cut
            lines = new[:cut].decode("utf-8", "replace").splitlines()
            for i, line in enumerate(lines[-400:]):
                self.take(line, old=len(lines) > 60 and i < len(lines) - 30)
            if self.start_up and self.shown and not running():
                self.choose(self.shown.name)
            self.start_up = False
        pid = running()
        if pid != self.pid:
            self.pid = pid
            self.refresh()
        if not pid and ("run" in self.steps or self.loop):      # the last run was interrupted: nothing is running now
            self.steps, self.loop = ["todo" if x == "run" else x for x in self.steps], None
            self.boxes()
            self.draw_flow()
        self.dot.config(fg=RUN if pid else "#8a939e")
        where = self.where if pid else ""
        self.hint.config(text=where or HAND, fg=RUN if where else SOFT, font=(FONT, 9, "bold" if where else "normal"))
        note = "   ·   inputs.ini was changed: close this window and open it again" if (
            INPUTS.stat().st_mtime != self.inputs_of) else (
            "   ·   ON BATTERY: about twice as slow, plug in the charger" if on_battery() else "")
        self.state_text.config(text=(f"running: {self.busy_with}" if pid else "ready") + note, fg=WARN if note else INK)

    def report_callback_exception(self, kind, err, _):
        """An error after a click: shown once, because a window without a console would hide it."""
        text = f"{kind.__name__}: {err}"
        if text not in self.told:
            self.told.add(text)
            messagebox.showerror("Not possible", str(err) if kind is RuntimeError else text)

    def take(self, line, old=False):
        """One line of the log. Lines with >> are for the boxes: step, state, die, percent; the others are text."""
        _, _, text = line.partition("  ")
        if not text.startswith(">> "):
            self.logtext.insert("end", line + "\n")
            self.logtext.see("end")
            self.last.config(text=text[:110])
            before, self.loop = self.loop, follow_loop(text, self.loop)
            if self.loop:
                at, now, k = self.loop
                self.where = now if at == 4 else f"round {k}, {now}"
            elif text.startswith("CHECKPOINT "):                                # "CHECKPOINT 2 of 6: ..."
                self.where = f"new die {text[11:].split(':')[0]}"
            elif text.startswith("REAL TEST "):                                 # "REAL TEST 3 of 9, fine mesh: ..."
                self.where = f"real test {text[10:].split(':')[0]}"
            elif before or text.startswith(("DONE", "STOPPED")):
                self.where = ""
            if self.loop != before:
                self.boxes()
                self.draw_flow()
            if not old and text.startswith(NEWS):
                self.refresh()
            return
        _, n, state, name, *more = text.split(None, 4)
        n, self.percent = int(n), more[0] if more else ""
        self.steps = ["done" if i < n - 1 and s != "warn" else state if i == n - 1 else "todo" if i >= n else s
                      for i, s in enumerate(self.steps)]
        self.busy_with = f"{name}   ·   step {n}: {STEPS[n - 1][1]} {self.percent}"
        self.boxes()
        if not old and state != "run":
            self.refresh()
            if (RUNS / name).exists():                          # a published test has its own folder
                self.show_run(name, SHOW.get(n))

    # ------------------------------------------------------------------------------------------- show results
    def refresh(self, first=False):
        """Fill the tables and pictures from the result files."""
        def n(v, digits=0):
            """A number as text, a dash if there is none."""
            return f"{v:.{digits}f}" if v else "–"
        names = [f.parent.name for f in sorted(RUNS.glob("R*/die*.csv"), key=lambda f: f.stat().st_mtime, reverse=True)]
        self.run_box.config(values=names)
        self.runs.delete(*self.runs.get_children())
        res, loop = step5_results.all_results(current=False), {r["name"]: r["round"] for r in lsopt_link.history()}
        for r in res:
            self.runs.insert("", "end", iid=r["name"], tags=("old",) if not r["current"] else (r["status"],), values=(
                r["name"], f"{r['R']:.1f}", f"{r['d1']:.2f}", f"{r['alpha']:g}°", f"{r['r_in']:g} / {r['r_out']:g}",
                r["mesh"], r["status"],
                f"{r['steady_force']:.0f}" if r["steady_force"] else f"{r['peak_force']:.0f} (peak)",
                f"{100 * r['ratio']:.1f}" if r["ratio"] else "–", step5_results.u_text(r), f"{r['pressure_max']:.0f}",
                f"{r['damage_max']:.2f}", loop.get(r["name"], "")))
        if not self.by_hand:                                    # at first: one reduction at every angle
            now = [r for r in res if r["current"]]
            self.picked = [r["name"] for r in step5_results.every_angle(now) or now[-4:]]
        self.stale = True
        if self.front == "Compare dies":
            self.show_compare()
        self.combos.delete(*self.combos.get_children())
        rows = exit_search.table()
        best = exit_search.winner(rows)
        for r in rows:
            self.combos.insert("", "end", tags=("best",) if r is best else (), values=(
                f"{r['alpha']:g}°", f"{r['r_out']:g}", n(r["exit"], 2), r["how"], n(100 * (r["load"] or 0), 1),
                n(r["corner"])))
        self.exit.show(RESULTS / "exit.png" if (RESULTS / "exit.png").exists() else None)
        self.fill_tests()
        self.rest = self.loop_at_rest()
        self.show_found()
        self.pick_card(self.chosen)
        if first and names:
            self.choose(names[0])
        elif first:
            self.help = ("Start here", "Type a die above and click RUN THIS DIE, or click box 1 to go step by step.\n"
                         "Whole study does everything by itself.")
            self.fill_tiles(None)
            self.show_topic(self.topic)

    def choose(self, name):
        """Show this run and put its die into the input fields: a click on a step box then means this die."""
        self.show_run(name)
        if not running():
            files = ("die_profile.csv", f"{name}.k", "d3plot", "prepost/animation.gif", "result.json")
            self.steps = ["done" if (self.shown / f).exists() else "todo" for f in files]
            self.boxes()
        head, _ = common.read_profile(self.shown / "die_profile.csv")
        self.exact, self.lock = head["R"], True
        for key in ("alpha", "r_in", "r_out"):
            self.var[key].set(f"{head[key]:g}")
        self.var["R"].set(f"{head['R']:g}")
        self.var["mesh"].set(next((m for m in common.MESH if str(name).endswith("_" + m)), "fine"))
        self.fill("d1", D0 * (1 - self.exact / 100) ** 0.5, 3)

    def show_run(self, name, topic=None):
        """Show the numbers, pictures and texts of this run."""
        self.shown = folder = RUNS / str(name)
        self.run_box.set(name)
        try:
            self.result = common.load(folder)[2]
        except (OSError, ValueError, KeyError):
            self.result = None
        self.help = None
        if not self.result:
            files = ("die_profile.csv", f"{name}.k", "d3plot", "prepost/animation.gif")
            done = sum((folder / f).exists() for f in files)
            self.help = (f"Step {done} is done. Next: box {done + 1}", HELP[done - 1]) if done and not self.pid else (
                "This run is not finished yet.", "")
        self.name.config(text=step5_results.title_of(self.result) if self.result else "")
        self.fill_tiles(self.result)
        self.show_topic(topic or self.topic)

    # ------------------------------------------------------------------------------------------- open files
    def open(self, path):
        """Open a file or folder in its own program."""
        if Path(path).exists():
            os.startfile(path)
        else:
            messagebox.showinfo("Not there yet", f"{Path(path).name} does not exist yet.")

    def open_run(self, what):
        """Open a file of the run on the page."""
        if not self.shown or not (self.shown / what).exists():
            return messagebox.showinfo("Not there yet", "This run has no such file yet.")
        if what == "d3plot":                                    # it works in its own folder: no files in the run
            place = Path(tempfile.gettempdir()) / "die_look_run"
            place.mkdir(exist_ok=True)
            subprocess.Popen([str(program("lsprepost")), str(self.shown / what)], cwd=place)
        else:
            self.open(self.shown / what)

    # ------------------------------------------------------------------------------------------- LS-OPT itself
    def lsopt_buttons(self, parent, folder, plots):
        """A row of buttons that open the project in LS-OPT and LS-OPT's own plots."""
        f = tk.Frame(parent, bg=WHITE)
        top = tk.Frame(f, bg=WHITE)
        top.pack(fill="x", pady=(0, self.n(4)))
        tk.Label(top, text="Open in LS-OPT:", bg=WHITE, fg=SOFT, font=(FONT, 9)).pack(side="left")
        if folder == self.loop_folder:
            self.button(top, f"Check with {checkpoints.COUNT} new dies", self.open_check, size=9).pack(
                side="right", padx=1)
        names = {"opthist": "History", "surface": "Load surface", "accuracy": "Accuracy"}
        for text, plot in (("Project", None), *((names[p], p) for p in plots)):
            self.button(f, text, lambda q=plot: self.open_lsopt(folder(), q), size=9).pack(
                side="left", fill="x", expand=True, padx=1)
        return f

    def learned_folder(self):
        """Folder of the last learning step of the cross-check, None before the first."""
        t = lsopt_link.learned_table()
        return lsopt_link.LEARN / t["folder"] if t else None

    def loop_folder(self):
        """Folder of the loop; its project is written if there is none yet."""
        if not (lsopt_link.FOLDER / "loop.lsopt").exists():
            lsopt_link.write_project()
        return lsopt_link.FOLDER

    def open_check(self):
        """The project in which LS-OPT itself checks its surface with the new dies."""
        if not lsopt_link.last_round(checkpoints.CHECK):
            return messagebox.showinfo("Not there yet", "It comes after the test with the new dies (view Checkpoints).")
        self.open_lsopt(checkpoints.CHECK, None)

    def open_lsopt(self, folder, plot):
        """The project in LS-OPT (plot = None) or one of LS-OPT's own plots."""
        if not folder or not folder.exists() or (plot and not (folder / "OptimumResults.1").exists()):
            return messagebox.showinfo("Not there yet", "LS-OPT has not finished its first round here yet.")
        if plot:
            return lsopt_viewer.view(folder, plot)
        f = next(iter(sorted(folder.glob("*.lsopt"))))
        subprocess.Popen([str(program("lsopt") / "lsoptui.exe"), str(f)], cwd=folder)


if __name__ == "__main__":
    with contextlib.suppress(AttributeError, OSError):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)          # sharp text on a scaled screen
    RESULTS.mkdir(exist_ok=True)
    RUNS.mkdir(exist_ok=True)
    Window().mainloop()
