"""Write a summary and a quiz for a story with a language model.

Two providers are supported behind one function:

* Ollama - a model running on this computer (free, text never leaves the machine)
* OpenAI - a hosted model (needs OPENAI_API_KEY, text is sent to OpenAI)

The model's answer is never trusted as it comes. `validate` checks the shape of
the answer and that the quiz evidence really appears in the source text. A quiz
that fails is withheld; the summary can still be shown.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from .config import ROOT, Settings

PROMPT_VERSION = "summary_quiz_v2"
MAX_SUMMARY_WORDS = 110         # the prompt asks for 90; a little slack is accepted
MIN_SOURCE_WORDS = 25           # shorter texts are not sent to the model


@dataclass
class Generated:
    summary: str | None = None
    question: str | None = None
    options: list[str] | None = None
    answer_index: int | None = None
    evidence: str | None = None
    quiz_withheld_reason: str | None = None

    @property
    def has_quiz(self) -> bool:
        return self.question is not None


# The owner of the hosted app can replace the prompt from the admin page without a
# new release. The file in prompts/ stays the reference version used by the evaluation.
_override: str | None = None


def set_prompt_override(text: str | None) -> None:
    """Use `text` instead of the prompt file (None goes back to the file)."""
    global _override
    if text is not None and ("{title}" not in text or "{text}" not in text):
        raise ValueError("the prompt must contain {title} and {text}")
    _override = text or None


def prompt_version() -> str:
    return "edited on the admin page" if _override else PROMPT_VERSION


def load_prompt(version: str = PROMPT_VERSION) -> str:
    return _override or (ROOT / "prompts" / f"{version}.txt").read_text()


def fill_prompt(title: str, text: str) -> str:
    """Put the title and source text into the prompt. Other braces in the prompt (JSON examples) are left alone."""
    return load_prompt().replace("{title}", title).replace("{text}", text[:6000])


def _squash(text: str) -> str:
    """Lower-case and keep only letters and digits, so quoting differences do not matter."""
    return re.sub(r"[^a-z0-9؀-ۿ]+", " ", text.lower()).strip()


def validate(raw: str, source_text: str) -> Generated:
    """Turn the model's raw answer into a Generated result, dropping anything unsupported."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return Generated(quiz_withheld_reason="answer was not valid JSON")
    if not isinstance(data, dict):
        return Generated(quiz_withheld_reason="answer was not a JSON object")

    result = Generated()
    summary = data.get("summary")
    if isinstance(summary, str) and 0 < len(summary.split()) <= MAX_SUMMARY_WORDS:
        result.summary = summary.strip()

    question, options = data.get("question"), data.get("options")
    answer, evidence = data.get("answer_index"), data.get("evidence")
    if not question:
        result.quiz_withheld_reason = "model declined: source too short"
    elif not (isinstance(options, list) and len(options) == 4
              and all(isinstance(o, str) and o.strip() for o in options)):
        result.quiz_withheld_reason = "quiz did not have four text options"
    elif len({_squash(o) for o in options}) != 4:
        result.quiz_withheld_reason = "quiz options were not all different"
    elif not (isinstance(answer, int) and not isinstance(answer, bool) and 0 <= answer <= 3):
        result.quiz_withheld_reason = "answer index was not 0 to 3"
    elif not (isinstance(evidence, str) and len(evidence.split()) >= 3
              and _squash(evidence) in _squash(source_text)):
        result.quiz_withheld_reason = "evidence was not found in the source text"
    else:
        result.question = question.strip()
        result.options = [o.strip() for o in options]
        result.answer_index = answer
        result.evidence = evidence.strip()
    return result


def call_ollama(prompt: str, settings: Settings) -> str:
    response = httpx.post(
        f"{settings.ollama_url}/api/chat",
        json={"model": settings.ollama_model, "stream": False, "format": "json",
              "options": {"temperature": 0},
              "messages": [{"role": "user", "content": prompt}]},
        timeout=300,
    )
    response.raise_for_status()
    return response.json()["message"]["content"]


def call_openai(prompt: str, settings: Settings) -> str:
    response = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {settings.openai_api_key}"},
        # No temperature is sent: newer OpenAI models only accept their default.
        json={"model": settings.openai_model,
              "response_format": {"type": "json_object"},
              "messages": [{"role": "user", "content": prompt}]},
        timeout=120,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


PROVIDERS: dict[str, Callable[[str, Settings], str]] = {"ollama": call_ollama, "openai": call_openai}


def provider_is_external(settings: Settings) -> bool:
    """True when story text would leave this computer."""
    return settings.llm_provider == "openai"


def model_label(settings: Settings) -> str:
    if settings.llm_provider == "openai":
        return f"openai:{settings.openai_model}"
    if settings.llm_provider == "ollama":
        return f"ollama:{settings.ollama_model}"
    return "none"


def generate(title: str, text: str, settings: Settings,
             call: Callable[[str, Settings], str] | None = None) -> Generated:
    """Ask the configured model for a summary and quiz, then validate the answer."""
    if len(text.split()) < MIN_SOURCE_WORDS:
        return Generated(quiz_withheld_reason="source text too short to send")
    call = call or PROVIDERS.get(settings.llm_provider)
    if call is None:
        return Generated(quiz_withheld_reason="no language model configured")
    prompt = fill_prompt(title, text)
    return validate(call(prompt, settings), text)


def check_provider(settings: Settings) -> tuple[bool, str]:
    """Used by the status page: is the configured model reachable?"""
    try:
        if settings.llm_provider == "ollama":
            tags = httpx.get(f"{settings.ollama_url}/api/tags", timeout=5).json()
            names = [m["name"] for m in tags.get("models", [])]
            if settings.ollama_model in names:
                return True, f"Ollama is running with {settings.ollama_model}"
            return False, f"Ollama is running but {settings.ollama_model} is not downloaded"
        if settings.llm_provider == "openai":
            if not settings.openai_api_key or settings.openai_api_key.startswith("replace-"):
                return False, "OPENAI_API_KEY is not set"
            if not settings.openai_model or settings.openai_model.startswith("replace-"):
                return False, "OPENAI_MODEL is not set"
            return True, f"OpenAI key is set; model {settings.openai_model}"
        return False, "No language model configured; stories show publisher excerpts only"
    except Exception as exc:
        return False, f"Model not reachable: {type(exc).__name__}"
