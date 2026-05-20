import html
import logging
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

from app.api.notion_api import NotionAPI, NotionAPIError
from app.config.settings import settings
from app.core.agent import process_individual_request


logger = logging.getLogger(__name__)


def run_form_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), RequestFormHandler)
    logger.info("Formulario disponible en http://%s:%s", host, port)
    server.serve_forever()


class RequestFormHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in {"/", "/solicitudes/nueva"}:
            self.send_error(404)
            return

        try:
            patients = get_patients()
            self.respond_html(render_form(patients))
        except NotionAPIError as exc:
            self.respond_html(render_message("No se pudo cargar Notion", str(exc)), 500)

    def do_POST(self) -> None:
        if self.path != "/solicitudes":
            self.send_error(404)
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length).decode("utf-8")
        form = {key: values[0] for key, values in parse_qs(raw_body).items()}

        try:
            request_page = create_request_from_form(form)
            process_individual_request(request_page, NotionAPI())
            self.respond_html(
                render_message(
                    "Solicitud creada y evaluada",
                    "Ya puedes revisar el resultado en Notion.",
                )
            )
        except (KeyError, ValueError, NotionAPIError) as exc:
            self.respond_html(render_message("No se pudo crear la solicitud", str(exc)), 400)

    def respond_html(self, content: str, status: int = 200) -> None:
        body = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        logger.info(format, *args)


def get_patients() -> list[dict[str, str]]:
    notion = NotionAPI()
    response = notion.query_database(
        settings.DB_PATIENT_ID,
        {"page_size": 100},
        fetch_all=True,
    )
    patients = []
    for page in response.get("results", []):
        patients.append(
            {
                "id": page["id"],
                "name": get_title(page, "Nombre") or page["id"],
            }
        )
    return patients


def create_request_from_form(form: dict[str, str]) -> dict[str, Any]:
    patient_id = required(form, "patient_id")
    report = required(form, "report")
    cost = float(required(form, "cost"))
    admission_date = form.get("admission_date") or date.today().isoformat()
    urgency = form.get("urgency", "Electiva")
    request_id = form.get("request_id") or f"REQ-FORM-{date.today().strftime('%Y%m%d')}"

    properties: dict[str, Any] = {
        "Id": {"title": [{"text": {"content": request_id}}]},
        "Paciente": {"relation": [{"id": patient_id}]},
        "Informe": {"rich_text": [{"text": {"content": report}}]},
        "Fecha_Ingreso": {"date": {"start": admission_date}},
        "costo": {"number": cost},
        settings.REQUEST_STATUS_PROPERTY: {"status": {"name": settings.PENDING_STATUS}},
        settings.REQUEST_REASON_PROPERTY: {"rich_text": []},
    }
    if urgency:
        properties["Urgencia"] = {"select": {"name": urgency}}

    return NotionAPI().create_database_page(settings.DB_REQUESTS_ID, properties)


def required(form: dict[str, str], key: str) -> str:
    value = form.get(key, "").strip()
    if not value:
        raise ValueError(f"Campo requerido: {key}")
    return value


def get_title(page: dict[str, Any], property_name: str) -> str:
    prop = page.get("properties", {}).get(property_name, {})
    return "".join(item.get("plain_text", "") for item in prop.get("title", []))


def render_form(patients: list[dict[str, str]]) -> str:
    patient_options = "\n".join(
        f'<option value="{html.escape(patient["id"])}">{html.escape(patient["name"])}</option>'
        for patient in patients
    )
    today = date.today().isoformat()
    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Nueva solicitud quirurgica</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 32px; max-width: 860px; }}
    label {{ display: block; font-weight: 700; margin-top: 18px; }}
    input, select, textarea, button {{ box-sizing: border-box; font: inherit; width: 100%; margin-top: 6px; padding: 10px; }}
    textarea {{ min-height: 180px; }}
    button {{ cursor: pointer; margin-top: 24px; background: #155eef; color: white; border: 0; }}
  </style>
</head>
<body>
  <h1>Nueva solicitud quirurgica</h1>
  <form method="post" action="/solicitudes">
    <label>Paciente</label>
    <select name="patient_id" required>{patient_options}</select>

    <label>Id de solicitud</label>
    <input name="request_id" placeholder="REQ-007">

    <label>Fecha de ingreso</label>
    <input type="date" name="admission_date" value="{today}" required>

    <label>Costo estimado</label>
    <input type="number" name="cost" min="0" step="0.01" required>

    <label>Urgencia</label>
    <select name="urgency">
      <option>Emergencia</option>
      <option>Urgencia</option>
      <option>Electiva</option>
    </select>

    <label>Informe medico</label>
    <textarea name="report" required placeholder="Paciente ingresa por... Se solicita apendicectomia..."></textarea>

    <button type="submit">Crear y evaluar</button>
  </form>
</body>
</html>"""


def render_message(title: str, message: str) -> str:
    return f"""<!doctype html>
<html lang="es">
<head><meta charset="utf-8"><title>{html.escape(title)}</title></head>
<body style="font-family: Arial, sans-serif; margin: 32px;">
  <h1>{html.escape(title)}</h1>
  <p>{html.escape(message)}</p>
  <p><a href="/">Crear otra solicitud</a></p>
</body>
</html>"""
