import tempfile, unittest
from pathlib import Path
from fastapi.testclient import TestClient
from chisbot_tickets import main as m

class OverloadTest(unittest.TestCase):
    def test_overload(self):
        with tempfile.TemporaryDirectory() as td:
            m.DB=Path(td)/'test.db'; m.init()
            for name,role in [('boss','supervisor'),('a','agent'),('b','agent')]: m.create_user(name,name,'test-password-123',role)
            with TestClient(m.app) as boss, TestClient(m.app) as a, TestClient(m.app) as b:
                for c,n in [(boss,'boss'),(a,'a'),(b,'b')]:
                    c.headers.update({'X-Chisbot':'1'}); self.assertEqual(c.post('/api/login',json={'username':n,'password':'test-password-123'}).status_code,200)
                self.assertEqual(boss.post('/api/help/overload').status_code,403)
                r=a.post('/api/tickets',json={'values':{'cliente':'Demo','telefono':'3001234567'}}); self.assertEqual(r.status_code,201); tid=r.json()['id']
                r=a.post('/api/help/overload'); self.assertEqual(r.status_code,200); notice=r.json(); self.assertTrue(notice['created']); self.assertEqual(notice['load'],1)
                repeat=a.post('/api/help/overload').json(); self.assertFalse(repeat['created']); self.assertEqual(repeat['id'],notice['id'])
                self.assertEqual(b.get('/api/help/overload').json(),[]); self.assertEqual(len(a.get('/api/help/overload').json()),1)
                all_notices=boss.get('/api/help/overload').json(); self.assertEqual(len(all_notices),1); self.assertEqual(all_notices[0]['load'],1)
                self.assertEqual(a.get('/api/me').json()['availability'],'Disponible')
                self.assertEqual(a.post(f"/api/help/{notice['id']}/close",json={'resolution':'Revisado'}).status_code,403)
                bid=b.get('/api/me').json()['id']; self.assertEqual(boss.post(f'/api/tickets/{tid}/assign',json={'agent':bid}).status_code,200)
                self.assertEqual(boss.get('/api/help/overload').json()[0]['load'],0)
                self.assertEqual(b.get(f'/api/tickets/{tid}').json()['stage'],'En espera')
                self.assertEqual(boss.post(f"/api/help/{notice['id']}/close",json={'resolution':'Revisado'}).status_code,200)
                self.assertEqual(a.get('/api/help/overload').json(),[]); self.assertTrue(a.post('/api/help/overload').json()['created'])
                self.assertEqual(len(boss.get('/api/help').json()),2)
