# Private LAN entry and Windows server monitor

These additions keep the existing portal account, password hash, session database,
Tailscale Serve mapping and unpublished application ports. They do not start an
Email Agent worker. Use the existing deployments; do not run preparation/demo or
reinitialize the mail databases.

## Ubuntu server: LAN entry

Inspect `ip -4 address`, `ip route`, `ss -lntp` and existing Docker/firewall rules.
Choose the actual Ethernet interface, private address and subnet, not a VPN
interface. The following values describe the intended home deployment:

```bash
cd /srv/apps/server-portal
python3 configure_lan.py --address 192.168.10.97 --network 192.168.10.0/24
```

Add exact aliases to the existing `.env`, preserving every existing setting:

```dotenv
PORTAL_ADDITIONAL_ORIGINS=http://192.168.10.97,http://adamserver.tail744b0c.ts.net
PORTAL_LAN_ADDRESS=192.168.10.97
```

Keep the primary `PORTAL_ORIGIN=http://adamserver`. All aliases must use its
scheme. Host-only sessions remain HttpOnly/SameSite Strict; application mutations
require an approved Origin matching the actual Host. A different hostname needs
its own browser session; applications under that hostname share the portal login.

Prepare the root-owned firewall service without changing the router:

```bash
umask 077
cat > storage/lan-firewall.env <<'EOF'
PORTAL_LAN_ADDRESS=192.168.10.97
PORTAL_LAN_NETWORK=192.168.10.0/24
PORTAL_LAN_INTERFACE=eno1
EOF
sudo bash install-lan-firewall.sh
systemctl is-active server-portal-lan-firewall.service
```

The script verifies the interface/address/subnet before changing rules. It adds
only an owned chain reached for the original destination LAN-IP:80 in
DOCKER-USER. Other traffic, Tailscale and backend ports are unchanged. It adds a
matching narrow UFW rule if UFW is active. A missing DOCKER-USER chain, conflicting
owned chain or changed interface fails closed; inspect the firewall backend rather
than disabling the firewall. The systemd service is enabled with Docker at boot.
[Docker documents why UFW alone cannot restrict published container ports](https://docs.docker.com/engine/network/packet-filtering-firewalls/).

After the firewall succeeds, set the existing `.env`:

```dotenv
COMPOSE_FILE=compose.yaml:compose.monitor.yaml:compose.lan.yaml
```

Then run:

```bash
docker compose config --quiet
docker compose build portal
docker compose up -d --no-deps --wait portal lan-gateway
docker compose exec -T gateway nginx -t
docker compose exec -T gateway nginx -s reload
docker compose ps
```

This updates only portal services. Email Agent and its live analysis stay in
their separate Compose project. The LAN entry binds the exact LAN IPv4 address
on port 80 and independently restricts client addresses in Nginx. The existing
loopback 9080 entry and Tailscale Serve remain intact. No Funnel, WAN forwarding
or application port publication is needed.

## Router name and DHCP reservation

Do not rely on a computer's hosts file or assume the short name resolves. From
Windows, query the actual LAN DNS server:

```powershell
Resolve-DnsName adamserver -Server 192.168.10.1 -DnsOnly -Type A
```

The current router was identified via its own UPnP description as **Cudy WR1500
V1.0**. Its DNS already returned the server LAN IP during inspection. Reserve the
server's Ethernet MAC to its current IP in the router so DHCP cannot move it.
Do not change the LAN subnet or reboot the router as part of this change.

For this firmware family, [Cudy's guide](https://docs.cudy.com/user_guide/wireless_router/advanced_settings_network/#dhcp-server)
directs DHCP address reservations to **IP/MAC Binding**. Open the router's existing
management page, select the server in DHCP leases, and create that binding with
host name `adamserver` and its current Ethernet MAC/IP. Menu wording varies by
firmware. If a hostname/DNS alias field is available, retain `adamserver`. Query
the router DNS again afterwards; do not create a wildcard DNS record.

## Windows: reuse the existing Tray as a monitor

Run from a local checkout in PowerShell. If Windows treats a UNC checkout as an
unsigned remote script, copy these reviewed scripts to a local folder first;
there is no need to disable execution policy.

```powershell
& .\desktop\windows\Install-ServerMonitor.ps1 -NoStart
& G:\Postmark\server-monitor\Connect-ServerMonitor.ps1
& G:\Postmark\server-monitor\EmailAgentTray.ps1 -ServerMonitor
```

The installer prefers `G:\Postmark\server-monitor` when G's Postmark folder
exists; otherwise it uses `%LOCALAPPDATA%\Postmark\ServerMonitor`. Pass
`-Destination` explicitly if needed. Provisioning uses authorized SSH once and
may request the existing SSH password in the terminal. It is not the portal
password. The random monitor credential is captured directly into Windows
Credential Manager for this user/computer; only its SHA-256 hash is stored on
the server. Issuing a new token revokes the previous monitor token.

The Tray then uses only HTTP over Tailscale, without SSH, WSL or a local agent.
Its normal Open App action uses the existing short-name portal login. Its current
user Run entry starts only `EmailAgentTray.ps1 -ServerMonitor` at Windows logon.
Exit a previous legacy Tray instance before switching modes. The installer does
not install or start the native runtime, local inference or a synchronization job.

`GET /monitor/status` alone accepts the monitor bearer token. It cannot log in to
the portal, authorize other APIs, or mutate mail. The response contains process
health and bounded current model leases, never message bodies, subjects or
history. A read-only mount allows the portal to read that metadata without heavy
Activity queries. A database publication lock or failed health query is reported
as unavailable, never as proof that the worker stopped. Expired/pre-restart leases
are excluded. Old model activity is hidden after failed/stale refreshes; the last
successful refresh time remains explicitly labelled.

```powershell
& G:\Postmark\server-monitor\EmailAgentTray.ps1 -ValidateMonitor
& G:\Postmark\server-monitor\EmailAgentTray.ps1 -ValidateMonitorLive
```

The live check verifies the real server, forces a connection failure only inside
the test client's proxy handler, and reconnects to the actual server. It does not
toggle the machine's network/VPN or restart analysis. For a physical phone test,
disable Tailscale on the phone while on home Wi-Fi and open the LAN IP and short
name. Verify login, the application, API access before/after logout, then turn
Tailscale back on and repeat using the short name. Record this separately from
localhost, forced-Host or HTTP-only diagnostics. Do not claim a reboot test unless
the host was actually rebooted; inspect both service enablement and post-boot
containers, persistent counts and credentials when that test is authorized.
