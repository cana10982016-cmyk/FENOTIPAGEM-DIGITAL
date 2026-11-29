#!/bin/bash
# Liga a atualização automática (uma vez só; o instalar.sh já chama este script em servidores novos).
set -euo pipefail
D=/opt/fenotipagem/app/deploy/servidor
chmod +x $D/*.sh
cat > /etc/systemd/system/fenotipagem-atualizar.service <<EOS
[Unit]
Description=Fenotipagem: atualiza pelo GitHub quando o sistema estiver livre
After=docker.service network-online.target
[Service]
Type=oneshot
ExecStart=$D/auto-atualizar.sh
EOS
cat > /etc/systemd/system/fenotipagem-atualizar.timer <<EOS
[Unit]
Description=Fenotipagem: confere versão nova a cada 5 minutos
[Timer]
OnBootSec=3min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOS
# o atualizar.sh manual passa a usar os scripts do repositório
cat > /opt/fenotipagem/atualizar.sh <<EOS
#!/bin/bash
set -e
cd /opt/fenotipagem/app && git pull --ff-only origin main && exec $D/subir.sh
EOS
chmod +x /opt/fenotipagem/atualizar.sh
systemctl daemon-reload
systemctl enable --now fenotipagem-atualizar.timer
echo "atualização automática ligada (veja com: journalctl -u fenotipagem-atualizar)"
