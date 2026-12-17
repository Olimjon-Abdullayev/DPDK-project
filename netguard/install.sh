#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3.9+ is required"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,9), "Python 3.9+ required"'
umask 077
mkdir -p profiles
if [[ ! -f .password ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > .password
fi
chmod 600 .password
if [[ ! -f profiles/example.json ]]; then
  cp examples/link.json profiles/example.json
fi
echo "Ready. Edit profiles/example.json for your authorized isolated link before enabling benchmarks."
echo "Dashboard: python3 dashboard.py --port 8001"
echo "Automatic startup: python3 manage.py --help (see README.md)"
echo "Username: admin; password: cat .password"
