"""add provider workspaces

Provedor de IA pode ficar restrito a alguns workspaces: ``workspace_ids`` guarda
os ids liberados. Lista vazia mantém o comportamento anterior (todos os
workspaces). Usado para que as chaves de um cliente (ex.: Azure e proxy do
Protheus) não sejam gastas por conversas de outros projetos.

Revision ID: 5d2b7c41e9a0
Revises: 791a04f94673
Create Date: 2026-12-04 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5d2b7c41e9a0"
down_revision: str | Sequence[str] | None = "791a04f94673"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_providers",
        sa.Column(
            "workspace_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("ai_providers", "workspace_ids")
