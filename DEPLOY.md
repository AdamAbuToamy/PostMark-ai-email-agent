# Email Agent on Ubuntu Server 24.04 (amd64)

> For the central daily-use server portal requested later, follow
> [server-portal/README.md](server-portal/README.md) on `codex/server-portal` instead.
> Its root is the portal and Email Agent lives at `/apps/email-agent/`. Do not
> apply this standalone/root Serve rollout on top of a portal deployment.

Target: `adam`, `/srv/apps/email-agent`, Docker Engine + Compose v2. The image
builds the React/TypeScript UI with Node 24 and runs Python 3.12/FastAPI. No GPU,
Ollama, SMTP server, public port, reverse proxy or Tailscale configuration is
required. The application has one API owner and one bounded read-only sync lane.
Existing AI evidence, approval, account isolation and quality rules are retained.
Host-side setup needs Git and Python 3 (no host Node/pip installation). If missing,
install them with `sudo apt-get update` then `sudo apt-get install -y git python3`.

## 1. Install the branch and prepare private storage

Run on the server (do not run the application with sudo):

```bash
sudo install -d -o adam -g adam -m 0750 /srv/apps/email-agent
git clone --branch codex/home-server-deployment \
  https://github.com/AdamAbuToamy/PostMark-ai-email-agent.git /srv/apps/email-agent
cd /srv/apps/email-agent
python3 scripts/server_init.py
docker compose config --quiet
docker compose build --pull
```

If the destination is already a checkout, preserve its uncommitted changes first;
fetch and check out the branch rather than cloning over it. `server_init.py` does
not overwrite existing settings, passwords or Google client credentials. Review
`.env` and verify `PUID`/`PGID` match `id -u adam` / `id -g adam`. Keep dry-run true
for the first test. No real credential ships in `.env.example` or the image.
Check `ss -ltn 'sport = :8000'` before launch. If occupied, leave that service
running and choose another `EMAIL_AGENT_PORT` in `.env`; update the server-side
port in your SSH forward accordingly. The container itself always uses 8000.

Bind mounts (all survive container recreation):

| Host path | Container use |
| --- | --- |
| `storage/data` | SQLite databases, cached content, model credentials and durable queues |
| `storage/tokens` | Separate account-specific readonly/modify OAuth tokens |
| `storage/runtime` | Locks, recovery metadata and registered maintenance snapshots |
| `storage/config/credentials.json` | Read-only Google Desktop OAuth client configuration |
| `storage/config/admin-password` | Read-only owner authentication secret |

Use a local Linux filesystem such as ext4, not SMB/NFS, for SQLite/WAL and locks.
Do not run a second installation against these files. Do not copy a running
SQLite `.db` alone: committed state can still be in its WAL. The Docker build
context is allowlisted and excludes all of this storage, `.env`, Git and backups.

## 2. Test with synthetic messages first

```bash
docker compose run --rm agent python scripts/server_demo.py
docker compose up -d --wait --wait-timeout 240
docker compose exec -T agent python scripts/server_smoke.py
docker compose ps
docker compose logs --tail 100 agent
```

Expected smoke output: health OK, unauthenticated UI/API/docs rejected, both
synthetic mailboxes readable with the owner credential. Dry-run disables
background AI/read cycles and blocks Gmail API requests at the adapter boundary,
including approved mutations. It does not simulate sending a message: this
project has no outbound SMTP/reply implementation. Do not treat it as one.

From your own computer, use an SSH forward (choose LAN or Tailscale SSH address):

```bash
ssh -N -L 18000:127.0.0.1:8000 -L 61333:127.0.0.1:61333 adam@SERVER_ADDRESS
# SERVER_ADDRESS is the server's LAN IP or its authorized Tailscale IP.
```

Open `http://127.0.0.1:18000`. Username is `EMAIL_AGENT_ADMIN_USER` (default
`adam`). Read your generated password privately on the server:

```bash
cat /srv/apps/email-agent/storage/config/admin-password
```

HTTP Basic authentication protects UI, assets, docs and every mail API, not just
a header asserted by a browser. `/health` exposes only readiness. Unsafe requests
also require matching Origin and the application's existing action checks.
Forwarded identity/peer headers are ignored. Only host loopback port 8000 is
published. Keep it that way; use the SSH tunnel until private HTTPS is configured.
Never expose Basic authentication directly on an unencrypted LAN/public port.
There are no new firewall/router changes in this deployment. Rotate the owner
password by replacing its private file and recreating the container; existing
browser credentials then fail authentication.

### Optional: a permanent private HTTPS URL through Tailscale

For everyday phone/computer access, use Tailscale Serve instead of a persistent
SSH window. Both the server and visiting device must be online in your permitted
tailnet. This remains private; do not enable Funnel. First inspect existing
configuration so another service is not overwritten:

```bash
tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"])'
sudo tailscale serve status
```

If no Serve configuration exists, set `EMAIL_AGENT_PUBLIC_ORIGIN` in `.env` to
the exact HTTPS name, without the trailing DNS dot, for example
`https://SERVER.TAILNET.ts.net`. Then recreate the app and enable private HTTPS:

```bash
sudo docker compose up -d --force-recreate --wait --wait-timeout 240 agent
sudo tailscale serve --bg --https=443 http://127.0.0.1:8000
sudo tailscale serve status
```

Use the actual `EMAIL_AGENT_PORT` in the proxy target if changed. Follow the
Tailscale authorization URL if it asks to enable HTTPS/MagicDNS. If another service
already owns this Serve listener, preserve it and choose a separate HTTPS port;
include that port in `EMAIL_AGENT_PUBLIC_ORIGIN`. Do not use `serve reset`.

Open the printed HTTPS URL on your Tailscale-connected phone or computer from
any network permitted by your tailnet policy. No SSH window is needed. `--bg`
persists Serve across Tailscale/device restarts. Docker publishing remains on
loopback. The application still requires the owner credential and validates the
exact public Origin for writes; forwarded identity headers cannot log in.

To choose a memorable password phrase, run on the host as `adam` (at least 24
characters, such as several words; no special-symbol rule):

```bash
python3 scripts/server_password.py
sudo docker compose up -d --force-recreate --wait --wait-timeout 240 agent
```

The script prompts privately, preserves the previous file on invalid input and
never prints the password. Recreating the container activates the changed secret.
The browser can save the credential for the HTTPS address. Keep the SSH tunnel
only when running the one-time Google callback commands below.

Verify the real URL on the host, without exposing the password in terminal
history or output:

```bash
python3 scripts/server_https_check.py --url https://SERVER.TAILNET.ts.net
systemctl is-enabled docker tailscaled
```

The check validates the real TLS certificate, owner authentication, both account
APIs and same/cross-origin admission. It refuses redirects and unconfigured URLs
before sending credentials, and makes no Gmail or model calls. Then open the URL
on each Tailscale-connected phone/computer to verify that device's DNS/access.
If needed, `sudo systemctl enable docker tailscaled` enables startup at boot
without restarting either running service.

References: [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve),
[Serve CLI and reboot behavior](https://tailscale.com/docs/reference/tailscale-cli/serve).

## 3. Connect Gmail (personal and university)

Gmail is the supported provider. A university address must actually use Google
Workspace/Gmail; Microsoft/IMAP support is not implied. Obtain your own **Desktop
app** OAuth client JSON from Google Cloud with Gmail API enabled. Transfer it to
`storage/config/credentials.json` privately and keep mode 0600. Never commit it.

Before real operation, retire the disposable synthetic database (service stopped):

```bash
cd /srv/apps/email-agent
docker compose stop
mkdir -p storage/runtime/maintenance
mv storage/data "storage/runtime/maintenance/demo-data-$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 0700 storage/data
sed -i 's/^EMAIL_AGENT_DRY_RUN=true$/EMAIL_AGENT_DRY_RUN=false/' .env
chmod 600 .env storage/config/credentials.json
```

Keep the SSH tunnel from step 2 open. Run the following on the server, one at a
time, replacing the mailbox addresses. Open each printed Google authorization
URL in the browser on the computer holding the SSH tunnel, and approve the
expected Google account. The callback listener expires after five minutes.

```bash
docker compose run --rm -p 127.0.0.1:61333:61333 agent \
  python -m email_agent.workers.server_oauth --account personal --email YOU@gmail.com
docker compose run --rm -p 127.0.0.1:61333:61333 agent \
  python -m email_agent.workers.server_oauth --account university --email YOU@UNIVERSITY.example
```

This saves separate readonly refresh tokens and verifies mailbox identity before
replacing old credentials. It never enables cleanup or asks for write access.
For **user-approved** Trash/restore actions, separately grant `gmail.modify`:

```bash
docker compose run --rm -p 127.0.0.1:61333:61333 agent \
  python -m email_agent.workers.server_oauth --account personal --email YOU@gmail.com --modify
docker compose run --rm -p 127.0.0.1:61333:61333 agent \
  python -m email_agent.workers.server_oauth --account university --email YOU@UNIVERSITY.example --modify
docker compose up -d --wait --wait-timeout 240
```

Access tokens renew through bounded HTTPS calls and atomically replace the token
file under an account-specific lock. A transport error retains the old token and
checkpoints for retry; it is not treated as revocation. If Google revokes the
grant, the UI requests reconnection for that account; rerun its command. No app
can guarantee an irrevocable/permanent Google grant. External OAuth projects in
**Testing** can issue seven-day refresh tokens; configure the consent screen's
production/internal status appropriately and comply with Google's verification
requirements. See [Google's refresh-token lifecycle](https://developers.google.com/identity/protocols/oauth2#expiration).

Enable each account's synchronization/organization in the authenticated UI, then
configure any AI provider with its actual key, model and explicit consent/finite
limits. Empty provider keys do not authorize requests. The app does not silently
buy a paid fallback. Classification contracts/confidence rules are unchanged.

### Mail actions on this server

Server mode requires individual existing preview/confirm approvals. Background
cleanup, recovery and lifecycle mutations are suppressed even if an imported DB
contains older automatic settings. A second adapter-level boundary denies any
Gmail mutation outside the narrowly approved confirmation/approved bulk-job step
handlers. Chat/AI tools cannot acquire that context. RFC8058/browser cancellation
automation is not part of the server deployment. Permanent deletion requires its
separate Google scope and typed approval; this setup never grants that scope.

Uncertain remote results are reconciled by reading labels before replay; a
timeout is not recorded as success or blindly retried. Durable Gmail message IDs,
history cursors, account leases and approved-job records survive restarts. The
network can be down without changing classification quality or losing progress;
reauthorization and provider outages cannot be repaired by inventing credentials.

## 4. Continuous operation and diagnosis

For an existing installation, preserve its registered SQLite backup, token files
and provider configuration privately and use the staged restore procedure below;
do not seed synthetic mail over it or transfer mailbox data through Git. Keep the
server in dry-run while comparing account/message/category/audit counts. Enable
only one processing owner for a mailbox/provider budget after a deliberate
handoff. This preparation does not stop or replace your current installation.

```bash
docker compose ps
docker compose logs -f --tail 100 agent
docker compose exec -T agent python -c \
  "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health').status)"
docker compose restart agent
```

`restart: unless-stopped` restarts exited containers and resumes after the Docker
daemon starts. Ensure Docker is enabled at boot (`systemctl is-enabled docker`).
An explicit `docker compose stop`/`down` stays stopped until you run `up -d`.
Nothing processes mail while the computer has no power; it resumes from durable
checkpoints after power/network return. Health checks alone do not restart an
unhealthy container: the internal supervisor additionally recovers a stuck API
only at a verified idle model/Gmail boundary. Account errors are isolated, retries
are bounded and back off, and revoked grants remain a visible external action.

The image runs without root/capabilities, with a read-only root filesystem, 4 GB
RAM/2 CPU limit, bounded tmpfs and rotating Docker logs. Optional local LLMs are
not bundled. Never mount the Docker socket into this application.

## 5. Update with a consistent rollback point

```bash
cd /srv/apps/email-agent
git status --short
git rev-parse HEAD > storage/config/previous-commit
docker compose stop
docker compose run --rm agent python scripts/server_backup.py backup --stopped
# Record the archive path and checksum printed above, and copy it off-host.
git fetch origin
git checkout codex/home-server-deployment
git pull --ff-only
docker compose build --pull
docker compose up -d --wait --wait-timeout 240
docker compose logs --tail 100 agent
```

Do not use `git reset --hard`, `docker compose down -v`, or copy host `.env` over
an existing deployment during an update. If the new version fails, keep the app
stopped, check out `$(cat storage/config/previous-commit)`, rebuild, and restore
the compatible pre-update data as below if a schema migration ran. A code rollback
alone is not a database downgrade.

## 6. Backup and verify a restore

Stop the app first for a consistent snapshot across all databases and tokens:

```bash
docker compose stop
docker compose run --rm agent python scripts/server_backup.py backup --stopped
docker compose up -d --wait --wait-timeout 240
```

The backup uses **SnapshotRegistry.capture + SQLite backup APIs**, verifies each
DB and packaged file, finalizes only after the archive verifies, and compresses
registered completed snapshots. Failed/incomplete captures stay protected. The
archive stays valid if optional raw-snapshot compression cannot prove that there
are no open references; `retention_pending` reports preserved raw captures.
The printed `.tar.gz` contains mailbox data, AI keys, tokens and Google client JSON;
keep it private/encrypted off-host. Separately back up `.env` and
`storage/config/admin-password` securely. Never attach these to an issue/PR.
Default snapshot capacity limits still apply; if a backup exceeds them, stop and
configure documented `EMAIL_AGENT_SNAPSHOT_*` limits with adequate free space,
rather than disabling capacity checks or deleting unknown recovery data.

Restore stages into a **new maintenance directory**, never over live data:

```bash
docker compose stop
docker compose run --rm agent python scripts/server_backup.py restore --stopped \
  --archive /app/.runtime/maintenance/server-backups/REPLACE_WITH_ARCHIVE.tar.gz
# Use the exact staged_restore path printed by the command. Example mapping:
# /app/.runtime/maintenance/server-restores/ID/backup
# -> storage/runtime/maintenance/server-restores/ID/backup on the host.
```

After checksum/SQLite verification, select the printed directory and preserve the
current data before swapping (replace `ID` literally with the printed value):

```bash
restore="storage/runtime/maintenance/server-restores/ID/backup"
test -f "$restore/manifest.json" && test -d "$restore/data"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
mv storage/data "storage/runtime/maintenance/pre-restore-data-$stamp"
mv storage/tokens "storage/runtime/maintenance/pre-restore-tokens-$stamp"
mv "$restore/data" storage/data
mv "$restore/tokens" storage/tokens
cp "$restore/config/credentials.json" storage/config/credentials.json
chmod 600 storage/config/credentials.json
docker compose up -d --wait --wait-timeout 240
```

For off-host archives, compare SHA256 with the original receipt kept separately,
then copy them into `storage/runtime/maintenance/server-backups/`
first. Preserve old files until actual account/data/queue verification succeeds.
Do not run synthetic seeding on restored real mail.

## Verification limits

Synthetic tests can establish build/start, authentication, persistent storage,
blocked unapproved/dry-run writes, queue/approval behavior and backup/restore.
They cannot prove a real Google grant, actual Gmail delivery or remote server
reboot behavior without access to that server/account. The deployment handoff
states separately which checks actually ran. No existing home-server service is
modified by merely building or preparing these files.
