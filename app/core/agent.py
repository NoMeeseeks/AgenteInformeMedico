import json
import logging
import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.api.notion_api import NotionAPI, NotionAPIError
from app.config.settings import settings


logger = logging.getLogger(__name__)


PROCEDURE_PROPERTIES = ("Codigo Procedimiento", "Codigo")
REQUEST_DATE_PROPERTIES = ("Fecha_Ingreso",)
REQUEST_AMOUNT_PROPERTIES = ("costo",)
REQUEST_REPORT_PROPERTIES = ("Informe",)
PATIENT_RELATION_PROPERTIES = ("Paciente",)
POLICY_RELATION_PROPERTIES = ("Poliza",)
PATIENT_START_DATE_PROPERTIES = ("Fecha_afilacion",)
POLICY_PLAN_RELATION_PROPERTIES = ("plan",)
POLICY_COVERAGE_PROPERTIES = ("tope_plan",)
POLICY_CONSUMED_PROPERTIES = ("monto_consumido",)
PLAN_WAITING_MONTHS_PROPERTIES = ("Meses_carencia",)
PLAN_COVERAGE_PROPERTIES = ("Monto_max",)
PLAN_PROCEDURES_PROPERTIES = ("Procedimientos",)


@dataclass
class Decision:
    status: str
    reasons: list[str] = field(default_factory=list)

    @property
    def observation(self) -> str:
        return " | ".join(self.reasons)[:1900]


def run_agent() -> None:
    """Process pending insurance authorization requests from Notion."""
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
    database = notion_client.get_database(settings.DB_REQUESTS_ID)
    status_property = database.get("properties", {}).get(
        settings.REQUEST_STATUS_PROPERTY,
        {},
    )
    filter_type = "status" if status_property.get("type") == "status" else "select"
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

        decision = analyze_case(request_page, patient_page, policy_page, plan_page)
    except (KeyError, IndexError, NotionAPIError) as exc:
        logger.exception("Request %s could not be processed", request_page_id)
        decision = Decision(settings.ERROR_STATUS, [f"Error procesando solicitud: {exc}"])

    update_request_decision(notion_client, request_page, decision)


def get_related_page(
    notion_client: NotionAPI,
    page: dict[str, Any],
    property_names: tuple[str, ...],
) -> dict[str, Any]:
    relation_ids = get_relation_ids(page, property_names)
    if not relation_ids:
        raise KeyError(f"Missing relation: {', '.join(property_names)}")
    return notion_client.get_page(relation_ids[0])


def analyze_case(
    request_page: dict[str, Any],
    patient_page: dict[str, Any],
    policy_page: dict[str, Any],
    plan_page: dict[str, Any],
) -> Decision:
    procedure_name = get_procedure_name(request_page, plan_page)
    requested_amount = get_number(request_page, REQUEST_AMOUNT_PROPERTIES)
    request_date = get_date(request_page, REQUEST_DATE_PROPERTIES) or date.today()
    policy_start_date = get_date(patient_page, PATIENT_START_DATE_PROPERTIES)
    coverage_limit = first_number_or_none(
        get_number(policy_page, POLICY_COVERAGE_PROPERTIES),
        get_number(plan_page, PLAN_COVERAGE_PROPERTIES),
    )
    consumed_amount = get_number(policy_page, POLICY_CONSUMED_PROPERTIES) or 0
    waiting_months = get_number(plan_page, PLAN_WAITING_MONTHS_PROPERTIES) or 0

    missing_fields = []
    if not procedure_name:
        missing_fields.append("procedimiento en el informe medico")
    if coverage_limit is None:
        missing_fields.append("monto maximo del plan")
    if policy_start_date is None:
        missing_fields.append("fecha de afiliacion del paciente")

    if missing_fields:
        return Decision(
            settings.MISSING_DOCS_STATUS,
            ["Faltan datos para evaluar: " + ", ".join(missing_fields)],
        )

    if not is_procedure_covered(plan_page, procedure_name):
        return Decision(
            settings.REJECTED_STATUS,
            [f"El procedimiento {procedure_name} no esta cubierto por el plan"],
        )

    carencia_end = add_months(policy_start_date, int(waiting_months))
    if request_date < carencia_end:
        return Decision(
            settings.MISSING_DOCS_STATUS,
            [
                "No cumple carencia: "
                f"afiliacion {policy_start_date.isoformat()}, "
                f"fecha minima {carencia_end.isoformat()}"
            ],
        )

    if requested_amount is not None and requested_amount + consumed_amount > coverage_limit:
        return Decision(
            settings.MISSING_DOCS_STATUS,
            [
                "El monto solicitado supera el saldo disponible: "
                f"{requested_amount} + {consumed_amount} > {coverage_limit}"
            ],
        )

    return Decision(
        settings.PREAPPROVED_STATUS,
        [f"Procedimiento {procedure_name} cubierto y cumple carencia"],
    )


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


def update_request_decision(
    notion_client: NotionAPI,
    request_page: dict[str, Any],
    decision: Decision,
) -> None:
    page_id = request_page["id"]
    properties: dict[str, Any] = {
        settings.REQUEST_STATUS_PROPERTY: build_option_update(
            request_page,
            settings.REQUEST_STATUS_PROPERTY,
            decision.status,
        ),
    }
    if decision.observation:
        properties[settings.REQUEST_REASON_PROPERTY] = {
            "rich_text": [{"text": {"content": decision.observation}}],
        }

    try:
        notion_client.update_page_properties(page_id, properties)
    except NotionAPIError:
        logger.warning(
            "Could not update observations. Retrying status-only update for %s",
            page_id,
        )
        notion_client.update_page_properties(
            page_id,
            {
                settings.REQUEST_STATUS_PROPERTY: build_option_update(
                    request_page,
                    settings.REQUEST_STATUS_PROPERTY,
                    decision.status,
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
    """Read one request so the Notion schema can be inspected."""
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
