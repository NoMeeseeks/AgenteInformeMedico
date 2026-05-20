# Agente de preaprobacion de cirugias

Procesa solicitudes pendientes desde Notion, cruza informe medico, poliza y catalogo de procedimientos, y actualiza la solicitud con una decision:

- `Aprobada`
- `Falta Info`
- `Denegada`

## Configuracion

Variables requeridas en `.env`:

```bash
API_KEY=secret_...
DB_PATIENT_ID=...
DB_REQUESTS_ID=...
DB_POLICY_ID=...
```

Variables opcionales:

```bash
API_URL=https://api.notion.com/v1
NOTION_VERSION=2022-06-28
REQUEST_STATUS_PROPERTY=Estado
REQUEST_REASON_PROPERTY=Observaciones
PENDING_STATUS=Pendiente
PREAPPROVED_STATUS=Aprobada
MISSING_DOCS_STATUS=Falta Info
REJECTED_STATUS=Denegada
```

## Running

Verificar conexion y estructura de Notion:

```bash
uv run python -m app.main --check-notion
```

Ejecutar el agente:

```bash
uv run python -m app.main
```

En Windows tambien puedes usar:

```powershell
.\run.ps1 -CheckNotion
.\run.ps1
```

## Campos esperados

El agente soporta varios nombres comunes para evitar romperse por acentos o pequenas variaciones. Los principales son:

- Solicitudes: `Estado`, `Paciente`, `Informe`, `Fecha_Ingreso`, `costo`, `Justificacion`.
- Pacientes: `Poliza`, `Fecha_afilacion`.
- Polizas: `plan`, `tope_plan`, `monto_consumido`.
- Catalogo/planes: `Procedimientos`, `Meses_carencia`, `Monto_max`.

La integracion de Notion debe estar compartida con las cuatro bases.
