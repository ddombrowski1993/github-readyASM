#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"
python -m pip install -r requirements-api.txt
npm --prefix prototype ci --include=dev
npm --prefix prototype run build
test -s prototype/dist/index.html
