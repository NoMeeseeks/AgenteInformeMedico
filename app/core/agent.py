import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from app.api.notion_api import NotionAPI, NotionAPIError
from app.api.openai_api import OpenAIEvaluatorError, evaluate_preauthorization
from app.config.settings import settings


logger = logging.getLogger(__name__)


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
    logger.info("Starting AI insurance authorization agent")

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
    logger.info("Processing request %s with AI evaluator", request_page_id)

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
        case_data = build_ai_case_data(
            request_page,
            patient_page,
            policy_page,
            plan_page,
            notion_client,
        )
        ai_decision = evaluate_preauthorization(case_data)
        decision = Decision(ai_decision["status"], [ai_decision["justificacion"]])
    except (KeyError, IndexError, NotionAPIError, OpenAIEvaluatorError) as exc:
        logger.exception("Request %s could not be processed", request_page_id)
        decision = Decision(settings.ERROR_STATUS, [f"No fue posible procesar la solicitud con IA: {exc}"])

    logger.info("Decision JSON: %s", json.dumps(decision.to_json(), ensure_ascii=False))
    update_request_decision(notion_client, request_page, decision)


def build_ai_case_data(
    request_page: dict[str, Any],
    patient_page: dict[str, Any],
    policy_page: dict[str, Any],
    plan_page: dict[str, Any],
    notion_client: NotionAPI,
) -> dict[str, Any]:
    request_date = get_date(request_page, REQUEST_DATE_PROPERTIES) or date.today()
    affiliation_date = get_date(patient_page, PATIENT_START_DATE_PROPERTIES)
    coverage_limit = first_number_or_none(
        get_number(policy_page, POLICY_COVERAGE_PROPERTIES),
        get_number(plan_page, PLAN_COVERAGE_PROPERTIES),
    )
    consumed_amount = get_number(policy_page, POLICY_CONSUMED_PROPERTIES) or 0

    return {
        "Informe Médico": get_text(request_page, REQUEST_REPORT_PROPERTIES),
        "Costo Estimado": get_number(request_page, REQUEST_AMOUNT_PROPERTIES),
        "Urgencia": get_text(request_page, REQUEST_URGENCY_PROPERTIES),
        "Fecha Solicitud": request_date.isoformat(),
        "Estado del Paciente": get_text(patient_page, PATIENT_STATUS_PROPERTIES),
        "Fecha Afiliacion": affiliation_date.isoformat() if affiliation_date else None,
        "Meses Afiliacion": months_between(affiliation_date, request_date)
        if affiliation_date
        else None,
        "Nombre del Plan": get_title(plan_page, PLAN_NAME_PROPERTY) or "plan contratado",
        "Monto Consumido": consumed_amount,
        "Tope del Plan": coverage_limit,
        "Saldo Restante": coverage_limit - consumed_amount
        if coverage_limit is not None
        else None,
        "Meses de Carencia": get_number(plan_page, PLAN_WAITING_MONTHS_PROPERTIES),
        "Procedimientos Cubiertos": get_multi_text(plan_page, PLAN_PROCEDURES_PROPERTIES),
        "Historial ultimos 30 dias": get_recent_history(
            notion_client,
            request_page,
            request_date,
        ),
    }


def get_recent_history(
    notion_client: NotionAPI,
    request_page: dict[str, Any],
    request_date: date,
) -> list[dict[str, Any]]:
    patient_ids = get_relation_ids(request_page, PATIENT_RELATION_PROPERTIES)
    if not patient_ids:
        return []

    response = notion_client.query_database(
        settings.DB_REQUESTS_ID,
        {
            "filter": {
                "property": "Paciente",
                "relation": {"contains": patient_ids[0]},
            }
        },
    )
    history = []

    for page in response.get("results", []):
        if page["id"] == request_page["id"]:
            continue

        previous_date = get_date(page, REQUEST_DATE_PROPERTIES)
        if not previous_date:
            continue
        if not (timedelta(0) <= request_date - previous_date <= timedelta(days=30)):
            continue

        status_prop = page.get("properties", {}).get(settings.REQUEST_STATUS_PROPERTY, {})
        status_value = status_prop.get(status_prop.get("type")) or {}
        history.append(
            {
                "fecha": previous_date.isoformat(),
                "estado": status_value.get("name", ""),
                "informe_medico": get_text(page, REQUEST_REPORT_PROPERTIES),
                "costo_estimado": get_number(page, REQUEST_AMOUNT_PROPERTIES),
            }
        )

    return history


def get_related_page(
    notion_client: NotionAPI,
    page: dict[str, Any],
    property_names: tuple[str, ...],
) -> dict[str, Any]:
    relation_ids = get_relation_ids(page, property_names)
    if not relation_ids:
        raise KeyError(f"Missing relation: {', '.join(property_names)}")
    return notion_client.get_page(relation_ids[0])


def update_request_decision(
    notion_client: NotionAPI,
    request_page: dict[str, Any],
    decision: Decision,
) -> None:
    notion_status = settings.NOTION_REVIEW_STATUS if decision.status == settings.REVIEW_STATUS else decision.status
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

    notion_client.update_page_properties(request_page["id"], properties)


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


def months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(months, 0)
