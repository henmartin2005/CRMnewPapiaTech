# Nuevos prospectos · tus hojas de Google Sheets dentro del CRM

Pestaña nueva en **Operación → Nuevos prospectos** (solo admin y superadmin).

## Qué hace

- Junta en una sola tabla todas las hojas de Google Sheets cuyo nombre empieza con
  **"Prospectos PapiaTech"** (la de todos, la parte 2 y la que se crea cada lunes). Las nuevas se
  agregan solas. También puedes pegar el enlace de cualquier otra hoja en **Hojas**.
- Columnas: Enviado, Nicho, Negocio, Zona, WhatsApp, WhatsApp verificado, Sitio web, Ofrecer y
  Mensaje para WhatsApp (se leen por el nombre de la fila 1, en cualquier orden).
- Filtros por nicho, zona, hoja y estado (Por escribir / Enviados / Todos) y búsqueda.
- Casilla **Enviado** que se guarda en el CRM. Si la hoja ya trae la casilla marcada, también cuenta.
- Botón de WhatsApp que abre `wa.me` con el mensaje ya escrito, y botón para copiar el mensaje.
- Si un negocio sale en dos hojas (mismo teléfono), aparece una sola vez con los datos de la hoja más nueva.
- Etiqueta **Nuevo** en los que llegaron desde tu última visita, y badge en el menú con los que faltan por escribir.
- Solo lee: el CRM nunca cambia tus hojas.

## Instalar en PythonAnywhere

Haz copia de `papia-crm/papia_crm.db` antes de migrar.

```bash
git fetch origin && git switch feature/nuevos-prospectos   # o main, una vez fusionado
cd papia-crm
python migrate_prospectos.py      # idempotente; también corre al arrancar Flask
python -m unittest discover -s tests -v
```

Pulsa **Reload** en la pestaña Web de `datos.papiatech.com`. No hay dependencias nuevas.

## Conectar Google Sheets (una vez)

1. En Google Cloud (proyecto del CRM) habilita **Google Sheets API** (Drive API ya está por Videos).
2. En la pantalla de consentimiento OAuth agrega los permisos
   `https://www.googleapis.com/auth/spreadsheets.readonly` y
   `https://www.googleapis.com/auth/drive.metadata.readonly`.
3. En Credenciales → tu cliente OAuth, agrega la URI de redirección
   `https://datos.papiatech.com/prospectos/oauth2callback`.
4. Abre **Nuevos prospectos → Conectar** y entra con la misma cuenta de Google de Emails.
   Se suma a los permisos de Gmail, Calendar y Drive; no los reemplaza.

## Sincronización

- Al abrir la pestaña, si pasaron más de 15 minutos desde la última lectura, se vuelve a leer todo.
- Botón **Sincronizar** para leer al momento.
- Opcional: tarea programada en PythonAnywhere (lunes 9:00 AM Miami) para tener lista la hoja del lunes:

```bash
cd ~/CRMnewPapiaTech/papia-crm && ../.venv/bin/python sync_prospectos.py
```

### Variable de entorno (.env), opcional

| Variable | Para qué |
|---|---|
| `PROSPECT_SHEETS_PREFIX` | Inicio del nombre de las hojas que se agregan solas. Por defecto `Prospectos PapiaTech`. |
