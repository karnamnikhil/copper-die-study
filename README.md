# Automated Die Optimisation for Copper Wire Drawing

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Rhino](https://img.shields.io/badge/Rhino%209-Grasshopper-555555)
![LS-DYNA](https://img.shields.io/badge/LS--DYNA-R16.1-C0561A)
![LS-PrePost](https://img.shields.io/badge/LS--PrePost-4.12-C0561A)
![LS-OPT](https://img.shields.io/badge/LS--OPT-7.0-C0561A)
![Status](https://img.shields.io/badge/Status-first%20version-D4A017)

A Python program that automates the design of a wire drawing die. It links Rhino®/Grasshopper®, LS-DYNA®, LS-PrePost®
and LS-OPT®. Each die is drawn, simulated and evaluated without manual steps, and LS-OPT proposes the next die.

The objective is the largest area reduction of a hardened copper alloy wire (CuCrZr, 2.5 mm) in one drawing pass at a
safe load.

**Result: 2.5 → 1.98 mm in one pass, an area reduction of 37.3 %.**

<img src="docs/images/best_die_lsprepost.gif" width="850" alt="the wire is pulled through the best die, shown in the LS-PrePost window">

*The best die in LS-PrePost (screen recording): effective plastic strain in the wire. The wire end is pointed before
drawing, therefore it is thin from the start. The wire end did not pass through the die, therefore its strain is even.
The die is a rigid body in the model and shows no strain.*

## Demo

<img src="docs/images/tool_demo.webp" width="850" alt="103 seconds: Rhino, LS-DYNA, LS-PrePost and LS-OPT by hand, then the same with one button">

*First each program by hand, then the same steps with one button (103 seconds). Screen recordings of the real programs,
waiting times shortened.*

## Problem

The reduction in one drawing pass is limited because the drawn wire has to carry the complete drawing force. For hardened
CuCrZr wire, used for example in additive manufacturing, no published safe limit was found. A manual study of many dies in
four separate programs is time-consuming.

## Workflow

<img src="docs/images/workflow.svg" width="680" alt="flow of the study: inputs, check of the model, LS-OPT loop with five steps for each die, final search, checks and variants">

| Step | Software | Task |
|---|---|---|
| 1 Geometry | Rhino, Grasshopper | draws the die from its parameters: diameter, half-angle, radii |
| 2 Model | Python | writes the LS-DYNA input: mesh, material, contact, motion ([example](docs/best_die.key)) |
| 3 Simulation | LS-DYNA | calculates the drawing process (2D axisymmetric, explicit) |
| 4 Post-processing | LS-PrePost | exports stress and strain plots and animations |
| 5 Evaluation | Python | calculates force, load, strain, contact pressure and damage, writes a report |
| 6 Optimisation | LS-OPT | fits a surface to all results and proposes the next die |

Load = drawing force / strength of the drawn wire (drawing stress / flow stress). The limit is 60 %, a safety factor of
1.67; at 100 % the wire breaks.

## Code

The steps for one die, shortened from [code/chain.py](code/chain.py):

```python
def run_case(c):
    """All steps for one die (c = its parameters)."""

    # 1. GEOMETRY: Rhino / Grasshopper
    step1_rhino.draw([c], log)

    # 2. MODEL: LS-DYNA keyword file (.k)
    step2_model.build(c, log)

    # 3. SIMULATION: LS-DYNA
    step3_solve.solve(c, log)

    # 4. POST-PROCESSING: LS-PrePost
    # 5. EVALUATION: force, load, strain, damage
    r, d = step5_results.analyse(c)
    prepost(c, d)
    step5_results.write(c, r, d, log)

    # 6. OPTIMISATION: LS-OPT proposes the next die
    return r
```

## Results

| Case | Friction | Half-angle | Smallest safe diameter | Area reduction |
|---|---|---|---|---|
| **Largest reduction** | 0.12 | 15° | **1.98 mm** | **37.3 %** |
| Uniform strain in the wire | 0.12 | 6° | 2.06 mm | 32.1 % |
| Low friction (very good lubrication) | 0.06 | 15° | 1.89 mm | 42.8 % |

The usual reduction for thin wire is 15 to 25 % per pass [1]. A reduction from 2.5 to 1.0 mm in one pass is not possible,
the wire breaks.

<img src="docs/images/lsopt_plot.png" width="600" alt="load over area reduction and die half-angle; the best die is marked just before the limit of 60 %">

*LS-OPT plot of the load at a friction of 0.12 (0.6 = 60 %), with labels added. The best die lies just before the limit.*

**Validation:** nine published drawing tests were simulated with the same program. The simulated drawing force differs by
3.1 % on average from the measured force. The acceptance limit was ±10 %.

| Published tests | Measured force (mean) | Simulated force (mean) | Deviation of the single tests |
|---|---|---|---|
| 4 × copper wire, 11.55 → 10 mm [2, 3] | 13,980 N | 14,484 N | −0.2 to +8.1 % |
| 5 × steel wire, 4.15 → 3.8 mm [4] | 4,221 N | 4,118 N | −3.5 to −1.0 % |

For the steel wire, one friction coefficient was fitted to the five measured forces.

**Numerical quality:** in all runs the kinetic and the hourglass energy stay below 1 % of the internal energy, without mass
scaling. Half the element size gives the same drawing force (checked with the 12° die).

Method, material data and all results: [technical report](docs/technical_report.pdf) (PDF, 6 pages).

## Quick start

Requirements: Windows, Python 3.13, Rhino 9, LS-DYNA R16.1 (the student version is sufficient), LS-PrePost 4.12,
LS-OPT 7.0.

1. Set the program paths in `inputs.ini`.
2. Install the Python packages: `pip install -r requirements.txt`
3. Open the window with `START.bat`, or use the command line in the folder `code`:

```
python -B chain.py check                    # self-test
python -B chain.py run --d1 2.1 --alpha 9   # one die
python -B chain.py lsopt                    # optimisation
python -B chain.py all                      # complete study
```

## Files

```
copper-die-study/
├── README.md           this page
├── START.bat           opens the window of the program
├── inputs.ini          all inputs with units and origin
├── requirements.txt    Python packages
├── code/
│   ├── chain.py        runs the steps, command line
│   ├── window.py       user interface
│   ├── common.py       inputs, material, die equations
│   ├── steps/          steps 1 to 5, one file each
│   ├── optimisation/   LS-OPT loop, search, variants
│   ├── checks/         published tests, self-test
│   └── gh/             Grasshopper files of the die
└── docs/               report, LS-DYNA model, pictures
```

## Limitations

- The result is a simulation. No CuCrZr wire has been drawn yet.
- The friction coefficient of 0.12 is assumed [5]. It has the largest influence on the result.
- 15° is the steepest die of the study. The published tests reach a half-angle of 12°.
- The material data come from bars [6], not from thin wire.
- Heat, strain rate, wear and the elastic deformation of the die are not included.

This is a first version and open for improvements. Next steps: a drawing test, a measurement of the friction, dies steeper
than 15° and several passes.

## Author

**Nikhil Karnam**, master's student in Intelligent Manufacturing. Contact:
[LinkedIn](https://www.linkedin.com/in/nikhil-karnam/)

## References

1. S. Kalpakjian, S. R. Schmid, *Manufacturing Engineering and Technology*, as quoted in Wikipedia,
   [Wire drawing](https://en.wikipedia.org/wiki/Wire_drawing)
2. P. Strzępek et al., *Materials* 14 (2021) 4713, [doi](https://doi.org/10.3390/ma14164713)
3. P. Strzępek et al., *Metalurgija* 61 (2022) 634–636, [paper](https://hrcak.srce.hr/273828)
4. J. Larsson, R. F. A. Pettersson, C. Korin, *Heliyon* 10 (2024) e39867,
   [doi](https://doi.org/10.1016/j.heliyon.2024.e39867)
5. G. A. S. Martínez et al., *Metals* 10 (2020) 105, [doi](https://doi.org/10.3390/met10010105)
6. Y. Wang et al., *Journal of Nuclear Materials* 543 (2021) 152546,
   [doi](https://doi.org/10.1016/j.jnucmat.2020.152546)

---

<sub>Student project. Images used courtesy of ANSYS, Inc. All product names are trademarks of their owners.</sub>
