#!/bin/sh
set -e
attempts=0
until alembic upgrade head; do
  attempts=$((attempts + 1))
  if [ "$attempts" -ge 5 ]; then
    echo "Database migrations failed after $attempts attempts" >&2
    exit 1
  fi
  echo "Migration attempt $attempts failed; retrying in 3s (database may be waking up)..."
  sleep 3
done
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
