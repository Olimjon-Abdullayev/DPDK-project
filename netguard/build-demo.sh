#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
rm -rf -- demo-dist
mkdir -p demo-dist
for f in index.html style.css app.mjs profile.mjs benchmarks.mjs; do
    cp "web/$f" "demo-dist/$f"
done
echo "Static demo ready in netguard/demo-dist (no credentials, telemetry or API)."
