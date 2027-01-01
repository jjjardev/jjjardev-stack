"""Command-line interface for jds (section 5.3)."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shlex
import shutil
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import __version__
from .audit import append_audit, read_audit, recent_other_activity
from .config import Config, default_toml, load_config
from .docs import docs_drift_warnings, refresh_workspace_docs
from .errors import DomainError, StackError, UsageError
from .lock import workspace_lock
from .models import now_iso, parse_iso
from .security import secret_scan_hits
from .vaults import VaultStore

_ASSERTED_REVIEW_DAYS = 30


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise UsageError(message)


def _preprocess(argv: list[str]) -> tuple[list[str], dict[str, Any]]:
    rest: list[str] = []
    opts: dict[str, Any] = {"json": False, "workspace": None, "config": None}
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--json":
            opts["json"] = True
            i += 1
        elif tok == "--workspace":
            if i + 1 >= len(argv):
                raise UsageError("--workspace requires a path")
            opts["workspace"] = argv[i + 1]
            i += 2
        elif tok.startswith("--workspace="):
            opts["workspace"] = tok.split("=", 1)[1]
            i += 1
        elif tok == "--config":
            if i + 1 >= len(argv):
                raise UsageError("--config requires a path")
            opts["config"] = argv[i + 1]
            i += 2
        elif tok.startswith("--config="):
            opts["config"] = tok.split("=", 1)[1]
            i += 1
        else:
            rest.append(tok)
            i += 1
    return rest, opts


GLOBAL_OPTIONS_HELP = (
    "Global options accepted by every command: --json, --workspace PATH, --config PATH"
)


def _add_global_help(parser: argparse.ArgumentParser) -> None:
    """Attach the preprocessed global-option help to every subcommand parser."""
    if not parser.epilog:
        parser.epilog = GLOBAL_OPTIONS_HELP
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                _add_global_help(sub)


def _build_parser() -> _Parser:
    p = _Parser(
        prog="jds",
        description="jjjardev-stack: local-first verified memory, research, handoff, and artifacts",
        epilog=GLOBAL_OPTIONS_HELP,
    )
    p.add_argument("--version", action="version", version=f"jds {__version__}")
    p.add_argument(
        "--json", action="store_true", help="emit exactly one JSON document on stdout"
    )
    p.add_argument("--workspace", metavar="PATH", help="workspace root override")
    p.add_argument("--config", metavar="PATH", help="config file path override")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)

    init = sub.add_parser("init", help="initialize a workspace")
    init.add_argument(
        "--refresh-docs",
        action="store_true",
        help="overwrite workspace SKILL.md, AGENTS.md, and skill_reference from installed jds without changing state",
    )
    sub.add_parser("check", help="verify storage, artifacts, and handoff")
    sub.add_parser("status", help="read-only workspace orientation summary")

    exp = sub.add_parser("export", help="export workspace archive")
    exp.add_argument("--out", required=True)
    res = sub.add_parser("restore", help="restore workspace archive")
    res.add_argument("archive")
    log = sub.add_parser("log", help="read audit log")
    log.add_argument("--tail", type=int, default=None)
    log.add_argument(
        "--since", default=None, help="only records at/after ISO timestamp"
    )
    log.add_argument("--actor", default=None)
    log.add_argument("--action", default=None)
    log.add_argument("--status", default=None)
    log.add_argument("--harness", default=None)

    m = sub.add_parser("memory", help="memory operations")
    msub = m.add_subparsers(dest="memory_command", required=True, parser_class=_Parser)
    madd = msub.add_parser(
        "add", help="create short-term, long-term, or temporary memory"
    )
    madd.add_argument("type", choices=["short_term", "long_term", "temporary"])
    madd.add_argument("--headline", required=True)
    madd.add_argument("--abstract", required=True)
    body_group = madd.add_mutually_exclusive_group()
    body_group.add_argument("--body", default=None)
    body_group.add_argument("--body-file", default=None)
    madd.add_argument("--tag", action="append", default=[])
    madd.add_argument("--project", default=None)
    madd.add_argument("--importance", type=float, default=None)
    madd.add_argument("--confidence", type=float, default=None)
    madd.add_argument("--ttl-hours", type=float, default=None)
    madd.add_argument("--task-id", default=None)
    madd.add_argument("--pinned", action="store_true")
    madd.add_argument("--from-claim", action="append", default=[])
    mshow = msub.add_parser("show", help="show one memory card")
    mshow.add_argument("id")
    mshow.add_argument("--body", action="store_true")
    mlist = msub.add_parser("list", help="list memory cards")
    mlist.add_argument(
        "--type",
        dest="type",
        choices=["raw", "distilled", "short_term", "long_term", "temporary"],
        default=None,
    )
    mlist.add_argument("--tag", default=None)
    mlist.add_argument("--project", default=None)
    mlist.add_argument(
        "--all",
        dest="include_inactive",
        action="store_true",
        help="include promoted, archived, superseded, and expired cards",
    )
    mlist.add_argument(
        "--limit", type=int, default=None, help="maximum number of cards to return"
    )
    mlist.add_argument("--offset", type=int, default=0, help="number of cards to skip")
    mlist.add_argument(
        "--stale-days",
        dest="stale_days",
        type=int,
        default=None,
        help="only asserted cards not updated in this many days",
    )
    mupd = msub.add_parser("update", help="update short-term or temporary memory")
    mupd.add_argument("id")
    mupd.add_argument("--headline", default=None)
    mupd.add_argument("--abstract", default=None)
    mupd.add_argument("--body", default=None)
    mupd.add_argument("--importance", type=float, default=None)
    mupd.add_argument("--confidence", type=float, default=None)
    mupd.add_argument("--pinned", action="store_true", default=None)
    msup = msub.add_parser("supersede", help="supersede a long-term memory")
    msup.add_argument("old_id")
    msup.add_argument("--headline", required=True)
    msup.add_argument("--abstract", required=True)
    msup.add_argument("--body", required=True)
    msup.add_argument("--from-claim", action="append", default=[])
    msup.add_argument("--tag", action="append", default=None)
    msup.add_argument("--project", default=None)
    msup.add_argument("--importance", type=float, default=None)
    msup.add_argument("--confidence", type=float, default=None)
    mdel = msub.add_parser("delete", help="delete a memory with --yes")
    mdel.add_argument("id")
    mdel.add_argument("--yes", action="store_true")
    mconfirm = msub.add_parser(
        "confirm", help="refresh the review timestamp on an asserted memory"
    )
    mconfirm.add_argument("id")

    se = sub.add_parser("search", help="hybrid memory search")
    se.add_argument("query")
    se.add_argument("--type", dest="vault_type", default=None)
    se.add_argument("--tag", action="append", default=[])
    se.add_argument("--project", default=None)
    se.add_argument("--limit", type=int, default=None)
    se.add_argument("--seed", action="append", default=[])
    se.add_argument("--graph", choices=["on", "off"], default="on")

    lk = sub.add_parser("link", help="create a typed memory edge")
    lk.add_argument("src")
    lk.add_argument("relation")
    lk.add_argument("dst")
    lk.add_argument("--weight", type=float, default=1.0)
    lk.add_argument("--evidence", default=None)
    ul = sub.add_parser("unlink", help="deactivate an active edge")
    ul.add_argument("edge_id")
    ls = sub.add_parser("links", help="list active edges for a memory")
    ls.add_argument("id")

    con = sub.add_parser("consolidate", help="promote or archive short-term memory")
    con.add_argument("--dry-run", action="store_true")
    sub.add_parser("cleanup", help="delete expired temporary memories")

    ing = sub.add_parser("ingest", help="fetch URLs and store raw snapshots")
    ing.add_argument("urls", nargs="+")
    disc = sub.add_parser("discover", help="discover candidate URLs via providers")
    disc.add_argument("query")
    disc.add_argument("--limit", type=int, default=5)
    rq = sub.add_parser("research", help="research candidates and store raw snapshots")
    rq.add_argument("query")
    rq.add_argument("--urls", nargs="+", default=None)
    rq.add_argument("--candidates", default=None)
    rq.add_argument("--limit", type=int, default=None)

    ver = sub.add_parser(
        "verify", help="verify a quote against a raw snapshot without writing"
    )
    ver.add_argument("--raw", required=True)
    ver.add_argument("--url", required=True)
    ver.add_argument("--quote", required=True)

    claim = sub.add_parser("claim", help="distilled claim operations")
    csub = claim.add_subparsers(
        dest="claim_command", required=True, parser_class=_Parser
    )
    cadd = csub.add_parser("add", help="store a distilled claim")
    cadd.add_argument("--raw", required=True)
    cadd.add_argument("--url", required=True)
    cadd.add_argument("--quote", required=True)
    cadd.add_argument("--claim", required=True)
    cadd.add_argument("--section", default=None)
    cadd.add_argument(
        "--force",
        action="store_true",
        help="store a claim even when the same raw ID and normalized quote already exist",
    )
    aud = sub.add_parser("audit", help="recheck distilled claims (default: all)")
    grp = aud.add_mutually_exclusive_group()
    grp.add_argument("--all", action="store_true")
    grp.add_argument("--id", dest="claim_id", default=None)

    ho = sub.add_parser("handoff", help="pointer handoff operations")
    hsub = ho.add_subparsers(
        dest="handoff_command", required=True, parser_class=_Parser
    )
    hsub.add_parser("show", help="show the handoff record")
    hset = hsub.add_parser("set", help="write the handoff record")
    hset.add_argument("--task", required=True)
    hset.add_argument("--memory", action="append", default=[])
    hset.add_argument("--next-action", default=None)
    hset.add_argument("--gate", default=None)
    hset.add_argument(
        "--expect",
        default=None,
        help="only write if current handoff updated_at equals this value",
    )
    hsub.add_parser("validate", help="validate the handoff and references")
    hr = sub.add_parser("resume", help="print the handoff and memory cards")
    hr.add_argument("--open", dest="open_n", type=int, default=0)

    art = sub.add_parser("artifact", help="artifact operations")
    asub = art.add_subparsers(
        dest="artifact_command", required=True, parser_class=_Parser
    )
    ac = asub.add_parser("create", help="create an artifact or append a version")
    ac.add_argument("--type", dest="artifact_type", required=True)
    ac.add_argument("--title", required=True)
    ac.add_argument("--file", action="append", default=[])
    ac.add_argument("--source", action="append", default=[])
    ac.add_argument("--renderer", default=None)
    ac.add_argument("--version-of", default=None)
    ac.add_argument("--entry-command", default=None)
    ac.add_argument("--input", action="append", default=[])
    ac.add_argument("--output", action="append", default=[])
    al = asub.add_parser("list", help="list artifact metadata")
    al.add_argument("--type", dest="artifact_type", default=None)
    al.add_argument("--query", default=None)
    ash = asub.add_parser("show", help="show artifact manifest metadata")
    ash.add_argument("id")
    ash.add_argument("--version", type=int, default=None)
    ao = asub.add_parser("open", help="write or return one artifact file")
    ao.add_argument("id")
    ao.add_argument("--file", required=True)
    ao.add_argument("--version", type=int, default=None)
    ar = asub.add_parser("run", help="run an experiment version")
    ar.add_argument("id")
    ar.add_argument("--version", type=int, default=None)

    sv = sub.add_parser("serve", help="start the local read-only viewer")
    sv.add_argument("--host", default=None)
    sv.add_argument("--port", type=int, default=None)
    sv.add_argument(
        "--status",
        action="store_true",
        help="print the running viewer URL from the 0600 runtime status file",
    )
    _add_global_help(p)
    return p


def _emit_json(data: Any) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
    sys.stdout.flush()


_CARD_KEYS = {"id", "type", "headline", "abstract", "link_count"}
_EDGE_KEYS = {"id", "src_id", "dst_id", "relation", "weight", "version"}


def _is_card(value: Any) -> bool:
    return isinstance(value, dict) and _CARD_KEYS <= set(value)


def _is_edge(value: Any) -> bool:
    return isinstance(value, dict) and _EDGE_KEYS <= set(value)


def _human_card(
    card: dict[str, Any], *, bullet: bool = False, scores: bool = False
) -> str:
    prefix = "- " if bullet else ""
    indent = "  " if bullet else ""
    lines = [f"{prefix}{card.get('id')} [{card.get('type')}] {card.get('headline')}"]
    if card.get("abstract"):
        lines.append(f"{indent}abstract: {card['abstract']}")
    if card.get("tags"):
        lines.append(f"{indent}tags: {', '.join(str(t) for t in card['tags'])}")
    if card.get("project") is not None:
        lines.append(f"{indent}project: {card['project']}")
    lines.append(
        f"{indent}verification: {card.get('verification')} · status: {card.get('status')} "
        f"· confidence: {card.get('confidence')} · importance: {card.get('importance')} "
        f"· links: {card.get('link_count')}"
    )
    if card.get("updated_at"):
        lines.append(f"{indent}updated_at: {card['updated_at']}")
    if card.get("expires_at"):
        lines.append(f"{indent}expires_at: {card['expires_at']}")
    if scores:
        bits = [
            f"{key}: {card[key]}"
            for key in ("score", "similarity", "activation", "recency")
            if key in card
        ]
        if bits:
            lines.append(f"{indent}" + " · ".join(bits))
    for extra in (
        "kind",
        "raw_id",
        "source_url",
        "quote",
        "quote_start",
        "quote_end",
        "audit_error",
        "audited_at",
        "promoted_to",
        "task_id",
    ):
        if card.get(extra) is not None:
            lines.append(f"{indent}{extra}: {card[extra]}")
    if "body" in card:
        lines.append(f"{indent}body: {card.get('body', '')}")
    return "\n".join(lines)


def _human_edge(edge: dict[str, Any]) -> str:
    lines = [
        f"id: {edge.get('id')}",
        f"src_id: {edge.get('src_id')}",
        f"dst_id: {edge.get('dst_id')}",
        f"relation: {edge.get('relation')}",
        f"weight: {edge.get('weight')}",
        f"version: {edge.get('version')}",
        f"active: {str(bool(edge.get('active'))).lower()}",
    ]
    if edge.get("evidence_id") is not None:
        lines.append(f"evidence_id: {edge['evidence_id']}")
    if edge.get("updated_at"):
        lines.append(f"updated_at: {edge['updated_at']}")
    return "\n".join(lines)


def _is_handoff_record(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and value.get("schema_version") == 1
        and isinstance(value.get("task"), str)
        and isinstance(value.get("memories"), list)
        and "updated_at" in value
    )


def _human_handoff(record: dict[str, Any]) -> str:
    lines = [f"task: {record.get('task', '')}"]
    if record.get("next_action"):
        lines.append(f"next_action: {record['next_action']}")
    if record.get("gate"):
        lines.append(f"gate: {record['gate']}")
    if record.get("memories"):
        lines.append("handoff references:")
        for entry in record["memories"]:
            lines.append(f"- {entry.get('id')}: {entry.get('why')}")
    if record.get("updated_at"):
        lines.append(f"updated_at: {record['updated_at']}")
    return "\n".join(lines)


def _is_artifact_summary(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and "id" in value
        and "title" in value
        and "type" in value
        and "version" in value
    )


def _human_artifact_summary(item: dict[str, Any]) -> str:
    return (
        f"{item.get('id')} [{item.get('type')}] {item.get('title')} — "
        f"v{item.get('version')} · {item.get('verification_status')} · "
        f"{item.get('updated_at', '')}"
    ).strip()


def _selected_version_for_human(manifest: dict[str, Any]) -> dict[str, Any] | None:
    selected = manifest.get("selected_version")
    if isinstance(selected, dict):
        return selected
    versions = [v for v in manifest.get("versions", []) if isinstance(v, dict)]
    if not versions:
        return None
    return max(versions, key=lambda v: int(v.get("version", 0)))


def _human_manifest(manifest: dict[str, Any]) -> str:
    ver = _selected_version_for_human(manifest) or {}
    sources = manifest.get("source_memory_ids") or []
    lines = [
        f"id: {manifest.get('id')}",
        f"title: {manifest.get('title')}",
        f"type: {manifest.get('type')} · renderer: {manifest.get('renderer')}",
    ]
    if ver:
        latest = manifest.get("latest_version")
        suffix = (
            f" (latest {latest})" if latest and latest != ver.get("version") else ""
        )
        lines.append(f"version: {ver.get('version')}{suffix}")
        lines.append(f"verification: {ver.get('verification_status')}")
    lines.append(f"created_at: {manifest.get('created_at')}")
    lines.append(f"updated_at: {manifest.get('updated_at')}")
    lines.append(f"sources: {', '.join(sources) if sources else 'none'}")
    entries = ver.get("files") if isinstance(ver, dict) else None
    if isinstance(entries, list):
        lines.append(f"files ({len(entries)}):")
        for item in entries:
            if not isinstance(item, dict):
                continue
            lines.append(
                f"- {item.get('path')} ({item.get('bytes')} bytes, sha256 {item.get('sha256')})"
            )
        if not entries:
            lines.append("- none")
    exp = ver.get("experiment") if isinstance(ver, dict) else None
    if isinstance(exp, dict):
        lines.append("experiment:")
        lines.append(f"  entry: {' '.join(str(x) for x in exp.get('entry') or [])}")
        lines.append(
            f"  inputs: {', '.join(str(x) for x in exp.get('inputs') or []) or 'none'}"
        )
        lines.append(
            f"  outputs: {', '.join(str(x) for x in exp.get('outputs') or []) or 'none'}"
        )
        runs = exp.get("runs") or []
        lines.append(f"  runs: {', '.join(str(x) for x in runs) if runs else 'none'}")
    return "\n".join(lines)


def _human_run(run: dict[str, Any]) -> str:
    lines = [
        f"run_id: {run.get('run_id')}",
        f"artifact_id: {run.get('artifact_id')} · version: {run.get('version')}",
        (
            f"status: {run.get('status')} · exit_code: {run.get('exit_code')} · "
            f"duration_ms: {run.get('duration_ms')}"
        ),
        f"entry: {' '.join(str(x) for x in run.get('entry') or [])}",
    ]
    if run.get("started_at") or run.get("ended_at"):
        lines.append(
            f"started_at: {run.get('started_at')} · ended_at: {run.get('ended_at')}"
        )
    if run.get("stdout_path"):
        lines.append(f"stdout_path: {run['stdout_path']}")
    if run.get("stderr_path"):
        lines.append(f"stderr_path: {run['stderr_path']}")
    checks = run.get("output_checksums") or {}
    if checks:
        lines.append("output_checksums:")
        for name, meta in checks.items():
            if isinstance(meta, dict):
                lines.append(
                    f"- {name}: sha256={meta.get('sha256')} bytes={meta.get('bytes')}"
                )
    else:
        lines.append("output_checksums: none")
    return "\n".join(lines)


def _human(data: Any) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, list):
        if not data:
            return "none"
        if all(_is_card(item) for item in data):
            return "\n\n".join(_human_card(item) for item in data)
        if all(_is_edge(item) for item in data):
            return "\n\n".join(_human_edge(item) for item in data)
        if all(_is_artifact_summary(item) for item in data):
            return "\n".join(_human_artifact_summary(item) for item in data)
        return "\n".join(_human(item) for item in data)
    if isinstance(data, dict):
        if "running" in data and "workspace" not in data:
            if not data.get("running"):
                return "running: false"
            lines = ["running: true"]
            for key in ("url", "host", "port", "pid", "workspace"):
                if data.get(key) is not None:
                    lines.append(f"{key}: {data[key]}")
            return "\n".join(lines)
        if (
            "workspace" in data
            and "version" in data
            and "docs" in data
            and "handoff" in data
        ):
            lines = [
                f"workspace: {data.get('workspace')}",
                f"version: {data.get('version')}",
            ]
            docs = data.get("docs") or {}
            lines.append(f"docs_version: {docs.get('version')}")
            for warning in docs.get("drift") or []:
                lines.append(f"docs_drift: {warning}")
            handoff_summary = data.get("handoff")
            if handoff_summary:
                lines.append(f"handoff_task: {handoff_summary.get('task')}")
                lines.append(f"handoff_updated_at: {handoff_summary.get('updated_at')}")
            if data.get("handoff_error"):
                lines.append(f"handoff_error: {data['handoff_error']}")
            stale = data.get("stale_handoff_cards") or []
            if stale:
                lines.append(f"stale_handoff_cards: {', '.join(stale)}")
            lines.append(f"lock_busy: {str(bool(data.get('lock_busy'))).lower()}")
            viewer = data.get("viewer") or {}
            lines.append(f"viewer_running: {str(bool(viewer.get('running'))).lower()}")
            for record in data.get("recent_activity") or []:
                bits = [
                    str(record.get(key))
                    for key in (
                        "timestamp",
                        "action",
                        "harness",
                        "session_id",
                        "target_ids",
                    )
                    if record.get(key)
                ]
                lines.append("recent: " + " · ".join(bits))
            return "\n".join(lines)
        if (
            "handoff" in data
            and "cards" in data
            and isinstance(data.get("handoff"), dict)
        ):
            ho = data["handoff"]
            lines = [f"task: {ho.get('task', '')}"]
            if ho.get("next_action"):
                lines.append(f"next_action: {ho['next_action']}")
            if ho.get("gate"):
                lines.append(f"gate: {ho['gate']}")
            if ho.get("memories"):
                lines.append("handoff references:")
                for entry in ho.get("memories") or []:
                    lines.append(f"- {entry.get('id')}: {entry.get('why')}")
            if data.get("cards"):
                lines.append("cards:")
            for card in data.get("cards") or []:
                lines.append(_human_card(card, bullet=True))
            if data.get("opened"):
                lines.append("opened bodies:")
                for item in data["opened"]:
                    lines.append(f"--- {item.get('id')} ---")
                    lines.append(str(item.get("body", "")))
            return "\n".join(lines)

        if set(data) == {"handoff"}:
            ho = data.get("handoff")
            return _human_handoff(ho) if isinstance(ho, dict) else "no handoff"
        if "valid" in data and _is_handoff_record(data.get("handoff")):
            prefix = "valid: true" if data.get("valid") else "valid: false"
            return prefix + "\n" + _human_handoff(data["handoff"])
        if _is_handoff_record(data):
            return _human_handoff(data)
        if _is_card(data):
            return _human_card(data, scores=True)
        if _is_edge(data):
            return _human_edge(data)
        if "versions" in data and isinstance(data.get("versions"), list):
            return _human_manifest(data)
        if "run_id" in data and "artifact_id" in data and "status" in data:
            return _human_run(data)
        if "results" in data and isinstance(data.get("results"), list):
            lines = []
            if data.get("query") is not None:
                lines.append(f"query: {data.get('query')}")
            lines.append(f"retrieval_mode: {data.get('retrieval_mode')}")
            if "graph" in data:
                lines.append(f"graph: {str(bool(data.get('graph'))).lower()}")
            results = data["results"]
            if not results:
                lines.append("results: none")
            for card in results:
                lines.append(_human_card(card, bullet=True, scores=True))
            return "\n".join(lines)

        lines = []
        for key in (
            "id",
            "type",
            "title",
            "headline",
            "abstract",
            "status",
            "verification",
            "importance",
            "confidence",
            "path",
            "task",
            "updated_at",
            "count",
            "body",
            "url",
            "provider",
            "verified",
            "reason",
            "workspace",
            "initialized",
            "dry_run",
            "deleted",
            "restored_files",
            "archive",
            "out",
            "files",
            "bytes",
            "sha256",
        ):
            if key in data and data[key] is not None:
                value = data[key]
                if isinstance(value, bool):
                    value = str(value).lower()
                elif isinstance(value, list):
                    value = ", ".join(str(item) for item in value) or "none"
                lines.append(f"{key}: {value}")
        if "defects" in data:
            lines.append("ok" if data.get("ok") else "defects:")
            lines.extend(f"- {d}" for d in data.get("defects") or [])
        if "promoted" in data or "archived" in data:
            for entry in data.get("promoted") or []:
                target = entry.get("promoted_to") if isinstance(entry, dict) else None
                mid = entry.get("id") if isinstance(entry, dict) else entry
                lines.append(
                    f"promote: {mid}" + (f" -> {target}" if target else " (planned)")
                )
            for entry in data.get("archived") or []:
                mid = entry.get("id") if isinstance(entry, dict) else entry
                lines.append(f"archive: {mid}")
        if "candidates" in data:
            if data.get("report_id"):
                lines.append(f"report_id: {data['report_id']}")
            for c in data["candidates"]:
                lines.append(
                    f"{c.get('status')}: {c.get('url')} {c.get('reason') or ''}".strip()
                )
            for warning in data.get("warnings") or []:
                lines.append(f"warning: {warning}")
        if "checked" in data and "rows" in data:
            lines.append(
                f"audit: {'ok' if data.get('ok') else 'failed'} · checked {data.get('checked')} "
                f"· passed {data.get('passed')} · failed {data.get('failed')}"
            )
            for row in data.get("rows") or []:
                lines.append(
                    f"- {row.get('id')} [{row.get('verification')}] "
                    f"{'pass' if row.get('passed') else 'fail'}"
                    + (f": {row.get('reason')}" if row.get("reason") else "")
                )
        if "records" in data and isinstance(data.get("records"), list):
            for rec in data["records"]:
                targets = ", ".join(rec.get("target_ids") or [])
                lines.append(
                    f"{rec.get('timestamp')} {rec.get('actor')} {rec.get('action')} "
                    f"[{rec.get('status')}] {targets} {rec.get('error') or ''}".strip()
                )
        if not lines:
            return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
        return "\n".join(lines)
    return str(data)


def _emit(data: Any, as_json: bool) -> None:
    if as_json:
        _emit_json(data)
    else:
        sys.stdout.write(_human(data) + "\n")
        sys.stdout.flush()


def _read_body(path: str | None) -> str:
    if path is None:
        return ""
    try:
        return Path(path).expanduser().read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"cannot read body file: {exc}") from exc


def _parse_memory_specs(items: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for item in items:
        if ":" not in item:
            raise UsageError("handoff memory must be ID:WHY")
        mid, why = item.split(":", 1)
        out.append((mid.strip(), why.strip()))
    return out


def _workspace_for_init(
    config: Config, *, refresh_docs: bool = False
) -> dict[str, Any]:
    root = config.root
    root.mkdir(parents=True, exist_ok=True)
    if not config.config_path.exists():
        config.config_path.write_text(default_toml(), encoding="utf-8")
    store = VaultStore(config)
    store.close()
    (root / "state" / "reports").mkdir(parents=True, exist_ok=True)
    audit_path = root / "state" / "audit.jsonl"
    if not audit_path.exists():
        audit_path.touch()
    artifacts_dir = root / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    refreshed: list[str] = []
    if refresh_docs:
        refreshed = list(refresh_workspace_docs(root)["updated"])
    else:
        docs_root = Path(__file__).resolve().parent / "runtime_docs"
        if not docs_root.is_dir():
            docs_root = Path(__file__).resolve().parents[2]
            docs_map = {"SKILL.md": "SKILL.md", "AGENTS.md": "AGENTS.md"}
        else:
            docs_map = {"skill_doc.md": "SKILL.md", "agents_doc.md": "AGENTS.md"}
        for src_name, dst_name in docs_map.items():
            src, dst = docs_root / src_name, root / dst_name
            if src.is_file() and not dst.exists():
                shutil.copyfile(src, dst)
        refs_root = (
            (docs_root / "references")
            if (docs_root / "references").is_dir()
            else (docs_root / "skill_reference")
        )
        dst_ref = root / "skill_reference"
        if refs_root.is_dir():
            dst_ref.mkdir(parents=True, exist_ok=True)
            for src in refs_root.glob("*.md"):
                dst = dst_ref / src.name
                if not dst.exists():
                    shutil.copyfile(src, dst)
    handoff_path = root / "HANDOFF.json"
    if not handoff_path.exists():
        record = {
            "schema_version": 1,
            "task": "Initialized workspace",
            "memories": [],
            "next_action": "Add a verified memory and set the handoff",
            "updated_at": now_iso(),
        }
        handoff_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    result: dict[str, Any] = {"workspace": str(root), "initialized": True}
    if refresh_docs:
        result["docs_refreshed"] = refreshed
    return result


def _check_artifacts(store: VaultStore) -> list[str]:
    from . import artifacts

    defects: list[str] = []
    root = store.config.artifacts_dir
    if not root.is_dir():
        return defects
    for art_dir in sorted(root.glob("art_*")):
        if not art_dir.is_dir():
            continue
        aid = art_dir.name
        try:
            manifest = artifacts.load_manifest(store, aid)
        except StackError as exc:
            defects.append(f"artifact {aid}: {exc}")
            continue
        for ver in manifest.get("versions") or []:
            vnum = ver.get("version")
            for f in ver.get("files") or []:
                try:
                    target, entry = artifacts.artifact_file_path(
                        store, aid, f["path"], version=vnum
                    )
                except StackError as exc:
                    defects.append(f"artifact {aid} v{vnum}: {exc}")
                    continue
                data = target.read_bytes()
                if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
                    defects.append(
                        f"artifact {aid} v{vnum}: hash mismatch {f.get('path')}"
                    )
    return defects


def _check_warnings(config: Config, store: VaultStore) -> list[str]:
    warnings = docs_drift_warnings(config.root)
    for vault in ("short_term", "long_term", "temporary", "distilled"):
        rows = store.conn.execute(
            f"SELECT id, headline, abstract, body FROM {vault}.memories"
        ).fetchall()
        for row in rows:
            text = " ".join(
                str(row[key] or "") for key in ("headline", "abstract", "body")
            )
            hits = secret_scan_hits(text)
            if hits:
                warnings.append(
                    f"possible secret in memory {row['id']}: "
                    + ", ".join(sorted(set(hits)))
                    + "; rotate the token and remove the content"
                )
    art_root = config.artifacts_dir
    text_suffixes = {
        ".md",
        ".markdown",
        ".txt",
        ".json",
        ".csv",
        ".tsv",
        ".html",
        ".htm",
        ".svg",
        ".js",
        ".css",
        ".py",
    }
    if art_root.is_dir():
        for art_dir in sorted(art_root.glob("art_*")):
            manifest_path = art_dir / "manifest.json"
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for version in manifest.get("versions") or []:
                vnum = version.get("version")
                for item in version.get("files") or []:
                    rel = str(item.get("path", ""))
                    if Path(rel).suffix.lower() not in text_suffixes:
                        continue
                    file_path = art_dir / "versions" / str(vnum) / "files" / rel
                    try:
                        text = file_path.read_text(encoding="utf-8", errors="replace")[
                            :2_000_000
                        ]
                    except OSError:
                        continue
                    hits = secret_scan_hits(text)
                    if hits:
                        warnings.append(
                            f"possible secret in artifact {art_dir.name} v{vnum} "
                            f"{rel}: {', '.join(sorted(set(hits)))}; rotate and remove content"
                        )
    return warnings


def _require_initialized(config: Config) -> None:
    root = config.root
    vaults = [
        root / "memory" / v / "vault.db"
        for v in ("raw", "distilled", "short_term", "long_term", "temporary")
    ]
    graph = root / "memory" / "graph.db"
    initialized = (root / "jds.toml").is_file() or (
        all(p.is_file() for p in vaults) and graph.is_file()
    )
    if not initialized:
        raise UsageError(f"workspace not initialized: {root}; run: jds init")


def _dispatch(
    args: argparse.Namespace, global_opts: dict[str, Any], config: Config
) -> int:
    as_json = bool(global_opts["json"])
    cmd = args.command
    if cmd == "init":
        _emit(
            _workspace_for_init(
                config, refresh_docs=bool(getattr(args, "refresh_docs", False))
            ),
            as_json,
        )
        return 0
    if cmd == "restore":
        from . import backup

        result = backup.restore_workspace(config, args.archive)
        _emit(result, as_json)
        return 0
    _require_initialized(config)
    if cmd == "serve":
        from . import webapp

        if getattr(args, "status", False):
            result = webapp.read_serve_status(config)
            _emit(result, as_json)
            return 0 if result.get("running") else 1
        return webapp.serve(
            config, host=args.host, port=args.port, json_startup=as_json
        )
    if cmd == "export":
        from . import backup

        result = backup.export_workspace(config, args.out)
        _emit(result, as_json)
        return 0
    store = VaultStore(config, create=False)
    try:
        if cmd == "check":
            from . import handoff

            defects = [f"{d}" for d in store.check_storage()]
            defects.extend(_check_artifacts(store))
            if (config.root / "HANDOFF.json").exists():
                try:
                    handoff.validate_handoff(store)
                except StackError as exc:
                    defects.append(f"handoff: {exc}")
            else:
                defects.append("handoff: missing HANDOFF.json")
            result = {"ok": not defects, "defects": defects}
            for warning in _check_warnings(config, store):
                sys.stderr.write(f"warning: {warning}\n")
            _emit(result, as_json)
            return 0 if not defects else 1
        if cmd == "status":
            from . import status

            _emit(status.build_status(config, store), as_json)
            return 0
        if cmd == "log":
            if args.tail is not None and args.tail < 0:
                raise UsageError("--tail must be a non-negative integer")
            records = read_audit(
                config.root,
                tail=args.tail,
                actor=args.actor,
                action=args.action,
                status=args.status,
                harness=args.harness,
                since=args.since,
            )
            _emit({"records": records, "count": len(records)}, as_json)
            return 0
        if cmd == "memory":
            from . import memory

            mc = args.memory_command
            if mc == "add":
                fields: dict[str, Any] = {
                    "headline": args.headline,
                    "abstract": args.abstract,
                    "body": args.body
                    if args.body is not None
                    else _read_body(args.body_file),
                    "tags": args.tag,
                    "project": args.project,
                    "importance": args.importance,
                    "confidence": args.confidence,
                    "from_claim_ids": args.from_claim,
                    "pinned": bool(args.pinned),
                }
                if args.ttl_hours is not None:
                    fields["ttl_hours"] = args.ttl_hours
                if args.task_id is not None:
                    fields["task_id"] = args.task_id
                fields = {k: v for k, v in fields.items() if v is not None}
                result = memory.create_memory(store, args.type, fields)
                _emit(result, as_json)
                return 0
            if mc == "show":
                result = memory.get_memory(store, args.id, with_body=args.body)
                found = store.get_memory_any(args.id, include_extracted=False)
                if found is not None:
                    row = found[1]
                    for key in (
                        "kind",
                        "supersedes_id",
                        "promoted_to",
                        "task_id",
                        "raw_id",
                        "source_url",
                        "final_url",
                        "quote",
                        "quote_start",
                        "quote_end",
                        "audit_error",
                        "audited_at",
                        "http_status",
                        "media_type",
                        "extraction_status",
                        "content_hash",
                        "size_bytes",
                        "chunk_manifest",
                        "fetched_at",
                        "extractor",
                    ):
                        if row.get(key) is not None:
                            result[key] = row[key]
                _emit(result, as_json)
                return 0
            if mc == "list":
                result = memory.list_memories(
                    store,
                    vault_type=args.type,
                    tag=args.tag,
                    project=args.project,
                    include_inactive=args.include_inactive,
                    limit=args.limit,
                    offset=args.offset,
                    stale_days=args.stale_days,
                )
                _emit(result, as_json)
                return 0
            if mc == "update":
                fields = {
                    "headline": args.headline,
                    "abstract": args.abstract,
                    "body": args.body,
                    "importance": args.importance,
                    "confidence": args.confidence,
                    "pinned": args.pinned,
                }
                fields = {k: v for k, v in fields.items() if v is not None}
                result = memory.update_memory(store, args.id, fields)
                card_changed = "headline" in fields or "abstract" in fields
                body_changed = "body" in fields
                if card_changed and not body_changed:
                    sys.stderr.write(
                        "warning: headline/abstract updated without --body; "
                        "body was not regenerated and may be stale\n"
                    )
                elif body_changed and not card_changed:
                    sys.stderr.write(
                        "warning: body updated without --headline/--abstract; "
                        "verify the card text still matches the body\n"
                    )
                _emit(result, as_json)
                return 0
            if mc == "delete":
                if not args.yes:
                    raise UsageError("memory delete requires --yes")
                result = memory.delete_memory(store, args.id)
                _emit(result, as_json)
                return 0
            if mc == "confirm":
                result = memory.confirm_memory(store, args.id)
                _emit(result, as_json)
                return 0
            if mc == "supersede":
                fields = {
                    "headline": args.headline,
                    "abstract": args.abstract,
                    "body": args.body,
                    "project": args.project,
                    "importance": args.importance,
                    "confidence": args.confidence,
                }
                if args.tag is not None:
                    fields["tags"] = args.tag
                fields = {k: v for k, v in fields.items() if v is not None}
                result = memory.supersede_memory(
                    store, args.old_id, fields, args.from_claim
                )
                _emit(result, as_json)
                return 0
        if cmd == "search":
            from . import retrieval

            result = retrieval.search(
                store,
                args.query,
                vault_types=[args.vault_type] if args.vault_type else None,
                tags=args.tag or None,
                project=args.project,
                limit=args.limit,
                graph=args.graph == "on",
                seeds=args.seed or None,
            )
            _emit(result, as_json)
            return 0
        if cmd == "link":
            from . import graph

            result = graph.add_edge(
                store, args.src, args.dst, args.relation, args.weight, args.evidence
            )
            _emit(result, as_json)
            return 0
        if cmd == "unlink":
            from . import graph

            result = graph.unlink_edge(store, args.edge_id)
            _emit(result, as_json)
            return 0
        if cmd == "links":
            from . import graph

            result = graph.links(store, args.id)
            _emit(result, as_json)
            return 0
        if cmd == "consolidate":
            from . import memory

            result = memory.consolidate(store, dry_run=args.dry_run)
            _emit(result, as_json)
            return 0
        if cmd == "cleanup":
            from . import memory

            result = memory.cleanup(store)
            _emit(result, as_json)
            return 0
        if cmd in {"ingest", "discover", "research", "verify", "claim", "audit"}:
            from . import research

        if cmd == "ingest":
            report = research.ingest_urls(store, args.urls)
            _emit(report, as_json)
            ok = any(c.get("raw_id") for c in report.get("candidates") or [])
            return 0 if ok else 1
        if cmd == "discover":
            result = research.discover_query(store, args.query, limit=args.limit)
            _emit(result, as_json)
            return 0
        if cmd == "research":
            candidates = None
            if args.candidates:
                candidates = args.candidates
            report = research.research_query(
                store,
                args.query,
                urls=args.urls,
                candidates_file=candidates,
                limit=args.limit,
            )
            _emit(report, as_json)
            return 0 if report.get("candidates") else 1
        if cmd == "verify":
            result = research.verify_claim(store, args.raw, args.url, args.quote)
            _emit(result, as_json)
            return 0 if result.get("verified") else 1
        if cmd == "claim":
            from . import memory

            record = None
            if not getattr(args, "force", False):
                duplicate = research.find_duplicate_claim(store, args.raw, args.quote)
                if duplicate is not None:
                    sys.stderr.write(
                        f"warning: duplicate claim already exists: {duplicate['id']}; "
                        "use --force to add another\n"
                    )
                    record = duplicate
            if record is None:
                record = research.add_claim(
                    store,
                    args.raw,
                    args.url,
                    args.quote,
                    args.claim,
                    section=args.section,
                )
            card = memory.get_memory(store, record["id"])
            for extra in (
                "raw_id",
                "source_url",
                "quote",
                "quote_start",
                "quote_end",
                "audit_error",
                "audited_at",
            ):
                if record.get(extra) is not None:
                    card[extra] = record[extra]
            _emit(card, as_json)
            return 0
        if cmd == "audit":
            result = research.audit_claims(store, claim_id=args.claim_id)
            _emit(result, as_json)
            return 0 if result.get("ok") else 1
        if cmd == "handoff":
            from . import handoff

            hc = args.handoff_command
            if hc == "show":
                current = handoff.show_handoff(store)
                _emit({"handoff": current}, as_json)
                return 0
            if hc == "set":
                if args.expect is not None:
                    current = handoff.show_handoff(store)
                    if current is None:
                        raise DomainError(
                            "no handoff to compare; re-run jds resume and retry"
                        )
                    if current.get("updated_at") != args.expect:
                        raise DomainError(
                            "handoff changed since you last read it "
                            f"(expected {args.expect}, current {current.get('updated_at')}); "
                            "re-run jds resume and retry"
                        )
                memories = _parse_memory_specs(args.memory)
                result = handoff.set_handoff(
                    store,
                    args.task,
                    memories,
                    next_action=args.next_action,
                    gate=args.gate,
                )
                _emit(result, as_json)
                return 0
            if hc == "validate":
                result = handoff.validate_handoff(store)
                _emit({"valid": True, "handoff": result}, as_json)
                return 0
        if cmd == "resume":
            from . import handoff

            result = handoff.resume(store, open_n=args.open_n)
            cutoff = datetime.now(UTC) - timedelta(days=_ASSERTED_REVIEW_DAYS)
            stale: list[dict[str, Any]] = []
            for card in result.get("cards", []):
                if card.get("verification") != "asserted":
                    continue
                try:
                    updated = parse_iso(str(card.get("updated_at") or ""))
                    if updated.tzinfo is None:
                        updated = updated.replace(tzinfo=UTC)
                except (ValueError, TypeError):
                    continue
                if updated <= cutoff:
                    stale.append(card)
            if stale:
                refs = ", ".join(f"{c.get('id')} ({c.get('headline')})" for c in stale)
                sys.stderr.write(
                    f"warning: {len(stale)} asserted handoff card(s) older than "
                    f"{_ASSERTED_REVIEW_DAYS} days need re-check: {refs}; "
                    "run: jds memory list --stale-days 30\n"
                )
            others = recent_other_activity(config.root)
            if others:
                latest = others[-1]
                details = latest.get("details") or {}
                label_parts = []
                if details.get("harness"):
                    label_parts.append(f"harness={details['harness']}")
                if details.get("session_id"):
                    label_parts.append(f"session={details['session_id']}")
                identity = " ".join(label_parts) or "another session"
                sys.stderr.write(
                    f"warning: recent activity by {identity} at "
                    f"{latest.get('timestamp')} ({latest.get('action')}); "
                    "check the handoff before writing\n"
                )
            _emit(result, as_json)
            return 0
        if cmd == "artifact":
            from . import artifacts, experiment_runner

            ac = args.artifact_command
            if ac == "create":
                files: list[tuple[str, bytes]] = []
                seen: set[str] = set()
                for raw in args.file:
                    path = Path(raw).expanduser()
                    if not path.is_file():
                        raise UsageError(f"artifact file not found: {raw}")
                    if path.name in seen:
                        raise UsageError(f"duplicate artifact file name: {path.name}")
                    seen.add(path.name)
                    files.append((path.name, path.read_bytes()))
                try:
                    entry = (
                        shlex.split(args.entry_command) if args.entry_command else None
                    )
                except ValueError as exc:
                    raise UsageError(f"invalid --entry-command: {exc}") from exc
                result = artifacts.create_artifact(
                    store,
                    type=args.artifact_type,
                    title=args.title,
                    files=files,
                    source_memory_ids=args.source,
                    renderer=args.renderer,
                    version_of=args.version_of,
                    entry_command=entry,
                    inputs=args.input,
                    outputs=args.output,
                )
                latest = max(int(v["version"]) for v in result.get("versions", []))
                append_audit(
                    config.root,
                    actor="agent",
                    action="artifact.create",
                    target_ids=[result["id"]],
                    details={"version": latest, "type": result.get("type")},
                )
                _emit(result, as_json)
                return 0
            if ac == "list":
                result = artifacts.list_artifacts(
                    store, type=args.artifact_type, query=args.query
                )
                _emit(result, as_json)
                return 0
            if ac == "show":
                result = artifacts.show_artifact(store, args.id, version=args.version)
                _emit(result, as_json)
                return 0
            if ac == "open":
                result = artifacts.open_artifact(
                    store, args.id, args.file, version=args.version
                )
                if as_json:
                    _emit_json(result)
                else:
                    if result.get("encoding") == "base64":
                        sys.stdout.buffer.write(base64.b64decode(result["content"]))
                    else:
                        sys.stdout.buffer.write(str(result["content"]).encode("utf-8"))
                    sys.stdout.buffer.flush()
                return 0
            if ac == "run":
                result = experiment_runner.run_artifact(
                    store, args.id, version=args.version
                )
                _emit(result, as_json)
                return 0 if result.get("status") == "ok" else 1
    finally:
        store.close()
    raise UsageError(f"unknown command: {cmd}")


def _is_read_only_command(args: argparse.Namespace) -> bool:
    if args.command in {
        "check",
        "status",
        "log",
        "export",
        "resume",
        "verify",
        "links",
    }:
        return True
    if args.command == "memory" and getattr(args, "memory_command", None) in {
        "show",
        "list",
    }:
        return True
    if args.command == "handoff" and getattr(args, "handoff_command", None) in {
        "show",
        "validate",
    }:
        return True
    return bool(
        args.command == "artifact"
        and getattr(args, "artifact_command", None) in {"list", "show", "open"}
    )


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    try:
        rest, opts = _preprocess(argv)
        as_json = bool(opts["json"])
        parser = _build_parser()
        args = parser.parse_args(rest)
        config = load_config(opts.get("workspace"), opts.get("config"))
        if args.command in {"init", "restore", "serve"} or _is_read_only_command(args):
            return int(_dispatch(args, opts, config))
        _require_initialized(config)
        with workspace_lock(config.root):
            return int(_dispatch(args, opts, config))
    except SystemExit:
        raise
    except StackError as exc:
        if as_json:
            _emit_json({"error": str(exc), "exit_code": exc.exit_code})
        sys.stderr.write(f"error: {exc}\n")
        return exc.exit_code
    except KeyboardInterrupt:
        sys.stderr.write("interrupted\n")
        return 130
    except sqlite3.Error as exc:
        if as_json:
            _emit_json({"error": f"storage error: {exc}", "exit_code": 1})
        sys.stderr.write(f"storage error: {exc}\n")
        return 1
    except NotImplementedError as exc:
        if as_json:
            _emit_json({"error": f"not implemented: {exc}", "exit_code": 1})
        sys.stderr.write(f"not implemented: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
