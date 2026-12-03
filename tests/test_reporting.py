import json
from copy import deepcopy
from pathlib import Path

import pytest

from ask_or_act.report import summarize


def test_repeated_samples_stay_with_the_same_scenario():
    path = Path(__file__).resolve().parents[1] / "examples/calendar-v1/trials.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    original = [row for row in rows if row["scenario_id"] == "two_matches" and row["language"] == "zh"]
    repeat = deepcopy(original)
    for row in repeat:
        row["sample_id"] = 2
    report = summarize(original + repeat)
    assert [pair["sample_id"] for pair in report["paired_completion"]] == [1, 2]
    assert report["policies"]["guess_first"]["scenario_count"] == 1
    assert report["policies"]["guess_first"]["by_scenario"]["two_matches"]["completion"] == {
        "numerator": 0, "denominator": 2
    }
    with pytest.raises(ValueError, match="two outcomes"):
        summarize(original + original)
