"""Focused tests for the shared graph layer and hybrid retrieval."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest

from jjjardev_stack import retrieval
from jjjardev_stack.audit import read_audit
from jjjardev_stack.config import DEFAULTS, Config
from jjjardev_stack.errors import DomainError, UsageError
from jjjardev_stack.graph import activate, add_edge, link_count, links, unlink_edge
from jjjardev_stack.ids import TYPE_TO_PREFIX, new_id
from jjjardev_stack.models import now_iso
from jjjardev_stack.retrieval import embed_text, search
from jjjardev_stack.vaults import VaultStore


@pytest.fixture
def store(tmp_path):
    config = Config(
        root=tmp_path,
        config_path=tmp_path / "jds.toml",
        values=copy.deepcopy(DEFAULTS),
    )
    instance = VaultStore(config)
    try:
        yield instance
    finally:
        instance.close()


def add_mem(
    store: VaultStore,
    vault: str,
    *,
    headline: str,
    abstract: str | None = None,
    body: str = "",
    tags: list[str] | None = None,
    project: str | None = None,
    importance: float = 0.5,
    confidence: float = 0.5,
    verification: str = "asserted",
    status: str = "active",
    updated_at: str | None = None,
    expires_at: str | None = None,
    pinned: int = 0,
) -> str:
    memory_id = new_id(TYPE_TO_PREFIX[vault])
    now = now_iso()
    row = {
        "id": memory_id,
        "type": vault,
        "schema_version": 1,
        "headline": headline,
        "abstract": abstract if abstract is not None else headline,
        "body": body,
        "tags": list(tags or []),
        "project": project,
        "importance": importance,
        "confidence": confidence,
        "verification": verification,
        "status": status,
        "created_at": now,
        "updated_at": updated_at or now,
        "expires_at": expires_at,
        "retrieval_count": 0,
        "last_accessed_at": None,
        "pinned": pinned,
    }
    store.insert_memory(vault, row)
    return memory_id


# ---------- graph ----------


def test_add_edge_across_vaults_records_nodes_and_audit(store):
    src = add_mem(store, "short_term", headline="Src", abstract="src")
    dst = add_mem(store, "long_term", headline="Dst", abstract="dst")
    edge = add_edge(store, src, dst, "supports", weight=0.75, evidence_id=dst)

    assert edge["id"].startswith("edge_")
    assert edge["src_id"] == src and edge["dst_id"] == dst
    assert edge["relation"] == "supports"
    assert edge["weight"] == pytest.approx(0.75)
    assert edge["version"] == 1
    assert edge["active"] is True
    assert edge["evidence_id"] == dst

    nodes = {
        r["memory_id"]: r["vault_type"]
        for r in store.conn.execute("SELECT memory_id, vault_type FROM graph.nodes")
    }
    assert nodes == {src: "short_term", dst: "long_term"}

    audits = read_audit(store.root, action="link")
    assert len(audits) == 1
    assert audits[0]["target_ids"] == [edge["id"]]
    assert audits[0]["details"]["relation"] == "supports"


def test_add_edge_validation_rejects_bad_input_without_state(store):
    src = add_mem(store, "short_term", headline="Src", abstract="src")
    dst = add_mem(store, "short_term", headline="Dst", abstract="dst")

    with pytest.raises(UsageError):
        add_edge(store, src, dst, "not_a_relation")
    with pytest.raises(UsageError):
        add_edge(store, src, dst, "supports", weight=1.5)
    with pytest.raises(UsageError):
        add_edge(store, src, dst, "supports", weight=-0.1)
    with pytest.raises(UsageError):
        add_edge(store, src, dst, "supports", weight=float("nan"))
    with pytest.raises(DomainError):
        add_edge(store, src, "st_missing", "supports")
    with pytest.raises(DomainError):
        add_edge(store, "lt_missing", dst, "supports")

    count = store.conn.execute("SELECT COUNT(*) AS n FROM graph.edges").fetchone()["n"]
    assert count == 0
    assert read_audit(store.root, action="link") == []
    assert (
        store.conn.execute("SELECT COUNT(*) AS n FROM graph.nodes").fetchone()["n"] == 0
    )


def test_add_edge_versions_same_tuple_and_preserves_history(store):
    src = add_mem(store, "short_term", headline="Src", abstract="src")
    dst = add_mem(store, "short_term", headline="Dst", abstract="dst")
    first = add_edge(store, src, dst, "refines", weight=0.3)
    second = add_edge(store, src, dst, "refines", weight=0.9)

    assert second["id"] != first["id"]
    assert second["version"] == 2
    active = links(store, src)
    assert [e["id"] for e in active] == [second["id"]]
    assert active[0]["weight"] == pytest.approx(0.9)

    history = {e["version"]: e for e in links(store, src, active_only=False)}
    assert history[1]["active"] is False
    assert history[2]["active"] is True
    assert link_count(store, src) == 1
    assert link_count(store, dst) == 1


def test_unlink_edge_deactivates_and_relink_creates_next_version(store):
    src = add_mem(store, "short_term", headline="Src", abstract="src")
    dst = add_mem(store, "long_term", headline="Dst", abstract="dst")
    first = add_edge(store, src, dst, "about")
    second = add_edge(store, src, dst, "about", weight=0.6)

    deactivated = unlink_edge(store, second["id"])
    assert deactivated["active"] is False
    assert link_count(store, src) == 0
    assert links(store, src) == []

    with pytest.raises(DomainError):
        unlink_edge(store, second["id"])
    with pytest.raises(DomainError):
        unlink_edge(store, first["id"])
    with pytest.raises(DomainError):
        unlink_edge(store, "edge_does_not_exist")

    audits = read_audit(store.root, action="unlink")
    assert len(audits) == 1
    assert audits[0]["target_ids"] == [second["id"]]

    third = add_edge(store, src, dst, "about", weight=0.8)
    assert third["version"] == 3
    assert [e["id"] for e in links(store, dst)] == [third["id"]]
    assert link_count(store, dst) == 1


def test_links_and_link_count_touch_both_directions(store):
    a = add_mem(store, "short_term", headline="A", abstract="a")
    b = add_mem(store, "short_term", headline="B", abstract="b")
    c = add_mem(store, "long_term", headline="C", abstract="c")
    e_ab = add_edge(store, a, b, "mentions")
    e_ca = add_edge(store, c, a, "about")

    assert {e["id"] for e in links(store, a)} == {e_ab["id"], e_ca["id"]}
    assert {e["id"] for e in links(store, c)} == {e_ca["id"]}
    assert link_count(store, a) == 2
    assert link_count(store, b) == 1
    assert link_count(store, c) == 1
    unlink_edge(store, e_ca["id"])
    assert link_count(store, a) == 1


def test_activate_bounded_hops_and_decay(store):
    a = add_mem(store, "short_term", headline="A", abstract="a")
    b = add_mem(store, "short_term", headline="B", abstract="b")
    c = add_mem(store, "short_term", headline="C", abstract="c")
    d = add_mem(store, "short_term", headline="D", abstract="d")
    add_edge(store, a, b, "about", weight=1.0)
    add_edge(store, b, c, "about", weight=0.5)
    add_edge(store, c, d, "about", weight=1.0)

    one = activate(store, {a: 1.0}, max_hops=1, decay=0.5, max_nodes=10)
    assert set(one) == {a, b}
    assert one[a] == pytest.approx(1.0)
    assert one[b] == pytest.approx(0.5)

    two = activate(store, {a: 1.0}, max_hops=2, decay=0.5, max_nodes=10)
    assert set(two) == {a, b, c}
    assert two[c] == pytest.approx(0.125)

    three = activate(store, {a: 1.0}, max_hops=3, decay=0.5, max_nodes=10)
    assert set(three) == {a, b, c, d}
    assert three[d] == pytest.approx(0.0625)

    reverse = activate(store, {c: 1.0}, max_hops=1, decay=0.5, max_nodes=10)
    assert set(reverse) == {c, b, d}
    assert reverse[b] == pytest.approx(0.25)


def test_activate_respects_max_nodes_weights_and_skips_inactive(store):
    hub = add_mem(store, "short_term", headline="Hub", abstract="hub")
    neighbors = []
    for i in range(8):
        node = add_mem(store, "long_term", headline=f"N{i}", abstract=f"n{i}")
        neighbors.append((node, 0.2 + i * 0.1))
        add_edge(store, hub, node, "mentions", weight=0.2 + i * 0.1)
    zero = add_mem(store, "long_term", headline="Zero", abstract="zero")
    add_edge(store, hub, zero, "mentions", weight=0.0)

    act = activate(store, {hub: 1.0}, max_hops=2, decay=0.5, max_nodes=5)
    assert len(act) == 6
    assert hub in act
    assert zero not in act
    top_five = {node for node, _ in sorted(neighbors, key=lambda kv: -kv[1])[:5]}
    assert set(act) == {hub} | top_five

    # Inactive edges never propagate.
    extra = add_mem(store, "long_term", headline="Extra", abstract="extra")
    edge = add_edge(store, hub, extra, "refines", weight=1.0)
    unlink_edge(store, edge["id"])
    act2 = activate(store, {hub: 1.0}, max_hops=1, decay=0.5, max_nodes=50)
    assert extra not in act2
    assert len(links(store, hub)) == 9  # eight mentions edges plus the zero-weight edge
    # Weight zero edge never propagates.
    assert zero not in activate(store, {hub: 1.0}, max_hops=3, decay=0.5, max_nodes=50)


def test_activate_handles_cycles_empty_and_zero_limits(store):
    a = add_mem(store, "short_term", headline="A", abstract="a")
    b = add_mem(store, "short_term", headline="B", abstract="b")
    add_edge(store, a, b, "supports", weight=0.8)
    add_edge(store, b, a, "supports", weight=1.0)

    act = activate(store, {a: 1.0}, max_hops=5, decay=0.5, max_nodes=50)
    assert set(act) == {a, b}
    assert act[a] == pytest.approx(1.0)
    assert act[b] == pytest.approx(0.5)  # strongest incident edge weight 1.0 wins

    assert activate(store, {}) == {}
    assert activate(store, {a: 0.7}, max_hops=2, max_nodes=0) == {a: pytest.approx(0.7)}
    assert activate(store, {a: 0.7}, max_hops=0, max_nodes=10) == {
        a: pytest.approx(0.7)
    }


# ---------- retrieval ----------


def test_embed_text_sparse_is_deterministic_normalized_and_sized():
    model, vec = embed_text("Quantum memory graph retrieval", dense_model=None, dim=64)
    assert model == "sparse-fnv1a-64"
    assert len(vec) == 64
    assert sum(v * v for v in vec) == pytest.approx(1.0)
    assert embed_text("Quantum memory graph retrieval", dense_model=None, dim=64) == (
        model,
        vec,
    )

    _, other = embed_text("banana orchard sunrise", dense_model=None, dim=64)
    same_dot = sum(a * b for a, b in zip(vec, vec))
    other_dot = sum(a * b for a, b in zip(vec, other))
    assert same_dot == pytest.approx(1.0)
    assert other_dot < 0.5

    zero_model, zero = embed_text("", dense_model=None, dim=256)
    assert zero_model == "sparse-fnv1a-256"
    assert len(zero) == 256 and all(v == 0.0 for v in zero)

    default_model, default_vec = embed_text("hello world")
    assert default_model == "sparse-fnv1a-256"
    assert len(default_vec) == 256
    assert sum(v * v for v in default_vec) == pytest.approx(1.0)


def test_embed_text_dense_branch_and_sparse_fallback(monkeypatch):
    monkeypatch.setattr(
        retrieval, "_dense_embed", lambda text, model: [0.5, 0.5, 0.5, 0.5]
    )
    model, vec = embed_text("anything", dense_model="fake/model", dim=32)
    assert model == "fake/model"
    assert vec == [0.5, 0.5, 0.5, 0.5]

    monkeypatch.setattr(retrieval, "_dense_embed", lambda text, model: None)
    model, vec = embed_text("anything", dense_model="fake/model", dim=32)
    assert model == "sparse-fnv1a-32"
    assert len(vec) == 32
    assert sum(v * v for v in vec) == pytest.approx(1.0)


def test_search_hybrid_sparse_filters_excluded_states_and_returns_cards(store):
    now = datetime.now(UTC)
    past = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    future = (now + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    active_lt = add_mem(
        store,
        "long_term",
        headline="Quantum memory graph",
        abstract="graph activation retrieval",
        body="quantum memory activation",
        tags=["memory", "graph"],
        project="alpha",
    )
    active_tmp = add_mem(
        store,
        "temporary",
        headline="Quantum scratch",
        abstract="quantum task scratch",
        body="quantum scratch",
        expires_at=future,
    )
    superseded = add_mem(
        store,
        "long_term",
        headline="Quantum superseded",
        body="quantum old",
        status="superseded",
    )
    archived = add_mem(
        store,
        "short_term",
        headline="Quantum archived",
        body="quantum archived",
        status="archived",
    )
    promoted = add_mem(
        store,
        "short_term",
        headline="Quantum promoted",
        body="quantum promoted",
        status="promoted",
    )
    expired = add_mem(
        store,
        "temporary",
        headline="Quantum expired",
        body="quantum expired",
        expires_at=past,
    )

    resp = search(store, "quantum", graph=False, update_stats=False)
    assert set(resp) == {"query", "retrieval_mode", "graph", "results"}
    assert resp["query"] == "quantum"
    assert resp["retrieval_mode"] == "hybrid-sparse"
    assert resp["graph"] is False
    ids = [r["id"] for r in resp["results"]]
    assert active_lt in ids
    assert active_tmp in ids
    for excluded in (superseded, archived, promoted, expired):
        assert excluded not in ids
    for result in resp["results"]:
        assert "body" not in result
        assert "source_urls" not in result
        assert {"score", "similarity", "activation", "recency", "link_count"} <= set(
            result
        )
        assert result["activation"] == 0.0
        assert result["verification"] in {
            "verified",
            "unverified",
            "failed",
            "asserted",
            "not_applicable",
        }


def test_search_filters_by_vault_type_tags_project_and_limit(store):
    m1 = add_mem(
        store,
        "short_term",
        headline="Shared alpha graph",
        tags=["memory", "graph"],
        project="alpha",
    )
    m2 = add_mem(
        store,
        "short_term",
        headline="Shared beta memory",
        tags=["memory"],
        project="beta",
    )
    m3 = add_mem(
        store,
        "long_term",
        headline="Shared alpha other",
        tags=["other"],
        project="alpha",
    )
    m4 = add_mem(
        store,
        "raw",
        headline="Shared alpha capture",
        tags=["memory", "graph"],
        project="alpha",
    )

    def ids_for(**kwargs):
        kwargs.setdefault("graph", False)
        kwargs.setdefault("update_stats", False)
        return [r["id"] for r in search(store, "shared", **kwargs)["results"]]

    assert set(ids_for(vault_types=["short_term"])) == {m1, m2}
    assert set(ids_for(vault_types=["short_term", "raw"])) == {m1, m2, m4}
    assert set(ids_for(tags=["memory"])) == {m1, m2, m4}
    assert set(ids_for(tags=["memory", "graph"])) == {m1, m4}
    assert set(ids_for(project="alpha")) == {m1, m3, m4}
    assert set(ids_for(project="alpha", tags=["memory"], vault_types=["raw"])) == {m4}
    assert len(ids_for(limit=1)) == 1
    assert ids_for(limit=0) == []

    with pytest.raises(UsageError):
        search(store, "shared", vault_types=["bogus"])
    with pytest.raises(UsageError):
        search(store, "shared", limit=-3)


def test_search_updates_retrieval_stats_only_when_enabled(store):
    mem = add_mem(
        store, "short_term", headline="Counter recall target", abstract="counter"
    )
    first = search(store, "counter", graph=False)
    assert [r["id"] for r in first["results"]] == [mem]
    record = store.get_memory("short_term", mem)
    assert record["retrieval_count"] == 1
    assert record["last_accessed_at"] is not None

    second = search(store, "counter", graph=False, update_stats=False)
    assert [r["id"] for r in second["results"]] == [mem]
    record2 = store.get_memory("short_term", mem)
    assert record2["retrieval_count"] == 1
    assert record2["last_accessed_at"] == record["last_accessed_at"]


def test_search_vector_recall_uses_stored_embeddings(store):
    mem = add_mem(
        store,
        "short_term",
        headline="Unrelated label",
        abstract="nothing common",
        body="nothing",
    )
    model, vec = embed_text("vectoronly", dense_model=None, dim=256)
    store.set_embedding("short_term", mem, model, vec)

    resp = search(store, "vectoronly", graph=False, update_stats=False)
    ids = [r["id"] for r in resp["results"]]
    assert ids == [mem]
    assert resp["results"][0]["similarity"] == pytest.approx(1.0)
    assert resp["results"][0]["score"] > 0.0


def test_search_graph_activation_adds_related_memory_and_respects_config(store):
    a = add_mem(store, "short_term", headline="Zephyr memory note", abstract="zephyr")
    b = add_mem(
        store,
        "short_term",
        headline="Marble orchard",
        abstract="banana sunrise",
        tags=["notes"],
    )
    c = add_mem(store, "long_term", headline="Cinder harbor", abstract="cinder harbor")
    add_edge(store, a, b, "mentions", weight=0.8)
    add_edge(store, b, c, "mentions", weight=1.0)

    off = search(store, "zephyr", graph=False, update_stats=False)
    off_ids = [r["id"] for r in off["results"]]
    assert a in off_ids
    assert b not in off_ids and c not in off_ids

    on = search(store, "zephyr", graph=True, update_stats=False)
    assert on["graph"] is True
    by_id = {r["id"]: r for r in on["results"]}
    assert a in by_id and b in by_id and c in by_id
    assert by_id[b]["similarity"] == 0.0
    assert by_id[b]["activation"] == pytest.approx(0.4)
    assert by_id[b]["score"] > 0.0
    assert by_id[c]["activation"] == pytest.approx(0.2)

    store.config.values["retrieval"]["graph_hops"] = 1
    one_hop = search(store, "zephyr", graph=True, update_stats=False)
    one_ids = [r["id"] for r in one_hop["results"]]
    assert a in one_ids and b in one_ids and c not in one_ids

    store.config.values["retrieval"]["graph_hops"] = 2
    store.config.values["retrieval"]["graph_max_nodes"] = 1
    capped = search(store, "zephyr", graph=True, update_stats=False)
    capped_ids = [r["id"] for r in capped["results"]]
    assert a in capped_ids and b in capped_ids and c not in capped_ids


def test_search_seed_ids_seed_activation_and_graph_off_ignores_them(store):
    seed = add_mem(store, "short_term", headline="Alpha target", abstract="alpha")
    related = add_mem(store, "long_term", headline="Beta context", abstract="beta")
    add_edge(store, seed, related, "supports", weight=0.6)

    on = search(store, "", graph=True, seeds=[seed], update_stats=False)
    by_id = {r["id"]: r for r in on["results"]}
    assert set(by_id) == {seed, related}
    assert by_id[seed]["activation"] == pytest.approx(1.0)
    assert by_id[related]["activation"] == pytest.approx(0.3)
    assert by_id[seed]["similarity"] == 0.0

    off = search(store, "", graph=False, seeds=[seed], update_stats=False)
    assert off["results"] == []

    unknown = search(store, "", graph=True, seeds=["st_missing"], update_stats=False)
    assert unknown["results"] == []


def test_search_results_include_batched_link_count(store):
    a = add_mem(store, "short_term", headline="Anchored target", abstract="anchored")
    b = add_mem(store, "short_term", headline="Neighbor one", abstract="one")
    c = add_mem(store, "long_term", headline="Neighbor two", abstract="two")
    e_ab = add_edge(store, a, b, "mentions")
    add_edge(store, c, a, "about")
    # Re-versioning keeps one active edge for that tuple.
    add_edge(store, a, b, "mentions", weight=0.4)
    assert link_count(store, a) == 2

    resp = search(store, "anchored", graph=False, update_stats=False)
    result = next(r for r in resp["results"] if r["id"] == a)
    assert result["link_count"] == 2
    assert e_ab["id"] != result["id"]


def test_search_reports_dense_mode_when_dense_embedding_available(store, monkeypatch):
    def fake_dense(text: str, model: str) -> list[float]:
        if "quantum" in (text or "").lower():
            return [1.0, 0.0, 0.0, 0.0]
        return [0.0, 1.0, 0.0, 0.0]

    monkeypatch.setattr(retrieval, "_dense_embed", fake_dense)
    a = add_mem(store, "short_term", headline="Quantum note", abstract="quantum")
    b = add_mem(store, "short_term", headline="Other note", abstract="other")

    resp = search(store, "quantum", graph=False)
    assert resp["retrieval_mode"] == "hybrid-dense"
    assert [r["id"] for r in resp["results"]] == [a]
    stored = store.get_embedding("short_term", a)
    assert stored is not None
    assert stored[0] == DEFAULTS["retrieval"]["dense_model"]
    assert len(stored[1]) == 4
    assert store.get_embedding("short_term", b) is not None


def test_search_empty_query_and_tokenless_query_are_safe(store):
    add_mem(store, "short_term", headline="Something", abstract="something")
    no_match = search(store, "!!!", graph=False, update_stats=False)
    assert no_match["results"] == []
    empty = search(store, "", graph=True, update_stats=False)
    assert empty["results"] == []
