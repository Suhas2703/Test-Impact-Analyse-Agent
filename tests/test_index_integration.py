from pathlib import Path

from git import Actor, Repo

from app.agents.impact import ImpactAnalysisAgent
from app.agents.repository_index import RepositoryIndex, repository_fingerprint
from app.agents.semantic import SemanticSettings, SemanticTestIndex
from app.core.config import Settings
from app.models.common import ChangedFile
from app.providers.embeddings import HashingEmbedder
from app.providers.factory import reset_provider_cache
from app.providers.graphstore import GraphStore, InMemoryGraphStore
from app.providers.vectorstore import InMemoryVectorStore
from app.services.impact_service import ImpactService

AUTHOR = Actor("Test", "test@example.com")


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git_repo(root: Path) -> Repo:
    repo = Repo.init(root)
    repo.git.config("core.autocrlf", "false")
    _write(root, "shop/cart.py", "def add_item():\n    return 1\n")
    _write(
        root,
        "tests/test_cart.py",
        "from shop.cart import add_item\n\ndef test_add():\n    assert add_item()\n",
    )
    repo.git.add(A=True)
    repo.index.commit("init", author=AUTHOR, committer=AUTHOR)
    return repo


def test_fingerprint_is_head_for_clean_checkout_only(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path)

    assert repository_fingerprint(tmp_path) == f"git:{repo.head.commit.hexsha}"
    _write(tmp_path, "shop/new.py", "x = 1\n")
    assert repository_fingerprint(tmp_path) is None
    assert repository_fingerprint(tmp_path / "shop") is None  # sub-folder of a repo
    repo.close()


def test_graph_snapshot_is_reused_for_same_commit(tmp_path: Path) -> None:
    _git_repo(tmp_path).close()
    store = InMemoryGraphStore()
    index = RepositoryIndex(graph_store=store)
    repository_id = str(tmp_path.resolve())

    first, first_source = index.graph(tmp_path, repository_id, [])
    second, second_source = index.graph(tmp_path, repository_id, [])

    assert (first_source, second_source) == ("built+saved", "cache")
    assert second.imports == first.imports == {"tests/test_cart.py": {"shop/cart.py"}}


def test_broken_graph_store_falls_back_to_building(tmp_path: Path) -> None:
    _git_repo(tmp_path).close()

    class DownStore(GraphStore):
        def load_snapshot(self, repository_id, fingerprint):
            raise ConnectionError("neo4j is down")

        def save_snapshot(self, repository_id, fingerprint, graph, tests):
            raise ConnectionError("neo4j is down")

    agent = ImpactAnalysisAgent(repository_index=RepositoryIndex(graph_store=DownStore()))
    response = agent.analyze(str(tmp_path), [ChangedFile(path="shop/cart.py")])

    assert [item.test.name for item in response.directly_impacted_tests] == ["test_add"]


def test_semantic_index_adds_evidence_and_skips_unchanged_tests(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "payments/gateway.py",
        "def charge_credit_card(amount):\n    return amount\n",
    )
    _write(
        tmp_path,
        "tests/test_checkout.py",
        "def test_charge_credit_card_declined():\n"
        "    # card payment is declined by the gateway\n"
        "    assert True\n",
    )
    _write(tmp_path, "tests/test_profile.py", "def test_update_avatar_image():\n    assert True\n")
    store = InMemoryVectorStore()
    semantic = SemanticTestIndex(
        store, HashingEmbedder(), SemanticSettings(min_similarity=0.1, max_points=40)
    )
    agent = ImpactAnalysisAgent(semantic_index=semantic)
    patch = (
        "@@ -1,2 +1,2 @@\n"
        " def charge_credit_card(amount):\n"
        "-    return amount\n"
        "+    return gateway.charge(amount)\n"
    )

    response = agent.analyze(str(tmp_path), [ChangedFile(path="payments/gateway.py", patch=patch)])

    impacted = {
        item.test.name: item
        for item in [*response.directly_impacted_tests, *response.indirectly_impacted_tests]
    }
    assert set(impacted) == {"test_charge_credit_card_declined"}
    kinds = {evidence.kind for evidence in impacted["test_charge_credit_card_declined"].evidence}
    assert {"symbol", "semantic"} <= kinds
    # A second run embeds nothing new: points are keyed by test content.
    assert (
        semantic.sync(
            str(tmp_path.resolve()), tmp_path, agent.test_discovery.discover(str(tmp_path))
        )
        == 0
    )


def test_service_wires_stores_from_settings(tmp_path: Path) -> None:
    reset_provider_cache()
    _git_repo(tmp_path).close()
    settings = Settings(graph_store="memory", vector_store="memory", embedding_provider="hash")
    service = ImpactService(settings)

    from app.models import GraphRebuildRequest, RepositoryScanRequest

    rebuilt = service.rebuild_graph(GraphRebuildRequest(repository_path=str(tmp_path)))
    scanned = service.scan_repository(RepositoryScanRequest(repository_path=str(tmp_path)))

    assert rebuilt["persisted"] is True
    assert rebuilt["import_edges"] == 1
    assert scanned["vectors_indexed"] == 1
    reset_provider_cache()
