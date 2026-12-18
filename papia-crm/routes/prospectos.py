"""Nuevos prospectos: tabla tipo Google Sheets que se llena desde tus hojas de prospectos.

- /prospectos                lista con filtros (nicho, zona, hoja, estado, búsqueda).
- /prospectos/sincronizar    vuelve a leer las hojas (también se hace solo cada 15 min al abrir).
- /prospectos/hojas          agregar una hoja pegando su enlace; pausar o reactivar una hoja.
- /prospectos/enviado        marcar o desmarcar Enviado (se guarda en el CRM, no en la hoja).
- /prospectos/auth           conectar el permiso de lectura de Sheets a la cuenta de Google del CRM.
Solo admin / superadmin.
"""
import hmac
import os
import secrets
import time
from urllib.parse import quote

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template, request,
                   session, url_for)

from database import get_db
from routes.emails import _client_config, _load_creds
from services import prospect_sheets as ps

prospectos_bp = Blueprint('prospectos', __name__, url_prefix='/prospectos')

ESTADOS = [('pendientes', 'Por escribir'), ('enviados', 'Enviados'), ('todos', 'Todos')]


@prospectos_bp.before_request
def protect():
    if not session.get('logged_in'):
        return redirect(url_for('auth.login', next=request.full_path))
    if session.get('user_role') not in ('admin', 'superadmin'):
        abort(403)
    session.setdefault('prospectos_csrf', secrets.token_urlsafe(32))
    if request.method == 'POST':
        sent = request.headers.get('X-CSRF') or request.form.get('csrf', '')
        if not hmac.compare_digest(sent, session['prospectos_csrf']):
            abort(400)


@prospectos_bp.after_request
def private_response(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'same-origin'
    return response


def _rows(sql, params=(), one=False):
    db = get_db()
    try:
        cur = db.execute(sql, params)
        return cur.fetchone() if one else cur.fetchall()
    finally:
        db.close()


def _mark_seen():
    """Devuelve cuándo viste la pestaña por última vez y guarda la visita de ahora."""
    uid = session.get('user_id') or 0
    db = get_db()
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS user_seen (
            user_id INTEGER NOT NULL, org_id INTEGER NOT NULL, section TEXT NOT NULL,
            seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, org_id, section))""")
        row = db.execute("SELECT seen_at FROM user_seen WHERE user_id=? AND org_id=? AND section='prospectos'",
                         (uid, g.org_id)).fetchone()
        db.execute("INSERT OR REPLACE INTO user_seen(user_id, org_id, section, seen_at) "
                   "VALUES (?,?, 'prospectos', CURRENT_TIMESTAMP)", (uid, g.org_id))
        db.commit()
        return row[0] if row else None
    finally:
        db.close()


def wa_href(row):
    number = ps.wa_number(row['whatsapp'])
    if not number:
        return ''
    text = row['mensaje'] or ''
    return f"https://wa.me/{number}" + (f"?text={quote(text)}" if text else '')


def pending_count(org_id):
    """Prospectos únicos que aún no marcas como enviados (para el badge del menú)."""
    try:
        row = _rows('''SELECT COUNT(*) FROM (
                          SELECT r.clave FROM prospect_rows r
                            JOIN prospect_sheets s ON s.org_id=r.org_id AND s.sheet_id=r.sheet_id AND s.activa=1
                       LEFT JOIN prospect_status st ON st.org_id=r.org_id AND st.clave=r.clave
                           WHERE r.org_id=?
                        GROUP BY r.clave
                          HAVING MAX(COALESCE(st.enviado, 0)) = 0 AND MAX(r.enviado_hoja) = 0)''',
                    (org_id,), one=True)
        return row[0] if row else 0
    except Exception:
        return 0


@prospectos_bp.errorhandler(ps.SheetsError)
def sheets_error(exc):
    if request.is_json or request.headers.get('X-CSRF'):
        return jsonify(error=str(exc), reconnect=exc.reconnect), exc.status
    flash(str(exc) if not exc.reconnect else
          'Conecta Google Sheets para leer tus hojas de prospectos.', 'warning')
    return redirect(url_for('prospectos.index'))


# ── Lista ───────────────────────────────────────────────────────────────────
@prospectos_bp.route('/')
def index():
    connected = True
    try:
        ps.credentials()
    except ps.SheetsError as exc:
        connected = False
        if not exc.reconnect:
            flash(str(exc), 'warning')
    if connected and ps.is_stale(g.org_id):
        try:
            result = ps.sync()
            for err in result['errores']:
                flash(err, 'warning')
        except ps.SheetsError as exc:
            flash(str(exc), 'warning')

    seen_before = _mark_seen()
    nicho = request.args.get('nicho', '')
    zona = request.args.get('zona', '')
    hoja = request.args.get('hoja', '')
    estado = request.args.get('estado', 'pendientes')
    if estado not in dict(ESTADOS):
        estado = 'pendientes'
    q = (request.args.get('q') or '').strip()

    sheets = _rows('SELECT * FROM prospect_sheets WHERE org_id=? ORDER BY id DESC', (g.org_id,))
    order = {s['sheet_id']: i for i, s in enumerate(sheets)}
    titles = {s['sheet_id']: s['titulo'] for s in sheets}
    raw = _rows('''SELECT r.*, COALESCE(st.enviado, 0) AS enviado_crm, st.enviado_el, st.primera_vez
                     FROM prospect_rows r
                     JOIN prospect_sheets s ON s.org_id=r.org_id AND s.sheet_id=r.sheet_id AND s.activa=1
                LEFT JOIN prospect_status st ON st.org_id=r.org_id AND st.clave=r.clave
                    WHERE r.org_id=?''', (g.org_id,))

    # Una fila por prospecto aunque aparezca en varias hojas: gana la hoja más nueva.
    unique = {}
    marked_in_sheet = {r['clave'] for r in raw if r['enviado_hoja']}
    for r in sorted(raw, key=lambda r: (order.get(r['sheet_id'], 999), r['fila'])):
        unique.setdefault(r['clave'], r)

    all_rows = []
    for r in unique.values():
        item = dict(r)
        item['enviado_hoja'] = item['clave'] in marked_in_sheet
        item['enviado'] = bool(item['enviado_crm'] or item['enviado_hoja'])
        item['nuevo'] = bool(seen_before and item['primera_vez'] and item['primera_vez'] > seen_before)
        item['wa_href'] = wa_href(item)
        item['hoja_titulo'] = titles.get(item['sheet_id'], '')
        all_rows.append(item)

    nichos = sorted({r['nicho'] for r in all_rows if r['nicho']}, key=str.lower)
    zonas = sorted({r['zona'] for r in all_rows if r['zona']}, key=str.lower)
    counts = {'pendientes': sum(1 for r in all_rows if not r['enviado']),
              'enviados': sum(1 for r in all_rows if r['enviado']), 'todos': len(all_rows)}

    needle = q.lower()
    rows = [r for r in all_rows
            if (not nicho or r['nicho'] == nicho)
            and (not zona or r['zona'] == zona)
            and (not hoja or r['sheet_id'] == hoja)
            and (estado == 'todos' or (estado == 'enviados') == r['enviado'])
            and (not needle or needle in ' '.join([r['negocio'], r['whatsapp'], r['zona'], r['nicho']]).lower())]
    rows.sort(key=lambda r: (not r['nuevo'], order.get(r['sheet_id'], 999), r['fila']))

    return render_template('prospectos/index.html', rows=rows, sheets=sheets, connected=connected,
                           nichos=nichos, zonas=zonas, counts=counts, estados=ESTADOS,
                           nicho=nicho, zona=zona, hoja=hoja, estado=estado, q=q,
                           nuevos=sum(1 for r in all_rows if r['nuevo']),
                           prefix=ps.prefix(), last_sync=ps.last_sync(g.org_id))


@prospectos_bp.route('/sincronizar', methods=['POST'])
def sync_now():
    result = ps.sync()
    for err in result['errores']:
        flash(err, 'warning')
    flash(f"Listo: {result['filas']} filas de {result['hojas']} hoja{'s' if result['hojas'] != 1 else ''}.", 'success')
    return redirect(request.form.get('next') or url_for('prospectos.index'))


# ── Hojas ───────────────────────────────────────────────────────────────────
@prospectos_bp.route('/hojas', methods=['POST'])
def add_sheet():
    sheet_id = ps.sheet_id_from(request.form.get('enlace'))
    if not sheet_id:
        flash('Pega el enlace completo de la hoja de Google Sheets.', 'danger')
        return redirect(url_for('prospectos.index'))
    db = get_db()
    try:
        db.execute("INSERT INTO prospect_sheets(org_id, sheet_id, origen) VALUES (?,?,'manual') "
                   "ON CONFLICT(org_id, sheet_id) DO UPDATE SET activa=1", (g.org_id, sheet_id))
        db.commit()
    finally:
        db.close()
    creds = ps.credentials()
    titulo, rows = ps.read_sheet(creds, sheet_id)
    ps._save_rows(g.org_id, sheet_id, titulo, rows)
    flash(f'Hoja agregada: {titulo or sheet_id} ({len(rows)} filas).', 'success')
    return redirect(url_for('prospectos.index'))


@prospectos_bp.route('/hojas/<int:sheet_pk>/activa', methods=['POST'])
def toggle_sheet(sheet_pk):
    row = _rows('SELECT * FROM prospect_sheets WHERE id=? AND org_id=?', (sheet_pk, g.org_id), one=True)
    if not row:
        abort(404)
    db = get_db()
    try:
        db.execute('UPDATE prospect_sheets SET activa=? WHERE id=?', (0 if row['activa'] else 1, sheet_pk))
        db.commit()
    finally:
        db.close()
    flash(('Hoja pausada: ya no sale en la lista. ' if row['activa'] else 'Hoja reactivada. ')
          + (row['titulo'] or ''), 'success')
    return redirect(url_for('prospectos.index'))


# ── Enviado ─────────────────────────────────────────────────────────────────
@prospectos_bp.route('/enviado', methods=['POST'])
def toggle_sent():
    data = request.get_json(silent=True) or request.form
    clave = str(data.get('clave', ''))[:200]
    row = _rows('SELECT clave FROM prospect_rows WHERE clave=? AND org_id=? LIMIT 1', (clave, g.org_id), one=True)
    if not row:
        abort(404)
    value = 1 if str(data.get('enviado', '')).lower() in ('1', 'true', 'on') else 0
    db = get_db()
    try:
        db.execute('''INSERT INTO prospect_status(org_id, clave, enviado, enviado_el)
                      VALUES (?,?,?, CASE WHEN ?=1 THEN CURRENT_TIMESTAMP END)
                      ON CONFLICT(org_id, clave) DO UPDATE SET enviado=excluded.enviado,
                          enviado_el=excluded.enviado_el''', (g.org_id, row['clave'], value, value))
        db.commit()
    finally:
        db.close()
    if request.is_json or request.headers.get('X-CSRF'):
        return jsonify(ok=True, enviado=bool(value), pendientes=pending_count(g.org_id))
    return redirect(request.referrer or url_for('prospectos.index'))


# ── Conectar Google Sheets (mismo patrón incremental que Videos) ─────────────
@prospectos_bp.route('/auth')
def connect():
    from google_auth_oauthlib.flow import Flow
    flow = Flow.from_client_config(_client_config(g.org_id), scopes=ps.SCOPES)
    flow.redirect_uri = url_for('prospectos.callback', _external=True)
    auth_url, state = flow.authorization_url(access_type='offline', include_granted_scopes='true',
                                             prompt='consent')
    session['prospectos_oauth'] = {'state': state, 'verifier': flow.code_verifier,
                                   'org': g.org_id, 'started': time.time()}
    return redirect(auth_url)


@prospectos_bp.route('/oauth2callback')
def callback():
    from google_auth_oauthlib.flow import Flow
    saved = session.pop('prospectos_oauth', {})
    if (saved.get('org') != g.org_id or time.time() - saved.get('started', 0) > 600
            or not saved.get('state') or not hmac.compare_digest(saved['state'], request.args.get('state', ''))):
        abort(400)
    if request.args.get('error'):
        flash('No se concedió acceso a Google Sheets. Puedes conectarlo de nuevo.', 'warning')
        return redirect(url_for('prospectos.index'))
    flow = Flow.from_client_config(_client_config(g.org_id), scopes=ps.SCOPES, state=saved['state'])
    flow.redirect_uri = url_for('prospectos.callback', _external=True)
    flow.code_verifier = saved['verifier']
    try:
        previous = os.environ.get('OAUTHLIB_RELAX_TOKEN_SCOPE')
        os.environ['OAUTHLIB_RELAX_TOKEN_SCOPE'] = '1'   # el permiso trae también Gmail/Calendar/Drive
        try:
            flow.fetch_token(authorization_response=request.url)
        finally:
            if previous is None:
                os.environ.pop('OAUTHLIB_RELAX_TOKEN_SCOPE', None)
            else:
                os.environ['OAUTHLIB_RELAX_TOKEN_SCOPE'] = previous
        creds = flow.credentials
        new_info = ps.token_info(creds.token)
        if not all(s in new_info.get('scope', '').split() for s in ps.SCOPES):
            raise ValueError('Faltan los permisos de lectura de Sheets y Drive. Márcalos al conectar.')
        old_row = _rows('SELECT * FROM gmail_tokens WHERE org_id=?', (g.org_id,), one=True)
        old = _load_creds(g.org_id) if old_row else None
        if old_row and not old:
            raise ValueError('Reconecta primero la cuenta de Google desde Emails y luego conecta Sheets.')
        if old:
            old_info = ps.token_info(old.token)
            old_user = old_info.get('sub') or old_info.get('user_id')
            new_user = new_info.get('sub') or new_info.get('user_id')
            if not old_user or old_user != new_user:
                raise ValueError('Conecta la misma cuenta de Google que usa Emails para no perder sus permisos.')
            if not set(old_info.get('scope', '').split()).issubset(new_info.get('scope', '').split()):
                raise ValueError('Google no conservó los permisos de Gmail. Vuelve a conectar la misma cuenta.')
        refresh = creds.refresh_token or (old_row['refresh_token'] if old_row else None)
        if not refresh:
            raise ValueError('Google no entregó un permiso renovable. Conecta Sheets de nuevo.')
        db = get_db()
        try:
            if old_row:
                db.execute('UPDATE gmail_tokens SET access_token=?, refresh_token=?, updated_at=CURRENT_TIMESTAMP '
                           'WHERE org_id=?', (creds.token, refresh, g.org_id))
            else:
                db.execute('INSERT INTO gmail_tokens(access_token, refresh_token, org_id) VALUES (?,?,?)',
                           (creds.token, refresh, g.org_id))
            db.commit()
        finally:
            db.close()
        flash('Google Sheets conectado. Ya puedes sincronizar tus prospectos.', 'success')
    except (ValueError, ps.SheetsError) as exc:
        flash(str(exc), 'danger')
    except Exception:
        flash('No se pudo conectar Google Sheets. Revisa las credenciales y vuelve a intentarlo.', 'danger')
    return redirect(url_for('prospectos.index'))
