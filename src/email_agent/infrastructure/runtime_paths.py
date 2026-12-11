"""Deployment paths shared by composition roots; independent of the working directory."""
import os
from pathlib import Path


def project_root():
    value=os.environ.get('EMAIL_AGENT_PROJECT_ROOT')
    path=Path(value) if value else Path(__file__).resolve().parents[3]
    if os.name=='nt' and path.drive.startswith('\\'):
        raise ValueError('Windows runtime needs a local data directory; never open a live WSL SQLite database through a network share')
    return path.resolve()
