"""One linear model with integer variables, solved by whichever engine is
installed. Engines are imported only when used."""

from __future__ import annotations

import importlib.util
import os
import shutil
import signal
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

# engine -> (module it needs, extra that installs it)
ENGINES = {
    "highs": ("scipy", "optimize"), "scipy": ("scipy", "optimize"), "cpsat": ("ortools", "cpsat"), "pyvrp": ("pyvrp", "routing"),
    "scip": ("pyscipopt", "scip"), "z3": ("z3", "z3"), "pytest": ("pytest", "code"),
    # No included solver needs these. One that you write can name them under `compute`.
    "pyomo": ("pyomo", "pyomo"), "sympy": ("sympy", "sympy"), "simpy": ("simpy", "simpy"), "sumo": ("libsumo", "sumo"),
    "sklearn": ("sklearn", "sklearn"), "torch": ("torch", "torch"), "statsforecast": ("statsforecast", "statsforecast"),
    "duckdb": ("duckdb", "duckdb"), "polars": ("polars", "polars"), "networkx": ("networkx", "networkx"),
    "geopandas": ("geopandas", "geo"), "osmnx": ("osmnx", "geo"), "rasterio": ("rasterio", "geo"),
}
# Programs of their own, which pip does not install, and where to get them.
PROGRAMS = {
    "lean": "Lean 4 (https://lean-lang.org/install). Install it, or set MYCEL_LEAN to its folder",
    "rust": "Rust (https://rustup.rs) and a C linker. Install it, or set MYCEL_RUST to its folder",
}
INF = float("inf")


def _installed(program: str, variable: str, manager: str, ask: str) -> Path | None:
    """The folder with `bin/<program>`: the one in `variable`, or the one that
    the program names when it is found."""
    if chosen := os.environ.get(variable):
        return Path(chosen) if Path(chosen, "bin", program).is_file() else None
    found = shutil.which(program) or shutil.which(program, path=str(Path.home() / manager / "bin"))
    if not found:
        return None
    try:
        # What elan and rustup install only starts the version that is chosen, which is what this asks for.
        said = subprocess.run([found, ask], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, cwd="/")
    except (OSError, subprocess.TimeoutExpired):
        return None
    folder = Path(said.stdout.strip())
    return folder if said.returncode == 0 and (folder / "bin" / program).is_file() else None


@lru_cache(1)
def lean() -> Path | None:
    return _installed("lean", "MYCEL_LEAN", ".elan", "--print-prefix")


@lru_cache(1)
def rust() -> Path | None:
    return _installed("rustc", "MYCEL_RUST", ".cargo", "--print=sysroot")


def execute(command: list[str | Path], folder: Path, seconds: float, text: str = "", **env: str) -> tuple[int | None, str]:
    """Runs a program in `folder` with `text` as its input. Gives its exit code,
    or None when it had to be stopped, and what it printed. It sees none of the
    caller's environment, and whatever it started ends with it."""
    variables = {"PATH": f"/usr/bin{os.pathsep}/bin", "HOME": str(folder), **env}
    with subprocess.Popen([str(c) for c in command], cwd=folder, env=variables, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True) as p:
        try:
            out, _ = p.communicate(text.encode(), timeout=seconds)
            return p.returncode, out.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            return None, ""
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def build(source: str, folder: Path, seconds: float = 60) -> Path:
    """Compiles one file of Rust that uses only its standard library, and gives
    the program, to be run with `execute`."""
    require("rust")
    (folder / "main.rs").write_text(source, "utf-8")
    home = rust()
    assert home
    code, said = execute([home / "bin" / "rustc", "--edition=2021", "-O", "main.rs", "-o", "main"], folder, seconds)
    if code != 0:
        raise ValueError(f"the Rust program does not compile: {said.strip() or 'it took too long'}")
    return folder / "main"


def available(engine: str) -> bool:
    if engine in PROGRAMS:
        return {"lean": lean, "rust": rust}[engine]() is not None
    if engine not in ENGINES:
        return False
    return importlib.util.find_spec(ENGINES[engine][0]) is not None


def require(engine: str) -> None:
    if not available(engine):
        if engine in PROGRAMS:
            raise ModuleNotFoundError(f"this needs {PROGRAMS[engine]}")
        module, extra = ENGINES[engine]
        raise ModuleNotFoundError(f"this needs {module}. Install it with: pip install 'mycel[{extra}]'")


def second(engine: str, among: tuple[str, ...] = ("cpsat", "highs", "scip", "z3")) -> str | None:
    """Another engine that is installed, to put the same question to."""
    return next((e for e in among if e != engine and available(e)), None)


def confirm(model: LinearModel | None, engine: str, seconds: float, seed: int = 0) -> tuple[bool | None, str]:
    """Asks `engine` whether a problem that another one calls impossible has an
    answer after all. No model stands for one that would be too large."""
    if model is None:
        return None, "too large to write out for a second engine"
    said = model.solve(engine, seconds, seed, gap=1.0).status
    return {"infeasible": True, "unknown": None}.get(said, False), f"{engine} separately finds the problem {'possible' if said in ('optimal', 'feasible') else said}, from a model of its own"


@dataclass
class Outcome:
    # optimal: proven. feasible: stopped on time with a solution. unknown: stopped without one.
    status: str
    objective: float | None = None
    bound: float | None = None
    values: list[float] = field(default_factory=list)

    @property
    def gap(self) -> float | None:
        if self.objective is None or self.bound is None:
            return None
        return abs(self.objective - self.bound) / max(1.0, abs(self.objective))


@dataclass
class LinearModel:
    """Minimize cost·x subject to lo <= A·x <= hi and variable bounds."""

    cost: list[float] = field(default_factory=list)
    low: list[float] = field(default_factory=list)
    high: list[float] = field(default_factory=list)
    integer: list[bool] = field(default_factory=list)
    rows: list[tuple[dict[int, float], float, float]] = field(default_factory=list)

    def var(self, low: float = 0, high: float = 1, cost: float = 0, integer: bool = True) -> int:
        self.cost.append(cost)
        self.low.append(low)
        self.high.append(high)
        self.integer.append(integer)
        return len(self.cost) - 1

    def add(self, terms: dict[int, float], low: float = -INF, high: float = INF) -> None:
        self.rows.append((terms, low, high))

    def solve(self, engine: str = "highs", seconds: float = 60, seed: int = 0, gap: float = 0.0) -> Outcome:
        """`gap` is how far from proven best, as a share, still counts as optimal."""
        require(engine)
        if engine == "highs":
            return self._highs(seconds, gap)
        return {"cpsat": self._cpsat, "scip": self._scip, "z3": self._z3}[engine](seconds, seed, gap)

    def solve_in_turn(self, seconds: float) -> Outcome:
        """HiGHS, and SCIP for the second half of the time if HiGHS has not finished and SCIP is installed."""
        if not (any(self.integer) and available("scip")):
            return self.solve("highs", seconds)
        first = self.solve("highs", seconds / 2)
        if first.status in ("optimal", "infeasible"):
            return first
        other = self.solve("scip", seconds / 2)
        return first if first.values and (other.objective is None or other.objective > first.objective) else other  # type: ignore[operator]

    def _highs(self, seconds: float, gap: float) -> Outcome:
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import csr_matrix

        at, columns, values = [0], [], []
        for terms, _, _ in self.rows:
            columns.extend(terms.keys())
            values.extend(terms.values())
            at.append(len(columns))
        matrix = csr_matrix((values, columns, at), shape=(len(self.rows), len(self.cost)))
        limits = LinearConstraint(matrix, [r[1] for r in self.rows], [r[2] for r in self.rows])
        cost = np.array(self.cost, dtype=float)
        # HiGHS also stops within 1e-6 of the best, and SciPy cannot change that. Small costs are
        # made larger, or a plan that is not the best would count as proven.
        most = float(np.abs(cost).max(initial=0.0))
        scale = 1000 / most if any(self.integer) and 0 < most < 1000 else 1.0
        found = milp(
            cost * scale,
            integrality=np.array(self.integer, dtype=int),
            bounds=Bounds(self.low, self.high),
            constraints=limits if self.rows else None,
            options={"time_limit": seconds, "mip_rel_gap": gap},
        )
        if found.status == 2:
            return Outcome("infeasible")
        if found.x is None:
            return Outcome("unknown")
        x = [float(round(v)) if whole else float(v) for v, whole in zip(found.x, self.integer)]
        objective = sum(c * v for c, v in zip(self.cost, x))
        return Outcome("optimal" if found.status == 0 else "feasible", objective, None if found.mip_dual_bound is None else found.mip_dual_bound / scale, x)

    def _cpsat(self, seconds: float, seed: int, gap: float) -> Outcome:
        from ortools.sat.python import cp_model

        def whole(value: float) -> int:
            if value != round(value):
                raise ValueError(f"CP-SAT takes whole numbers only, not {value}")
            return int(value)

        model = cp_model.CpModel()
        x = [model.new_int_var(whole(lo), whole(hi), "") for lo, hi in zip(self.low, self.high)]
        for terms, low, high in self.rows:
            total = sum(whole(c) * x[i] for i, c in terms.items())
            if low == high:
                model.add(total == whole(low))
                continue
            if low > -INF:
                model.add(total >= whole(low))
            if high < INF:
                model.add(total <= whole(high))
        model.minimize(sum(whole(c) * x[i] for i, c in enumerate(self.cost) if c))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = seconds
        solver.parameters.random_seed = seed
        solver.parameters.relative_gap_limit = gap
        solver.parameters.num_workers = min(8, os.cpu_count() or 1)
        status = solver.solve(model)
        if status == cp_model.INFEASIBLE:
            return Outcome("infeasible")
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return Outcome("unknown")
        values = [float(solver.value(v)) for v in x]
        return Outcome("optimal" if status == cp_model.OPTIMAL else "feasible", solver.objective_value, solver.best_objective_bound, values)

    def _scip(self, seconds: float, seed: int, gap: float) -> Outcome:
        from pyscipopt import Model, quicksum

        model = Model()
        model.hideOutput()
        model.setParams({"limits/time": seconds, "limits/gap": gap, "randomization/randomseedshift": seed})
        x = [model.addVar(lb=lo, ub=None if hi == INF else hi, obj=c, vtype="I" if whole else "C") for c, lo, hi, whole in zip(self.cost, self.low, self.high, self.integer)]
        for terms, low, high in self.rows:
            if not terms:
                if low > 0 or high < 0:
                    return Outcome("infeasible")
                continue
            total = quicksum(c * x[i] for i, c in terms.items())
            if low > -INF:
                model.addCons(total >= low)
            if high < INF:
                model.addCons(total <= high)
        model.optimize()
        status = model.getStatus()
        if status == "infeasible":
            return Outcome("infeasible")
        if not model.getNSols():
            return Outcome("unknown")
        values = [float(round(v)) if whole else float(v) for v, whole in zip(map(model.getVal, x), self.integer)]
        return Outcome("optimal" if status in ("optimal", "gaplimit") else "feasible", sum(c * v for c, v in zip(self.cost, values)), model.getDualbound(), values)

    def _z3(self, seconds: float, seed: int, gap: float) -> Outcome:
        """Calculates in fractions, so its proof does not hang on rounding. Slow on large models."""
        from fractions import Fraction

        import z3

        exact = lambda v: z3.Q(*Fraction(v).as_integer_ratio())  # noqa: E731
        context = z3.Optimize()
        context.set(timeout=int(seconds * 1000))
        x = [(z3.Int if whole else z3.Real)(f"x{i}") for i, whole in enumerate(self.integer)]
        for v, low, high in zip(x, self.low, self.high):
            context.add(*([v >= exact(low)] if low > -INF else []), *([v <= exact(high)] if high < INF else []))
        for terms, low, high in self.rows:
            total = z3.Sum([exact(c) * x[i] for i, c in terms.items()] or [z3.RealVal(0)])
            context.add(*([total >= exact(low)] if low > -INF else []), *([total <= exact(high)] if high < INF else []))
        if any(self.cost):
            context.minimize(z3.Sum([exact(c) * x[i] for i, c in enumerate(self.cost) if c]))
        found = context.check()
        if found != z3.sat:
            return Outcome("infeasible" if found == z3.unsat else "unknown")
        model = context.model()
        values = [float(model.eval(v, model_completion=True).as_fraction()) if not whole else float(model.eval(v, model_completion=True).as_long()) for v, whole in zip(x, self.integer)]
        objective = sum(c * v for c, v in zip(self.cost, values))
        return Outcome("optimal", objective, objective, values)
