"""Importação de artefatos: rotas (SQLite + sandbox fake) e cliente HTTP do sandbox."""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import AsyncGenerator

import httpx
import pytest
import pytest_asyncio
from app.adapters.primary.http import admin_artifact_imports as router_module
from app.adapters.primary.http.deps import get_db_session
from app.adapters.primary.http.deps_auth import require_workspace_manager
from app.adapters.secondary.sandbox_artifact_import_client import SandboxArtifactImportClient
from app.application.use_cases.admin_scope import AdminScope
from app.domain.entities import User, UserRole
from app.infrastructure.orm_models import (
    Base,
)
from app.ports.artifact_imports import (
    ImportTarget,
    SandboxImportError,
)
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from tests.adapter.test_artifact_import_store import CONFIG, URL, seed_sql
from tests.fakes_artifact_imports import FakeArtifactImportSandbox


@pytest_asyncio.fixture
async def factory() -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


# ── rotas ──────────────────────────────────────────────────────────


def scope(*, super_admin: bool, ws_id: uuid.UUID) -> AdminScope:
    user = User(
        id=uuid.uuid4(),
        email="alef@totvs.com" if not super_admin else "edu@x.com",
        hashed_password="x",
        role=UserRole.ADMIN if super_admin else UserRole.USER,
        is_super_admin=super_admin,
    )
    return AdminScope(user=user, workspace_ids=None if super_admin else frozenset({ws_id}))


def build_app(
    factory: async_sessionmaker[AsyncSession],
    current: AdminScope,
    sandbox: FakeArtifactImportSandbox,
) -> FastAPI:
    async def session_dep() -> AsyncGenerator[AsyncSession]:
        async with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(router_module.router, prefix="/api")
    app.dependency_overrides[get_db_session] = session_dep
    app.dependency_overrides[require_workspace_manager] = lambda: current
    app.dependency_overrides[router_module.get_artifact_import_sandbox] = lambda: sandbox
    app.dependency_overrides[router_module.get_artifact_import_max_bytes] = lambda: 100
    return app


async def test_rotas_fluxo_completo(factory: async_sessionmaker[AsyncSession]) -> None:
    ws_id, repo_id = await seed_sql(factory)
    sandbox = FakeArtifactImportSandbox()
    admin = build_app(factory, scope(super_admin=False, ws_id=ws_id), sandbox)
    base = f"/api/admin/workspaces/{ws_id}/artifact-imports"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=admin), base_url="http://t"
    ) as h:
        panel = await h.get(base)
        denied = await h.put(f"{base}/repositories/{repo_id}/config", json={"rules": []})
        big = await h.post(f"{base}/repositories/{repo_id}", files={"file": ("A.zip", b"x" * 101)})
        uploaded = await h.post(f"{base}/repositories/{repo_id}", files={"file": ("A.zip", b"PK")})
        import_id = uploaded.json()["import"]["id"]
        applied = await h.post(f"{base}/{import_id}/apply")
        again = await h.delete(f"{base}/{import_id}")
        history = await h.get(base)

    assert panel.status_code == 200
    body = panel.json()
    assert body["can_configure"] is False
    assert body["repositories"][0]["config"]["rules"][0]["mode"] == "update_only"
    assert "pat-secreto" not in panel.text
    assert denied.status_code == 403
    assert big.status_code == 413
    assert uploaded.status_code == 200
    assert uploaded.json()["added"]["files"] == ["NFSE/novo.prw"]
    assert applied.status_code == 200
    assert applied.json()["import"]["commit_sha"] == "def456"
    assert "pat-secreto" not in applied.text
    assert again.status_code == 409
    assert [i["status"] for i in history.json()["imports"]] == ["applied"]
    assert sandbox.applied[0]["author"] == "alef <alef@totvs.com>"


async def test_rotas_super_admin_configura_e_descarta(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    ws_id, repo_id = await seed_sql(factory, config=None)
    sandbox = FakeArtifactImportSandbox()
    app = build_app(factory, scope(super_admin=True, ws_id=ws_id), sandbox)
    base = f"/api/admin/workspaces/{ws_id}/artifact-imports"
    rules = {
        "rules": [{"source": "ARTEFATOS/PROTHEUS", "target": "NFSE/PROTHEUS"}],
        "ignore": ["$tf"],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as h:
        no_rules = await h.post(f"{base}/repositories/{repo_id}", files={"file": ("A.zip", b"PK")})
        invalid = await h.put(
            f"{base}/repositories/{repo_id}/config",
            json={"rules": [{"source": "../x", "target": "y"}]},
        )
        saved = await h.put(f"{base}/repositories/{repo_id}/config", json=rules)
        outside = await h.put(f"{base}/repositories/{uuid.uuid4()}/config", json=rules)
        uploaded = await h.post(f"{base}/repositories/{repo_id}", files={"file": ("A.zip", b"PK")})
        discarded = await h.delete(f"{base}/{uploaded.json()['import']['id']}")
        cleared = await h.put(f"{base}/repositories/{repo_id}/config", json=None)
        panel = await h.get(base)

    assert no_rules.status_code == 409
    assert invalid.status_code == 422
    assert saved.json()["config"]["rules"] == [
        {"source": "ARTEFATOS/PROTHEUS", "target": "NFSE/PROTHEUS", "mode": "upsert"}
    ]
    assert outside.status_code == 404
    assert discarded.json()["import"]["status"] == "discarded"
    assert sandbox.discarded == [uuid.UUID(uploaded.json()["import"]["id"])]
    assert cleared.json() == {"config": None}
    assert panel.json()["can_configure"] is True
    assert panel.json()["repositories"][0]["config"] is None


# ── cliente HTTP do sandbox ────────────────────────────────────────


def target() -> ImportTarget:
    return ImportTarget(
        uuid.uuid4(),
        uuid.uuid4(),
        "proteus",
        "P",
        "proteus",
        URL,
        "main",
        "http://sb:8080",
        CONFIG,
        "pat",
        "azure_devops",
    )


async def test_cliente_envia_zip_e_configuracao() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/apply"):
            return httpx.Response(200, json={"commit_sha": "abc", "warning": None})
        if request.method == "DELETE":
            return httpx.Response(200, json={"discarded": True})
        return httpx.Response(
            200,
            json={
                "status": "previewed",
                "base_commit": "b1",
                "summary": {"written": 1},
                "added": {"total": 1, "files": ["a"]},
                "modified": {"total": 0, "files": []},
            },
        )

    client = SandboxArtifactImportClient(transport=httpx.MockTransport(handler))
    import_id = uuid.uuid4()
    from io import BytesIO

    preview = await client.preview(target(), import_id, BytesIO(b"PKzip"), 5)
    applied = await client.apply(
        target(), import_id, message="m", author_name="alef", author_email="a@b"
    )
    await client.discard(target(), import_id)

    assert str(seen[0].url) == f"http://sb:8080/repos/proteus/artifact-imports/{import_id}"
    header = json.loads(base64.b64decode(seen[0].headers["x-artifact-import"]))
    assert header["rules"] == [
        {"source": "ARTEFATOS/TSS", "target": "ABRASF/TSS", "mode": "update_only"}
    ]
    assert (header["branch"], header["token"], header["clone_url"]) == ("main", "pat", URL)
    assert seen[0].content == b"PKzip"
    assert preview.base_commit == "b1" and preview.added["files"] == ["a"]
    assert json.loads(seen[1].content)["author_email"] == "a@b"
    assert applied.commit_sha == "abc"
    assert seen[2].method == "DELETE"


async def test_cliente_traduz_erros() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"error": "o branch main mudou"})

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("recusado")

    with pytest.raises(SandboxImportError, match="mudou") as info:
        await SandboxArtifactImportClient(httpx.MockTransport(refuse)).discard(
            target(), uuid.uuid4()
        )
    assert info.value.status == 409
    with pytest.raises(SandboxImportError) as down:
        await SandboxArtifactImportClient(httpx.MockTransport(broken)).discard(
            target(), uuid.uuid4()
        )
    assert down.value.status == 502
