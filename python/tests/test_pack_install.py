"""`mycel install` takes a pack from a file, and only one that would work."""
import pytest

from mycel.cli import main
from mycel.core import packs

MINE = "name: mine\nversion: {v}\ntitle: Mine\nabout: x\nchecks: [{{solver: {solver}, asks: Why}}]\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCEL_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("MYCEL_SOLVERS", raising=False)
    return tmp_path


def test_a_pack_is_installed_replaced_and_removed(home, monkeypatch, capsys):
    file = home / "any name.yaml"
    file.write_text(MINE.format(v="1.0.0", solver="tax-records"))
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert main(["install", str(file)]) == 1 and "mine" not in {p.name for p in packs()}
    assert main(["install", str(file), "--yes"]) == 0
    file.write_text(MINE.format(v="1.1.0", solver="tax-records"))
    assert main(["install", str(file), "--yes"]) == 0 and "replaces 1.0.0" in capsys.readouterr().out
    assert next(p for p in packs() if p.name == "mine").version == "1.1.0"
    assert main(["uninstall", "mine"]) == 0 and "mine" not in {p.name for p in packs()}


@pytest.mark.parametrize(("text", "why"), [
    (MINE.format(v="1.0.0", solver="no-such-solver"), "do not have"),
    (MINE.format(v="1.0.0", solver="theorem-prover"), "detects"),
    (MINE.format(v="1.0.0", solver="tax-records").replace("name: mine", "name: finance"), "comes with mycel"),
    (MINE.format(v="1.0.0", solver="tax-records").replace("name: mine", "name: ../../evil"), "not a valid pack"),
    ("name: [", "not a valid pack"),
])
def test_one_that_would_not_work_is_refused(home, capsys, text, why):
    (home / "p.yaml").write_text(text)
    assert main(["install", str(home / "p.yaml"), "--yes"]) != 0
    assert why in "".join(capsys.readouterr()) and not (home / "home" / "solvers" / "packs").exists()
