# Servidor próprio (Hetzner)

Sistema completo online: envio de ortomosaicos, processamento, mapa e relatório, com HTTPS.

- Servidor Ubuntu 24.04; o `instalar.sh` instala Docker, baixa este repositório e sobe o sistema + Caddy (HTTPS automático).
- Configuração em `/opt/fenotipagem/.env` (mesmas variáveis do `.env` do PC; `DATA_DIR`, `FRONTEND_DIR` e `PERMITIR_ENVIO` são definidos aqui).
- Arquivos (ortomosaicos, prévias) em `/opt/fenotipagem/dados` (pastas `voos`, `previas`, `fotos`). Ao copiar a pasta `dados` do PC para lá, o sistema acerta sozinho os caminhos gravados no banco.
- Endereços: um por linha em `deploy/servidor/dominios.txt` (o primeiro vira o endereço dos links do cliente). Todos recebem HTTPS automático; basta publicar a mudança no GitHub que o servidor aplica sozinho. O DNS de cada nome precisa apontar para o IP do servidor.
- Atualização automática: a cada 5 minutos o servidor confere o GitHub (branch `main`). Se houver versão nova e ninguém estiver enviando arquivos nem montando ou processando voos (`ocupado` em `/api/saude`), ele atualiza sozinho. Não precisa do PC. Ligado por `ativar-auto.sh` (o `instalar.sh` já liga). Histórico: `journalctl -u fenotipagem-atualizar`. Versão no ar: campo `versao` em `/api/saude`.
- Atualizar na hora (pelo terminal do servidor): `/opt/fenotipagem/atualizar.sh`
- Backup: o próprio sistema copia o banco todo dia às 3h para `/opt/fenotipagem/dados/backup` (últimas 30, `COPIA_DIARIA=true`). Os arquivos e essas cópias ficam protegidos pelos backups automáticos da Hetzner. `backup.sh` faz um pg_dump avulso, se precisar.
