import io, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from chisbot_tickets import main as m

class ContactTests(unittest.TestCase):
    def test_alias(self):
        with tempfile.TemporaryDirectory() as td:
            m.DB=Path(td)/'contact.db'; m.init()
            m.create_user('boss','Boss','test-password-123','supervisor')
            m.create_user('a','Agent','test-password-123','agent')
            with TestClient(m.app) as c:
                c.headers.update({'X-Chisbot':'1'})
                self.assertEqual(c.post('/api/login',json={'username':'boss','password':'test-password-123'}).status_code,200)
                self.assertIn('<title>Soporte</title>',c.get('/').text)
                values={'cliente':'Demo','telefono':' @Cliente.01_ '}
                r=c.post('/api/tickets',json={'values':values,'initial_message':'Hola'})
                self.assertEqual(r.status_code,201); tid=r.json()['id']
                detail=c.get(f'/api/tickets/{tid}').json()
                self.assertEqual(detail['telefono'],'@Cliente.01_'); self.assertEqual(detail['wa_id'],'')
                self.assertEqual(detail['messages'][0]['delivery'],'Simulado')
                self.assertEqual(len(c.get('/api/tickets',params={'q':'@Cliente.01_'}).json()),1)
                ws=load_workbook(io.BytesIO(c.get('/api/export.xlsx').content)).active
                self.assertEqual(ws['G1'].value,'Teléfono o usuario'); self.assertEqual(ws['G2'].value,'@Cliente.01_'); self.assertEqual(ws['G2'].data_type,'s')
                with patch.object(m,'send_initial_template') as send:
                    self.assertEqual(c.post('/api/tickets',json={'values':values,'mode':'whatsapp','consent':True}).status_code,422)
                    send.assert_not_called()
                for bad in ['@','@foo bar','@foo@bar','abc','']:
                    self.assertEqual(c.post('/api/tickets',json={'values':{'cliente':'Demo','telefono':bad}}).status_code,422)
                self.assertEqual(c.patch(f'/api/tickets/{tid}',json={'stage':'En espera','values':{'telefono':'@otro'}}).status_code,200)
                self.assertEqual(c.get(f'/api/tickets/{tid}').json()['telefono'],'@otro')
                self.assertEqual(c.patch(f'/api/tickets/{tid}',json={'stage':'En espera','values':{'telefono':'3001234567'}}).status_code,200)
                self.assertEqual(c.get(f'/api/tickets/{tid}').json()['telefono'],'+573001234567')
