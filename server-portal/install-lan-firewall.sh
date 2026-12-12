#!/usr/bin/env bash
set -euo pipefail
test "$(id -u)" = 0 || { echo 'Run with sudo on the server'; exit 1; }
base=$(cd -- "$(dirname -- "$0")" && pwd)
test -f "$base/storage/lan-firewall.env"
install -d -m 0755 /usr/local/lib/server-portal
install -m 0755 "$base/lan-firewall.sh" /usr/local/lib/server-portal/lan-firewall.sh
install -m 0600 "$base/storage/lan-firewall.env" /etc/server-portal-lan.env
cat > /etc/systemd/system/server-portal-lan-firewall.service <<'EOF'
[Unit]
Description=Private server portal LAN entry firewall
After=docker.service network-online.target
Requires=docker.service
Wants=network-online.target
PartOf=docker.service
[Service]
Type=oneshot
EnvironmentFile=/etc/server-portal-lan.env
ExecStart=/usr/local/lib/server-portal/lan-firewall.sh
RemainAfterExit=yes
[Install]
WantedBy=docker.service
EOF
systemctl daemon-reload
systemctl enable --now server-portal-lan-firewall.service
systemctl --no-pager is-active server-portal-lan-firewall.service
