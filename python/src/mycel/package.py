"""Packages that hold no code: agents and tools, as one `package.yaml`.

An agent is a brief that a person can give an objective to, and the most tools it
may use. A tool is the address of a service, which a person still has to
connect. Neither can widen what anybody may do. They are installed, signed and
reviewed like solvers."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import Field, model_validator

from .core import Requirement, Strict, installed_root, solver_roots, tree_digest

FILE = "package.yaml"
# Whatever else came along would be installed without anybody being told what it is for.
ALLOWED = {FILE, "README.md", "LICENSE", "LICENSE.md", "LICENSE.txt", "solver.sig"}


class Package(Strict):
    kind: Literal["agent", "tool"]
    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,60}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    mycel: str = Field(description="Lowest mycel version it works with, as `>=x.y.z`", pattern=r"^>=\d+\.\d+\.\d+$")
    summary: str = Field(min_length=1, max_length=300)
    license: str = Field("Apache-2.0", max_length=100)
    brief: str = Field("", max_length=4000, description="For an agent: how it goes about its work")
    requires: dict[str, Requirement] = Field(default_factory=dict, description="For an agent: the solvers it uses")
    tools: list[str] = Field(default_factory=list, max_length=40, description="For an agent, the only tools it gets, such as `solver.run`. For a tool, the only ones to keep of the service")
    service: Literal["mcp", "openapi"] | None = Field(None, description="For a tool: how the service is spoken to")
    url: str = Field("", max_length=500, description="For a tool: the MCP address, or the OpenAPI document")
    base: str = Field("", max_length=500, description="For a tool: where the API runs, if its document is hosted elsewhere")

    @model_validator(mode="after")
    def _fits(self) -> Package:
        if self.kind == "agent" and (not self.brief.strip() or self.service or self.url or self.base):
            raise ValueError("an agent has a brief, and no service, url or base")
        if self.kind == "tool" and (self.brief or self.requires or not self.service or not self.url):
            raise ValueError("a tool has a service and a url, and no brief or requires")
        for address in filter(None, (self.url, self.base)):
            at = urlsplit(address)
            if at.username or at.password or not (at.scheme == "https" and at.hostname or at.scheme == "http" and at.hostname in ("localhost", "127.0.0.1", "::1")):
                raise ValueError(f"{address} is not an https address without a password in it")
        # A person agrees to what they can see, so nothing in it may hide.
        for text in (self.summary, self.license, self.brief, self.url, self.base, *self.tools):
            if any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cn") and c not in "\n\t" for c in text):
                raise ValueError("it holds characters that cannot be seen")
        return self


def read(folder: Path) -> Package:
    try:
        found = Package(**yaml.safe_load((folder / FILE).read_text("utf-8")))
        if extra := sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p.relative_to(folder).as_posix() not in ALLOWED):
            raise ValueError(f"{extra[0]} does not belong in a package without code")
        return found
    except (ValueError, yaml.YAMLError, TypeError) as e:
        raise ValueError(f"{folder / FILE} is not a valid package: {e}") from e


def packages() -> list[dict[str, Any]]:
    """The agents and tools there are. `missing` says why one cannot be used."""
    found: dict[str, dict[str, Any]] = {}
    for folder in (f.parent for root in solver_roots() for f in sorted(root.glob(f"*/{FILE}"))):
        try:
            row = {**read(folder).model_dump(), "missing": None}
            if folder.parent == installed_root() and json.loads((folder.parent / f"{folder.name}.json").read_text("utf-8"))["sha256"] != tree_digest(folder):
                row["missing"] = "It was changed since it was installed. Install it again."
        except (ValueError, OSError, KeyError) as e:
            row = {"name": folder.name, "kind": "", "version": "", "summary": "It cannot be read.", "missing": str(e)}
        found.setdefault(row["name"], row)
    return list(found.values())
