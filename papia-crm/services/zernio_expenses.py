"""Read-only reporting for a Zernio billing account dedicated to each CRM client."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import re
from zoneinfo import ZoneInfo

import requests

from database import get_db

MIAMI = ZoneInfo('America/New_York')
API_URL = 'https://zernio.com/api/v1/usage'
TOPUPS_URL = 'https://zernio.com/api/v1/balance/top-ups'


BILLING_CLIENTS = {
    69: ('Yera’s Services', r"\byera(?:['’]s|s)?\b", 'YERAS_ZERNIO_BILLING_API_KEY'),
    32: ('Lucas Grooming', r'\blucas\s+(?:(?:mobile|pet)\s+)*grooming\b', 'LUCAS_ZERNIO_BILLING_API_KEY'),
}


def has_expenses(client):
    configuration = BILLING_CLIENTS.get(client['id'])
    if configuration is None:
        return False
    name = ' '.join(client[field] or '' for field in ('company', 'first_name', 'last_name'))
    return bool(re.search(configuration[1], name, re.I))


def latest_snapshot(client):
    if not has_expenses(client):
        return None

    with closing(get_db()) as db:
        snapshot = db.execute(
            'SELECT * FROM communication_expenses WHERE client_id = ? ORDER BY day DESC LIMIT 1',
            (client['id'],),
        ).fetchone()
        topups = db.execute(
            """SELECT amount_cents, succeeded_at FROM communication_topups
               WHERE client_id = ? ORDER BY succeeded_at DESC, topup_id DESC LIMIT 5""",
            (client['id'],),
        ).fetchall()
    if snapshot is None:
        return None

    result = dict(snapshot)
    updated = datetime.fromisoformat(result['updated_at']).astimezone(MIAMI)
    result['updated_label'] = updated.strftime('%m/%d/%Y %I:%M %p')
    result['stale'] = datetime.now(timezone.utc) - updated > timedelta(hours=26)
    result['topups'] = [
        {
            'amount_cents': topup['amount_cents'],
            'date_label': datetime.fromisoformat(topup['succeeded_at']).astimezone(MIAMI)
            .strftime('%m/%d/%Y %I:%M %p'),
        }
        for topup in topups
    ]
    return result


def to_cents(amount):
    return int((Decimal(str(amount)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def fetch_totals(api_key, day):
    response = requests.get(
        API_URL,
        headers={'Authorization': f'Bearer {api_key}'},
        params={
            'range': 'custom',
            'from': day.replace(day=1).isoformat(),
            'to': day.isoformat(),
            'granularity': 'total',
            'groupBy': 'profile',
        },
        timeout=20,
        allow_redirects=False,
    )
    if response.status_code != 200:
        raise RuntimeError(f'Zernio devolvió HTTP {response.status_code}.')
    payload = response.json()
    if (payload.get('supported') is not True or payload.get('incomplete')
            or payload['attribution']['restricted'] is not False):
        raise RuntimeError('Zernio no devolvió el consumo completo de la cuenta.')

    totals = payload['totals']
    numbers, sms, dlc, total = (to_cents(totals[name]) for name in ('numbers', 'sms', 'dlc', 'total'))
    return numbers, sms, dlc, total


def sync_client(client_id, api_key):
    label, _, _ = BILLING_CLIENTS[client_id]
    updated = datetime.now(timezone.utc)
    day = updated.astimezone(MIAMI).date()

    with closing(get_db()) as db:
        client = db.execute('SELECT * FROM clients WHERE id = ?', (client_id,)).fetchone()
        if client is None or not has_expenses(client):
            raise RuntimeError(f'La ficha {client_id} no corresponde a {label}.')

        totals = fetch_totals(api_key, day)
        with db:
            db.execute(
                """
                INSERT INTO communication_expenses
                    (client_id, day, updated_at, numbers_cents, sms_cents, dlc_cents, total_cents)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(client_id, day) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    numbers_cents = excluded.numbers_cents,
                    sms_cents = excluded.sms_cents,
                    dlc_cents = excluded.dlc_cents,
                    total_cents = excluded.total_cents
                WHERE excluded.updated_at >= communication_expenses.updated_at
                """,
                (client['id'], day.isoformat(), updated.isoformat(), *totals),
            )

        topups = fetch_topups(api_key)
        with db:
            db.executemany(
                """
                INSERT INTO communication_topups (client_id, topup_id, succeeded_at, amount_cents)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(client_id, topup_id) DO NOTHING
                """,
                [(client['id'], *topup) for topup in topups],
            )


def fetch_topups(api_key):
    response = requests.get(
        TOPUPS_URL,
        headers={'Authorization': f'Bearer {api_key}'},
        params={'limit': 50},
        timeout=20,
        allow_redirects=False,
    )
    if response.status_code != 200:
        raise RuntimeError(f'Zernio devolvió HTTP {response.status_code} al consultar las recargas.')

    topups = []
    for topup in response.json()['topups']:
        if topup.get('purpose') != 'balance' or not topup.get('succeededAt'):
            continue
        credited_cents = topup['netCents']
        if type(credited_cents) is not int or credited_cents <= 0:
            raise ValueError('Zernio devolvió un importe de recarga inválido.')
        succeeded_at = datetime.fromisoformat(topup['succeededAt'].replace('Z', '+00:00'))
        topups.append((topup['id'], succeeded_at.astimezone(timezone.utc).isoformat(), credited_cents))
    return topups
