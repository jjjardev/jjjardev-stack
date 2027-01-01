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
from pathlib import Path
from typing import Any

from . import __version__
from .audit import append_audit, read_audit
from .config import Config, default_toml, load_config
from .errors import StackError, UsageError
from .models import now_iso
from .vaults import VaultStore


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


def _build_parser() -> _Parser:
    p = _Parser(
        prog="jds",
        description="jjjardev-stack: local-first verified memory, research, handoff, and artifacts",
    )
    p.add_argument("--version", action="version", version=f"jds {__version__}")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)

    sub.add_parser("init", help="initialize a workspace")
    sub.add_parser("check", help="verify storage, artifacts, and handoff")

    exp = sub.add_parser("export", help="export workspace archive")
    exp.add_argument("--out", required=True)
    res = sub.add_parser("restore", help="restore workspace archive")
    res.add_argument("archive")
    log = sub.add_parser("log", help="read audit log")
    log.add_argument("--tail", type=int, default=None)

    m = sub.add_parser("memory", help="memory operations")
    msub = m.add_subparsers(dest="memory_command", required=True, parser_class=_Parser)
    madd = msub.add_parser("add")
    madd.add_argument("type", choices=["short_term", "long_term", "temporary"])
    madd.add_argument("--headline", required=True)
    madd.add_argument("--abstract", required=True)
    madd.add_argument("--body", default=None)
    madd.add_argument("--body-file", default=None)
    madd.add_argument("--tag", action="append", default=[])
    madd.add_argument("--project", default=None)
    madd.add_argument("--importance", type=float, default=None)
    madd.add_argument("--confidence", type=float, default=None)
    madd.add_argument("--ttl-hours", type=float, default=None)
    madd.add_argument("--task-id", default=None)
    madd.add_argument("--pinned", action="store_true")
    madd.add_argument("--from-claim", action="append", default=[])
    mshow = msub.add_parser("show")
    mshow.add_argument("id")
    mshow.add_argument("--body", action="store_true")
    mlist = msub.add_parser("list")
    mlist.add_argument(
        "--type",
        dest="type",
        choices=["raw", "distilled", "short_term", "long_term", "temporary"],
        default=None,
    )
    mlist.add_argument("--tag", default=None)
    mlist.add_argument("--project", default=None)
    mupd = msub.add_parser("update")
    mupd.add_argument("id")
    mupd.add_argument("--headline", default=None)
    mupd.add_argument("--abstract", default=None)
    mupd.add_argument("--body", default=None)
    mupd.add_argument("--importance", type=float, default=None)
    mupd.add_argument("--confidence", type=float, default=None)
    mupd.add_argument("--pinned", action="store_true", default=None)
    msup = msub.add_parser("supersede")
    msup.add_argument("old_id")
    msup.add_argument("--headline", required=True)
    msup.add_argument("--abstract", required=True)
    msup.add_argument("--body", required=True)
    msup.add_argument("--from-claim", action="append", default=[])
    msup.add_argument("--tag", action="append", default=None)
    msup.add_argument("--project", default=None)
    msup.add_argument("--importance", type=float, default=None)
    msup.add_argument("--confidence", type=float, default=None)
    mdel = msub.add_parser("delete")
    mdel.add_argument("id")
    mdel.add_argument("--yes", action="store_true")

    se = sub.add_parser("search")
    se.add_argument("query")
    se.add_argument("--type", dest="vault_type", default=None)
    se.add_argument("--tag", action="append", default=[])
    se.add_argument("--project", default=None)
    se.add_argument("--limit", type=int, default=None)
    se.add_argument("--seed", action="append", default=[])
    se.add_argument("--graph", choices=["on", "off"], default="on")

    lk = sub.add_parser("link")
    lk.add_argument("src")
    lk.add_argument("relation")
    lk.add_argument("dst")
    lk.add_argument("--weight", type=float, default=1.0)
    lk.add_argument("--evidence", default=None)
    ul = sub.add_parser("unlink")
    ul.add_argument("edge_id")
    ls = sub.add_parser("links")
    ls.add_argument("id")

    con = sub.add_parser("consolidate")
    con.add_argument("--dry-run", action="store_true")
    sub.add_parser("cleanup", help="delete expired temporary memories")

    ing = sub.add_parser("ingest")
    ing.add_argument("urls", nargs="+")
    disc = sub.add_parser("discover")
    disc.add_argument("query")
    disc.add_argument("--limit", type=int, default=5)
    rq = sub.add_parser("research")
    rq.add_argument("query")
    rq.add_argument("--urls", nargs="+", default=None)
    rq.add_argument("--candidates", default=None)
    rq.add_argument("--limit", type=int, default=None)

    ver = sub.add_parser("verify")
    ver.add_argument("--raw", required=True)
    ver.add_argument("--url", required=True)
    ver.add_argument("--quote", required=True)

    claim = sub.add_parser("claim", help="distilled claim operations")
    csub = claim.add_subparsers(
        dest="claim_command", required=True, parser_class=_Parser
    )
    cadd = csub.add_parser("add")
    cadd.add_argument("--raw", required=True)
    cadd.add_argument("--url", required=True)
    cadd.add_argument("--quote", required=True)
    cadd.add_argument("--claim", required=True)
    cadd.add_argument("--section", default=None)
    aud = sub.add_parser("audit")
    grp = aud.add_mutually_exclusive_group()
    grp.add_argument("--all", action="store_true")
    grp.add_argument("--id", dest="claim_id", default=None)

    ho = sub.add_parser("handoff", help="pointer handoff operations")
    hsub = ho.add_subparsers(
        dest="handoff_command", required=True, parser_class=_Parser
    )
    hsub.add_parser("show")
    hset = hsub.add_parser("set")
    hset.add_argument("--task", required=True)
    hset.add_argument("--memory", action="append", default=[])
    hset.add_argument("--next-action", default=None)
    hset.add_argument("--gate", default=None)
    hsub.add_parser("validate")
    hr = sub.add_parser("resume")
    hr.add_argument("--open", dest="open_n", type=int, default=0)

    art = sub.add_parser("artifact", help="artifact operations")
    asub = art.add_subparsers(
        dest="artifact_command", required=True, parser_class=_Parser
    )
    ac = asub.add_parser("create")
    ac.add_argument("--type", dest="artifact_type", required=True)
    ac.add_argument("--title", required=True)
    ac.add_argument("--file", action="append", default=[])
    ac.add_argument("--source", action="append", default=[])
    ac.add_argument("--renderer", default=None)
    ac.add_argument("--version-of", default=None)
    ac.add_argument("--entry-command", default=None)
    ac.add_argument("--input", action="append", default=[])
    ac.add_argument("--output", action="append", default=[])
    al = asub.add_parser("list")
    al.add_argument("--type", dest="artifact_type", default=None)
    al.add_argument("--query", default=None)
    ash = asub.add_parser("show")
    ash.add_argument("id")
    ash.add_argument("--version", type=int, default=None)
    ao = asub.add_parser("open")
    ao.add_argument("id")
    ao.add_argument("--file", required=True)
    ao.add_argument("--version", type=int, default=None)
    ar = asub.add_parser("run")
    ar.add_argument("id")
    ar.add_argument("--version", type=int, default=None)

    sv = sub.add_parser("serve")
    sv.add_argument("--host", default=None)
    sv.add_argument("--port", type=int, default=None)
    return p


def _emit_json(data: Any) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
    sys.stdout.flush()


def _human(data: Any) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, list):
        return "\n".join(_human(item) for item in data)
    if isinstance(data, dict):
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
            for card in data.get("cards") or []:
                parts = [
                    f"- {card.get('id')} [{card.get('type')}] {card.get('headline')}"
                ]
                parts.append(f"  abstract: {card.get('abstract')}")
                if card.get("tags"):
                    parts.append(f"  tags: {', '.join(card['tags'])}")
                if card.get("project"):
                    parts.append(f"  project: {card['project']}")
                parts.append(
                    f"  verification: {card.get('verification')} · confidence: {card.get('confidence')} · links: {card.get('link_count')}"
                )
                lines.append("\n".join(parts))
            if data.get("opened"):
                lines.append("opened bodies:")
                for item in data["opened"]:
                    lines.append(f"--- {item.get('id')} ---")
                    lines.append(str(item.get("body", "")))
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
        ):
            if key in data and data[key] is not None:
                lines.append(f"{key}: {data[key]}")
        if "results" in data:
            lines.append(f"retrieval_mode: {data.get('retrieval_mode')}")
            for card in data["results"]:
                lines.append(
                    f"{card.get('id')} [{card.get('type')}] {card.get('headline')}"
                )
        if "defects" in data:
            lines.append("ok" if data.get("ok") else "defects:")
            lines.extend(f"- {d}" for d in data.get("defects") or [])
        if "candidates" in data:
            for c in data["candidates"]:
                lines.append(
                    f"{c.get('status')}: {c.get('url')} {c.get('reason') or ''}".strip()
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


def _workspace_for_init(config: Config) -> dict[str, Any]:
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
    return {"workspace": str(root), "initialized": True}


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
        _emit(_workspace_for_init(config), as_json)
        return 0
    if cmd == "restore":
        from . import backup

        result = backup.restore_workspace(config, args.archive)
        _emit(result, as_json)
        return 0
    _require_initialized(config)
    if cmd == "serve":
        from . import webapp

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
            _emit(result, as_json)
            return 0 if not defects else 1
        if cmd == "log":
            records = read_audit(config.root, tail=args.tail)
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
                    ):
                        if row.get(key) is not None:
                            result[key] = row[key]
                _emit(result, as_json)
                return 0
            if mc == "list":
                result = memory.list_memories(
                    store, vault_type=args.type, tag=args.tag, project=args.project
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
                _emit(result, as_json)
                return 0
            if mc == "delete":
                if not args.yes:
                    raise UsageError("memory delete requires --yes")
                result = memory.delete_memory(store, args.id)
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
            record = research.add_claim(
                store, args.raw, args.url, args.quote, args.claim, section=args.section
            )
            _emit(record, as_json)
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


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    try:
        rest, opts = _preprocess(argv)
        as_json = bool(opts["json"])
        parser = _build_parser()
        args = parser.parse_args(rest)
        config = load_config(opts.get("workspace"), opts.get("config"))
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
