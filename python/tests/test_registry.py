import io
import json
import tarfile

import pytest
from test_core import TINY, TINY_YAML

from mycel import Problem, Solver
from mycel.cli import main
from mycel.core import catalogue
from mycel.registry import install, online, uninstall

COMMIT = "a" * 40


def github(files: dict[str, str], link: bool = False):
    """Answers as GitHub does, for one repository."""

    def get(url: str) -> bytes:
        if "/search/" in url:
            assert "topic%3Amycel-solver" in url
            return json.dumps({"items": [{"full_name": "ann/tiny", "description": "Picks a number", "stargazers_count": 3}]}).encode()
        if "/commits/" in url:
            return json.dumps({"sha": COMMIT}).encode()
        assert url.endswith(COMMIT), "the archive is fetched by commit, not by a name that can move"
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for name, text in files.items():
                info = tarfile.TarInfo(f"repo-{COMMIT}/{name}")
                info.size = len(text.encode())
                tar.addfile(info, io.BytesIO(text.encode()))
            if link:
                info = tarfile.TarInfo(f"repo-{COMMIT}/tiny/notes")
                info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
                tar.addfile(info)
        return out.getvalue()

    return get


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCEL_HOME", str(tmp_path / "home"))
    return tmp_path / "home" / "solvers"


TREE = {"README.md": "x", "tiny/solver.yaml": TINY_YAML, "tiny/solver.py": TINY}
yes = lambda *_: True  # noqa: E731


def test_installs_one_folder_at_one_commit_and_removes_it(home):
    seen = []
    install("github:ann/tiny/tiny@v1", lambda m, origin, files: seen.append((m.name, origin["commit"], files)) or True, github(TREE, link=True))
    assert seen == [("tiny", COMMIT, ["solver.py", "solver.yaml"])], "a link is left behind, and so is the rest of the repository"
    assert Solver.load("tiny").solve(Problem(constraints=["at_least >= 7"])).status == "solved"
    install("github:ann/tiny/tiny", yes, github({**TREE, "tiny/solver.yaml": TINY_YAML.replace("0.1.0\nmycel", "0.2.0\nmycel")}))
    assert next(m for m in catalogue() if m.name == "tiny").version == "0.2.0"
    # Code edited after it was agreed to does not run.
    (home / "tiny" / "solver.py").write_text(TINY + "\n# changed")
    with pytest.raises(LookupError, match="changed since"):
        Solver.load("tiny")
    uninstall("tiny")
    assert list(home.iterdir()) == [] and main(["inspect", "tiny"]) == 1


def test_nothing_is_kept_when_refused_or_wrong(home):
    assert install("github:ann/tiny/tiny", lambda *_: False, github(TREE)) is None
    wrong = [
        ("ann/tiny", TREE, "is not a source"), ("github:ann/tiny/../x", TREE, "is not a source"), ("github:ann/tiny", TREE, "no solver.yaml"),
        ("github:ann/tiny/tiny", {**TREE, "tiny/solver.yaml": TINY_YAML.replace("name: tiny", "name: document-audit")}, "comes with mycel"),
        ("github:ann/tiny/tiny", {**TREE, "tiny/solver.yaml": TINY_YAML.replace(">=0.1.0", ">=9.0.0")}, "needs mycel"),
        ("github:ann/tiny/tiny", {**TREE, "tiny/solver.yaml": "name: ../x"}, "not a valid"),
    ]
    for source, files, why in wrong:
        with pytest.raises(ValueError, match=why):
            install(source, yes, github(files))
    assert list(home.iterdir()) == []
    with pytest.raises(LookupError):
        uninstall("../solvers")


def test_finds_published_solvers():
    assert online(["number"], github({})) == [{"source": "github:ann/tiny", "about": "Picks a number", "stars": 3}]
