#!/bin/bash
# Reconstrói e reinicia o sistema com o código que está em /opt/fenotipagem/app (não baixa nada).
set -euo pipefail
cd /opt/fenotipagem/app
# atualizar manual (pelo terminal do servidor), sempre igual ao do repositório
printf '#!/bin/bash\nset -e\ncd /opt/fenotipagem/app && git pull --ff-only origin main && exec /opt/fenotipagem/app/deploy/servidor/subir.sh\n' > /opt/fenotipagem/atualizar.sh
chmod +x /opt/fenotipagem/atualizar.sh
# endereços (deploy/servidor/dominios.txt): o Caddy atende todos com HTTPS, e o primeiro vira o endereço dos links
if [ -f deploy/servidor/dominios.txt ]; then
  DOMS=$(grep -v '^\s*#' deploy/servidor/dominios.txt | tr -d ' \r' | grep -v '^$' || true)
  if [ -n "$DOMS" ]; then
    echo "DOMINIO=$(echo "$DOMS" | paste -sd, - | sed 's/,/, /g')" > deploy/servidor/.env
    PRINC=$(echo "$DOMS" | head -1)
    if grep -q '^LINK_BASE=' /opt/fenotipagem/.env; then sed -i "s|^LINK_BASE=.*|LINK_BASE=https://$PRINC|" /opt/fenotipagem/.env; else echo "LINK_BASE=https://$PRINC" >> /opt/fenotipagem/.env; fi
  fi
fi
export VERSAO=$(git rev-parse --short HEAD)
cd deploy/servidor && docker compose up -d --build
docker image prune -f >/dev/null 2>&1 || true
echo "$(date -Is) no ar: $VERSAO"
