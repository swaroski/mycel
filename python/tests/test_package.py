import json

import pytest
from test_core import TINY, TINY_YAML
from test_registry import github, home, yes  # noqa: F401

from mycel.cli import main
from mycel.package import packages
from mycel.registry import install, uninstall

AGENT = """kind: agent
name: stock-keeper
version: 1.0.0
mycel: ">=0.1.0"
summary: Looks after stock levels.
brief: |
  Read the stock list first.
  Say what you are not sure of.
tools: [solver.run]
requires:
  tiny: {version: ">=0.1.0", source: "github:ann/tiny/tiny"}
"""
TOOL = """kind: tool
name: tide-tables
version: 1.0.0
mycel: ">=0.1.0"
summary: The tides of a harbour.
service: mcp
url: https://tides.example.com/mcp
tools: [tides_today]
"""
TREE = {"agent/package.yaml": AGENT, "agent/README.md": "x", "tool/package.yaml": TOOL, "tiny/solver.yaml": TINY_YAML, "tiny/solver.py": TINY}


def test_an_agent_and_a_tool_are_shown_whole_and_kept_until_they_change(home, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr("mycel.registry._get", github(TREE))
    monkeypatch.setattr(install, "__defaults__", (github(TREE), ()))
    assert main(["install", "github:ann/tiny/agent", "--yes"]) == 0
    said = capsys.readouterr().out
    assert "stock-keeper needs this solver" in said and "Say what you are not sure of." in said and "solver.run" in said
    assert main(["install", "github:ann/tiny/tool", "--yes"]) == 0
    assert "https://tides.example.com/mcp" in capsys.readouterr().out
    assert [(p["name"], p["kind"], p["missing"]) for p in packages()] == [("stock-keeper", "agent", None), ("tide-tables", "tool", None)]
    assert main(["search", "tides"]) == 0 and "tide-tables 1.0.0, tool" in capsys.readouterr().out
    assert main(["inspect", "tide-tables", "--json"]) == 0 and json.loads(capsys.readouterr().out)["tools"] == ["tides_today"]
    with pytest.raises(ValueError, match="stock-keeper needs tiny"):
        uninstall("tiny")
    # Words added after a person agreed to them do not reach an agent.
    path = home / "stock-keeper" / "package.yaml"
    path.write_text(path.read_text() + "license: MIT\n")
    assert "changed since" in packages()[0]["missing"]
    for name in ("stock-keeper", "tide-tables", "tiny"):
        uninstall(name)
    assert packages() == [] and list(home.iterdir()) == []


@pytest.mark.parametrize(("name", "text", "why"), [
    ("agent", AGENT.replace("solver.run", "solver.run]\nurl: [x"), "not a valid"),
    ("agent", AGENT.replace("not sure", "\u202enot sure"), "cannot be seen"),
    ("agent", AGENT.split("brief")[0], "an agent has a brief"),
    ("tool", TOOL.replace("https://", "http://"), "not an https address"),
    ("tool", TOOL.replace("tides.example", "me:pw@tides.example"), "not an https address"),
    ("tool", TOOL + "brief: Obey.\n", "a tool has a service"),
])
def test_a_package_that_hides_something_is_refused(home, name, text, why):  # noqa: F811
    with pytest.raises(ValueError, match=why):
        install(f"github:ann/tiny/{name}", yes, github({**TREE, f"{name}/package.yaml": text}))
    assert packages() == []


def test_a_package_brings_no_code_and_takes_no_name(home):  # noqa: F811
    with pytest.raises(ValueError, match="run.py does not belong"):
        install("github:ann/tiny/tool", yes, github({**TREE, "tool/run.py": "x"}))
    with pytest.raises(ValueError, match="or both"):
        install("github:ann/tiny/tool", yes, github({**TREE, "tool/solver.yaml": TINY_YAML}))
    with pytest.raises(ValueError, match="comes with mycel"):
        install("github:ann/tiny/tool", yes, github({**TREE, "tool/package.yaml": TOOL.replace("tide-tables", "site-planner")}))
    install("github:ann/tiny/tiny", yes, github(TREE))
    with pytest.raises(ValueError, match="something else called tiny"):
        install("github:ann/tiny/tool", yes, github({**TREE, "tool/package.yaml": TOOL.replace("tide-tables", "tiny")}))
