"""Container PID 1 supervisor: one API owner and one bounded read-only sync lane."""
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from email_agent.infrastructure.runtime_paths import project_root
from email_agent.infrastructure.server_safety import dry_run


def main():
    os.environ['EMAIL_AGENT_DEPLOYMENT'] = 'server'
    root = project_root()
    password = Path(os.environ['EMAIL_AGENT_ADMIN_PASSWORD_FILE']).read_text(encoding='utf-8').strip()
    if len(password) < 24:
        raise ValueError('Generate the owner password before starting the server')
    os.umask(0o077)
    for name in ('data', 'tokens', '.runtime'):
        (root / name).mkdir(mode=0o700, exist_ok=True)
    stopping = False
    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    api = sync = None
    next_sync = next_api = 0
    failures = 0
    unhealthy_since = None
    try:
        while not stopping:
            now = time.monotonic()
            if api is None or api.poll() is not None:
                if api is not None:
                    failures += 1
                    print('API exited; restarting with persisted checkpoints', flush=True)
                    next_api = now + min(60, 2 ** min(failures, 6))
                    api = None
                if now >= next_api:
                    api = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'email_agent.api.app:app',
                        '--host', '0.0.0.0', '--port', '8000', '--workers', '1', '--no-proxy-headers', '--no-access-log'])
            ready = False
            if api is not None:
                try:
                    with urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2) as response:
                        ready = response.status == 200
                except OSError:
                    pass
            if ready:
                unhealthy_since = None
                failures = 0
            elif api is not None and api.poll() is None:
                unhealthy_since = unhealthy_since or now
                if now - unhealthy_since >= 180:
                    from email_agent.infrastructure.runtime_host import stop_idle
                    if stop_idle(api, root):
                        print('Unresponsive API recovered at safe idle boundary', flush=True)
                        api = None
                        unhealthy_since = None
                        next_api = now + 2
            if sync is not None and sync.poll() is not None:
                print('Read cycle finished; checkpoints retained', flush=True)
                sync = None
                next_sync = now + 30
            if ready and sync is None and now >= next_sync and not dry_run():
                sync = subprocess.Popen([sys.executable, '-m', 'email_agent.workers.continuous_mail'])
            time.sleep(1)
    finally:
        # Let the bounded reader finish before stopping its API. Never start a
        # second sync owner. Interrupted Gmail writes reconcile before replay.
        if sync is not None:
            sync.wait()
        if api is not None and api.poll() is None:
            api.terminate()
            api.wait()


if __name__ == '__main__':
    main()
