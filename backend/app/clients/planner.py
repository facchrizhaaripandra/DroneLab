"""Client for the path planner (role B)."""

import asyncio

import httpx
from pydantic import ValidationError

from app.config import Settings
from app.errors import ApiError
from app.models.contract import PlanResponse


def _planner_error(response: httpx.Response) -> ApiError:
    """A refusal (4xx) keeps the planner's status and code; anything else is its own fault."""
    if response.status_code >= 500:
        return ApiError(
            502, "planner_error", f"Perencana jalur gagal (HTTP {response.status_code})"
        )
    try:
        error = response.json()["error"]
        code, message = error["code"], error["message"]
    except (ValueError, KeyError, TypeError):
        return ApiError(502, "planner_bad_response", "Jawaban perencana tidak sesuai kontrak")
    if not isinstance(code, str) or not isinstance(message, str):
        return ApiError(502, "planner_bad_response", "Jawaban perencana tidak sesuai kontrak")
    return ApiError(response.status_code, code, message)


class PlannerClient:
    def __init__(
        self,
        base_url: str,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.http = httpx.AsyncClient(base_url=base_url, transport=transport)

    async def close(self) -> None:
        await self.http.aclose()

    async def plan(self, payload: dict) -> PlanResponse:
        limit = self.settings.planner_timeout_s
        try:
            response = await asyncio.wait_for(
                self.http.post("/plan", json=payload, timeout=limit), limit
            )
        except (httpx.HTTPError, TimeoutError) as e:
            raise ApiError(503, "planner_down", "Layanan perencana jalur tidak aktif") from e
        if response.status_code >= 400:
            raise _planner_error(response)
        try:
            return PlanResponse.model_validate_json(response.content)
        except ValidationError as e:
            raise ApiError(
                502, "planner_bad_response", "Jawaban perencana tidak sesuai kontrak"
            ) from e
