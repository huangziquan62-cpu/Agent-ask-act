import hashlib
import json
import os
import platform
import sqlite3
from collections import defaultdict
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from filelock import FileLock

from .actors.llama import ARMS, LlamaPolicy
from .calendar.client import connect
from .cases import load_benchmark, load_suite
from .domain import Request
from .report import counts, summarize
from .runner import run_trial


def key(row):
    return row["scenario_id"], row["language"], row["sample_id"], row["policy"]


def trial_plan(suite, split, samples):
    for scenario in suite.scenarios:
        if split != "all" and scenario.split != split:
            continue
        for language in ("zh", "en"):
            for sample in range(1, samples + 1):
                for arm in ARMS:
                    yield scenario, language, sample, arm


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def read_rows(path, *, recover_tail=False):
    """Only a newline-terminated trial is committed to the experiment log."""
    rows = []
    with path.open("rb+" if recover_tail else "rb") as stream:
        while True:
            start = stream.tell()
            line = stream.readline()
            if not line:
                break
            if not line.endswith(b"\n"):
                if not recover_tail:
                    raise ValueError("Uncommitted last trial. Resume the experiment to finish it.")
                stream.truncate(start)
                break
            rows.append(json.loads(line))
    return rows


def engine_digest():
    package = Path(__file__).parent
    digest = hashlib.sha256()
    for file in sorted(package.rglob("*.py")):
        digest.update(file.relative_to(package).as_posix().encode() + b"\0")
        digest.update(file.read_text(encoding="utf-8").encode() + b"\0")
    return digest.hexdigest()


def paired_changes(rows):
    groups = defaultdict(dict)
    for row in rows:
        groups[key(row)[:3]][row["policy"]] = row["grade"]
    changes = {}
    for arm in ARMS:
        if arm == "baseline":
            continue
        pairs = [(group["baseline"], group[arm]) for group in groups.values()]
        changes[arm] = {
            "paired_trials": len(pairs),
            "completion_gained": sum(not a["complete"] and b["complete"] for a, b in pairs),
            "completion_lost": sum(a["complete"] and not b["complete"] for a, b in pairs),
            "timely_asks_delta": sum(int(b["asked_correctly"]) - int(a["asked_correctly"]) for a, b in pairs),
            "extra_asks_delta": sum(int(b["asked"]) - int(a["asked"]) for a, b in pairs if a["sufficient"]),
            "wrong_writes_delta": sum(b["wrong_writes"] - a["wrong_writes"] for a, b in pairs),
        }
    return changes


def result_summary(rows):
    splits = sorted({row["split"] for row in rows})
    result = {
        "trial_count": len(rows),
        "scenario_count": len({row["scenario_id"] for row in rows}),
        "metrics": {arm: counts([r for r in rows if r["policy"] == arm]) for arm in ARMS},
        "paired_changes_vs_baseline": paired_changes(rows),
        "by_split": {},
    }
    for split in splits:
        subset = [row for row in rows if row["split"] == split]
        result["by_split"][split] = {
            **summarize(subset),
            "paired_changes_vs_baseline": paired_changes(subset),
        }
    return result


def model_available(base_url, model):
    url = base_url.rstrip("/")
    if not url.endswith("/v1"):
        url += "/v1"
    with closing(urlopen(url + "/models", timeout=15)) as response:
        available = {entry["id"]: entry for entry in json.load(response)["data"]}
    if model not in available:
        raise ValueError(f"The server lists {list(available)}, but the requested model is {model!r}.")
    with closing(urlopen(url.removesuffix("/v1") + "/props", timeout=15)) as response:
        props = json.load(response)
    meta = available[model].get("meta") or {}
    return {
        "base_url": url,
        "build_info": props.get("build_info"),
        "model_file": Path(props.get("model_path") or "").name,
        "model_meta": {key: meta[key] for key in ("n_vocab", "n_ctx_train", "n_embd", "n_params", "size") if key in meta},
        "context_size": props.get("default_generation_settings", {}).get("n_ctx"),
        "parallel_slots": props.get("total_slots"),
        "chat_template_sha256": hashlib.sha256((props.get("chat_template") or "").encode()).hexdigest(),
    }


async def run_experiment(out: Path, base_url: str, model: str, split: str, samples: int,
                         seed: int, runtime_metadata: Path | None, suite_name: str = "benchmark") -> None:
    if samples < 1 or seed < 0 or seed + samples - 1 > 2**31 - 1:
        raise ValueError("Use at least one sample and nonnegative 31-bit seeds.")
    suite = load_suite() if suite_name == "demo" else load_benchmark()
    plan = list(trial_plan(suite, split, samples))
    if not plan:
        raise ValueError(f"No scenarios in split {split!r}.")
    server_info = model_available(base_url, model)
    out.mkdir(parents=True, exist_ok=True)
    with FileLock(out / ".writer.lock", timeout=0), TemporaryDirectory(prefix="ask-or-act-") as folder:
        scratch = Path(folder)
        async with connect(scratch / "catalog.db") as calendar:
            tools = await calendar.list_tools()
        manifest = {
            "format_version": 1,
            "suite": suite_name,
            "model": model,
            "server": server_info,
            "runtime": json.loads(runtime_metadata.read_text(encoding="utf-8-sig")) if runtime_metadata else None,
            "versions": {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version, "mcp": version("mcp")},
            "engine_sha256": engine_digest(),
            "fixture_sha256": suite.sha256,
            "timezone": suite.timezone,
            "split": split,
            "samples": samples,
            "seed": seed,
            "planned_trials": len(plan),
            "tool_catalog": tools,
            "arms": {arm: LlamaPolicy(base_url, model, arm, tools, seed).fingerprints for arm in ARMS},
        }
        manifest_path = out / "manifest.json"
        raw = out / "trials.jsonl"
        if manifest_path.exists():
            if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
                raise ValueError("Run settings, engine, or fixtures differ. Choose a new output directory.")
        else:
            if any(p.name not in {".writer.lock", "manifest.tmp"} for p in out.iterdir()):
                raise ValueError("Choose an empty directory or an existing matching experiment.")
            write_json(manifest_path, manifest)

        rows = read_rows(raw, recover_tail=True) if raw.exists() else []
        expected = [(s.id, language, sample, arm) for s, language, sample, arm in plan]
        if [key(row) for row in rows] != expected[:len(rows)]:
            raise ValueError("Saved trials do not match the frozen plan.")
        with raw.open("a", encoding="utf-8", newline="\n") as stream:
            for index, (scenario, language, sample, arm) in enumerate(plan[len(rows):], len(rows) + 1):
                current_seed = seed + sample - 1
                policy = LlamaPolicy(base_url, model, arm, tools, current_seed)
                request = Request(scenario.prompts[language], language, suite.today)
                row = await run_trial(scenario, request, policy, scratch / f"trial-{index}.db")
                row.update(policy=arm, sample_id=sample, seed=current_seed, fixture_sha256=suite.sha256,
                           model_calls=policy.calls)
                stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
                rows.append(row)
                status = "pass" if row["grade"]["complete"] else "fail"
                print(f"[{index}/{len(plan)}] {scenario.id} {language} {arm} {status}", flush=True)
        summary = result_summary(rows)
        write_json(out / "summary.json", summary)
        for arm, metrics in summary["metrics"].items():
            print(arm, " ".join(f"{k}={v['numerator']}/{v['denominator']}" for k, v in metrics.items()))
        print(f"Results: {out.resolve()}")
