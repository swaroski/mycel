from __future__ import annotations

import hashlib
import os
import re
import tempfile
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "the examples of 17 rules of the W3C's ACT Rules Community Group, each a short page that is known to break the rule or not. The first run decided 247 of 269 right. The rules were then corrected with these examples in view, so later figures say less about pages never seen."
SOURCE = "https://raw.githubusercontent.com/act-rules/act-rules.github.io/9741a95ebe8921d568d1b69af73c1a2ed02532ef/_rules/"
# The file of each rule, what this solver calls it, and the file's SHA-256.
FILES = {
    "aria-hidden-no-focusable-content-6cfa84": ("hidden but can take focus", "bce536c90843bd0a11b8a06bb7d43af272ee165a7ddfe847857f909b2ffe6582"),
    "button-non-empty-accessible-name-97a4e1": ("button without name", "b52a591c6b8aefd26fa459b70407966ef2524402f28d792e179ed89a2d09c362"),
    "element-lang-valid-de46e4": ("language of part unknown", "dd4e17f47df4076c058523abc2ad36f886846a577e81105ca719af27f9ae1ab9"),
    "explicit-SVG-image-non-empty-accessible-name-7d6734": ("image without alternative", "50e87f6ac7d14582130603698d4ced0e3c9af1f75d55bc2cabb5f218eb9ee361"),
    "form-field-non-empty-accessible-name-e086e5": ("field without label", "3915d954e1f580dc63a12a7616da467b404316ab11c98903c7d75f0e2cdf7fe3"),
    "heading-non-empty-accessible-name-ffd0e9": ("empty heading", "219b2eba549e74e9ba6e7bd8ad41036bd87de5f89c0bc0865b63646188d87e06"),
    "html-page-lang-b5c3f8": ("page without language", "d33d2f21585201bbdf88a19a5fe013e8b82a08143e9cd5281e1742666a11bab8"),
    "html-page-lang-valid-bf051a": ("language of page unknown", "243957f5d3f5a2dd6a04eb35a6a426b539c2dfb0ed942e1d22d4cf75c910d8ba"),
    "html-page-non-empty-title-2779a5": ("page without title", "be757d97f2807518aae50f09c29ce7d4203b51808283751331dd5067df5ebf8e"),
    "iframe-non-empty-accessible-name-cae760": ("frame without title", "7fd4303f7b726e7e208352e012bf5e1bb30db6eba04553f06a061563f7b6bea0"),
    "image-button-non-empty-accessible-name-59796f": ("image button without name", "8908171e034e2a6ec135e86aa3d7aadc573551718bb4c6b631e643342b476bc9"),
    "image-non-empty-accessible-name-23a2a8": ("image without alternative", "475ec7f2c8ca3d17274c7bd0ea30648420c3f260e630909fde4abca7fd449ff6"),
    "link-non-empty-accessible-name-c487ae": ("link without name", "42c343fd6760aa25937cf46a57266d98e248833087478aada1260b5a8acd51ad"),
    "meta-refresh-no-delay-bc659a": ("page reloads by itself", "9bf855ca6f07964c4dd899be023ff33c0b447a603100d725c101fe74afc11683"),
    "meta-viewport-b4f0c3": ("zoom is blocked", "b3997faec7dc4ff8cbf5e0b300543c0137926b42a55c179a8809b45e9cc248ce"),
    "table-headers-attribute-refer-to-data-cells-a25f45": ("headers name no cell of the table", "d9f9e1275819df8af1d99ce4dcef6e5ebd011da54510cd57ac0c1dc16d42e0be"),
    "text-contrast-afw4f7": ("contrast too low", "8266d0500d334bebe450e85ccf58de261f119b7d637aa91a64f3b6230e598446"),
}


AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return list(FILES)[: 3 if quick else None]


def fetched(name: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "act-rules" / f"{name}.md"
    if not path.exists():
        request = urllib.request.Request(f"{SOURCE}{name}.md", headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != FILES[name][1]:
            raise ValueError(f"{name}.md is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("utf-8")


def run(case: str) -> dict:
    solver, rule = Solver.load("accessibility-auditor"), FILES[case][0]
    row = {"rule": rule, "examples": 0, "right": 0, "missed": 0, "false_alarms": 0, "left_to_a_person": 0, "checks_passed": 0}
    # Three examples are bare SVG or XML documents, which this solver does not read.
    for kind, page in re.findall(r"^#### (Passed|Failed|Inapplicable) Example \d+\s*?\n.*?```html\n(.*?)```", fetched(case), re.M | re.S):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "page.html").write_text(page, "utf-8")
            r = solver.solve(Problem(datasets={"pages": folder}))
        hit = any(f["rule"] == rule for f in r.solution["findings"])
        unsure = rule == "contrast too low" and not hit and any("For 0 more" not in f.text for f in r.findings if f.text.startswith("Contrast was worked out"))
        row["examples"] += 1
        row["checks_passed"] += r.verified
        row["left_to_a_person" if unsure else "right" if hit == (kind == "Failed") else "false_alarms" if hit else "missed"] += 1
    return row


def summary(rows: list[dict]) -> dict:
    total = lambda key: sum(r[key] for r in rows)  # noqa: E731
    return {"decided_right": f"{total('right')} of {total('examples')}", **{k: total(k) for k in ("missed", "false_alarms", "left_to_a_person")}, "reports_that_pass_every_check": f"{total('checks_passed')} of {total('examples')}"}
