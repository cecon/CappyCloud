# 015 — Plano técnico

## Banco

Migração `services/api/alembic/versions/20261217_144957_add_api_read_tokens.py`
(revisão `d563cc2d7017`, depois de `8f3a1c6d2b70`) cria `api_read_tokens`:

| Coluna          | Tipo                    | Nota                                   |
|-----------------|-------------------------|----------------------------------------|
| `id`            | UUID PK                 |                                        |
| `name`          | varchar(128)            |                                        |
| `token_hash`    | varchar(64), UNIQUE     | sha256 hex do token                    |
| `workspace_ids` | JSONB, default `[]`     | ids em texto, como `ai_providers`      |
| `created_by`    | UUID FK users, SET NULL |                                        |
| `created_at`    | timestamptz             |                                        |
| `last_used_at`  | timestamptz nulo        |                                        |
| `revoked_at`    | timestamptz nulo        | revogar não apaga (fica o histórico)   |

ORM em `app/infrastructure/orm_models_api_tokens.py`.

## Hexagonal

- Ports: `app/ports/api_read_tokens.py` (`ApiReadTokenRepository`) e
  `app/ports/ticket_usage.py` (`TicketUsageRepository`).
- Adapters: `sqlalchemy_api_read_token_repo.py` e
  `sqlalchemy_ticket_usage_repo.py`. O SQL soma por workspace, ticket, conversa e
  `model_used`; isso reduz as linhas sem perder os modelos nem a contagem de
  conversas.
- Use cases:
  - `api_read_tokens.py`: `CreateApiReadToken` (valida nome e workspaces com
    `visible_workspaces` do relatório), `ListApiReadTokens`,
    `RevokeApiReadToken`, `AuthenticateApiReadToken` (sha256, revogado = 401,
    `touch`).
  - `ticket_usage.py`: `aggregate_ticket_usage` (função pura) e
    `GetTicketUsage` (escopo do token, `resolve_period`/`period_bounds` e PTAX
    do relatório de uso, paginação).
- HTTP:
  - `admin_api_tokens.py`: `GET/POST /api/admin/api-tokens`,
    `POST /api/admin/api-tokens/{id}/revoke`, só ADMIN global.
  - `public_usage.py` + `_public_usage_format.py`:
    `GET /api/public/usage/tickets`, JSON ou CSV em `StreamingResponse`.
- Fakes em `tests/fakes_usage_api.py`, reexportados no `tests/conftest.py`.

## Constituição

- Lógica no use case; routers só parseiam e traduzem erros.
- Custo real (`messages.cost_usd`) e R$ pela PTAX existente; nada estimado.
- Token guardado só como hash; escopo explícito por workspace.
- Arquivos abaixo de 300 linhas; ruff, mypy e cobertura ≥ 80%.

## Deploy

Só a migração nova e rotas novas; nenhuma rota existente muda. Depois do deploy,
um admin global cria o token do parceiro pela API de admin.
