import json
from pathlib import Path
from typing import Any

from openai import OpenAI, OpenAIError

from app.config.settings import settings


PROMPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "core"
    / "prompts"
    / "preauthorization_prompt.txt"
)

DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string",
            "enum": ["Aprobada", "Denegada", "Falta Info", "Revision Manual"],
        },
        "justificacion": {"type": "string", "minLength": 20},
    },
    "required": ["status", "justificacion"],
    "additionalProperties": False,
}


class OpenAIEvaluatorError(RuntimeError):
    """Raised when the AI evaluator cannot produce a valid decision."""


def evaluate_preauthorization(case_data: dict[str, Any]) -> dict[str, str]:
    api_key = settings.OPENAI_API_KEY or settings.CHATGPT_API_KEY
    if not api_key:
        raise OpenAIEvaluatorError("OPENAI_API_KEY no esta configurada en .env")

    client = OpenAI(api_key=api_key)
    try:
        response = client.responses.create(
            model=settings.OPENAI_MODEL,
            instructions=PROMPT_PATH.read_text(encoding="utf-8"),
            input=json.dumps(case_data, ensure_ascii=False),
            text={
                "format": {
                    "type": "json_schema",
                    "name": "preauthorization_decision",
                    "strict": True,
                    "schema": DECISION_SCHEMA,
                }
            },
        )
    except OpenAIError as exc:
        raise OpenAIEvaluatorError(f"No se pudo evaluar con OpenAI: {exc}") from exc

    try:
        decision = json.loads(response.output_text)
    except json.JSONDecodeError as exc:
        raise OpenAIEvaluatorError("La IA no devolvio JSON valido") from exc

    validate_decision(decision)
    return decision


def validate_decision(decision: dict[str, Any]) -> None:
    allowed_statuses = set(DECISION_SCHEMA["properties"]["status"]["enum"])
    status = decision.get("status")
    justification = decision.get("justificacion")

    if status not in allowed_statuses:
        raise OpenAIEvaluatorError(f"Estado invalido devuelto por IA: {status}")
    if not isinstance(justification, str) or len(justification.strip()) < 20:
        raise OpenAIEvaluatorError("Justificacion invalida o demasiado corta devuelta por IA")
