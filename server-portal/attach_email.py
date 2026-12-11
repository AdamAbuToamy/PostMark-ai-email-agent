"""Verified, fail-closed cutover. Keep backend authentication; never copy mail databases."""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
from urllib.parse import urlsplit
from check import check


def run(args, *, cwd, capture=True):
    return subprocess.run(args, cwd=cwd, check=True, text=True,
        stdout=subprocess.PIPE if capture else None).stdout


def settings(path):
    result = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.partition('=')
        if separator and not key.startswith('#'):
            value = value.strip()
            if value.startswith('"'):
                value = json.loads(value)
            else:
                value = value.strip("'")
            result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--email-project', type=Path, default=Path('/srv/apps/email-agent'))
    parser.add_argument('--skip-serve', action='store_true', help='Isolated integration tests only; never proves MagicDNS')
    args = parser.parse_args()
    portal = Path(__file__).resolve().parent
    email = args.email_project.resolve()
    config = settings(portal/'.env')
    origin = config['PORTAL_ORIGIN']
    if origin != 'http://adamserver' and not args.skip_serve:
        raise ValueError('Review deployment for a different public origin before changing Serve')
    pc = ['sudo','env','COMPOSE_BAKE=false','docker','compose']
    ec = pc+['-f','compose.yaml','-f','compose.portal.yaml']
    override = email/'compose.override.yaml'
    expected_override = (email/'compose.portal.yaml').read_text()
    if override.exists() and override.read_text() != expected_override:
        raise ValueError('Existing compose.override.yaml belongs to another configuration; preserved unchanged')
    binding = run(pc+['port','gateway','8080'],cwd=portal).strip()
    if not binding.startswith('127.0.0.1:'):
        raise ValueError('Portal must be published on loopback only')
    def validate_serve():
        current_serve = json.loads(run(['sudo','tailscale','serve','status','--json'],cwd=portal)) or {}
        for name, web in current_serve.get('Web',{}).items():
            if name.endswith(':80'):
                handlers = web.get('Handlers',{})
                if set(handlers) != {'/'} or handlers['/'].get('Proxy') != 'http://'+binding:
                    raise ValueError('Port 80 serves another application; preserved unchanged')
        return current_serve
    if not args.skip_serve:
        node=json.loads(run(['tailscale','status','--json'],cwd=portal))
        short=node.get('Self',{}).get('DNSName','').rstrip('.').split('.')[0]
        if node.get('BackendState') != 'Running' or short != urlsplit(origin).hostname:
            raise ValueError('The running Tailscale node must own the configured short name; no app changes made')
        validate_serve()
    password = getpass.getpass('Existing central portal password (not SSH): ')
    print(check(origin, password, 'http://'+binding, require_app=False))
    # Resolve and validate the deployment before modifying credentials or ports.
    deployment = json.loads(run(ec+['config','--format','json'],cwd=email))
    service = deployment['services']['agent']
    if service.get('ports') or service['build']['args'].get('EMAIL_AGENT_WEB_BASE') != '/apps/email-agent/':
        raise ValueError('Portal override must remove published app ports and configure the UI prefix')
    current = run(['sudo','docker','compose','ps','-q','agent'],cwd=email).strip()
    if not current:
        raise ValueError('Existing Email Agent must be running before cutover')
    old = json.loads(run(['sudo','docker','inspect',current],cwd=email))[0]
    old_bindings = [f"http://{entry['HostIp']}:{entry['HostPort']}"
        for entries in old['NetworkSettings'].get('Ports',{}).values() if entries for entry in entries]
    print('Actual current Email Agent bindings: '+(', '.join(old_bindings) or 'unpublished'))
    mounts = {row['Destination']:row['Source'] for row in old['Mounts']}
    for target, relative in (('/app/data','storage/data'),('/app/tokens','storage/tokens'),('/app/.runtime','storage/runtime')):
        if Path(mounts.get(target,'/missing')).resolve() != (email/relative).resolve():
            raise ValueError('Unexpected existing data binding; no credentials or data were changed')
    # Build first. A failed build leaves the running service and credential intact.
    run(ec+['build'],cwd=email,capture=False)
    # Persist the protected configuration for ordinary future `docker compose`
    # invocations as well as daemon restarts. Never overwrite another override.
    override.write_text(expected_override)
    backend = email/'storage/config/admin-password'
    if backend.is_symlink():
        raise ValueError('Backend credential must not be a symlink')
    os.umask(0o077)
    with tempfile.NamedTemporaryFile(mode='w',dir=backend.parent,delete=False) as output:
        temporary = Path(output.name)
        output.write(secrets.token_urlsafe(48)+'\n');output.flush();os.fsync(output.fileno())
    temporary.chmod(0o600);os.replace(temporary,backend)
    # User passwords now exist only as the central Argon2 hash. This random
    # machine secret is never sent to browsers and keeps the app fail-closed.
    run(ec+['up','-d','--force-recreate','--wait','--wait-timeout','240','agent'],cwd=email,capture=False)
    run(pc+['up','-d','--force-recreate','--wait','--wait-timeout','180','portal'],cwd=portal,capture=False)
    run(pc+['up','-d','--no-deps','--force-recreate','--wait','--wait-timeout','180','gateway'],cwd=portal,capture=False)
    after_id = run(ec+['ps','-q','agent'],cwd=email).strip()
    after = json.loads(run(['sudo','docker','inspect',after_id],cwd=email))[0]
    retained = {row['Destination']:row['Source'] for row in after['Mounts']}
    if any(retained.get(path) != mounts.get(path) for path in ('/app/data','/app/tokens','/app/.runtime')):
        raise RuntimeError('Data mount verification failed; no source data was deleted')
    if any(after['NetworkSettings'].get('Ports',{}).values()):
        raise RuntimeError('Application still has a published port; keep Serve unchanged')
    print(check(origin,password,'http://'+binding))
    registry = portal/'storage/apps.json'
    registry.write_text(json.dumps([{'id':'email-agent'}])+'\n');registry.chmod(0o600)
    print('Email Agent attached, existing data bindings preserved, direct published ports removed.')
    if args.skip_serve:
        print('Serve and actual short-name access were NOT tested.');return
    # Preserve unrelated listeners; never reset the tailnet configuration.
    serve = validate_serve()
    run(['sudo','tailscale','serve','--bg','--http=80','http://'+binding],cwd=portal,capture=False)
    # Retire only an old standalone Email Agent HTTPS root if positively identified.
    for name, web in serve.get('Web',{}).items():
        handlers=web.get('Handlers',{})
        if name.endswith(':443') and set(handlers)=={'/'} and handlers['/'].get('Proxy') in old_bindings:
            run(['sudo','tailscale','serve','--https=443','off'],cwd=portal,capture=False)
    run(['sudo','systemctl','enable','docker','tailscaled'],cwd=portal,capture=False)
    run(['sudo','tailscale','serve','status'],cwd=portal,capture=False)
    print('Serve configured persistently. Verify http://adamserver from each Tailscale client; this preflight does not prove client MagicDNS.')


if __name__ == '__main__':
    main()
