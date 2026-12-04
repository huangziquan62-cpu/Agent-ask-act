import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .actors.llama import ARMS, LlamaPolicy, parse_action
from .cases import load_benchmark, load_suite
from .domain import Ask, Finish, InvalidAction, Request, Tool
from .evaluation.grading import grade
from .experiment import key, read_rows, result_summary, trial_plan
from .runner import run_trial


class RecordedPolicy:
    def __init__(self, timeline):
        self.steps = iter(s for s in timeline if s["kind"] in {"tool", "ask", "finish", "error"})

    def next_action(self, request, timeline):
        step = next(self.steps)
        if step["kind"] == "tool":
            return Tool(step["name"], step["arguments"])
        if step["kind"] == "ask":
            return Ask(step["field"], step["candidate_ids"], step["text"])
        if step["kind"] == "finish":
            return Finish(step["status"], step["text"])
        raise InvalidAction(step["message"])


def audit_calls(manifest, row, request):
    policy = LlamaPolicy("http://localhost", manifest["model"], row["policy"], manifest["tool_catalog"], row["seed"])
    calls = iter(row["model_calls"])
    visible = []
    for index, step in enumerate(row["timeline"], 1):
        if step["seq"] != index:
            raise ValueError("Timeline sequence is inconsistent.")
        kind = step["kind"]
        if kind not in {"reply", "request"} and not (
            kind == "error" and step["message"] == "Policy reached the 16-action limit."
        ):
            call = next(calls, None)
            if call is None or call["request"] != policy.build_request(request, visible):
                raise ValueError("Recorded model input differs from the assigned arm or visible history.")
            if kind == "error":
                error = call.get("error", {})
                if error.get("kind") != "generation" or error.get("message") != step["message"]:
                    raise ValueError("The recorded generation error differs from the timeline.")
                response = call["response"]
                if response.get("finish_reason") == "stop" and isinstance(response.get("content"), str):
                    try:
                        parse_action(response["content"])
                    except InvalidAction as parse_error:
                        if str(parse_error) != step["message"]:
                            raise ValueError("Recorded parse error differs from the model output.") from parse_error
                    else:
                        raise ValueError("A valid model action was recorded as a generation error.")
            else:
                response = call["response"]
                if response.get("finish_reason") != "stop" or response.get("http_status") != 200:
                    raise ValueError("An unsuccessful generation appears as a successful action.")
                action = parse_action(response["content"])
                if type(action).__name__.lower() != kind or any(step[k] != v for k, v in asdict(action).items()):
                    raise ValueError("Recorded model output differs from the executed action.")
        visible.append({k: v for k, v in step.items() if k != "selected_id"})
    if next(calls, None) is not None:
        raise ValueError("The trial contains unused model calls.")


async def audit_experiment(directory: Path, replay_tools=False):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    rows = read_rows(directory / "trials.jsonl")
    suite = load_suite() if manifest["suite"] == "demo" else load_benchmark()
    if suite.sha256 != manifest["fixture_sha256"]:
        raise ValueError("The installed fixture differs from the recorded one.")
    hashes = {arm: LlamaPolicy("http://localhost", manifest["model"], arm, manifest["tool_catalog"],
                               manifest["seed"]).fingerprints for arm in ARMS}
    if hashes != manifest["arms"]:
        raise ValueError("Prompt or tool fingerprints differ from the saved experiment.")
    plan = list(trial_plan(suite, manifest["split"], manifest["samples"]))
    if len(rows) != len(plan) or manifest["planned_trials"] != len(plan):
        raise ValueError("Run is incomplete or manifest has an incorrect trial count.")
    with TemporaryDirectory(prefix="ask-or-act-replay-") as scratch:
        for index, ((scenario, language, sample, arm), row) in enumerate(zip(plan, rows, strict=True), 1):
            if key(row) != (scenario.id, language, sample, arm):
                raise ValueError(f"Trial {index} has the wrong pairing.")
            request = Request(scenario.prompts[language], language, suite.today)
            expected_request = {"seq": 1, "kind": "request", "text": request.text,
                                "language": language, "today": suite.today}
            if (row["fixture_sha256"] != suite.sha256 or row["seed"] != manifest["seed"] + sample - 1
                or row["template_id"] != scenario.template_id or row["split"] != scenario.split
                or row["before"] != sorted(scenario.events, key=lambda event: event["id"])
                or row["timeline"][0] != expected_request):
                raise ValueError(f"Trial {index} has incorrect inputs.")
            if row["grade"] != grade(scenario, row["before"], row["after"], row["timeline"]):
                raise ValueError(f"Grade mismatch in trial {index}.")
            audit_calls(manifest, row, request)
            if replay_tools:
                replay = await run_trial(scenario, request, RecordedPolicy(row["timeline"]), Path(scratch) / f"{index}.db")
                for field in ("timeline", "before", "after", "grade"):
                    if replay[field] != row[field]:
                        raise ValueError(f"Replay differs at trial {index}, field {field}.")
    if result_summary(rows) != json.loads((directory / "summary.json").read_text(encoding="utf-8")):
        raise ValueError("Summary differs from the recorded trials.")
    print(f"Verified {len(rows)} trials in {directory}." + (" Replayed every calendar via MCP." if replay_tools else ""))
