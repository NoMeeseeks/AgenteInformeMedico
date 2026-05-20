import logging
from typing import Any

import requests

from app.config.settings import settings


logger = logging.getLogger(__name__)


class NotionAPIError(RuntimeError):
    """Raised when Notion returns an unexpected response."""


class NotionAPI:
    def __init__(self, timeout: int = 20):
        self.api_url = settings.API_URL
        self.api_key = settings.API_KEY
        self.timeout = timeout
        self.session = requests.Session()
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Notion-Version": settings.NOTION_VERSION,
        }

    def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self.session.request(
                method,
                url,
                headers=self.headers,
                timeout=self.timeout,
                **kwargs,
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as exc:
            detail = exc.response.text if exc.response is not None else str(exc)
            raise NotionAPIError(f"Notion API error: {detail}") from exc
        except requests.exceptions.RequestException as exc:
            raise NotionAPIError(f"Could not reach Notion API: {exc}") from exc

    def get_page(self, page_id: str) -> dict[str, Any]:
        """Get a Notion page by id."""
        url = f"{self.api_url}/pages/{page_id}"
        logger.debug("Getting Notion page %s", page_id)
        return self._request("GET", url)

    def get_database(self, database_id: str) -> dict[str, Any]:
        """Get database metadata, including property types."""
        url = f"{self.api_url}/databases/{database_id}"
        logger.debug("Getting Notion database %s", database_id)
        return self._request("GET", url)

    def query_database(
        self,
        database_id: str,
        payload: dict[str, Any] | None = None,
        fetch_all: bool = True,
    ) -> dict[str, Any]:
        """Query a database and optionally follow Notion pagination."""
        url = f"{self.api_url}/databases/{database_id}/query"
        data = dict(payload or {})

        logger.debug("Querying Notion database %s", database_id)
        first_page = self._request("POST", url, json=data)
        if not fetch_all:
            return first_page

        results = list(first_page.get("results", []))
        next_cursor = first_page.get("next_cursor")

        while first_page.get("has_more") and next_cursor:
            data["start_cursor"] = next_cursor
            page = self._request("POST", url, json=data)
            results.extend(page.get("results", []))
            first_page = page
            next_cursor = page.get("next_cursor")

        first_page["results"] = results
        first_page["has_more"] = False
        first_page["next_cursor"] = None
        return first_page

    def update_page_properties(
        self,
        page_id: str,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        """Update one or more page properties."""
        url = f"{self.api_url}/pages/{page_id}"
        data = {"properties": properties}
        logger.info("Updating Notion page %s", page_id)
        return self._request("PATCH", url, json=data)

    def create_database_page(
        self,
        database_id: str,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a page inside a Notion database."""
        url = f"{self.api_url}/pages"
        data = {
            "parent": {"database_id": database_id},
            "properties": properties,
        }
        logger.info("Creating Notion page in database %s", database_id)
        return self._request("POST", url, json=data)
