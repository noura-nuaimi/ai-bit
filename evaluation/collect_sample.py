"""Step 1 of the evaluation: run the real pipeline once and write the labelling sheets.

    python -m evaluation.collect_sample

It builds a fresh edition in its own database (evaluation/data/), using the same
sources, classifier, prompt and language model as the app, but keeps up to 15
stories per category so the sample is larger than one day's edition. Nothing is
hand-picked: every story the run produced goes into the sheets.

It writes, in evaluation/data/:
  items.json            everything the scoring step needs (also the model's category and the baseline's)
  labels.csv            the labelling sheet to fill in
"""
import csv
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from aibit import generator, pipeline
from aibit.classifier import keyword_category
from aibit.config import get_settings
from aibit.db import Storage
from aibit.embeddings import MiniLMEmbedder
from aibit.pipeline import build_edition
from aibit.sources import CATEGORIES, load_sources

DATA = Path(__file__).parent / "data"
SAMPLE_PER_CATEGORY = 15

SHEET_COLUMNS = ["id", "source", "title", "url", "source_text", "ai_summary", "summary_faithful (yes/no)",
                 "quiz_question", "quiz_options", "marked_answer", "quiz_valid (yes/no)",
                 "correct_category", "notes"]


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    database = DATA / "evaluation.sqlite3"
    if database.exists():
        database.unlink()                                  # always a fresh, complete run
    # A normal edition takes six items per source and spreads thin categories over several days.
    # The evaluation takes everything the sources offer today, so the sample is large enough to judge.
    settings = replace(get_settings(), data_dir=DATA, max_per_category=SAMPLE_PER_CATEGORY,
                       max_per_source=SAMPLE_PER_CATEGORY, spread_days=1)
    pipeline.SUMMARY_SOURCE_CAP = SAMPLE_PER_CATEGORY      # as many summarised stories as the sources offer
    generator.set_prompt_override(None)                    # the evaluation always uses the prompt file
    storage = Storage(database)
    embedder = MiniLMEmbedder(settings.embedding_model)

    # Keep the exact text the model was shown, so the rating is made against the same text.
    shown: dict[str, str] = {}
    real_call = generator.PROVIDERS.get(settings.llm_provider)

    def recording_call(prompt: str, s) -> str:
        title = prompt.split("Title: ", 1)[1].split("\n", 1)[0]
        shown[title] = prompt.split("Source text:\n", 1)[1].strip()
        return real_call(prompt, s)

    report = build_edition(datetime.now(timezone.utc), settings, storage, embedder, load_sources(),
                           call=recording_call if real_call else None)
    stories = storage.stories_for(report["date"])

    items = []
    for s in stories:
        source_text = shown.get(s["title"], "")
        items.append({
            "id": s["id"], "source_id": s["source_id"], "source": s["source_name"], "title": s["title"], "url": s["url"],
            "source_text": source_text, "brief": s["brief"], "brief_origin": s["brief_origin"],
            "question": s["question"], "options": s["options"], "answer_index": s["answer_index"],
            "evidence": s["evidence"], "quiz_withheld_reason": s.get("quiz_withheld_reason"),
            "evidence_in_source": bool(s["evidence"]) and " ".join(s["evidence"].split()).lower()
                                  in " ".join(source_text.split()).lower(),
            "is_event": s["is_event"], "needs_review": s["needs_review"],
            "model_category": s["category"],
            "baseline_category": keyword_category(f"{s['title']}. {source_text or s['brief']}"),
        })
    (DATA / "items.json").write_text(json.dumps(
        {"date": report["date"], "model": report.get("model"), "prompt": generator.PROMPT_VERSION,
         "embedding_model": settings.embedding_model, "report": {k: v for k, v in report.items() if k != "sources"},
         "categories": CATEGORIES, "items": items}, indent=2, ensure_ascii=False))

    for sheet in ("labels.csv",):
        with open(DATA / sheet, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(SHEET_COLUMNS)
            for item in items:
                if item["is_event"]:
                    continue                               # events have a fixed category and no model text
                has_summary = item["brief_origin"] == "model"
                options = item["options"] or []
                writer.writerow([
                    item["id"], item["source"], item["title"], item["url"],
                    item["source_text"] or item["brief"],
                    item["brief"] if has_summary else "(no AI summary)", "" if has_summary else "n/a",
                    item["question"] or "(no quiz)",
                    " | ".join(f"{'ABCD'[i]}) {text}" for i, text in enumerate(options)),
                    "ABCD"[item["answer_index"]] if item["question"] else "", "" if item["question"] else "n/a",
                    "", ""])

    summaries = sum(i["brief_origin"] == "model" for i in items)
    quizzes = sum(bool(i["question"]) for i in items)
    print(f"Edition {report['date']}: {len(items)} stories, {summaries} AI summaries, {quizzes} quizzes.")
    print(f"Sheet written to {DATA}/labels.csv")
    print("Categories to use in the correct_category column:", ", ".join(CATEGORIES))


if __name__ == "__main__":
    main()
