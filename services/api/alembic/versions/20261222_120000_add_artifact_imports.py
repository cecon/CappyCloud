"""add artifact imports

Importação de zip de artefatos para um repositório espelho (spec 024):
``repositories.artifact_import`` guarda as regras (pasta do zip → pasta do repo)
e ``artifact_imports`` registra cada envio (quem, zip, contagens, commit).

Revision ID: a17c0de1f2b3
Revises: d563cc2d7017
Create Date: 2026-12-22 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a17c0de1f2b3"
down_revision: str | Sequence[str] | None = "d563cc2d7017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "repositories",
        sa.Column("artifact_import", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_table(
        "artifact_imports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "repository_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("repositories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("user_email", sa.String(320), nullable=False, server_default=""),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("base_commit", sa.String(64), nullable=True),
        sa.Column("commit_sha", sa.String(64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_artifact_imports_repository_id", "artifact_imports", ["repository_id"])
    op.create_index("ix_artifact_imports_workspace_id", "artifact_imports", ["workspace_id"])
    op.create_index("ix_artifact_imports_status", "artifact_imports", ["status"])


def downgrade() -> None:
    op.drop_index("ix_artifact_imports_status", table_name="artifact_imports")
    op.drop_index("ix_artifact_imports_workspace_id", table_name="artifact_imports")
    op.drop_index("ix_artifact_imports_repository_id", table_name="artifact_imports")
    op.drop_table("artifact_imports")
    op.drop_column("repositories", "artifact_import")
