# Agente de preaprobacion de cirugias

Procesa solicitudes desde un formulario local o desde Notion, reune informe medico, paciente, poliza, plan e historial, y envia el caso a OpenAI para que la IA emita una decision en JSON estricto.

Estados posibles:

- `Aprobada`
- `Falta Info`
- `Revision Manual` en JSON, guardado como `Revisión Manual` en Notion
- `Denegada`

## Configuracion

Variables requeridas en `.env`:

```bash
API_KEY=secret_de_notion
DB_PATIENT_ID=...
DB_REQUESTS_ID=...
DB_POLICY_ID=...
OPENAI_API_KEY=sk-...
```

Variables opcionales:

```bash
API_URL=https://api.notion.com/v1
NOTION_VERSION=2022-06-28
OPENAI_MODEL=gpt-5
REQUEST_STATUS_PROPERTY=Estado
REQUEST_REASON_PROPERTY=Justificacion
PENDING_STATUS=Pendiente
PREAPPROVED_STATUS=Aprobada
MISSING_DOCS_STATUS=Falta Info
REJECTED_STATUS=Denegada
REVIEW_STATUS=Revision Manual
NOTION_REVIEW_STATUS=Revisión Manual
```

El prompt estricto de la IA esta en:

```text
app/core/prompts/preauthorization_prompt.txt
```

## Running

Verificar conexion y estructura de Notion:

```powershell
.\run.ps1 -CheckNotion
```

Ejecutar solicitudes pendientes:

```powershell
.\run.ps1
```

Abrir formulario local para crear y evaluar solicitudes:

```powershell
.\run.ps1 -Form
```

Luego entra a `http://127.0.0.1:8000`.

## Deploy en Render

1. Sube este proyecto a GitHub.
2. En Render crea un `New > Web Service` conectado al repositorio.
3. Usa estos comandos si no usas `render.yaml`:

```bash
Build Command: uv sync
Start Command: uv run python -m app.main --form --host 0.0.0.0 --port $PORT
```

4. Agrega estas variables de entorno en Render:

```bash
API_KEY=secret_de_notion
OPENAI_API_KEY=sk-...
DB_PATIENT_ID=...
DB_REQUESTS_ID=...
DB_POLICY_ID=...
API_URL=https://api.notion.com/v1
NOTION_VERSION=2022-06-28
OPENAI_MODEL=gpt-5
```

El archivo `render.yaml` ya trae la configuracion base para Blueprint, pero las claves secretas deben cargarse en Render, no en GitHub.

## Campos esperados

- Solicitudes: `Estado`, `Paciente`, `Informe`, `Fecha_Ingreso`, `costo`, `Urgencia`, `Justificacion`.
- Pacientes: `Estado`, `Poliza`, `Fecha_afilacion`.
- Polizas: `plan`, `tope_plan`, `monto_consumido`.
- Catalogo/planes: `Nombre_plan`, `Procedimientos`, `Meses_carencia`, `Monto_max`.

La integracion de Notion debe estar compartida con las bases usadas.
