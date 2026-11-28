import json
import re
from dataclasses import dataclass
from urllib.parse import urljoin

from curl_cffi import CurlOpt, requests

from app.core.localization import message
from app.modules.metadata.exceptions import MetadataError
from app.modules.metadata.security import (
    format_resolve_entry,
    validate_and_resolve_url,
)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_CHARSET_RE = re.compile(r"charset=([^\s;\"']+)", re.IGNORECASE)


@dataclass
class FetchedResponse:
    url: str
    status_code: int
    headers: object
    content: bytes
    text: str

    def json(self) -> object:
        return json.loads(self.content.decode("utf-8", errors="replace"))


def _header_value(headers: object, name: str) -> str | None:
    if headers is None:
        return None
    if hasattr(headers, "get"):
        value = headers.get(name.lower()) or headers.get(name)
        return str(value).strip() if value is not None else None
    return None


def _decode_body(raw_content: bytes, headers: object, response: object) -> str:
    if not callable(getattr(response, "iter_content", None)):
        preset = getattr(response, "text", None)
        if isinstance(preset, str):
            return preset
    if not raw_content:
        return ""
    content_type = _header_value(headers, "Content-Type") or ""
    match = _CHARSET_RE.search(content_type)
    charset = match.group(1) if match else "utf-8"
    try:
        return raw_content.decode(charset, errors="replace")
    except LookupError:
        return raw_content.decode("utf-8", errors="replace")


def _read_bounded_content(response: object) -> bytes:
    headers = getattr(response, "headers", None)
    raw_length = _header_value(headers, "Content-Length")
    if raw_length is not None:
        try:
            if int(raw_length) > MAX_RESPONSE_BYTES:
                raise MetadataError(
                    message("message.thisPageIsLargerThanTheAllowedLimit")
                )
        except ValueError:
            pass

    iter_fn = getattr(response, "iter_content", None)
    if callable(iter_fn):
        chunks: list[bytes] = []
        total = 0
        for chunk in iter_fn():
            if not chunk:
                continue
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                raise MetadataError(
                    message("message.thisPageIsLargerThanTheAllowedLimit")
                )
            chunks.append(chunk)
        return b"".join(chunks)

    raw_content = getattr(response, "content", b"") or b""
    if len(raw_content) > MAX_RESPONSE_BYTES:
        raise MetadataError(message("message.thisPageIsLargerThanTheAllowedLimit"))
    return raw_content


class MetadataFetcher:
    def __init__(self) -> None:
        self.session = requests.Session()

    def close(self) -> None:
        self.session.close()

    def _request(self, url: str) -> FetchedResponse:
        current_url = url
        max_redirects = 5

        for _ in range(max_redirects):
            hostname, port, validated_ip = validate_and_resolve_url(current_url)
            # Pin the hostname:port to the validated public IP to prevent DNS rebinding
            if hasattr(self.session, "curl") and self.session.curl:
                self.session.curl.setopt(
                    CurlOpt.RESOLVE,
                    [format_resolve_entry(hostname, port, validated_ip)],
                )
            response = self.session.get(
                current_url,
                impersonate="chrome",
                timeout=5.0,
                allow_redirects=False,
                stream=True,
            )
            try:
                # Validate every redirect against private network IPs.
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = _header_value(
                        getattr(response, "headers", None), "Location"
                    )
                    if not location:
                        raise MetadataError(
                            message("message.theRedirectDestinationIsMissing")
                        )
                    current_url = urljoin(current_url, location)
                    continue

                if response.status_code >= 400:
                    raise MetadataError(f"HTTP hata kodu: {response.status_code}")

                raw_content = _read_bounded_content(response)
                headers = getattr(response, "headers", {})
                return FetchedResponse(
                    url=getattr(response, "url", current_url),
                    status_code=response.status_code,
                    headers=headers,
                    content=raw_content,
                    text=_decode_body(raw_content, headers, response),
                )
            finally:
                close_fn = getattr(response, "close", None)
                if callable(close_fn):
                    close_fn()

        raise MetadataError(message("message.thisLinkRedirectsTooManyTimes"))

    def fetch(self, url: str) -> FetchedResponse:
        try:
            return self._request(url)
        except Exception as error:
            raise MetadataError(
                message("message.weCouldnTLoadAPreviewForThisLink")
            ) from error

    def fetch_json(self, url: str) -> dict[str, object]:
        try:
            payload = self._request(url).json()
            if not isinstance(payload, dict):
                raise ValueError("JSON nesnesi bekleniyordu.")
            return payload
        except Exception as error:
            raise MetadataError(
                message("message.weCouldnTGetAPreviewFromThisProvider")
            ) from error
