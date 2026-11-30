"""add workspace zendesk config

Integração com o Zendesk pelo gateway WSO2 (APIM): ao abrir conversa com o
número do chamado, o Cappy adiciona uma tag ao chamado. Ativa com host, consumer
key, consumer secret e tag; o base path vazio usa o padrão. O consumer secret
fica criptografado (Fernet).

Revision ID: 791a04f94673
Revises: 3c7e2a9d5b41
Create Date: 2026-11-27 11:15:31.531071

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "791a04f94673"
down_revision: str | Sequence[str] | None = "3c7e2a9d5b41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    ("zendesk_apim_host", sa.String(512)),
    ("zendesk_base_path", sa.String(256)),
    ("zendesk_consumer_key", sa.String(256)),
    ("zendesk_consumer_secret_encrypted", sa.Text()),
    ("zendesk_tag", sa.String(80)),
)


def upgrade() -> None:
    for name, type_ in _COLUMNS:
        op.add_column("workspaces", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _type in reversed(_COLUMNS):
        op.drop_column("workspaces", name)
