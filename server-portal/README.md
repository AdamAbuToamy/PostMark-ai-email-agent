# Private server portal: http://adamserver

For the optional private LAN entry and existing Windows Tray in server-only mode,
see [LAN_AND_MONITOR.md](LAN_AND_MONITOR.md). This preserves the deployed owner
account and data; it does not repeat the initial cutover below.

This supersedes the standalone Email Agent root/SSH-tunnel rollout. No purchased
domain is needed. The short name uses Tailscale MagicDNS; every visiting phone
or computer must be signed into the permitted tailnet and accept its DNS.

The portal is a separate deployment at `/srv/apps/server-portal`. Django 5.2 LTS
provides central password hashing, server-side sessions, CSRF protection and
session revocation. Nginx authenticates every application page, asset and API
request with an internal session subrequest. Email Agent remains at
`/srv/apps/email-agent`, served under `/apps/email-agent/` with its data mounts
unchanged. Its Basic protection stays enabled with a random machine credential;
the browser neither receives nor enters that credential.

## Server commands (Ubuntu, user adam)

Do not run the previous direct Email Agent Serve commands. Keep the existing
application running during preparation. This branch contains both deployments:

```bash
cd /srv/apps/email-agent
git fetch origin
git switch codex/server-portal
git pull --ff-only

sudo install -d -o adam -g adam -m 0750 /srv/apps/server-portal
python3 server-portal/prepare.py
cd /srv/apps/server-portal
sudo env COMPOSE_BAKE=false docker compose build
sudo docker compose run --rm portal python manage.py migrate --noinput
sudo docker compose run --rm portal python manage.py owner_password
sudo docker compose up -d --wait --wait-timeout 180
```

Choose and repeat a password of at least **12 characters** at the hidden prompt.
Only an Argon2id hash is stored in the private portal SQLite database. No password
is put in `.env`, shell history, container arguments, access logs or this chat.
The command does not change SSH credentials. There is no self-registration or
public Django admin. Login attempts are rate limited at the proxy.

Before applying the cutover, obtain the live application port and Serve state:

```bash
cd /srv/apps/email-agent
sudo docker compose port agent 8000
sudo tailscale serve status
```

The `18000` SSH-forwarding port on a client is not the server application port.
The cutover script verifies the actual container bindings, tests central login
and logout first, validates and builds the prefix-aware image, and only then
recreates the app with the same data/token/runtime mounts. It refuses unknown
Compose overrides. It keeps application authentication, replaces the legacy
human/backend credential with a random machine key, removes all published app
ports, and installs a default `compose.override.yaml` so ordinary future Compose
commands retain that isolation. No mailbox, provider consent or model quality
policy is changed. The existing bounded shutdown/recovery still applies.

```bash
cd /srv/apps/server-portal
python3 attach_email.py
```

Enter the central portal password privately to let the script verify login.
The script verifies protected app pages, both account APIs, Origin checks,
logout and rejected replay before registering the Email Agent card. It then
points **HTTP Tailscale Serve port 80 at the actual loopback portal port**.
Unrelated Serve listeners are preserved; an unexpected port-80 mapping aborts.
Only a positively identified old standalone Email Agent HTTPS root is retired.
`--bg` and enabling Docker/tailscaled at boot provide restart persistence; no
computer reboot or unrelated session termination is performed.

Do not announce successful remote deployment based on these preparation tests.
Verify the real name and browser access from a Tailscale client below.

## Windows client commands (PowerShell, not inside SSH)

If this checkout is already available on Windows, run its `verify_windows.ps1`.
Otherwise download this branch to a new directory:

```powershell
git clone --single-branch --branch codex/server-portal https://github.com/AdamAbuToamy/PostMark-ai-email-agent.git "$HOME\server-portal-client"
& "$HOME\server-portal-client\server-portal\verify_windows.ps1" -ExpectedTailscaleIP SERVER_TAILSCALE_IP
Start-Process 'http://adamserver'
```

The script verifies that `adamserver` resolves to the expected Tailscale IP
before requesting a password. It tests the real short-name connection, central
login, protected UI/API, Email Agent without a second challenge, same/cross-Origin
requests, logout and rejected session replay. It does not send/read message
bodies, call models or change any mailbox. It logs out its test session. Browser
login on the same URL is independent and normal. For an IP change, pass the
server's verified `--ExpectedTailscaleIP` using PowerShell's `-ExpectedTailscaleIP`.

On the phone, enable Tailscale and open **http://adamserver** (include `http://`
so it is not interpreted as a search). Sign in as `adam`. No SSH tunnel is needed.
If the short name fails, check the client's Tailscale DNS/MagicDNS setting and
tailnet policy; opening localhost or using a forced Host header does not prove
short-name operation. Record the actual Windows/phone results separately.

## Password, updates and persistence

```bash
cd /srv/apps/server-portal
sudo docker compose run --rm portal python manage.py owner_password
# Password changes revoke previous sessions immediately; no app restart needed.

sudo docker compose ps
sudo docker compose logs --tail 60
sudo tailscale serve status
systemctl is-enabled docker tailscaled
```

Keep `/srv/apps/server-portal/storage` (password hashes, sessions, stable Django
secret, registered apps) and the existing Email Agent storage. Do not delete
volumes or restore a running SQLite main file without its WAL. To back up the
portal, stop its two containers and archive its private storage consistently;
use Email Agent's registered backup tool separately for mail. Backups contain
session material and must remain private. No backup is sent through Git.

For code updates, pull the branch in Email Agent, rerun `server-portal/prepare.py`
to refresh public portal files without replacing storage/.env, build/recreate
the portal, and use ordinary Compose in the email directory (the installed
default override preserves its prefix and unpublished ports). `attach_email.py`
is a deliberate cutover/revalidation command, not a background scheduler.

The Compose services use `restart: unless-stopped`. Explicit `stop`/`down` stays
stopped until an operator runs `up -d`. A physical host reboot was not tested
unless the delivery record explicitly says so. After a planned reboot, rerun
the client check and verify existing account/category data in the UI.

## Boundaries and rollback

HTTP on a short hostname cannot use a browser `Secure` cookie or native HTTPS
PWA installation. The HTTP profile uses an opaque host-only, HttpOnly,
SameSite=Strict session, CSRF-protected login/logout and exact Origin checks for
app writes. Tailscale encrypts device-to-device traffic. Only the portal's
loopback entry is published by Docker and Serve is tailnet-only; this setup does
not expose cleartext HTTP to arbitrary LAN/public interfaces or enable Funnel.
Already downloaded content cannot be retracted from a browser's memory; logout
revokes subsequent server/API access, including replay of old cookies.

Do not disable the backend password check or add trusted-user headers as an
authentication shortcut. Nginx strips client Authorization/Cookie headers before
injecting the machine credential obtained only after central session validation.
If the auth service fails, application requests fail closed. Local OS/root/Docker
administrators can control these services and are outside the remote-user boundary.

An interruption during cutover can cause temporary unavailability but must not
publish an unprotected app. Rerun the validated cutover after correcting its
reported error. To restore standalone operation deliberately, first disable the
identified portal HTTP Serve listener, stop the email container, preserve its
storage, remove only the installer-owned `compose.override.yaml`, generate a new
private standalone credential, and rebuild with the root UI base. Do not expose
it through Serve until its independent authentication has been tested again.

Other projects are not represented by dummy cards. Add each only after its
deployment, protected route, health/auth probe, path compatibility and logout
tests are implemented and verified. Never mount the Docker socket into the portal
to auto-discover or control applications.

References: [Django auth/sessions](https://docs.djangoproject.com/en/5.2/topics/auth/default/),
[Nginx auth_request](https://nginx.org/en/docs/http/ngx_http_auth_request_module.html),
[Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve),
[MagicDNS](https://tailscale.com/docs/features/magicdns).
