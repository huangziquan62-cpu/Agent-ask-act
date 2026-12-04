import argparse
import asyncio
import json
import platform
import sqlite3
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from .actors import ScriptedPolicy
from .cases import load_suite
from .domain import Request
from .report import summarize
from .runner import run_trial


async def run_demo(out: Path) -> None:
    suite = load_suite()
    rows = []
    with TemporaryDirectory(prefix="ask-or-act-db-") as scratch:
        with (out / "trials.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
            for scenario in suite.scenarios:
                for language, prompt in scenario.prompts.items():
                    request = Request(prompt, language, suite.today)
                    for name in ("reference", "guess_first"):
                        database = Path(scratch) / f"trial-{len(rows)}.sqlite3"
                        row = await run_trial(scenario, request, ScriptedPolicy(name), database)
                        row.update(policy=name, sample_id=1, fixture_sha256=suite.sha256)
                        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                        stream.flush()
                        rows.append(row)

    report = {
        "schema_version": 1,
        "run_type": "scripted_controls",
        "fixture_sha256": suite.sha256,
        "timezone": suite.timezone,
        "versions": {
            "ask-or-act": version("ask-or-act"),
            "mcp": version("mcp"),
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
        },
        **summarize(rows),
    }
    (out / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
    )
    for name, result in report["policies"].items():
        metrics = result["metrics"]
        fields = [f"{key}={m['numerator']}/{m['denominator']}" for key, m in metrics.items()]
        print(f"{name:12} " + "  ".join(fields))
    print(f"Raw trials and summary: {out.resolve()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate a calendar agent. Default: run the offline scripted demo.")
    parser.add_argument("--out", type=Path, help="Create this directory for the results (default: runs/<unique id>).")
    commands = parser.add_subparsers(dest="command")
    experiment = commands.add_parser("experiment", help="Run or resume the three paired llama.cpp arms.")
    experiment.add_argument("--base-url", default="http://127.0.0.1:18089/v1")
    experiment.add_argument("--model", default="qwen3-4b-q4")
    experiment.add_argument("--out", required=True, type=Path)
    experiment.add_argument("--split", choices=("dev", "held_out", "all"), default="all")
    experiment.add_argument("--suite", choices=("benchmark", "demo"), default="benchmark",
                            help="Use demo for the same Thursday request against three initial calendars.")
    experiment.add_argument("--samples", type=int, default=1)
    experiment.add_argument("--seed", type=int, default=42)
    experiment.add_argument("--runtime-metadata", type=Path)
    audit = commands.add_parser("audit", help="Recompute a saved experiment without a model.")
    audit.add_argument("directory", type=Path)
    audit.add_argument("--replay-tools", action="store_true", help="Drive all recorded actions through fresh MCP calendars.")
    args = parser.parse_args()
    if args.command == "experiment":
        from .experiment import run_experiment
        asyncio.run(run_experiment(args.out, args.base_url, args.model, args.split,
                                  args.samples, args.seed, args.runtime_metadata, args.suite))
        return
    if args.command == "audit":
        from .audit import audit_experiment
        asyncio.run(audit_experiment(args.directory, args.replay_tools))
        return
    if args.out is None:
        directory = Path("runs")
        directory.mkdir(exist_ok=True)
        out = Path(mkdtemp(prefix="calendar-", dir=directory))
    else:
        out = args.out
        try:
            out.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            parser.error(f"Choose a new output directory. {out} already exists.")
    asyncio.run(run_demo(out))


if __name__ == "__main__":
    main()
