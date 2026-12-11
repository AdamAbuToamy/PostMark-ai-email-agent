"""Native entry point: source and data stay on the installed local disk."""
import os,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'src'))
os.environ['PYTHONUTF8']='1'
from email_agent.infrastructure.runtime_host import main
if __name__=='__main__':main()
