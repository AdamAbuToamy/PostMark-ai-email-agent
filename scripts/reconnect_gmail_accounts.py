"""Explicit, expiring loopback reconnection for the two existing Gmail accounts."""
import argparse,html,json,secrets,sys,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse,parse_qs
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from email_agent.infrastructure.gmail.reconnect_session import ReconnectSession,enable_existing_cleanup
from email_agent.infrastructure.private_files import make_private

class ReconnectBridge:
    def __init__(self,root,port=0,seconds=86400):
        self.root=Path(root).resolve();self.sessions={};self.tickets={a:secrets.token_urlsafe(24) for a in ('personal','university')};self.expires=time.time()+seconds
        bridge=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass # OAuth codes, state and tickets never enter logs.
            def reply(self,code,body='',location=None):
                self.send_response(code);self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','same-origin');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Type','text/html; charset=utf-8')
                if location:self.send_header('Location',location)
                self.end_headers();self.wfile.write(body.encode('utf-8'))
            def local(self):
                return self.headers.get('Host') in (f'127.0.0.1:{bridge.port}',f'localhost:{bridge.port}') and time.time()<bridge.expires
            def do_GET(self):
                if not self.local():return self.reply(403,'Expired or invalid local request')
                u=urlparse(self.path);q=parse_qs(u.query)
                if u.path=='/callback':
                    state=q.get('state',[''])[0];session=next((s for s in bridge.sessions.values() if s.accepts(state)),None)
                    if not session:return self.reply(403,'Invalid OAuth state; existing credentials preserved')
                    try:
                        next_url=session.complete(state,q.get('code',[None])[0],q.get('error',[None])[0]);bridge.save()
                        if next_url:return self.reply(303,location=next_url)
                        if session.connected:return self.reply(200,bridge.page('Gmail connected','You can return to Postmark.'))
                        return self.reply(400,bridge.page('Connection not completed','Existing credentials were preserved.'))
                    except Exception as e:
                        bridge.save();return self.reply(400,bridge.page('Connection needs attention',type(e).__name__+' — existing credentials preserved.'))
                account=u.path.removeprefix('/connect/')
                if account not in bridge.tickets:return self.reply(404,'Unknown account')
                # Entry pages are read-only and stable; the submitted form still
                # requires its process-bound token and same-origin checks.
                ticket=bridge.tickets[account]
                title='Personal Gmail' if account=='personal' else 'University Gmail'
                form=f'<form method="post" action="/begin/{account}"><input type="hidden" name="ticket" value="{html.escape(ticket)}"><label>Gmail address for this account<input name="email" type="email" required autocomplete="email"></label><button>Reconnect Gmail</button></form>'
                self.reply(200,bridge.page(title,form,raw=True))
            def do_POST(self):
                if not self.local():return self.reply(403,'Expired or invalid local request')
                origin=self.headers.get('Origin');allowed=(f'http://127.0.0.1:{bridge.port}',f'http://localhost:{bridge.port}')
                if origin and origin not in allowed:return self.reply(403,'Cross-site request denied')
                try:length=int(self.headers.get('Content-Length','0'))
                except ValueError:return self.reply(400,'Invalid request')
                if not 0<length<=2048:return self.reply(400,'Invalid request size')
                account=urlparse(self.path).path.removeprefix('/begin/');fields=parse_qs(self.rfile.read(length).decode('utf-8'));ticket=fields.get('ticket',[''])[0]
                if account not in bridge.tickets or not secrets.compare_digest(ticket,bridge.tickets[account]):return self.reply(403,'Invalid reconnect ticket')
                try:
                    session=ReconnectSession(bridge.root,account,fields.get('email',[''])[0].strip(),f'http://127.0.0.1:{bridge.port}/callback',enable_existing_cleanup)
                    url=session.start(session.ticket);bridge.sessions[account]=session;bridge.save();self.reply(303,location=url)
                except Exception as e:self.reply(400,bridge.page('Connection not started',type(e).__name__))
        self.server=ThreadingHTTPServer(('127.0.0.1',port),Handler);self.port=self.server.server_address[1]
    def page(self,title,body,raw=False):
        content=body if raw else '<p>'+html.escape(body)+'</p>'
        return '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Postmark · Gmail</title><style>body{font:16px system-ui;background:#faf9f6;margin:8vh auto;padding:24px;max-width:440px}main{background:white;border:1px solid #ddd3c4;border-radius:20px;padding:28px}input,button{box-sizing:border-box;width:100%;margin:12px 0;padding:14px;border-radius:10px;border:1px solid #b9b2a5}button{background:#171917;color:white;font-weight:600;cursor:pointer}a{color:#435b47}</style><main><h1>'+html.escape(title)+'</h1>'+content+'<p><a href="http://127.0.0.1:8000">Open Postmark</a></p></main>'
    def save(self):
        path=self.root/'.runtime/gmail-reconnect-status.json';path.write_text(json.dumps({'expires_at':self.expires,'accounts':[s.status() for s in self.sessions.values()]},indent=2));make_private(path)
    def serve(self):
        links={a:f'http://127.0.0.1:{self.port}/connect/{a}' for a in self.tickets}
        path=self.root/'.runtime/gmail-reconnect-links.json';path.write_text(json.dumps({'expires_at':self.expires,'links':links},indent=2));make_private(path);self.save()
        threading.Timer(max(1,self.expires-time.time()),self.server.shutdown).start()
        try:self.server.serve_forever(poll_interval=.5)
        finally:self.server.server_close()

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--port',type=int,default=0);args=parser.parse_args();ReconnectBridge(args.root,args.port).serve()
if __name__=='__main__':main()
