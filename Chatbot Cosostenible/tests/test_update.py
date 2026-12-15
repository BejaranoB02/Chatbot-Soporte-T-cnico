import tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from chisbot_tickets import main as m

class UpdateTests(unittest.TestCase):
    def test_update(self):
        with tempfile.TemporaryDirectory() as td:
            m.DB=Path(td)/'test.db'; m.init()
            for name,role in [('boss','supervisor'),('a','agent'),('b','agent')]: m.create_user(name,name,'test-password-123',role)
            with TestClient(m.app) as boss, TestClient(m.app) as a, TestClient(m.app) as b:
                for c,n in [(boss,'boss'),(a,'a'),(b,'b')]:
                    c.headers.update({'X-Chisbot':'1'}); self.assertEqual(c.post('/api/login',json={'username':n,'password':'test-password-123'}).status_code,200)
                aid=a.get('/api/me').json()['id']; bid=b.get('/api/me').json()['id']
                self.assertEqual(a.patch(f'/api/agents/{bid}',json={'availability':'Ocupado'}).status_code,403)
                self.assertEqual(boss.patch(f'/api/agents/{aid}',json={'availability':'Ocupado'}).status_code,200)
                self.assertEqual(a.get('/api/me').json()['availability'],'Ocupado')
                self.assertEqual(boss.patch(f'/api/agents/{aid}',json={'availability':'invalid'}).status_code,422)
                self.assertEqual(boss.post('/api/tickets',json={'values':{'cliente':'Demo'}}).status_code,422)
                r=boss.post('/api/tickets',json={'values':{'cliente':'Demo','telefono':'3001234567'},'initial_message':'Hola'}); self.assertEqual(r.status_code,201); t=r.json()['id']; self.assertEqual(r.json()['assigned'],bid)
                detail=b.get(f'/api/tickets/{t}').json(); self.assertEqual(detail['telefono'],'+573001234567'); self.assertEqual(detail['solicitud'],''); self.assertEqual(detail['messages'][0]['delivery'],'Simulado'); self.assertEqual(detail['messages'][0]['body'],'Hola')
                self.assertEqual(boss.post(f'/api/tickets/{t}/assign',json={'agent':aid}).status_code,200); self.assertEqual(a.get(f'/api/tickets/{t}').json()['stage'],'En espera'); self.assertEqual(b.get(f'/api/tickets/{t}').status_code,404)
                values={'cliente':'Real de prueba','telefono':'+573001234568'}
                with patch.dict(os.environ,{'CHISBOT_WA_TOKEN':'fake','CHISBOT_WA_PHONE_ID':'123','CHISBOT_WA_API_VERSION':'v27.0','CHISBOT_WA_TEMPLATE':'test','CHISBOT_WA_LANGUAGE':'es'},clear=False), patch.object(m,'send_initial_template',return_value='wamid.test') as send:
                    self.assertEqual(boss.post('/api/tickets',json={'values':values,'mode':'whatsapp'}).status_code,422)
                    r=boss.post('/api/tickets',json={'values':values,'mode':'whatsapp','consent':True}); self.assertEqual(r.status_code,201); self.assertEqual(r.json()['delivery'],'Aceptado por Meta'); self.assertEqual(send.call_count,1)
                    self.assertEqual(boss.post('/api/tickets',json={'values':values,'mode':'whatsapp','consent':True}).status_code,409); self.assertEqual(send.call_count,1)
                    d=boss.get('/api/tickets/'+str(r.json()['id'])).json(); self.assertEqual(d['wa_id'],'573001234568'); self.assertEqual(d['messages'][0]['external_id'],'wamid.test')
                with patch.object(m,'outbound_config',return_value=None):
                    self.assertFalse(boss.get('/api/outbound').json()['enabled'])
                    self.assertEqual(boss.post('/api/tickets',json={'values':values,'mode':'whatsapp','consent':True}).status_code,422)
if __name__=='__main__': unittest.main()
