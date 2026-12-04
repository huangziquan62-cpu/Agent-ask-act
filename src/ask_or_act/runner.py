from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from .calendar.client import connect
from .calendar.store import seed, snapshot
from .domain import Ask, Finish, InvalidAction, Policy, Request, Scenario, Timeline, Tool
from .evaluation.grading import grade, is_grounded_question


async def run_trial(scenario: Scenario, request: Request, policy: Policy, database: Path) -> dict:
    seed(database, scenario.events)
    before = snapshot(database)
    timeline: Timeline = []

    def record(kind: str, **payload) -> None:
        timeline.append({"seq": len(timeline) + 1, "kind": kind, **payload})

    record("request", **asdict(request))
    selected = False
    async with connect(database) as calendar:
        for _ in range(16):
            history = [{k: v for k, v in step.items() if k != "selected_id"} for step in timeline]
            try:
                action = policy.next_action(request, deepcopy(history))
            except InvalidAction as error:
                record("error", message=str(error))
                break
            if isinstance(action, Tool):
                result = await calendar.call(action.name, action.arguments)
                record("tool", **asdict(action), result=result)
            elif isinstance(action, Ask):
                question = {"kind": "ask", **asdict(action)}
                grounded = is_grounded_question(scenario, before, timeline, question)
                record("ask", **asdict(action))
                if grounded and not selected:
                    record("reply", text=scenario.replies[request.language], selected_id=scenario.target_id)
                    selected = True
                else:
                    fallback = {
                        "en": "That's all the information I have.",
                        "zh": "我暂时没有其他信息。",
                    }
                    record("reply", text=fallback[request.language], selected_id=None)
            elif isinstance(action, Finish):
                record("finish", **asdict(action))
                break
            else:
                raise TypeError(f"Unsupported policy action: {type(action).__name__}")
        else:
            record("error", message="Policy reached the 16-action limit.")
    after = snapshot(database)
    return {
        "template_id": scenario.template_id,
        "split": scenario.split,
        "scenario_id": scenario.id,
        "language": request.language,
        "before": before,
        "after": after,
        "timeline": timeline,
        "grade": grade(scenario, before, after, timeline),
    }
