"""Disposable two-account integration fixture, never a production installer."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
MAINTENANCE = REPO/'.runtime/maintenance'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path)
    parser.add_argument('--keep', action='store_true')
    parser.add_argument('--cleanup', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    MAINTENANCE.mkdir(parents=True, exist_ok=True)
    root = args.root.resolve() if args.root else Path(tempfile.mkdtemp(prefix='portal-compose-test-',dir=MAINTENANCE))
    if not root.is_relative_to(MAINTENANCE.resolve()) or not root.name.startswith('portal-compose-test-'):
        raise ValueError('Test path must be a new portal-compose-test-* directory under disk-backed maintenance')
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    marker = root/'.portal-test-owned'
    if args.cleanup:
        if not marker.is_file():raise ValueError('Test ownership marker missing')
    elif list(root.iterdir()):
        raise ValueError('Refusing to seed or overwrite an existing directory')
    else:
        marker.write_text('server-portal-compose-fixture\n')
    docker = os.environ.get('DOCKER_BINARY','docker')
    compose = [os.environ['COMPOSE_BINARY']] if os.environ.get('COMPOSE_BINARY') else [docker,'compose']
    email, portal = root/'email', root/'portal'

    def run(project, args, data=None, capture=False):
        directory = email if project == 'email-agent-portal-test' else portal
        return subprocess.run(compose+['-p',project]+args,cwd=directory,input=data,text=True,check=True,
            stdout=subprocess.PIPE if capture else None).stdout

    def clean():
        for project in ('email-agent-portal-test','server-portal-test'):
            directory = email if project.startswith('email-') else portal
            if (directory/'compose.yaml').exists():
                run(project,['down','--remove-orphans'])

    if args.cleanup:
        clean();return
    try:
        for folder in ('storage/data','storage/tokens','storage/runtime','storage/config'):
            (email/folder).mkdir(parents=True,mode=0o700,exist_ok=True)
        (email/'storage/config/admin-password').write_text(secrets.token_urlsafe(48)+'\n')
        (email/'storage/config/credentials.json').write_text('{}')
        (email/'.env').write_text(f'PUID={os.getuid()}\nPGID={os.getgid()}\nEMAIL_AGENT_ADMIN_USER=adam\nEMAIL_AGENT_DRY_RUN=true\n')
        (email/'compose.yaml').write_text((REPO/'compose.yaml').read_text().replace('email-agent:local','email-agent:portal-test'))
        (email/'compose.override.yaml').write_text((REPO/'compose.portal.yaml').read_text().replace('server-portal-backend','server-portal-test-backend'))
        spec=importlib.util.spec_from_file_location('portal_prepare',REPO/'server-portal/prepare.py')
        setup=importlib.util.module_from_spec(spec);spec.loader.exec_module(setup)
        setup.prepare(portal,email,'http://adamserver.portal-test:19090')
        (portal/'compose.yaml').write_text((portal/'compose.yaml').read_text()
            .replace('server-portal:local','server-portal:portal-test').replace('server-portal-backend','server-portal-test-backend'))
        (portal/'.env').write_text((portal/'.env').read_text().replace('"9080"','"19090"'))
        run('server-portal-test',['run','--rm','-T','portal','python','manage.py','migrate','--noinput'])
        # Synthetic fixture only. Never invoke this command with real mail/user credentials.
        run('server-portal-test',['run','--rm','-T','portal','python','manage.py','owner_password','--stdin'],'twelve-chars\n')
        run('server-portal-test',['up','-d','--wait','--wait-timeout','180'])
        run('email-agent-portal-test',['run','--rm','-T','agent','python','scripts/server_demo.py'])
        run('email-agent-portal-test',['up','-d','--wait','--wait-timeout','240'])
        (portal/'storage/apps.json').write_text('[{"id":"email-agent"}]')
        sys.path.insert(0,str(REPO/'server-portal'))
        from check import check
        def restart():
            run('email-agent-portal-test',['up','-d','--force-recreate','--wait','--wait-timeout','240'])
            run('server-portal-test',['up','-d','--force-recreate','--wait','--wait-timeout','180'])
        print(check('http://adamserver.portal-test:19090','twelve-chars','http://127.0.0.1:19090',restart=restart))
        identity=run('email-agent-portal-test',['ps','-q','agent'],capture=True).strip()
        inspected=json.loads(subprocess.check_output([docker,'inspect',identity]))[0]
        if any(inspected['NetworkSettings'].get('Ports',{}).values()):
            raise RuntimeError('The app must have no published ports')
        run('server-portal-test',['exec','-T','portal','python','-c',
            "from urllib.request import Request,urlopen; from urllib.error import HTTPError\n"
            "try: urlopen(Request('http://email-agent:8000/api/accounts',headers={'Host':'127.0.0.1:8000'}))\n"
            "except HTTPError as e: assert e.code==401\n"
            "else: raise AssertionError('Backend authentication bypass')"])
        (root/'receipt.json').write_text(json.dumps({'login':True,'logout_replay_denied':True,'private_backend':True,
            'message_counts_and_sessions_survived_recreation':True,'real_server_tested':False}))
        print('TEST_ROOT='+str(root))
    finally:
        if not args.keep:
            clean()


if __name__ == '__main__':main()
