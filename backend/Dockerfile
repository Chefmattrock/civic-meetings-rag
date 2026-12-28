FROM python:3.12-slim

# The image serves the API only. The ingestion workers and import scripts run from a
# virtualenv on a machine that can reach the database (see deploy/SELF_HOSTING.md).
WORKDIR /app

COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./

RUN pip install --no-cache-dir .

# Run as an unprivileged user. The application files stay owned by root, and the process
# writes nothing under /app, so a compromised API process cannot change its own code.
ENV PYTHONDONTWRITEBYTECODE=1
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
