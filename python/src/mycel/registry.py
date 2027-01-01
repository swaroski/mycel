"""Installing solvers, agents and tools from GitHub. A package is a folder with a
`solver.yaml`, or a `package.yaml` for an agent or a tool, in any public repository. Repositories with the topic `mycel-solver` can be
found by `mycel search --online`. Nothing else is needed to publish one."""

from __future__ import annotations

import ast
import datetime
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import Field

from . import __version__, package
from .core import BUILTIN, Manifest, Pack, catalogue, read_pack, Requirement, Strict, digest, file_digest, installed_root, lacking, raw_manifest, read_manifest, _version, tree_digest

TOPIC = "mycel-solver"
AnyPackage = Manifest | package.Package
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


def _holds(folder: Path) -> bool:
    return (folder / "solver.yaml").is_file() != (folder / package.FILE).is_file()


def _raw(folder: Path) -> dict[str, Any]:
    return package.read(folder).model_dump() if (folder / package.FILE).is_file() else raw_manifest(folder)


def _read(folder: Path) -> AnyPackage:
    return package.read(folder) if (folder / package.FILE).is_file() else read_manifest(folder)


def reviews() -> list[Review]:
    return [Review(**r) for r in json.loads(REVIEWED.read_text("utf-8"))]


def standing(name: str, sha256: str) -> tuple[Review | None, bool]:
    """The review of these very files if there is one, or else the latest of
    another version, and whether it is of these files. A commit is not enough
    to go by: what counts is the content."""
    mine = sorted((r for r in reviews() if r.name == name), key=lambda r: (r.sha256 == sha256, r.reviewed_on))
    return (mine[-1], mine[-1].sha256 == sha256) if mine else (None, False)


_REACH = {"socket", "ssl", "urllib", "http", "requests", "httpx", "aiohttp", "ftplib", "smtplib", "subprocess", "ctypes", "multiprocessing", "pickle", "marshal", "importlib", "shutil", "webbrowser"}
_RUNS = {"eval", "exec", "compile", "__import__", "system", "popen", "remove", "unlink", "rmtree", "environ", "getenv", "execute", "build"}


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
    m = _read(folder)
    return {"name": m.name, "version": m.version, "source": origin["source"], "commit": origin["commit"], "sha256": tree_digest(folder), "reviewer": "", "reviewed_on": "", "notes": ""}, to_read(folder)


SIGNATURE, _SPACE = "solver.sig", "mycel-solver"
_COMPILED = (".pyc", ".pyo", ".so", ".pyd")
_PERSON = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_KEY = re.compile(r"(?:ssh|ecdsa|sk-ssh|sk-ecdsa)[\w@.-]* [A-Za-z0-9+/=]+")


def _signed_text(folder: Path) -> tuple[bytes, list[str]]:
    """What a signature covers: the name, the version and every file that an install would fetch."""
    m = _read(folder)
    files = {p.relative_to(folder).as_posix(): p for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts and p.suffix not in _COMPILED}
    files.pop(SIGNATURE, None)
    return json.dumps({"name": m.name, "version": m.version, "sha256": digest({n: file_digest(p) for n, p in files.items()})}).encode(), list(files)


def _ssh(*args: str, text: bytes) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(["ssh-keygen", *args], input=text, capture_output=True, timeout=120)
    except FileNotFoundError:
        raise ValueError("signatures need ssh-keygen, which comes with OpenSSH") from None


def sign(folder: Path, signer: str, key: Path) -> list[str]:
    """Signs a solver with an SSH key that GitHub lists for `signer`, and returns the files it covers."""
    if not _PERSON.fullmatch(signer):
        raise ValueError(f"{signer!r} is not a GitHub name")
    text, files = _signed_text(folder)
    done = _ssh("-Y", "sign", "-q", "-f", str(key), "-n", _SPACE, text=text)
    if done.returncode:
        raise ValueError(f"ssh-keygen could not sign with {key}: {done.stderr.decode(errors='replace').strip()}")
    (folder / SIGNATURE).write_text(json.dumps({"signer": signer, "signature": done.stdout.decode()}, indent=2) + "\n", "utf-8")
    return files


def signer(folder: Path, get=_get) -> str:
    """Who signed these files, by the keys GitHub lists for them, or "" when
    nobody did. A signature that does not hold is an error: someone changed
    the files, or was not who they say."""
    path = folder / SIGNATURE
    if not path.is_file():
        return ""
    try:
        said = json.loads(path.read_text("utf-8"))
        name, signature = said["signer"], said["signature"]
        if not _PERSON.fullmatch(name) or not isinstance(signature, str):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{SIGNATURE} cannot be read") from None
    lines = (" ".join(k.split()[:2]) for k in get(f"https://github.com/{name}.keys").decode("utf-8", "replace").splitlines())
    keys = [k for k in lines if _KEY.fullmatch(k)]
    if not keys:
        raise ValueError(f"it says {name} signed it, and GitHub lists no keys for {name}")
    with tempfile.TemporaryDirectory() as scratch:
        (known := Path(scratch) / "keys").write_text("".join(f"{name} {k}\n" for k in keys), "utf-8")
        (proof := Path(scratch) / "proof").write_text(signature, "utf-8")
        if _ssh("-Y", "verify", "-f", str(known), "-I", name, "-n", _SPACE, "-s", str(proof), text=_signed_text(folder)[0]).returncode:
            raise ValueError(f"its signature does not hold. The files are not the ones {name} signed, or the key is not one GitHub lists for {name}")
    return name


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
            if not member.isfile() or ".." in inside.parts or inside.is_absolute() or not inside.is_relative_to(wanted) or "__pycache__" in inside.parts or inside.suffix in _COMPILED:
                continue
            size += member.size
            if size > MAX_BYTES:
                raise ValueError(f"the solver is larger than {MAX_BYTES >> 20} MB")
            target = into / inside.relative_to(wanted)
            target.parent.mkdir(parents=True, exist_ok=True)
            content = tar.extractfile(member)
            assert content is not None
            target.write_bytes(content.read())
    if not _holds(into):
        raise ValueError(f"there is no solver.yaml or package.yaml, or both, in {path.strip('/') or 'the top folder'} of {owner}/{repo}")
    return into, {"source": f"github:{owner}/{repo}{path}", "ref": ref or "", "commit": commit}


def _users(name: str) -> dict[str, Requirement]:
    """The installed solvers that ask for `name`."""
    found = {}
    for folder in (f for f in installed_root().glob("*") if _holds(f)):
        try:
            asked = _raw(folder).get("requires") or {}
        except ValueError:
            continue  # it cannot be used as it is
        if folder.name != name and isinstance(asked, dict) and name in asked:
            found[folder.name] = Requirement(**asked[name]) if isinstance(asked[name], dict) else Requirement(version=asked[name])
    return found


def install(source: str, agree, get=_get, wanted: tuple[str, ...] = ()) -> tuple[AnyPackage, dict[str, str]] | None:
    """Fetches a solver, shows it to `agree(manifest, origin, files)`, and keeps
    it if that returns true. An installed version of the same name is replaced.
    A bare name stands for the version of it that was reviewed last.

    The solvers it requires come first, each with a question of its own, and are
    taken away again if this one is not kept. `wanted` is what led here."""
    added: list[str] = []
    try:
        done = _install(source, agree, get, wanted, added)
    except BaseException:
        for name in reversed(added):
            uninstall(name)
        raise
    if done is None:
        for name in reversed(added):
            uninstall(name)
    return done


def _install(source: str, agree, get, wanted: tuple[str, ...], added: list[str]) -> tuple[AnyPackage, dict[str, str]] | None:
    if known := [r for r in reviews() if r.name == source]:
        latest = max(known, key=lambda r: r.reviewed_on)
        source = f"{latest.source}@{latest.commit}"
    root = installed_root()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".new-") as scratch:
        folder, origin = fetch(source, Path(scratch) / "solver", get)
        raw = _raw(folder)
        name = str(raw.get("name"))
        if name in wanted:
            raise ValueError(f"{' needs '.join([*wanted[wanted.index(name):], name])}, which goes round in a circle")
        origin["needed_by"] = wanted[-1] if wanted else ""
        for other, need, here in lacking(raw):
            # Another version may be there because something else relies on it, or because the person chose it.
            if here:
                raise ValueError(f"{name} needs {other} {need.version}, and you have {here}. Install a version that suits first")
            if not need.source:
                raise ValueError(f"{name} needs {other} {need.version}, and does not say where to get it")
            got = install(need.source, agree, get, (*wanted, name))
            if got is None:
                return None
            added.append(got[0].name)
            if got[0].name != other or not need.suits(got[0].version):
                raise ValueError(f"{name} needs {other} {need.version}, and {need.source} holds {got[0].name} {got[0].version}")
        manifest = _read(folder)
        if any(read_manifest(f.parent).name == manifest.name for f in BUILTIN.glob("*/solver.yaml")):
            raise ValueError(f"{manifest.name} is the name of a solver that comes with mycel")
        if (target := root / manifest.name).exists() and (target / package.FILE).is_file() != (folder / package.FILE).is_file():
            raise ValueError(f"you have something else called {manifest.name}. Uninstall that first")
        if _version(manifest.mycel) > _version(__version__):
            raise ValueError(f"{manifest.name} needs mycel {manifest.mycel}, and this is {__version__}")
        if unhappy := [f"{user} needs {need.version}" for user, need in _users(manifest.name).items() if not need.suits(manifest.version)]:
            raise ValueError(f"{manifest.name} {manifest.version} would break what you have: {', '.join(unhappy)}")
        origin["sha256"] = tree_digest(folder)
        origin["signer"] = signer(folder, get)
        record = root / f"{manifest.name}.json"
        before = json.loads(record.read_text("utf-8")).get("signer", "") if record.is_file() else ""
        if before and origin["signer"] != before:
            raise ValueError(f"{before} signed the version of {manifest.name} you have, and this one is {'signed by ' + origin['signer'] if origin['signer'] else 'not signed'}. If that is right, uninstall yours first")
        if not agree(manifest, origin, sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())):
            return None
        old = Path(scratch) / "old"
        if target.exists():
            target.rename(old)
        folder.rename(target)
        record.write_text(json.dumps(origin, indent=2) + "\n", "utf-8")
    return manifest, origin


def install_pack(file: Path, agree) -> Pack | None:
    """Checks a pack and keeps a copy of it if `agree(pack, the one it replaces)`
    returns true. A pack is text. It brings no code, and names solvers that have to be here."""
    pack = read_pack(file)
    if any(read_pack(f).name == pack.name for f in (BUILTIN.parent / "packs").glob("*.yaml")):
        raise ValueError(f"{pack.name} is the name of a pack that comes with mycel. Give yours another")
    known = {m.name: m for m in catalogue()}
    if missing := sorted({*(c.solver for c in pack.checks), *pack.then.values()} - set(known)):
        raise ValueError(f"{pack.name} uses {', '.join(missing)}, which you do not have. Install that first")
    if silent := sorted(c.solver for c in pack.checks if not known[c.solver].detects):
        raise ValueError(f"{pack.name} looks for problems with {', '.join(silent)}, which does not report any. Its solver.yaml has no `detects`")
    target = installed_root() / "packs" / f"{pack.name}.yaml"
    if not agree(pack, read_pack(target) if target.is_file() else None):
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    new = target.with_suffix(".new")
    shutil.copyfile(file, new)
    new.replace(target)
    return pack


def uninstall(name: str) -> None:
    root = installed_root()
    if re.fullmatch(r"[a-z][a-z0-9-]+", name) and (pack := root / "packs" / f"{name}.yaml").is_file() and not _holds(root / name):
        return pack.unlink()
    if not re.fullmatch(r"[a-z][a-z0-9-]+", name) or not _holds(root / name):
        raise LookupError(f"{name!r} was not installed with mycel install")
    if users := _users(name):
        raise ValueError(f"{', '.join(users)} needs {name}. Uninstall that first")
    shutil.rmtree(root / name)
    (root / f"{name}.json").unlink(missing_ok=True)
