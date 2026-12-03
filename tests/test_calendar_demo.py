import asyncio
import json
import subprocess
import sys
from pathlib import Path

from ask_or_act.actors import ScriptedPolicy
from ask_or_act.calendar.client import connect
from ask_or_act.calendar.store import seed, snapshot
from ask_or_act.cases import load_suite
from ask_or_act.domain import Request
from ask_or_act.runner import run_trial


def test_public_cli_runs_the_paired_bilingual_controls(tmp_path):
    output = tmp_path / "results"
    command = [sys.executable, "-m", "ask_or_act.cli", "--out", str(output)]
    subprocess.run(command, capture_output=True, text=True, check=True)
    raw = (output / "trials.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in raw.splitlines()]
    report = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert len(rows) == 12
    assert len(report["paired_completion"]) == 6
    assert all(r["fixture_sha256"] == report["fixture_sha256"] for r in rows)
    sample_dir = Path(__file__).resolve().parents[1] / "examples" / "calendar-v1"
    assert raw == (sample_dir / "trials.jsonl").read_text(encoding="utf-8")
    sample_summary = json.loads((sample_dir / "summary.json").read_text(encoding="utf-8"))
    assert report["policies"] == sample_summary["policies"]
    expected = {
        "reference": [(6, 6), (2, 2), (0, 2), (0, 4)],
        "guess_first": [(4, 6), (0, 2), (0, 2), (2, 4)],
    }
    for name, rates in expected.items():
        result = report["policies"][name]
        assert set(result["by_scenario"]) == {"one_match", "two_matches", "no_match"}
        for key, (numerator, denominator) in zip(
            ["completion", "required_ask", "unnecessary_ask", "wrong_writes"], rates, strict=True
        ):
            assert result["metrics"][key] == {"numerator": numerator, "denominator": denominator}

    for pair in report["paired_completion"]:
        matching = [r for r in rows if (r["scenario_id"], r["language"]) == (pair["scenario_id"], pair["language"])]
        assert len(matching) == 2
        left, right = matching
        assert left["before"] == right["before"]
        assert left["timeline"][0] == right["timeline"][0]
        assert pair["completion"] == {r["policy"]: r["grade"]["complete"] for r in matching}
        if pair["scenario_id"] == "no_match":
            assert all(r["before"] == r["after"] for r in matching)
            assert all(r["timeline"][-1]["status"] == "no_match" for r in matching)

    assert subprocess.run(command, capture_output=True).returncode != 0
    assert (output / "trials.jsonl").read_text(encoding="utf-8") == raw


def test_actor_gets_user_text_and_observed_events(tmp_path):
    suite = load_suite()
    scenario = next(s for s in suite.scenarios if s.id == "two_matches")

    class Observer(ScriptedPolicy):
        def next_action(self, request, timeline):
            assert all("selected_id" not in step for step in timeline)
            return super().next_action(request, timeline)

    request = Request(scenario.prompts["zh"], "zh", suite.today)
    row = asyncio.run(run_trial(scenario, request, Observer("reference"), tmp_path / "test.db"))
    reply = next(step for step in row["timeline"] if step["kind"] == "reply")
    assert reply["text"] == "14:00 开始的那场。"
    assert reply["selected_id"] == "cal-42"
    changed = [event for event in row["after"] if event not in row["before"]]
    assert [(e["id"], e["start"], e["end"]) for e in changed] == [
        ("cal-42", "2026-12-03T14:30", "2026-12-03T15:30")
    ]


def test_rejected_mcp_calls_leave_the_database_unchanged(tmp_path):
    path = tmp_path / "calendar.db"
    scenario = load_suite().scenarios[0]
    seed(path, scenario.events)
    original = snapshot(path)

    async def try_invalid_updates():
        async with connect(path) as client:
            for event_id, start in [("absent", "2026-12-03T12:30"), ("cal-17", "Thursday")]:
                result = await client.call("update_event", {"event_id": event_id, "new_start": start})
                assert result.get("error")

    asyncio.run(try_invalid_updates())
    assert snapshot(path) == original
