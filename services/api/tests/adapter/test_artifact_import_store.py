"""Importação de artefatos: contrato do store (fake e SQLite) e ressincronização."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from app.adapters.secondary.persistence.sqlalchemy_artifact_import_store import (
    SQLAlchemyArtifactImportStore,
)
from app.infrastructure.encryption import get_encryptor
from app.infrastructure.orm_models import (
    Base,
    GitProvider,
    Repository,
    Sandbox,
    SandboxSyncQueue,
)
from app.infrastructure.orm_models_workspaces import Workspace, WorkspaceRepository
from app.ports.artifact_imports import (
    ArtifactImportStore,
    ImportConfig,
    ImportRecord,
    ImportRule,
    ImportTarget,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from tests.fakes_artifact_imports import InMemoryArtifactImportStore

URL = "https://dev.azure.com/linxpostos/p/_git/Proteus"
CONFIG = ImportConfig(rules=(ImportRule("ARTEFATOS/TSS", "ABRASF/TSS", "update_only"),))


@pytest_asyncio.fixture
async def factory() -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def seed_sql(
    factory: async_sessionmaker[AsyncSession], *, config: ImportConfig | None = CONFIG
) -> tuple[uuid.UUID, uuid.UUID]:
    """Workspace com o repo ``proteus`` (com PAT) e um repo fora dele."""
    async with factory() as session:
        sandbox = Sandbox(id=uuid.uuid4(), name="sb", host="sb", session_port=8080)
        provider = GitProvider(
            id=uuid.uuid4(),
            name="p",
            provider_type="azure_devops",
            base_url="",
            org_or_project="",
            token_encrypted=get_encryptor().encrypt("pat-secreto"),
        )
        repo = Repository(
            id=uuid.uuid4(),
            slug="proteus",
            name="PROTEUS",
            clone_url=URL,
            default_branch="main",
            provider_id=provider.id,
            sandbox_id=sandbox.id,
            artifact_import=config.to_dict() if config else None,
        )
        outside = Repository(
            id=uuid.uuid4(),
            slug="fora",
            name="Fora",
            clone_url="https://x/y",
            sandbox_id=sandbox.id,
        )
        ws = Workspace(id=uuid.uuid4(), slug="protheus", name="PROTHEUS", sandbox_id=sandbox.id)
        session.add_all([sandbox, provider, repo, outside, ws])
        await session.flush()
        session.add(WorkspaceRepository(workspace_id=ws.id, repository_id=repo.id, alias="proteus"))
        await session.commit()
        return ws.id, repo.id


StoreFactory = Callable[[], Awaitable[tuple[ArtifactImportStore, uuid.UUID, uuid.UUID]]]


@pytest_asyncio.fixture(params=["memory", "sqlalchemy"])
async def make_store(
    request: pytest.FixtureRequest, factory: async_sessionmaker[AsyncSession]
) -> AsyncGenerator[StoreFactory]:
    sessions: list[AsyncSession] = []

    async def build() -> tuple[ArtifactImportStore, uuid.UUID, uuid.UUID]:
        if request.param == "memory":
            store = InMemoryArtifactImportStore()
            ws_id, repo_id = uuid.uuid4(), uuid.uuid4()
            store.link(
                ImportTarget(
                    repo_id,
                    ws_id,
                    "proteus",
                    "PROTEUS",
                    "proteus",
                    URL,
                    "main",
                    "http://sb:8080",
                    CONFIG,
                    "pat-secreto",
                    "azure_devops",
                )
            )
            return store, ws_id, repo_id
        ws_id, repo_id = await seed_sql(factory)
        session = factory()
        sessions.append(session)
        return SQLAlchemyArtifactImportStore(session), ws_id, repo_id

    yield build
    for session in sessions:
        await session.close()


def record(ws_id: uuid.UUID, repo_id: uuid.UUID, minutes: int = 0) -> ImportRecord:
    return ImportRecord(
        id=uuid.uuid4(),
        repository_id=repo_id,
        workspace_id=ws_id,
        user_id=None,
        user_email="alef@totvs.com",
        filename="A.zip",
        size_bytes=10,
        status="previewed",
        created_at=datetime(2026, 11, 25, tzinfo=UTC) + timedelta(minutes=minutes),
    )


# ── contrato ───────────────────────────────────────────────────────


async def test_contrato_alvo_do_workspace(make_store: StoreFactory) -> None:
    store, ws_id, repo_id = await make_store()

    found = await store.target(ws_id, repo_id)
    listed = await store.workspace_targets(ws_id)

    assert found is not None
    assert (found.slug, found.alias, found.branch, found.sandbox_url) == (
        "proteus",
        "proteus",
        "main",
        "http://sb:8080",
    )
    assert found.token == "pat-secreto"
    assert found.config == CONFIG
    assert [t.slug for t in listed] == ["proteus"]
    assert listed[0].token == ""
    assert await store.target(uuid.uuid4(), repo_id) is None
    assert await store.workspace_targets(uuid.uuid4()) == []


async def test_contrato_regras(make_store: StoreFactory) -> None:
    store, ws_id, repo_id = await make_store()
    new = ImportConfig(
        rules=(ImportRule("A", "B"),), ignore=(), branch="espelho", commit_message="m {zip}"
    )

    await store.save_config(repo_id, new)
    await store.commit()
    assert (await store.target(ws_id, repo_id)).config == new  # type: ignore[union-attr]
    await store.save_config(repo_id, None)
    await store.commit()
    assert (await store.target(ws_id, repo_id)).config is None  # type: ignore[union-attr]


async def test_contrato_historico(make_store: StoreFactory) -> None:
    store, ws_id, repo_id = await make_store()
    old, new = record(ws_id, repo_id, 0), record(ws_id, repo_id, 5)
    await store.add(old)
    await store.add(new)
    old.status, old.commit_sha, old.summary = "applied", "def456", {"written": 3}
    await store.update(old)
    await store.commit()

    got = await store.get(old.id)
    history = await store.history(ws_id, 10)

    assert got is not None
    assert (got.status, got.commit_sha, got.summary) == ("applied", "def456", {"written": 3})
    assert [r.id for r in history] == [new.id, old.id]
    assert [r.id for r in await store.history(ws_id, 1)] == [new.id]
    assert await store.history(uuid.uuid4(), 10) == []
    assert await store.get(uuid.uuid4()) is None
    with pytest.raises(LookupError):
        await store.update(record(ws_id, repo_id))


# ── SQLAlchemy ─────────────────────────────────────────────────────


async def test_ressincroniza_todos_os_repos_do_mesmo_remoto(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    await seed_sql(factory)
    async with factory() as session:
        sandbox_id = (await session.scalars(select(Sandbox.id))).one()
        session.add_all(
            [
                Repository(
                    id=uuid.uuid4(),
                    slug="proteus-oc",
                    name="OC",
                    clone_url="https://eduardo@dev.azure.com/linxpostos/p/_git/Proteus.git/",
                    sandbox_id=sandbox_id,
                ),
                Repository(id=uuid.uuid4(), slug="sem-sandbox", name="S", clone_url=URL),
            ]
        )
        await session.commit()

    async with factory() as session:
        count = await SQLAlchemyArtifactImportStore(session).enqueue_resync(URL)
        await session.commit()
        queued = list(await session.scalars(select(SandboxSyncQueue)))

    assert count == 2
    assert sorted(q.payload["slug"] for q in queued) == ["proteus", "proteus-oc"]
    assert {q.operation for q in queued} == {"clone_repo"}
    proteus = next(q for q in queued if q.payload["slug"] == "proteus")
    assert "token" not in proteus.payload  # o watchdog decifra o PAT na hora (git_credentials)
    assert proteus.payload["provider_id"]
