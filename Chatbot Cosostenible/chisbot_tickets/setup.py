import argparse, getpass, sqlite3
from .main import init, create_user, escalate_case, db, now, record_survey

def main():
    p=argparse.ArgumentParser(description='Administración local de Chisbot Tickets'); sub=p.add_subparsers(dest='cmd',required=True)
    a=sub.add_parser('user'); a.add_argument('username'); a.add_argument('name'); a.add_argument('role',choices=['supervisor','agent'])
    sub.add_parser('demo'); args=p.parse_args(); init()
    if args.cmd=='user':
        password=getpass.getpass('Contraseña (mínimo 10 caracteres): ')
        if password!=getpass.getpass('Repetir contraseña: '): p.error('Las contraseñas no coinciden')
        create_user(args.username,args.name,password,args.role); print('Usuario creado'); return
    with db() as c:
        if c.execute('SELECT COUNT(*) FROM tickets').fetchone()[0]: p.error('Usa una base de pruebas vacía para generar datos demo')
    password=getpass.getpass('Contraseña de prueba compartida (mínimo 10 caracteres): ')
    for username,name,role in [('supervisor','Supervisor demo','supervisor'),('agente1','Agente 1','agent'),('agente2','Agente 2','agent')]:
        try: create_user(username,name,password,role)
        except sqlite3.IntegrityError: p.error('Ya existen usuarios demo. Utiliza una base nueva.')
    samples=[('Carlos','SRNE','ASP 10 kW','Consulta de alarma'),('Camilo','GreenPoint','Batería 51.2 V','Configuración'),('Andrea','SAJ','Inversor 15 kW','Comunicación'),('Daniel','SRNE','HESP 12 kW','Consulta de firmware'),('Laura','GreenPoint','Inversor 3 kW','Diagnóstico de falla'),('Sara','SAJ','Inversor 8 kW','Consulta de monitoreo')]
    for name,brand,ref,subject in samples:
        escalate_case({'cliente':name,'marca':brand,'referencia':ref,'solicitud':subject,'serial':'DEMO-'+name.upper(),'telefono':'0000000000'},[{'sender':'Cliente','body':subject},{'sender':'Chisbot','body':'Te transferiré a un técnico.'}],channel='demo')
    # Synthetic data for dashboard and survey.
    import secrets
    with db(True) as c:
        c.execute("UPDATE tickets SET stage='En proceso' WHERE id=2")
        c.execute("UPDATE tickets SET stage='Escalado',fabrica='SAJ',motivo_escalado='Validación de comunicación de prueba' WHERE id=3")
        c.execute("UPDATE tickets SET stage='Garantía o reparación',tipo_ingreso='Reparación',motivo_ingreso='Ingreso de prueba' WHERE id=5")
        c.execute("UPDATE tickets SET stage='Resuelto',solucion='Solución de demostración',closed=?,first_reply=? WHERE id=6",(now(),now()))
        token=secrets.token_urlsafe(24); c.execute("INSERT INTO surveys(ticket_id,agent_id,token,requested,source) SELECT id,assigned,?,?,channel FROM tickets WHERE id=6",(token,now()))
    record_survey(token,5,'Sí','Rápido','Ejemplo de respuesta',source='demo')
    print('Demo lista: supervisor, agente1, agente2. Usa la contraseña que acabas de elegir.')
if __name__=='__main__': main()
