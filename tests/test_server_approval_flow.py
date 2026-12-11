import os
from unittest.mock import Mock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_batch3 import Base
from email_agent.api.batch3 import register_batch3_routes
from email_agent.api.server_security import ServerSecurity
from email_agent.infrastructure.server_safety import require_mail_write


class ServerApprovalFlowTests(Base):
    def test_real_preview_confirmation_requires_owner_and_one_time_approval(self):
        password='synthetic-owner-password-over-24-chars'
        secret=self.root/'password';secret.write_text(password)
        gateway=Mock()
        gateway.capabilities.return_value={'gmail_modify':True,'gmail_permanent_delete':False}
        labels={'sale1':('INBOX',)}
        provider=Mock()
        provider.labels.side_effect=lambda id:labels[id]
        def apply(operation,id,before):
            require_mail_write();labels[id]=('TRASH',);return labels[id]
        provider.apply.side_effect=apply
        gateway.actions.return_value=provider
        app=FastAPI()
        with patch.dict(os.environ,{},clear=True):
            register_batch3_routes(app,self.messages,self.root,gateway,lambda:Mock(),unsubscribe_browser=Mock())
        app.add_middleware(ServerSecurity,username='adam',password_file=secret)
        client=TestClient(app,client=('192.0.2.1',1234))
        headers={'X-Email-Agent-Action':'message-management','Origin':'http://testserver'}
        with patch.dict(os.environ,{'EMAIL_AGENT_DEPLOYMENT':'server','EMAIL_AGENT_DRY_RUN':'false'}):
            preview=client.post('/api/gmail/personal/preview',auth=('adam',password),headers=headers,
                json={'operation':'trash','message_ids':['sale1']})
            self.assertEqual(preview.status_code,200,preview.text)
            id=preview.json()['id']
            endpoint='/api/gmail/personal/actions/'+id+'/confirm'
            self.assertEqual(client.post(endpoint,headers=headers,json={'approved':True}).status_code,401)
            provider.apply.assert_not_called()
            result=client.post(endpoint,auth=('adam',password),headers=headers,json={'approved':True})
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(labels['sale1'],('TRASH',))
            client.post(endpoint,auth=('adam',password),headers=headers,json={'approved':True})
            provider.apply.assert_called_once()
