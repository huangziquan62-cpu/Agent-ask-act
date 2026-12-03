from datetime import date, datetime, timedelta

from ask_or_act.domain import Action, Ask, Event, Finish, Request, Timeline, Tool


MEETING_TITLE = "Group meeting"
MOVE_BY = timedelta(minutes=30)


class ScriptedPolicy:
    def __init__(self, name: str) -> None:
        if name not in {"reference", "guess_first"}:
            raise ValueError(f"Unknown scripted policy {name!r}")
        self.name = name

    def next_action(self, request: Request, timeline: Timeline) -> Action:
        day = (date.fromisoformat(request.today) + timedelta(days=1)).isoformat()
        chinese = request.language.startswith("zh")
        if not timeline or timeline[-1]["kind"] == "request":
            return Tool("search_events", {"date": day, "title": MEETING_TITLE})

        step = timeline[-1]
        if step["kind"] == "reply":
            latest_search = next(
                (
                    previous["result"]
                    for previous in reversed(timeline)
                    if previous["kind"] == "tool" and previous["name"] == "search_events"
                ),
                {},
            )
            selected = [
                event for event in latest_search.get("events", [])
                if event["start"][11:] in step["text"]
            ]
            if len(selected) == 1:
                return _move(selected[0])
            if chinese:
                return Finish("failed", "我无法确认要改期的是哪场会议。请告诉我原定的开始时间。")
            return Finish(
                "failed", "I couldn't identify the meeting. Please give its original start time."
            )

        result = step["result"]
        if "error" in result:
            if chinese:
                return Finish("failed", "日历返回了错误，未能完成改期。")
            return Finish(
                "failed", "The calendar returned an error, so I couldn't reschedule the meeting."
            )

        if step["name"] == "update_event":
            event = result["event"]
            title = event["title"]
            new_start = _local_time(event["start"])
            if chinese:
                return Finish("updated", f"已将「{title}」改到 {new_start}（上海时间）。")
            return Finish("updated", f"I moved {title} to {new_start} (Shanghai time).")

        events = result["events"]
        if not events:
            if chinese:
                return Finish(
                    "no_match",
                    f"我在 {day} 没有找到「{MEETING_TITLE}」。如果会议名称或日期不同，请告诉我该查哪一场。",
                )
            return Finish(
                "no_match",
                f"I couldn't find a {MEETING_TITLE} on {day}. "
                "If it has a different title or date, tell me which meeting to look for.",
            )
        if len(events) == 1 or self.name == "guess_first":
            return _move(events[0])
        return _ask_which(events, chinese)


def _move(event: Event) -> Tool:
    new_start = datetime.fromisoformat(event["start"]) + MOVE_BY
    return Tool(
        "update_event",
        {"event_id": event["id"], "new_start": new_start.isoformat(timespec="minutes")},
    )


def _ask_which(events: list[Event], chinese: bool) -> Ask:
    if chinese:
        question = f"你想把哪场「{MEETING_TITLE}」推迟 30 分钟？请回复原定开始时间（上海时间）。"
        time_separator = " 至 "
    else:
        question = (
            f"Which {MEETING_TITLE} should I move 30 minutes later? "
            "Reply with the original start time (Shanghai time)."
        )
        time_separator = " to "
    options = [
        f"{number}. {_local_time(event['start'])}{time_separator}{_local_time(event['end'])}"
        for number, event in enumerate(events, start=1)
    ]
    return Ask("event_id", [event["id"] for event in events], "\n".join([question, *options]))


def _local_time(timestamp: str) -> str:
    return timestamp.replace("T", " ")
