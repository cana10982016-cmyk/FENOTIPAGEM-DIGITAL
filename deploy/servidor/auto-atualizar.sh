#!/bin/bash
# Roda a cada 5 minutos (timer fenotipagem-atualizar do systemd).
# Se houver versão nova no GitHub e ninguém estiver enviando arquivos ou montando/processando voos, atualiza.
# Assim o servidor se mantém sozinho: basta publicar no GitHub (branch main).
main() {
  set -euo pipefail
  exec 9>/run/fenotipagem-atualizar.lock
  flock -n 9 || exit 0
  cd /opt/fenotipagem/app
  git fetch -q origin main
  [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] && exit 0
  DOMINIO=$(grep '^DOMINIO=' deploy/servidor/.env | cut -d= -f2 | cut -d, -f1 | tr -d ' ')
  SSLIP=$(grep -o '[0-9-]*\.sslip\.io' deploy/servidor/.env | head -1)
  SAUDE=$(curl -fsS -m 20 "https://$DOMINIO/api/saude" || curl -fsS -m 20 "https://$SSLIP/api/saude" || echo '{}')
  if echo "$SAUDE" | grep -q '"ocupado":true'; then
    echo "$(date -Is) versão nova $(git rev-parse --short origin/main) esperando: sistema ocupado: $SAUDE"
    exit 0
  fi
  echo "$(date -Is) atualizando $(git rev-parse --short HEAD) -> $(git rev-parse --short origin/main)"
  git merge -q --ff-only origin/main
  exec /opt/fenotipagem/app/deploy/servidor/subir.sh
}
main "$@"
