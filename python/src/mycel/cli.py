"""The `mycel` command."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

import yaml

from . import __version__, compute
from .core import BUILTIN, NeedsInput, Problem, Result, Solver, catalogue, classify, listing, measured, raw_manifest, replay, reverify, read_manifest, solver_folders
from .package import Package, packages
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
    if args.example:
        if args.config or args.solver == "auto":
            raise ValueError("--example needs the name of a solver, and no --config")
        args.config = Solver.load(args.solver).folder / "example" / "problem.yaml"
    problem = _problem(args)
    name = args.solver
    if name == "auto":
        from .lessons import leaning, saved

        ranked = classify(problem, leaning([r for _, r in saved("mycel-runs")]))
        if not ranked:
            raise NeedsInput("No installed solver suits this problem. Describe the objective or add datasets.")
        name = ranked[0][0]
        from .flow import joined, save

        if made := joined(problem):
            # Kept, so that the run can be checked and repeated later.
            name = str(save(made, Path("mycel-runs") / "flows"))
            print(f"The solver for this question needs a file you did not give. Joined {' and '.join(s['solver'] for s in made['steps'])} in {name}.", file=sys.stderr)
            problem = problem.model_copy(update={"constraints": []})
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


def _check(args) -> int:
    text = sys.stdin.read() if args.answer == "-" else Path(args.answer).read_text("utf-8-sig")
    if not text.strip():
        raise ValueError("The answer is empty.")
    result = Solver.load(args.solver).solve(_problem(args).model_copy(update={"answer": text}), time_limit=args.time_limit)
    if args.json:
        print(result.model_dump_json())
        return 0 if result.verified else 2
    print("\n".join([result.summary, *result.questions]))
    if result.verification:
        print()
        _checks(result.verification)
    if both := [k for k, v in result.metrics.items() if k in result.baseline and isinstance(v, (int, float)) and not isinstance(v, bool)]:
        print(f"\n  {'':24}{'the answer':>14}{'mycel':>14}")
        for k in both:
            print(f"  {k:24}{result.metrics[k]:>14,}{result.baseline[k]:>14,}")
    for f in result.findings:
        print(f"\n{f.text}")
    return 0 if result.verified else 2


def _suggest(args) -> int:
    ranked = classify(Problem(objective=args.text))[:5]
    print(json.dumps([n for n, _ in ranked]) if args.json else "\n".join(n for n, _ in ranked) or "No installed solver suits this.")
    return 0


def _lessons(args) -> int:
    from .lessons import lessons, saved

    found = lessons([r for _, r in saved(args.runs)])
    if args.json:
        print(json.dumps([e.model_dump() for e in found]))
        return 0
    for e in found:
        print(f"{e.solver}: {e.solved} of {e.runs} runs solved, {e.median_seconds:g} seconds in the middle" + "".join(f"\n  {a}" for a in e.advice))
    print("" if found else f"There are no saved runs in {args.runs}.", end="" if found else "\n")
    return 0


def _trial(args) -> int:
    from .lessons import trial

    settings = {}
    for pair in args.set:
        name, eq, value = pair.partition("=")
        if not eq:
            raise ValueError(f"write {pair!r} as name=value")
        settings[name] = yaml.safe_load(value)
    done = trial(Solver.load(args.solver), args.runs, settings, args.time_limit, args.most)
    if args.json:
        print(json.dumps([t.model_dump() for t in done]))
        return 0
    for t in done:
        moved = ", ".join(f"{k} {v:+g}" for k, v in t.change.items()) or "the same numbers"
        print(f"{t.run}: {t.before} before, {t.after} now, {'the same answer' if t.same_answer else moved}")
    if not done:
        print(f"There is no saved run of this solver in {args.runs}.")
    return 0


def _sensitivity(args) -> int:
    from .sensitivity import CHANGES, sensitivity

    changes = sorted({s * p / 100 for p in args.by for s in (-1, 1)}) if args.by else CHANGES
    found = sensitivity(Solver.load(args.solver), _problem(args), changes, args.time_limit)
    if args.json:
        print(found.model_dump_json())
        return 0
    print(f"As given: {found.status}. " + ", ".join(f"{k} {v:g}" for k, v in found.metrics.items()))
    for t in found.trials:
        moved = ", ".join(f"{k} {v:+g}" for k, v in t.change.items() if v) or "the same numbers"
        print(f"  {t.limit} {t.tried:g} (was {t.given:g}): {t.status}" + (f", {moved}" if t.change else "") + (" (stopped on the time limit)" if t.time_limited else ""))
    return 0


def _whatif(args) -> int:
    from .scenarios import facts, spread, what_if

    problem, solver = _problem(args), Solver.load(args.solver)
    if args.facts:
        print(json.dumps(facts(problem)))
        return 0
    if not args.change and not args.scenarios:
        raise NeedsInput("say what changes with --change")
    # Each change on its own, or all of them at once, many times where they are random.
    cases = json.loads(Path(args.scenarios).read_text("utf-8")) if args.scenarios else {c: [c] for c in args.change} if args.runs == 1 and not args.together else {f"run {i + 1}": args.change for i in range(args.runs)}
    found = what_if(solver, problem, cases, args.time_limit, problem.seed, args.seconds)
    if args.json:
        print(found.model_dump_json())
        return 0
    print(f"As it is: {found.summary}")
    for s in found.scenarios if args.runs == 1 else []:
        moved = ", ".join(f"{k} {v:+g}" for k, v in s.change.items() if v) or "the same numbers"
        print(f"\n{s.name}\n  the best plan then: {s.status}" + (f", {moved}" if s.change else f". {s.summary}"))
        if s.time_limited:
            print("  time ran out, so small differences mean little. Try a longer --time-limit")
        if s.holds is not None:
            print("  the plan you have: " + ("still keeps every limit" if s.holds else "no longer works. " + "; ".join(s.breaks[:3])))
        if s.kept and s.holds:
            print("    and comes to " + ", ".join(f"{k} {v:g}" for k, v in s.kept.items() if k in s.metrics and s.metrics[k] != v))
    known = [s for s in found.scenarios if s.holds is not None]
    if args.runs > 1:
        print(f"\n{sum(s.status == 'solved' for s in found.scenarios)} of {args.runs} runs have an answer." + (f" The plan you have keeps every limit in {sum(bool(s.holds) for s in known)} of {len(known)}." if known else ""))
        print(f"\n  {'':28}{'now':>12}{'10% below':>12}{'middle':>12}{'10% above':>12}")
        for k, (low, middle, high) in spread(found).items():
            print(f"  {k:28}{found.metrics[k]:>12,g}{low:>12,g}{middle:>12,g}{high:>12,g}")
    return 0


def _react(args) -> int:
    from .scenarios import react

    path = Path(args.file)
    asked = json.loads(path.read_text("utf-8"))
    problem = Problem(**asked["problem"]).relative_to(path.parent)
    now, holds, breaks = react(Solver.load(args.solver), problem, asked["event"], asked["plan"])
    # Named as they were given, next to the event.
    inside = {role: str(Path(p).relative_to(path.parent)) for role, p in now.datasets.items()}
    print(json.dumps({"problem": now.model_copy(update={"datasets": inside}).model_dump(), "holds": holds, "breaks": breaks}))
    return 0


def _prove(args) -> int:
    from .prove import prove
    from .written import write

    with tempfile.TemporaryDirectory() as folder:
        if args.solver.endswith(".json"):
            args.solver = str(write(json.loads(Path(args.solver).read_text("utf-8")), Path(folder)))
        return _proved(args, Solver.load(args.solver), prove)


def _proved(args, solver: Solver, prove) -> int:
    config = args.config or solver.folder / "example" / "problem.yaml"
    result, checks = prove(solver, Problem.from_file(config), args.seconds, on_step=(lambda name: print(json.dumps({"step": name}), file=sys.stderr, flush=True)) if args.progress else None)
    if args.json:
        print(json.dumps({"result": result.model_dump() if result else None, "checks": [c.model_dump() for c in checks]}))
    else:
        _checks(checks)
    return 0 if all(c.passed is not False for c in checks if c.required) else 2


def _challenge(args) -> int:
    from . import challenge

    folder = Path(args.folder)
    if args.do == "new":
        if not (args.judge and args.goal and args.config):
            raise NeedsInput("A new challenge needs --judge, --goal and --config.")
        secret = args.secret if args.secret is not None else secrets.randbits(48)
        challenge.create(folder, args.title or folder.name, Solver.load(args.judge), args.goal, args.better, Problem.from_file(args.config), [Problem.from_file(h) for h in args.hidden], secret, args.seconds, args.anonymous)
    elif args.do == "enter":
        if not args.solver:
            raise NeedsInput("Say which solver enters with --solver.")
        from .written import write

        with tempfile.TemporaryDirectory() as made:
            name = str(write(json.loads(Path(args.solver).read_text("utf-8")), Path(made))) if args.solver.endswith(".json") else args.solver
            challenge.keep(folder, challenge.enter(folder, Solver.load(name), (lambda step: print(step, file=sys.stderr, flush=True)) if not args.json else None, args.why))
    c, entries = challenge.load(folder), challenge.board(folder)
    if args.json:
        # Without the reference, which would tell an entrant what to aim for.
        print(json.dumps({"challenge": c.model_dump(exclude={"reference"}), "problems": len(c.reference), "entries": entries}))
        return 0
    print(f"{c.title}: the {c.better} {c.goal}, the better. {len(c.reference)} hidden problems, judged by {c.judge}.")
    if c.simple is not None:
        print(f"The simple way is {c.simple:.1%} behind the judge's own answer.")
    if c.names:
        print(c.names)
    print(f"Share {folder / 'public'} and keep the rest to yourself." if args.do == "new" else "" if entries else "Nobody has entered yet.")
    for place, e in enumerate(entries, 1):
        behind = "" if e["behind"] is None else f", {abs(e['behind']):.1%} {'behind' if e['behind'] >= 0 else 'ahead of'} the judge's own answer"
        print(f"{place:>3}. {e['solver']} {e['version']}: {e['passed']} of {e['problems']} passed{behind}, {e['seconds']:g} s{'' if e['repeatable'] else ', another answer on a second run'}")
        for f in e["failures"]:
            print(f"       {f}")
    return 0


def _notebook(args) -> int:
    from .notebook import notebook

    text = notebook(Path(args.run_folder))
    if args.out:
        Path(args.out).write_text(text, "utf-8")
    else:
        print(text)
    return 0


def _again(run):
    def command(args) -> int:
        checks = run(args.run_folder)
        if args.json:
            print(json.dumps([c.model_dump() for c in checks]))
        else:
            _checks(checks)
        return 0 if all(c.passed for c in checks if c.required) else 2

    return command


def _show_package(p: dict) -> None:
    """Everything a person agrees to when they use an agent or a tool."""
    if p["kind"] == "agent":
        print("  An agent. It works by this brief:\n" + "\n".join(f"    {line}" for line in p["brief"].strip().splitlines()))
        print(f"  the most it may use: {', '.join(p['tools']) or 'every tool of your server'}")
    else:
        print(f"  A tool. It connects to {p['url']}" + (f", and to {p['base']}" if p["base"] else ""))
        print(f"  what it offers agents: {', '.join(p['tools']) or 'everything that service has'}")


def _install(args) -> int:
    from .registry import install, install_pack, reviews, standing

    if args.source.endswith((".yaml", ".yml")) and not args.source.startswith("github:"):
        def shown(pack, old) -> bool:
            print(f"{pack.title} ({pack.name} {pack.version}): {pack.about}" + (f"\nIt replaces {old.version}." if old else ""))
            print("\n".join(f"  {c.asks}  ({c.solver})" for c in pack.checks))
            return args.yes or input("Install it? [y/N] ").strip().lower() == "y"

        pack = install_pack(Path(args.source), shown)
        print(f"Installed {pack.name} {pack.version}. A server that runs shows it after a restart." if pack else "Nothing was installed.")
        return 0 if pack else 1
    word = args.source.lower()
    if not re.search(r"[:/]", word) and word not in {r.name for r in reviews()}:
        here = catalogue()
        if m := next((m for m in here if m.name == word), None):
            print(f"{m.name} {m.version} is installed already. `mycel inspect {m.name}` shows what it takes.")
            return 0
        does = [m.name for m in here if word.replace("-", "_") in m.problem_types]
        raise ValueError(f"No reviewed solver is called {word}. " + (f"{' and '.join(does)}, which you have, does that." if does else f"`mycel search {word} --online` looks for one on GitHub, and you install it as github:owner/repository"))

    def agree(manifest, origin, files) -> bool:
        if origin["needed_by"]:
            print(f"{origin['needed_by']} needs this solver:")
        print(f"{manifest.name} {manifest.version} ({manifest.license}) from {origin['source']}, commit {origin['commit'][:12]}\n  {manifest.summary}")
        if isinstance(manifest, Package):
            _show_package(manifest.model_dump())
        else:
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
        if not isinstance(manifest, Package):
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


def _new(args) -> int:
    from .written import write

    template = json.loads((Path(__file__).with_name("solver.template.json")).read_text("utf-8"))
    template["manifest"]["name"] = args.name
    folder = write(template, Path(args.to))
    print(f"{folder} holds a small solver that works. Try it, and then make it yours:\n  mycel solve {folder if folder.is_absolute() else f'./{folder}'} --config {folder}/example/problem.yaml")
    return 0


def _write(args) -> int:
    from .written import write

    folder = write(json.loads(Path(args.definition).read_text("utf-8")), Path(args.to), Path(args.beside) if args.beside else None)
    print(f"Saved to {folder}")
    return 0


def _literature(args) -> int:
    from .literature import save

    saved, found = save(" ".join(args.words), args.limit, Path(args.to))
    print(f"{saved} of {found:,} papers are in {args.to}. To list what they measured:\n  mycel solve literature-finder --dataset papers={args.to}")
    return 0


def _uninstall(args) -> int:
    from .registry import uninstall

    uninstall(args.name)
    print(f"Removed {args.name}")
    return 0


def _list(args) -> int:
    words = re.split(r"[\s_-]+", " ".join(getattr(args, "words", []) or []).lower())
    fits = lambda text: all(w in text.lower() for w in words)  # noqa: E731
    if getattr(args, "online", False):
        from .registry import online

        repos = online(args.words)
        print(json.dumps(repos) if args.json else "\n".join(f"{r['source']} ({r['stars']} stars)\n  {r['about']}" for r in repos) or "No public repository matches.")
        return 0 if repos else 1
    found = [m for m in catalogue() if fits(f"{m.name} {m.summary} {' '.join(m.keywords + m.problem_types)}")]
    if args.json:
        names = {m.name for m in found}
        print(json.dumps([s for s in listing() if s["name"] in names]))
    else:
        for m in found:
            print(f"{m.name} {m.version}, {m.area}\n  {m.summary}")
        from .registry import reviews

        extra = [p for p in packages() if fits(f"{p['name']} {p['summary']} {p['kind']}")]
        for p in extra:
            print(f"{p['name']} {p['version']}, {p['kind'] or 'unreadable'}\n  {p['missing'] or p['summary']}")
        have = {m.name for m in catalogue()} | {p["name"] for p in extra}
        for r in reviews():
            if r.name not in have and fits(f"{r.name} {r.notes}"):
                print(f"{r.name} {r.version}, not installed. {r.reviewer} reviewed it on {r.reviewed_on}\n  {r.notes}")
        return 0 if found or extra else 1
    return 0 if found else 1


def _show_benchmark(b: dict | None, version: str) -> None:
    if b:
        old = "" if b["version"] == version else f" of version {b['version']}"
        print(f"\nBenchmark{old}, as its author measured it\n  {b['about']}")
        for k, v in b["summary"].items():
            print(f"  {k.replace('_', ' ')}: {v}")


def _inspect(args) -> int:
    if p := next((p for p in packages() if p["name"] == args.solver), None):
        print(json.dumps(p) if args.json else f"{p['name']} {p['version']}\n{p['missing'] or p['summary']}")
        if not args.json and p["kind"]:
            _show_package(p)
        return 0
    solver = Solver.load(args.solver)
    m = solver.manifest
    folder = next((f for f in solver_folders() if raw_manifest(f).get("name") == m.name), Path(args.solver))
    if args.json:
        print(json.dumps({**m.model_dump(), "benchmark": measured(folder), "parameters": solver.Params.model_json_schema()}))
        return 0
    print(f"{m.name} {m.version} ({m.license})\n{m.summary}\nObjective: {m.objective}\n\nDatasets")
    for role, spec in m.datasets.items():
        print(f"  {role}{'' if spec.required else ' (optional)'}: {spec.description}")
        print(f"    columns: {', '.join(spec.columns)}" + (f"; optional: {', '.join(spec.optional_columns)}" if spec.optional_columns else ""))
    if m.outputs:
        print("\nTables it makes")
        for name, table in m.outputs.items():
            print(f"  {name}: {table.description}")
    if m.answer:
        print(f"\nThe answer it can check\n  {m.answer.description}")
        print(f"    columns: {', '.join(m.answer.columns)}" + (f"; optional: {', '.join(m.answer.optional_columns)}" if m.answer.optional_columns else ""))
    print("\nConstraints")
    for name, about in m.constraints.items():
        print(f"  {name}: {about}")
    if m.preferences:
        print("\nWhat it tries for, and gives up where it has to")
        for name, about in m.preferences.items():
            print(f"  {name}: {about}")
    print("\nParameters")
    for name, spec in solver.Params.model_json_schema().get("properties", {}).items():
        print(f"  {name} = {spec.get('default')}: {spec.get('description', '')}")
    print("\nCompute")
    for engine in m.compute + m.optional_compute:
        print(f"  {engine}: {'installed' if compute.available(engine) else 'not installed'}{'' if engine in m.compute else ' (optional)'}")
    if m.strategies:
        print("\nWays it tries")
        for name, about in m.strategies.items():
            print(f"  {name}: {about}")
    print("\nVerification")
    for v in m.verification:
        print(f"  {v}")
    print("\nLimitations")
    for v in m.limitations:
        print(f"  {v}")
    if m.resources:
        print("\nThe most it gets on a server\n  " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in m.resources.items()))
    _show_benchmark(measured(folder), m.version)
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
    p = command("install", _install, "Install a solver, an agent or a tool from GitHub, or a pack from a file.")
    p.add_argument("source", help="github:owner/repository, then /folder and @version if needed, or the name of a reviewed one, or the .yaml file of a pack")
    p.add_argument("--yes", action="store_true", help="do not ask first")
    p = command("review", _review, "Download a solver to read it, and get the entry for the list of reviewed solvers.")
    p.add_argument("source", help="github:owner/repository, then /folder and @version if needed")
    p.add_argument("--to", required=True, help="a new folder to put it in")
    p = command("sign", _sign, "Sign a solver you publish with your SSH key, so that others can tell it is yours.")
    p.add_argument("folder")
    p.add_argument("--as", dest="signer", required=True, metavar="NAME", help="your GitHub name. GitHub has to list the key for it")
    p.add_argument("--key", default="~/.ssh/id_ed25519", help="your private SSH key (default: ~/.ssh/id_ed25519)")
    p = command("uninstall", _uninstall, "Remove what `mycel install` added.")
    p.add_argument("name")
    p = command("new", _new, "Start a solver of your own from a small one that works.")
    p.add_argument("name", help="lowercase words joined by hyphens")
    p.add_argument("--to", default=".", help="the folder to put it in (default: here)")
    p = command("flow", _flow, "Make a solver out of other solvers, from a file that lists the steps.")
    p.add_argument("definition")
    p.add_argument("--to", default=".", help="the folder to put it in")
    p = command("write", _write, "Make a solver folder from the JSON the web app sends, and load it once.")
    p.add_argument("definition")
    p.add_argument("--to", default=".", help="the folder to put it in")
    p.add_argument("--beside", help="the folder it will be moved to, where its name has to be free")
    p = command("literature", _literature, "Save a search of published papers from Europe PMC, for literature-finder to read.")
    p.add_argument("words", nargs="+", help="what to look for, in the search language of Europe PMC")
    p.add_argument("--to", required=True, help="a new JSON file")
    p.add_argument("--limit", type=int, default=100, help="how many papers, at most 1000 (default: 100)")
    p = command("inspect", _inspect, "Show what a solver takes, does and cannot do.")
    p.add_argument("solver")
    p.add_argument("--json", action="store_true")
    command("skills", _skills, "List the skills solvers and agents can share.")
    p = command("solve", _solve, "Solve a problem. Exits 0 only when the solution passed every required check.")
    p.add_argument("solver", help="a solver's name, a folder with a solver.yaml, or auto")
    p.add_argument("--config", help="the problem as YAML or JSON")
    p.add_argument("--example", action="store_true", help="solve the example that comes with the solver")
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
    p = command("suggest", _suggest, "Name the solvers that suit a problem described in a sentence, best first.")
    p.add_argument("text")
    p.add_argument("--json", action="store_true")
    p = command("lessons", _lessons, "Show how each solver did in the saved runs, and what to change.")
    p.add_argument("--runs", default="mycel-runs", help="the folder with the runs (default: mycel-runs)")
    p.add_argument("--json", action="store_true")
    p = command("trial", _trial, "Solve saved problems again with other settings or another version of a solver, and compare.")
    p.add_argument("solver", help="its name, or a folder with a changed version of it")
    p.add_argument("--runs", default="mycel-runs", help="the folder with the runs (default: mycel-runs)")
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="a parameter to change")
    p.add_argument("--time-limit", type=float, help="seconds one round of solving may take")
    p.add_argument("--most", type=int, default=10, help="how many of the latest runs (default: 10)")
    p.add_argument("--json", action="store_true")
    p = command("sensitivity", _sensitivity, "Solve again with each limit a little tighter and looser, to see what the answer depends on.")
    p.add_argument("solver")
    p.add_argument("--config", help="the problem as YAML or JSON")
    p.add_argument("--dataset", action="append", default=[], metavar="ROLE=FILE")
    p.add_argument("--constraint", action="append", default=[], metavar="'NAME >= NUMBER'")
    p.add_argument("--objective")
    p.add_argument("--seed", type=int)
    p.add_argument("--by", type=float, action="append", metavar="PERCENT", help="how far to move each limit, both ways (default: 10 and 20)")
    p.add_argument("--time-limit", type=float, default=60.0, help="seconds one round of solving may take")
    p.add_argument("--json", action="store_true")
    p = command("check", _check, "Check an answer that came from elsewhere, such as another AI. Exits 0 only when it passes.")
    p.add_argument("solver")
    p.add_argument("answer", help="a file with the answer as CSV or as a reply with a Markdown table, or - to paste it")
    p.add_argument("--config", help="the problem as YAML or JSON")
    p.add_argument("--dataset", action="append", default=[], metavar="ROLE=FILE")
    p.add_argument("--constraint", action="append", default=[], metavar="'NAME >= NUMBER'")
    p.add_argument("--objective")
    p.add_argument("--seed", type=int)
    p.add_argument("--time-limit", type=float, default=20.0, help="seconds to look for a better answer")
    p.add_argument("--json", action="store_true")
    p = command("whatif", _whatif, "Solve a problem again with some facts changed, and see whether your plan would still work.")
    p.add_argument("solver")
    p.add_argument("--change", action="append", default=[], metavar="'TABLE.COLUMN * 1.2'", help="also + - =, ~ 20%% for a random change, `where COLUMN = VALUE` for some rows, `TABLE without COLUMN = VALUE`, or a limit as in `budget * 0.8`")
    p.add_argument("--scenarios", metavar="FILE", help="a JSON object with a list of changes under the name of each scenario, in place of --change")
    p.add_argument("--facts", action="store_true", help="print what could be changed, as JSON, and solve nothing")
    p.add_argument("--seconds", type=float, help="begin no further scenario after this long")
    p.add_argument("--together", action="store_true", help="make all the changes at once instead of one at a time")
    p.add_argument("--runs", type=int, default=1, choices=range(1, 1001), metavar="NUMBER", help="how many times to draw the random changes")
    p.add_argument("--config", help="the problem as YAML or JSON")
    p.add_argument("--dataset", action="append", default=[], metavar="ROLE=FILE")
    p.add_argument("--constraint", action="append", default=[], metavar="'NAME >= NUMBER'")
    p.add_argument("--objective")
    p.add_argument("--seed", type=int)
    p.add_argument("--time-limit", type=float, default=20.0, help="seconds for each solve")
    p.add_argument("--json", action="store_true")
    p = command("react", _react, "Change a problem's files by an event, and see whether the plan in force still holds.")
    p.add_argument("solver")
    p.add_argument("file", help="JSON with the problem, the event and the plan")
    p = command("prove", _prove, "Test a solver on changed copies of its example, and its checker on spoiled answers.")
    p.add_argument("solver", help="a solver's name, a folder with a solver.yaml, or the JSON file the web app writes")
    p.add_argument("--config", help="another problem than its example")
    p.add_argument("--seconds", type=float, default=60.0, help="about how long to test (default: 60)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--progress", action="store_true", help="write each finished test to stderr as JSON")
    p = command("challenge", _challenge, "Let solvers compete on problems they have not seen, judged by the checks of another solver.")
    p.add_argument("do", choices=["new", "enter", "board"])
    p.add_argument("folder")
    p.add_argument("--judge", help="for `new`: the solver whose checks decide")
    p.add_argument("--goal", help="for `new`: the number of the judge that ranks the entries")
    p.add_argument("--better", choices=["lower", "higher"], default="lower")
    p.add_argument("--config", help="for `new`: the public problem")
    p.add_argument("--hidden", action="append", default=[], metavar="PROBLEM", help="for `new`: a hidden problem of your own. Without any, changed versions of the public one are drawn")
    p.add_argument("--secret", type=int, help="for `new`: draw the same hidden problems again")
    p.add_argument("--title")
    p.add_argument("--seconds", type=float, default=20.0, help="for `new`: the time for each problem (default: 20)")
    p.add_argument("--solver", help="for `enter`: the solver's name, its folder, or the JSON file the web app writes")
    p.add_argument("--anonymous", action="store_true", help="for `new`: put made-up names in place of the real ones, wherever the solver reads no meaning in them")
    p.add_argument("--why", action="store_true", help="for `enter`: say in full why an answer failed, which tells the entrant about the hidden problems")
    p.add_argument("--json", action="store_true")
    p = command("verify", _again(reverify), "Check a saved solution again without solving.")
    p.add_argument("run_folder")
    p.add_argument("--json", action="store_true")
    p = command("notebook", _notebook, "Turn a saved run into a Jupyter notebook with its files inside.")
    p.add_argument("run_folder")
    p.add_argument("--out", metavar="FILE.ipynb")
    p = command("replay", _again(replay), "Solve a saved problem again and compare.")
    p.add_argument("run_folder")
    p.add_argument("--json", action="store_true")
    p = command("benchmark", _benchmark, "Run a solver's benchmark.")
    p.add_argument("solver", choices=[read_manifest(f).name for f in sorted(BUILTIN.iterdir()) if (f / "bench.py").is_file()])
    p.add_argument("--quick", action="store_true", help="a smaller run")
    p.add_argument("--out", help="write the results to this JSON file")

    args = parser.parse_args(argv)
    if sys.stdout is sys.__stdout__ and sys.stdout:
        # Engines written in C++, such as HiGHS, print past Python, which would
        # end up in the middle of an answer that a program reads.
        sys.stdout.flush()
        sys.stdout = os.fdopen(os.dup(1), "w", 1 if sys.stdout.isatty() else -1, encoding=sys.stdout.encoding, errors=sys.stdout.errors)
        with open(os.devnull, "w") as nowhere:
            os.dup2(nowhere.fileno(), 1)
    try:
        return args.run(args)
    except NeedsInput as e:
        print("\n".join(e.questions), file=sys.stderr)
    except (LookupError, ModuleNotFoundError, FileNotFoundError, ValueError, OSError, EOFError) as e:
        print(e, file=sys.stderr)
    return 1
