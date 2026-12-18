# LEON le Veilleur — image de production
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LEON_DATABASE_PATH=/data/leon.db

WORKDIR /app

# Utilisateur non privilégié
RUN groupadd --system leon \
    && useradd --system --gid leon --home-dir /app --shell /usr/sbin/nologin leon \
    && mkdir -p /data \
    && chown leon:leon /data

COPY pyproject.toml README.md ./
COPY leon ./leon
RUN pip install .

USER leon

# Base SQLite persistante (recherches, journal d'audit)
VOLUME ["/data"]

EXPOSE 8000

CMD ["leon", "serve", "--host", "0.0.0.0", "--port", "8000"]
