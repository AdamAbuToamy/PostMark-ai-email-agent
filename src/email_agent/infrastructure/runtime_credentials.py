"""Preserve EnvironmentFile provider credentials during a fenced local deployment."""
from pathlib import Path
from contextlib import closing
import hashlib,os,sqlite3
from dotenv import dotenv_values
from email_agent.infrastructure.database.hybrid_store import LocalSecretStore

PROVIDER_ENV={'gemini':'GEMINI_API_KEY','groq':'GROQ_API_KEY','mistral':'MISTRAL_API_KEY','zai':'ZAI_API_KEY'}

def materialize_provider_environment(source,target):
    source,target=Path(source).resolve(),Path(target).resolve()
    if os.name=='nt' and source.drive.startswith('\\'):raise ValueError('Never open a WSL database through Windows SQLite')
    env=source/'.env'
    if not env.is_file():return []
    values=dotenv_values(env,interpolate=False,encoding='utf-8-sig');store=LocalSecretStore(target/'data/hybrid-secrets');copied=[]
    with closing(sqlite3.connect((source/'data/email_agent.db').as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        for provider,name in PROVIDER_ENV.items():
            value=values.get(name)
            if not value or (store.path/provider).exists():continue
            row=db.execute('SELECT digest FROM hybrid_credential_fingerprints WHERE provider=?',(provider,)).fetchone()
            if not row or row[0]!=hashlib.sha256(value.encode()).hexdigest():raise ValueError('Environment credential does not match saved provider evidence: '+provider)
            store.put(provider,value);copied.append(provider)
    return copied
