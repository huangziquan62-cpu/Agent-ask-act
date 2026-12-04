# Ask or Act

Give a calendar agent the same request in three starting states. If one meeting matches, it can reschedule it. If two match, it needs the user's choice. If none match, it should report the empty search and leave the calendar untouched.

Ask or Act measures that decision with a local Qwen3-4B Q4_K_M model, llama.cpp, two MCP tools, and a fresh SQLite database for each trial. The grader checks both final state and when each write happened. A wrong update still counts if the agent later undoes it. [Design and source reading guide, 中文](docs/architecture.md) · [Illustrated PDF](docs/Ask-or-Act-Design.pdf)

## Measured results

Longer tool descriptions produced four more completions across 48 paired inputs, with five additional unnecessary questions and two additional wrong writes. The strategy sentence produced one fewer wrong write while reducing successful updates from 15 to 10. Neither intervention improved completion, unnecessary questions, and wrong-write counts together.

| Qwen3-4B Q4_K_M | Completed / trials | Timely choice / ambiguous trials | Extra question / unique-match trials | Wrong writes / committed updates |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 9/48 | 2/16 | 7/16 | 8/15 |
| Descriptions only | 13/48 | 7/16 | 12/16 | 10/20 |
| Strategy only | 4/48 | 2/16 | 15/16 | 7/10 |

The descriptions arm gained nine paired completions and lost five. Its net completion change was −2 on the 24 development inputs and +6 on the 24 held-out inputs. In the 24 ambiguous trials selected for wording review, 17 first questions were vague and seven trials had no question. Several later questions supplied the correct structured IDs. All 144 trials were replayed against fresh MCP calendars. [Raw trials](examples/qwen3-4b/trials.jsonl) · [Counts by split and scenario](examples/qwen3-4b/summary.json) · [Annotated success and failure](examples/qwen3-4b/traces.md) · [Blind wording review](examples/qwen3-4b/question-review.md)

## Reproduce the model experiment

From the project root on Windows x64 with a Vulkan GPU, a working graphics driver, Python 3.11+, and uv, run the following in PowerShell. The launcher downloads the pinned model and llama.cpp release on the first run, verifies their hashes, and runs one model on one GPU. The model file is approximately 2.50 GB. [Runtime details](docs/local-runtime.md) · [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

```powershell
.\scripts\run-local.ps1 -Out runs/qwen-calendar
```

Repeat that command with the same output directory to resume an interrupted run. Each completed trial is flushed to disk. A run with different settings, fixtures, engine source, or server identity requires a new directory.

| Goal | Command from the project root |
| --- | --- |
| Read and recompute the published primary results, without a GPU | `uv run --locked ask-or-act audit examples/qwen3-4b` |
| Also replay every tool call on a new SQLite calendar | `uv run --locked ask-or-act audit examples/qwen3-4b --replay-tools` |
| Repeat the literal Thursday request with the real model and three starting calendars | `.\scripts\run-local.ps1 -Suite demo -Out runs/qwen-demo` |
| Run the small scripted demo, without downloading a model | `uv run --locked ask-or-act` |
| Run the regression suite | `uv run --locked pytest -q` |

For a running llama.cpp server on another platform, use `uv run --locked ask-or-act experiment --base-url http://127.0.0.1:18089/v1 --model qwen3-4b-q4 --out runs/custom`. Supply `--runtime-metadata path/to/runtime.json` to record the model and binary digests. The protocol uses the manifest produced by the pinned Windows launcher.

## What the comparison measures

The frozen suite has **24 initial calendars**, each with a Chinese and an English request. Moving a meeting earlier or later by a duration belongs to development. Moving it to an absolute clock time or to the same time the following day belongs to the held-out set. Each template has two unique matches, two ambiguous calendars, and two empty searches. A different-title event on the same day and a same-title event on another day act as distractors.

Each calendar-language pair is evaluated with three arms, for **144 trials** at one sample per request. Baseline uses ordinary tool descriptions. The descriptions arm changes only the descriptions of the two tools. The strategy arm adds one sentence instructing the assistant to look up the meetings and ask only when multiple plausible matches remain. All arms use the same structured action format and the same grader. [Frozen protocol and denominators](docs/protocol.md) · [Prompts and schema](src/ask_or_act/actors/llama.py)

Each JSONL row holds the initial and final rows, user-visible dialogue, tool inputs and outputs, public model requests and responses, and grade. `manifest.json` identifies the fixture, model, server, prompts, grammar, and seed. `summary.json` includes arm counts, split results, per-calendar outcomes, and paired gains and losses. Within a calendar, language variants and repeat samples remain grouped. A rate with a zero denominator has no eligible observations.

## Follow a trial in the code

1. Read a bilingual request and its starting calendar. [Frozen cases](src/ask_or_act/data/calendar_benchmark_v1.json)
2. Follow how one sample is paired across the three arms. [Experiment runner](src/ask_or_act/experiment.py)
3. Inspect the exact request the actor receives and the three actions it can return. [Model adapter](src/ask_or_act/actors/llama.py)
4. Follow the read, optional question, scripted reply, and first allowed write. [Trial loop](src/ask_or_act/runner.py) · [SQLite tools](src/ask_or_act/calendar/store.py)
5. Compare final calendar state with the chronological evidence. [Grader](src/ask_or_act/evaluation/grading.py) · [Replay audit](src/ask_or_act/audit.py)

The original demonstration keeps each language's Thursday request identical across three calendars. The scripted reference completes 6/6. Always choosing the first event completes 4/6 and causes two wrong writes in four successful updates. Running the actual model on these same inputs gave 0/6 for each arm. Twelve of the 18 trials skipped the search. The six remaining trials searched Wednesday using a different title spelling or language. All 18 reported no match and committed zero updates. The main 24-calendar suite quotes the stored title in both languages to control the vocabulary difference. [Scripted control traces](examples/calendar-v1/traces.md) · [Real Thursday trials](examples/qwen3-demo/trials.jsonl)
