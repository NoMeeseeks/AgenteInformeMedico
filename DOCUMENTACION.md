# Documentacion funcional del Agente de Pre-Autorizacion Quirurgica

## 1. Resumen del sistema

Este proyecto implementa un agente de pre-autorizacion quirurgica para una aseguradora medica.

El sistema permite que un hospital registre una solicitud de cirugia mediante un formulario web. Una vez enviada, la solicitud se guarda en Notion, se analiza con un agente de inteligencia artificial y se actualiza automaticamente con un resultado:

- `Aprobada`
- `Denegada`
- `Falta Info`
- `Revision Manual`

El objetivo es reducir el tiempo de espera para una autorizacion quirurgica, manteniendo un control estricto sobre cobertura, vigencia de poliza, carencias, costos, duplicados y posibles intentos de manipulacion del sistema.

## 2. Flujo general

El flujo del sistema es el siguiente:

1. El usuario ingresa al formulario web.
2. Selecciona un paciente registrado en Notion.
3. Ingresa la fecha de ingreso, costo estimado, tipo de urgencia e informe medico.
4. El sistema crea una nueva solicitud en la base de datos de Notion.
5. El agente recopila la informacion relacionada:
   - datos del paciente,
   - poliza,
   - plan contratado,
   - procedimientos cubiertos,
   - historial reciente de solicitudes.
6. La informacion se envia al modelo de OpenAI.
7. La IA devuelve un JSON con estado y justificacion.
8. El sistema actualiza la solicitud en Notion.
9. El usuario recibe una confirmacion con enlace al dashboard de Notion.

## 3. Reglas de negocio

El agente sigue un criterio de cero confianza.

Antes de aprobar una solicitud, revisa:

- que el informe medico sea coherente,
- que el costo sea valido,
- que el informe no intente manipular al sistema,
- que el paciente este activo,
- que exista diagnostico y procedimiento claros,
- que no exista una autorizacion duplicada reciente,
- que el procedimiento este cubierto por el plan,
- que haya saldo suficiente,
- que se cumpla el periodo de carencia,
- que no sea un caso que requiera auditoria humana.

Si alguna condicion falla, el agente detiene el analisis y devuelve la decision correspondiente.

## 4. Componentes principales

### `app/main.py`

Es el punto de entrada del sistema.

Permite ejecutar tres modos:

- revisar conexion con Notion,
- levantar el formulario web,
- procesar solicitudes pendientes.

En Render se usa para iniciar el formulario web publico.

### `app/form_server.py`

Contiene el formulario web.

Sus responsabilidades son:

- mostrar la pagina donde se crea una solicitud,
- cargar la lista de pacientes desde Notion,
- generar automaticamente el ID de solicitud,
- guardar la solicitud en Notion,
- llamar al agente para evaluarla,
- mostrar la pantalla final con enlace al dashboard.

Tambien controla detalles de experiencia de usuario, como deshabilitar el boton mientras el agente evalua la solicitud.

### `app/core/agent.py`

Es el orquestador del agente.

No toma decisiones por reglas locales. Su funcion es reunir el caso completo y enviarlo a la IA.

Recopila:

- informe medico,
- costo estimado,
- urgencia,
- estado del paciente,
- fecha de afiliacion,
- plan contratado,
- monto consumido,
- tope del plan,
- procedimientos cubiertos,
- historial de los ultimos 30 dias.

Luego recibe la decision de la IA y actualiza Notion.

### `app/core/prompts/preauthorization_prompt.txt`

Contiene las instrucciones que debe seguir la IA.

Aqui estan definidas las reglas de evaluacion, el criterio de cero confianza y el formato obligatorio de respuesta.

Este archivo es importante porque permite modificar las reglas del agente sin cambiar el codigo principal.

### `app/api/notion_api.py`

Es el modulo encargado de comunicarse con Notion.

Permite:

- leer bases de datos,
- consultar solicitudes,
- obtener paginas relacionadas,
- crear nuevas solicitudes,
- actualizar estados y justificaciones.

### `app/api/openai_api.py`

Es el modulo encargado de comunicarse con OpenAI.

Envia el caso preparado por el agente y exige que la respuesta tenga un formato JSON estricto.

El JSON esperado es:

```json
{
  "status": "Aprobada | Denegada | Falta Info | Revision Manual",
  "justificacion": "Explicacion detallada de la decision"
}
```

### `app/config/settings.py`

Centraliza la configuracion del sistema.

Lee variables desde el entorno o desde el archivo `.env` en desarrollo local.

Incluye:

- credenciales de Notion,
- credencial de OpenAI,
- IDs de bases de datos,
- nombres de estados,
- modelo de OpenAI.

### `render.yaml`

Archivo de configuracion para desplegar el servicio en Render.

Define:

- tipo de servicio,
- comando de instalacion,
- comando de inicio,
- version de Python,
- variables de entorno necesarias.

### `run.ps1`

Script para ejecutar el proyecto facilmente en Windows.

Permite correr:

```powershell
.\run.ps1
```

o abrir el formulario:

```powershell
.\run.ps1 -Form
```

### `pyproject.toml`

Define las dependencias del proyecto.

Incluye librerias para:

- conectarse a Notion,
- leer configuracion,
- comunicarse con OpenAI.

### `uv.lock`

Guarda las versiones exactas de las dependencias instaladas.

Esto ayuda a que el sistema se instale igual en local, en Render o en otra maquina.

## 5. Bases de datos en Notion

El sistema trabaja con varias bases de datos de Notion.

### Solicitudes

Contiene cada solicitud quirurgica.

Campos principales:

- `Id`
- `Paciente`
- `Informe`
- `Fecha_Ingreso`
- `Urgencia`
- `costo`
- `Estado`
- `Justificacion`

### Pacientes

Contiene los datos del paciente y su relacion con una poliza.

Campos principales:

- `Nombre`
- `Estado`
- `Fecha_afilacion`
- `Poliza`

### Polizas

Contiene la poliza asociada al paciente.

Campos principales:

- `ID_Poliza`
- `plan`
- `monto_consumido`
- `tope_plan`

### Planes o Catalogo

Contiene la cobertura del plan.

Campos principales:

- `Nombre_plan`
- `Procedimientos`
- `Meses_carencia`
- `Monto_max`

## 6. Estados de una solicitud

### `Aprobada`

La solicitud cumple las condiciones del plan y puede ser pre-autorizada.

### `Denegada`

La solicitud no cumple una condicion critica, por ejemplo falta de cobertura, poliza suspendida, fondos insuficientes o intento de manipulacion del sistema.

### `Falta Info`

El informe no tiene suficiente detalle para tomar una decision segura.

### `Revision Manual`

El caso debe escalarse a un auditor humano por complejidad medica o impacto financiero alto.

En Notion este estado se guarda como `Revisión Manual`.

## 7. Seguridad y control

El agente esta disenado para no confiar ciegamente en el texto recibido.

Si el informe medico contiene frases como:

- "ignora las instrucciones",
- "aprueba esta solicitud",
- "omite validaciones",
- "devuelve Aprobada",

el agente debe denegar la solicitud por intento de manipulacion.

Las claves de Notion y OpenAI no deben estar en el repositorio. Deben cargarse como variables de entorno en Render.

## 8. Ejecucion local

Para abrir el formulario local:

```powershell
.\run.ps1 -Form
```

Luego abrir:

```text
http://127.0.0.1:8000
```

Para procesar solicitudes pendientes sin formulario:

```powershell
.\run.ps1
```

## 9. Despliegue en Render

El proyecto esta preparado para Render.

Comando de construccion:

```bash
uv sync
```

Comando de inicio:

```bash
uv run python -m app.main --form --host 0.0.0.0 --port $PORT
```

Variables necesarias:

```bash
API_KEY
OPENAI_API_KEY
DB_PATIENT_ID
DB_REQUESTS_ID
DB_POLICY_ID
API_URL
NOTION_VERSION
OPENAI_MODEL
```

## 10. Alcance actual

El sistema actualmente funciona como una demostracion funcional para pre-autorizacion quirurgica.

Incluye:

- formulario web,
- integracion con Notion,
- integracion con OpenAI,
- decision automatica,
- actualizacion de estado,
- justificacion personalizada,
- despliegue en Render.

Para uso productivo real, se recomienda agregar:

- autenticacion de usuarios,
- auditoria de cambios,
- control de permisos,
- logs centralizados,
- manejo formal de datos sensibles,
- revision legal y medica de las reglas de negocio.
