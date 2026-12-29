"""Installing solvers from GitHub. A package is a folder with a `solver.yaml`
in any public repository. Repositories with the topic `mycel-solver` can be
found by `mycel search --online`. Nothing else is needed to publish one."""

from __future__ import annotations

import ast
import datetime
import io
import json
import re
import shutil
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import Field

from . import __version__
from .core import BUILTIN, Manifest, Strict, installed_root, read_manifest, tree_digest, _version

TOPIC = "mycel-solver"
REVIEWED = Path(__file__).with_name("reviewed.json")
MAX_BYTES = 50 << 20
_SOURCE = re.compile(r"^(?:github:|https://github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?((?:/[\w.-]+)*)(?:@([\w./-]+))?$")


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "mycel", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        body = reply.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError(f"{url} is larger than {MAX_BYTES >> 20} MB")
    return body


class Review(Strict):
    """One solver that a person read, at one commit. `reviewed.json` lists
    them, and is changed by pull request like the rest of mycel."""

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,60}$")
    version: str
    source: str
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Of every file in the folder, as `mycel review` prints it")
    reviewer: str = Field(min_length=1, description="The GitHub name of who read the code")
    reviewed_on: datetime.date
    notes: str = Field(min_length=1, description="What was looked at, and what a user should know")


def reviews() -> list[Review]:
    return [Review(**r) for r in json.loads(REVIEWED.read_text("utf-8"))]


def standing(name: str, sha256: str) -> tuple[Review | None, bool]:
    """The review of these very files if there is one, or else the latest of
    another version, and whether it is of these files. A commit is not enough
    to go by: what counts is the content."""
    mine = sorted((r for r in reviews() if r.name == name), key=lambda r: (r.sha256 == sha256, r.reviewed_on))
    return (mine[-1], mine[-1].sha256 == sha256) if mine else (None, False)


_REACH = {"socket", "ssl", "urllib", "http", "requests", "httpx", "aiohttp", "ftplib", "smtplib", "subprocess", "ctypes", "multiprocessing", "pickle", "marshal", "importlib", "shutil", "webbrowser"}
_RUNS = {"eval", "exec", "compile", "__import__", "system", "popen", "remove", "unlink", "rmtree", "environ", "getenv"}


def to_read(folder: Path) -> list[str]:
    """Places a reviewer should not miss: code that could reach the network,
    start programs, delete files or read secrets. An empty list proves nothing."""
    found = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        name = path.relative_to(folder).as_posix()
        if path.suffix != ".py":
            if path.suffix not in (".yaml", ".md", ".csv", ".txt", ".json", ""):
                found.append(f"{name}: not a text file this can look through")
            continue
        try:
            tree = ast.parse(path.read_bytes())
        except (SyntaxError, ValueError):
            found.append(f"{name}: not valid Python")
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                found += [f"{name}:{node.lineno}: imports {n}" for n in names if n.split(".")[0] in _REACH]
            elif isinstance(node, (ast.Name, ast.Attribute)) and (word := node.id if isinstance(node, ast.Name) else node.attr) in _RUNS:
                found.append(f"{name}:{node.lineno}: uses {word}")
    return found


def review(source: str, into: Path, get=_get) -> tuple[dict[str, Any], list[str]]:
    """Downloads a solver for someone to read, and gives the entry for
    `reviewed.json` with their part left open. Runs none of its code."""
    if into.exists():
        raise ValueError(f"{into} exists already")
    folder, origin = fetch(source, into, get)
    m = read_manifest(folder)
    return {"name": m.name, "version": m.version, "source": origin["source"], "commit": origin["commit"], "sha256": tree_digest(folder), "reviewer": "", "reviewed_on": "", "notes": ""}, to_read(folder)


def online(words: list[str], get=_get) -> list[dict[str, Any]]:
    """Public repositories that say they hold a solver."""
    query = urllib.parse.quote(" ".join([*words, f"topic:{TOPIC}"]))
    found = json.loads(get(f"https://api.github.com/search/repositories?q={query}&per_page=30"))
    return [{"source": f"github:{r['full_name']}", "about": r["description"] or "", "stars": r["stargazers_count"]} for r in found["items"]]


def fetch(source: str, into: Path, get=_get) -> tuple[Path, dict[str, str]]:
    """Downloads one solver at one commit into `into`. Runs none of its code."""
    found = _SOURCE.match(source)
    if not found or ".." in source:
        raise ValueError(f"{source!r} is not a source. Write github:owner/repository, then /folder and @version if needed")
    owner, repo, path, ref = found.groups()
    # A tag or branch can be moved later, so what is fetched and recorded is the commit.
    commit = json.loads(get(f"https://api.github.com/repos/{owner}/{repo}/commits/{urllib.parse.quote(ref or 'HEAD', safe='')}"))["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("GitHub did not name a commit")
    archive = get(f"https://codeload.github.com/{owner}/{repo}/tar.gz/{commit}")
    wanted = PurePosixPath(path.strip("/") or ".")
    size = 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar:
            inside = PurePosixPath(*PurePosixPath(member.name).parts[1:])
            # Only plain files: a link could point outside the folder.
            # Compiled code is left out: Python would run it in place of the source that people read.
            if not member.isfile() or ".." in inside.parts or inside.is_absolute() or not inside.is_relative_to(wanted) or "__pycache__" in inside.parts or inside.suffix in (".pyc", ".pyo", ".so", ".pyd"):
                continue
            size += member.size
            if size > MAX_BYTES:
                raise ValueError(f"the solver is larger than {MAX_BYTES >> 20} MB")
            target = into / inside.relative_to(wanted)
            target.parent.mkdir(parents=True, exist_ok=True)
            content = tar.extractfile(member)
            assert content is not None
            target.write_bytes(content.read())
    if not (into / "solver.yaml").is_file():
        raise ValueError(f"there is no solver.yaml in {path.strip('/') or 'the top folder'} of {owner}/{repo}")
    return into, {"source": f"github:{owner}/{repo}{path}", "ref": ref or "", "commit": commit}


def install(source: str, agree, get=_get) -> tuple[Manifest, dict[str, str]] | None:
    """Fetches a solver, shows it to `agree(manifest, origin, files)`, and keeps
    it if that returns true. An installed version of the same name is replaced.
    A bare name stands for the version of it that was reviewed last."""
    if known := [r for r in reviews() if r.name == source]:
        latest = max(known, key=lambda r: r.reviewed_on)
        source = f"{latest.source}@{latest.commit}"
    root = installed_root()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".new-") as scratch:
        folder, origin = fetch(source, Path(scratch) / "solver", get)
        manifest = read_manifest(folder)
        if any(read_manifest(f.parent).name == manifest.name for f in BUILTIN.glob("*/solver.yaml")):
            raise ValueError(f"{manifest.name} is the name of a solver that comes with mycel")
        if _version(manifest.mycel) > _version(__version__):
            raise ValueError(f"{manifest.name} needs mycel {manifest.mycel}, and this is {__version__}")
        origin["sha256"] = tree_digest(folder)
        if not agree(manifest, origin, sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())):
            return None
        target, old = root / manifest.name, Path(scratch) / "old"
        if target.exists():
            target.rename(old)
        folder.rename(target)
        (root / f"{manifest.name}.json").write_text(json.dumps(origin, indent=2) + "\n", "utf-8")
    return manifest, origin


def uninstall(name: str) -> None:
    root = installed_root()
    if not re.fullmatch(r"[a-z][a-z0-9-]+", name) or not (root / name / "solver.yaml").is_file():
        raise LookupError(f"{name!r} was not installed with mycel install")
    shutil.rmtree(root / name)
    (root / f"{name}.json").unlink(missing_ok=True)
