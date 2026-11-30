"""Zendesk no admin de workspace: o secret só entra, nunca sai."""

from __future__ import annotations

from app.infrastructure.encryption import get_encryptor
from app.infrastructure.orm_models_workspaces import Workspace

from tests.adapter.test_workspace_admins import Factory, _client, _seed, factory  # noqa: F401

SECRET = "consumer-secret-xyz"
FULL = {
    "zendesk_apim_host": "https://apimqa.totvs.com.br/api-homologacao/",
    "zendesk_consumer_key": "ck-abc",
    "zendesk_consumer_secret": SECRET,
    "zendesk_tag": "projeto_agente_ia_nfse",
}


async def _stored(factory: Factory, ws_id: object) -> Workspace:  # noqa: F811
    async with factory() as session:
        ws = await session.get(Workspace, ws_id)
        assert ws is not None
        return ws


async def test_admin_do_workspace_configura_e_o_secret_nao_volta(factory: Factory) -> None:  # noqa: F811
    ids = await _seed(factory)
    async with _client(factory, ids, "rodolfo") as h:
        saved = await h.patch(f"/api/admin/workspaces/{ids['proteus']}", json=FULL)
        other = await h.patch(f"/api/admin/workspaces/{ids['outro']}", json=FULL)
        listed = await h.get("/api/admin/workspaces")

    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["zendesk_apim_host"] == "https://apimqa.totvs.com.br/api-homologacao"
    assert body["zendesk_base_path"] is None
    assert body["zendesk_consumer_key"] == "ck-abc"
    assert body["zendesk_tag"] == "projeto_agente_ia_nfse"
    assert body["zendesk_secret_set"] is True
    assert body["zendesk_active"] is True
    assert "zendesk_consumer_secret" not in body
    assert SECRET not in saved.text and SECRET not in listed.text
    assert other.status_code == 403

    ws = await _stored(factory, ids["proteus"])
    assert ws.zendesk_consumer_secret_encrypted not in (None, SECRET)
    assert get_encryptor().decrypt(ws.zendesk_consumer_secret_encrypted or "") == SECRET


async def test_secret_vazio_mantem_e_clear_apaga(factory: Factory) -> None:  # noqa: F811
    ids = await _seed(factory)
    url = f"/api/admin/workspaces/{ids['proteus']}"
    async with _client(factory, ids, "super") as h:
        await h.patch(url, json=FULL)
        kept_empty = await h.patch(url, json={"zendesk_consumer_secret": "  "})
        kept_omitted = await h.patch(url, json={"zendesk_tag": "outra_tag"})
        cleared = await h.patch(url, json={"zendesk_consumer_secret_clear": True})

    assert kept_empty.json()["zendesk_secret_set"] is True
    assert kept_omitted.json()["zendesk_secret_set"] is True
    assert kept_omitted.json()["zendesk_tag"] == "outra_tag"
    assert kept_omitted.json()["zendesk_consumer_key"] == "ck-abc"
    assert cleared.json()["zendesk_secret_set"] is False
    assert cleared.json()["zendesk_active"] is False
    assert (await _stored(factory, ids["proteus"])).zendesk_consumer_secret_encrypted is None


async def test_texto_vazio_apaga_o_campo(factory: Factory) -> None:  # noqa: F811
    ids = await _seed(factory)
    url = f"/api/admin/workspaces/{ids['proteus']}"
    async with _client(factory, ids, "super") as h:
        await h.patch(url, json={**FULL, "zendesk_base_path": "/zendesk-totvs-gestao/v1.0/"})
        cleared = await h.patch(url, json={"zendesk_tag": "", "zendesk_base_path": ""})

    assert cleared.json()["zendesk_tag"] is None
    assert cleared.json()["zendesk_base_path"] is None
    assert cleared.json()["zendesk_active"] is False


async def test_workspace_sem_zendesk_vem_desligado(factory: Factory) -> None:  # noqa: F811
    ids = await _seed(factory)
    async with _client(factory, ids, "super") as h:
        got = (await h.get(f"/api/admin/workspaces/{ids['outro']}")).json()
    assert (got["zendesk_secret_set"], got["zendesk_active"], got["zendesk_tag"]) == (
        False,
        False,
        None,
    )


async def test_campos_invalidos_sao_recusados(factory: Factory) -> None:  # noqa: F811
    ids = await _seed(factory)
    url = f"/api/admin/workspaces/{ids['proteus']}"
    async with _client(factory, ids, "rodolfo") as h:
        bad = [
            await h.patch(url, json={"zendesk_tag": "com espaco"}),
            await h.patch(url, json={"zendesk_apim_host": "http://apim.totvs.com.br/api"}),
            await h.patch(url, json={"zendesk_base_path": "a b"}),
            await h.patch(url, json={"zendesk_consumer_key": "c k"}),
            await h.patch(url, json={"zendesk_consumer_secret": "x" * 1025}),
        ]
    assert [r.status_code for r in bad] == [422] * 5
