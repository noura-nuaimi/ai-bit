# AI Bit

AI Bit is a daily AI news companion. Every morning it collects AI news from sources that
permit it, sorts the stories into seven categories, writes a short summary and a
one-question quiz where the licence allows, and shows them in a web app. Reading and
answering quizzes earns XP that grows a pixel pet, the Bit. A personal "For you" tab
picks six stories per day from each reader's interests, likes and reading.

Final project for *Software Engineering and Programming*, MBZUAI, Master's in Applied AI.

## Team and contributions

| Member | Contribution |
|---|---|
| Noura Al-Nuaimi | Sole author: idea, requirements, interface design, architecture decisions, source and licence review, evaluation design, pilot study, report. |

AI coding assistants were used during development, as the course permits. The design,
the choice of sources and the evaluation protocol are the author's.

## Two ways to run it: local and online

The repository contains one code base that runs in two modes. **The local mode is the one
to install and grade.** The online mode is the same application deployed for the pilot.

| | Local mode (this README) | Online mode |
|---|---|---|
| Purpose | Reproducible installation on one computer | Shared with pilot readers on phone and laptop |
| Readers | One reader, no sign-in | Accounts (Firebase Authentication: email or Google) |
| Storage | SQLite file in `data/` (`aibit/db.py`) | Firestore (`aibit/firestore_db.py`) |
| Daily edition | Started by the running app at 06:00, or `python -m aibit collect` | Google Cloud Scheduler calls the app at 06:00 Asia/Dubai |
| Extra features | None | Morning email, owner-only admin page (readers' activity, editions, prompt) |
| Needs | Python only | A Google Cloud project, see `deploy.sh` |
| Setting | `AIBIT_MODE=local` (default) | `AIBIT_MODE=hosted` |

Everything else is identical: the same collector, source register, classifier, ranker,
generator, game rules and web interface. `tests/test_firestore_storage.py` runs the same
reader journey against both storages and checks that they give the same result.

## Repository structure

```
aibit/
  sources.py        source register: loads and validates sources.json
  collector.py      reads feeds and APIs, date window, AI filter, topic filter
  embeddings.py     sentence embeddings (multilingual MiniLM, runs on the CPU)
  classifier.py     assigns one of seven categories; keyword baseline for comparison
  generator.py      summary and quiz from a language model, with validation
  ranker.py         "For you" ranking and the newest-first baseline
  pipeline.py       builds one daily edition from the steps above
  game.py           XP, levels, stages, streaks, rewards (pure rules)
  service.py        what a reader can do: open, read, like, answer, pilot study
  db.py             SQLite storage (local mode)
  firestore_db.py   Firestore storage (online mode)
  api.py            HTTP endpoints and the daily scheduler
  auth.py, server.py, digest.py   online mode: sign-in, entry point, morning email
  __main__.py       command line
web/                the interface (HTML, CSS, JavaScript, no build step)
sources.json        every source with its access and reuse permissions and evidence links
prompts/            the summary and quiz prompt, versioned
events/             hand-kept list of major UAE AI events
evaluation/         scripts and data for the evaluation (see evaluation/README.md)
tests/              automated tests
Dockerfile, deploy.sh, requirements-hosted.txt   online mode only
```

## Prerequisites

* Python 3.13. This is the only version the project was tested with.
* About 600 MB of disk space: the Python packages and the embedding model (252 MB, downloaded once on first use)
* Internet access to read the news sources
* A language model for summaries and quizzes. Choose one:

| Option | Cost | What is needed |
|---|---|---|
| OpenAI API | **Paid.** A daily edition makes about 10 to 25 short requests | An API key and a model ID in `.env` |
| Ollama | Free | [Ollama](https://ollama.com) installed, `ollama pull qwen2.5:7b` (4.7 GB), 8 GB of RAM or more |
| None | Free | Nothing. The app runs fully, but shows publisher excerpts only: no AI summaries and no quizzes |

No GPU is needed. The embedding model runs on the CPU.

## Installation

```bash
git clone https://github.com/noura-nuaimi/ai-bit.git
cd ai-bit
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

If `python3 --version` shows a version older than 3.13 (macOS ships 3.9), the simplest way to get
3.13 without changing the system is [uv](https://docs.astral.sh/uv/):

```bash
uv venv --python 3.13 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
```

## Configuration

```bash
cp .env.example .env
```

Open `.env` and set the language model. `.env` is ignored by Git; never commit it.

```bash
# OpenAI
AIBIT_LLM_PROVIDER=openai
OPENAI_API_KEY=<your key>
OPENAI_MODEL=<a model ID from your OpenAI account>   # the report used gpt-6-luna

# or Ollama
AIBIT_LLM_PROVIDER=ollama

# or no language model
AIBIT_LLM_PROVIDER=none
```

Other settings and their defaults: `AIBIT_TIMEZONE=Asia/Dubai`, `AIBIT_EDITION_TIME=06:00`,
`AIBIT_MAX_PER_CATEGORY=5`, `AIBIT_SPREAD_DAYS=3`.

## Usage

```bash
python -m aibit sources     # list every source and what it permits (no network needed)
python -m aibit collect     # build today's edition now (2 to 5 minutes; prints a report)
python -m aibit serve       # start the app, then open http://127.0.0.1:8000
```

`collect` is safe to repeat: one edition is built per day and a second run changes nothing.
While `serve` is running it also builds the day's edition by itself at the edition time.

In the app: read a story, answer its quiz, like stories, choose interests under the gear
button, tap the date for the calendar, and open "Sources and permissions" in Settings to
see every source with its licence, its evidence links and how many items it gave today.

## Testing

```bash
python -m pytest -q
```

Expected: `116 passed, 1 skipped`. The skipped file holds two tests that compare the online
storage with the local one and need the online packages; to run them as well:

```bash
pip install -r requirements-hosted.txt
python -m pytest -q        # 118 passed
```

The tests need no network, no language model and no API key: feeds, model answers and the
online database are replaced by small stand-ins.

## Evaluation

The method and the rating rules are in [`evaluation/README.md`](evaluation/README.md).
The data behind the report is in `evaluation/data/`.

```bash
python -m evaluation.collect_sample   # runs the real pipeline once, writes the labelling sheets
# fill in evaluation/data/labels.csv
python -m evaluation.score            # writes evaluation/data/results.md and results.json
```

`collect_sample` needs the language model configured in `.env`. `score` needs no model and
can be run on the committed sheets to reproduce the numbers in the report.

## Sources and legality

AI Bit reads only the feeds and APIs listed in `sources.json`. It does not search the open
web and does not scrape pages. For each source the register records how it may be accessed
and what may be reused, each with an evidence link and the date it was checked. The code
enforces these permissions:

* **Open licence** (for example arXiv metadata, GOV.UK, EFF, Global Voices, European Commission): a model may write a summary and a quiz, shown with attribution.
* **All rights reserved or licence not confirmed**: only the publisher's own short feed description (at most 60 words) is shown, with a link. Nothing is sent to a language model.
* Sites that forbid automated access are not used.

## External services

| Service | Used for | Required |
|---|---|---|
| The news sources in `sources.json` | Collecting stories | Yes |
| Hugging Face (model download) | The embedding model, first run only | Yes |
| OpenAI API | Summaries and quizzes | Only with `AIBIT_LLM_PROVIDER=openai` (paid) |
| Google Fonts | Interface fonts | No, the app falls back to system fonts |
| Firebase, Google Cloud Run, Firestore, Cloud Scheduler, Gmail SMTP | Online mode | No |

## Tested on

| | |
|---|---|
| Operating system | macOS 26.6.2 |
| Python | 3.13.18 |
| Hardware | Apple Mac with Apple silicon (arm64), CPU only, no GPU used |
| Online mode | Google Cloud Run, Python 3.13 container (linux/amd64) |

## Online mode (optional)

The pilot version is running at **https://aibit-pteacztyea-ew.a.run.app**. It can be opened on a
phone or a computer and needs a sign-in with a Google account or with an email and password.
Nothing has to be installed to try it. The owner of the deployment can see each reader's sign-in
email and reading activity on the admin page, which is how the pilot was monitored. The address
stays online for the assessment period; the local mode above does not depend on it.


`deploy.sh` deploys the same application to Google Cloud Run from Google Cloud Shell. It
asks for the Firebase project ID, the Firebase Web API key, the OpenAI key, a Gmail account
for the morning email and the owner's sign-in email. Keys and passwords are stored in
Google Secret Manager and are never written to a file or to this repository.

## Known limits

* Quizzes exist only for open-licence sources, so an edition has roughly 4 to 10 quizzes.
* Categories fed mainly by government and civil-society sources (Global AI News) are thinner than Research or Top Tools.
* The UAE events list is kept by hand, because the organisers publish no feed.
* Stories are also filtered for suitability, using words in the headline and description.
