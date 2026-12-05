"""Step 2 of the evaluation: turn the filled sheets and the pilot results into numbers.

    python -m evaluation.score

Reads evaluation/data/items.json, labels_rater1.csv, labels_rater2.csv (optional)
and pilot_results.json (optional), and writes evaluation/data/results.md and results.json.
"""
import csv
import json
import statistics
from datetime import datetime
from pathlib import Path

import numpy as np

from aibit import ranker
from aibit.db import Storage
from aibit.embeddings import MiniLMEmbedder
from aibit.config import get_settings
from aibit.classifier import CATEGORY_DESCRIPTIONS

from .stats import cohen_kappa, rate, show

DATA = Path(__file__).parent / "data"
YES, NO = {"yes", "y", "1", "true"}, {"no", "n", "0", "false"}
TASK_SECONDS = 300          # criterion 2: three stories and their quizzes within five minutes


def read_sheet(path: Path) -> dict[str, dict]:
    """One filled labelling sheet as {story id: {"summary": bool|None, "quiz": bool|None, "category": str}}."""
    labels = {}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            def answer(column: str):
                value = row[column].strip().lower()
                return True if value in YES else False if value in NO else None
            labels[row["id"]] = {"summary": answer("summary_faithful (yes/no)"),
                                 "quiz": answer("quiz_valid (yes/no)"),
                                 "category": row["correct_category"].strip().lower()}
    return labels


def judged(labels: dict, key: str) -> dict[str, bool]:
    return {story: row[key] for story, row in labels.items() if row[key] is not None}


def faithfulness(first: dict, second: dict | None, key: str) -> dict:
    """Share judged correct by rater 1, plus agreement with rater 2 when there is one.

    When both raters judged an item, it counts as correct only if both said yes."""
    one = judged(first, key)
    result = {"rater1": rate(sum(one.values()), len(one))}
    if second:
        two = judged(second, key)
        both = sorted(set(one) & set(two))
        if both:
            a, b = [one[i] for i in both], [two[i] for i in both]
            result["both_raters"] = rate(sum(x and y for x, y in zip(a, b)), len(both))
            result["agreement"] = sum(x == y for x, y in zip(a, b)) / len(both)
            result["kappa"] = round(cohen_kappa(a, b), 2)
    return result


def classifier_scores(items: list[dict], labels: dict, categories: list[str]) -> dict:
    """Accuracy of the embedding classifier and of the keyword baseline against the human category."""
    rows = [(i, labels[i["id"]]["category"]) for i in items
            if i["id"] in labels and labels[i["id"]]["category"] in categories]
    confusion = {truth: {} for _, truth in rows}
    for item, truth in rows:
        confusion[truth][item["model_category"]] = confusion[truth].get(item["model_category"], 0) + 1
    return {"model": rate(sum(i["model_category"] == t for i, t in rows), len(rows)),
            "keyword_baseline": rate(sum(i["baseline_category"] == t for i, t in rows), len(rows)),
            "confusion": confusion}


def simulated_readers(items: list[dict]) -> dict | None:
    """A check that needs no people: a reader interested in ONE category gets six picks.

    How many of the six are from that category, for For You and for newest-first?
    It measures whether interests steer the picks; it does not measure usefulness."""
    database = DATA / "evaluation.sqlite3"
    if not database.exists():
        return None
    storage = Storage(database)
    stories = [s for s in storage.stories_for(storage.edition_dates()[-1]) if not s["is_event"]]
    candidates = [ranker.Candidate(s["id"], s["vector"], s["published_at"]) for s in stories]
    category_of = {s["id"]: s["category"] for s in stories}
    vectors = dict(zip(CATEGORY_DESCRIPTIONS, MiniLMEmbedder(get_settings().embedding_model)
                       .embed(list(CATEGORY_DESCRIPTIONS.values()))))
    rows = {}
    for category in sorted(set(category_of.values())):
        available = min(6, sum(c == category for c in category_of.values()))
        profile = ranker.build_profile([], [], [vectors[category]])
        picked = sum(category_of[i] == category for i in ranker.rank_for_you(candidates, profile))
        newest = sum(category_of[i] == category for i in ranker.newest_first(candidates))
        rows[category] = {"available": available, "for_you": picked, "newest_first": newest}
    return rows


def pilot_scores(pilot: dict) -> dict:
    """Criterion 2 (time for three stories and their quizzes) and criterion 3 (useful stories)."""
    people, times, differences = [], [], []
    for reader in pilot["readers"]:
        row = {"reader": reader["reader"]}
        reads = sorted(datetime.fromisoformat(r["at"]) for r in reader["activity"]["reads"])
        answers = sorted(datetime.fromisoformat(q["at"]) for q in reader["activity"]["quiz"])
        if reader.get("pilot") and reader["pilot"].get("task_seconds"):
            # The guided task: the app measured it from the Start button to the last quiz answer.
            row["task_seconds"] = reader["pilot"]["task_seconds"]
            row["task_categories"] = len(reader["pilot"].get("task_categories") or [])
            times.append(row["task_seconds"])
        elif len(reads) >= 3:
            # From the first read to the last quiz answer given before a fourth story was opened.
            end = reads[3] if len(reads) > 3 else None
            in_task = [a for a in answers if a >= reads[0] and (end is None or a <= end)]
            finish = max([reads[2]] + in_task)
            row["task_seconds"] = round((finish - reads[0]).total_seconds())
            times.append(row["task_seconds"])
        if reader.get("pilot"):
            row["useful_for_you"] = reader["pilot"]["useful_for_you"]
            row["useful_newest"] = reader["pilot"]["useful_newest"]
            row["difference"] = row["useful_for_you"] - row["useful_newest"]
            row["answers"] = reader["pilot"]["answers"]
            differences.append(row["difference"])
        people.append(row)
    result = {"readers": people}
    if times:
        result["task"] = {"within_5_minutes": rate(sum(t <= TASK_SECONDS for t in times), len(times)),
                          "median_seconds": statistics.median(times)}
    if differences:
        result["for_you"] = {"mean_difference": round(statistics.mean(differences), 2),
                             "readers_with_at_least_one_more": sum(d >= 1 for d in differences),
                             "readers": len(differences)}
        questions = {}
        for row in people:
            for key, value in (row.get("answers") or {}).items():
                questions.setdefault(key, []).append(value)
        result["questions_mean_1_to_5"] = {k: round(statistics.mean(v), 1) for k, v in questions.items()}
    return result


def main() -> None:
    data = json.loads((DATA / "items.json").read_text())
    items = [i for i in data["items"] if not i["is_event"]]
    first = read_sheet(DATA / "labels_rater1.csv")
    second = read_sheet(DATA / "labels_rater2.csv") if (DATA / "labels_rater2.csv").exists() else None
    if second and not any(row["summary"] is not None or row["quiz"] is not None for row in second.values()):
        second = None                                       # the second sheet was not filled in

    with_summary = [i for i in items if i["brief_origin"] == "model"]
    with_quiz = [i for i in items if i["question"]]
    attempted = [i for i in items if i["brief_origin"] == "model" or "model error" in (i["quiz_withheld_reason"] or "")]
    results = {
        "run": {"date": data["date"], "model": data["model"], "prompt": data["prompt"],
                "stories": len(items), "ai_summaries": len(with_summary), "quizzes_shown": len(with_quiz)},
        "automatic": {
            "evidence_quote_found_in_source": rate(sum(i["evidence_in_source"] for i in with_quiz), len(with_quiz)),
            "quizzes_withheld_by_the_validator": rate(len(with_summary) - len(with_quiz), len(with_summary)),
            "model_calls_that_failed": rate(len(attempted) - len(with_summary), len(attempted)),
        },
        "summaries_faithful": faithfulness(first, second, "summary"),
        "quizzes_valid": faithfulness(first, second, "quiz"),
        "classifier": classifier_scores(items, first, list(data["categories"])),
        "simulated_readers": simulated_readers(items),
    }
    pilot_file = DATA / "pilot_results.json"
    if pilot_file.exists():
        results["pilot"] = pilot_scores(json.loads(pilot_file.read_text()))
    (DATA / "results.json").write_text(json.dumps(results, indent=2))

    lines = [f"# AI Bit evaluation results ({data['date']})", "",
             f"Model: {data['model']} · prompt: {data['prompt']} · {len(items)} stories, "
             f"{len(with_summary)} AI summaries, {len(with_quiz)} quizzes shown.", "",
             "## Criterion 1: summaries and quizzes reflect the source (target 90%)"]
    for name, key in (("Summaries judged faithful", "summaries_faithful"), ("Quizzes judged valid", "quizzes_valid")):
        block = results[key]
        lines.append(f"- {name}, rater 1: {show(block['rater1'])}")
        if "both_raters" in block:
            lines.append(f"  - both raters said yes: {show(block['both_raters'])}; "
                         f"raters agreed on {block['agreement']:.0%} of items, Cohen's kappa {block['kappa']}")
    auto = results["automatic"]
    lines += [f"- Evidence quote found word for word in the source: {show(auto['evidence_quote_found_in_source'])}",
              f"- Quizzes the validator withheld before display: {show(auto['quizzes_withheld_by_the_validator'])}",
              f"- Model calls that failed: {show(auto['model_calls_that_failed'])}", "",
              "## Classifier against the human category",
              f"- Embedding classifier: {show(results['classifier']['model'])}",
              f"- Keyword baseline: {show(results['classifier']['keyword_baseline'])}"]
    if results["simulated_readers"]:
        lines += ["", "## Simulated one-interest readers: picks from the chosen category (out of 6)",
                  "| Interest | Stories available | For You | Newest-first |", "|---|---|---|---|"]
        lines += [f"| {c} | {r['available']} | {r['for_you']} | {r['newest_first']} |"
                  for c, r in results["simulated_readers"].items()]
    if "pilot" in results:
        pilot = results["pilot"]
        lines += ["", "## Pilot"]
        if "task" in pilot:
            lines.append(f"- Criterion 2, three stories and quizzes within 5 minutes: "
                         f"{show(pilot['task']['within_5_minutes'])}; median {pilot['task']['median_seconds']} s")
        if "for_you" in pilot:
            f = pilot["for_you"]
            lines.append(f"- Criterion 3, useful stories in For You minus newest-first: mean {f['mean_difference']:+}; "
                         f"{f['readers_with_at_least_one_more']} of {f['readers']} readers had at least one more")
            lines.append(f"- Questions (1 to 5): {pilot['questions_mean_1_to_5']}")
        lines += ["", "| Reader | Task time (s) | Useful: For You | Useful: newest | Difference |", "|---|---|---|---|---|"]
        lines += [f"| {r['reader']} | {r.get('task_seconds', '–')} | {r.get('useful_for_you', '–')} | "
                  f"{r.get('useful_newest', '–')} | {r.get('difference', '–')} |" for r in pilot["readers"]]
    (DATA / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
