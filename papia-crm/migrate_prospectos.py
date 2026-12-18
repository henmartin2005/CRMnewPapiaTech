"""Idempotent Nuevos prospectos migration: python migrate_prospectos.py.

Tablas:
- prospect_sheets   hojas de Google Sheets que alimentan la pestaña (auto o pegadas a mano).
- prospect_rows     copia de las filas de cada hoja (se reemplaza en cada sincronización).
- prospect_status   lo que marcas en el CRM (Enviado), por teléfono o negocio, para que
                    sobreviva a las sincronizaciones y al orden de las filas en la hoja.
"""
from database import get_db


def migrate():
    db = get_db()
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS prospect_sheets (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id       INTEGER NOT NULL REFERENCES organizations(id),
            sheet_id     TEXT NOT NULL,
            titulo       TEXT NOT NULL DEFAULT '',
            origen       TEXT NOT NULL DEFAULT 'auto' CHECK (origen IN ('auto','manual')),
            activa       INTEGER NOT NULL DEFAULT 1,
            filas        INTEGER NOT NULL DEFAULT 0,
            ultima_sync  TEXT,
            error        TEXT,
            creado_el    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(org_id, sheet_id)
        );

        CREATE TABLE IF NOT EXISTS prospect_rows (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id          INTEGER NOT NULL REFERENCES organizations(id),
            sheet_id        TEXT NOT NULL,
            fila            INTEGER NOT NULL,
            clave           TEXT NOT NULL,
            nicho           TEXT NOT NULL DEFAULT '',
            negocio         TEXT NOT NULL DEFAULT '',
            zona            TEXT NOT NULL DEFAULT '',
            whatsapp        TEXT NOT NULL DEFAULT '',
            wa_verificado   TEXT NOT NULL DEFAULT '',
            sitio_web       TEXT NOT NULL DEFAULT '',
            ofrecer         TEXT NOT NULL DEFAULT '',
            mensaje         TEXT NOT NULL DEFAULT '',
            enviado_hoja    INTEGER NOT NULL DEFAULT 0,
            visto_el        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(org_id, sheet_id, fila)
        );
        CREATE INDEX IF NOT EXISTS prospect_rows_org ON prospect_rows(org_id, clave);

        CREATE TABLE IF NOT EXISTS prospect_status (
            org_id      INTEGER NOT NULL REFERENCES organizations(id),
            clave       TEXT NOT NULL,
            enviado     INTEGER NOT NULL DEFAULT 0,
            enviado_el  TEXT,
            primera_vez TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (org_id, clave)
        );
        """)
        db.commit()
    finally:
        db.close()


if __name__ == '__main__':
    migrate()
    print('Tablas de Nuevos prospectos listas.')
