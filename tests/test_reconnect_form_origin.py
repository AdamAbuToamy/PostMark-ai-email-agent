import importlib.util,threading,tempfile,unittest,urllib.request,urllib.parse,urllib.error
from pathlib import Path
from unittest.mock import patch
ROOT=next(p for p in Path(__file__).resolve().parents if (p/'scripts/reconnect_gmail_accounts.py').is_file())
spec=importlib.util.spec_from_file_location('reconnect_bridge',ROOT/'scripts/reconnect_gmail_accounts.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args):return None
class FakeSession:
 def __init__(self,*args):self.ticket='fixture'
 def start(self,ticket):return 'https://accounts.google.com/fixture'
 def status(self):return {'connected':False}
class ReconnectFormTests(unittest.TestCase):
 def test_local_form_allowed_and_external_or_opaque_origin_denied(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(module,'ReconnectSession',FakeSession):
   root=Path(tmp);(root/'.runtime').mkdir();bridge=module.ReconnectBridge(root);t=threading.Thread(target=bridge.server.serve_forever,daemon=True);t.start();base=f'http://127.0.0.1:{bridge.port}'
   try:
    with urllib.request.urlopen(base+'/connect/personal') as r:self.assertEqual(r.headers['Referrer-Policy'],'same-origin')
    body=urllib.parse.urlencode({'ticket':bridge.tickets['personal'],'email':'fixture@example.test'}).encode();opener=urllib.request.build_opener(NoRedirect)
    for origin,status in [(base,303),('https://unrelated.example',403),('null',403)]:
     request=urllib.request.Request(base+'/begin/personal',data=body,headers={'Origin':origin})
     with self.assertRaises(urllib.error.HTTPError) as caught:opener.open(request)
     self.assertEqual(caught.exception.code,status)
     caught.exception.close()
   finally:bridge.server.shutdown();bridge.server.server_close();t.join()
if __name__=='__main__':unittest.main()
