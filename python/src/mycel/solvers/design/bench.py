from __future__ import annotations

import csv
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "seven design problems from the literature with published best values: pressure vessel (proven, Yang and others, arXiv 1403.7793), welded beam, spring, speed reducer, three-bar truss and Himmelblau's function (Kumar and others, 2020, as listed in arXiv 2212.03711), and a gear train."
FREE = ""
# name: parameters (low, high, step), formulas (name, formula, aim, least, most), best published value
PROBLEMS = {
    "pressure vessel": (
        {"Ts": (0.0625, 6.1875, 0.0625), "Th": (0.0625, 6.1875, 0.0625), "R": (10, 200, FREE), "L": (10, 200, FREE)},
        [("cost", "0.6224*Ts*R*L + 1.7781*Th*R^2 + 3.1661*Ts^2*L + 19.84*Ts^2*R", "low", "", ""), ("g1", "0.0193*R - Ts", "", "", 0), ("g2", "0.00954*R - Th", "", "", 0), ("volume", "pi*R^2*L + 4/3*pi*R^3", "", 1296000, "")],
        6059.714335,
    ),
    "welded beam": (
        {"h": (0.1, 2, FREE), "l": (0.1, 10, FREE), "t": (0.1, 10, FREE), "b": (0.1, 2, FREE)},
        [("cost", "1.10471*h^2*l + 0.04811*t*b*(14 + l)", "low", "", ""), ("M", "6000*(14 + l/2)", "", "", ""), ("Rr", "sqrt(l^2/4 + ((h + t)/2)^2)", "", "", ""), ("J", "2*sqrt(2)*h*l*(l^2/12 + ((h + t)/2)^2)", "", "", ""), ("t1", "6000/(sqrt(2)*h*l)", "", "", ""), ("t2", "M*Rr/J", "", "", ""), ("shear", "sqrt(t1^2 + 2*t1*t2*l/(2*Rr) + t2^2)", "", "", 13600), ("bending", "504000/(b*t^2)", "", "", 30000), ("side", "h - b", "", "", 0), ("weld", "h", "", 0.125, ""), ("sag", "2.1952/(t^3*b)", "", "", 0.25), ("buckling", "4.013*30e6*sqrt(t^2*b^6/36)/196*(1 - t/28*sqrt(30e6/(4*12e6)))", "", 6000, "")],
        1.724852,
    ),
    "spring": (
        {"d": (0.05, 2, FREE), "D": (0.25, 1.3, FREE), "N": (2, 15, FREE)},
        [("weight", "(N + 2)*D*d^2", "low", "", ""), ("g1", "1 - D^3*N/(71785*d^4)", "", "", 0), ("g2", "(4*D^2 - d*D)/(12566*(D*d^3 - d^4)) + 1/(5108*d^2) - 1", "", "", 0), ("g3", "1 - 140.45*d/(D^2*N)", "", "", 0), ("g4", "(D + d)/1.5 - 1", "", "", 0)],
        0.012665232788,
    ),
    "speed reducer": (
        {"b": (2.6, 3.6, FREE), "m": (0.7, 0.8, FREE), "z": (17, 28, 1), "l1": (7.3, 8.3, FREE), "l2": (7.3, 8.3, FREE), "d1": (2.9, 3.9, FREE), "d2": (5, 5.5, FREE)},
        [("weight", "0.7854*b*m^2*(3.3333*z^2 + 14.9334*z - 43.0934) - 1.508*b*(d1^2 + d2^2) + 7.4777*(d1^3 + d2^3) + 0.7854*(l1*d1^2 + l2*d2^2)", "low", "", ""), ("g1", "27/(b*m^2*z)", "", "", 1), ("g2", "397.5/(b*m^2*z^2)", "", "", 1), ("g3", "1.93*l1^3/(m*z*d1^4)", "", "", 1), ("g4", "1.93*l2^3/(m*z*d2^4)", "", "", 1), ("g5", "sqrt((745*l1/(m*z))^2 + 16.9e6)/(110*d1^3)", "", "", 1), ("g6", "sqrt((745*l2/(m*z))^2 + 157.5e6)/(85*d2^3)", "", "", 1), ("g7", "m*z", "", "", 40), ("g8", "b/m", "", 5, 12), ("g9", "(1.5*d1 + 1.9)/l1", "", "", 1), ("g10", "(1.1*d2 + 1.9)/l2", "", "", 1)],
        2994.4244658,
    ),
    "three-bar truss": (
        {"A1": (0, 1, FREE), "A2": (0, 1, FREE)},
        [("weight", "(2*sqrt(2)*A1 + A2)*100", "low", "", ""), ("s1", "(sqrt(2)*A1 + A2)/(sqrt(2)*A1^2 + 2*A1*A2)*2", "", "", 2), ("s2", "A2/(sqrt(2)*A1^2 + 2*A1*A2)*2", "", "", 2), ("s3", "1/(A1 + sqrt(2)*A2)*2", "", "", 2)],
        263.89584338,
    ),
    "gear train": ({n: (12, 60, 1) for n in "abcd"}, [("error", "(1/6.931 - a*b/(c*d))^2", "low", "", "")], 2.7009e-12),
    "Himmelblau": (
        {"x1": (78, 102, FREE), "x2": (33, 45, FREE), "x3": (27, 45, FREE), "x4": (27, 45, FREE), "x5": (27, 45, FREE)},
        [("f", "5.3578547*x3^2 + 0.8356891*x1*x5 + 37.293239*x1 - 40792.141", "low", "", ""), ("g1", "85.334407 + 0.0056858*x2*x5 + 0.0006262*x1*x4 - 0.0022053*x3*x5", "", 0, 92), ("g2", "80.51249 + 0.0071317*x2*x5 + 0.0029955*x1*x2 + 0.0021813*x3^2", "", 90, 110), ("g3", "9.300961 + 0.0047026*x3*x5 + 0.0012547*x1*x3 + 0.0019085*x3*x4", "", 20, 25)],
        -30665.538672,
    ),
}
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return ["spring", "gear train"] if quick else [*PROBLEMS]


def run(case: str) -> dict:
    began, (parameters, formulas, best) = time.perf_counter(), PROBLEMS[case]
    with tempfile.TemporaryDirectory() as folder:
        files = {"parameters": [("parameter", "low", "high", "step"), *((n, *v) for n, v in parameters.items())], "formulas": [("name", "formula", "aim", "least", "most"), *formulas]}
        for name, content in files.items():
            with (Path(folder) / f"{name}.csv").open("w", newline="") as out:
                csv.writer(out).writerows(content)
        r = Solver.load("design-optimizer").solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in files}))
    goal = formulas[0][0]
    found = r.metrics.get(goal)
    return {"status": r.status, "found": f"{found:.9g}", "published": f"{best:.9g}", "percent_above": round(100 * (found - best) / abs(best), 5), "one_at_a_time": f"{r.baseline[goal]:.6g}", "starts_that_agree": r.metrics["starts_that_agree"], "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    return {"as_good_as_published": f"{sum(r['status'] == 'solved' and r['percent_above'] <= 0.002 for r in rows)} of {len(rows)}", "largest_percent_above": max(r["percent_above"] for r in rows), "slowest_seconds": max(r["seconds"] for r in rows)}
