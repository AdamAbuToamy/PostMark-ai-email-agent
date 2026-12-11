"""Native equivalents of the existing bounded organizer and hourly sync timers."""
import json,os,subprocess,sys,time
from pathlib import Path
from email_agent.infrastructure.private_files import make_private

PLANS={'organizer':('email_agent.workers.continuous_mail',[],30),'sync':('email_agent.workers.inbox_worker',['--once'],3600)}


class PeriodicWorkers:
    def __init__(self,root,names,output):
        if not set(names)<=set(PLANS):raise ValueError('Unknown background worker')
        self.root,self.names,self.output=Path(root),tuple(names),output
        self.path=self.root/'.runtime/jobs.json';self.active={}
        try:self.state=json.loads(self.path.read_text(encoding='utf-8'))
        except (FileNotFoundError,ValueError):self.state={}
    def save(self):
        temp=self.path.with_suffix('.new');temp.write_text(json.dumps(self.state),encoding='utf-8');make_private(temp);os.replace(temp,self.path)
    def tick(self,now,ready):
        changed=False
        for name in self.names:
            module,args,interval=PLANS[name];state=self.state.setdefault(name,dict(due=0,failures=0))
            child=self.active.get(name)
            if child:
                code=child.poll()
                if code is None:continue
                state.update(last_exit=code,finished_at=now,pid=None,failures=state['failures']+1 if code else 0)
                state['due']=now+(min(interval,60*2**min(state['failures']-1,6)) if code else interval)
                self.active.pop(name);changed=True
            if not ready or now<state['due']:continue
            env=dict(os.environ,EMAIL_AGENT_PROJECT_ROOT=str(self.root),PYTHONPATH=str(self.root/'src'),PYTHONUTF8='1')
            child=subprocess.Popen([sys.executable,'-X','utf8','-m',module,*args],cwd=self.root,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            self.active[name]=child;state.update(pid=child.pid,started_at=now);self.output(child.stdout);changed=True
        if changed:self.save()
    def finish(self):
        # Closing the host waits for the owned bounded reads; never cancel Gmail work.
        for child in self.active.values():child.wait()
