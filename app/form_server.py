import html
import logging
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

from app.api.notion_api import NotionAPI, NotionAPIError
from app.config.settings import settings
from app.core.agent import process_individual_request


logger = logging.getLogger(__name__)

NOTION_DASHBOARD = "https://www.notion.so/Dashboard-M-dico-HackIAthon-3664f7fa443e80e7970cfb617a27f13c"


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
            self.respond_html(render_message("error", "No se pudo cargar Notion", str(exc)), 500)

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
            req_id = get_title(request_page, "Id") or "solicitud"
            self.respond_html(render_message("success", "Solicitud creada y evaluada", req_id))
        except (KeyError, ValueError, NotionAPIError) as exc:
            self.respond_html(render_message("error", "No se pudo crear la solicitud", str(exc)), 400)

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
    response = notion.query_database(settings.DB_PATIENT_ID, {"page_size": 100}, fetch_all=True)
    patients = []
    for page in response.get("results", []):
        patients.append({"id": page["id"], "name": get_title(page, "Nombre") or page["id"]})
    return patients


def create_request_from_form(form: dict[str, str]) -> dict[str, Any]:
    patient_id = required(form, "patient_id")
    report = required(form, "report")
    cost = float(required(form, "cost"))
    admission_date = form.get("admission_date") or date.today().isoformat()
    urgency = form.get("urgency", "Electiva")
    request_id = generate_request_id()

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


def generate_request_id() -> str:
    return f"REQ-{datetime.now().strftime('%Y%m%d-%H%M%S')}"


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
        f'<option value="{html.escape(p["id"])}">{html.escape(p["name"])}</option>'
        for p in patients
    )
    today = date.today().isoformat()
    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Pre-Autorización Quirúrgica</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@300;400;500;600&family=DM+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}

    :root {{
      --navy-mid: #132033;
      --navy-ui:  #1a2d45;
      --border:   #243a55;
      --blue:     #3b82f6;
      --blue-dim: rgba(59,130,246,0.12);
      --blue-border: rgba(59,130,246,0.4);
      --text:     #e2eaf4;
      --muted:    #7b93b0;
      --label:    #a8c0d6;
      --success:  #22c55e;
      --danger:   #ef4444;
      --mono:     'DM Mono', monospace;
      --sans:     'DM Sans', sans-serif;
    }}

    html, body {{
      min-height: 100vh;
      color: var(--text);
      font-family: var(--sans);
      font-size: 15px;
      line-height: 1.6;
    }}

    /* topbar */
    .topbar {{
      background: var(--navy-mid);
      border-bottom: 1px solid var(--border);
      padding: 0 2rem;
      height: 52px;
      display: flex;
      align-items: center;
      gap: 12px;
      position: sticky;
      top: 0;
      z-index: 10;
    }}
    .topbar-pulse {{
      width: 7px; height: 7px;
      border-radius: 50%;
      background: var(--success);
      animation: pulse 2s ease-in-out infinite;
    }}
    @keyframes pulse {{
      0%,100% {{ box-shadow: 0 0 0 3px rgba(34,197,94,0.2); }}
      50%      {{ box-shadow: 0 0 0 6px rgba(34,197,94,0.06); }}
    }}
    .topbar-brand {{
      font-size: 13px; font-weight: 500;
      letter-spacing: 0.08em; text-transform: uppercase;
      color: var(--label);
    }}
    .topbar-sep {{ margin-left: auto; }}
    .topbar-tag {{
      font-family: var(--mono); font-size: 11px;
      color: var(--muted);
      background: var(--navy-ui);
      border: 1px solid var(--border);
      padding: 3px 9px; border-radius: 4px;
    }}

    /* layout */
    .page {{
      max-width: 780px;
      margin: 0 auto;
      padding: 3rem 2rem 5rem;
    }}

    /* header */
    .section-header {{ margin-bottom: 2.5rem; }}
    .kicker {{
      font-family: var(--mono);
      font-size: 11px; letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--blue);
      margin-bottom: 10px;
    }}
    h1 {{
      font-size: clamp(22px, 3vw, 30px);
      font-weight: 300; letter-spacing: -0.02em; line-height: 1.2;
      color: var(--text);
    }}
    h1 strong {{ font-weight: 600; color: var(--blue); }}
    .subtitle {{ margin-top: 8px; font-size: 14px; color: var(--muted); max-width: 520px; }}

    /* section dividers */
    .section-divider {{
      display: flex; align-items: center; gap: 12px;
      margin: 2rem 0 1.25rem;
    }}
    .section-divider span {{
      font-size: 11px; font-weight: 500;
      letter-spacing: 0.12em; text-transform: uppercase;
      color: var(--blue); white-space: nowrap;
    }}
    .section-divider::before, .section-divider::after {{
      content: ''; flex: 1; height: 1px;
      background: var(--blue-border);
    }}

    /* field grids */
    .grid-2 {{
      display: grid; grid-template-columns: 1fr 1fr;
      gap: 0; background: #fff;
      border: 1px solid var(--blue-border);
      border-radius: 10px; overflow: hidden;
      margin-bottom: 1px;
    }}
    .grid-2 .field {{ border-right: 1px solid var(--blue-border); }}
    .grid-2 .field:last-child {{ border-right: none; }}
    .grid-1 {{
      display: grid; grid-template-columns: 1fr;
      gap: 0; background: #fff;
      border: 1px solid var(--blue-border);
      border-top: none; overflow: hidden;
    }}
    .grid-1:last-of-type {{ border-radius: 0 0 10px 10px; }}

    /* fields */
    .field {{
      background: transparent;
      padding: 1rem 1.25rem;
      display: flex; flex-direction: column; gap: 6px;
    }}

    .field-label {{
      font-size: 11px; font-weight: 500;
      letter-spacing: 0.1em; text-transform: uppercase;
      color: var(--blue);
      display: flex; align-items: center; gap: 5px;
    }}
    .req {{ color: var(--blue); font-size: 14px; line-height: 1; opacity: 0.7; }}

    /* inputs */
    .input-wrap {{
      background: rgba(255,255,255,0.06);
      border: 1px solid var(--blue-border);
      border-radius: 6px;
      padding: 7px 10px;
      display: flex; align-items: center; gap: 6px;
      transition: border-color 0.15s, background 0.15s;
    }}
    .input-wrap:focus-within {{
      border-color: var(--blue);
      background: rgba(59,130,246,0.08);
    }}
    input, select, textarea {{
      background: transparent; border: none; outline: none;
      color: #1a1a2e; font-family: var(--sans);
      font-size: 14px; font-weight: 400; width: 100%;
      appearance: none; -webkit-appearance: none;
    }}
    input::placeholder, textarea::placeholder {{ color: #aaa; font-weight: 300; }}
    input[type="date"]::-webkit-calendar-picker-indicator {{
      filter: invert(0.5) sepia(1) hue-rotate(180deg); cursor: pointer;
    }}
    .mono-input {{ font-family: var(--mono); font-size: 13px; }}
    .cost-prefix {{ font-family: var(--mono); font-size: 12px; color: #aaa; flex-shrink: 0; }}
    select option {{ background: #fff; color: #1a1a2e; }}
    textarea {{ resize: vertical; min-height: 150px; line-height: 1.7; }}

    /* urgency pills */
    .urgency-group {{ display: flex; gap: 8px; flex-wrap: wrap; }}
    .urgency-group input[type="radio"] {{ display: none; }}
    .urgency-label {{
      cursor: pointer; font-size: 12px; font-weight: 500;
      letter-spacing: 0.06em; text-transform: uppercase;
      padding: 5px 13px; border-radius: 4px;
      border: 1px solid var(--border);
      color: var(--muted); transition: all 0.15s; user-select: none;
    }}
    .urgency-group input[value="Emergencia"]:checked + .urgency-label {{
      border-color: var(--danger); color: var(--danger); background: rgba(239,68,68,0.1);
    }}
    .urgency-group input[value="Electiva"]:checked + .urgency-label {{
      border-color: var(--blue); color: var(--blue); background: var(--blue-dim);
    }}
    .urgency-label:hover {{ border-color: var(--label); color: var(--text); }}

    /* submit */
    .submit-area {{ margin-top: 2rem; display: flex; align-items: center; gap: 16px; }}
    .btn-submit {{
      cursor: pointer; font-family: var(--sans);
      font-size: 14px; font-weight: 500; letter-spacing: 0.03em;
      color: #fff; background: var(--blue); border: none;
      padding: 0 28px; height: 44px; border-radius: 7px;
      display: inline-flex; align-items: center; gap: 8px;
      transition: opacity 0.15s, transform 0.1s;
    }}
    .btn-submit:hover {{ opacity: 0.85; }}
    .btn-submit:active {{ transform: scale(0.98); }}
    .btn-submit[disabled] {{ cursor: wait; opacity: 0.65; transform: none; }}
    .btn-submit svg {{ width: 15px; height: 15px; }}
    .submit-note {{ font-size: 12px; color: var(--muted); line-height: 1.6; }}
    .evaluating-message {{
      display: none;
      margin-top: 14px;
      font-family: var(--mono);
      font-size: 13px;
      color: var(--blue);
    }}
    .evaluating-message.active {{ display: block; }}

    @media (max-width: 580px) {{
      .grid-2 {{ grid-template-columns: 1fr; }}
      .page {{ padding: 2rem 1rem 4rem; }}
    }}
  </style>
</head>
<body>

  <div class="topbar">
    <div class="topbar-pulse"></div>
    <span class="topbar-brand">AgenteMed · Pre-Autorización</span>
    <span class="topbar-sep"></span>
    <span class="topbar-tag">IA activa</span>
  </div>

  <div class="page">
    <div class="section-header">
      <p class="kicker">Sistema de autorización quirúrgica</p>
      <h1><strong>Nueva solicitud</strong> de procedimiento</h1>
      <p class="subtitle">El agente analizará cobertura, carencias y requisitos en tiempo real, emitiendo una preaprobación automática.</p>
    </div>

    <form id="request-form" method="post" action="/solicitudes" autocomplete="off">

      <div class="section-divider"><span>Identificación</span></div>
      <div class="grid-1" style="border-radius: 10px;">
        <div class="field">
          <div class="field-label">Paciente <span class="req">*</span></div>
          <div class="input-wrap">
            <select name="patient_id" required>{patient_options}</select>
          </div>
        </div>
      </div>

      <div class="section-divider"><span>Procedimiento</span></div>
      <div class="grid-2">
        <div class="field">
          <div class="field-label">Fecha de ingreso <span class="req">*</span></div>
          <div class="input-wrap">
            <input type="date" name="admission_date" value="{today}" required>
          </div>
        </div>
        <div class="field">
          <div class="field-label">Costo estimado <span class="req">*</span></div>
          <div class="input-wrap">
            <span class="cost-prefix">USD</span>
            <input type="number" name="cost" min="0" step="0.01" placeholder="0.00" required>
          </div>
        </div>
      </div>
      <div class="grid-1">
        <div class="field">
          <div class="field-label">Nivel de urgencia</div>
          <div class="urgency-group">
            <input type="radio" name="urgency" id="urg-em" value="Emergencia">
            <label class="urgency-label" for="urg-em">Emergencia</label>
            <input type="radio" name="urgency" id="urg-el" value="Electiva" checked>
            <label class="urgency-label" for="urg-el">Electiva</label>
          </div>
        </div>
      </div>

      <div class="section-divider"><span>Informe médico</span></div>
      <div class="grid-1" style="border-radius: 0 0 10px 10px;">
        <div class="field">
          <div class="field-label">Descripción clínica <span class="req">*</span></div>
          <div class="input-wrap" style="align-items: flex-start;">
            <textarea name="report" required placeholder="Paciente ingresa por... Se solicita apendicectomía laparoscópica... Diagnóstico CIE-10..."></textarea>
          </div>
        </div>
      </div>

      <div class="submit-area">
        <button id="submit-button" type="submit" class="btn-submit">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/>
          </svg>
          Crear y evaluar
        </button>
        <p class="submit-note">El agente procesará la solicitud y publicará<br>el resultado en Notion en segundos.</p>
      </div>
      <p id="evaluating-message" class="evaluating-message">El agente esta evaluando la solicitud...</p>

    </form>
  </div>

  <script>
    const form = document.getElementById('request-form');
    const button = document.getElementById('submit-button');
    const message = document.getElementById('evaluating-message');

    form.addEventListener('submit', () => {{
      button.disabled = true;
      button.innerHTML = 'Evaluando...';
      message.classList.add('active');
    }});
  </script>

</body>
</html>"""


def render_message(status: str, title: str, detail: str) -> str:
    escaped_title = html.escape(title)
    escaped_detail = html.escape(detail)
    is_success = status == "success"

    if is_success:
        icon_color = "#22c55e"
        icon_bg = "rgba(34,197,94,0.12)"
        icon_border = "rgba(34,197,94,0.3)"
        icon_path = '<path d="M20 6L9 17l-5-5"/>'
        badge_color = "#22c55e"
        badge_bg = "rgba(34,197,94,0.1)"
        badge_text = "Procesado correctamente"
        detail_label = f'Solicitud <code style="font-family:DM Mono,monospace;font-size:13px;color:#3b82f6;">{escaped_detail}</code> enviada al agente.'
        show_notion = True
    else:
        icon_color = "#ef4444"
        icon_bg = "rgba(239,68,68,0.12)"
        icon_border = "rgba(239,68,68,0.3)"
        icon_path = '<path d="M18 6L6 18M6 6l12 12"/>'
        badge_color = "#ef4444"
        badge_bg = "rgba(239,68,68,0.1)"
        badge_text = "Error al procesar"
        detail_label = f'<span style="color:#7b93b0;">{escaped_detail}</span>'
        show_notion = False

    notion_block = f"""
    <div style="margin-top:24px;padding:16px 20px;background:rgba(59,130,246,0.08);border:1px solid rgba(59,130,246,0.25);border-radius:8px;text-align:left;">
      <p style="font-size:12px;font-weight:500;letter-spacing:0.08em;text-transform:uppercase;color:#3b82f6;margin-bottom:8px;">Ver resultado en Notion</p>
      <p style="font-size:13px;color:#a8c0d6;line-height:1.6;margin-bottom:12px;">
        El agente publicó el análisis de cobertura, carencias y la preaprobación en el dashboard médico.
      </p>
      <a href="{NOTION_DASHBOARD}" target="_blank" style="display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:500;color:#fff;background:#3b82f6;text-decoration:none;padding:8px 16px;border-radius:6px;transition:opacity 0.15s;">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
        Abrir Dashboard Médico
      </a>
    </div>
    """ if show_notion else ""

    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escaped_title}</title>
  <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@300;400;500;600&family=DM+Mono:wght@400&display=swap" rel="stylesheet">
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      min-height: 100vh;
      font-family: 'DM Sans', sans-serif; color: #e2eaf4;
      display: flex; align-items: center; justify-content: center;
    }}
    .card {{
      background: #132033;
      border: 1px solid rgba(59,130,246,0.25);
      border-radius: 14px; padding: 36px;
      max-width: 480px; width: 100%; margin: 2rem;
    }}
    .icon {{
      width: 48px; height: 48px; border-radius: 50%;
      background: {icon_bg}; border: 1px solid {icon_border};
      display: flex; align-items: center; justify-content: center;
      margin-bottom: 20px;
    }}
    .icon svg {{ width: 20px; height: 20px; stroke: {icon_color}; fill: none; stroke-width: 2.5; stroke-linecap: round; }}
    .badge {{
      display: inline-flex; align-items: center; gap: 5px;
      font-size: 11px; font-weight: 500; letter-spacing: 0.07em; text-transform: uppercase;
      color: {badge_color}; background: {badge_bg};
      border: 1px solid {badge_color}40;
      padding: 3px 10px; border-radius: 20px;
      margin-bottom: 12px;
    }}
    .badge-dot {{ width: 5px; height: 5px; border-radius: 50%; background: {badge_color}; }}
    h1 {{ font-size: 19px; font-weight: 500; letter-spacing: -0.02em; margin-bottom: 8px; }}
    .detail {{ font-size: 13px; color: #7b93b0; line-height: 1.6; }}
    .divider {{ height: 1px; background: rgba(59,130,246,0.15); margin: 20px 0; }}
    .back {{
      display: inline-flex; align-items: center; gap: 6px;
      font-size: 13px; font-weight: 400; color: #7b93b0;
      text-decoration: none; margin-top: 20px;
      transition: color 0.15s;
    }}
    .back:hover {{ color: #e2eaf4; }}
    .back svg {{ width: 13px; height: 13px; stroke: currentColor; fill: none; stroke-width: 2; stroke-linecap: round; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="icon"><svg viewBox="0 0 24 24">{icon_path}</svg></div>
    <div class="badge"><span class="badge-dot"></span>{badge_text}</div>
    <h1>{escaped_title}</h1>
    <p class="detail">{detail_label}</p>
    {notion_block}
    <div class="divider"></div>
    <a class="back" href="/">
      <svg viewBox="0 0 24 24"><polyline points="15 18 9 12 15 6"/></svg>
      Crear otra solicitud
    </a>
  </div>
</body>
</html>"""
