"""Installing solvers from GitHub. A package is a folder with a `solver.yaml`
in any public repository. Repositories with the topic `mycel-solver` can be
found by `mycel search --online`. Nothing else is needed to publish one."""

from __future__ import annotations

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

from . import __version__
from .core import BUILTIN, Manifest, installed_root, read_manifest, tree_digest, _version

TOPIC = "mycel-solver"
MAX_BYTES = 50 << 20
_SOURCE = re.compile(r"^(?:github:|https://github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?((?:/[\w.-]+)*)(?:@([\w./-]+))?$")


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "mycel", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        body = reply.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError(f"{url} is larger than {MAX_BYTES >> 20} MB")
    return body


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
            if not member.isfile() or ".." in inside.parts or inside.is_absolute() or not inside.is_relative_to(wanted):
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
    it if that returns true. An installed version of the same name is replaced."""
    root = installed_root()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".new-") as scratch:
        folder, origin = fetch(source, Path(scratch) / "solver", get)
        manifest = read_manifest(folder)
        if any(read_manifest(f.parent).name == manifest.name for f in BUILTIN.glob("*/solver.yaml")):
            raise ValueError(f"{manifest.name} is the name of a solver that comes with mycel")
        if _version(manifest.mycel) > _version(__version__):
            raise ValueError(f"{manifest.name} needs mycel {manifest.mycel}, and this is {__version__}")
        if not agree(manifest, origin, sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())):
            return None
        origin["sha256"] = tree_digest(folder)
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
