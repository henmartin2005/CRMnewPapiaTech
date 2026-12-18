"""Run from papia-crm: python -m unittest discover -s tests -v. Sin llamadas externas."""
import os
import tempfile
import unittest
from unittest.mock import patch

import database

_tmp = tempfile.TemporaryDirectory()

HEADER = ['Enviado', 'Nicho', 'Negocio', 'Zona', 'WhatsApp', 'WhatsApp verificado', 'Sitio web',
          'Ofrecer', 'Mensaje para WhatsApp']
SHEET_A = 'A' * 44
SHEET_B = 'B' * 44


class ProspectosTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        database.DATABASE = os.path.join(_tmp.name, 'prospectos.db')
        from app import app
        from migrate_videos import migrate as mv
        from migrate_demos import migrate as md
        from migrate_prospectos import migrate
        database.init_db(); mv(); md(); migrate(); migrate()   # todas, para no romper otros tests
        cls.app = app

    def setUp(self):
        self.app.config.update(TESTING=True)
        self.browser = self.app.test_client()
        with self.browser.session_transaction() as s:
            s.update(logged_in=True, user_role='admin', org_id=1, user_id=1, prospectos_csrf='csrf')
        db = database.get_db()
        for t in ('prospect_rows', 'prospect_sheets', 'prospect_status'):
            db.execute(f'DELETE FROM {t}')
        db.commit(); db.close()

    def q(self, sql, params=(), one=False):
        db = database.get_db()
        try:
            cur = db.execute(sql, params)
            return cur.fetchone() if one else cur.fetchall()
        finally:
            db.close()

    def fake_sync(self):
        from services import prospect_sheets as ps
        files = [{'id': SHEET_B, 'name': 'Prospectos PapiaTech - lunes 21 dic'},
                 {'id': SHEET_A, 'name': 'Prospectos PapiaTech - WhatsApp (todos)'},
                 {'id': 'C' * 44, 'name': 'Otra hoja Prospectos PapiaTech'}]
        sheets = {
            SHEET_A: ('Prospectos PapiaTech - WhatsApp (todos)', ps.parse_values([HEADER,
                ['', 'Grooming', 'Nadia Mobile Grooming', 'Hialeah', '786-258-6999', 'Probable', 'No', 'Ambos', 'Hola Nadia & equipo'],
                ['TRUE', 'Limpieza', 'Mary Cleaner', 'Hialeah', '(786) 262-7586', '', '', 'Web', 'Hola Mary'],
                [], ['', 'Barbería', 'Sin teléfono', 'Doral']])),
            SHEET_B: ('Prospectos PapiaTech - lunes 21 dic', ps.parse_values([HEADER,
                ['', 'Grooming', 'Nadia Mobile Grooming', 'Hialeah', '+1 786 258 6999', '', '', 'Ambos', 'Hola de nuevo']])),
        }
        with patch.object(ps, 'credentials', return_value=object()), \
             patch.object(ps, 'discover', side_effect=lambda c: [f for f in files if ps._norm(f['name']).startswith('prospectos papiatech')]), \
             patch.object(ps, 'read_sheet', side_effect=lambda c, sid: sheets[sid]):
            with self.app.test_request_context():
                from flask import g
                g.org_id = 1
                return ps.sync(org_id=1)

    def test_parse_and_helpers(self):
        from services import prospect_sheets as ps
        rows = ps.parse_values([HEADER, ['TRUE', 'X', 'Biz', 'Z', '305-111-2222', '', '', '', 'Hola']])
        self.assertEqual(rows[0]['negocio'], 'Biz'); self.assertEqual(rows[0]['enviado_hoja'], 1)
        self.assertEqual(rows[0]['fila'], 2)
        self.assertEqual(ps.wa_number('786-258-6999'), '17862586999')
        self.assertEqual(ps.sheet_id_from(f'https://docs.google.com/spreadsheets/d/{SHEET_A}/edit#gid=0'), SHEET_A)
        self.assertIsNone(ps.sheet_id_from('https://evil.example/x'))
        with self.assertRaises(ps.SheetsError):
            ps.parse_values([['Foo', 'Bar'], ['1', '2']])

    def test_sync_dedupes_and_lists(self):
        result = self.fake_sync()
        self.assertEqual(result['hojas'], 2)  # la "Otra hoja…" no empieza con el prefijo
        with patch('services.prospect_sheets.credentials', return_value=object()), \
             patch('services.prospect_sheets.is_stale', return_value=False):
            r = self.browser.get('/prospectos/?estado=todos')
        html = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200, html[:300])
        self.assertEqual(html.count('Nadia Mobile Grooming</strong>'), 1)   # misma persona en 2 hojas
        self.assertIn('Hola de nuevo', html)                                # gana la hoja más nueva
        self.assertIn('https://wa.me/17862586999?text=Hola%20de%20nuevo', html)
        self.assertIn('Sin teléfono', html)
        self.assertIn('Nuevos prospectos', html)

    def test_toggle_sent_and_pending_badge(self):
        from routes.prospectos import pending_count
        self.fake_sync()
        self.assertEqual(pending_count(1), 2)  # Mary ya viene marcada en la hoja
        r = self.browser.post('/prospectos/enviado', json={'clave': 'tel:7862586999', 'enviado': True},
                              headers={'X-CSRF': 'csrf'})
        self.assertEqual(r.get_json()['pendientes'], 1)
        self.fake_sync()  # sobrevive a otra sincronización
        self.assertEqual(pending_count(1), 1)
        r = self.browser.post('/prospectos/enviado', json={'clave': 'tel:7862586999', 'enviado': True},
                              headers={'X-CSRF': 'bad'})
        self.assertEqual(r.status_code, 400)
        r = self.browser.post('/prospectos/enviado', json={'clave': 'tel:0000000000', 'enviado': True},
                              headers={'X-CSRF': 'csrf'})
        self.assertEqual(r.status_code, 404)

    def test_non_admin_blocked_and_not_connected(self):
        with self.browser.session_transaction() as s:
            s['user_role'] = 'user'
        self.assertEqual(self.browser.get('/prospectos/').status_code, 403)
        with self.browser.session_transaction() as s:
            s['user_role'] = 'admin'
        r = self.browser.get('/prospectos/')
        self.assertIn('Conecta Google Sheets', r.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
