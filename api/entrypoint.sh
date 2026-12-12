#!/bin/sh
set -eu

python -m core.bootstrap
exec gunicorn \
    --bind 0.0.0.0:5000 \
    --workers 2 \
    --threads 4 \
    --access-logfile - \
    --error-logfile - \
    "main:criar_app()"
