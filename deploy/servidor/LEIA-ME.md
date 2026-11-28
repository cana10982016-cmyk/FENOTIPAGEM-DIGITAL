# Servidor próprio (Hetzner)

Sistema completo online: envio de ortomosaicos, processamento, mapa e relatório, com HTTPS.

- Servidor Ubuntu 24.04; o `instalar.sh` instala Docker, baixa este repositório e sobe o sistema + Caddy (HTTPS automático).
- Configuração em `/opt/fenotipagem/.env` (mesmas variáveis do `.env` do PC; `DATA_DIR`, `FRONTEND_DIR` e `PERMITIR_ENVIO` são definidos aqui).
- Arquivos (ortomosaicos, prévias) em `/opt/fenotipagem/dados` (pastas `voos`, `previas`, `fotos`). Ao copiar a pasta `dados` do PC para lá, o sistema acerta sozinho os caminhos gravados no banco.
- Endereço: `https://<ip-com-traços>.sslip.io`, ou um domínio próprio com `DOMINIO=meu.dominio` em `deploy/servidor/.env` (o DNS precisa apontar para o IP).
- Atualizar: `/opt/fenotipagem/atualizar.sh`
- Backup: o próprio sistema copia o banco todo dia às 3h para `/opt/fenotipagem/dados/backup` (últimas 30, `COPIA_DIARIA=true`). Os arquivos e essas cópias ficam protegidos pelos backups automáticos da Hetzner. `backup.sh` faz um pg_dump avulso, se precisar.
