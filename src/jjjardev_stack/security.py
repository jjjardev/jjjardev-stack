"""Fetch guard, URL safety checks, pinned fetching, and secret redaction."""

from __future__ import annotations

import http.client
import ipaddress
import os
import re
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

from .errors import BlockedError, DomainError, UsageError

SECRET_NAME_RE = re.compile(
    r"(?i)(token|secret|password|passwd|api[_-]?key|credential|authorization|cookie|"
    r"private[_-]?key|access[_-]?key|session[_-]?id)"
)
REDACTED = "[REDACTED]"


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
    url = url.strip()
    if any(ord(ch) < 0x20 or ch.isspace() for ch in url):
        raise UsageError("URL must not contain whitespace or control characters")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise UsageError(f"invalid URL: {exc}") from exc
    if parts.scheme.lower() not in {"http", "https"} or not host:
        raise UsageError(f"only http and https URLs are allowed: {url[:120]}")
    if port is not None and not (1 <= port <= 65535):
        raise UsageError("URL port is out of range")
    return url


def _ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global) and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _literal_ip_reason(host: str) -> str | None:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if not _ip_is_public(ip):
        return f"blocked address: {ip}"
    return None


def _resolve_safe(url: str) -> tuple[str, str, int, str]:
    """Return (host, port, ip, scheme) for a safe URL; raise UsageError/BlockedError."""
    url = validate_http_url(url)
    parts = urlsplit(url)
    host = parts.hostname or ""
    scheme = parts.scheme.lower()
    port = parts.port or (443 if scheme == "https" else 80)
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        raise BlockedError("blocked host: localhost")
    literal_reason = _literal_ip_reason(host)
    if literal_reason:
        raise BlockedError(literal_reason)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise DomainError(f"DNS resolution failed: {exc}") from exc
    if not infos:
        raise BlockedError("DNS returned no addresses")
    ips: list[str] = []
    for info in infos:
        addr = str(info[4][0])
        try:
            ip = ipaddress.ip_address(addr.split("%", 1)[0])
        except ValueError as exc:
            raise BlockedError(f"unparseable address: {addr}") from exc
        if not _ip_is_public(ip):
            raise BlockedError(f"blocked address: {addr}")
        if addr not in ips:
            ips.append(addr)
    return host, port, ips[0], scheme


def check_url_safety(url: str) -> str | None:
    """Return None when safe to fetch, else a human-readable blocked/failure reason."""
    try:
        _resolve_safe(url)
    except BlockedError as exc:
        return str(exc)
    except (UsageError, DomainError) as exc:
        return str(exc)
    return None


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: float):
        super().__init__(
            host, port, timeout=timeout, context=ssl.create_default_context()
        )
        self._ip = ip

    def connect(self) -> None:
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        assert self._context is not None
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def guarded_fetch(
    url: str,
    *,
    timeout: float = 30,
    max_bytes: int = 20_000_000,
    max_redirects: int = 5,
    headers: dict[str, str] | None = None,
) -> FetchResult:
    """Fetch with public-address pinning per hop; no proxies, max redirects, body cap."""
    current = validate_http_url(url)
    requested = current
    for hop in range(max_redirects + 1):
        host, port, ip, scheme = _resolve_safe(current)
        parts = urlsplit(current)
        target = urlunsplit(("", "", parts.path or "/", parts.query, ""))
        req_headers = {
            "User-Agent": "jjjardev-stack/0.1 (+local research)",
            "Accept": "*/*",
        }
        if headers:
            req_headers.update(headers)
        conn_cls = (
            _PinnedHTTPSConnection if scheme == "https" else _PinnedHTTPConnection
        )
        conn = conn_cls(host, port, ip, timeout)
        try:
            conn.request("GET", target, headers=req_headers)
            resp = conn.getresponse()
            status = int(resp.status)
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            media_type = (
                (resp.getheader("Content-Type") or "application/octet-stream")
                .split(";", 1)[0]
                .strip()
                .lower()
            )
            location = resp.getheader("Location")
            if status in {301, 302, 303, 307, 308} and location:
                if hop >= max_redirects:
                    raise DomainError(f"too many redirects (max {max_redirects})")
                nxt = urljoin(current, location)
                validate_http_url(nxt)
                current = nxt
                continue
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
                requested, current, status, hdrs, b"".join(chunks), media_type
            )
        except (http.client.HTTPException, ssl.SSLError, TimeoutError, OSError) as exc:
            raise DomainError(f"fetch failed: {exc}") from exc
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001, S110 - close best effort
                pass
    raise DomainError(f"too many redirects (max {max_redirects})")


def is_secret_name(name: str) -> bool:
    return bool(SECRET_NAME_RE.search(name or ""))


def sanitize_environment(env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if env is None else env)
    out: dict[str, str] = {}
    for key in sorted(env):
        out[key] = REDACTED if is_secret_name(key) else env[key]
    return out


_SECRET_SCAN_PATTERNS = (
    (
        "token URL parameter",
        re.compile(r"(?i)[?&]token=(?!\[REDACTED\])[A-Za-z0-9._~%+-]{8,}"),
    ),
    (
        "JDS_WEB_TOKEN assignment",
        re.compile(r"(?i)\bJDS_WEB_TOKEN\s*[:=]\s*(?!\[REDACTED\])\S+"),
    ),
    (
        "bearer token",
        re.compile(r"(?i)\bbearer\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]{8,}"),
    ),
    (
        "authorization value",
        re.compile(r"(?i)\bauthorization\s*[:=]\s*(?!\[REDACTED\])\S+"),
    ),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("API key", re.compile(r"\bsk-[A-Za-z0-9]{20,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----")),
)


def secret_scan_hits(text: str) -> list[str]:
    """Return labels of unredacted secret-like patterns found in text."""
    if not text:
        return []
    hits: list[str] = []
    for label, pattern in _SECRET_SCAN_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def redact_text(text: str, env: dict[str, str] | None = None) -> str:
    if not text:
        return text
    out = text
    source_env = os.environ if env is None else env
    for key, value in source_env.items():
        if is_secret_name(key) and value:
            out = out.replace(value, REDACTED)
    out = re.sub(r"(?i)(authorization\s*[:=]\s*)(\S+)", r"\1" + REDACTED, out)
    out = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}", r"\1" + REDACTED, out)
    out = re.sub(
        r"(?i)([?&]token=)[^&#\s\"'<>]+",
        r"\1" + REDACTED,
        out,
    )
    out = re.sub(
        r"(?i)(\bJDS_WEB_TOKEN\s*[:=]\s*)[^\s\"']+",
        r"\1" + REDACTED,
        out,
    )
    return out
