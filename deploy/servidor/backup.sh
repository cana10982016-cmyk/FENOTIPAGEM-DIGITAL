#!/bin/bash
# Cópia diária do banco (schema do sistema no Supabase) para /opt/fenotipagem/backup.
# Os arquivos (ortomosaicos) e estas cópias ficam protegidos pelos backups automáticos da Hetzner.
set -euo pipefail
B=/opt/fenotipagem
mkdir -p $B/backup
URL=$(grep -E '^DATABASE_URL=' $B/.env | head -1 | cut -d= -f2- | sed 's/^"//; s/"$//; s/+psycopg//')
SCHEMA=$(grep -E '^DB_SCHEMA=' $B/.env | head -1 | cut -d= -f2- | tr -d '"')
DIA=$(date +%F)
docker run --rm --network host -e PGURL="$URL" postgres:17 \
  sh -c 'pg_dump "$PGURL" '"${SCHEMA:+-n $SCHEMA}"' -Fc --no-owner --no-privileges' > $B/backup/banco-$DIA.dump.tmp
mv $B/backup/banco-$DIA.dump.tmp $B/backup/banco-$DIA.dump
# guarda as últimas 30 cópias
ls -1t $B/backup/banco-*.dump | tail -n +31 | xargs -r rm -f
echo "backup ok: $B/backup/banco-$DIA.dump ($(du -h $B/backup/banco-$DIA.dump | cut -f1))"
