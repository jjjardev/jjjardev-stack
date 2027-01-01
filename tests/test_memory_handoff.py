"""Focused tests for memory lifecycle and handoff (temporary workspaces only)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from jjjardev_stack import graph, handoff, memory
from jjjardev_stack.audit import read_audit
from jjjardev_stack.config import load_config
from jjjardev_stack.errors import DomainError, UsageError
from jjjardev_stack.ids import PREFIX_TO_TYPE, new_id
from jjjardev_stack.models import now_iso, parse_iso
from jjjardev_stack.vaults import VaultStore, body_hash

# ---------- test-local graph reference (used only while graph.py is a stub) ----------


def _find(store: VaultStore, memory_id: str):
    if not isinstance(memory_id, str):
        return None
    for prefix, vault in PREFIX_TO_TYPE.items():
        if memory_id.startswith(prefix):
            row = store.get_memory(vault, memory_id)
            return (vault, row) if row is not None else None
    return None


def _ref_add_edge(store, src_id, dst_id, relation, weight=1.0, evidence_id=None):
    if relation not in graph.RELATIONS:
        raise DomainError(f"unknown relation: {relation}")
    for endpoint in (src_id, dst_id):
        if _find(store, endpoint) is None:
            raise DomainError(f"missing edge endpoint: {endpoint}")
    row = store.conn.execute(
        "SELECT COALESCE(MAX(version), 0) AS v FROM graph.edges "
        "WHERE src_id=? AND relation=? AND dst_id=?",
        (src_id, relation, dst_id),
    ).fetchone()
    version = int(row["v"]) + 1
    ts = now_iso()
    edge_id = new_id("edge_")
    with store.transaction():
        store.conn.execute(
            "UPDATE graph.edges SET active=0, updated_at=? "
            "WHERE src_id=? AND relation=? AND dst_id=? AND active=1",
            (ts, src_id, relation, dst_id),
        )
        store.conn.execute(
            "INSERT INTO graph.edges(id,src_id,dst_id,relation,weight,version,"
            "active,evidence_id,created_at,updated_at) VALUES(?,?,?,?,?,?,1,?,?,?)",
            (
                edge_id,
                src_id,
                dst_id,
                relation,
                float(weight),
                version,
                evidence_id,
                ts,
                ts,
            ),
        )
        for node_id in (src_id, dst_id):
            node_vault = _find(store, node_id)[0]
            store.conn.execute(
                "INSERT OR IGNORE INTO graph.nodes(memory_id, vault_type, created_at) "
                "VALUES(?,?,?)",
                (node_id, node_vault, ts),
            )
    return {
        "id": edge_id,
        "src_id": src_id,
        "dst_id": dst_id,
        "relation": relation,
        "weight": float(weight),
        "version": version,
        "active": 1,
        "evidence_id": evidence_id,
    }


def _ref_link_count(store, memory_id):
    row = store.conn.execute(
        "SELECT COUNT(*) AS c FROM graph.edges "
        "WHERE active=1 AND (src_id=? OR dst_id=?)",
        (memory_id, memory_id),
    ).fetchone()
    return int(row["c"])


def _graph_is_stub(store: VaultStore) -> bool:
    try:
        graph.link_count(store, "st_" + "0" * 26)
    except NotImplementedError:
        return True
    except Exception:  # noqa: BLE001 - any real implementation error means graph is live
        return False
    return False


@pytest.fixture
def store(tmp_path, monkeypatch):
    config = load_config(workspace=tmp_path)
    vault_store = VaultStore(config)
    if _graph_is_stub(vault_store):
        monkeypatch.setattr(graph, "add_edge", _ref_add_edge)
        monkeypatch.setattr(graph, "link_count", _ref_link_count)
    try:
        yield vault_store
    finally:
        vault_store.close()


# ---------- helpers ----------


def _base_fields(**overrides):
    fields = {
        "headline": "Short headline",
        "abstract": "Short abstract.",
        "body": "Full body text",
    }
    fields.update(overrides)
    return fields


def _iso(value: datetime) -> str:
    return (
        value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )


def _common_row(memory_id: str, vault: str, *, verification: str, body: str):
    ts = now_iso()
    return {
        "id": memory_id,
        "type": vault,
        "schema_version": 1,
        "headline": "Inserted fixture headline",
        "abstract": "Inserted fixture abstract.",
        "body": body,
        "tags": [],
        "project": None,
        "importance": 0.5,
        "confidence": 0.5,
        "verification": verification,
        "status": "active",
        "created_at": ts,
        "updated_at": ts,
        "expires_at": None,
        "retrieval_count": 0,
        "last_accessed_at": None,
        "pinned": 0,
        "body_hash": body_hash(body),
    }


def _add_claim(store: VaultStore, *, verification: str = "verified") -> str:
    claim_id = new_id("dist_")
    row = _common_row(
        claim_id, "distilled", verification=verification, body="Claim text"
    )
    type_row = {
        "raw_id": "raw_" + "0" * 26,
        "source_url": "https://example.com/",
        "quote": "quote",
        "quote_start": 0,
        "quote_end": 5,
        "audit_error": None,
        "audited_at": None,
    }
    store.insert_memory("distilled", row, type_row)
    return claim_id


def _add_raw(store: VaultStore) -> str:
    raw_id = new_id("raw_")
    row = _common_row(raw_id, "raw", verification="not_applicable", body="raw")
    type_row = {
        "source_url": "https://example.com/",
        "final_url": "https://example.com/",
        "fetched_at": now_iso(),
        "http_status": 200,
        "media_type": "text/html",
        "content_hash": "0" * 64,
        "size_bytes": 3,
        "extraction_status": "extracted",
        "extractor": "builtin",
        "extracted_text": "raw",
        "chunk_manifest": "[]",
    }
    store.insert_memory("raw", row, type_row)
    return raw_id


def _edges(store: VaultStore, *, active: bool | None = True) -> list[dict]:
    sql = "SELECT * FROM graph.edges"
    params: tuple = ()
    if active is not None:
        sql += " WHERE active=?"
        params = (1 if active else 0,)
    sql += " ORDER BY created_at, id"
    return [dict(row) for row in store.conn.execute(sql, params).fetchall()]


# ---------- memory creation ----------


def test_create_short_term_defaults(store):
    card = memory.create_memory(store, "short_term", _base_fields())
    assert card["id"].startswith("st_")
    assert card["type"] == "short_term"
    assert card["headline"] == "Short headline"
    assert card["abstract"] == "Short abstract."
    assert card["tags"] == []
    assert card["project"] is None
    assert card["importance"] == 0.5
    assert card["confidence"] == 0.5
    assert card["verification"] == "asserted"
    assert card["status"] == "active"
    assert "expires_at" not in card
    assert "source_url" not in card and "body" not in card
    assert card["link_count"] == 0
    assert "body" not in card
    row = store.get_memory("short_term", card["id"])
    assert row["body"] == "Full body text"
    assert row["body_hash"] == body_hash("Full body text")
    assert row["promoted_to"] is None
    audited = read_audit(store.config.root, action="memory.create")
    assert [record["target_ids"] for record in audited] == [[card["id"]]]


def test_create_temporary_defaults_and_ttl(store):
    before = datetime.now(UTC)
    card = memory.create_memory(store, "temporary", _base_fields(task_id="task-1"))
    after = datetime.now(UTC)
    assert card["id"].startswith("tmp_")
    assert card["importance"] == 0.2
    assert card["confidence"] == 0.2
    assert card["verification"] == "not_applicable"
    assert card["status"] == "active"
    expires = parse_iso(card["expires_at"])
    assert before + timedelta(hours=24) - timedelta(seconds=2) <= expires
    assert expires <= after + timedelta(hours=24) + timedelta(seconds=2)
    row = store.get_memory("temporary", card["id"])
    assert row["task_id"] == "task-1"


def test_create_temporary_custom_ttl_and_expiry(store):
    card = memory.create_memory(
        store, "temporary", _base_fields(ttl_hours=2, importance=0.3)
    )
    row = store.get_memory("temporary", card["id"])
    assert parse_iso(row["expires_at"]) - parse_iso(row["created_at"]) == timedelta(
        hours=2
    )
    assert card["importance"] == 0.3
    card2 = memory.create_memory(
        store, "temporary", _base_fields(expires_at="2030-01-02T03:04:05+00:00")
    )
    assert card2["expires_at"] == "2030-01-02T03:04:05Z"


@pytest.mark.parametrize(
    "overrides",
    [
        {"headline": " ".join(["word"] * 13)},
        {"headline": "x" * 97},
        {"abstract": " ".join(["word"] * 41)},
        {"abstract": "x" * 261},
        {"tags": [f"tag{i}" for i in range(7)]},
        {"tags": ["x" * 25]},
        {"project": "p" * 41},
    ],
)
def test_create_validation_limits(store, overrides):
    with pytest.raises(UsageError):
        memory.create_memory(store, "short_term", _base_fields(**overrides))
    assert store.list_memories("short_term") == []
    assert read_audit(store.config.root, action="memory.create") == []


@pytest.mark.parametrize(
    "vault,overrides",
    [
        ("short_term", {"importance": 1.5}),
        ("short_term", {"importance": -0.1}),
        ("short_term", {"confidence": "high"}),
        ("temporary", {"ttl_hours": 0}),
        ("temporary", {"task_id": 7}),
    ],
)
def test_create_rejects_invalid_values(store, vault, overrides):
    with pytest.raises(UsageError):
        memory.create_memory(store, vault, _base_fields(**overrides))
    assert store.all_memory_ids() == []


def test_create_rejects_inapplicable_options(store):
    with pytest.raises(UsageError):
        memory.create_memory(store, "raw", _base_fields())
    with pytest.raises(UsageError):
        memory.create_memory(
            store, "long_term", _base_fields(kind="personal_memory", from_claim_ids=[])
        )
    with pytest.raises(UsageError):
        memory.create_memory(store, "short_term", _base_fields(ttl_hours=1))
    with pytest.raises(UsageError):
        memory.create_memory(
            store, "short_term", _base_fields(pinned=True, task_id="t")
        )
    with pytest.raises(UsageError):
        memory.create_memory(store, "temporary", _base_fields(pinned=True))


# ---------- memory read/update ----------


def test_get_memory_card_body_and_link_count(store):
    claim = _add_claim(store)
    lt = memory.create_memory(
        store, "long_term", _base_fields(from_claim_ids=[claim], body="full text")
    )
    card = memory.get_memory(store, lt["id"])
    assert card["link_count"] == 1
    assert "body" not in card
    assert "source_urls" not in card
    for key in (
        "id",
        "type",
        "headline",
        "abstract",
        "tags",
        "project",
        "importance",
        "confidence",
        "verification",
        "status",
        "updated_at",
        "link_count",
    ):
        assert key in card
    assert "expires_at" not in card
    assert "source_url" not in card
    with_body = memory.get_memory(store, lt["id"], with_body=True)
    assert with_body["body"] == "full text"
    assert with_body["link_count"] == 1
    with pytest.raises(DomainError):
        memory.get_memory(store, "st_" + "0" * 26)
    with pytest.raises(DomainError):
        memory.get_memory(store, "not-an-id")


def test_list_memories_filters(store):
    a = memory.create_memory(
        store, "short_term", _base_fields(tags=["Alpha", "beta"], project="proj-a")
    )
    b = memory.create_memory(
        store, "temporary", _base_fields(tags=["beta"], project="proj-b", task_id="t")
    )
    c = memory.create_memory(store, "short_term", _base_fields(project="proj-a"))
    all_cards = memory.list_memories(store)
    assert {x["id"] for x in all_cards} == {a["id"], b["id"], c["id"]}
    assert all("body" not in x for x in all_cards)
    assert {x["id"] for x in memory.list_memories(store, vault_type="short_term")} == {
        a["id"],
        c["id"],
    }
    assert {x["id"] for x in memory.list_memories(store, tag="alpha")} == {a["id"]}
    assert {x["id"] for x in memory.list_memories(store, tag="beta")} == {
        a["id"],
        b["id"],
    }
    assert {x["id"] for x in memory.list_memories(store, project="proj-a")} == {
        a["id"],
        c["id"],
    }
    assert {
        x["id"]
        for x in memory.list_memories(
            store, vault_type="short_term", tag="beta", project="proj-a"
        )
    } == {a["id"]}
    with pytest.raises(UsageError):
        memory.list_memories(store, vault_type="bogus")


def test_update_short_term_and_temporary(store):
    st = memory.create_memory(store, "short_term", _base_fields(body="old"))
    updated = memory.update_memory(
        store,
        st["id"],
        {
            "headline": "Updated headline",
            "abstract": "Updated abstract text.",
            "body": "new body",
            "importance": 0.9,
            "pinned": True,
        },
    )
    assert updated["headline"] == "Updated headline"
    assert updated["abstract"] == "Updated abstract text."
    assert updated["importance"] == 0.9
    assert "body" not in updated
    row = store.get_memory("short_term", st["id"])
    assert row["body"] == "new body"
    assert row["body_hash"] == body_hash("new body")
    assert row["pinned"] == 1
    assert row["verification"] == "asserted"
    tmp = memory.create_memory(store, "temporary", _base_fields())
    memory.update_memory(
        store,
        tmp["id"],
        {"body": "scratch 2", "headline": None, "pinned": False},
    )
    assert store.get_memory("temporary", tmp["id"])["body"] == "scratch 2"
    audited = read_audit(store.config.root, action="memory.update")
    assert len(audited) == 2


def test_update_rejects_immutable_and_invalid(store):
    raw_id = _add_raw(store)
    claim = _add_claim(store)
    lt = memory.create_memory(store, "long_term", _base_fields(from_claim_ids=[claim]))
    for memory_id in (raw_id, claim, lt["id"]):
        with pytest.raises(DomainError):
            memory.update_memory(store, memory_id, {"headline": "Nope"})
    st = memory.create_memory(store, "short_term", _base_fields())
    with pytest.raises(UsageError):
        memory.update_memory(store, st["id"], {"headline": " ".join(["w"] * 13)})
    with pytest.raises(UsageError):
        memory.update_memory(store, st["id"], {"importance": 2})
    with pytest.raises(UsageError):
        memory.update_memory(store, st["id"], {})
    with pytest.raises(UsageError):
        memory.update_memory(store, st["id"], {"bogus": 1})
    with pytest.raises(UsageError):
        memory.update_memory(store, st["id"], {"pinned": False})
    tmp = memory.create_memory(store, "temporary", _base_fields())
    with pytest.raises(UsageError):
        memory.update_memory(store, tmp["id"], {"pinned": True})
    with pytest.raises(DomainError):
        memory.update_memory(store, "st_" + "0" * 26, {"headline": "Nope"})
    assert store.get_memory("long_term", lt["id"])["headline"] == "Short headline"


# ---------- long-term research facts and supersession ----------


def test_long_term_research_fact_requires_verified_claims(store):
    verified = _add_claim(store, verification="verified")
    unverified = _add_claim(store, verification="unverified")
    failed = _add_claim(store, verification="failed")
    short = memory.create_memory(store, "short_term", _base_fields())
    with pytest.raises(DomainError):
        memory.create_memory(store, "long_term", _base_fields(from_claim_ids=[]))
    with pytest.raises(DomainError):
        memory.create_memory(
            store, "long_term", _base_fields(from_claim_ids=[unverified])
        )
    with pytest.raises(DomainError):
        memory.create_memory(store, "long_term", _base_fields(from_claim_ids=[failed]))
    with pytest.raises(DomainError):
        memory.create_memory(
            store, "long_term", _base_fields(from_claim_ids=["dist_" + "0" * 26])
        )
    with pytest.raises(DomainError):
        memory.create_memory(
            store, "long_term", _base_fields(from_claim_ids=[short["id"]])
        )
    with pytest.raises(DomainError):
        memory.create_memory(
            store, "long_term", _base_fields(from_claim_ids=[verified, unverified])
        )
    assert store.list_memories("long_term") == []
    assert _edges(store) == []


def test_long_term_research_fact_defaults_and_edges(store):
    claim1 = _add_claim(store)
    claim2 = _add_claim(store)
    card = memory.create_memory(
        store, "long_term", _base_fields(from_claim_ids=[claim1, claim2, claim1])
    )
    assert card["id"].startswith("lt_")
    assert card["type"] == "long_term"
    assert card["importance"] == 0.5
    assert card["confidence"] == 0.5
    assert card["verification"] == "verified"
    assert card["status"] == "active"
    assert card["tags"] == []
    assert card["project"] is None
    assert card["link_count"] == 2
    row = store.get_memory("long_term", card["id"])
    assert row["kind"] == "research_fact"
    assert row["supersedes_id"] is None
    edges = _edges(store)
    assert {(e["src_id"], e["dst_id"], e["relation"]) for e in edges} == {
        (card["id"], claim1, "derived_from"),
        (card["id"], claim2, "derived_from"),
    }
    assert all(e["active"] == 1 and e["version"] == 1 for e in edges)


def test_supersede_research_fact_inheritance_and_overrides(store):
    claim1 = _add_claim(store)
    claim2 = _add_claim(store)
    old = memory.create_memory(
        store,
        "long_term",
        _base_fields(
            headline="Old research fact",
            abstract="Old abstract.",
            tags=["old-tag"],
            project="proj-old",
            importance=0.6,
            confidence=0.4,
            from_claim_ids=[claim1],
        ),
    )
    inherited = memory.supersede_memory(
        store,
        old["id"],
        {
            "headline": "New research fact",
            "abstract": "New abstract.",
            "body": "New body",
        },
        [claim1],
    )
    assert inherited["status"] == "active"
    assert inherited["verification"] == "verified"
    assert inherited["tags"] == ["old-tag"]
    assert inherited["project"] == "proj-old"
    assert inherited["importance"] == 0.6
    assert inherited["confidence"] == 0.4
    assert inherited["id"] != old["id"]
    assert store.get_memory("long_term", old["id"])["status"] == "superseded"
    new_row = store.get_memory("long_term", inherited["id"])
    assert new_row["kind"] == "research_fact"
    assert new_row["supersedes_id"] == old["id"]
    pairs = {(e["src_id"], e["dst_id"], e["relation"]) for e in _edges(store)}
    assert (inherited["id"], old["id"], "supersedes") in pairs
    assert (old["id"], inherited["id"], "superseded_by") in pairs
    assert (inherited["id"], claim1, "derived_from") in pairs

    overridden = memory.supersede_memory(
        store,
        inherited["id"],
        {
            "headline": "Third research fact",
            "abstract": "Third abstract.",
            "body": "Third body",
            "tags": ["new-tag"],
            "project": "proj-new",
            "importance": 0.9,
            "confidence": 0.2,
            "verification": "unverified",
        },
        [claim2],
    )
    assert overridden["tags"] == ["new-tag"]
    assert overridden["project"] == "proj-new"
    assert overridden["importance"] == 0.9
    assert overridden["confidence"] == 0.2
    assert overridden["verification"] == "verified"
    pairs = {(e["src_id"], e["dst_id"], e["relation"]) for e in _edges(store)}
    assert (overridden["id"], claim2, "derived_from") in pairs
    assert (overridden["id"], inherited["id"], "supersedes") in pairs
    assert store.get_memory("long_term", inherited["id"])["status"] == "superseded"


def test_supersede_research_fact_requires_verified_claims(store):
    claim = _add_claim(store)
    old = memory.create_memory(store, "long_term", _base_fields(from_claim_ids=[claim]))
    unverified = _add_claim(store, verification="unverified")
    before = {(e["src_id"], e["dst_id"], e["relation"]) for e in _edges(store)}
    for claims in ([], [unverified], ["dist_" + "0" * 26]):
        with pytest.raises(DomainError):
            memory.supersede_memory(
                store, old["id"], _base_fields(headline="Next headline"), claims
            )
    assert store.get_memory("long_term", old["id"])["status"] == "active"
    assert {(e["src_id"], e["dst_id"], e["relation"]) for e in _edges(store)} == before
    assert len(store.list_memories("long_term")) == 1


def test_supersede_personal_memory(store):
    st = memory.create_memory(
        store,
        "short_term",
        _base_fields(
            tags=["alpha"],
            project="proj",
            importance=0.8,
            confidence=0.6,
            pinned=True,
        ),
    )
    result = memory.consolidate(store)
    assert result["promoted"][0]["id"] == st["id"]
    lt_id = result["promoted"][0]["promoted_to"]
    with pytest.raises(UsageError):
        memory.supersede_memory(
            store, lt_id, _base_fields(headline="Nope"), ["dist_" + "0" * 26]
        )
    successor = memory.supersede_memory(
        store,
        lt_id,
        {
            "headline": "Personal update",
            "abstract": "Updated personal abstract.",
            "body": "Updated body",
            "importance": 0.9,
            "verification": "verified",
        },
        [],
    )
    assert successor["status"] == "active"
    assert successor["verification"] == "asserted"
    assert successor["tags"] == ["alpha"]
    assert successor["project"] == "proj"
    assert successor["importance"] == 0.9
    assert successor["confidence"] == 0.6
    row = store.get_memory("long_term", successor["id"])
    assert row["kind"] == "personal_memory"
    assert row["supersedes_id"] == lt_id
    assert store.get_memory("long_term", lt_id)["status"] == "superseded"


def test_supersede_rejects_non_long_term_and_invalid(store):
    st = memory.create_memory(store, "short_term", _base_fields())
    with pytest.raises(DomainError):
        memory.supersede_memory(store, st["id"], _base_fields(), [])
    with pytest.raises(DomainError):
        memory.supersede_memory(store, "lt_" + "0" * 26, _base_fields(), [])
    claim = _add_claim(store)
    old = memory.create_memory(store, "long_term", _base_fields(from_claim_ids=[claim]))
    with pytest.raises(UsageError):
        memory.supersede_memory(
            store, old["id"], {"headline": "Only headline"}, [claim]
        )
    memory.supersede_memory(
        store, old["id"], _base_fields(headline="Successor"), [claim]
    )
    with pytest.raises(DomainError):
        memory.supersede_memory(
            store, old["id"], _base_fields(headline="Again"), [claim]
        )


# ---------- deletion, cleanup, consolidation ----------


def test_delete_memory_deactivates_edges_and_audits(store):
    claim = _add_claim(store)
    lt = memory.create_memory(store, "long_term", _base_fields(from_claim_ids=[claim]))
    st = memory.create_memory(store, "short_term", _base_fields())
    graph.add_edge(store, st["id"], lt["id"], "mentions")
    assert memory.get_memory(store, st["id"])["link_count"] == 1
    outcome = memory.delete_memory(store, st["id"])
    assert outcome["deleted"] is True
    assert outcome["deactivated_edges"] == 1
    assert _find(store, st["id"]) is None
    assert store.get_memory("short_term", st["id"]) is None
    node_count = store.conn.execute(
        "SELECT COUNT(*) FROM graph.nodes WHERE memory_id=?", (st["id"],)
    ).fetchone()[0]
    assert node_count == 0
    assert all(
        e["src_id"] != st["id"] and e["dst_id"] != st["id"]
        for e in _edges(store, active=True)
    )
    historical = _edges(store, active=False)
    assert len(historical) == 1
    assert historical[0]["active"] == 0
    assert store.check_storage() == []
    audited = read_audit(store.config.root, action="memory.delete")
    assert len(audited) == 1
    assert audited[0]["target_ids"] == [st["id"]]
    assert audited[0]["details"]["tombstone"] is True
    assert memory.get_memory(store, lt["id"])["link_count"] == 1
    with pytest.raises(DomainError):
        memory.delete_memory(store, st["id"])


def test_cleanup_removes_expired_temporary(store):
    expired = memory.create_memory(
        store, "temporary", _base_fields(ttl_hours=1, task_id="a")
    )
    kept = memory.create_memory(
        store, "temporary", _base_fields(ttl_hours=48, task_id="b")
    )
    st = memory.create_memory(store, "short_term", _base_fields())
    graph.add_edge(store, expired["id"], st["id"], "mentions")
    future = datetime.now(UTC) + timedelta(hours=2)
    result = memory.cleanup(store, now=future)
    assert result == {"deleted": [expired["id"]], "count": 1}
    assert store.get_memory("temporary", expired["id"]) is None
    assert store.get_memory("temporary", kept["id"]) is not None
    assert memory.get_memory(store, st["id"])["link_count"] == 0
    assert store.check_storage() == []
    audited = read_audit(store.config.root, action="memory.cleanup")
    assert len(audited) == 1
    assert audited[0]["target_ids"] == [expired["id"]]
    assert memory.cleanup(store, now=future) == {"deleted": [], "count": 0}
    assert len(read_audit(store.config.root, action="memory.cleanup")) == 1


def test_consolidate_promotes_access_importance_pinned(store):
    by_access = memory.create_memory(
        store,
        "short_term",
        _base_fields(
            tags=["t1"],
            project="proj",
            importance=0.6,
            confidence=0.7,
            body="body access",
        ),
    )
    store.update_memory("short_term", by_access["id"], {"retrieval_count": 3})
    by_importance = memory.create_memory(
        store, "short_term", _base_fields(importance=0.7)
    )
    by_pinned = memory.create_memory(store, "short_term", _base_fields(pinned=True))
    not_promoted = memory.create_memory(store, "short_term", _base_fields())

    result = memory.consolidate(store)
    promoted_ids = {entry["id"] for entry in result["promoted"]}
    assert promoted_ids == {by_access["id"], by_importance["id"], by_pinned["id"]}
    assert result["archived"] == []
    for entry in result["promoted"]:
        long_term = store.get_memory("long_term", entry["promoted_to"])
        assert long_term["kind"] == "personal_memory"
        assert long_term["verification"] == "asserted"
        assert long_term["status"] == "active"
        short_term = store.get_memory("short_term", entry["id"])
        assert short_term["status"] == "promoted"
        assert short_term["promoted_to"] == entry["promoted_to"]
    access_entry = next(e for e in result["promoted"] if e["id"] == by_access["id"])
    card = memory.get_memory(store, access_entry["promoted_to"])
    assert card["tags"] == ["t1"]
    assert card["project"] == "proj"
    assert card["importance"] == 0.6
    assert card["confidence"] == 0.7
    assert card["verification"] == "asserted"
    assert card["link_count"] == 1
    long_term = store.get_memory("long_term", access_entry["promoted_to"])
    assert long_term["headline"] == "Short headline"
    assert long_term["body"] == "body access"
    assert store.get_memory("short_term", not_promoted["id"])["status"] == "active"
    derived = {
        (e["src_id"], e["dst_id"])
        for e in _edges(store)
        if e["relation"] == "derived_from"
    }
    assert (access_entry["promoted_to"], by_access["id"]) in derived
    assert store.check_storage() == []
    audited = read_audit(store.config.root, action="memory.consolidate")
    assert len(audited) == 1


def test_consolidate_archives_stale_short_term(store):
    now = datetime.now(UTC)
    stale = memory.create_memory(store, "short_term", _base_fields())
    store.update_memory(
        "short_term", stale["id"], {"created_at": _iso(now - timedelta(days=31))}
    )
    fresh = memory.create_memory(store, "short_term", _base_fields())
    store.update_memory(
        "short_term", fresh["id"], {"created_at": _iso(now - timedelta(days=29))}
    )
    old_but_accessed = memory.create_memory(store, "short_term", _base_fields())
    store.update_memory(
        "short_term",
        old_but_accessed["id"],
        {
            "created_at": _iso(now - timedelta(days=40)),
            "last_accessed_at": _iso(now - timedelta(days=1)),
        },
    )
    last_access_old = memory.create_memory(store, "short_term", _base_fields())
    store.update_memory(
        "short_term",
        last_access_old["id"],
        {
            "created_at": _iso(now - timedelta(days=2)),
            "last_accessed_at": _iso(now - timedelta(days=31)),
        },
    )
    claim = _add_claim(store)
    long_term = memory.create_memory(
        store, "long_term", _base_fields(from_claim_ids=[claim])
    )
    store.update_memory(
        "long_term", long_term["id"], {"created_at": _iso(now - timedelta(days=400))}
    )
    result = memory.consolidate(store, now=now)
    archived_ids = {entry["id"] for entry in result["archived"]}
    assert archived_ids == {stale["id"], last_access_old["id"]}
    assert result["promoted"] == []
    assert store.get_memory("short_term", stale["id"])["status"] == "archived"
    assert store.get_memory("short_term", fresh["id"])["status"] == "active"
    assert store.get_memory("short_term", old_but_accessed["id"])["status"] == "active"
    assert store.get_memory("long_term", long_term["id"])["status"] == "active"
    assert len(store.list_memories("long_term")) == 1
    assert len(read_audit(store.config.root, action="memory.consolidate")) == 1


def test_consolidate_dry_run_changes_nothing(store):
    now = datetime.now(UTC)
    pinned = memory.create_memory(store, "short_term", _base_fields(pinned=True))
    stale = memory.create_memory(store, "short_term", _base_fields())
    store.update_memory(
        "short_term", stale["id"], {"created_at": _iso(now - timedelta(days=31))}
    )
    result = memory.consolidate(store, dry_run=True, now=now)
    assert result["dry_run"] is True
    assert result["promoted"] == [{"id": pinned["id"], "promoted_to": None}]
    assert result["archived"] == [{"id": stale["id"]}]
    assert store.get_memory("short_term", pinned["id"])["status"] == "active"
    assert store.get_memory("short_term", stale["id"])["status"] == "active"
    assert store.list_memories("long_term") == []
    assert _edges(store) == []
    assert read_audit(store.config.root, action="memory.consolidate") == []


# ---------- handoff ----------


def test_handoff_set_writes_pointer_record(store, tmp_path):
    first = memory.create_memory(store, "short_term", _base_fields())
    second = memory.create_memory(store, "short_term", _base_fields())
    record = handoff.set_handoff(
        store,
        "Continue build",
        [(second["id"], "newer"), (first["id"], "older")],
        next_action="run tests",
        gate="stage 3",
    )
    assert record["schema_version"] == 1
    assert record["task"] == "Continue build"
    assert [entry["id"] for entry in record["memories"]] == [second["id"], first["id"]]
    assert [entry["why"] for entry in record["memories"]] == ["newer", "older"]
    assert record["next_action"] == "run tests"
    assert record["gate"] == "stage 3"
    path = tmp_path / "HANDOFF.json"
    assert path.exists()
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == record
    assert set(on_disk) == {
        "schema_version",
        "task",
        "memories",
        "next_action",
        "gate",
        "updated_at",
    }
    assert list(tmp_path.glob(".HANDOFF.*")) == []
    assert handoff.show_handoff(store) == record
    assert handoff.validate_handoff(store) == record
    audited = read_audit(tmp_path, action="handoff.set")
    assert audited[-1]["target_ids"] == [second["id"], first["id"]]

    minimal = handoff.set_handoff(store, "Minimal task", [])
    assert set(minimal) == {"schema_version", "task", "memories", "updated_at"}
    assert handoff.validate_handoff(store) == minimal


def test_handoff_set_schema_limits(store):
    mem = memory.create_memory(store, "short_term", _base_fields())
    good = [(mem["id"], "reason")]
    bad_cases = [
        {"task": "t" * 81, "memories": good},
        {"task": "line\nbreak", "memories": good},
        {"task": "   ", "memories": good},
        {"task": "ok", "memories": [(mem["id"], "w" * 121)]},
        {"task": "ok", "memories": [(mem["id"], "line\nbreak")]},
        {"task": "ok", "memories": good, "next_action": "n" * 161},
        {"task": "ok", "memories": good, "gate": "g" * 161},
        {"task": "ok", "memories": good, "next_action": "a\nb"},
        {"task": "ok", "memories": good, "gate": "a\rb"},
        {
            "task": "ok",
            "memories": [(f"st_{i:026d}", "x") for i in range(6)],
        },
    ]
    for kwargs in bad_cases:
        with pytest.raises(UsageError):
            handoff.set_handoff(store, **kwargs)
    assert not (store.config.root / "HANDOFF.json").exists()
    assert read_audit(store.config.root, action="handoff.set") == []


def test_handoff_failed_set_preserves_previous_file(store):
    mem = memory.create_memory(store, "short_term", _base_fields())
    record = handoff.set_handoff(store, "First task", [(mem["id"], "reason")])
    path = store.config.handoff_path
    before = path.read_bytes()
    with pytest.raises(UsageError):
        handoff.set_handoff(store, "x" * 81, [(mem["id"], "reason")])
    assert path.read_bytes() == before
    with pytest.raises(DomainError):
        handoff.set_handoff(store, "Second task", [("st_" + "0" * 26, "missing")])
    assert path.read_bytes() == before
    assert handoff.validate_handoff(store) == record


def test_handoff_reference_rules(store):
    active = memory.create_memory(store, "short_term", _base_fields())
    missing_id = "st_" + "0" * 26
    with pytest.raises(DomainError):
        handoff.set_handoff(store, "task", [(missing_id, "gone")])

    expired = memory.create_memory(
        store, "temporary", _base_fields(expires_at="2020-01-01T00:00:00Z")
    )
    with pytest.raises(DomainError):
        handoff.set_handoff(store, "task", [(expired["id"], "expired")])

    claim = _add_claim(store)
    lt1 = memory.create_memory(store, "long_term", _base_fields(from_claim_ids=[claim]))
    lt2 = memory.supersede_memory(
        store, lt1["id"], _base_fields(headline="New headline"), [claim]
    )
    with pytest.raises(DomainError):
        handoff.set_handoff(store, "task", [(lt1["id"], "superseded")])
    handoff.set_handoff(store, "task", [(lt2["id"], "current")])

    pinned = memory.create_memory(store, "short_term", _base_fields(pinned=True))
    stale = memory.create_memory(store, "short_term", _base_fields())
    store.update_memory(
        "short_term",
        stale["id"],
        {"created_at": _iso(datetime.now(UTC) - timedelta(days=31))},
    )
    result = memory.consolidate(store)
    assert pinned["id"] in {entry["id"] for entry in result["promoted"]}
    assert stale["id"] in {entry["id"] for entry in result["archived"]}
    with pytest.raises(DomainError):
        handoff.set_handoff(store, "task", [(pinned["id"], "promoted")])
    with pytest.raises(DomainError):
        handoff.set_handoff(store, "task", [(stale["id"], "archived")])
    handoff.set_handoff(store, "task", [(active["id"], "active")])


def test_handoff_validate_after_delete_and_show_absent(store):
    assert handoff.show_handoff(store) is None
    with pytest.raises(DomainError):
        handoff.validate_handoff(store)
    mem = memory.create_memory(store, "short_term", _base_fields())
    handoff.set_handoff(store, "task", [(mem["id"], "reason")])
    memory.delete_memory(store, mem["id"])
    with pytest.raises(DomainError):
        handoff.validate_handoff(store)
    with pytest.raises(DomainError):
        handoff.show_handoff(store)
    with pytest.raises(DomainError):
        handoff.resume(store)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update({"notes": "narrative"}),
        lambda r: r.pop("task"),
        lambda r: r.update({"schema_version": 2}),
        lambda r: r.update({"schema_version": True}),
        lambda r: r.update({"task": "t" * 81}),
        lambda r: r.update({"task": "a\nb"}),
        lambda r: r.update(
            {"memories": [{"id": f"st_{i:026d}", "why": "x"} for i in range(6)]}
        ),
        lambda r: r.update({"memories": "not-a-list"}),
        lambda r: r.update(
            {"memories": [{"id": "st_" + "0" * 26, "why": "ok", "extra": 1}]}
        ),
        lambda r: r.update({"memories": [{"id": "st_" + "0" * 26}]}),
        lambda r: r.update({"memories": [{"id": "st_" + "0" * 26, "why": "w" * 121}]}),
        lambda r: r.update({"memories": [{"id": "st_" + "0" * 26, "why": "a\nb"}]}),
        lambda r: r.update({"next_action": "n" * 161}),
        lambda r: r.update({"gate": "g" * 161}),
        lambda r: r.update({"gate": None}),
        lambda r: r.update({"updated_at": "not-a-date"}),
        lambda r: r.update({"memories": ["not-an-object"]}),
    ],
)
def test_handoff_validate_rejects_tampered_schema(store, mutate):
    record = {
        "schema_version": 1,
        "task": "task",
        "memories": [],
        "updated_at": now_iso(),
    }
    mutate(record)
    store.config.handoff_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(UsageError):
        handoff.validate_handoff(store)
    with pytest.raises(UsageError):
        handoff.show_handoff(store)


def test_handoff_validate_rejects_invalid_json(store):
    store.config.handoff_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(UsageError):
        handoff.validate_handoff(store)
    with pytest.raises(UsageError):
        handoff.show_handoff(store)


def test_resume_cards_and_open_bodies(store):
    first = memory.create_memory(store, "short_term", _base_fields(body="body one"))
    second = memory.create_memory(
        store, "temporary", _base_fields(body="body two", task_id="t")
    )
    handoff.set_handoff(
        store, "task", [(second["id"], "second"), (first["id"], "first")]
    )
    result = handoff.resume(store)
    assert set(result) == {"handoff", "cards", "opened"}
    assert result["opened"] == []
    assert [card["id"] for card in result["cards"]] == [second["id"], first["id"]]
    assert all("body" not in card for card in result["cards"])

    one = handoff.resume(store, open_n=1)
    assert len(one["opened"]) == 1
    assert one["opened"][0]["id"] == second["id"]
    assert one["opened"][0]["body"] == "body two"
    assert all("body" not in card for card in one["cards"])

    both = handoff.resume(store, open_n=3)
    assert [entry["id"] for entry in both["opened"]] == [second["id"], first["id"]]
    assert both["opened"][1]["body"] == "body one"


def test_resume_open_bounds(store):
    mem = memory.create_memory(store, "short_term", _base_fields())
    handoff.set_handoff(store, "task", [(mem["id"], "reason")])
    for bad in (4, -1, True, "1"):
        with pytest.raises(UsageError):
            handoff.resume(store, open_n=bad)


def test_resume_invalid_handoff_raises_without_cards(store):
    mem = memory.create_memory(store, "short_term", _base_fields())
    handoff.set_handoff(store, "task", [(mem["id"], "reason")])
    memory.delete_memory(store, mem["id"])
    with pytest.raises(DomainError):
        handoff.resume(store, open_n=2)


def test_resume_worst_case_card_pack_within_budget(store):
    headline = (
        "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima"
    )
    abstract = " ".join(f"w{i}" for i in range(40))
    tags = [chr(ord("a") + i) * 24 for i in range(6)]
    project = "p" * 40
    ids = []
    for _ in range(5):
        card = memory.create_memory(
            store,
            "short_term",
            _base_fields(
                headline=headline,
                abstract=abstract,
                tags=tags,
                project=project,
            ),
        )
        ids.append(card["id"])
    handoff.set_handoff(
        store,
        "t" * 80,
        [(mid, "r" * 120) for mid in ids],
        next_action="n" * 160,
        gate="g" * 160,
    )
    result = handoff.resume(store, open_n=0)
    assert len(result["cards"]) == 5
    assert len(result["opened"]) == 0
    packed = json.dumps(result, ensure_ascii=False)
    assert len(packed) <= 6000
