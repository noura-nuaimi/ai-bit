"""Settings read from environment variables (see .env.example).

Nothing secret is stored in the code. Every setting has a default that
works for the local, single-user installation.
"""
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path: Path = ROOT / ".env") -> None:
    """Load KEY=VALUE lines from .env without overriding real environment variables."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Settings:
    data_dir: Path
    timezone: str            # the edition day follows this time zone
    edition_time: str        # HH:MM, when the daily edition is collected
    llm_provider: str        # "ollama", "openai" or "none"
    ollama_url: str
    ollama_model: str
    openai_api_key: str
    openai_model: str
    embedding_model: str
    max_per_source: int      # newest items kept from each source per day
    window_days: int         # how old a news item may be
    max_per_category: int = 5  # stories shown per category in one edition
    spread_days: int = 3       # a category with little news is spread over about this many editions
    mode: str = "local"      # "local": one reader, SQLite. "hosted": Firebase login, Firestore
    cron_token: str = ""     # hosted: secret the scheduler sends to start the daily edition
    firebase_api_key: str = ""   # hosted: the project's Web API key (public by design)
    firebase_project: str = ""   # hosted: the Firebase project ID
    smtp_user: str = ""      # hosted: the Gmail address that sends the morning email
    smtp_password: str = ""  # hosted: that account's app password (from the secret store)
    app_url: str = ""        # hosted: the public address, used for the link in the email
    admin_emails: tuple = () # hosted: accounts that may open the admin page

    @property
    def db_path(self) -> Path:
        return self.data_dir / "aibit.sqlite3"


def get_settings() -> Settings:
    load_env_file()
    env = os.environ.get
    return Settings(
        data_dir=Path(env("AIBIT_DATA_DIR", str(ROOT / "data"))),
        timezone=env("AIBIT_TIMEZONE", "Asia/Dubai"),
        edition_time=env("AIBIT_EDITION_TIME", "06:00"),
        llm_provider=env("AIBIT_LLM_PROVIDER", "ollama").lower(),
        ollama_url=env("OLLAMA_URL", "http://127.0.0.1:11434"),
        ollama_model=env("OLLAMA_MODEL", "qwen2.5:7b"),
        openai_api_key=env("OPENAI_API_KEY", ""),
        openai_model=env("OPENAI_MODEL", ""),
        embedding_model=env(
            "AIBIT_EMBEDDING_MODEL",
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        ),
        max_per_source=int(env("AIBIT_MAX_PER_SOURCE", "6")),
        max_per_category=int(env("AIBIT_MAX_PER_CATEGORY", "5")),
        spread_days=int(env("AIBIT_SPREAD_DAYS", "3")),
        window_days=int(env("AIBIT_WINDOW_DAYS", "7")),
        mode=env("AIBIT_MODE", "local").lower(),
        cron_token=env("AIBIT_CRON_TOKEN", ""),
        firebase_api_key=env("AIBIT_FIREBASE_API_KEY", ""),
        firebase_project=env("AIBIT_FIREBASE_PROJECT", ""),
        smtp_user=env("AIBIT_SMTP_USER", ""),
        smtp_password=env("AIBIT_SMTP_PASSWORD", ""),
        app_url=env("AIBIT_APP_URL", ""),
        admin_emails=tuple(e.strip().lower() for e in env("AIBIT_ADMIN_EMAILS", "").split(",") if e.strip()),
    )
