#!/usr/bin/env bash
# Exit on error
set -o errexit

# Install python dependencies
pip install -r requirements.txt

# Install lightweight MathJax SVG worker deps if Node.js is available
if command -v node >/dev/null 2>&1 && [ -f papers/mathjax_worker/package.json ]; then
  npm --prefix papers/mathjax_worker install --omit=dev --no-audit --no-fund
fi

# Collect static files for WhiteNoise
python manage.py collectstatic --no-input

# Run database migrations
python manage.py migrate
