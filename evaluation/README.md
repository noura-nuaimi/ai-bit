# Evaluation

This folder measures AI Bit against the success criteria of the proposal. Every
number in the report comes from the two commands below and the files they write
to `evaluation/data/`.

## The criteria and how each is measured

| Criterion | What is counted | How it is judged | Reported as |
|---|---|---|---|
| 1. At least 90% of AI summaries and quizzes reflect the source | Every AI summary and every quiz from one complete pipeline run (nothing hand-picked). Only stories whose licence permits a summary have one; the others show publisher text and are outside this criterion | Rated against the exact text the model was shown | Count, share, 95% Wilson interval |
| 2. Three stories from different categories, with quizzes, within 5 minutes | A guided challenge in the pilot study: three stories with a quiz from three categories; the story text is removed when the question appears | The app measures the time from Start to the last answer | Readers within 300 s, median time |
| 3. For You gives at least one more useful story in six than newest-first | Six For You picks and the six newest stories, merged and shuffled without labels | Each pilot reader marks every story useful or not useful | Useful count per list, difference per reader, mean difference |
| Supporting: the classifier | Every non-event story of the run | One human category per story | Accuracy of the embedding classifier and of a keyword baseline, with intervals and a confusion table |

### Rating rules

* A **summary is faithful** only if every fact in it (names, numbers, claims) is stated in the source text shown beside it. One unsupported fact makes it "no".
* A **quiz is valid** only if (a) the source text answers the question, (b) the marked answer is the correct one, and (c) no other option is also correct.
* **Category**: choose the single best of `trends, tools, enterprise, global, research, arabworld`.

### Checks that need no people

* Whether each quiz's evidence quote appears word for word in the source text.
* How many quizzes the app's own validator withheld before display.
* Simulated readers with one interest each: how many of their six picks come from that category under For You and under newest-first. This shows that interests steer the picks; it says nothing about usefulness.

## Running it

```bash
# 1. Run the real pipeline once and write the labelling sheets (needs the model configured in .env)
python -m evaluation.collect_sample

# 2. Fill in evaluation/data/labels.csv.
#    Columns to fill: summary_faithful (yes/no), quiz_valid (yes/no), correct_category.

# 3. Optional: download the pilot results from the hosted app into evaluation/data/pilot_results.json
#    curl -H "X-Cron-Token: <token>" https://<app>/api/pilot/results > evaluation/data/pilot_results.json

# 4. Compute every number
python -m evaluation.score        # writes evaluation/data/results.md and results.json
```

## Limits

One pipeline run and a pilot of a few readers are small samples. The intervals
are reported so that a share such as 95% is not read as proof that the true rate
is above 90%.
