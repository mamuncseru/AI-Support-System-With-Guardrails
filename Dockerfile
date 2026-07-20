FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY support_system ./support_system
COPY docs ./docs

RUN pip install --no-cache-dir .

# Non-root runtime user; /app/data holds the SQLite DB and trace log (volume).
RUN useradd --create-home appuser && mkdir -p /app/data && chown -R appuser /app/data
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)"

CMD ["uvicorn", "support_system.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
