"""Lee las hojas de prospectos de Google Sheets con la misma cuenta de Google del CRM.

- Usa la conexión OAuth guardada en gmail_tokens (la de Emails / Calendar / Videos).
- Permisos de solo lectura: Sheets para leer las filas y metadatos de Drive para
  encontrar las hojas cuyo nombre empieza con PROSPECT_SHEETS_PREFIX.
- Nunca escribe en la hoja: lo que marcas como Enviado vive en el CRM.
"""
import os
import re
import unicodedata
from datetime import datetime, timezone

from urllib.parse import quote

import requests
from flask import g

from database import get_db
from routes.emails import _load_creds

SHEETS_SCOPE = 'https://www.googleapis.com/auth/spreadsheets.readonly'
DRIVE_META_SCOPE = 'https://www.googleapis.com/auth/drive.metadata.readonly'
SCOPES = [SHEETS_SCOPE, DRIVE_META_SCOPE]
SHEETS_API = 'https://sheets.googleapis.com/v4/spreadsheets'
DRIVE_API = 'https://www.googleapis.com/drive/v3/files'
MAX_ROWS = 2000

SHEET_ID_RE = re.compile(r'^[A-Za-z0-9_-]{20,100}$')
SHEET_URL_RE = re.compile(r'/spreadsheets/d/([A-Za-z0-9_-]{20,100})')

# Encabezado normalizado -> campo. La primera coincidencia gana.
HEADERS = {
    'enviado': 'enviado', 'enviado?': 'enviado', 'check': 'enviado',
    'nicho': 'nicho', 'rubro': 'nicho', 'categoria': 'nicho',
    'negocio': 'negocio', 'nombre': 'negocio', 'empresa': 'negocio',
    'zona': 'zona', 'ciudad': 'zona', 'area': 'zona',
    'whatsapp': 'whatsapp', 'telefono': 'whatsapp', 'telefono whatsapp': 'whatsapp', 'celular': 'whatsapp',
    'whatsapp verificado': 'wa_verificado', 'tiene whatsapp': 'wa_verificado',
    'sitio web': 'sitio_web', 'web': 'sitio_web', 'tiene web': 'sitio_web', 'pagina web': 'sitio_web',
    'ofrecer': 'ofrecer', 'que ofrecer': 'ofrecer',
    'mensaje para whatsapp': 'mensaje', 'mensaje': 'mensaje', 'mensaje whatsapp': 'mensaje',
}
FIELDS = ('nicho', 'negocio', 'zona', 'whatsapp', 'wa_verificado', 'sitio_web', 'ofrecer', 'mensaje')
TRUTHY = {'true', 'verdadero', 'si', 'sí', 'x', '1', 'enviado', 'yes', '✓', '✔', '☑'}


class SheetsError(Exception):
    def __init__(self, message, status=502, reconnect=False):
        super().__init__(message)
        self.status = status
        self.reconnect = reconnect


def prefix():
    return os.environ.get('PROSPECT_SHEETS_PREFIX', 'Prospectos PapiaTech').strip()


def _norm(text):
    text = unicodedata.normalize('NFKD', str(text or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', text).strip().lower()


def sheet_id_from(value):
    """Acepta el enlace de la hoja o su id."""
    value = (value or '').strip()
    match = SHEET_URL_RE.search(value)
    if match:
        return match.group(1)
    if SHEET_ID_RE.match(value):
        return value
    return None


def digits(phone):
    return re.sub(r'\D', '', phone or '')


def wa_number(phone):
    d = digits(phone)
    if len(d) == 10:          # número de EE. UU. sin código de país
        d = '1' + d
    return d if 8 <= len(d) <= 15 else ''


def row_key(negocio, phone, sheet_id):
    d = digits(phone)
    if len(d) >= 10:
        return 'tel:' + d[-10:]
    return 'neg:' + _norm(negocio) if negocio else 'hoja:' + sheet_id


# ── Google ──────────────────────────────────────────────────────────────────
def token_info(token):
    try:
        response = requests.get('https://oauth2.googleapis.com/tokeninfo',
                                params={'access_token': token}, timeout=20)
    except requests.RequestException:
        raise SheetsError('Google no responde. Inténtalo de nuevo.')
    if response.status_code != 200:
        raise SheetsError('Conecta Google Sheets', 401, True)
    return response.json()


def credentials(org_id=None):
    creds = _load_creds(org_id or g.org_id)
    if not creds:
        raise SheetsError('Conecta Google Sheets', 401, True)
    scopes = token_info(creds.token).get('scope', '').split()
    if not all(s in scopes for s in SCOPES):
        raise SheetsError('Conecta Google Sheets', 401, True)
    return creds


def _get(url, creds, params=None):
    try:
        response = requests.get(url, params=params, timeout=30,
                                headers={'Authorization': 'Bearer ' + creds.token})
    except requests.RequestException:
        raise SheetsError('Google no responde. Inténtalo de nuevo.')
    if response.status_code == 401 or 'ACCESS_TOKEN_SCOPE_INSUFFICIENT' in response.text:
        raise SheetsError('Conecta Google Sheets', 401, True)
    if response.status_code == 403:
        raise SheetsError('Google rechazó la lectura. Revisa que Sheets API y Drive API estén '
                          'habilitadas en tu proyecto de Google Cloud y que la hoja sea tuya o esté compartida contigo.', 403)
    if response.status_code == 404:
        raise SheetsError('La hoja ya no existe o no está compartida con tu cuenta.', 404)
    if not response.ok:
        raise SheetsError('No se pudo leer Google Sheets.')
    return response.json()


def discover(creds):
    """Hojas de cálculo cuyo nombre empieza con el prefijo, más nuevas primero."""
    pre = prefix().replace('\\', '\\\\').replace("'", "\\'")
    data = _get(DRIVE_API, creds, {
        'q': f"name contains '{pre}' and mimeType='application/vnd.google-apps.spreadsheet' and trashed=false",
        'fields': 'files(id,name,createdTime)', 'orderBy': 'createdTime desc', 'pageSize': 100,
        'supportsAllDrives': 'true', 'includeItemsFromAllDrives': 'true',
    })
    want = _norm(prefix())
    return [f for f in data.get('files', []) if _norm(f.get('name')).startswith(want)]


def read_sheet(creds, sheet_id):
    """Devuelve (titulo, filas) de la primera pestaña de la hoja."""
    meta = _get(f'{SHEETS_API}/{sheet_id}', creds,
                {'fields': 'properties.title,sheets.properties.title'})
    tabs = meta.get('sheets') or []
    if not tabs:
        return meta.get('properties', {}).get('title', ''), []
    tab = tabs[0]['properties']['title'].replace("'", "''")
    rng = quote(f"'{tab}'!A1:Z{MAX_ROWS + 1}", safe='')
    values = _get(f"{SHEETS_API}/{sheet_id}/values/{rng}", creds,
                  {'valueRenderOption': 'FORMATTED_VALUE'}).get('values', [])
    return meta.get('properties', {}).get('title', ''), parse_values(values)


def parse_values(values):
    """Convierte la tabla de Sheets en dicts. Fila 1 = encabezados."""
    if not values:
        return []
    columns = {}
    for idx, header in enumerate(values[0]):
        field = HEADERS.get(_norm(header))
        if field and field not in columns:
            columns[field] = idx
    if 'negocio' not in columns and 'whatsapp' not in columns:
        raise SheetsError('La hoja no tiene las columnas Negocio o WhatsApp en la fila 1.', 422)
    rows = []
    for number, raw in enumerate(values[1:], start=2):
        cell = lambda f: str(raw[columns[f]]).strip() if f in columns and columns[f] < len(raw) else ''
        item = {f: cell(f) for f in FIELDS}
        if not item['negocio'] and not item['whatsapp']:
            continue
        item['fila'] = number
        item['enviado_hoja'] = 1 if _norm(cell('enviado')) in TRUTHY else 0
        rows.append(item)
    return rows


# ── Sincronización ──────────────────────────────────────────────────────────
def _now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def sync(org_id=None):
    """Busca hojas nuevas y vuelve a leer todas las activas. Devuelve un resumen."""
    org_id = org_id or g.org_id
    creds = credentials(org_id)
    db = get_db()
    try:
        for f in reversed(discover(creds)):   # más viejas primero: la más nueva queda con id mayor
            db.execute("INSERT OR IGNORE INTO prospect_sheets(org_id, sheet_id, titulo, origen) "
                       "VALUES (?,?,?,'auto')", (org_id, f['id'], f.get('name', '')))
        db.commit()
        sheets = db.execute('SELECT * FROM prospect_sheets WHERE org_id=? AND activa=1',
                            (org_id,)).fetchall()
    finally:
        db.close()

    summary = {'hojas': 0, 'filas': 0, 'errores': []}
    for sheet in sheets:
        try:
            titulo, rows = read_sheet(creds, sheet['sheet_id'])
        except SheetsError as exc:
            if exc.reconnect:
                raise
            _save_error(org_id, sheet['sheet_id'], str(exc))
            summary['errores'].append(f"{sheet['titulo'] or sheet['sheet_id']}: {exc}")
            continue
        _save_rows(org_id, sheet['sheet_id'], titulo or sheet['titulo'], rows)
        summary['hojas'] += 1
        summary['filas'] += len(rows)
    return summary


def _save_error(org_id, sheet_id, message):
    db = get_db()
    try:
        db.execute('UPDATE prospect_sheets SET error=?, ultima_sync=? WHERE org_id=? AND sheet_id=?',
                   (message, _now(), org_id, sheet_id))
        db.commit()
    finally:
        db.close()


def _save_rows(org_id, sheet_id, titulo, rows):
    db = get_db()
    try:
        db.execute('DELETE FROM prospect_rows WHERE org_id=? AND sheet_id=?', (org_id, sheet_id))
        for r in rows:
            clave = row_key(r['negocio'], r['whatsapp'], sheet_id)
            db.execute(
                '''INSERT OR REPLACE INTO prospect_rows(org_id, sheet_id, fila, clave, nicho, negocio, zona,
                       whatsapp, wa_verificado, sitio_web, ofrecer, mensaje, enviado_hoja)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (org_id, sheet_id, r['fila'], clave, r['nicho'], r['negocio'], r['zona'], r['whatsapp'],
                 r['wa_verificado'], r['sitio_web'], r['ofrecer'], r['mensaje'], r['enviado_hoja']))
            db.execute('INSERT OR IGNORE INTO prospect_status(org_id, clave) VALUES (?,?)', (org_id, clave))
        db.execute('UPDATE prospect_sheets SET titulo=?, filas=?, ultima_sync=?, error=NULL '
                   'WHERE org_id=? AND sheet_id=?', (titulo, len(rows), _now(), org_id, sheet_id))
        db.commit()
    finally:
        db.close()


def last_sync(org_id):
    db = get_db()
    try:
        row = db.execute('SELECT MAX(ultima_sync) FROM prospect_sheets WHERE org_id=? AND activa=1',
                         (org_id,)).fetchone()
        return row[0] if row else None
    finally:
        db.close()


def is_stale(org_id, minutes=15):
    value = last_sync(org_id)
    if not value:
        return True
    try:
        then = datetime.strptime(value, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return (datetime.now(timezone.utc) - then).total_seconds() > minutes * 60
