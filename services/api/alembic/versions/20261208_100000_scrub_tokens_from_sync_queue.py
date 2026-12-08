"""scrub git tokens from sandbox_sync_queue

A fila guardava o PAT do provedor em claro no ``payload`` de ``clone_repo`` e
``update_git_auth``. Agora guarda só o ``provider_id`` e o watchdog decifra o
token na hora. Esta migração tira o token dos itens já enviados ao sandbox;
itens ainda pendentes continuam com ele para não falharem.

Revision ID: 8f3a1c6d2b70
Revises: 5d2b7c41e9a0
Create Date: 2026-12-08 10:00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "8f3a1c6d2b70"
down_revision: str | Sequence[str] | None = "5d2b7c41e9a0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE sandbox_sync_queue
           SET payload = payload - 'token'
         WHERE payload ->> 'token' IS NOT NULL
           AND (status = 'done' OR (status = 'error' AND retries >= 3))
        """
    )


def downgrade() -> None:
    # O token removido não volta: não há o que desfazer.
    pass
