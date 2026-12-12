#!/usr/bin/env bash
set -euo pipefail
test "$(id -u)" = 0 || { echo 'Run as root'; exit 1; }
: "${PORTAL_LAN_ADDRESS:?}" "${PORTAL_LAN_NETWORK:?}" "${PORTAL_LAN_INTERFACE:?}"
python3 - "$PORTAL_LAN_ADDRESS" "$PORTAL_LAN_NETWORK" "$PORTAL_LAN_INTERFACE" <<'PY'
import ipaddress,json,subprocess,sys,re
a,n,i=sys.argv[1:];a=ipaddress.IPv4Address(a);n=ipaddress.IPv4Network(n,strict=True)
assert a.is_private and a in n and n.prefixlen>=24 and re.fullmatch(r'[a-zA-Z0-9_.-]{1,15}',i)
rows=json.loads(subprocess.check_output(['ip','-j','address','show','dev',i]))
assert any(r.get('local')==str(a) and r.get('prefixlen')==n.prefixlen for d in rows for r in d['addr_info']), 'LAN address/interface/subnet changed; refusing broad firewall rule'
PY
iptables -w 5 -nL DOCKER-USER >/dev/null
chain=PORTAL_LAN
if iptables -w 5 -nL "$chain" >/dev/null 2>&1; then
  # Refuse an unrelated same-name chain; never flush shared firewall chains.
  test "$(iptables -w 5 -S "$chain" | wc -l)" = 3
  iptables -w 5 -C "$chain" -i "$PORTAL_LAN_INTERFACE" -s "$PORTAL_LAN_NETWORK" -m comment --comment server-portal-lan-allow -j RETURN
  iptables -w 5 -C "$chain" -m comment --comment server-portal-lan-deny -j DROP
else
  iptables -w 5 -N "$chain"
  iptables -w 5 -A "$chain" -i "$PORTAL_LAN_INTERFACE" -s "$PORTAL_LAN_NETWORK" -m comment --comment server-portal-lan-allow -j RETURN
  iptables -w 5 -A "$chain" -m comment --comment server-portal-lan-deny -j DROP
fi
rule=(-p tcp -m conntrack --ctdir ORIGINAL --ctorigdst "$PORTAL_LAN_ADDRESS" --ctorigdstport 80 -m comment --comment server-portal-lan-entry -j "$chain")
iptables -w 5 -C DOCKER-USER "${rule[@]}" 2>/dev/null || iptables -w 5 -I DOCKER-USER 1 "${rule[@]}"
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
  ufw allow in on "$PORTAL_LAN_INTERFACE" proto tcp from "$PORTAL_LAN_NETWORK" to "$PORTAL_LAN_ADDRESS" port 80 comment 'server-portal LAN only'
fi
echo 'LAN firewall verified; Tailscale and backend ports unchanged.'
