import os
from typing import Any

import httpx
import streamlit as st


def get_api_base_url() -> str:
    configured_url = os.getenv("CODEDEFENDER_API_URL")
    if not configured_url:
        try:
            configured_url = st.secrets.get("CODEDEFENDER_API_URL")
        except FileNotFoundError:
            pass
    return (configured_url or "http://localhost:8000/api/v1").strip().rstrip("/")


class ApiError(Exception):
    """A readable error returned by the CodeDefender API."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def api_request(
    method: str,
    path: str,
    *,
    token: str | None = None,
    json_data: dict[str, Any] | None = None,
    form_data: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
) -> Any:
    """Make an HTTP request to the FastAPI backend."""

    # Use the current session's token unless an explicit token is passed.
    if token is None:
        token = st.session_state.get("access_token")

    headers = {
        "Accept": "application/json",
    }

    if token:
        headers["Authorization"] = f"Bearer {token}"

    # Send the request to FastAPI.
    try:
        # Interview submissions can evaluate an answer and generate the
        # next question, with a short provider backoff on either call.
        timeout = 180.0 if method == "POST" and path.startswith("/interviews/") else 30.0
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            response = client.request(
                method=method,
                url=f"{get_api_base_url()}{path}",
                headers=headers,
                json=json_data,
                data=form_data,
                params=params,
            )

    except httpx.RequestError as exc:
        raise ApiError(
            "Cannot connect to CodeDefender. "
            "Check whether FastAPI is running."
        ) from exc

    # Parse the response body, if present.
    try:
        payload = response.json() if response.content else None
    except ValueError:
        payload = None

    # Convert unsuccessful API responses into readable errors.
    if not response.is_success:
        detail = None

        if isinstance(payload, dict):
            detail = payload.get("detail")

        # FastAPI validation errors commonly return a list of objects.
        if isinstance(detail, list):
            messages = []

            for item in detail:
                if isinstance(item, dict):
                    # Identify the field that caused the error.
                    location = ".".join(
                        str(part)
                        for part in item.get("loc", [])
                    )

                    message = str(
                        item.get("msg", "Invalid input")
                    )

                    if location:
                        messages.append(
                            f"{location}: {message}"
                        )
                    else:
                        messages.append(message)

                else:
                    messages.append(str(item))

            detail = "; ".join(messages)

        # Handle missing or unexpected error details.
        if not isinstance(detail, str):
            detail = (
                f"Request failed with HTTP {response.status_code}."
            )

        raise ApiError(detail, status_code=response.status_code)

    # Return the parsed JSON data to the calling page.
    return payload