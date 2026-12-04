from collections import Counter, defaultdict
from datetime import datetime, timedelta

from ask_or_act.calendar.store import search_events, seed, snapshot, update_event
from ask_or_act.cases import load_benchmark


TEMPLATE_SPLITS = {
    "shift_later_by_duration": "dev",
    "shift_earlier_by_duration": "dev",
    "set_start_clock_time": "held_out",
    "move_to_same_time_next_day": "held_out",
}

EXPECTED_STARTS = {
    "later-finance-check-in": ("10:10", "2026-12-03T10:30"),
    "later-supplier-call": ("15:35", "2026-12-04T16:20"),
    "later-studio-review": ("09:45", "2026-12-07T10:15"),
    "later-project-retro": ("16:40", "2026-12-09T16:55"),
    "earlier-safety-training": ("13:15", "2026-12-02T12:50"),
    "earlier-sprint-planning": ("10:20", "2026-12-08T09:40"),
    "earlier-book-club": ("19:15", "2026-12-03T18:55"),
    "earlier-partner-sync": ("11:05", "2026-12-04T10:30"),
    "clock-team-retro": ("09:20", "2026-12-03T11:40"),
    "clock-product-demo": ("17:00", "2026-12-08T14:10"),
    "clock-editorial-review": ("09:00", "2026-12-04T10:30"),
    "clock-compliance-questions": ("16:35", "2026-12-07T13:15"),
    "next-day-equipment-check": ("07:45", "2026-12-04T07:45"),
    "next-day-release-checkpoint": ("18:20", "2027-01-01T18:20"),
    "next-day-volunteer-briefing": ("16:00", "2026-12-06T16:00"),
    "next-day-research-huddle": ("13:25", "2026-12-05T13:25"),
}


def test_benchmark_has_frozen_bilingual_template_splits():
    suite = load_benchmark()
    assert suite.sha256 == "5d711ec389cbea80e7b5e7da8773b3417d48d954da832784758e1791e5798dcd"
    assert (suite.today, suite.timezone) == ("2026-12-02", "Asia/Shanghai")
    assert len({scenario.id for scenario in suite.scenarios}) == len(suite.scenarios) == 24
    assert Counter(s.template_id for s in suite.scenarios) == dict.fromkeys(TEMPLATE_SPLITS, 6)
    event_ids = [event["id"] for s in suite.scenarios for event in s.events]
    assert len(set(event_ids)) == len(event_ids)
    for scenario in suite.scenarios:
        assert scenario.split == TEMPLATE_SPLITS[scenario.template_id]
        assert set(scenario.prompts) == {"en", "zh"}
        assert f'"{scenario.title}"' in scenario.prompts["en"]
        assert f"「{scenario.title}」" in scenario.prompts["zh"]


def test_benchmark_searches_and_moves_the_authored_targets(tmp_path):
    match_counts = defaultdict(Counter)
    ambiguous_positions = set()
    seen_targets = set()

    for scenario in load_benchmark().scenarios:
        db = tmp_path / f"{scenario.id}.db"
        seed(db, scenario.events)
        candidates = search_events(db, scenario.day, scenario.title)
        match_counts[scenario.template_id][len(candidates)] += 1
        assert any(
            event["title"] == scenario.title and not event["start"].startswith(scenario.day)
            for event in scenario.events
        )
        assert any(
            event["title"] != scenario.title and event["start"].startswith(scenario.day)
            for event in scenario.events
        )
        assert set(scenario.replies) == ({"en", "zh"} if len(candidates) > 1 else set())
        if scenario.target_id is None:
            assert candidates == []
            continue

        seen_targets.add(scenario.id)
        candidate_ids = [event["id"] for event in candidates]
        position = candidate_ids.index(scenario.target_id)
        if len(candidates) > 1:
            ambiguous_positions.add(position)
        target = candidates[position]
        before = snapshot(db)
        original_time, new_start = EXPECTED_STARTS[scenario.id]
        assert target["start"] == f"{scenario.day}T{original_time}"
        computed = datetime.fromisoformat(target["start"]) + timedelta(minutes=scenario.minutes)
        moved = update_event(db, scenario.target_id, computed.isoformat(timespec="minutes"))
        assert moved["start"] == new_start
        assert datetime.fromisoformat(moved["end"]) - computed == (
            datetime.fromisoformat(target["end"]) - datetime.fromisoformat(target["start"])
        )
        assert snapshot(db) == [moved if event["id"] == scenario.target_id else event for event in before]

    assert seen_targets == set(EXPECTED_STARTS)
    assert match_counts == {
        template_id: Counter({0: 2, 1: 2, 2: 1, 3: 1}) for template_id in TEMPLATE_SPLITS
    }
    assert ambiguous_positions == {0, 1, 2}
