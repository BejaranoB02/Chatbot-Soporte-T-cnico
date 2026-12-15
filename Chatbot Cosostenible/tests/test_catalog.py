import tempfile, unittest, io, sqlite3
from pathlib import Path
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from chisbot_tickets import main as m

class CatalogTests(unittest.TestCase):
    def test_catalog_and_migration(self):
        with tempfile.TemporaryDirectory() as td:
            m.DB=Path(td)/'old.db'; m.init()
            m.create_user('boss','Boss','test-password-123','supervisor')
            m.create_user('a','Agent','test-password-123','agent')
            old=m.escalate_case({'cliente':'Old','marca':'GreenPoint','referencia':'Old model','tipo':'Alarma'},channel='demo')
            known=m.escalate_case({'cliente':'Known','referencia':'SRNE Inversor cargador 10000W ASP'},channel='demo')
            # Simulate old schema without the new column.
            with m.db(True) as c: c.execute('ALTER TABLE tickets DROP COLUMN tipo_equipo')
            m.init(); m.init()
            with TestClient(m.app) as client:
                client.headers.update({'X-Chisbot':'1'})
                self.assertEqual(client.get('/api/catalog').status_code,401)
                self.assertEqual(client.post('/api/login',json={'username':'boss','password':'test-password-123'}).status_code,200)
                catalog=client.get('/api/catalog').json()
                self.assertEqual(len(catalog['references']),99)
                self.assertEqual(len(catalog['equipment_types']),5)
                self.assertEqual(len(catalog['support_types']),7)
                self.assertEqual(client.get(f'/api/tickets/{known}').json()['tipo_equipo'],'Inversor')
                self.assertEqual(client.get(f'/api/tickets/{old}').json()['referencia'],'Old model')
                self.assertEqual(client.patch(f'/api/tickets/{old}',json={'stage':'En proceso','values':{'solicitud':'Legacy preserved'}}).status_code,200)
                self.assertEqual(client.patch(f'/api/tickets/{known}',json={'stage':'En proceso','values':{'tipo':'Invalid'}}).status_code,422)
                self.assertEqual(client.patch(f'/api/tickets/{known}',json={'stage':'En proceso','values':{'marca':'SAJ'}}).status_code,422)
                self.assertEqual(client.patch(f'/api/tickets/{known}',json={'stage':'En proceso','values':{'tipo':'Configuración'}}).status_code,200)
                params={'equipment':'Inversor','support':'Configuración','reference':'SRNE Inversor cargador 10000W ASP'}
                self.assertEqual([r['id'] for r in client.get('/api/tickets',params=params).json()],[known])
                ws=load_workbook(io.BytesIO(client.get('/api/export.xlsx',params=params).content)).active
                self.assertEqual(ws.max_row,2); self.assertEqual(ws['Y1'].value,'Tipo de equipo'); self.assertEqual(ws['Y2'].value,'Inversor')
                self.assertEqual(client.get('/api/stats').json()['support_types']['Configuración'],1)
                self.assertEqual(client.get('/api/stats').json()['equipment_types']['Inversor'],1)
if __name__=='__main__': unittest.main()
