# Hosted version of AI Bit (Google Cloud Run). The local version does not need Docker.
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 AIBIT_MODE=hosted AIBIT_MODEL_CACHE=/app/model-cache
COPY requirements.txt requirements-hosted.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-hosted.txt
# Download the embedding model while building, so the server starts quickly.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', cache_dir='/app/model-cache')"
COPY aibit ./aibit
# Save the category vectors now, so opening the app never has to load the model.
RUN python -c "import json; from aibit.classifier import CATEGORY_DESCRIPTIONS as C; from aibit.embeddings import MiniLMEmbedder as M; v = M('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2').embed(list(C.values())); json.dump({k: [float(x) for x in row] for k, row in zip(C, v)}, open('/app/model-cache/category_vectors.json', 'w'))"
COPY prompts ./prompts
COPY web ./web
COPY events ./events
COPY sources.json ./
CMD exec uvicorn aibit.server:app --host 0.0.0.0 --port ${PORT:-8080}
