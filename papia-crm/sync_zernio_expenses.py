"""Run once daily from PythonAnywhere Tasks using the CRM virtualenv."""
from pathlib import Path

from dotenv import load_dotenv
from requests import RequestException

from database import init_db
from services.zernio_expenses import sync_yeras


def main():
    load_dotenv(Path(__file__).with_name('.env'), override=True)
    init_db()
    try:
        sync_yeras()
    except RuntimeError as error:
        print(error)
        return 1
    except (RequestException, KeyError, TypeError, ValueError, ArithmeticError):
        print('No se pudo actualizar el consumo de Zernio. Se conserva la última lectura.')
        return 1
    print('Consumo de Zernio actualizado para Yera’s Services.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
