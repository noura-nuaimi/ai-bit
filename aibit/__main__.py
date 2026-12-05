"""Command line: `python -m aibit serve` or `python -m aibit collect`."""
import argparse
import json
from datetime import datetime, timezone

from .config import get_settings
from .db import Storage
from .embeddings import MiniLMEmbedder
from .pipeline import build_edition
from .sources import load_sources


def main() -> None:
    parser = argparse.ArgumentParser(prog="aibit", description="AI Bit daily AI news companion")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start the app and the daily scheduler")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--host", default="127.0.0.1")
    commands.add_parser("collect", help="build today's edition now and exit")
    commands.add_parser("sources", help="list the source register and its permissions")
    args = parser.parse_args()

    settings = get_settings()
    sources = load_sources()

    if args.command == "sources":
        for s in sources:
            flags = [name for name, on in (("excerpt", s.allow_excerpt), ("summary", s.allow_summary),
                                           ("quiz", s.allow_quiz), ("external-model", s.allow_external_model)) if on]
            print(f"{s.id:14} {s.access_type:12} {s.licence:28} {', '.join(flags) or 'link only'}")
        return

    storage = Storage(settings.db_path)
    print(f"Loading the embedding model {settings.embedding_model} (first run downloads it)...", flush=True)
    embedder = MiniLMEmbedder(settings.embedding_model)

    if args.command == "collect":
        report = build_edition(datetime.now(timezone.utc), settings, storage, embedder, sources)
        print(json.dumps(report, indent=2))
        return

    import uvicorn
    from .api import create_app
    app = create_app(settings, storage, embedder, sources, run_scheduler=True)
    print(f"AI Bit is running at http://{args.host}:{args.port}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
