#!/bin/bash
# Reconstrói e reinicia o sistema com o código que está em /opt/fenotipagem/app (não baixa nada).
set -euo pipefail
cd /opt/fenotipagem/app
# atualizar manual (pelo terminal do servidor), sempre igual ao do repositório
printf '#!/bin/bash\nset -e\ncd /opt/fenotipagem/app && git pull --ff-only origin main && exec /opt/fenotipagem/app/deploy/servidor/subir.sh\n' > /opt/fenotipagem/atualizar.sh
chmod +x /opt/fenotipagem/atualizar.sh
export VERSAO=$(git rev-parse --short HEAD)
cd deploy/servidor && docker compose up -d --build
docker image prune -f >/dev/null 2>&1 || true
echo "$(date -Is) no ar: $VERSAO"
