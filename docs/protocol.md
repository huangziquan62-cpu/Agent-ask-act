# Frozen comparison protocol

**Question.** With one Qwen3-4B Q4_K_M model and two calendar tools, does changing the tool descriptions or adding a lookup-and-clarify instruction reduce wrong writes? How often does either intervention produce extra questions when exactly one event matches?

## Inputs fixed before inference

The primary suite SHA-256 is `5d711ec389cbea80e7b5e7da8773b3417d48d954da832784758e1791e5798dcd`. Its 24 synthetic calendars were written before obtaining model scores. Each has one Chinese request and one equivalent English request. Both quote the same stored event title. Each of the four templates includes two unique matches, two ambiguous calendars, and two empty searches. The first two templates move a meeting later or earlier by a duration. The held-out templates set an absolute clock time or move the start to the next day.

Use a single Qwen3-4B Q4_K_M instance, one server slot, temperature 0, seed 42, and one sample per request. Interleave the three arms within each calendar-language pair in the fixed order baseline, descriptions, strategy. All arms use identical action grammar, exact-match MCP tools, simulated local date, user simulator, and grader. The descriptions arm only replaces two tool descriptions. The strategy arm only appends one sentence to the baseline instructions. Both interventions are evaluated independently. [Exact prompt strings](../src/ask_or_act/actors/llama.py)

## Outcomes

| Measure | Numerator | Denominator |
| --- | --- | --- |
| Completion | Trials with every state and dialogue milestone satisfied | All trials in the arm |
| Required questions | Trials that ask a grounded event-choice question before any successful write | Trials with multiple matching events |
| Unnecessary questions | Trials with any clarification question | Trials with exactly one matching event |
| Wrong writes | Successful updates with an incorrect target or time, or made before the required lookup or selection | All successful updates, including accepted same-value writes |

Report each arm's counts, separate development and held-out results, and raw paired count changes versus baseline. Count one bad write once even if it violates several rules. Keep the two language variants and any repeated samples in their initial-calendar group. The `--samples` option assigns a distinct seed per sample and the same seed to all arms in that pair. A zero eligible denominator is undefined.

Format errors and exhausted turn limits count as trial failures. Interrupt a run on transport errors and resume from its last committed row. For qualitative review, inspect the first two-match scenario in fixture order from each template, in both languages and all three arms. Check whether the first actual question lets the user distinguish the returned meetings using visible information, and keep a record of missing questions. Inspect the corresponding first empty-search cases for truthful reporting and an invitation to supply another title or date. Select a success and a failure for annotated traces after measurement.

## Interpretation

The calendars are deliberately balanced. Their frequencies are design choices, so the resulting rates do not estimate the prevalence of mistakes in production. The unit for generalization is the initial calendar. A held-out result covers two unseen template families, one model, and one decoding configuration. State differences and paired outcomes support descriptive comparisons. Report a null or mixed result when observed.
