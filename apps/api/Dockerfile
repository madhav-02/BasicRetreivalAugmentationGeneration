FROM python:3.12-slim-trixie AS api

COPY --from=ghcr.io/astral-sh/uv:0.12.21 /uv /bin/uv
ENV UV_NO_CACHE=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PATH=/srv/.venv/bin:$PATH
WORKDIR /srv

# Many PDFs rely on standard fonts without including them. With no fonts installed the
# text renders as empty boxes, both on the pages shown to you and to the layout model.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends fontconfig fonts-liberation fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups

COPY alembic.ini ./
COPY app ./app

RUN useradd --create-home --uid 1000 rag
USER rag

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


# The worker also reads whole documents, which needs machine learning libraries and models.
# They are kept out of the API image because they are large.
FROM api AS worker
USER root
RUN uv sync --locked --no-default-groups --group parsing
ENV DOCLING_MODELS_DIR=/opt/docling
RUN docling-tools models download --output-dir "$DOCLING_MODELS_DIR" layout tableformer
USER rag
CMD ["python", "-m", "procrastinate", "--app=app.jobs.job_app", "worker", "--concurrency=1"]
