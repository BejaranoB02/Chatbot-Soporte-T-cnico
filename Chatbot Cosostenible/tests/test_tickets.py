import tempfile, unittest, io
from pathlib import Path
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from chisbot_tickets import main as m

class TicketsTest(unittest.TestCase):
    def test_workflow(self):
        with tempfile.TemporaryDirectory() as td:
            m.DB=Path(td)/'test.db'; m.init()
            for user,role in [('boss','supervisor'),('a','agent'),('b','agent')]: m.create_user(user,user,'test-password-123',role)
            t1=m.escalate_case({'cliente':'=1+1','solicitud':'Falla','serial':'000123'},channel='demo')
            t2=m.escalate_case({'cliente':'Otro','solicitud':'Consulta'},channel='demo')
            t3=m.escalate_case({'cliente':'Tercero'},channel='demo')
            with TestClient(m.app) as boss, TestClient(m.app) as a, TestClient(m.app) as b:
                for client,user in [(boss,'boss'),(a,'a'),(b,'b')]:
                    client.headers.update({'X-Chisbot':'1'}); self.assertEqual(client.post('/api/login',json={'username':user,'password':'test-password-123'}).status_code,200)
                self.assertEqual(len(boss.get('/api/tickets').json()),3)
                self.assertEqual({x['id'] for x in a.get('/api/tickets').json()},{t1,t3})
                self.assertEqual(b.get(f'/api/tickets/{t1}').status_code,404)
                self.assertEqual(a.get('/api/export.xlsx').status_code,403)
                self.assertEqual(a.patch(f'/api/tickets/{t1}',json={'stage':'Escalado','values':{}}).status_code,422)
                self.assertEqual(a.patch(f'/api/tickets/{t1}',json={'stage':'Garantía o reparación','values':{}}).status_code,422)
                self.assertEqual(a.patch(f'/api/tickets/{t1}',json={'stage':'Resuelto','values':{}}).status_code,422)
                self.assertEqual(a.post(f'/api/tickets/{t1}/messages',json={'body':'Respuesta demo'}).status_code,200)
                self.assertEqual(a.post('/api/help',json={'kind':'Redistribución','reason':'Carga de prueba'}).status_code,200)
                self.assertEqual(len(boss.get('/api/help').json()),1)
                self.assertEqual(a.patch(f'/api/tickets/{t1}',json={'stage':'Resuelto','values':{'solucion':'Solución demo'}}).status_code,200)
                with m.db() as c: token=c.execute('SELECT token FROM surveys WHERE ticket_id=?',(t1,)).fetchone()[0]
                self.assertTrue(m.record_survey(token,5,'Sí','Rápido',source='demo'))
                self.assertFalse(m.record_survey(token,5,'Sí','Rápido',source='demo'))
                self.assertEqual(boss.get('/api/stats').json()['average_rating'],5)
                res=boss.get('/api/export.xlsx?stage=Resuelto'); self.assertEqual(res.status_code,200)
                ws=load_workbook(io.BytesIO(res.content)).active
                self.assertEqual(ws.max_row,2); self.assertEqual(ws['F2'].value,'=1+1'); self.assertEqual(ws['F2'].data_type,'s'); self.assertEqual(ws['K2'].value,'000123')
                self.assertEqual(boss.post(f'/api/tickets/{t2}/assign',json={'agent':a.get('/api/me').json()['id']}).status_code,200)
                self.assertEqual(b.get(f'/api/tickets/{t2}').status_code,404)
                self.assertEqual(a.post(f'/api/tickets/{t1}/reopen').status_code,403)
                self.assertEqual(boss.post(f'/api/tickets/{t1}/reopen').status_code,200)
                live=m.escalate_case({'cliente':'Real'},wa_id='test-wa',external_key='abc')
                self.assertEqual(live,m.escalate_case({},wa_id='test-wa',external_key='abc'))
                self.assertTrue(m.receive_message('test-wa','hola','msg1')); self.assertTrue(m.receive_message('test-wa','hola','msg1'))
                self.assertEqual(len(boss.get(f'/api/tickets/{live}').json()['messages']),1)
                self.assertEqual(boss.post(f'/api/tickets/{live}/messages',json={'body':'No enviar'}).status_code,503)
                self.assertEqual(boss.get('/').status_code,200)
if __name__=='__main__':unittest.main()
