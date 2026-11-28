#!/bin/bash
# Instala o sistema num servidor Ubuntu novo (roda como root, pelo cloud-init da Hetzner).
# Antes, /opt/fenotipagem/.env precisa existir (banco, chaves, admin).
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive
B=/opt/fenotipagem
mkdir -p $B/dados
# memória extra em disco: o processamento de ortomosaicos grandes passa dos 4 GB às vezes
if [ ! -f /swapfile ]; then fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab; fi
apt-get update
apt-get install -y docker.io docker-compose-v2 git ufw
systemctl enable --now docker
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
[ -d $B/app ] || git clone https://github.com/cana10982016-cmyk/FENOTIPAGEM-DIGITAL.git $B/app
IP=$(curl -fsS http://169.254.169.254/hetzner/v1/metadata/public-ipv4 || hostname -I | awk '{print $1}')
DOMINIO=${DOMINIO:-$(echo "$IP" | tr . -).sslip.io}
echo "DOMINIO=$DOMINIO" > $B/app/deploy/servidor/.env
grep -q '^LINK_BASE=' $B/.env && sed -i "s|^LINK_BASE=.*|LINK_BASE=https://$DOMINIO|" $B/.env || echo "LINK_BASE=https://$DOMINIO" >> $B/.env
chmod 600 $B/.env
cat > $B/atualizar.sh <<'EOS'
#!/bin/bash
# Atualiza para a última versão do GitHub e reinicia
set -e
cd /opt/fenotipagem/app && git pull --ff-only && cd deploy/servidor && docker compose up -d --build
EOS
chmod +x $B/atualizar.sh
# cópia diária do banco às 3h (horário do servidor)
echo "0 3 * * * root $B/app/deploy/servidor/backup.sh >> /var/log/fenotipagem-backup.log 2>&1" > /etc/cron.d/fenotipagem-backup
cd $B/app/deploy/servidor && docker compose up -d --build
echo "PRONTO https://$DOMINIO"
