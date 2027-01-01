"""Fetch guard, URL safety checks, and secret redaction."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .errors import BlockedError, DomainError, UsageError

SECRET_NAME_RE = re.compile(
    r"(?i)(token|secret|password|passwd|api[_-]?key|credential|authorization|cookie|"
    r"private[_-]?key|access[_-]?key|session[_-]?id)"
)
REDACTED = "[REDACTED]"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    status: int
    headers: dict[str, str]
    body: bytes
    media_type: str


def validate_http_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise UsageError("URL is required")
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise UsageError(f"only http and https URLs are allowed: {url[:120]}")
    return url.strip()


def _host_is_blocked(host: str, port: int) -> str | None:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return f"DNS resolution failed: {exc}"
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return f"unparseable address: {addr}"
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return f"blocked address: {addr}"
    return None


def check_url_safety(url: str) -> str | None:
    """Return None when safe to fetch, else a human-readable blocked reason."""
    url = validate_http_url(url)
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        return "blocked host: localhost"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return _host_is_blocked(host, port)
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return f"blocked address: {ip}"
    return None


def guarded_fetch(
    url: str,
    *,
    timeout: float = 30,
    max_bytes: int = 20_000_000,
    max_redirects: int = 5,
    headers: dict[str, str] | None = None,
) -> FetchResult:
    current = validate_http_url(url)
    opener = build_opener(_NoRedirect)
    for hop in range(max_redirects + 1):
        reason = check_url_safety(current)
        if reason:
            raise BlockedError(reason)
        req_headers = {"User-Agent": "jjjardev-stack/0.1 (+local research)"}
        if headers:
            req_headers.update(headers)
        try:
            req = Request(current, headers=req_headers)
            with opener.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200))
                final_url = resp.geturl()
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                media_type = (
                    resp.headers.get_content_type() or "application/octet-stream"
                ).lower()
                chunks: list[bytes] = []
                total = 0
                while True:
                    block = resp.read(65536)
                    if not block:
                        break
                    total += len(block)
                    if total > max_bytes:
                        raise DomainError(
                            f"response exceeds max body size of {max_bytes} bytes"
                        )
                    chunks.append(block)
                return FetchResult(
                    current, final_url, status, hdrs, b"".join(chunks), media_type
                )
        except HTTPError as exc:
            if exc.code in {301, 302, 303, 307, 308} and exc.headers.get("Location"):
                if hop >= max_redirects:
                    raise DomainError(
                        f"too many redirects (max {max_redirects})"
                    ) from exc
                nxt = urljoin(current, exc.headers["Location"])
                validate_http_url(nxt)
                current = nxt
                continue
            body = exc.read(max_bytes + 1) if exc.fp else b""
            if len(body) > max_bytes:
                raise DomainError(
                    f"response exceeds max body size of {max_bytes} bytes"
                ) from exc
            hdrs = {k.lower(): v for k, v in (exc.headers or {}).items()}
            media = (
                exc.headers.get_content_type() if exc.headers else "text/html"
            ) or "text/html"
            return FetchResult(
                current, current, int(exc.code), hdrs, body, media.lower()
            )
        except URLError as exc:
            raise DomainError(f"fetch failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise DomainError("fetch timed out") from exc
    raise DomainError(f"too many redirects (max {max_redirects})")


def is_secret_name(name: str) -> bool:
    return bool(SECRET_NAME_RE.search(name or ""))


def sanitize_environment(env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if env is None else env)
    out: dict[str, str] = {}
    for key in sorted(env):
        out[key] = REDACTED if is_secret_name(key) else env[key]
    return out


def redact_text(text: str, env: dict[str, str] | None = None) -> str:
    if not text:
        return text
    out = text
    source_env = os.environ if env is None else env
    for key, value in source_env.items():
        if is_secret_name(key) and value and len(value) >= 4:
            out = out.replace(value, REDACTED)
    out = re.sub(r"(?i)(authorization\s*[:=]\s*)(\S+)", r"\1" + REDACTED, out)
    out = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}", r"\1" + REDACTED, out)
    return out
