"""Entry point for the hosted version: `uvicorn aibit.server:app`.

AIBIT_MODE=hosted switches storage to Firestore and turns on Firebase sign-in.
With AIBIT_MODE=local this starts the same single-reader app as `python -m aibit serve`.
"""
from .api import create_app
from .config import get_settings
from .embeddings import MiniLMEmbedder
from .sources import load_sources

settings = get_settings()
embedder = MiniLMEmbedder(settings.embedding_model)
sources = load_sources()

if settings.mode == "hosted":
    from .auth import make_firebase_user
    from google.cloud import firestore

    from .firestore_db import FirestoreStorage

    storage = FirestoreStorage(firestore.Client(project=settings.firebase_project))
    # No scheduler thread here: the server sleeps between visits, so a cloud
    # scheduler calls /api/tasks/collect at the edition time instead.
    app = create_app(settings, storage, embedder, sources, current_user=make_firebase_user(storage, settings.firebase_project))
else:
    from .db import Storage

    app = create_app(settings, Storage(settings.db_path), embedder, sources, run_scheduler=True)
