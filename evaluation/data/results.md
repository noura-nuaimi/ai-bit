# AI Bit evaluation results (2026-12-06)

Model: openai:gpt-6-luna · prompt: summary_quiz_v2 · 76 stories, 22 AI summaries, 22 quizzes shown.

## Criterion 1: summaries and quizzes reflect the source (target 90%)
- Summaries judged faithful: 22/22 = 100% (95% CI 85% to 100%)
- Quizzes judged valid: 22/22 = 100% (95% CI 85% to 100%)
- Evidence quote found word for word in the source: 22/22 = 100% (95% CI 85% to 100%)
- Quizzes the validator withheld before display: 0/22 = 0% (95% CI 0% to 15%)
- Model calls that failed: 0/22 = 0% (95% CI 0% to 15%)

## Classifier against the human category
- Embedding classifier: 57/76 = 75% (95% CI 64% to 83%)
- Keyword baseline: 29/76 = 38% (95% CI 28% to 49%)

## Pilot
- Criterion 2, three stories and quizzes within 5 minutes: 8/8 = 100% (95% CI 68% to 100%); median 103.0 s
- Criterion 3, useful stories in For You minus newest-first: mean +0.38; 3 of 8 readers had at least one more
- Questions (1 to 5): {'quizzes': 4.9, 'easy': 4.8, 'again': 4.6, 'summaries': 4.8}

| Reader | Task time (s) | Useful: For You | Useful: newest | Difference |
|---|---|---|---|---|
| R1 | 37 | 3 | 4 | -1 |
| R2 | 153 | 3 | 4 | -1 |
| R3 | 164 | 6 | 6 | 0 |
| R4 | 40 | 4 | 2 | 2 |
| R5 | 169 | 5 | 4 | 1 |
| R6 | 32 | 6 | 6 | 0 |
| R7 | 53 | 4 | 2 | 2 |
| R8 | 173 | 5 | 5 | 0 |
