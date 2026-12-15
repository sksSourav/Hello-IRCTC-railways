FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY scripts ./scripts
COPY data/raw ./data/raw
RUN python scripts/build_db.py

COPY app ./app

RUN useradd --system --no-create-home rail && chown -R rail /srv
USER rail

ENV PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/health')" || exit 1
# shell form so $PORT (set by hosts such as Render, Railway, Fly, Cloud Run) is honoured
CMD exec gunicorn -w 2 -b 0.0.0.0:${PORT} --access-logfile - app.server:app
