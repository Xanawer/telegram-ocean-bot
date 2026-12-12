#!/bin/sh
set -eu

if [ "${OCEAN_STORAGE_MODE:-remote}" = "local" ]; then
    # Railway only mounts the SQLite volume in the running application.
    echo "Local SQLite will be checked when the volume mounts."
    exit 0
fi

exec /app/.venv/bin/alembic upgrade head
