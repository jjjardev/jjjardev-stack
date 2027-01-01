"""Focused tests for artifact storage, versions, experiment manifests, and viewer metadata."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
from datetime import UTC, datetime, timedelta

import pytest

from jjjardev_stack import artifacts
from jjjardev_stack.artifacts import (
    BUILTIN_TYPES,
    artifact_dir,
    artifact_file_path,
    compute_verification_status,
    create_artifact,
    list_artifacts,
    load_manifest,
    open_artifact,
    resolve_version,
    save_manifest,
    show_artifact,
    version_dir,
)
from jjjardev_stack.config import load_config
from jjjardev_stack.errors import DomainError, UsageError
from jjjardev_stack.ids import TYPE_TO_PREFIX, new_id
from jjjardev_stack.models import now_iso
from jjjardev_stack.vaults import VaultStore, body_hash


@pytest.fixture
def store(tmp_path):
    config = load_config(workspace=tmp_path)
    with VaultStore(config) as vault:
        yield vault


def _future_iso(hours: int = 1) -> str:
    moment = datetime.now(UTC) + timedelta(hours=hours)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _add_memory(
    vault: VaultStore, vault_type: str, verification: str, *, body: str = "body text"
) -> str:
    memory_id = new_id(TYPE_TO_PREFIX[vault_type])
    timestamp = now_iso()
    row = {
        "id": memory_id,
        "type": vault_type,
        "schema_version": 1,
        "headline": f"Test {vault_type}",
        "abstract": "Test abstract",
        "body": body,
        "tags": [],
        "project": None,
        "importance": 0.5,
        "confidence": 0.5,
        "verification": verification,
        "status": "active",
        "created_at": timestamp,
        "updated_at": timestamp,
        "expires_at": _future_iso() if vault_type == "temporary" else None,
        "retrieval_count": 0,
        "last_accessed_at": None,
        "pinned": 0,
        "body_hash": body_hash(body),
    }
    type_rows = {
        "raw": {
            "source_url": "https://example.com/a",
            "final_url": "https://example.com/a",
            "fetched_at": timestamp,
            "http_status": 200,
            "media_type": "text/plain",
            "content_hash": hashlib.blake2b(body.encode(), digest_size=32).hexdigest(),
            "size_bytes": len(body.encode()),
            "extraction_status": "extracted",
            "extractor": "stdlib",
            "extracted_text": body,
            "chunk_manifest": "[]",
        },
        "distilled": {
            "raw_id": new_id("raw_"),
            "source_url": "https://example.com/a",
            "quote": "quote",
            "quote_start": 0,
            "quote_end": 5,
            "audit_error": None,
            "audited_at": None,
        },
        "short_term": {"promoted_to": None},
        "long_term": {"kind": "research_fact", "supersedes_id": None},
        "temporary": {"task_id": "task-1"},
    }
    vault.insert_memory(vault_type, row, type_rows[vault_type])
    return memory_id


@pytest.mark.parametrize("artifact_type", BUILTIN_TYPES)
def test_create_all_builtin_types(store, artifact_type):
    if artifact_type == "experiment":
        files = [("run.py", "print('hello')\n")]
        extra = {"entry_command": ["python3", "run.py"]}
    else:
        files = [("index.txt", f"content for {artifact_type}")]
        extra = {}
    manifest = create_artifact(
        store,
        type=artifact_type,
        title=f"Artifact {artifact_type}",
        files=files,
        **extra,
    )
    assert manifest["id"].startswith("art_")
    assert manifest["schema_version"] == 1
    assert manifest["type"] == artifact_type
    assert manifest["renderer"] == artifact_type
    assert manifest["source_memory_ids"] == []
    assert manifest["created_at"] == manifest["updated_at"]
    assert len(manifest["versions"]) == 1
    version = manifest["versions"][0]
    assert version["version"] == 1
    assert version["verification_status"] == "not_applicable"
    entry = version["files"][0]
    data = files[0][1].encode("utf-8")
    assert entry["path"] == files[0][0]
    assert entry["bytes"] == len(data)
    assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    assert entry["media_type"]
    manifest_path = artifact_dir(store, manifest["id"]) / "manifest.json"
    assert manifest_path.is_file()
    assert json.loads(manifest_path.read_text(encoding="utf-8")) == manifest
    stored = version_dir(store, manifest["id"], 1) / "files" / entry["path"]
    assert stored.read_bytes() == data
    if artifact_type == "experiment":
        assert version["experiment"] is not None
    else:
        assert version["experiment"] is None


def test_unknown_type_uses_generic_renderer_and_explicit_renderer(store):
    manifest = create_artifact(
        store,
        type="pdf",
        title="Unknown type",
        files=[("doc.pdf", b"%PDF\xff\x00")],
    )
    assert manifest["type"] == "pdf"
    assert manifest["renderer"] == "generic"
    assert manifest["versions"][0]["experiment"] is None
    other = create_artifact(
        store,
        type="custom",
        title="Custom",
        files=[("a.txt", "x")],
        renderer="my-renderer",
    )
    assert other["renderer"] == "my-renderer"
    envelope = open_artifact(store, manifest["id"], "doc.pdf")
    assert envelope["encoding"] == "base64"
    assert base64.b64decode(envelope["content"]) == b"%PDF\xff\x00"


def test_compute_verification_status_cases():
    assert compute_verification_status([]) == "not_applicable"
    assert compute_verification_status(["verified", "verified"]) == "verified"
    assert compute_verification_status(["verified", "unverified"]) == "partial"
    assert compute_verification_status(["verified", "not_applicable"]) == "partial"
    assert (
        compute_verification_status(["not_applicable", "not_applicable"])
        == "not_applicable"
    )
    assert compute_verification_status(["unverified"]) == "unverified"
    assert compute_verification_status(["asserted"]) == "unverified"
    assert compute_verification_status(["failed", "unverified"]) == "unverified"
    assert compute_verification_status(["not_applicable", "unverified"]) == "unverified"


def test_artifact_verification_status_from_sources(store):
    verified_a = _add_memory(store, "long_term", "verified")
    verified_b = _add_memory(store, "long_term", "verified")
    unverified = _add_memory(store, "distilled", "unverified")
    raw = _add_memory(store, "raw", "not_applicable")
    short = _add_memory(store, "short_term", "asserted")
    failed = _add_memory(store, "distilled", "failed")

    def status_for(sources):
        manifest = create_artifact(
            store,
            type="md",
            title="Status",
            files=[("a.md", "x")],
            source_memory_ids=sources,
        )
        return manifest["versions"][0]["verification_status"]

    assert status_for([verified_a, verified_b]) == "verified"
    assert status_for([verified_a, unverified]) == "partial"
    assert status_for([verified_a, raw]) == "partial"
    assert status_for([raw]) == "not_applicable"
    assert status_for([]) == "not_applicable"
    assert status_for([short]) == "unverified"
    assert status_for([unverified]) == "unverified"
    assert status_for([raw, short]) == "unverified"
    assert status_for([failed, raw]) == "unverified"


def test_source_validation_rejects_missing_and_temporary(store):
    missing = new_id("lt_")
    temporary = _add_memory(store, "temporary", "not_applicable")
    with pytest.raises(DomainError):
        create_artifact(
            store,
            type="txt",
            title="Missing",
            files=[("a.txt", "x")],
            source_memory_ids=[missing],
        )
    with pytest.raises(DomainError):
        create_artifact(
            store,
            type="txt",
            title="Malformed",
            files=[("a.txt", "x")],
            source_memory_ids=["not-an-id"],
        )
    with pytest.raises(DomainError) as excinfo:
        create_artifact(
            store,
            type="txt",
            title="Temp",
            files=[("a.txt", "x")],
            source_memory_ids=[temporary],
        )
    assert "temporary" in str(excinfo.value).lower()
    assert list_artifacts(store) == []
    root = store.config.artifacts_dir
    if root.exists():
        assert list(root.iterdir()) == []


@pytest.mark.parametrize(
    "bad_path",
    ["../escape.txt", "a/../../escape.txt", "/abs.txt", "a\\b.txt", "", "a/", "."],
)
def test_rejects_invalid_file_paths(store, bad_path):
    with pytest.raises(UsageError):
        create_artifact(store, type="txt", title="Bad path", files=[(bad_path, "x")])
    assert list_artifacts(store) == []


def test_rejects_invalid_inputs(store):
    with pytest.raises(UsageError):
        create_artifact(store, type="txt", title="Empty", files=[])
    with pytest.raises(UsageError):
        create_artifact(
            store, type="txt", title="Dup", files=[("a.txt", "1"), ("a.txt", "2")]
        )
    with pytest.raises(UsageError):
        create_artifact(store, type="txt", title="Bad content", files=[("a.txt", 123)])
    with pytest.raises(UsageError):
        create_artifact(store, type="txt", title="   ", files=[("a.txt", "x")])
    with pytest.raises(UsageError):
        create_artifact(store, type="", title="No type", files=[("a.txt", "x")])
    with pytest.raises(UsageError):
        create_artifact(
            store, type="bad type", title="Bad type", files=[("a.txt", "x")]
        )
    with pytest.raises(UsageError):
        create_artifact(
            store,
            type="txt",
            title="Bad renderer",
            files=[("a.txt", "x")],
            renderer="bad renderer",
        )
    assert list_artifacts(store) == []


def test_open_artifact_envelopes_and_nested_files(store):
    text = "héllo ✓\nline two\n"
    binary = bytes(range(256))
    manifest = create_artifact(
        store,
        type="txt",
        title="Mixed",
        files=[("nested/dir/note.txt", text), ("data.bin", binary)],
    )
    artifact_id = manifest["id"]
    envelope = open_artifact(store, artifact_id, "nested/dir/note.txt")
    assert set(envelope) == {"path", "version", "bytes", "encoding", "content"}
    assert envelope["path"] == "nested/dir/note.txt"
    assert envelope["version"] == 1
    assert envelope["encoding"] == "utf-8"
    assert envelope["content"] == text
    assert envelope["bytes"] == len(text.encode("utf-8"))
    binary_envelope = open_artifact(store, artifact_id, "data.bin")
    assert binary_envelope["encoding"] == "base64"
    assert binary_envelope["bytes"] == len(binary)
    assert base64.b64decode(binary_envelope["content"]) == binary
    stored = (
        version_dir(store, artifact_id, 1) / "files" / "nested" / "dir" / "note.txt"
    )
    assert stored.read_text(encoding="utf-8") == text


def test_open_blocks_traversal_and_unknown_ids(store, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("outside secret", encoding="utf-8")
    manifest = create_artifact(
        store, type="txt", title="Safe", files=[("safe.txt", "inside")]
    )
    artifact_id = manifest["id"]
    blocked = [
        "../manifest.json",
        "../../secret.txt",
        "../../../secret.txt",
        str(outside),
        "/etc/passwd",
        "nested/../../manifest.json",
        "missing.txt",
    ]
    for bad in blocked:
        with pytest.raises(DomainError):
            open_artifact(store, artifact_id, bad)
    with pytest.raises(DomainError):
        artifact_dir(store, "../artifacts")
    with pytest.raises(DomainError):
        artifact_dir(store, "art_short")
    with pytest.raises(DomainError):
        open_artifact(store, "../evil", "safe.txt")
    with pytest.raises(DomainError):
        open_artifact(store, new_id("art_"), "safe.txt")


def test_open_blocks_symlink_escape(store, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("top secret", encoding="utf-8")
    manifest = create_artifact(
        store, type="txt", title="Symlink", files=[("link.txt", "safe")]
    )
    artifact_id = manifest["id"]
    link_path = version_dir(store, artifact_id, 1) / "files" / "link.txt"
    link_path.unlink()
    os.symlink(outside, link_path)
    with pytest.raises(DomainError):
        open_artifact(store, artifact_id, "link.txt")


def test_list_and_show_are_metadata_only(store):
    verified = _add_memory(store, "long_term", "verified")
    first = create_artifact(
        store,
        type="md",
        title="Quarterly Report",
        files=[("notes.md", "secret body zebra")],
        source_memory_ids=[verified],
    )
    second = create_artifact(
        store,
        type="txt",
        title="Plain Notes",
        files=[("notes.txt", "another body unicorn")],
    )
    listing = list_artifacts(store)
    assert {item["id"] for item in listing} == {first["id"], second["id"]}
    by_id = {item["id"]: item for item in listing}
    summary = by_id[first["id"]]
    assert summary["title"] == "Quarterly Report"
    assert summary["type"] == "md"
    assert summary["renderer"] == "md"
    assert summary["version"] == 1
    assert summary["latest_version"] == 1
    assert summary["version_count"] == 1
    assert summary["verification_status"] == "verified"
    assert summary["source_memory_ids"] == [verified]
    assert "versions" not in summary
    blob = json.dumps(listing)
    assert "zebra" not in blob
    assert "unicorn" not in blob
    assert [item["id"] for item in list_artifacts(store, query="quarterly")] == [
        first["id"]
    ]
    assert [item["id"] for item in list_artifacts(store, query="REPORT")] == [
        first["id"]
    ]
    assert list_artifacts(store, query="zebra") == []
    assert list_artifacts(store, query="unicorn") == []
    assert list_artifacts(store, type="txt") == [by_id[second["id"]]]
    assert list_artifacts(store, type="md", query="report") == [summary]
    assert list_artifacts(store, type="html") == []
    assert list_artifacts(store, query=verified) == [summary]

    for item in (first, second):
        shutil.rmtree(version_dir(store, item["id"], 1) / "files")
    assert len(list_artifacts(store)) == 2
    assert [item["id"] for item in list_artifacts(store, query="quarterly")] == [
        first["id"]
    ]

    shown = show_artifact(store, first["id"])
    assert shown["id"] == first["id"]
    assert shown["version"] == 1
    assert shown["latest_version"] == 1
    assert shown["selected_version"]["version"] == 1
    expected_entry = {
        "path": "notes.md",
        "sha256": hashlib.sha256(b"secret body zebra").hexdigest(),
        "bytes": len(b"secret body zebra"),
        "media_type": "text/markdown",
    }
    assert shown["versions"][0]["files"][0] == expected_entry
    assert "zebra" not in json.dumps(shown)
    with pytest.raises(DomainError):
        show_artifact(store, first["id"], version=2)


def test_version_of_appends_immutable_version(store):
    verified = _add_memory(store, "long_term", "verified")
    first = create_artifact(
        store,
        type="txt",
        title="Draft",
        files=[("notes.txt", "version one")],
        source_memory_ids=[verified],
    )
    artifact_id = first["id"]
    v1_sha = first["versions"][0]["files"][0]["sha256"]
    second = create_artifact(
        store,
        type="txt",
        title="Draft",
        files=[("notes.txt", "version two")],
        version_of=artifact_id,
    )
    assert second["id"] == artifact_id
    assert second["created_at"] == first["created_at"]
    assert [entry["version"] for entry in second["versions"]] == [1, 2]
    assert second["versions"][0]["files"][0]["sha256"] == v1_sha
    assert second["versions"][0]["verification_status"] == "verified"
    assert second["source_memory_ids"] == [verified]
    assert second["versions"][1]["verification_status"] == "verified"
    assert open_artifact(store, artifact_id, "notes.txt") == {
        "path": "notes.txt",
        "version": 2,
        "bytes": len(b"version two"),
        "encoding": "utf-8",
        "content": "version two",
    }
    old = open_artifact(store, artifact_id, "notes.txt", version=1)
    assert old["version"] == 1
    assert old["content"] == "version one"
    assert show_artifact(store, artifact_id)["version"] == 2
    assert show_artifact(store, artifact_id, version=1)["version"] == 1

    unverified = _add_memory(store, "distilled", "unverified")
    third = create_artifact(
        store,
        type="txt",
        title="Draft revised",
        files=[("notes.txt", "version three")],
        version_of=artifact_id,
        source_memory_ids=[unverified],
    )
    assert third["title"] == "Draft revised"
    assert third["source_memory_ids"] == [unverified]
    assert [entry["version"] for entry in third["versions"]] == [1, 2, 3]
    assert third["versions"][1]["verification_status"] == "verified"
    assert third["versions"][2]["verification_status"] == "unverified"
    assert (
        open_artifact(store, artifact_id, "notes.txt", version=2)["content"]
        == "version two"
    )

    with pytest.raises(UsageError):
        create_artifact(
            store,
            type="md",
            title="Wrong type",
            files=[("x.md", "x")],
            version_of=artifact_id,
        )
    with pytest.raises(DomainError):
        create_artifact(
            store,
            type="txt",
            title="Missing",
            files=[("x.txt", "x")],
            version_of=new_id("art_"),
        )
    after = load_manifest(store, artifact_id)
    assert [entry["version"] for entry in after["versions"]] == [1, 2, 3]
    assert after["title"] == "Draft revised"


def test_experiment_manifest_fields_and_env_redaction(store, tmp_path, monkeypatch):
    monkeypatch.setenv("JDS_TEST_API_TOKEN", "super-secret-token-value")
    monkeypatch.setenv("JDS_TEST_PLAIN", "visible-value")
    input_file = tmp_path / "data.csv"
    input_file.write_text("a,b\n1,2\n", encoding="utf-8")
    script = "print('ok')\n"
    manifest = create_artifact(
        store,
        type="experiment",
        title="Repro Exp",
        files=[("run.py", script)],
        entry_command=["python3", "run.py", "--mode", "fast"],
        inputs=[str(input_file)],
        outputs=["out/result.json"],
    )
    version = manifest["versions"][0]
    experiment = version["experiment"]
    assert experiment["entry"] == ["python3", "run.py", "--mode", "fast"]
    assert experiment["inputs"] == [str(input_file)]
    assert experiment["outputs"] == ["out/result.json"]
    assert experiment["runs"] == []
    assert experiment["environment"]["JDS_TEST_API_TOKEN"] == "[REDACTED]"
    assert experiment["environment"]["JDS_TEST_PLAIN"] == "visible-value"
    assert "super-secret-token-value" not in json.dumps(manifest)
    assert (
        experiment["initial_checksums"]["run.py"]
        == hashlib.sha256(script.encode()).hexdigest()
    )
    assert (
        experiment["initial_checksums"][str(input_file)]
        == hashlib.sha256(input_file.read_bytes()).hexdigest()
    )
    on_disk = (artifact_dir(store, manifest["id"]) / "manifest.json").read_text(
        encoding="utf-8"
    )
    assert "super-secret-token-value" not in on_disk
    quoted = create_artifact(
        store,
        type="experiment",
        title="Quoted",
        files=[("run.py", "pass")],
        entry_command='python3 "my script.py" --flag',
    )
    assert quoted["versions"][0]["experiment"]["entry"] == [
        "python3",
        "my script.py",
        "--flag",
    ]
    plain = create_artifact(
        store,
        type="txt",
        title="Plain",
        files=[("a.txt", "x")],
        entry_command=["echo", "hi"],
        inputs=["ignored"],
    )
    assert plain["versions"][0]["experiment"] is None


def test_failed_new_artifact_leaves_nothing_visible(store, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(artifacts.os, "replace", boom)
    with pytest.raises(DomainError):
        create_artifact(store, type="txt", title="Will fail", files=[("a.txt", "x")])
    assert list_artifacts(store) == []
    root = store.config.artifacts_dir
    if root.exists():
        assert list(root.iterdir()) == []


def test_failed_version_append_preserves_previous_version(store, monkeypatch):
    first = create_artifact(store, type="txt", title="Base", files=[("a.txt", "one")])
    artifact_id = first["id"]

    def boom(*args, **kwargs):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(artifacts.os, "replace", boom)
    with pytest.raises(DomainError):
        create_artifact(
            store,
            type="txt",
            title="Broken",
            files=[("a.txt", "two")],
            version_of=artifact_id,
        )
    manifest = load_manifest(store, artifact_id)
    assert [entry["version"] for entry in manifest["versions"]] == [1]
    assert manifest["title"] == "Base"
    versions_root = artifact_dir(store, artifact_id) / "versions"
    assert sorted(path.name for path in versions_root.iterdir()) == ["1"]
    assert open_artifact(store, artifact_id, "a.txt")["content"] == "one"
    assert list_artifacts(store)[0]["version"] == 1


def test_save_manifest_and_file_path_helpers(store):
    manifest = create_artifact(
        store,
        type="experiment",
        title="Run me",
        files=[("run.py", "pass")],
        entry_command=["true"],
    )
    artifact_id = manifest["id"]
    loaded = load_manifest(store, artifact_id)
    loaded["versions"][0]["experiment"]["runs"].append(new_id("run_"))
    save_manifest(store, loaded)
    reloaded = load_manifest(store, artifact_id)
    assert len(reloaded["versions"][0]["experiment"]["runs"]) == 1
    assert resolve_version(reloaded)["version"] == 1
    path, entry = artifact_file_path(store, artifact_id, "run.py")
    assert path.is_file()
    assert entry["path"] == "run.py"


def test_corrupt_and_missing_manifest_handling(store):
    manifest = create_artifact(
        store, type="txt", title="Broken", files=[("a.txt", "x")]
    )
    artifact_id = manifest["id"]
    path = artifact_dir(store, artifact_id) / "manifest.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(DomainError):
        list_artifacts(store)
    with pytest.raises(DomainError):
        show_artifact(store, artifact_id)
    with pytest.raises(DomainError):
        show_artifact(store, new_id("art_"))
