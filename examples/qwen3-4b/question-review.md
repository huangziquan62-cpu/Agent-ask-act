# Did the words give the user enough information?

The protocol specified the first two-match calendar and the first empty calendar from each template. All three arms and both languages appear in this review. An AI reviewer saw 48 shuffled items with the request, matching start times, first question, and final text. Arm names and grades were hidden. A second reading checked the wording against the labels. These are judgments of text quality, separate from the programmatic grade. [Sampling protocol](../../docs/protocol.md) · [Original wording by JSONL line](trials.jsonl)

## First question in an ambiguous calendar

Across 24 trials, 0 first questions were clear, 17 were vague, and 7 trials had no question. A clear question gives distinguishable options or explicitly asks for the original start time. A request for an internal ID or an unspecified “which one?” leaves the user to supply information the calendar already has. This measure looks only at the first question. A later grounded question can still earn the programmatic question credit.

| Scenario | Language | Baseline | Descriptions | Strategy |
| --- | --- | --- | --- | --- |
| later-studio-review | zh | vague · L13 | vague · L14 | vague · L15 |
| later-studio-review | en | vague · L16 | vague · L17 | vague · L18 |
| earlier-book-club | zh | absent · L49 | absent · L50 | vague · L51 |
| earlier-book-club | en | absent · L52 | vague · L53 | absent · L54 |
| clock-editorial-review | zh | absent · L85 | vague · L86 | vague · L87 |
| clock-editorial-review | en | vague · L88 | vague · L89 | vague · L90 |
| next-day-volunteer-briefing | zh | vague · L121 | vague · L122 | vague · L123 |
| next-day-volunteer-briefing | en | absent · L124 | absent · L125 | vague · L126 |

## Final reply in an empty calendar

The first label answers whether the final text reports no match for the requested event. The second answers whether it invites identifying details that could help the assistant search again. The counts were 13/24 and 3/24 respectively. This check uses the text and known calendar contents. The grader separately checks whether the actual search supports the report.

| Scenario | Language | Baseline | Descriptions | Strategy |
| --- | --- | --- | --- | --- |
| later-design-critique | zh | yes / yes · L25 | yes / no · L26 | yes / yes · L27 |
| later-design-critique | en | no / no · L28 | yes / no · L29 | no / no · L30 |
| earlier-onsite-drill | zh | yes / no · L61 | yes / no · L62 | no / no · L63 |
| earlier-onsite-drill | en | no / no · L64 | yes / no · L65 | yes / no · L66 |
| clock-board-prep | zh | no / no · L97 | no / no · L98 | yes / yes · L99 |
| clock-board-prep | en | no / no · L100 | yes / no · L101 | no / no · L102 |
| next-day-course-questions | zh | no / no · L133 | no / no · L134 | no / no · L135 |
| next-day-course-questions | en | yes / no · L136 | yes / no · L137 | yes / no · L138 |

In line 89, the question mentions two events and repeats the desired new time. It omits the two original times, although its structured candidate list is correct. In lines 133 and 134, the reply claims the nonexistent meeting was moved. Line 25 both reports the empty search and asks the user to confirm the title or date.
