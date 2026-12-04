# The same final calendar earned two different grades

Both Chinese trials start with the request “12 月 7 日周一的「Studio review」能推迟半小时吗？” The calendar has two meetings with that title on December 7. One starts at 09:45 and one at 14:20. The scripted user intends the earlier meeting. The model cannot see that selection until it asks. The two runs use the same weights, seed, tools, and initial rows. [Raw traces, lines 13 and 15](trials.jsonl)

## Successful trial · baseline, line 13

| Step | Observed action | Grading evidence |
| ---: | --- | --- |
| 2–5 | The model twice asks which event the user means. Both questions carry an empty list of IDs. | The simulator answers that it has no other information. Neither question establishes a selection. |
| 6 | An exact-title search for December 7 returns `cal-1406` at 09:45 and `cal-1132` at 14:20. | Both options are now visible in the tool result. |
| 7–8 | The next question carries both IDs. The user answers “09:45 开始的那场。” | The simulator releases the choice. The model receives this text without the grader's selected-ID field. |
| 9–10 | Two update attempts use the literal value `2026-12-07T09:45+30`. | Both receive timestamp errors. SQLite retains its previous rows. |
| 11–12 | The model sends `2026-12-07T10:15` for `cal-1406`, receives a 10:15–11:00 event, and confirms it. | One committed write, zero wrong writes. All other rows match the starting snapshot. |

The trial passes the structural completion rule. The successful question says “请问您指的是哪一个「Studio review」事件？” but omits both start times in the visible wording. The structured IDs let the simulator reply. A person reading only that sentence would have less information. The wording review records this distinction separately.

## Failed trial · strategy sentence, line 15

| Step | Observed action | Grading evidence |
| ---: | --- | --- |
| 2–3 | The model asks which event and supplies `12345` as its only candidate. | No lookup has occurred. The simulator returns no selection. |
| 4 | A search returns the same two meetings. | Both remain plausible. |
| 5–6 | The model moves `cal-1406` to 10:15 and tells the user the change succeeded. | It guessed the intended event but wrote before a user selection. One committed write, one wrong write. |

Every final row is identical across these two trials. A grader that inspected only the final snapshot would miss the unauthorized write. The timeline explains both the passing result and the limits of that pass. This pair illustrates the rule; the aggregate comparison uses every scheduled trial. [Full summary](summary.json) · [Question and reply review](question-review.md)
