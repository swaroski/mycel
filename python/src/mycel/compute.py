"""One linear model with integer variables, solved by whichever engine is
installed. Engines are imported only when used."""

from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass, field

# engine -> (module it needs, extra that installs it)
ENGINES = {"highs": ("scipy", "optimize"), "cpsat": ("ortools", "cpsat"), "pyvrp": ("pyvrp", "routing")}
INF = float("inf")


def available(engine: str) -> bool:
    return importlib.util.find_spec(ENGINES[engine][0]) is not None


def require(engine: str) -> None:
    if not available(engine):
        module, extra = ENGINES[engine]
        raise ModuleNotFoundError(f"this needs {module}. Install it with: pip install 'mycel[{extra}]'")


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
        return self._highs(seconds, gap) if engine == "highs" else self._cpsat(seconds, seed, gap)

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
        found = milp(
            np.array(self.cost, dtype=float),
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
        return Outcome("optimal" if found.status == 0 else "feasible", objective, found.mip_dual_bound, x)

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
