#!/bin/bash
set -euo pipefail
export PATH=/opt/aasp-cd/node/bin:/usr/bin:/bin
export HOME="$PWD"
export VITE_COLLECTION_TASKS=false
export npm_config_fetch_retries=2
cd frontend
npm ci --no-audit --no-fund --ignore-scripts
npm run build
test -s dist/index.html
