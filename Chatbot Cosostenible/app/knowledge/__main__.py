import argparse
from pathlib import Path

from app.knowledge.service import indexar_documentos

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Indexa manuales locales sin usar OpenAI.')
    parser.add_argument('--reindexar', action='store_true', help='Volver a leer todos los documentos.')
    args = parser.parse_args()
    resultado = indexar_documentos(progreso=lambda s: print(s, flush=True), reindexar=args.reindexar)
    reporte = Path(resultado['indice']).with_name('.indice_avisos.log')
    reporte.write_text('\n'.join(resultado['avisos']) + '\n', encoding='utf-8')
    print(f"Documentos con texto: {resultado['documentos']}. Fragmentos: {resultado['fragmentos']}.")
    print(f"Actualizados: {resultado['actualizados']}. Reutilizados: {resultado['reutilizados']}. Eliminados: {resultado['eliminados']}.")
    print(f"Sin texto: {resultado['sin_texto']}. Avisos: {len(resultado['avisos'])}.")
    print(f"Indice: {resultado['indice']}")
    print(f"Reporte de avisos: {reporte}")
