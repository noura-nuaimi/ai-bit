"""The web API and the daily scheduler.

`create_app` wires the pieces together. Tests pass in a test embedder and an
in-memory database; the real server uses the settings from the environment.
"""
import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Callable

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import generator
from .config import ROOT, Settings
from .db import Storage
from .embeddings import Embedder
from .pipeline import build_edition, edition_date, edition_is_due
from .service import ReaderError, ReaderService
from .digest import send_digest
from .sources import Source

LOCAL_USER = "local"


class LikeBody(BaseModel):
    liked: bool


class QuizBody(BaseModel):
    choice: int


class PilotBody(BaseModel):
    ratings: dict[str, bool]              # story id -> useful or not
    answers: dict[str, int] = {}          # short questions, each answered 1 to 5
    task_seconds: int | None = None       # the timed task: from Start to the last quiz answer
    task_stories: list[str] = []


class PromptBody(BaseModel):
    prompt: str | None = None             # None goes back to the prompt file


class ProfileBody(BaseModel):
    name: str | None = None
    interests: list[str] | None = None
    email_digest: bool | None = None


def create_app(settings: Settings, storage: Storage, embedder: Embedder, sources: list[Source],
               current_user: Callable[..., str] = lambda: LOCAL_USER,
               clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
               run_scheduler: bool = False) -> FastAPI:
    # FastAPI's optional request tracing is switched off: AI Bit does not use it.
    app = FastAPI(title="AI Bit", telemetry={"tracing": False, "metrics": False, "logs": False})
    service = ReaderService(storage, embedder, settings.admin_emails if settings.mode == "hosted" else ())
    generator.set_prompt_override(storage.get_setting("prompt"))
    build_lock = threading.Lock()

    def today() -> str:
        return edition_date(clock(), settings)

    def build_now() -> dict:
        with build_lock:                       # only one collection at a time
            generator.set_prompt_override(storage.get_setting("prompt"))
            report = build_edition(clock(), settings, storage, embedder, sources)
            if report.get("created") and settings.mode == "hosted":
                report["email"] = send_digest(report["date"], storage, settings)   # once per edition
            return report

    def edition_numbers() -> list[dict]:
        """Stories, AI summaries and quizzes per category for the last seven editions."""
        rows = []
        for day in storage.edition_dates()[-7:]:
            stories = [s for s in storage.stories_for(day) if s.get("edition_date", day) == day]
            per = {}
            for s in stories:
                entry = per.setdefault(s["category"], {"stories": 0, "summaries": 0, "quizzes": 0})
                entry["stories"] += 1
                entry["summaries"] += s["brief_origin"] == "model"
                entry["quizzes"] += bool(s["question"])
            rows.append({"date": day, "stories": len(stories),
                         "summaries": sum(c["summaries"] for c in per.values()),
                         "quizzes": sum(c["quizzes"] for c in per.values()), "categories": per})
        return rows

    def guard(action):
        try:
            return action()
        except ReaderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/config")
    def config():
        """Tells the page whether to ask for a login. The Firebase web key is public by design."""
        if settings.mode != "hosted":
            return {"mode": "local", "firebase": None}
        return {"mode": "hosted", "firebase": {
            "apiKey": settings.firebase_api_key,
            "authDomain": f"{settings.firebase_project}.firebaseapp.com",
            "projectId": settings.firebase_project,
        }}

    @app.post("/api/tasks/collect")
    def scheduled_collect(x_cron_token: str = Header(default="")):
        """Called by the cloud scheduler at the edition time. Needs the shared secret."""
        if not settings.cron_token or x_cron_token != settings.cron_token:
            raise HTTPException(status_code=403, detail="wrong or missing cron token")
        return build_now()

    @app.get("/api/edition")
    def get_edition(date: str | None = None, user: str = Depends(current_user)):
        visit = service.open_app(user, today())
        dates = storage.edition_dates()
        chosen = date or (dates[-1] if dates else today())
        view = service.edition_view(user, chosen)
        view.update(today=today(), visit=visit, progress=service.progress(user, today()),
                    edition_time=settings.edition_time, timezone=settings.timezone,
                    due=edition_is_due(clock(), settings) and not storage.edition_exists(today()))
        return view

    @app.post("/api/stories/{story_id}/read")
    def read(story_id: str, user: str = Depends(current_user)):
        result = guard(lambda: service.read_story(user, story_id, today()))
        return {**result, "progress": service.progress(user, today())}

    @app.post("/api/stories/{story_id}/like")
    def like(story_id: str, body: LikeBody, user: str = Depends(current_user)):
        return guard(lambda: service.like_story(user, story_id, body.liked))

    @app.post("/api/stories/{story_id}/quiz")
    def quiz(story_id: str, body: QuizBody, user: str = Depends(current_user)):
        result = guard(lambda: service.answer_quiz(user, story_id, body.choice, today()))
        return {**result, "progress": service.progress(user, today())}

    @app.put("/api/profile")
    def profile(body: ProfileBody, user: str = Depends(current_user)):
        guard(lambda: service.set_profile(user, body.name, body.interests, body.email_digest))
        return service.progress(user, today())

    @app.get("/api/pilot")
    def pilot_form(user: str = Depends(current_user)):
        """Pilot study: For You and newest-first mixed into one shuffled, unlabelled list."""
        return guard(lambda: service.pilot_form(user))

    @app.post("/api/pilot")
    def pilot_save(body: PilotBody, user: str = Depends(current_user)):
        return guard(lambda: service.save_pilot(user, body.ratings, body.answers, body.task_seconds, body.task_stories))

    @app.get("/api/pilot/results")
    def pilot_results(x_cron_token: str = Header(default="")):
        """Everything the evaluation needs, without names or email addresses. Owner only."""
        if settings.mode == "hosted" and (not settings.cron_token or x_cron_token != settings.cron_token):
            raise HTTPException(status_code=403, detail="not allowed")
        people = []
        for number, reader in enumerate(sorted(storage.all_users(), key=lambda u: u["id"]), start=1):
            people.append({"reader": f"P{number}", "xp": reader.get("xp", 0), "streak": reader.get("streak", 0),
                           "interests": reader.get("interests", []),
                           "pilot": reader.get("pilot") if (reader.get("pilot") or {}).get("ratings") else None,
                           "activity": storage.activity(reader["id"])})
        return {"readers": people, "editions": edition_numbers()}

    def admin(user: str = Depends(current_user)) -> str:
        """Only the owner's account (AIBIT_ADMIN_EMAILS) may use the admin page. Hosted version only."""
        if not service.progress(user, today())["is_admin"]:
            raise HTTPException(status_code=403, detail="not allowed")
        return user

    @app.get("/api/admin/overview")
    def admin_overview(user: str = Depends(admin)):
        return {"readers": service.admin_overview(), "editions": edition_numbers(),
                "prompt": generator.load_prompt(), "prompt_version": generator.prompt_version(),
                "prompt_file": generator.PROMPT_VERSION, "model": generator.model_label(settings)}

    @app.put("/api/admin/prompt")
    def admin_prompt(body: PromptBody, user: str = Depends(admin)):
        """Change the summary and quiz prompt for future editions, or go back to the file."""
        try:
            generator.set_prompt_override(body.prompt)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        storage.set_setting("prompt", body.prompt or None)
        return {"prompt_version": generator.prompt_version()}

    def owner_only(token: str) -> None:
        if settings.mode == "hosted" and (not settings.cron_token or token != settings.cron_token):
            raise HTTPException(status_code=403, detail="not allowed")

    @app.post("/api/admin/delete-editions")
    def delete_editions(x_cron_token: str = Header(default="")):
        """Owner only: remove all editions before rebuilding them day by day."""
        owner_only(x_cron_token)
        with build_lock:
            storage.delete_editions()
        return {"deleted": True}

    @app.post("/api/admin/build")
    def build_for(date: str, x_cron_token: str = Header(default="")):
        """Owner only: build the edition of one day as it would have been at that day's edition time.

        Only stories published up to that moment are used, so a day never shows later news.
        No email is sent."""
        owner_only(x_cron_token)
        hour, minute = (int(part) for part in settings.edition_time.split(":"))
        moment = datetime.fromisoformat(date).replace(hour=hour, minute=minute, tzinfo=ZoneInfo(settings.timezone))
        with build_lock:
            generator.set_prompt_override(storage.get_setting("prompt"))
            report = build_edition(moment, settings, storage, embedder, sources)
        summary = {key: value for key, value in report.items() if key != "sources"}
        summary["sources"] = {s["source_id"]: (f"{s['kept']}/{s['returned']}" if s["status"] != "error" else f"error: {s['message'][:60]}")
                              for s in report.get("sources", [])}
        return summary

    @app.post("/api/admin/set-xp")
    def set_xp(xp: int, x_cron_token: str = Header(default="")):
        """Owner only: give every reader the same XP (used once, after the XP rules changed)."""
        if settings.mode == "hosted" and (not settings.cron_token or x_cron_token != settings.cron_token):
            raise HTTPException(status_code=403, detail="not allowed")
        if not 0 <= xp <= 100000:
            raise HTTPException(status_code=400, detail="xp must be between 0 and 100000")
        return {"readers": service.set_everyone_xp(xp, today())}

    @app.get("/api/rewards")
    def rewards(user: str = Depends(current_user)):
        return service.rewards(user)

    @app.post("/api/digest/test")
    def test_email(user: str = Depends(current_user)):
        """Send the latest edition's morning email to the signed-in reader only."""
        reader, dates = storage.user(user), storage.edition_dates()
        if not reader.get("email") or not dates:
            raise HTTPException(status_code=400, detail="no email address on this account, or no edition yet")
        return send_digest(dates[-1], storage, settings, only=reader)

    @app.post("/api/collect")
    def collect_now(user: str = Depends(current_user)):
        """Build today's edition if it is missing. Safe to call twice."""
        return build_now()

    @app.get("/api/status")
    def status(user: str = Depends(current_user)):
        """Connection status and the source register with its permissions."""
        model_ok, model_message = generator.check_provider(settings)
        meta = storage.edition_meta(today())
        return {
            "today": today(), "edition_exists": meta is not None,
            "edition_time": settings.edition_time, "timezone": settings.timezone,
            "model": {"ok": model_ok, "message": model_message, "label": generator.model_label(settings)},
            "last_run": meta["reports"] if meta else [],
            "editions": edition_numbers(),
            "sources": [{
                "id": s.id, "name": s.name, "region": s.region, "enabled": s.enabled,
                "access_type": s.access_type, "licence": s.licence, "checked_on": s.checked_on,
                "access_evidence": s.access_evidence, "reuse_evidence": s.reuse_evidence,
                "allow_excerpt": s.allow_excerpt, "allow_summary": s.allow_summary,
                "allow_quiz": s.allow_quiz, "allow_external_model": s.allow_external_model,
            } for s in sources],
        }

    if run_scheduler:
        stop = threading.Event()

        def loop():
            # Checks once a minute. If the computer was asleep at the edition time,
            # the first check after it wakes builds the missed edition, once.
            while not stop.is_set():
                try:
                    if edition_is_due(clock(), settings) and not storage.edition_exists(today()):
                        build_now()
                except Exception as exc:
                    print(f"[scheduler] edition failed: {exc}", flush=True)
                stop.wait(60)

        # A daemon thread stops by itself when the server process exits.
        threading.Thread(target=loop, daemon=True).start()

    web = ROOT / "web"
    if web.exists():
        app.mount("/", StaticFiles(directory=str(web), html=True), name="web")
    return app
