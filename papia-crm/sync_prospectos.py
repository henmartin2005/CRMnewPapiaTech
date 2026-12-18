"""Lee tus hojas de prospectos sin abrir el CRM (tarea programada de PythonAnywhere).

Uso: cd ~/CRMnewPapiaTech/papia-crm && ../.venv/bin/python sync_prospectos.py
Sugerido: los lunes a las 9:00 AM (Miami), después de la rutina que crea la hoja del lunes.
"""
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / '.env', override=True)
except ImportError:
    pass

from app import app
from services import prospect_sheets as ps

if __name__ == '__main__':
    with app.test_request_context():
        try:
            result = ps.sync(org_id=1)
        except ps.SheetsError as exc:
            print(f'No se pudo sincronizar: {exc}')
            raise SystemExit(1)
    print(f"Prospectos: {result['filas']} filas de {result['hojas']} hojas.")
    for err in result['errores']:
        print('  ' + err)
