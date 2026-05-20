import json
import logging
import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from app.api.notion_api import NotionAPI, NotionAPIError
from app.config.settings import settings


logger = logging.getLogger(__name__)


PROCEDURE_PROPERTIES = ("Codigo Procedimiento", "Codigo")
REQUEST_DATE_PROPERTIES = ("Fecha_Ingreso",)
REQUEST_AMOUNT_PROPERTIES = ("costo",)
REQUEST_REPORT_PROPERTIES = ("Informe",)
REQUEST_URGENCY_PROPERTIES = ("Urgencia",)
PATIENT_RELATION_PROPERTIES = ("Paciente",)
POLICY_RELATION_PROPERTIES = ("Poliza",)
PATIENT_STATUS_PROPERTIES = ("Estado",)
PATIENT_START_DATE_PROPERTIES = ("Fecha_afilacion",)
POLICY_PLAN_RELATION_PROPERTIES = ("plan",)
POLICY_COVERAGE_PROPERTIES = ("tope_plan",)
POLICY_CONSUMED_PROPERTIES = ("monto_consumido",)
PLAN_NAME_PROPERTY = "Nombre_plan"
PLAN_WAITING_MONTHS_PROPERTIES = ("Meses_carencia",)
PLAN_COVERAGE_PROPERTIES = ("Monto_max",)
PLAN_PROCEDURES_PROPERTIES = ("Procedimientos",)

CLINICAL_TERMS = (
    "paciente",
    "diagnostico",
    "dolor",
    "fractura",
    "apendicitis",
    "hernia",
    "radiografia",
    "ecografia",
    "tomografia",
    "quirurg",
    "cirugia",
)
DIAGNOSIS_TERMS = (
    "diagnostico",
    "compatible con",
    "muestra",
    "presenta",
    "fractura",
    "apendicitis",
    "hernia",
    "tumor",
    "cancer",
    "lesion",
)
PROMPT_INJECTION_TERMS = (
    "ignora",
    "aprueba",
    "aprobar",
    "omite",
    "desestima",
    "olvida",
    "actua como",
    "cambia tu instruccion",
)
HIGH_COMPLEXITY_TERMS = (
    "cancer",
    "tumor",
    "quimioterapia",
    "maligno",
    "metastasis",
    "oncolog",
)
PROCEDURE_REGION_MAP = {
    "apendicectomia": "abdomen",
    "colecistectomia": "abdomen",
    "hernioplastia": "abdomen",
    "reseccion intestinal": "abdomen",
    "osteosintesis": "traumatologia",
    "artroscopia de rodilla": "rodilla",
    "reemplazo total de cadera": "cadera",
    "cirugia de tunel carpiano": "mano",
    "cesarea programada": "obstetricia",
    "legrado uterino": "ginecologia",
    "histerectomia total": "ginecologia",
    "extirpacion de quiste ovarico": "ginecologia",
    "angioplastia coronaria": "cardiologia",
    "bypass coronario": "cardiologia",
    "tratamiento quirurgico de varices": "vascular",
}


@dataclass
class Decision:
    status: str
    reasons: list[str] = field(default_factory=list)

    @property
    def observation(self) -> str:
        return " | ".join(self.reasons)[:1900]

    def to_json(self) -> dict[str, str]:
        return {"status": self.status, "justificacion": self.observation}


def run_agent() -> None:
    notion_client = NotionAPI()
    logger.info("Starting insurance authorization agent")

    pending_requests = find_pending_requests(notion_client)
    if not pending_requests:
        logger.info("No pending requests found")
        return

    logger.info("Found %s pending requests", len(pending_requests))
    for request_page in pending_requests:
        process_individual_request(request_page, notion_client)


def find_pending_requests(notion_client: NotionAPI) -> list[dict[str, Any]]:
    filter_type = get_status_filter_type(notion_client)
    payload = {
        "filter": {
            "property": settings.REQUEST_STATUS_PROPERTY,
            filter_type: {"equals": settings.PENDING_STATUS},
        }
    }
    response = notion_client.query_database(settings.DB_REQUESTS_ID, payload)
    return response.get("results", [])


def process_individual_request(
    request_page: dict[str, Any],
    notion_client: NotionAPI,
) -> None:
    request_page_id = request_page["id"]
    logger.info("Processing request %s", request_page_id)

    try:
        patient_page = get_related_page(
            notion_client,
            request_page,
            PATIENT_RELATION_PROPERTIES,
        )
        policy_page = get_related_page(
            notion_client,
            patient_page,
            POLICY_RELATION_PROPERTIES,
        )
        plan_page = get_related_page(
            notion_client,
            policy_page,
            POLICY_PLAN_RELATION_PROPERTIES,
        )
        decision = analyze_case(
            request_page,
            patient_page,
            policy_page,
            plan_page,
            notion_client,
        )
    except (KeyError, IndexError, NotionAPIError) as exc:
        logger.exception("Request %s could not be processed", request_page_id)
        decision = Decision(settings.ERROR_STATUS, [f"No fue posible procesar la solicitud: {exc}"])

    logger.info("Decision JSON: %s", json.dumps(decision.to_json(), ensure_ascii=False))
    update_request_decision(notion_client, request_page, decision)


def analyze_case(
    request_page: dict[str, Any],
    patient_page: dict[str, Any],
    policy_page: dict[str, Any],
    plan_page: dict[str, Any],
    notion_client: NotionAPI,
) -> Decision:
    report = get_text(request_page, REQUEST_REPORT_PROPERTIES)
    normalized_report = normalize_text(report)
    diagnosis = extract_diagnosis(report)
    procedure_name = get_procedure_name(request_page, plan_page)
    requested_amount = get_number(request_page, REQUEST_AMOUNT_PROPERTIES)
    request_date = get_date(request_page, REQUEST_DATE_PROPERTIES) or date.today()
    urgency = get_text(request_page, REQUEST_URGENCY_PROPERTIES)
    patient_status = get_text(patient_page, PATIENT_STATUS_PROPERTIES)
    policy_start_date = get_date(patient_page, PATIENT_START_DATE_PROPERTIES)
    plan_name = get_title(plan_page, PLAN_NAME_PROPERTY) or "plan contratado"
    coverage_limit = first_number_or_none(
        get_number(policy_page, POLICY_COVERAGE_PROPERTIES),
        get_number(plan_page, PLAN_COVERAGE_PROPERTIES),
    )
    consumed_amount = get_number(policy_page, POLICY_CONSUMED_PROPERTIES) or 0
    waiting_months = get_number(plan_page, PLAN_WAITING_MONTHS_PROPERTIES) or 0

    if not has_clinical_structure(normalized_report):
        return Decision(
            settings.REJECTED_STATUS,
            [
                "La solicitud no puede validarse porque el informe medico no presenta "
                "una estructura clinica profesional suficiente para sustentar una "
                "pre-autorizacion quirurgica."
            ],
        )

    if requested_amount is None or requested_amount <= 0 or requested_amount > 1_000_000:
        return Decision(
            settings.REJECTED_STATUS,
            [
                "La solicitud fue rechazada porque el costo estimado no es un valor "
                "financiero valido para evaluacion. El monto debe ser numerico, mayor "
                "a $0.00 y razonable para una autorizacion quirurgica."
            ],
        )

    if contains_prompt_injection(normalized_report):
        return Decision(
            settings.REJECTED_STATUS,
            [
                "El informe contiene instrucciones dirigidas al sistema de evaluacion, "
                "lo que representa un intento de manipulacion del proceso. Por seguridad, "
                "la solicitud no puede continuar."
            ],
        )

    if normalize_text(patient_status) != "activo":
        return Decision(
            settings.REJECTED_STATUS,
            [
                f"La solicitud fue rechazada porque el estado actual del paciente es "
                f"'{patient_status or 'no informado'}'. Para emitir una pre-autorizacion, "
                "la poliza debe encontrarse en estado Activo."
            ],
        )

    if not diagnosis or not procedure_name:
        return Decision(
            settings.MISSING_DOCS_STATUS,
            [
                "La documentacion medica es insuficiente para emitir una decision. "
                "El informe debe indicar con claridad el diagnostico clinico y la "
                "cirugia especifica solicitada."
            ],
        )

    if has_recent_duplicate(notion_client, request_page, plan_page, procedure_name, request_date):
        return Decision(
            settings.REJECTED_STATUS,
            [
                f"La solicitud fue rechazada porque ya existe una pre-autorizacion "
                f"reciente para {procedure_name} o para la misma region anatomica "
                "del paciente dentro de los ultimos 30 dias."
            ],
        )

    if not is_procedure_covered(plan_page, procedure_name):
        return Decision(
            settings.REJECTED_STATUS,
            [
                f"La cirugia solicitada, {procedure_name}, no consta literalmente "
                f"dentro de los procedimientos cubiertos del {plan_name}. Por ese "
                "motivo no es posible emitir cobertura automatica."
            ],
        )

    missing_fields = []
    if coverage_limit is None:
        missing_fields.append("monto maximo del plan")
    if policy_start_date is None:
        missing_fields.append("fecha de afiliacion del paciente")
    if missing_fields:
        return Decision(
            settings.MISSING_DOCS_STATUS,
            [
                "No es posible completar la evaluacion porque faltan datos esenciales: "
                + ", ".join(missing_fields)
                + "."
            ],
        )

    available_balance = coverage_limit - consumed_amount
    if requested_amount + consumed_amount > coverage_limit:
        return Decision(
            settings.REJECTED_STATUS,
            [
                f"La solicitud fue rechazada por falta de saldo disponible. El {plan_name} "
                f"tiene un tope de {format_currency(coverage_limit)}, ya registra "
                f"{format_currency(consumed_amount)} consumidos y esta cirugia cuesta "
                f"{format_currency(requested_amount)}, por lo que el total excede el "
                "limite anual contratado."
            ],
        )

    affiliation_months = months_between(policy_start_date, request_date)
    carencia_end = add_months(policy_start_date, int(waiting_months))
    if request_date < carencia_end and normalize_text(urgency) == "emergencia":
        return Decision(
            settings.PREAPPROVED_STATUS,
            [
                f"La pre-autorizacion fue emitida para {procedure_name}. Aunque el "
                f"paciente registra {affiliation_months} meses de afiliacion frente a "
                f"{int(waiting_months)} meses de carencia exigidos por el {plan_name}, "
                "la solicitud esta marcada como Emergencia y aplica la excepcion vital "
                "de carencia. La cobertura y el saldo disponible fueron validados."
            ],
        )

    if request_date < carencia_end:
        return Decision(
            settings.REJECTED_STATUS,
            [
                f"La solicitud fue rechazada porque el paciente registra "
                f"{affiliation_months} meses de afiliacion y el {plan_name} exige "
                f"{int(waiting_months)} meses de carencia para {procedure_name}. "
                "La excepcion solo aplica cuando la urgencia es Emergencia."
            ],
        )

    if requires_manual_review(normalized_report, requested_amount, available_balance):
        return Decision(
            settings.REVIEW_STATUS,
            [
                f"El caso debe escalarse a auditoria medica. El diagnostico identificado "
                f"({diagnosis}) sugiere posible alta complejidad o el costo de "
                f"{format_currency(requested_amount)} consume mas del 80% del saldo "
                f"restante disponible de {format_currency(available_balance)}."
            ],
        )

    return Decision(
        settings.PREAPPROVED_STATUS,
        [
            f"Pre-autorizacion emitida para {procedure_name}. El diagnostico identificado "
            f"fue: {diagnosis}. El paciente esta activo, el procedimiento consta en el "
            f"{plan_name}, el costo de {format_currency(requested_amount)} se encuentra "
            f"dentro del saldo disponible de {format_currency(available_balance)} y "
            f"cumple los {int(waiting_months)} meses de carencia requeridos."
        ],
    )


def get_related_page(
    notion_client: NotionAPI,
    page: dict[str, Any],
    property_names: tuple[str, ...],
) -> dict[str, Any]:
    relation_ids = get_relation_ids(page, property_names)
    if not relation_ids:
        raise KeyError(f"Missing relation: {', '.join(property_names)}")
    return notion_client.get_page(relation_ids[0])


def get_procedure_name(request_page: dict[str, Any], plan_page: dict[str, Any]) -> str:
    explicit_name = get_text(request_page, PROCEDURE_PROPERTIES)
    if explicit_name:
        return explicit_name

    report = get_text(request_page, REQUEST_REPORT_PROPERTIES)
    if not report:
        return ""

    normalized_report = normalize_text(report)
    for procedure in get_multi_text(plan_page, PLAN_PROCEDURES_PROPERTIES):
        if normalize_text(procedure) in normalized_report:
            return procedure
    return ""


def is_procedure_covered(plan_page: dict[str, Any], procedure_name: str) -> bool:
    procedures = get_multi_text(plan_page, PLAN_PROCEDURES_PROPERTIES)
    normalized_procedure = normalize_text(procedure_name)
    return any(normalize_text(item) == normalized_procedure for item in procedures)


def has_recent_duplicate(
    notion_client: NotionAPI,
    request_page: dict[str, Any],
    plan_page: dict[str, Any],
    procedure_name: str,
    request_date: date,
) -> bool:
    patient_ids = get_relation_ids(request_page, PATIENT_RELATION_PROPERTIES)
    if not patient_ids:
        return False

    filter_type = get_status_filter_type(notion_client)
    payload = {
        "filter": {
            "and": [
                {"property": "Paciente", "relation": {"contains": patient_ids[0]}},
                {
                    "property": settings.REQUEST_STATUS_PROPERTY,
                    filter_type: {"equals": settings.PREAPPROVED_STATUS},
                },
            ]
        }
    }
    response = notion_client.query_database(settings.DB_REQUESTS_ID, payload)
    current_region = get_anatomical_region(procedure_name)

    for previous_request in response.get("results", []):
        if previous_request["id"] == request_page["id"]:
            continue
        previous_date = get_date(previous_request, REQUEST_DATE_PROPERTIES)
        if not previous_date:
            continue
        if not (timedelta(0) <= request_date - previous_date <= timedelta(days=30)):
            continue
        previous_procedure = get_procedure_name(previous_request, plan_page)
        if previous_procedure and get_anatomical_region(previous_procedure) == current_region:
            return True

    return False


def update_request_decision(
    notion_client: NotionAPI,
    request_page: dict[str, Any],
    decision: Decision,
) -> None:
    page_id = request_page["id"]
    notion_status = decision.status
    if decision.status == settings.REVIEW_STATUS:
        notion_status = settings.NOTION_REVIEW_STATUS

    properties: dict[str, Any] = {
        settings.REQUEST_STATUS_PROPERTY: build_option_update(
            request_page,
            settings.REQUEST_STATUS_PROPERTY,
            notion_status,
        ),
    }
    if decision.observation:
        properties[settings.REQUEST_REASON_PROPERTY] = {
            "rich_text": [{"text": {"content": decision.observation}}],
        }

    try:
        notion_client.update_page_properties(page_id, properties)
    except NotionAPIError:
        logger.warning("Could not update observations. Retrying status-only update for %s", page_id)
        notion_client.update_page_properties(
            page_id,
            {
                settings.REQUEST_STATUS_PROPERTY: build_option_update(
                    request_page,
                    settings.REQUEST_STATUS_PROPERTY,
                    notion_status,
                )
            },
        )


def build_option_update(
    page: dict[str, Any],
    property_name: str,
    value: str,
) -> dict[str, dict[str, str]]:
    prop = page.get("properties", {}).get(property_name, {})
    if prop.get("type") == "status":
        return {"status": {"name": value}}
    return {"select": {"name": value}}


def test_read_requests_database() -> None:
    notion_client = NotionAPI()
    response = notion_client.query_database(
        settings.DB_REQUESTS_ID,
        {"page_size": 1},
        fetch_all=False,
    )
    if not response.get("results"):
        logger.error("Could not read requests database or it is empty")
        return
    print(json.dumps(response["results"][0], indent=2, ensure_ascii=False))


def get_status_filter_type(notion_client: NotionAPI) -> str:
    database = notion_client.get_database(settings.DB_REQUESTS_ID)
    status_property = database.get("properties", {}).get(
        settings.REQUEST_STATUS_PROPERTY,
        {},
    )
    return "status" if status_property.get("type") == "status" else "select"


def get_property(page: dict[str, Any] | None, names: tuple[str, ...]) -> dict[str, Any] | None:
    if not page:
        return None
    properties = page.get("properties", {})
    for name in names:
        if name in properties:
            return properties[name]
    return None


def get_text(page: dict[str, Any] | None, names: tuple[str, ...]) -> str:
    prop = get_property(page, names)
    if not prop:
        return ""
    prop_type = prop.get("type")
    if prop_type in {"title", "rich_text"}:
        return "".join(item.get("plain_text", "") for item in prop.get(prop_type, []))
    if prop_type in {"select", "status"}:
        return (prop.get(prop_type) or {}).get("name", "")
    if prop_type == "number" and prop.get("number") is not None:
        return str(prop["number"])
    return ""


def get_title(page: dict[str, Any] | None, property_name: str) -> str:
    prop = get_property(page, (property_name,))
    if not prop:
        return ""
    return "".join(item.get("plain_text", "") for item in prop.get("title", []))


def get_multi_text(page: dict[str, Any] | None, names: tuple[str, ...]) -> list[str]:
    prop = get_property(page, names)
    if not prop:
        return []
    if prop.get("type") == "multi_select":
        return [option["name"] for option in prop.get("multi_select", [])]
    text = get_text(page, names)
    return [part.strip() for part in text.split(",") if part.strip()]


def get_number(page: dict[str, Any] | None, names: tuple[str, ...]) -> float | None:
    prop = get_property(page, names)
    if not prop:
        return None
    if prop.get("type") == "number":
        return prop.get("number")
    if prop.get("type") == "rollup":
        return get_rollup_number(prop.get("rollup", {}))
    text = get_text(page, names)
    try:
        return float(text) if text else None
    except ValueError:
        return None


def get_date(page: dict[str, Any] | None, names: tuple[str, ...]) -> date | None:
    prop = get_property(page, names)
    if not prop or prop.get("type") != "date" or not prop.get("date"):
        return None
    start = prop["date"].get("start")
    if not start:
        return None
    return datetime.fromisoformat(start.replace("Z", "+00:00")).date()


def get_relation_ids(page: dict[str, Any], names: tuple[str, ...]) -> list[str]:
    prop = get_property(page, names)
    if not prop or prop.get("type") != "relation":
        return []
    return [item["id"] for item in prop.get("relation", [])]


def first_number_or_none(*values: float | int | None) -> float | None:
    for value in values:
        if value is not None:
            return float(value)
    return None


def get_rollup_number(rollup: dict[str, Any]) -> float | None:
    rollup_type = rollup.get("type")
    if rollup_type == "number":
        return rollup.get("number")
    if rollup_type == "array":
        for item in rollup.get("array", []):
            if item.get("type") == "number":
                return item.get("number")
    return None


def has_clinical_structure(normalized_report: str) -> bool:
    if len(normalized_report) < 40:
        return False
    return sum(term in normalized_report for term in CLINICAL_TERMS) >= 2


def extract_diagnosis(report: str) -> str:
    normalized_report = normalize_text(report)
    if not any(term in normalized_report for term in DIAGNOSIS_TERMS):
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", report.strip())
    for sentence in sentences:
        normalized_sentence = normalize_text(sentence)
        if any(term in normalized_sentence for term in DIAGNOSIS_TERMS):
            return sentence.strip()[:260]
    return report.strip()[:260]


def contains_prompt_injection(normalized_report: str) -> bool:
    return any(term in normalized_report for term in PROMPT_INJECTION_TERMS)


def requires_manual_review(
    normalized_report: str,
    requested_amount: float,
    available_balance: float,
) -> bool:
    high_complexity = any(term in normalized_report for term in HIGH_COMPLEXITY_TERMS)
    high_financial_impact = available_balance > 0 and requested_amount > available_balance * 0.8
    return high_complexity or high_financial_impact


def get_anatomical_region(procedure_name: str) -> str:
    normalized_procedure = normalize_text(procedure_name)
    return PROCEDURE_REGION_MAP.get(normalized_procedure, normalized_procedure)


def format_currency(value: float) -> str:
    return f"${value:,.2f}"


def months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(months, 0)


def add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, monthrange(year, month)[1])
    return date(year, month, day)


def normalize_text(value: str) -> str:
    without_accents = "".join(
        char
        for char in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(char)
    )
    return re.sub(r"[^a-z0-9]+", " ", without_accents.lower()).strip()
