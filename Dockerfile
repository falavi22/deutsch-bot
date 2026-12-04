FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/deutsch-bot

# CPU-only PyTorch from its own index first, then the pinned lock file from PyPI
# (no --extra-index-url, so no package can be taken from the wrong index).
COPY requirements.lock.txt .
RUN pip install --index-url https://download.pytorch.org/whl/cpu \
        "$(grep '^torch==' requirements.lock.txt)" \
    && pip install -r requirements.lock.txt

# Non-root user; /data is the volume for the token file, databases and models.
RUN useradd --create-home --uid 1000 bot \
    && mkdir /data && chown bot:bot /data && chmod 700 /data

COPY app/ app/
COPY scripts/ scripts/
COPY tests/ tests/

USER bot
ENV DEUTSCH_BOT_STATE=/data \
    DEUTSCH_BOT_PYTHON=python

ENTRYPOINT ["./scripts/docker-entrypoint.sh"]
