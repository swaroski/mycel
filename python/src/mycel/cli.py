"""The `mycel` command."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import __version__, compute
from .core import BUILTIN, NeedsInput, Problem, Result, Solver, catalogue, classify, listing, replay, reverify, read_manifest
from .skills import skills

MARKS = {True: "pass", False: "FAIL", None: "not run"}


def _checks(checks) -> bool:
    for c in checks:
        print(f"  [{MARKS[c.passed]:>7}] {c.name} ({c.kind}{'' if c.required else ', advisory'}): {c.detail}")
    return all(c.passed for c in checks if c.required)


def _show(result: Result) -> None:
    print(f"{result.solver}: {result.status}\n{result.summary}")
    for q in result.questions:
        print(f"  ? {q}")
    if result.metrics:
        print("\nMetrics")
        for name, value in result.metrics.items():
            against = result.baseline.get(name)
            print(f"  {name}: {value}" + (f"  (baseline {against})" if against is not None and name != "name" else ""))
    if result.findings:
        print("\nFindings")
        for f in result.findings:
            print(f"  [{f.status}] {f.text}")
    if result.verification:
        print("\nVerification")
        _checks(result.verification)
    if result.alternatives:
        print("\nOther candidates")
        for c in result.alternatives:
            print(f"  {c.name}: {'passed' if c.verified else 'did not pass'}, {c.metrics}")


def _problem(args) -> Problem:
    problem = Problem.from_file(args.config) if args.config else Problem()
    extra = dict(d.split("=", 1) if "=" in d else (Path(d).stem, d) for d in args.dataset)
    update = {"datasets": {**problem.datasets, **extra}, "constraints": problem.constraints + args.constraint}
    if args.objective:
        update["objective"] = args.objective
    if args.seed is not None:
        update["seed"] = args.seed
    return problem.model_copy(update=update)


def _solve(args) -> int:
    problem = _problem(args)
    name = args.solver
    if name == "auto":
        ranked = classify(problem)
        if not ranked:
            raise NeedsInput("No installed solver suits this problem. Describe the objective or add datasets.")
        name = ranked[0][0]
    on_step = (lambda step: print(json.dumps(step), file=sys.stderr, flush=True)) if args.progress else None
    result = Solver.load(name).solve(problem, verify=not args.no_verify, max_iterations=args.max_iterations, time_limit=args.time_limit, on_step=on_step)
    if args.json:
        print(result.model_dump_json())
    else:
        _show(result)
    if args.out != "none":
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        folder = result.save(args.out or Path("mycel-runs") / f"{result.solver}-{stamp}-{result.record['solution_sha256'][:8]}")
        if not args.json:
            print(f"\nSaved to {folder}")
    return 0 if result.status == "solved" else 2


def _again(run):
    def command(args) -> int:
        checks = run(args.run_folder)
        if args.json:
            print(json.dumps([c.model_dump() for c in checks]))
        else:
            _checks(checks)
        return 0 if all(c.passed for c in checks if c.required) else 2

    return command


def _install(args) -> int:
    from .registry import install, standing

    def agree(manifest, origin, files) -> bool:
        print(f"{manifest.name} {manifest.version} ({manifest.license}) from {origin['source']}, commit {origin['commit'][:12]}\n  {manifest.summary}")
        print(f"  asks for: {', '.join(k.replace('_', ' ') for k, v in manifest.permissions.items() if v) or 'no permissions'}\n  {len(files)} files: {', '.join(files[:12])}{' ...' if len(files) > 12 else ''}")
        missing = [e for e in manifest.compute if not compute.available(e)]
        if missing:
            print(f"  it also needs {', '.join(missing)}, which is not installed")
        if signer := origin["signer"]:
            owns = origin["source"].removeprefix("github:").split("/")[0].lower() == signer.lower()
            print(f"  Signed by {signer}, {'who owns the repository' if owns else 'who does not own the repository'}.")
        else:
            print("  It is not signed.")
        found, same = standing(manifest.name, origin["sha256"])
        if same:
            print(f"  {found.reviewer} read this version on {found.reviewed_on}: {found.notes}")
        elif found:
            print(f"  Nobody has reviewed this version. {found.reviewer} read version {found.version}, which `mycel install {found.name}` gets you.")
        else:
            print("  Nobody has reviewed it for you.")
        print("  Its code runs with your permissions when you use it from this command.")
        return args.yes or input("Install it? [y/N] ").strip().lower() == "y"

    done = install(args.source, agree)
    print(f"Installed {done[0].name} {done[0].version}" if done else "Nothing was installed.")
    return 0 if done else 1


def _review(args) -> int:
    from .registry import review

    entry, places = review(args.source, Path(args.to))
    print(f"{entry['name']} {entry['version']} is in {args.to}. None of its code has run.\n")
    print("Look at these first, and then read the rest:\n" + "\n".join(f"  {p}" for p in places) if places else "Nothing in it stands out. Read all of it still.")
    print(f"\nIf you would trust it, add this to python/src/mycel/reviewed.json with your part filled in:\n{json.dumps(entry, indent=2)}")
    return 0


def _sign(args) -> int:
    from .registry import SIGNATURE, sign

    files = sign(Path(args.folder), args.signer, Path(args.key).expanduser())
    print(f"Signed {len(files)} files as {args.signer}: {', '.join(files)}\nPublish {SIGNATURE} with them. A change to any of them, or a file you do not publish, breaks it.")
    return 0


def _flow(args) -> int:
    import yaml

    from .flow import save

    try:
        raw = yaml.safe_load(Path(args.definition).read_text("utf-8"))
    except yaml.YAMLError as e:
        raise ValueError(f"{args.definition} is not valid YAML or JSON: {e}") from e
    if not isinstance(raw, dict):
        raise ValueError(f"{args.definition} does not describe a flow")
    print(f"Saved to {save(raw, Path(args.to))}. Name {Path(args.to).resolve()} in MYCEL_SOLVERS to use it by name.")
    return 0


def _write(args) -> int:
    from .written import write

    folder = write(json.loads(Path(args.definition).read_text("utf-8")), Path(args.to), Path(args.beside) if args.beside else None)
    print(f"Saved to {folder}")
    return 0


def _uninstall(args) -> int:
    from .registry import uninstall

    uninstall(args.name)
    print(f"Removed {args.name}")
    return 0


def _list(args) -> int:
    needle = " ".join(getattr(args, "words", []) or []).lower()
    if getattr(args, "online", False):
        from .registry import online

        repos = online(args.words)
        print(json.dumps(repos) if args.json else "\n".join(f"{r['source']} ({r['stars']} stars)\n  {r['about']}" for r in repos) or "No public repository matches.")
        return 0 if repos else 1
    found = [m for m in catalogue() if needle in f"{m.name} {m.summary} {' '.join(m.keywords)}".lower()]
    if args.json:
        names = {m.name for m in found}
        print(json.dumps([s for s in listing() if s["name"] in names]))
    else:
        for m in found:
            print(f"{m.name} {m.version}\n  {m.summary}")
        from .registry import reviews

        have = {m.name for m in catalogue()}
        for r in reviews():
            if r.name not in have and needle in f"{r.name} {r.notes}".lower():
                print(f"{r.name} {r.version}, not installed. {r.reviewer} reviewed it on {r.reviewed_on}\n  {r.notes}")
    return 0 if found else 1


def _inspect(args) -> int:
    solver = Solver.load(args.solver)
    m = solver.manifest
    if args.json:
        print(json.dumps({**m.model_dump(), "parameters": solver.Params.model_json_schema()}))
        return 0
    print(f"{m.name} {m.version} ({m.license})\n{m.summary}\nObjective: {m.objective}\n\nDatasets")
    for role, spec in m.datasets.items():
        print(f"  {role}{'' if spec.required else ' (optional)'}: {spec.description}")
        print(f"    columns: {', '.join(spec.columns)}" + (f"; optional: {', '.join(spec.optional_columns)}" if spec.optional_columns else ""))
    if m.outputs:
        print("\nTables it makes")
        for name, table in m.outputs.items():
            print(f"  {name}: {table.description}")
    print("\nConstraints")
    for name, about in m.constraints.items():
        print(f"  {name}: {about}")
    print("\nParameters")
    for name, spec in solver.Params.model_json_schema().get("properties", {}).items():
        print(f"  {name} = {spec.get('default')}: {spec.get('description', '')}")
    print("\nCompute")
    for engine in m.compute + m.optional_compute:
        print(f"  {engine}: {'installed' if compute.available(engine) else 'not installed'}{'' if engine in m.compute else ' (optional)'}")
    print("\nVerification")
    for v in m.verification:
        print(f"  {v}")
    print("\nLimitations")
    for v in m.limitations:
        print(f"  {v}")
    return 0


def _skills(_args) -> int:
    for s in skills().values():
        print(f"{s.name} {s.version}\n  {s.about}")
    return 0


def _benchmark(args) -> int:
    from .bench import run

    return run(args.solver, out=args.out, quick=args.quick)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mycel", description="Solve problems with answers that are checked and can be re-run.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name: str, run, about: str):
        sub = commands.add_parser(name, help=about, description=about)
        sub.set_defaults(run=run)
        return sub

    p = command("list", _list, "List the installed solvers.")
    p.add_argument("--json", action="store_true")
    p = command("search", _list, "Find an installed solver by word.")
    p.add_argument("words", nargs="+")
    p.add_argument("--online", action="store_true", help="look on GitHub for repositories with the topic mycel-solver")
    p.add_argument("--json", action="store_true")
    p = command("install", _install, "Install a solver from GitHub.")
    p.add_argument("source", help="github:owner/repository, then /folder and @version if needed")
    p.add_argument("--yes", action="store_true", help="do not ask first")
    p = command("review", _review, "Download a solver to read it, and get the entry for the list of reviewed solvers.")
    p.add_argument("source", help="github:owner/repository, then /folder and @version if needed")
    p.add_argument("--to", required=True, help="a new folder to put it in")
    p = command("sign", _sign, "Sign a solver you publish with your SSH key, so that others can tell it is yours.")
    p.add_argument("folder")
    p.add_argument("--as", dest="signer", required=True, metavar="NAME", help="your GitHub name. GitHub has to list the key for it")
    p.add_argument("--key", default="~/.ssh/id_ed25519", help="your private SSH key (default: ~/.ssh/id_ed25519)")
    p = command("uninstall", _uninstall, "Remove an installed solver.")
    p.add_argument("name")
    p = command("flow", _flow, "Make a solver out of other solvers, from a file that lists the steps.")
    p.add_argument("definition")
    p.add_argument("--to", default=".", help="the folder to put it in")
    p = command("write", _write, "Make a solver folder from the JSON the web app sends, and load it once.")
    p.add_argument("definition")
    p.add_argument("--to", default=".", help="the folder to put it in")
    p.add_argument("--beside", help="the folder it will be moved to, where its name has to be free")
    p = command("inspect", _inspect, "Show what a solver takes, does and cannot do.")
    p.add_argument("solver")
    p.add_argument("--json", action="store_true")
    command("skills", _skills, "List the skills solvers and agents can share.")
    p = command("solve", _solve, "Solve a problem. Exits 0 only when the solution passed every required check.")
    p.add_argument("solver", help="a solver's name, a folder with a solver.yaml, or auto")
    p.add_argument("--config", help="the problem as YAML or JSON")
    p.add_argument("--dataset", action="append", default=[], metavar="ROLE=FILE")
    p.add_argument("--constraint", action="append", default=[], metavar="'NAME >= NUMBER'")
    p.add_argument("--objective")
    p.add_argument("--seed", type=int)
    p.add_argument("--max-iterations", type=int, default=5)
    p.add_argument("--time-limit", type=float, default=60.0, help="seconds one round of solving may take")
    p.add_argument("--no-verify", action="store_true", help="skip the checks; the result is then marked unverified")
    p.add_argument("--out", help="folder for the run, or none (default: mycel-runs/...)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--progress", action="store_true", help="write each finished step to stderr as JSON")
    p = command("verify", _again(reverify), "Check a saved solution again without solving.")
    p.add_argument("run_folder")
    p.add_argument("--json", action="store_true")
    p = command("replay", _again(replay), "Solve a saved problem again and compare.")
    p.add_argument("run_folder")
    p.add_argument("--json", action="store_true")
    p = command("benchmark", _benchmark, "Run a solver's benchmark.")
    p.add_argument("solver", choices=[read_manifest(f).name for f in sorted(BUILTIN.iterdir()) if (f / "bench.py").is_file()])
    p.add_argument("--quick", action="store_true", help="a smaller run")
    p.add_argument("--out", help="write the results to this JSON file")

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except NeedsInput as e:
        print("\n".join(e.questions), file=sys.stderr)
    except (LookupError, ModuleNotFoundError, FileNotFoundError, ValueError, OSError, EOFError) as e:
        print(e, file=sys.stderr)
    return 1
