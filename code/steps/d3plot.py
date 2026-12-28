"""
d3plot.py - reads the LS-DYNA pictures file (d3plot, d3plot01 ...) of a 2D run directly.

    d = D3plot(run_folder)
    d.times                     time of every state [s]
    s = d.state(i)              s.xy node positions (r, y); per element: s.sig (sx, sy, sz, sxy, ..) [MPa],
                                s.eps plastic strain, s.D GISSMO damage (1 = broken), s.alive (False = deleted)
    d.quads                     the 4 node numbers (from 0) of every element
Format: LS-DYNA Database Binary Output Files manual (control words, geometry, one block per state). 32 or 64 bit.
"""
from pathlib import Path
from types import SimpleNamespace

import numpy as np

END = -999999.0


class D3plot:
    """The pictures file of one run."""
    def __init__(self, folder):
        """Read the control words and the mesh, find the position of every state."""
        folder = Path(folder)
        raw = (folder / "d3plot").read_bytes()
        for self.f, i in (("<f4", "<i4"), ("<f8", "<i8")):           # word size: word 11 (file type) is 1
            w = np.frombuffer(raw[:128 * int(self.f[-1])], i)
            if w[11] == 1 and 0 < w[16] < 10_000_000:
                break
        else:
            raise ValueError(f"{folder / 'd3plot'}: format not recognised")
        self.size = int(self.f[-1])
        self.n, ngl, iu, iv, ia = int(w[16]), int(w[18]), int(w[20]), int(w[21]), int(w[22])
        self.nel, self.nv, self.nhis, maxint = int(w[31]), int(w[33]), int(w[35]), int(w[36])
        if w[19] or w[23] or w[28] or not (iu and maxint <= -10000):
            raise ValueError("d3plot: not a 2D shell run with element deletion")
        start = 64 + (int(w[57]) if w[57] > 0 else 0) + 3 * self.n
        c = np.frombuffer(raw, i, 5 * self.nel, start * self.size).reshape(-1, 5)
        self.quads, self.part = c[:, :4] - 1, c[:, 4]
        self._xy = 1 + ngl
        self._el = self._xy + 3 * self.n * (iu + iv + ia)
        self._del = self._el + self.nel * self.nv
        words = self._del + self.nel
        self._at = []                                                # (file, first byte) of every state
        self.times = []
        for f in sorted(folder.glob("d3plot[0-9]*"), key=lambda p: int(p.name[6:])):
            m = np.memmap(f, self.f, "r")
            k = 0
            while k + words <= len(m) and m[k] != END:
                self._at.append((f, k * self.size))
                self.times.append(float(m[k]))
                k += words
        self._words = words

    def state(self, i):
        """State i, counted from 0 (its fields: top of this file)."""
        f, at = self._at[i]
        m = np.array(np.memmap(f, self.f, "r", at, self._words), dtype=float)
        el = m[self._el:self._del].reshape(self.nel, self.nv)
        xy = m[self._xy:self._xy + 3 * self.n].reshape(-1, 3)[:, :2]
        return SimpleNamespace(t=m[0], xy=xy, sig=el[:, :6], eps=el[:, 6], D=el[:, 12] if self.nhis >= 6 else None,
                               alive=m[self._del:] != 0)          # D: the sixth history variable
