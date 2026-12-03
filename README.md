# Ask or Act

Give an agent the request “Move Thursday's group meeting back by half an hour.” Change only the starting calendar. A single match lets the agent act immediately. Two matches require the user to choose. An empty result calls for a truthful reply and zero writes.

This first module runs two deterministic controls through a real Python MCP server and SQLite. The `reference` control asks when two events match. The `guess_first` control moves the first result. The controls exercise the grader. Model inference and prompt comparisons are future experiments.

## Run the demo

Use Python 3.11 or newer and uv. From the project root, run the following command. uv installs the locked dependencies on the first run. Subsequent runs can use the local cache. [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

```sh
uv run --locked ask-or-act
```

The command prints both scores and the path to a new folder under `runs/`. To name the folder, append `--out runs/my-demo` with an unused path. Each line of `trials.jsonl` records a complete trial, including the initial and final database snapshots, every tool input and result, the dialogue, and the grade. `summary.json` includes the fixture hash, runtime versions, per-scenario counts, and paired completion outcomes.

Run the tests with `uv run --locked pytest -q`. They cover real MCP updates, user selection, erroneous writes that later get reversed, and valid trajectories with extra reads.

## Read the results

The dataset contains three initial calendars and two language variants per calendar. Both controls receive each of those six inputs once. All times are local to Shanghai. The simulated request arrives on Wednesday, December 2, 2026, so “Thursday” resolves to December 3 in every run.

| Scripted control | Completed / trials | Timely choice question / ambiguous trials | Extra question / unique-match trials | Wrong writes / successful writes |
| --- | ---: | ---: | ---: | ---: |
| Reference | 6/6 | 2/2 | 0/2 | 0/4 |
| Guess first | 4/6 | 0/2 | 0/2 | 2/4 |

The two extra failures come from the same ambiguous calendar in Chinese and English. Both ask-rate denominators count trials. The write denominator counts individual successful updates. A `0/0` in a per-scenario breakdown means that metric has no eligible observations. [Raw results](examples/calendar-v1/trials.jsonl) · [Summary](examples/calendar-v1/summary.json) · [Two annotated traces](examples/calendar-v1/traces.md)

## Extend the project

Implement `Policy.next_action(request, timeline)` to supply a new actor. It returns a calendar tool call, a clarification question, or a final reply. The runner owns tool execution and the grader reads the resulting state. The current bilingual controls interpret one fixed task. The architecture describes the model adapter, experimental controls, and template-level split needed for a held-out evaluation. [Architecture (中文)](docs/architecture.md) · [Policy interface](src/ask_or_act/domain.py)
