#!/bin/bash
cd "$(dirname "$0")"
exec .venv/bin/gunicorn -b 127.0.0.1:8020 --timeout 180 --workers 1 --threads 4 app:app
