"""Importação de zip de artefatos: regras, prévia, envio e descarte (fakes)."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime

import pytest
from app.application.use_cases.admin_scope import AdminScope, AdminScopeDeniedError
from app.application.use_cases.artifact_imports import (
    ApplyImport,
    ArtifactImportError,
    DiscardImport,
    GetImportPanel,
    PreviewImport,
    SaveImportConfig,
    commit_message,
    parse_config,
)
from app.domain.entities import User, UserRole
from app.domain.value_objects import validate_import_path
from app.ports.artifact_imports import (
    DEFAULT_COMMIT_MESSAGE,
    ImportConfig,
    ImportRule,
    ImportTarget,
    SandboxImportError,
)

from tests.fakes_artifact_imports import FakeArtifactImportSandbox, InMemoryArtifactImportStore

WS = uuid.uuid4()
OTHER_WS = uuid.uuid4()
REPO = uuid.uuid4()
MB = 1024 * 1024
CONFIG = ImportConfig(
    rules=(ImportRule("ARTEFATOS/PROTHEUS", "NFSE/PROTHEUS", "upsert"),),
    commit_message="Atualiza artefatos Protheus e TSS a partir do {zip} ({date})",
)


def user(*, admin: bool = False, super_admin: bool = False) -> User:
    return User(
        id=uuid.uuid4(),
        email="alef@totvs.com",
        hashed_password="x",
        role=UserRole.ADMIN if admin else UserRole.USER,
        is_super_admin=super_admin,
    )


SUPER = AdminScope(user=user(admin=True, super_admin=True), workspace_ids=None)
WS_ADMIN = AdminScope(user=user(), workspace_ids=frozenset({WS}))


def target(
    config: ImportConfig | None = CONFIG, sandbox: str | None = "http://sb:8080"
) -> ImportTarget:
    return ImportTarget(
        repository_id=REPO,
        workspace_id=WS,
        slug="proteus",
        name="PROTEUS",
        alias="proteus",
        clone_url="https://dev.azure.com/linxpostos/p/_git/Proteus",
        default_branch="main",
        sandbox_url=sandbox,
        config=config,
        token="pat-secreto",
        provider_type="azure_devops",
    )


@pytest.fixture
def store() -> InMemoryArtifactImportStore:
    s = InMemoryArtifactImportStore()
    s.link(target())
    return s


@pytest.fixture
def sandbox() -> FakeArtifactImportSandbox:
    return FakeArtifactImportSandbox()


async def preview(
    store, sandbox, *, scope=WS_ADMIN, name="ARTEFATOS_25_11.zip", data=b"PK", max_bytes=MB
):  # type: ignore[no-untyped-def]
    return await PreviewImport(store, sandbox).execute(
        scope, WS, REPO, filename=name, size=len(data), upload=io.BytesIO(data), max_bytes=max_bytes
    )


# ── regras ─────────────────────────────────────────────────────────


def test_parse_config_normaliza_e_usa_padroes() -> None:
    config = parse_config(
        {"rules": [{"source": "ARTEFATOS\\TSS\\", "target": "./ABRASF/TSS", "mode": "update_only"}]}
    )

    assert config.rules == (ImportRule("ARTEFATOS/TSS", "ABRASF/TSS", "update_only"),)
    assert config.ignore == ("$tf",)
    assert config.branch == ""
    assert config.commit_message == DEFAULT_COMMIT_MESSAGE


def test_parse_config_ignorados_vazios_e_repetidos() -> None:
    rule = {"source": "a", "target": "b"}
    assert parse_config({"rules": [rule], "ignore": []}).ignore == ()
    assert parse_config({"rules": [rule], "ignore": [" $tf ", "$tf", ""]}).ignore == ("$tf",)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"rules": []}, "pelo menos uma regra"),
        ({"rules": [{"source": "a", "target": "b", "mode": "apagar"}]}, "modo desconhecido"),
        ({"rules": [{"source": "../a", "target": "b"}]}, "Regra 1"),
        ({"rules": [{"source": "a", "target": "b"}, {"source": "a", "target": "/b"}]}, "Regra 2"),
        ({"rules": [{"source": "a", "target": ".git/x"}]}, ".git"),
        ({"rules": [{"source": "a", "target": "b"}], "ignore": ["a/b"]}, "sem barra"),
        ({"rules": [{"source": "a", "target": "b"}], "branch": "--force"}, "Branch inválida"),
        ({"rules": [{"source": "a", "target": "b"}] * 21}, "No máximo 20"),
    ],
)
def test_parse_config_recusa(raw: dict, message: str) -> None:
    with pytest.raises(ArtifactImportError, match=message) as info:
        parse_config(raw)
    assert info.value.status_code == 422


def test_parse_config_aceita_exatamente_20_regras() -> None:
    assert len(parse_config({"rules": [{"source": "a", "target": "b"}] * 20}).rules) == 20


@pytest.mark.parametrize("value", ["", "  ", "/abs", "C:/x", "a/../b", "..", ".", "a\0b", ".GIT"])
def test_validate_import_path_recusa(value: str) -> None:
    with pytest.raises(ValueError):
        validate_import_path(value)


def test_commit_message_com_data_de_brasilia() -> None:
    when = datetime(2026, 11, 26, 1, 30, tzinfo=UTC)  # 25/11 22:30 em Brasília
    assert commit_message(CONFIG.commit_message, "A.zip", when) == (
        "Atualiza artefatos Protheus e TSS a partir do A.zip (25/11/2026)"
    )
    assert commit_message("{zip} {zip} {x}", "B.zip", when) == "B.zip B.zip {x}"


def test_config_round_trip() -> None:
    assert ImportConfig.from_dict(CONFIG.to_dict()) == CONFIG
    assert ImportConfig.from_dict(None) is None
    assert ImportConfig.from_dict({"rules": []}) is None
    assert target(ImportConfig(rules=CONFIG.rules, branch="espelho")).branch == "espelho"
    assert target().branch == "main"


async def test_so_super_admin_salva_regras(store: InMemoryArtifactImportStore) -> None:
    raw = {"rules": [{"source": "X", "target": "Y"}]}
    with pytest.raises(AdminScopeDeniedError):
        await SaveImportConfig(store).execute(WS_ADMIN, WS, REPO, raw)
    global_admin = AdminScope(user=user(admin=True), workspace_ids=None)
    with pytest.raises(AdminScopeDeniedError):
        await SaveImportConfig(store).execute(global_admin, WS, REPO, raw)

    saved = await SaveImportConfig(store).execute(SUPER, WS, REPO, raw)

    assert saved is not None and saved.rules == (ImportRule("X", "Y", "upsert"),)
    assert (await store.target(WS, REPO)).config == saved  # type: ignore[union-attr]
    assert await SaveImportConfig(store).execute(SUPER, WS, REPO, None) is None
    assert (await store.target(WS, REPO)).config is None  # type: ignore[union-attr]


async def test_salvar_regras_de_repo_fora_do_workspace(store: InMemoryArtifactImportStore) -> None:
    with pytest.raises(ArtifactImportError) as info:
        await SaveImportConfig(store).execute(SUPER, OTHER_WS, REPO, {"rules": []})
    assert info.value.status_code == 404


async def test_painel_nao_expoe_token(store: InMemoryArtifactImportStore) -> None:
    panel = await GetImportPanel(store).execute(WS_ADMIN, WS)

    assert [t.slug for t in panel.targets] == ["proteus"]
    assert panel.targets[0].token == ""
    with pytest.raises(AdminScopeDeniedError):
        await GetImportPanel(store).execute(WS_ADMIN, OTHER_WS)


# ── prévia ─────────────────────────────────────────────────────────


async def test_previa_registra_e_devolve_diff(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    record, diff = await preview(store, sandbox, name="C:\\Users\\alef\\ARTEFATOS_25_11.zip")

    assert record.status == "previewed"
    assert record.filename == "ARTEFATOS_25_11.zip"
    assert record.user_email == "alef@totvs.com"
    assert record.size_bytes == 2
    assert record.base_commit == "abc123"
    assert record.summary == {"written": 2, "unchanged": 5, "ignored": 1, "added": 1, "modified": 1}
    assert record.finished_at is None
    assert diff["added"]["files"] == ["NFSE/novo.prw"]
    assert sandbox.previews == [("proteus", record.id, b"PK")]
    assert store.records[record.id].status == "previewed"


async def test_previa_sem_mudanca_ja_termina(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    sandbox.result = type(sandbox.result)(
        status="no_changes", base_commit="abc", added={"total": 0}, modified={"total": 0}
    )

    record, _ = await preview(store, sandbox)

    assert record.status == "no_changes"
    assert record.finished_at is not None


@pytest.mark.parametrize(
    ("kwargs", "status"),
    [
        ({"name": "artefatos.rar"}, 400),
        ({"data": b""}, 400),
        ({"data": b"x" * (MB + 1)}, 413),
    ],
)
async def test_previa_recusa_arquivo(store, sandbox, kwargs, status) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ArtifactImportError) as info:
        await preview(store, sandbox, **kwargs)
    assert info.value.status_code == status
    assert store.records == {}
    assert sandbox.previews == []


async def test_previa_no_limite_exato(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    record, _ = await preview(store, sandbox, data=b"x" * MB)
    assert record.size_bytes == MB


async def test_previa_exige_regras_e_sandbox(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    store.link(target(config=None))
    with pytest.raises(ArtifactImportError, match="regras") as info:
        await preview(store, sandbox)
    assert info.value.status_code == 409
    store.link(target(sandbox=None))
    with pytest.raises(ArtifactImportError, match="sandbox"):
        await preview(store, sandbox)


async def test_previa_de_outro_workspace_e_negada(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AdminScopeDeniedError):
        await PreviewImport(store, sandbox).execute(
            WS_ADMIN,
            OTHER_WS,
            REPO,
            filename="a.zip",
            size=1,
            upload=io.BytesIO(b"x"),
            max_bytes=MB,
        )


@pytest.mark.parametrize(
    ("sandbox_status", "http"), [(422, 422), (409, 409), (500, 502), (502, 502)]
)
async def test_falha_do_sandbox_na_previa(store, sandbox, sandbox_status, http) -> None:  # type: ignore[no-untyped-def]
    sandbox.fail_preview = SandboxImportError(sandbox_status, "entrada do zip com '..'")

    with pytest.raises(ArtifactImportError) as info:
        await preview(store, sandbox)

    assert info.value.status_code == http
    (record,) = store.records.values()
    assert record.status == "failed"
    assert record.error == "entrada do zip com '..'"
    assert record.finished_at is not None


# ── envio e descarte ───────────────────────────────────────────────


async def test_envio_commita_com_autor_e_ressincroniza(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    record, _ = await preview(store, sandbox)

    applied, warning = await ApplyImport(store, sandbox).execute(WS_ADMIN, WS, record.id)

    assert applied.status == "applied"
    assert applied.commit_sha == "def456"
    assert warning is None
    (call,) = sandbox.applied
    assert call["author"] == "alef <alef@totvs.com>"
    assert call["token"] == "pat-secreto"
    assert call["message"].startswith(
        "Atualiza artefatos Protheus e TSS a partir do ARTEFATOS_25_11.zip ("
    )
    assert applied.summary and applied.summary["commit_message"] == call["message"]
    assert store.resynced == ["https://dev.azure.com/linxpostos/p/_git/Proteus"]
    assert store.records[record.id].status == "applied"


async def test_envio_so_de_previa_pendente(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    record, _ = await preview(store, sandbox)
    await ApplyImport(store, sandbox).execute(WS_ADMIN, WS, record.id)

    with pytest.raises(ArtifactImportError) as info:
        await ApplyImport(store, sandbox).execute(WS_ADMIN, WS, record.id)
    assert info.value.status_code == 409
    with pytest.raises(ArtifactImportError) as missing:
        await ApplyImport(store, sandbox).execute(WS_ADMIN, WS, uuid.uuid4())
    assert missing.value.status_code == 404


async def test_envio_de_importacao_de_outro_workspace(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    record, _ = await preview(store, sandbox)
    other = AdminScope(user=user(), workspace_ids=frozenset({OTHER_WS}))

    with pytest.raises(AdminScopeDeniedError):
        await ApplyImport(store, sandbox).execute(other, WS, record.id)
    with pytest.raises(ArtifactImportError) as info:
        await ApplyImport(store, sandbox).execute(SUPER, OTHER_WS, record.id)
    assert info.value.status_code == 404


async def test_push_recusado_marca_falha(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    record, _ = await preview(store, sandbox)
    sandbox.fail_apply = SandboxImportError(409, "o branch main mudou depois da prévia")

    with pytest.raises(ArtifactImportError) as info:
        await ApplyImport(store, sandbox).execute(WS_ADMIN, WS, record.id)

    assert info.value.status_code == 409
    assert store.records[record.id].status == "failed"
    assert store.records[record.id].error == "o branch main mudou depois da prévia"
    assert store.resynced == []


async def test_descartar(store, sandbox) -> None:  # type: ignore[no-untyped-def]
    record, _ = await preview(store, sandbox)
    sandbox.fail_discard = SandboxImportError(502, "fora do ar")

    discarded = await DiscardImport(store, sandbox).execute(WS_ADMIN, WS, record.id)

    assert discarded.status == "discarded"
    assert store.records[record.id].status == "discarded"
    with pytest.raises(ArtifactImportError) as info:
        await DiscardImport(store, sandbox).execute(WS_ADMIN, WS, record.id)
    assert info.value.status_code == 409
