#!/bin/sh
# Apply pending migrations, then start the given command (uvicorn by default). NF-05.
set -e
alembic upgrade head
exec "$@"
