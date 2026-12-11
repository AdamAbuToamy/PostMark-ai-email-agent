"""Prepare an authenticated direct HTTPS gateway; never open ports or start services."""
import argparse
from ipaddress import ip_address
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def prepare(hostname: str, destination: Path, caddy: str, bind: str = "127.0.0.1"):
    if (len(hostname) > 253 or not re.fullmatch(
            r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", hostname)
            or hostname.endswith((".local", ".localhost", ".ts.net"))):
        raise ValueError("Provide a public DNS hostname without a scheme, port or path")
    address = ip_address(bind)
    if address.is_unspecified or address.is_multicast:
        raise ValueError("Bind to an explicit server address, not all network interfaces")
    if destination.exists():
        raise FileExistsError("Existing direct-access configuration is protected; choose a new directory")
    password = secrets.token_urlsafe(32)
    result = subprocess.run([caddy, "hash-password", "--algorithm", "bcrypt", "--bcrypt-cost", "12"],
                            input=password + "\n", text=True, capture_output=True, check=True)
    digest = result.stdout.strip()
    if not re.fullmatch(r"\$2[aby]\$12\$[./A-Za-z0-9]{53}", digest):
        raise ValueError("Caddy returned an invalid password hash")
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    destination.chmod(0o700)
    for name in ("Caddyfile", "protected.caddy"):
        shutil.copyfile(PROJECT_ROOT / "deploy" / "direct-access" / name, destination / name)
    env_values = {"POSTMARK_HOST": hostname, "POSTMARK_BIND": str(address), "POSTMARK_ADMIN_HASH": digest}
    for name, text in {
        "access.env": "".join(f"{key}='{value}'\n" for key, value in env_values.items()),
        "owner-login.txt": f"URL: https://{hostname}\nUsername: owner\nPassword: {password}\n",
    }.items():
        descriptor = os.open(destination / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(text)
    # Validation provisions configuration only; it does not listen or obtain certificates.
    subprocess.run([caddy, "validate", "--config", str(destination / "Caddyfile"), "--adapter", "caddyfile"],
                   env={**os.environ, **env_values}, check=True, capture_output=True)
    return destination / "owner-login.txt"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--caddy", default="caddy", help="Caddy 2.8+ executable")
    parser.add_argument("--bind", default="127.0.0.1", help="Explicit destination-server IP; loopback by default")
    parser.add_argument("--directory", type=Path, default=PROJECT_ROOT / ".runtime" / "direct-access")
    args = parser.parse_args()
    login = prepare(args.hostname, args.directory.resolve(), args.caddy, args.bind)
    print(f"Prepared and validated configuration. Read credentials locally from {login}")
    print("No ports, router settings, existing access or running services were changed.")


if __name__ == "__main__":
    main()
