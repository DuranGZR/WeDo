from collections.abc import Iterable

import httpx

from app.core.config import settings

EXPO_PUSH_BATCH_SIZE = 100


def send_expo_push(
    messages: Iterable[dict], invalid_tokens: list[str] | None = None
) -> bool:
    payload = list(messages)
    if not payload:
        return True
    try:
        for start in range(0, len(payload), EXPO_PUSH_BATCH_SIZE):
            chunk = payload[start : start + EXPO_PUSH_BATCH_SIZE]
            response = httpx.post(settings.expo_push_url, json=chunk, timeout=5.0)
            response.raise_for_status()
            if invalid_tokens is not None:
                _collect_invalid_tokens(response, chunk, invalid_tokens)
        return True
    except httpx.HTTPError:
        # Push delivery is best-effort; notification records remain durable.
        return False


def _collect_invalid_tokens(
    response: httpx.Response, chunk: list[dict], invalid_tokens: list[str]
) -> None:
    try:
        body = response.json()
    except ValueError:
        return
    tickets = body.get("data") if isinstance(body, dict) else None
    if not isinstance(tickets, list):
        return
    for msg, ticket in zip(chunk, tickets, strict=False):
        if not isinstance(ticket, dict) or ticket.get("status") != "error":
            continue
        details = ticket.get("details")
        error_code = details.get("error") if isinstance(details, dict) else None
        token = msg.get("to")
        if error_code == "DeviceNotRegistered" and isinstance(token, str):
            invalid_tokens.append(token)
