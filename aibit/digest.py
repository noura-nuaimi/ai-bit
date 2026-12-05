"""The morning email: a short teaser sent after the daily edition is built.

It follows the original AIbit design: a subject with the date, the reader's own
Bit, three headlines from three different categories, a few numbers and a link
back to the app.
Only headlines and links are sent, never article text. Readers can switch the
email off in the app. Used by the hosted version only; without the SMTP
settings nothing is sent.
"""
import smtplib
from datetime import date as Date
from email.message import EmailMessage
from html import escape

from .config import Settings
from .game import bit_state
from .sources import CATEGORIES

ORIGIN_RANK = {"model": 0, "publisher": 1, "link-only": 2}


def top_stories(stories: list[dict], count: int = 3) -> list[dict]:
    """The first `count` news stories from different categories, those with a summary first."""
    news = sorted((s for s in stories if not s["is_event"]),
                  key=lambda s: ORIGIN_RANK.get(s["brief_origin"], 3))     # stable: keeps newest first
    picked, used = [], set()
    for story in news:
        if story["category"] not in used and len(picked) < count:
            picked.append(story)
            used.add(story["category"])
    return picked


CATEGORY_COLOURS = {"trends": "#7c6af7", "tools": "#12a37f", "enterprise": "#c98a12", "global": "#d6409f",
                    "events": "#0e9aa7", "research": "#8b5cf6", "arabworld": "#d97706"}
STAGE_LINES = {
    "Baby": "is just getting started. Feed it a story!",
    "Toddler": "is finding its feet. Keep reading!",
    "Child": "is growing fast and hungry for news.",
    "Teen": "has opinions now. Give it something to think about.",
    "Adult": "is all grown up and ready for today.",
    "Master": "has seen it all, and still wants more.",
}


def build_digest(edition: str, stories: list[dict], reader: dict, settings: Settings) -> EmailMessage:
    """Write one reader's email, as plain text with an HTML copy.

    The picture is the reader's own Bit at its current stage, served by the app."""
    day = Date.fromisoformat(edition).strftime("%A, %-d %b %Y")
    top = top_stories(stories)
    bit = bit_state(reader.get("xp", 0))
    first_name = (reader.get("name") or "there").split()[0].title()
    streak = reader.get("streak", 0)
    quizzes = sum(1 for s in stories if s.get("question"))
    categories = len({s["category"] for s in stories})
    numbers = [(len(stories), "stories"), (categories, "categories"), (quizzes, "quizzes"), (streak, "day streak")]
    stats = f"{len(stories)} stories · {categories} categories · {quizzes} quizzes ready · Your streak: {streak} days"
    bit_line = f"Your Bit is a {bit.stage} (level {bit.level}) and {STAGE_LINES[bit.stage]}"
    footer = "You get this email because you have an AIbit account. Turn it off in the app under Settings."

    lines = [f"Good morning, {first_name}! Your AI news for today is ready.", bit_line, ""]
    lines += [f"[{CATEGORIES[s['category']]}] {s['title']} ({s['source_name']})" for s in top]
    lines += ["", f"Open AIbit: {settings.app_url}", "", stats, "", footer]

    font = "font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif"
    cards = "".join(
        f"<tr><td style='padding:0 0 10px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        f"style='background:#ffffff;border-radius:14px;border-left:5px solid {CATEGORY_COLOURS[s['category']]}'>"
        f"<tr><td style='padding:14px 16px;{font}'>"
        f"<span style='display:inline-block;background:{CATEGORY_COLOURS[s['category']]};color:#ffffff;font-size:11px;"
        f"font-weight:700;padding:3px 10px;border-radius:999px'>{escape(CATEGORIES[s['category']])}</span>"
        f"<div style='font-size:16px;font-weight:700;color:#1d1b3a;line-height:1.35;margin:8px 0 4px'>{escape(s['title'])}</div>"
        f"<div style='font-size:12px;color:#6b6a85'>{escape(s['source_name'])}</div></td></tr></table></td></tr>"
        for s in top)
    boxes = "".join(
        f"<td align='center' width='25%' style='padding:0 3px'><div style='background:#ffffff;border-radius:12px;padding:10px 2px;{font}'>"
        f"<div style='font-size:20px;font-weight:800;color:#5b4bd6'>{value}</div>"
        f"<div style='font-size:10px;color:#6b6a85;text-transform:uppercase;letter-spacing:.4px'>{label}</div></div></td>"
        for value, label in numbers)
    html = (
        f"<div style='background:#efeefb;padding:18px 10px'>"
        f"<table role='presentation' align='center' width='100%' cellpadding='0' cellspacing='0' style='max-width:520px;margin:0 auto'>"
        # the colourful top with the reader's own Bit
        f"<tr><td align='center' bgcolor='#6b5fd3' style='background:linear-gradient(135deg,#6b5fd3 0%,#b04fc4 60%,#f76ac8 100%);"
        f"border-radius:22px 22px 0 0;padding:26px 20px 22px;{font}'>"
        f"<div style='font-size:12px;letter-spacing:2px;color:#e9e4ff;font-weight:700'>AIBIT · {escape(day.upper())}</div>"
        f"<div style='width:112px;height:112px;margin:14px auto 10px;background:#ffffff;border-radius:50%'>"
        f"<img src='{escape(settings.app_url)}/bit-{bit.stage_number}.png' width='96' height='96' alt='Your Bit' "
        f"style='display:block;margin:0 auto;padding-top:8px;image-rendering:pixelated'></div>"
        f"<div style='font-size:26px;font-weight:800;color:#ffffff'>Good morning, {escape(first_name)}! ☀️</div>"
        f"<div style='font-size:14px;color:#f3efff;margin-top:6px;line-height:1.5'>{escape(bit_line)}</div>"
        f"<div style='display:inline-block;margin-top:12px;background:rgba(255,255,255,.22);color:#ffffff;font-size:13px;"
        f"font-weight:700;padding:6px 14px;border-radius:999px'>🔥 {streak} day streak · Level {bit.level}</div></td></tr>"
        # the three headlines
        f"<tr><td style='background:#f6f5ff;padding:18px 16px 6px;{font}'>"
        f"<div style='font-size:13px;font-weight:800;color:#1d1b3a;letter-spacing:.4px;margin-bottom:10px'>✨ FRESH FOR YOU TODAY</div>"
        f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'>{cards}</table></td></tr>"
        f"<tr><td align='center' style='background:#f6f5ff;padding:6px 16px 18px;{font}'>"
        f"<a href='{escape(settings.app_url)}' style='display:inline-block;background:#6b5fd3;color:#ffffff;font-size:16px;"
        f"font-weight:800;padding:14px 34px;border-radius:999px;text-decoration:none'>Feed your Bit →</a></td></tr>"
        f"<tr><td style='background:#e7e4fb;border-radius:0 0 22px 22px;padding:14px 12px'>"
        f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>{boxes}</tr></table></td></tr>"
        f"<tr><td align='center' style='padding:14px 16px;font-size:11px;color:#8a88a6;{font}'>{escape(footer)}</td></tr>"
        f"</table></div>")

    message = EmailMessage()
    message["Subject"] = f"☀️ Your AIbit is ready — {day}"
    message["From"] = f"AIbit <{settings.smtp_user}>"
    message["To"] = reader["email"]
    message.set_content("\n".join(lines))
    message.add_alternative(html, subtype="html")
    return message


def smtp_send(messages: list[EmailMessage], settings: Settings) -> None:
    """Send through Gmail with an app password (kept in the secret store, never in the code)."""
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(settings.smtp_user, settings.smtp_password)
        for message in messages:
            server.send_message(message)


def send_digest(edition: str, storage, settings: Settings, send=smtp_send, only: dict | None = None) -> dict:
    """Email every reader who has an address and has not switched the email off.

    `only` sends to one reader instead (the "send me a test email" button)."""
    if not (settings.smtp_user and settings.smtp_password and settings.app_url):
        return {"sent": 0, "note": "email is not configured"}
    stories = storage.stories_for(edition)
    readers = [only] if only else storage.digest_readers()
    if not stories or not readers:
        return {"sent": 0, "note": "nothing to send"}
    try:
        send([build_digest(edition, stories, reader, settings) for reader in readers], settings)
    except Exception as exc:                     # a mail problem must never break the edition
        return {"sent": 0, "note": f"email failed: {type(exc).__name__}"}
    return {"sent": len(readers), "note": "ok"}
