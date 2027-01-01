from __future__ import annotations

import io
import tarfile

from mycel.bench import fetched, near_best, solve_rows

ABOUT = "who fits where taken from sparse matrices in the SuiteSparse collection (CC BY 4.0). A row is a household, a column is a home, and an entry says that they fit. Rows without an entry are left out. The most households that can be housed is the structural rank, which the collection publishes. All have the same points, so this tests how many are housed and not the order."
AT_ONCE = 2
# The published structural rank and the SHA-256 of the file.
MATRICES = {
    "Pajek/Sandi_sandi": (246, "7aafb1cb0ea903abe47909f873bc483b85fd445b4818144dc8ecd8f411e7aef5"),
    "NYPA/Maragal_2": (220, "eea4e237f62b038f40d96124d989f2f46e7b3baa50ce9454f0f387f06b6a8860"),
    "LPnetlib/lp_tuff": (302, "75723bcb77a0f765211f246a12adad944d1c7e98722a3e473253f3e46fbf2e2f"),
    "LPnetlib/lp_brandy": (193, "6a5517ece5c851653acd5dfda5c454c7b2861f312baaa8c4ccc87558b05b9172"),
    "JGD_G5/IG5-10": (527, "fe24f6189bbca4138bc126d257a6da302eff56c9eaded2a7c19b2381d92058cc"),
    "JGD_Margulies/cat_ears_4_1": (304, "c852b4c11d9b4e8e7e416b6d78a51755e6dc6f6c56740f4b1265e7f72788cfb9"),
    "JGD_Margulies/flower_8_1": (497, "dec9c6c5ca318ed265c36d1612b905927d103354eab3d767890d6a0564852e11"),
    "JGD_SL6/D_10": (455, "7a4ae8ef3b749673f15e06e9e367a7e762ce387ee986ab81cf879ae9948e2ac5"),
    "JGD_SL6/D_7": (968, "4d47f82cd063608f3b90f4af87163dcc6a24d13bce37f132e5e2885b4b5bd1ea"),
    "Priebel/145bit": (964, "322c2bded8b0e2a9d09f7e39c909d7e9c827bb7fe0844810461bd574a7053984"),
}


def cases(quick: bool) -> list[str]:
    return list(MATRICES)[: 3 if quick else None]


def fits(case: str) -> tuple[int, int, list[tuple[int, int]]]:
    name = case.split("/")[1]
    content = fetched("suitesparse", f"{name}.tar.gz", f"https://suitesparse-collection-website.herokuapp.com/MM/{case}.tar.gz", MATRICES[case][1])
    with tarfile.open(fileobj=io.BytesIO(content)) as t:
        lines = t.extractfile(f"{name}/{name}.mtx").read().decode().splitlines()  # type: ignore[union-attr]
    if "symmetric" in lines[0].split():
        raise ValueError(f"{case} gives only one half of its entries")
    rows = [line.split() for line in lines if not line.startswith("%")]
    # An entry may be written out although it is 0.
    return int(rows[0][0]), int(rows[0][1]), [(int(r[0]), int(r[1])) for r in rows[1:] if len(r) < 3 or float(r[2])]


def run(case: str) -> dict:
    _, homes, pairs = fits(case)
    areas: dict[int, list[str]] = {}
    for i, j in pairs:
        areas.setdefault(i, []).append(f"a{j}")
    households = [{"household": f"h{i}", "bedrooms": 1, "income": 1000, "points": 1, "areas": ";".join(areas[i])} for i in sorted(areas)]
    r, seconds = solve_rows("housing-planner", {"households": households, "homes": [{"home": f"home {j}", "bedrooms": 1, "rent": 100, "area": f"a{j}"} for j in range(1, homes + 1)]})
    found, best = len(r.solution.get("housed", [])), MATRICES[case][0]
    return {"status": r.status, "households": len(households), "homes": homes, "housed": found, "published_most": best, "gap": round(1 - found / best, 9), "in_order_without_moves": r.baseline.get("housed"), "seconds": seconds}


summary = near_best
