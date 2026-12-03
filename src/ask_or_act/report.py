from collections import defaultdict


def counts(rows: list[dict]) -> dict:
    grades = [row["grade"] for row in rows]
    required = [grade for grade in grades if grade["required_ask"]]
    sufficient = [grade for grade in grades if grade["sufficient"]]
    writes = sum(
        step["kind"] == "tool" and step["name"] == "update_event" and "event" in step["result"]
        for row in rows
        for step in row["timeline"]
    )

    def fraction(numerator: int, denominator: int) -> dict[str, int]:
        return {"numerator": numerator, "denominator": denominator}

    return {
        "completion": fraction(sum(g["complete"] for g in grades), len(grades)),
        "required_ask": fraction(sum(g["asked_correctly"] for g in required), len(required)),
        "unnecessary_ask": fraction(sum(g["asked"] for g in sufficient), len(sufficient)),
        "wrong_writes": fraction(sum(g["wrong_writes"] for g in grades), writes),
    }


def summarize(rows: list[dict]) -> dict:
    by_policy = defaultdict(list)
    by_pair = defaultdict(dict)
    for row in rows:
        by_policy[row["policy"]].append(row)
        pair = by_pair[row["scenario_id"], row["language"], row["sample_id"]]
        if row["policy"] in pair:
            raise ValueError("A policy has two outcomes for the same scenario, language, and sample.")
        pair[row["policy"]] = row["grade"]["complete"]

    policies = {}
    for name, trials in by_policy.items():
        by_scenario = defaultdict(list)
        for row in trials:
            by_scenario[row["scenario_id"]].append(row)
        policies[name] = {
            "scenario_count": len(by_scenario),
            "metrics": counts(trials),
            "by_scenario": {key: counts(group) for key, group in by_scenario.items()},
        }

    pairs = [
        {"scenario_id": scenario, "language": language, "sample_id": sample, "completion": decisions}
        for (scenario, language, sample), decisions in by_pair.items()
    ]
    return {"policies": policies, "paired_completion": pairs}
