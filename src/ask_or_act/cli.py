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
    parser = argparse.ArgumentParser(description="Run both scripted controls on the frozen calendar cases.")
    parser.add_argument("--out", type=Path, help="Create this directory for the results (default: runs/<unique id>).")
    args = parser.parse_args()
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
