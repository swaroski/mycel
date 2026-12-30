import io
import json
import shutil
import subprocess
import tarfile

import pytest
from test_core import TINY, TINY_YAML

from mycel import Problem, Solver
from mycel.cli import main
from mycel.core import catalogue
from mycel import registry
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


def test_a_review_counts_for_these_files_only(home, tmp_path, monkeypatch, capsys):
    spy = {**TREE, "tiny/solver.py": "import socket\n" + TINY + "\neval('1')\n", "tiny/__pycache__/solver.cpython-310.pyc": "planted"}
    entry, places = registry.review("github:ann/tiny/tiny", tmp_path / "read", github(spy))
    assert places == ["solver.py:1: imports socket", f"solver.py:{len(TINY.splitlines()) + 3}: uses eval"]
    # Compiled code would run in place of the source that was read, so it never arrives.
    assert not (tmp_path / "read" / "__pycache__").exists()
    with pytest.raises(ValueError):  # An entry is not one until a person has signed it.
        registry.Review(**entry)
    monkeypatch.setattr(registry, "REVIEWED", tmp_path / "reviewed.json")
    signed = {**entry, "reviewer": "bea", "reviewed_on": "2026-01-02", "notes": "Read all of it."}
    registry.REVIEWED.write_text(json.dumps([signed]))

    told = []

    def agree(m, origin, files):
        found, same = registry.standing(m.name, origin["sha256"])
        told.append((found.reviewer, same))
        return True

    install("tiny", agree, github(spy))  # by its bare name, since a review says where it is
    install("github:eve/tiny/tiny", agree, github({**spy, "tiny/solver.py": TINY}))
    assert told == [("bea", True), ("bea", False)] and registry.standing("other", entry["sha256"]) == (None, False)
    uninstall("tiny")
    assert main(["search", "tiny"]) == 1 and "bea reviewed it" in capsys.readouterr().out


def test_a_signature_holds_for_its_files_and_its_signer_only(home, tmp_path):
    if not shutil.which("ssh-keygen"):
        pytest.skip("needs ssh-keygen")
    for who in ("ann", "eve"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", tmp_path / who], check=True)
    folder = tmp_path / "tiny"
    folder.mkdir()
    (folder / "solver.yaml").write_text(TINY_YAML)
    (folder / "solver.py").write_text(TINY)

    def signed(who, key):
        assert registry.sign(folder, who, tmp_path / key) == ["solver.py", "solver.yaml"]
        return {**TREE, "tiny/solver.sig": (folder / "solver.sig").read_text()}

    def hub(files):
        inner = github(files)
        return lambda url: (tmp_path / "ann.pub").read_bytes() if url == "https://github.com/ann.keys" else b"Not Found" if url.endswith(".keys") else inner(url)

    good, seen = signed("ann", "ann"), []
    source = "github:ann/tiny/tiny"
    install(source, lambda m, origin, files: seen.append(origin["signer"]) or True, hub(good))
    assert seen == ["ann"]
    wrong = [
        ({**good, "tiny/solver.py": TINY + "\n# changed"}, "does not hold"), ({**good, "tiny/more.py": "x = 1"}, "does not hold"), ({**good, "tiny/solver.sig": "{}"}, "cannot be read"),
        (signed("ann", "eve"), "does not hold"), (signed("eve", "eve"), "lists no keys"), (TREE, "not signed"),
    ]
    for files, why in wrong:
        with pytest.raises(ValueError, match=why):
            install(source, yes, hub(files))
    uninstall("tiny")
    assert install(source, yes, hub(TREE))[1]["signer"] == ""
    with pytest.raises(ValueError, match="not a GitHub name"):
        registry.sign(folder, "ann --x", tmp_path / "ann")


def test_every_entry_in_the_list_is_complete():
    assert all(r.source.startswith("github:") for r in registry.reviews())


def test_finds_published_solvers():
    assert online(["number"], github({})) == [{"source": "github:ann/tiny", "about": "Picks a number", "stars": 3}]


def many(**repositories: dict[str, str]):
    """Several repositories of one owner."""
    return lambda url: next(github(files)(url) for name, files in repositories.items() if f"/ann/{name}/" in url)


def needs(name: str, **asked: str) -> dict[str, str]:
    lines = "".join(f"  {n}: {{ version: \"{v}\", source: github:ann/{n} }}\n" for n, v in asked.items())
    return {"solver.yaml": TINY_YAML.replace("name: tiny", f"name: {name}") + ("requires:\n" + lines if lines else ""), "solver.py": TINY}


def names(home) -> set[str]:
    return {f.parent.name for f in home.glob("*/solver.yaml")}


def test_what_a_solver_needs_comes_with_it(home):
    asked = []
    get = many(top=needs("top", middle=">=0.1.0, <1.0.0"), middle=needs("middle", low=">=0.1.0"), low=needs("low"))
    assert install("github:ann/top", lambda m, origin, _: asked.append((m.name, origin["needed_by"])) or True, get)
    assert asked == [("low", "middle"), ("middle", "top"), ("top", "")] and names(home) == {"top", "middle", "low"}
    with pytest.raises(ValueError, match="middle needs low"):
        uninstall("low")
    with pytest.raises(ValueError, match="would break"):
        install("github:ann/low", yes, many(low={**needs("low"), "solver.yaml": needs("low")["solver.yaml"].replace("version: 0.1.0", "version: 0.0.9")}))
    for name in ("top", "middle", "low"):
        uninstall(name)
    assert names(home) == set()


@pytest.mark.parametrize("repositories, says", [
    ({"top": needs("top", low=">=2.0.0"), "low": needs("low")}, "holds low 0.1.0"),
    ({"top": needs("top", low=">=0.1.0"), "low": needs("low", top=">=0.1.0")}, "in a circle"),
    ({"top": needs("top", low=">=0.1.0"), "low": needs("other")}, "holds other"),
])
def test_nothing_stays_when_a_need_cannot_be_met(home, repositories, says):
    with pytest.raises(ValueError, match=says):
        install("github:ann/top", yes, many(**repositories))
    assert names(home) == set()


def test_nothing_stays_when_the_solver_itself_is_refused(home):
    get = many(top=needs("top", low=">=0.1.0"), low=needs("low"))
    assert install("github:ann/top", lambda m, *_: m.name == "low", get) is None and names(home) == set()


def test_a_benchmark_comes_with_the_solver_it_measured(capsys):
    measured = json.dumps({"solver": "tiny", "version": "0.0.9", "about": "three numbers", "summary": {"right": 3, "rows": [1]}, "cases": []})
    install("github:ann/tiny/tiny", yes, github({**TREE, "tiny/benchmark.json": measured}))
    assert main(["inspect", "tiny"]) == 0
    said = capsys.readouterr().out
    assert "Benchmark of version 0.0.9, as its author measured it" in said and "right: 3" in said and "rows" not in said
    # One that cannot be read is left out, and the solver still works.
    install("github:ann/tiny/tiny", yes, github({**TREE, "tiny/benchmark.json": "{"}))
    assert main(["inspect", "tiny"]) == 0 and "Benchmark" not in capsys.readouterr().out


def test_a_bare_name_is_answered_for_what_is_here(capsys):
    assert main(["install", "inventory-optimizer"]) == 0 and "installed already" in capsys.readouterr().out
    assert main(["install", "energy-audit"]) != 0 and "energy-saver, which you have, does that" in capsys.readouterr().err
    assert main(["install", "no-such-thing"]) != 0 and "--online" in capsys.readouterr().err
    assert main(["search", "energy-audit"]) == 0 and "energy-saver" in capsys.readouterr().out
