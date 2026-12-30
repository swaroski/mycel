from __future__ import annotations

import csv
import hashlib
import io
import os
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

from mycel.core import Problem, Solver

ABOUT = "the 1,428 monthly series of the M3 forecasting competition (Makridakis and Hibon, 2000), from the Monash archive on Zenodo (CC BY 4.0), in six groups in file order. The last 18 months of each are forecast without being seen. sMAPE and MASE are averages over all series, and lower is better."
SOURCE = "https://zenodo.org/api/records/4656298/files/m3_monthly_dataset.zip/content"
SHA = "80b0c1c92b6273f12d346256d3ee29489a7b081823430ad8b3a1cc01e06ccafd"
HORIZON, GROUP, SERIES = 18, 238, 1428
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    names = [f"series {a} to {a + GROUP - 1}" for a in range(1, SERIES, GROUP)]
    return names[:1] if quick else names


def series() -> list[list[float]]:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "m3" / "m3_monthly_dataset.zip"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(SOURCE, headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = reply.read(1 << 22)
        if hashlib.sha256(content).hexdigest() != SHA:
            raise ValueError(f"{SOURCE} is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z, z.open("m3_monthly_dataset.tsf") as f:
        text = f.read(1 << 22).decode("latin-1")
    return [[float(v) for v in line.rsplit(":", 1)[1].split(",")] for line in text[text.index("@data") :].split("\n")[1:] if line.strip()]


def run(case: str) -> dict:
    first = int(case.split()[1]) - 1
    picked, began = series()[first : first + GROUP], time.perf_counter()
    last = 2000 * 12
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sales.csv"
        with path.open("w", newline="") as out:
            write = csv.writer(out)
            write.writerow(("date", "item", "quantity"))
            for i, s in enumerate(picked):
                known = s[:-HORIZON]
                for k, v in enumerate(known):
                    n = last - len(known) + k
                    write.writerow((f"{n // 12}-{n % 12 + 1:02d}-01", f"{i:04d}", v))
        problem, solver = Problem(datasets={"sales": str(path)}, parameters={"horizon": HORIZON}), Solver.load("demand-forecaster")
        result = solver.solve(problem)
        data = solver.prepare(problem, solver.params(problem))
    real = np.array([s[-HORIZON:] for s in picked])
    size = np.array([np.abs(np.subtract(s[12:-HORIZON], s[: -HORIZON - 12])).mean() for s in picked])
    told = np.array([[r["forecast"], r["low"], r["high"]] for r in result.solution["forecasts"]]).reshape(len(picked), HORIZON, 3)
    ways = data.planner.at(data.sold.shape[1])
    smape = lambda p: round(float((200 * np.abs(p - real) / (np.abs(p) + np.abs(real))).mean()), 2)  # noqa: E731
    mase = lambda p: round(float((np.abs(p - real).mean(1) / size).mean()), 3)  # noqa: E731
    return {
        "status": result.status, "smape": smape(told[..., 0]), "year_before_smape": smape(ways[0]), "always_half_trend_smape": smape(ways[3]),
        "mase": mase(told[..., 0]), "year_before_mase": mase(ways[0]), "always_half_trend_mase": mase(ways[3]),
        "inside_80_percent_range": round(float(((real >= told[..., 1] - 1e-3) & (real <= told[..., 2] + 1e-3)).mean()), 4), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {k: round(sum(r[k] for r in rows) / len(rows), 3) for k in rows[0] if k not in ("case", "status", "seconds")} | {"all_checks_passed": all(r["status"] == "solved" for r in rows)}
