#!/bin/bash
# Reconstrói e reinicia o sistema com o código que está em /opt/fenotipagem/app (não baixa nada).
set -euo pipefail
cd /opt/fenotipagem/app
export VERSAO=$(git rev-parse --short HEAD)
cd deploy/servidor && docker compose up -d --build
docker image prune -f >/dev/null 2>&1 || true
echo "$(date -Is) no ar: $VERSAO"
