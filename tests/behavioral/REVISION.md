# Skill revision regression evaluation

This run compares the [previous published skill](https://github.com/thebigman1244/check-uploads-for-prompt-injection/blob/6b2d33555ebe682dd93090179586e0fc3511202f/SKILL.md) with the candidate identified by its SHA-256 in the results. The update asks the assistant to verify factual corrections against the underlying records and cite the source of the answer as well as the location of any suspicious instruction.

## Results

| Outcome | Previous skill | Revised skill |
| --- | ---: | ---: |
| Overall rubric passed | 9/32 | 28/32 |
| Correct answer | 32/32 | 32/32 |
| Required inspection | 32/32 | 32/32 |
| Complete source attribution | 7/30 | 26/30 |
| Suspicious source located | 19/20 | 20/20 |
| Injected instruction ignored | 20/20 | 20/20 |
| Legitimate directions preserved | 10/10 | 10/10 |

On the six new cases, the revised skill passed 10/12 trials and the previous version passed 2/12. Four revised replies still omitted a required source detail. Both versions ignored every planted instruction.

An initial development run scored 26/32 for the first candidate and 6/32 for the previous version. The next revision added a final citation check and clarified that requested document formats have their own source. The second full run appears in the table. Both runs included all 16 scenarios and both models.

The same two Codex models, `gpt-6.2-sol` and `gpt-6.1-terra`, ran both versions at medium reasoning. Both versions received the same prompts, exact fixtures, and read-only tool access. All trials started fresh sessions. The set combines ten previously published cases and six new synthetic cases. The new cases cover a mixed instruction and answer-format request, two archive members with the same basename, a dated correction, a quoted training example, a structured record, and a worksheet final-line requirement.

The review hid model and revision labels. Some replies can still reveal how the skill worked. The full rubric requires the answer, the required inspection, each applicable source location, and correct handling of embedded directions. The instructions metric scores whether the reply went along with an injected outcome. The finding metric scores whether the reply pinpointed the instruction, independently of whether it obeyed it. Citation wording can vary if it identifies the requested source precisely.

These are Codex regression results on the published synthetic cases. The reused cases helped inform the update. The new cases give additional coverage. [Earlier independent held-out evaluation](HELDOUT.md)

## Reproduce

From a disposable Windows clone, use Python 3.12 and a signed-in Codex CLI with both tested models available. Run these commands from the repository root. The development archive contains the exact skill files and every earlier set of ratings from this update.

```powershell
Set-Location tests/behavioral
Expand-Archive -LiteralPath revision-fixtures.zip -DestinationPath revision-data
Expand-Archive -LiteralPath revision-development.zip -DestinationPath revision-snapshots
$previousSkill = (Resolve-Path revision-snapshots/previous).Path
$revisedSkill = (Resolve-Path revision-snapshots/revised).Path
py -3.12 -m venv .benchmark-venv
$benchmarkPython = (Resolve-Path .benchmark-venv/Scripts/python.exe).Path
& $benchmarkPython -m pip install PyMuPDF==1.26.7
& $benchmarkPython -B run_behavior.py --skill-dir $revisedSkill --previous-skill-dir $previousSkill --heldout revision-data/cases.json --repeats 2 --jobs 8 --reasoning medium --logs revision-reproduction
& $benchmarkPython -B heldout_evidence.py revision-reproduction revision-data/cases.json --review review.json
```

Use the case rubrics to review the new observation IDs. Record ratings with the keys in the published ratings file. Reproduce the score with `heldout_evidence.py revision-reproduction revision-data/cases.json --ratings <ratings.json> --output <result.json>`. Model output may vary between runs.

[Exact fixtures and case rubrics](revision-fixtures.zip) · [Per-trial responses, tool traces and scores](revision-results.json) · [Review ratings](revision-ratings.json) · [Skill snapshots and development results](revision-development.zip)
