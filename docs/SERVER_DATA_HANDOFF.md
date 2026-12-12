# Native Windows to home-server data handoff

Do not initialize a fresh mailbox, run `server_demo.py`, or start the destination
agent before the restored data has been verified. Counts alone do not establish
identity. The portable package additionally verifies every captured database and
credential file by SHA-256; SQLite backup includes committed WAL pages.

## Keep real migration evidence private

Store live audit output, mailbox counts, review IDs and checkpoint files in
private runtime storage, outside Git. Check synthetic markers, both account
grants, saved assignments and canonical progress before concluding that a server
has real data. Synthetic tests do not establish a successful live migration.
Token file presence does not prove Google still accepts a grant.

## 1. Stop the destination (Ubuntu server, any working directory)

```bash
sudo docker compose --project-directory /srv/apps/email-agent \
  -f /srv/apps/email-agent/compose.yaml stop agent
```

Keep it stopped throughout the handoff. Leave the portal and unrelated services
alone. If using additional Compose overrides, retain those same files for all
subsequent commands; never start an alternate configuration to inspect data.

## 2. Prepare the donor package (Windows PowerShell)

Run the checked-out scripts with the installed **native Windows** interpreter.
Do not open the live NTFS SQLite database with WSL's SQLite interpreter.

```powershell
$repo = '\\wsl.localhost\Ubuntu\home\adam\email-agent'
$native = "$env:LOCALAPPDATA\Postmark\runtime"
& "$native\.venv\Scripts\python.exe" "$repo\scripts\prepare_native_server_transfer.py" `
  --root "$native" --destination-stopped
```

The command first checks storage/grants. It then renames the existing startup
receipt so the Windows host cannot relaunch processing after reboot, temporarily
suspends only its verified scheduler, and drains new work using the existing
account controls. Current model/Gmail operations can finish. It stops only the
verified owned backend and waits for other runtime jobs to finish. Original
account flags are restored before capture, preserving the server's configuration.
The scheduler resumes behind the startup fence. A failure leaves the fence in place and
retains recovery evidence. It never automatically resumes the donor. Do not
restore its startup receipt while a destination worker is running.

The six authoritative databases are captured using SnapshotRegistry, preserving
reviews, analysis evidence, deduplication state, pending actions, and cursors.
Existing environment-backed provider keys are materialized against their saved
fingerprints. Windows runtime paths, PID files, `.env`, junction definitions,
historical recovery databases and admin passwords are not installed on Ubuntu.
Historical recovery files remain protected at their original locations.

The JSON result identifies an owner-private archive under the disk-backed
maintenance directory on G:, its SHA-256, and any retention still pending. It
does not print credentials. The archive **contains secrets**; never commit it,
attach it to a PR, or put it in a public/shared directory. Copy that exact path
over SSH, using placeholders below for values from the JSON result:

```powershell
scp '<archive path from output>' adam@100.77.176.85:/srv/apps/email-agent/storage/runtime/incoming-transfer.tar.gz
```

## 3. Verify and stage on Ubuntu, without starting workers

Update scripts on the server from `codex/server-portal` first, preserving existing
configuration and data. Set private permissions and verify the checksum against
the Windows result before opening the archive:

```bash
cd /srv/apps/email-agent
chmod 600 storage/runtime/incoming-transfer.tar.gz
sha256sum storage/runtime/incoming-transfer.tar.gz
```

Back up the stopped server's existing data with the existing registry tool. The
`--entrypoint python` override prevents the container's normal worker startup:

```bash
sudo docker compose run --rm -T --no-deps --entrypoint python agent \
  scripts/server_backup.py backup --stopped
sudo docker compose run --rm -T --no-deps --entrypoint python agent \
  scripts/server_backup.py restore --stopped \
  --archive /app/.runtime/incoming-transfer.tar.gz
```

Restore **only stages a new directory** and prints `staged_restore`; it does not
overwrite production. Stop if capacity, checksums or SQLite checks fail. Preserve
the package and pending snapshots. Do not relax registry budgets to hide a failure.

Inspect that staged directory with the new read-only audit script in the same
image (rebuild the image while the service remains stopped if necessary):

```bash
sudo docker compose build agent
# Replace STAGED_PATH with the absolute /app/.runtime/.../backup path printed above.
sudo docker compose run --rm -T --no-deps --entrypoint python agent \
  scripts/server_transfer_audit.py --root STAGED_PATH
```

Compare this audit's database counts, review IDs, canonical progress and grant
presence with `audit.json` inside the staged package. The captured database
checksums verified by restore establish exact state preservation; metadata counts
are an additional readable check. Compare `code_contracts` from the package's
audit with an audit of `/app`; a mismatch needs compatibility review before
activation. Do not silently create a new review or reclassify completed work.

## Activation remains a separate verified checkpoint

Do not `up -d` yet. Staged data must be installed into the actual `storage/data`
and `storage/tokens` mounts with the stopped destination's old directories
preserved for rollback. Install the existing OAuth client in `storage/config`,
preserve the server's auth/approval/dry-run configuration, and verify UID/GID
ownership. Do not copy the donor's `.runtime` or enable its startup receipt.
The server's stale `.synthetic-demo` marker must not survive replacing demo data.

After a verified server handoff, the donor's `server-handoff.json` marker also
blocks native startup even if an older startup receipt is accidentally restored.
Rollback after the server has advanced requires a fresh consistent transfer of
the server's latest state; never resume a stale donor database.

Only after exact-state comparison, code compatibility, portable credentials and
single-worker ownership are verified should the server become the active owner.
Until then, the server cannot be claimed to have resumed processing or real Gmail
actions. Restoring data does not authorize expanding Gmail scopes, model budgets,
lowering classification quality or turning off approval protections.
