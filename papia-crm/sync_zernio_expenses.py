"""Run once daily from PythonAnywhere Tasks using the CRM virtualenv."""
import os
from pathlib import Path

from dotenv import load_dotenv
from requests import RequestException

from database import init_db
from services.zernio_expenses import BILLING_CLIENTS, sync_client


def main():
    load_dotenv(Path(__file__).with_name('.env'), override=True)
    init_db()
    status = 0
    for client_id, (label, _, env_name) in BILLING_CLIENTS.items():
        api_key = os.getenv(env_name, '').strip()
        if not api_key:
            print(f'{label}: pendiente de configurar {env_name}.')
            if client_id == 69:
                status = 1
            continue

        try:
            sync_client(client_id, api_key)
        except RuntimeError as error:
            print(f'{label}: {error}')
            status = 1
        except (RequestException, KeyError, TypeError, ValueError, ArithmeticError):
            print(f'{label}: Zernio no pudo actualizar los datos; se conserva la última lectura.')
            status = 1
        else:
            print(f'{label}: gastos de Zernio actualizados.')
    return status


if __name__ == '__main__':
    raise SystemExit(main())
