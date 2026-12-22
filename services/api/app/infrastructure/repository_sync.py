"""Clone/fetch de repositórios do catálogo no sandbox (fila ``sandbox_sync_queue``).

Usado pelo admin de repositórios e pela importação de artefatos (spec 024).
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.orm_models import Repository, SandboxSyncQueue


async def enqueue_clone(
    session: AsyncSession,
    repo: Repository,
    *,
    priority: int = 5,
) -> None:
    """Enfileira clone_repo no sandbox_sync_queue.

    Guarda só o ``provider_id``: o watchdog decifra o token na hora de chamar o
    sandbox (ver ``app.infrastructure.git_credentials``).
    """
    if not repo.sandbox_id:
        return
    payload: dict = {
        "slug": repo.slug,
        "clone_url": repo.clone_url,
        "default_branch": repo.default_branch,
    }
    if repo.provider_id:
        payload["provider_id"] = str(repo.provider_id)
    session.add(
        SandboxSyncQueue(
            id=uuid.uuid4(),
            sandbox_id=repo.sandbox_id,
            operation="clone_repo",
            payload=payload,
            priority=priority,
        )
    )
