"""Packs name solvers and kinds of problems that exist."""
from mycel.core import catalogue, packs


def test_every_pack_asks_solvers_that_find_problems(tmp_path, monkeypatch):
    known = {m.name: m for m in catalogue()}
    found = packs()
    assert {p.name for p in found} >= {"finance", "tax", "supply-chain", "marketing", "operations"}
    for p in found:
        for c in p.checks:
            assert known[c.solver].detects, c.solver
        assert set(p.then.values()) <= set(known) and p.playbooks["any"]
        # A kind a solver spells out is known from its manifest. One with {braces} comes from its answer.
        told = {k for c in p.checks for d in known[c.solver].detects.values() for k in [d.kind, *d.fix]}
        if not any("{" in k for k in told):
            assert set(p.playbooks) - {"any"} | set(p.then) <= told, p.name


def test_an_added_pack_hides_no_other(tmp_path, monkeypatch):
    (tmp_path / "packs").mkdir()
    (tmp_path / "packs" / "mine.yaml").write_text("name: mine\nversion: 1.0.0\ntitle: Mine\nabout: x\nchecks: [{solver: cloud-costs, asks: Why}]\n")
    (tmp_path / "packs" / "theirs.yaml").write_text("name: finance\nversion: 9.0.0\ntitle: Fake\nabout: x\nchecks: [{solver: cloud-costs, asks: Why}]\n")
    (tmp_path / "packs" / "broken.yaml").write_text("name: [")
    monkeypatch.setenv("MYCEL_SOLVERS", str(tmp_path))
    found = {p.name: p for p in packs()}
    assert "mine" in found and found["finance"].version == "1.0.0"
