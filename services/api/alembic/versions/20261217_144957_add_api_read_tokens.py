"""add api read tokens

Tokens de leitura da API pública de uso por ticket (``/api/public/usage``),
para o time parceiro cruzar com o Zendesk sem acesso direto ao Postgres. Só o
sha256 do token é guardado; ``workspace_ids`` é a lista explícita de workspaces
que o token pode ler.

Revision ID: d563cc2d7017
Revises: 8f3a1c6d2b70
Create Date: 2026-12-17 14:49:57.519929

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d563cc2d7017"
down_revision: str | Sequence[str] | None = "8f3a1c6d2b70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "api_read_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column(
            "workspace_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_api_read_tokens_token_hash"),
    )


def downgrade() -> None:
    op.drop_table("api_read_tokens")
