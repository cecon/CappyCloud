"""Anexos gravados na pasta da sessão para o agente ler o arquivo inteiro.

Arquivo grande (um TXT do SPED com 14 mil linhas) não cabe no prompt: a API
manda só o começo e os trechos que batem com a pergunta. Sem o resto, o agente
respondia "faltam dados" mesmo com o registro certo dentro do arquivo. Por isso
os anexos que não são imagem chegam do pipeline marcados com
``save_to_session`` e vão para ``<sessão>/anexos/<nome>``, onde o agente procura
com Grep e lê com Read como qualquer arquivo da sessão.
"""

from __future__ import annotations

import base64
import logging
import re

import httpx

log = logging.getLogger(__name__)

SAVE_TO_SESSION = "save_to_session"
_UNSAFE_NAME = re.compile(r"[^\w.\- ()]+", re.UNICODE)


def split_session_files(attachments: list[dict] | None) -> tuple[list[dict] | None, list[dict]]:
    """Separa (anexos que vão para o modelo, arquivos que vão para a sessão)."""
    model: list[dict] = []
    files: list[dict] = []
    for att in attachments or []:
        (files if att.get(SAVE_TO_SESSION) else model).append(att)
    return (model or None), files


def safe_filename(name: str) -> str:
    """Só o nome do arquivo, sem pasta e sem caracteres estranhos."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip().lstrip(".")
    cleaned = _UNSAFE_NAME.sub("_", base).strip()
    return cleaned or "anexo"


async def save_session_files(session_url: str, session_root: str, files: list[dict]) -> list[str]:
    """Grava os arquivos em ``<sessão>/anexos/``; devolve os caminhos gravados.

    Falha num arquivo não interrompe o turno: o agente continua com os trechos
    que já vieram no prompt.
    """
    if not files or not session_url or not session_root:
        return []
    saved: list[str] = []
    async with httpx.AsyncClient(timeout=120) as client:
        for att in files:
            name = safe_filename(str(att.get("original_filename") or "anexo"))
            try:
                resp = await client.post(
                    f"{session_url.rstrip('/')}/worktree/write-attachment",
                    json={
                        "worktree_path": session_root,
                        "filename": name,
                        "content_base64": base64.b64encode(att.get("data") or b"").decode(),
                    },
                )
                resp.raise_for_status()
                saved.append(str(resp.json()["path"]))
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                log.warning("[SessionFiles] falha ao gravar anexo %s: %s", name, exc)
    return saved


def session_files_section(paths: list[str]) -> str:
    """Bloco do prompt que diz ao agente onde está cada arquivo inteiro."""
    if not paths:
        return ""
    listed = "\n".join(f"- `{path}`" for path in paths)
    return (
        "## Anexos inteiros no disco\n\n"
        f"{listed}\n\n"
        "O prompt traz só parte dos arquivos grandes. Antes de dizer que falta um "
        "dado do anexo, procure nele com Grep (ex.: o registro, campo ou erro "
        "citado) e leia o trecho com Read.\n\n---\n\n"
    )
