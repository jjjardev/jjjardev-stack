"""Local token-gated read-only presentation server (sections 3.8 and 5.5)."""

from __future__ import annotations

import csv
import hmac
import html
import io
import json
import mimetypes
import os
import re
import secrets
import stat
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from .audit import read_audit
from .config import Config
from .errors import StackError, UsageError
from .ids import valid_id
from .memory import get_memory
from .models import now_iso
from .vaults import VaultStore

COOKIE_NAME = "jds_web"
ACTIVE_TYPES = {"html", "svg"}
_STATIC_DIR = Path(__file__).resolve().parent / "static"


_TOKEN_RE = re.compile(r"^[A-Za-z0-9._~+/=:@%&?#-]{16,}$")


def _validate_token(token: str, source: str) -> str:
    if not _TOKEN_RE.fullmatch(token or ""):
        raise UsageError(
            f"{source} token must be at least 16 printable URL-safe characters with no whitespace"
        )
    return token


def resolve_token(config: Config) -> tuple[str, str]:
    if "JDS_WEB_TOKEN" in os.environ:
        return _validate_token(os.environ["JDS_WEB_TOKEN"], "JDS_WEB_TOKEN"), "env"
    if "JDS_WEB_TOKEN_FILE" in os.environ:
        token_file = os.environ.get("JDS_WEB_TOKEN_FILE") or ""
        if not token_file.strip():
            raise UsageError("JDS_WEB_TOKEN_FILE is empty")
        path = Path(token_file).expanduser()
        if not path.exists() or path.is_symlink() or not path.is_file():
            raise UsageError(f"JDS_WEB_TOKEN_FILE is not a regular file: {token_file}")
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode != 0o600:
            raise UsageError("JDS_WEB_TOKEN_FILE must have mode 0600")
        try:
            token = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise UsageError(f"cannot read JDS_WEB_TOKEN_FILE: {exc}") from exc
        token = token.removesuffix("\n")
        return _validate_token(token, "JDS_WEB_TOKEN_FILE"), "file"
    return secrets.token_urlsafe(32), "generated"


def _esc(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _humanize(value: object) -> str:
    text = str(value or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "Unknown"


def _load_manifest(artifacts_root: Path, artifact_id: str) -> dict | None:
    if not valid_id(artifact_id, "art_"):
        return None
    path = artifacts_root / artifact_id / "manifest.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _select_version(manifest: dict, version: int | None = None) -> dict | None:
    versions = manifest.get("versions") or []
    if not versions:
        return None
    if version is None:
        return max(versions, key=lambda v: int(v["version"]))
    for item in versions:
        if int(item.get("version", -1)) == int(version):
            return item
    return None


def _all_manifests(config: Config) -> list[dict]:
    root = config.artifacts_dir
    out: list[dict] = []
    if not root.is_dir():
        return out
    for path in sorted(root.glob("art_*/manifest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            out.append(data)
    return out


def _safe_rel(raw: str) -> str | None:
    if not raw or "\x00" in raw or raw.startswith("/") or "\\" in raw:
        return None
    rel = Path(raw)
    if any(part in {"..", ""} for part in rel.parts):
        return None
    return rel.as_posix()


def _artifact_file(
    config: Config, artifact_id: str, version: int, rel: str
) -> tuple[Path, dict, dict] | None:
    if not valid_id(artifact_id, "art_"):
        return None
    manifest = _load_manifest(config.artifacts_dir, artifact_id)
    if not manifest:
        return None
    ver = _select_version(manifest, version)
    if not ver:
        return None
    safe = _safe_rel(rel)
    if safe is None:
        return None
    files = {f["path"]: f for f in ver.get("files", [])}
    if safe not in files:
        return None
    version_dir = (
        config.artifacts_dir / artifact_id / "versions" / str(version)
    ).resolve()
    target = (version_dir / "files" / safe).resolve()
    try:
        target.relative_to(version_dir)
    except ValueError:
        return None
    if not target.is_file():
        return None
    return target, files[safe], ver


def _safe_markdown_href(raw: str) -> str | None:
    candidate = raw.strip()
    if not candidate:
        return None
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    if parts.scheme.lower() in {"http", "https", "mailto"}:
        return candidate
    if not parts.scheme and candidate.startswith("#"):
        return candidate
    return None


_INLINE_MD_RE = re.compile(
    r"`([^`]+)`|\[([^\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)|\*\*([^*]+)\*\*"
)


def _render_markdown_inline(text: str) -> str:
    out: list[str] = []
    pos = 0
    for match in _INLINE_MD_RE.finditer(text):
        out.append(_esc(text[pos : match.start()]))
        if match.group(1) is not None:
            out.append(f"<code>{_esc(match.group(1))}</code>")
        elif match.group(2) is not None:
            label = _render_markdown_inline(match.group(2))
            href = _safe_markdown_href(match.group(3))
            if href is None:
                out.append(label)
            else:
                out.append(
                    f"<a href='{_esc(href)}' rel='noreferrer noopener'>{label}</a>"
                )
        else:
            out.append(f"<strong>{_esc(match.group(4))}</strong>")
        pos = match.end()
    out.append(_esc(text[pos:]))
    return "".join(out)


def _render_markdown(text: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    in_code = False
    list_tag: str | None = None

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            close_list()
            if in_code:
                out.append("</code></pre>")
                in_code = False
            else:
                out.append("<pre><code>")
                in_code = True
            continue
        if in_code:
            out.append(_esc(line) + "\n")
            continue
        if not stripped:
            close_list()
            out.append("<p></p>")
            continue
        if stripped.startswith("#"):
            close_list()
            level = min(6, len(stripped) - len(stripped.lstrip("#")))
            heading_level = min(6, level + 1)
            out.append(
                f"<h{heading_level}>{_render_markdown_inline(stripped[level:].strip())}</h{heading_level}>"
            )
        elif stripped.startswith(("- ", "* ", "+ ")):
            if list_tag != "ul":
                close_list()
                out.append("<ul>")
                list_tag = "ul"
            out.append(f"<li>{_render_markdown_inline(stripped[2:].strip())}</li>")
        elif re.match(r"^\d+[.)]\s+", stripped):
            if list_tag != "ol":
                close_list()
                out.append("<ol>")
                list_tag = "ol"
            content = re.sub(r"^\d+[.)]\s+", "", stripped)
            out.append(f"<li>{_render_markdown_inline(content)}</li>")
        elif stripped.startswith("> "):
            close_list()
            out.append(
                f"<blockquote><p>{_render_markdown_inline(stripped[2:])}</p></blockquote>"
            )
        else:
            close_list()
            out.append(f"<p>{_render_markdown_inline(line)}</p>")
    close_list()
    if in_code:
        out.append("</code></pre>")
    return "\n".join(out)


def _render_preview_inline(
    ver: dict, rel_path: str, content: str, media_type: str
) -> str:
    atype = ver.get("type") or "generic"
    if media_type == "text/csv" or rel_path.endswith(".csv"):
        try:
            rows = list(csv.reader(io.StringIO(content)))
        except csv.Error:
            rows = []
        body = ["<div class='table-wrap rendered'><table class='data-table'>"]
        for idx, row in enumerate(rows[:200]):
            if idx == 0:
                body.append(
                    "<thead><tr>"
                    + "".join(f"<th scope='col'>{_esc(c)}</th>" for c in row)
                    + "</tr></thead><tbody>"
                )
            else:
                body.append(
                    "<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in row) + "</tr>"
                )
        if rows:
            body.append("</tbody>")
        body.append("</table></div>")
        return "".join(body)
    if media_type == "application/json" or rel_path.endswith(".json"):
        try:
            pretty = json.dumps(json.loads(content), ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            pretty = content
        return f"<pre class='json-preview'>{_esc(pretty)}</pre>"
    if media_type in {"text/markdown", "text/x-markdown"} or rel_path.endswith(".md"):
        return (
            f"<div class='markdown-preview rendered'>{_render_markdown(content)}</div>"
        )
    if atype in {"txt", "experiment", "generic"} or media_type.startswith("text/"):
        return f"<pre class='text-preview'>{_esc(content)}</pre>"
    return f"<p>Preview not available for {_esc(rel_path)}.</p>"


def _page(title: str, body: str, *, active: str = "gallery") -> bytes:
    def nav_link(href: str, label: str, key: str) -> str:
        current = active == key
        cls = " class='active'" if current else ""
        aria = " aria-current='page'" if current else ""
        return f"<a href='{href}'{cls}{aria}>{label}</a>"

    header = (
        "<a class='skip-link' href='#main'>Skip to content</a>"
        "<header class='site-header'><div class='container header-inner'>"
        "<div class='brand'>jjjardev-stack</div>"
        "<nav class='site-nav' aria-label='Primary'>"
        + nav_link("/", "Gallery", "gallery")
        + nav_link("/audit", "Audit", "audit")
        + "</nav><button id='theme-toggle' type='button' class='theme-toggle' "
        "aria-label='Toggle color theme'>Theme</button></div></header>"
    )
    doc = (
        "<!doctype html><html lang='en' data-theme='system'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{_esc(title)} — jjjardev-stack</title>"
        "<link rel='stylesheet' href='/static/style.css'>"
        "<script defer src='/static/app.js'></script></head><body>"
        f"{header}<main id='main' class='container' tabindex='-1'>{body}</main>"
        "<footer class='site-footer'><div class='container'>jjjardev-stack local viewer · read-only</div></footer>"
        "</body></html>"
    )
    return doc.encode("utf-8")


def _render_gallery(config: Config, query: dict[str, list[str]]) -> bytes:
    q_raw = (query.get("q") or [""])[0].strip()
    q = q_raw.lower()
    type_filter = (query.get("type") or [""])[0].strip().lower()
    tag_raw = (query.get("tag") or [""])[0].strip()
    tag_filter = tag_raw.lower()
    sort = (query.get("sort") or ["updated"])[0]
    manifests = _all_manifests(config)
    tags_by_artifact: dict[str, set[str]] = {}
    if tag_filter:
        store = VaultStore(config)
        try:
            for m in manifests:
                tags: set[str] = set()
                for mid in m.get("source_memory_ids") or []:
                    try:
                        rec = get_memory(store, mid, with_body=False)
                        tags.update(rec.get("tags") or [])
                    except (StackError, ValueError, KeyError):
                        continue
                tags_by_artifact[m.get("id", "")] = tags
        finally:
            store.close()
    rows = []
    for m in manifests:
        latest = _select_version(m)
        if not latest:
            continue
        text = f"{m.get('title', '')} {m.get('type', '')} {m.get('id', '')}".lower()
        if q and q not in text:
            continue
        if type_filter and str(m.get("type", "")).lower() != type_filter:
            continue
        if tag_filter and tag_filter not in tags_by_artifact.get(
            m.get("id", ""), set()
        ):
            continue
        rows.append((m, latest))
    if sort == "title":
        rows.sort(key=lambda x: str(x[0].get("title", "")).lower())
    elif sort == "type":
        rows.sort(
            key=lambda x: (
                str(x[0].get("type", "")),
                str(x[0].get("title", "")).lower(),
            )
        )
    else:
        rows.sort(key=lambda x: str(x[1].get("created_at", "")), reverse=True)
    cards = []
    for m, latest in rows:
        aid = _esc(m.get("id", ""))
        vstatus = str(latest.get("verification_status", "unverified"))
        cards.append(
            "<article class='artifact-card'>"
            f"<div class='card-top'><span class='badge badge-type'>{_esc(m.get('type', ''))}</span>"
            f"<span class='badge badge-{_esc(vstatus)}'>{_esc(_humanize(vstatus))}</span></div>"
            f"<h2><a href='/artifacts/{aid}'>{_esc(m.get('title', 'Untitled'))}</a></h2>"
            f"<p class='meta'>version {_esc(latest.get('version', '1'))} · {_esc(latest.get('created_at', ''))}</p>"
            "</article>"
        )
    type_options = sorted(
        {str(m.get("type", "")) for m in manifests if m.get("type")}
        | ({type_filter} if type_filter else set())
    )
    toolbar = (
        "<section class='page-head'><h1>Artifacts</h1>"
        "<form class='toolbar' method='get' action='/'>"
        f"<label class='field'><span>Search</span><input type='search' name='q' value='{_esc(q_raw)}' placeholder='Search artifact metadata'></label>"
        "<label class='field'><span>Type</span><select name='type'><option value=''>All types</option>"
        + "".join(
            f"<option value='{_esc(t)}' {'selected' if t == type_filter else ''}>{_esc(t)}</option>"
            for t in type_options
        )
        + "</select></label>"
        f"<label class='field'><span>Source-memory tag</span><input type='text' name='tag' value='{_esc(tag_raw)}' placeholder='Tag filter'></label>"
        "<label class='field'><span>Sort</span><select name='sort'>"
        + "".join(
            f"<option value='{_esc(v)}' {'selected' if v == sort else ''}>{_esc(label)}</option>"
            for v, label in (
                ("updated", "Newest"),
                ("title", "Title"),
                ("type", "Type"),
            )
        )
        + "</select></label><button type='submit'>Filter</button></form></section>"
    )
    if cards:
        body = toolbar + "<section class='gallery'>" + "".join(cards) + "</section>"
    elif manifests:
        body = (
            toolbar
            + "<section class='empty-state'><h2>No artifacts match these filters</h2>"
            "<p>Adjust the search or filters, or <a href='/'>clear all filters</a>.</p></section>"
        )
    else:
        body = (
            toolbar
            + "<section class='empty-state'><h2>No artifacts yet</h2><p>Create one with <code>jds artifact create</code>.</p></section>"
        )
    return _page("Artifacts", body, active="gallery")


def _render_detail(
    config: Config, artifact_id: str, query: dict[str, list[str]]
) -> tuple[int, bytes]:
    manifest = _load_manifest(config.artifacts_dir, artifact_id)
    if not manifest:
        return 404, _page(
            "Not found",
            "<section class='empty-state'><h1>Artifact not found</h1><p><a href='/'>Back to gallery</a></p></section>",
            active="",
        )
    ver_param = (query.get("version") or [""])[0].strip()
    if ver_param:
        try:
            version = int(ver_param)
        except ValueError:
            return 404, _page(
                "Not found",
                "<section class='empty-state'><h1>Version not found</h1><p><a href='/'>Back to gallery</a></p></section>",
                active="",
            )
    else:
        version = None
    ver = _select_version(manifest, version)
    if not ver:
        return 404, _page(
            "Not found",
            "<section class='empty-state'><h1>Version not found</h1><p><a href='/'>Back to gallery</a></p></section>",
            active="",
        )
    aid = manifest["id"]
    vnum = int(ver["version"])
    files = ver.get("files", [])
    preview_html = "<p class='muted'>No previewable file in this version.</p>"
    for f in files:
        path = f["path"]
        mt = (
            f.get("media_type")
            or mimetypes.guess_type(path)[0]
            or "application/octet-stream"
        )
        if manifest.get("type") in ACTIVE_TYPES or path.lower().endswith(
            (".html", ".htm", ".svg")
        ):
            src = f"/artifacts/{quote(aid)}/preview/{vnum}/{quote(path)}"
            preview_html = (
                f"<iframe class='preview-frame' title='Artifact preview: {_esc(path)}' "
                f"sandbox='allow-scripts' src='{src}'></iframe>"
            )
            break
        if path.lower().endswith(
            (".md", ".markdown", ".txt", ".json", ".csv")
        ) or mt.startswith("text/"):
            resolved = _artifact_file(config, aid, vnum, path)
            if resolved is not None:
                target = resolved[0]
                text = target.read_text(encoding="utf-8", errors="replace")
                preview_html = _render_preview_inline(ver, path, text, mt)
                break
    file_links = "".join(
        f"<li><a href='/artifacts/{quote(aid)}/file/{vnum}/{quote(f['path'])}'>{_esc(f['path'])}</a>"
        f" <span class='muted'>{_esc(f.get('bytes', 0))} bytes</span></li>"
        for f in files
    )
    version_items = []
    for v in sorted(
        manifest.get("versions", []), key=lambda x: int(x["version"]), reverse=True
    ):
        vn = int(v["version"])
        current = " class='current' aria-current='true'" if vn == vnum else ""
        version_items.append(
            f"<li{current}><a href='/artifacts/{quote(aid)}?version={vn}'>version {vn}</a>"
            f" <span class='muted'>{_esc(v.get('created_at', ''))}</span></li>"
        )
    versions = "".join(version_items)
    store = VaultStore(config)
    sources_html = []
    try:
        for sid in manifest.get("source_memory_ids") or []:
            try:
                rec = get_memory(store, sid, with_body=False)
                vtxt = str(rec.get("verification", "unverified"))
                meta_bits = [
                    f"<span class='badge badge-type'>{_esc(rec.get('type', ''))}</span>",
                    f"<span class='badge badge-{_esc(vtxt)}' data-status='{_esc(vtxt)}'>{_esc(_humanize(vtxt))}</span>",
                ]
                if rec.get("updated_at"):
                    meta_bits.append(
                        f"<span class='muted'>{_esc(rec.get('updated_at'))}</span>"
                    )
                sources_html.append(
                    "<li><article class='source-card memory-card'>"
                    f"<h4>{_esc(rec.get('headline', ''))}</h4>"
                    f"<p class='muted'>{_esc(rec.get('abstract', ''))}</p>"
                    f"<p class='meta'>{' '.join(meta_bits)}</p>"
                    f"<p class='meta mono'>{_esc(sid)}</p></article></li>"
                )
            except (StackError, ValueError, KeyError):
                sources_html.append(
                    f"<li><article class='source-card memory-card'><h4>{_esc(sid)}</h4>"
                    "<p class='meta'><span class='badge badge-unverified'>Missing</span></p></article></li>"
                )
    finally:
        store.close()
    runs_html = ""
    exp = ver.get("experiment")
    if isinstance(exp, dict):
        run_rows = []
        version_root = (config.artifacts_dir / aid / "versions" / str(vnum)).resolve()
        for rid in exp.get("runs") or []:
            if not valid_id(str(rid), "run_"):
                run_rows.append("<li><strong>invalid run id</strong> — skipped</li>")
                continue
            rp = (version_root / "runs" / str(rid) / "run.json").resolve()
            try:
                rp.relative_to(version_root)
            except ValueError:
                run_rows.append("<li><strong>invalid run path</strong> — skipped</li>")
                continue
            try:
                run = json.loads(rp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                run_rows.append(
                    f"<li><strong>{_esc(rid)}</strong> — run record unavailable</li>"
                )
                continue
            detail = (
                f"<li><strong>{_esc(rid)}</strong> — status {_esc(run.get('status'))} · exit {_esc(run.get('exit_code'))} "
                f"· {_esc(run.get('duration_ms'))} ms"
            )
            checks = run.get("output_checksums") or {}
            if checks:
                detail += (
                    "<div class='muted checksum-line'>checksums: "
                    + _esc(
                        ", ".join(
                            f"{name}={meta.get('sha256')}"
                            for name, meta in checks.items()
                            if isinstance(meta, dict)
                        )
                    )
                    + "</div>"
                )
            else:
                detail += "<div class='muted'>checksums: none</div>"
            for key in ("stdout_path", "stderr_path"):
                rel_log = _safe_rel(str(run.get(key) or ""))
                if not rel_log:
                    continue
                lp = (version_root / rel_log).resolve()
                try:
                    lp.relative_to(version_root)
                except ValueError:
                    continue
                if lp.is_file():
                    text = lp.read_text(encoding="utf-8", errors="replace")
                    label = "stdout" if "stdout" in key else "stderr"
                    detail += f"<details><summary>{label} log</summary><pre class='text-preview'>{_esc(text)}</pre></details>"
            run_rows.append(detail + "</li>")
        runs_html = (
            "<section class='panel'><h2>Experiment runs</h2><ul class='run-list'>"
            + ("".join(run_rows) or "<li class='muted'>No runs recorded.</li>")
            + "</ul></section>"
        )
    sources_block = (
        "".join(sources_html) or "<li class='muted'>No source memories cited.</li>"
    )
    files_block = file_links or "<li class='muted'>No files.</li>"
    atype = str(manifest.get("type", ""))
    renderer = str(manifest.get("renderer", ""))
    vstat = str(ver.get("verification_status", "unverified"))
    meta_parts = [
        f"<span class='badge badge-type'>{_esc(atype)}</span>",
        f"<span>version {vnum}</span>",
    ]
    if renderer and renderer != atype:
        meta_parts.append(f"<span>renderer: {_esc(renderer)}</span>")
    meta_parts.append(
        f"<span class='badge badge-{_esc(vstat)}' data-status='{_esc(vstat)}'>{_esc(_humanize(vstat))}</span>"
    )
    body = (
        f"<p><a href='/'>&larr; Back to gallery</a></p>"
        f"<section class='page-head'><div><h1>{_esc(manifest.get('title', 'Untitled'))}</h1>"
        f"<p class='meta'>{' · '.join(meta_parts)}</p></div></section>"
        "<div class='detail-layout'><section class='preview-pane panel'>"
        f"<h2>Preview</h2>{preview_html}</section>"
        "<aside class='sidebar'>"
        f"<section class='panel'><h2>Sources</h2><ul class='source-list'>{sources_block}</ul></section>"
        f"<section class='panel'><h2>Files</h2><ul class='file-list'>{files_block}</ul></section>"
        f"{runs_html}"
        f"<section class='panel'><h2>Versions</h2><ul class='version-list'>{versions}</ul></section>"
        "</aside></div>"
    )
    return 200, _page(manifest.get("title", "Artifact"), body, active="gallery")


def _render_audit(config: Config, query: dict[str, list[str]]) -> bytes:
    actor = (query.get("actor") or [""])[0].strip() or None
    action = (query.get("action") or [""])[0].strip() or None
    status = (query.get("status") or [""])[0].strip() or None
    has_filters = bool(actor or action or status)
    records = read_audit(config.root, actor=actor, action=action, status=status)
    records.reverse()
    rows = []
    for r in records[:500]:
        st = str(r.get("status", ""))
        rows.append(
            "<tr>"
            f"<td>{_esc(r.get('timestamp', ''))}</td><td>{_esc(r.get('actor', ''))}</td>"
            f"<td>{_esc(r.get('action', ''))}</td><td>{_esc(', '.join(r.get('target_ids') or []))}</td>"
            f"<td><span class='badge badge-{_esc(st)}' data-status='{_esc(st)}'>{_esc(_humanize(st))}</span></td>"
            f"<td>{_esc(r.get('error') or '')}</td>"
            "</tr>"
        )
    empty_msg = (
        "No audit records match these filters. <a href='/audit'>Clear filters</a>."
        if has_filters
        else "No audit records."
    )
    toolbar = (
        "<section class='page-head'><h1>Audit log</h1>"
        "<form class='toolbar' method='get' action='/audit'>"
        f"<label class='field'><span>Actor</span><input type='text' name='actor' value='{_esc(actor or '')}' placeholder='agent'></label>"
        f"<label class='field'><span>Action</span><input type='text' name='action' value='{_esc(action or '')}' placeholder='memory.add'></label>"
        f"<label class='field'><span>Status</span><input type='text' name='status' value='{_esc(status or '')}' placeholder='ok'></label>"
        "<button type='submit'>Filter</button></form></section>"
    )
    cap_note = (
        "<p class='muted'>Showing the newest 500 records.</p>"
        if len(records) > 500
        else ""
    )
    table = (
        "<div class='table-wrap'><table class='audit-table'>"
        "<caption class='sr-only'>Audit log records</caption>"
        "<thead><tr><th scope='col'>Time</th><th scope='col'>Actor</th><th scope='col'>Action</th>"
        "<th scope='col'>Targets</th><th scope='col'>Status</th><th scope='col'>Error</th></tr></thead><tbody>"
        + ("".join(rows) or f"<tr><td colspan='6' class='muted'>{empty_msg}</td></tr>")
        + "</tbody></table></div>"
    )
    return _page("Audit", toolbar + cap_note + table, active="audit")


def make_handler(config: Config, token: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "jjjardev-stack/0.1"

        def log_message(self, fmt: str, *args: object) -> None:  # never log tokens
            return

        def _authed(self, qs: dict[str, list[str]]) -> tuple[bool, bool]:
            qtok = (qs.get("token") or [None])[0]
            cookie_hdr = self.headers.get("Cookie") or ""
            cookie_val = ""
            for part in cookie_hdr.split(";"):
                part = part.strip()
                if part.startswith(COOKIE_NAME + "="):
                    cookie_val = part[len(COOKIE_NAME) + 1 :]
            token_b = token.encode("utf-8", "surrogatepass")
            if qtok is not None and hmac.compare_digest(
                qtok.encode("utf-8", "surrogatepass"), token_b
            ):
                return True, True
            if cookie_val and hmac.compare_digest(
                cookie_val.encode("utf-8", "surrogatepass"), token_b
            ):
                return True, False
            return False, False

        def _send(
            self,
            status: int,
            body: bytes,
            ctype: str = "text/html; charset=utf-8",
            extra: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _unauth(self) -> None:
            self._send(401, b"Unauthorized\n", "text/plain; charset=utf-8")

        def _redirect(self, location: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            qs = parse_qs(parsed.query, keep_blank_values=True)
            authed, via_query = self._authed(qs)
            if not authed:
                self._unauth()
                return
            cookie = f"{COOKIE_NAME}={token}; HttpOnly; SameSite=Strict; Path=/"
            extra_cookie = {"Set-Cookie": cookie}
            path = parsed.path
            if via_query:
                rest = [(k, v) for k, vs in qs.items() if k != "token" for v in vs]
                target = path + ("?" + urlencode(rest) if rest else "")
                self._redirect(target, extra_cookie)
                return
            if path in ("/", ""):
                self._send(
                    200,
                    _render_gallery(config, qs),
                    extra=extra_cookie if via_query else None,
                )
                return
            if path == "/audit":
                self._send(200, _render_audit(config, qs))
                return
            if path.startswith("/static/"):
                rel = _safe_rel(unquote(path[len("/static/") :]))
                if rel is None:
                    self._send(404, b"Not found\n", "text/plain; charset=utf-8")
                    return
                target = (_STATIC_DIR / rel).resolve()
                try:
                    target.relative_to(_STATIC_DIR.resolve())
                except ValueError:
                    self._send(404, b"Not found\n", "text/plain; charset=utf-8")
                    return
                if not target.is_file():
                    self._send(404, b"Not found\n", "text/plain; charset=utf-8")
                    return
                ctype = (
                    mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                )
                if ctype.startswith("text/") or ctype in {
                    "application/javascript",
                    "application/json",
                }:
                    ctype += "; charset=utf-8"
                self._send(200, target.read_bytes(), ctype)
                return
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2 and parts[0] == "artifacts":
                aid = parts[1]
                if len(parts) == 2:
                    status, body = _render_detail(config, aid, qs)
                    self._send(status, body)
                    return
                if len(parts) >= 5 and parts[2] in {"file", "preview"}:
                    mode, ver_s, rel_raw = parts[2], parts[3], "/".join(parts[4:])
                    try:
                        vnum = int(ver_s)
                    except ValueError:
                        self._send(404, b"Not found\n", "text/plain; charset=utf-8")
                        return
                    resolved = _artifact_file(config, aid, vnum, unquote(rel_raw))
                    if resolved is None:
                        self._send(404, b"Not found\n", "text/plain; charset=utf-8")
                        return
                    target, meta, _ver = resolved
                    data = target.read_bytes()
                    raw_ctype = (
                        meta.get("media_type")
                        or mimetypes.guess_type(target.name)[0]
                        or "application/octet-stream"
                    )
                    base_ctype = raw_ctype.split(";", 1)[0].strip().lower()
                    active = base_ctype in {
                        "text/html",
                        "image/svg+xml",
                        "application/xhtml+xml",
                    }
                    safe_name = (
                        re.sub(r"[^A-Za-z0-9._-]", "_", target.name) or "artifact-file"
                    )
                    if mode == "file":
                        headers = {
                            "Content-Disposition": f'attachment; filename="{safe_name}"'
                        }
                        if active:
                            headers["Content-Security-Policy"] = "sandbox"
                        self._send(200, data, base_ctype, headers)
                    else:
                        if not active:
                            self._send(404, b"Not found\n", "text/plain; charset=utf-8")
                            return
                        headers = {
                            "Content-Security-Policy": "sandbox allow-scripts; default-src 'none'; img-src data: blob:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:",
                        }
                        self._send(200, data, base_ctype, headers)
                    return
            self._send(404, b"Not found\n", "text/plain; charset=utf-8")

        def _method_not_allowed(self) -> None:
            parsed = urlsplit(self.path)
            qs = parse_qs(parsed.query, keep_blank_values=True)
            authed, _ = self._authed(qs)
            if not authed:
                self._unauth()
                return
            self._send(
                405,
                b"Method not allowed\n",
                "text/plain; charset=utf-8",
                {"Allow": "GET"},
            )

        do_POST = _method_not_allowed
        do_PUT = _method_not_allowed
        do_DELETE = _method_not_allowed
        do_PATCH = _method_not_allowed
        do_HEAD = _method_not_allowed

    return Handler


def _runtime_status_path(config: Config):
    import hashlib
    import tempfile
    from pathlib import Path

    base_raw = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    base = (
        Path(base_raw)
        if base_raw
        else Path(tempfile.gettempdir()) / f"jds-{getattr(os, 'getuid', lambda: 0)()}"
    )
    digest = hashlib.sha256(str(config.root.resolve()).encode("utf-8")).hexdigest()[:16]
    return base / "jds" / f"serve-{digest}.json"


def _write_runtime_status(config: Config, *, url: str, host: str, port: int) -> None:
    import json as _json
    import tempfile as _tempfile
    from pathlib import Path

    path = _runtime_status_path(config)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            path.parent.chmod(0o700)
        except OSError:
            pass
        record = {
            "pid": os.getpid(),
            "url": url,
            "host": host,
            "port": int(port),
            "workspace": str(config.root.resolve()),
            "started_at": now_iso(),
        }
        fd, tmp_name = _tempfile.mkstemp(
            dir=str(path.parent), prefix=".serve-", suffix=".tmp"
        )
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                _json.dump(record, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(tmp_name, path)
            Path(path).chmod(0o600)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError:
        pass


def _remove_runtime_status(config: Config) -> None:
    try:
        _runtime_status_path(config).unlink()
    except OSError:
        pass


def read_serve_status(config: Config) -> dict:
    """Return running viewer status from the 0600 runtime file outside workspace."""
    import json as _json

    path = _runtime_status_path(config)
    if not path.is_file():
        return {"running": False}
    try:
        record = _json.loads(path.read_text(encoding="utf-8"))
        pid = int(record.get("pid"))
    except (OSError, ValueError, TypeError):
        return {"running": False}
    try:
        os.kill(pid, 0)
    except OSError:
        try:
            path.unlink()
        except OSError:
            pass
        return {"running": False}
    return {
        "running": True,
        "url": record.get("url"),
        "host": record.get("host"),
        "port": record.get("port"),
        "pid": pid,
        "workspace": record.get("workspace"),
    }


def serve(
    config: Config,
    *,
    host: str | None = None,
    port: int | None = None,
    json_startup: bool = False,
) -> int:
    token, _source = resolve_token(config)
    configured_host = str(config.get("web", "host", "127.0.0.1"))
    if host is None and configured_host not in {"127.0.0.1", "localhost", "::1"}:
        raise UsageError("non-loopback web.host requires an explicit --host flag")
    bind_host = host or configured_host
    explicit_port = port is not None
    base_port = int(port if port is not None else config.get("web", "port", 8770))
    handler = make_handler(config, token)
    server = None
    chosen_port = base_port
    attempts = 1 if explicit_port else 100
    last_exc: OSError | None = None
    for offset in range(attempts):
        candidate = base_port + offset
        if candidate > 65535:
            break
        try:
            server = ThreadingHTTPServer((bind_host, candidate), handler)
            chosen_port = int(server.server_address[1])
            break
        except OSError as exc:
            last_exc = exc
            if explicit_port:
                break
    if server is None:
        raise UsageError(f"cannot bind {bind_host}:{base_port}: {last_exc}")
    url = f"http://{bind_host}:{chosen_port}/?token={quote(token, safe='')}"
    startup = {"url": url, "host": bind_host, "port": chosen_port}
    _write_runtime_status(config, url=url, host=bind_host, port=chosen_port)
    if json_startup:
        import sys

        sys.stdout.write(json.dumps(startup) + "\n")
        sys.stdout.flush()
    else:
        import sys

        sys.stderr.write(f"jjjardev-stack viewer: {url}\n")
        sys.stderr.write("token is in the startup URL only; Ctrl-C stops\n")
        sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _remove_runtime_status(config)
        server.server_close()
    return 0
