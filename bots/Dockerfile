FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    POETRY_VIRTUALENVS_CREATE=false

WORKDIR /app

# зависимости (контекст сборки = корень репо, см. регламент деплоя)
RUN pip install poetry
COPY bots/pyproject.toml pyproject.toml
COPY bots/README.md README.md
RUN poetry install --only main --no-interaction --no-ansi --no-root

# код: вендоренное ядро + сам бот
COPY bots/oac /app/oac
COPY bots/mm_bot /app/mm_bot

USER nobody
EXPOSE 8000

# бот на диск не пишет — read_only-friendly
CMD ["python", "-m", "mm_bot"]
