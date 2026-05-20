from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    API_URL: str = "https://api.notion.com/v1"
    API_KEY: str
    NOTION_VERSION: str = "2022-06-28"

    OPENAI_API_KEY: str | None = None
    CHATGPT_API_KEY: str | None = None
    OPENAI_MODEL: str = "gpt-5"

    DB_PATIENT_ID: str
    DB_REQUESTS_ID: str
    DB_POLICY_ID: str

    REQUEST_STATUS_PROPERTY: str = "Estado"
    REQUEST_REASON_PROPERTY: str = "Justificacion"
    PENDING_STATUS: str = "Pendiente"
    PREAPPROVED_STATUS: str = "Aprobada"
    REJECTED_STATUS: str = "Denegada"
    MISSING_DOCS_STATUS: str = "Falta Info"
    REVIEW_STATUS: str = "Revision Manual"
    NOTION_REVIEW_STATUS: str = "Revisión Manual"
    ERROR_STATUS: str = "Falta Info"


settings = Settings()
