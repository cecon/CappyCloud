# 015 — API de leitura de uso por ticket

## Pedido

O time parceiro de suporte (Copiloto) quer cruzar o uso do CappyCloud com o
Zendesk, por ticket. Vão consumir em Python e talvez em Power BI e planilhas.
Hoje a única saída seria acesso direto ao Postgres, que não queremos abrir.

## Comportamento

- **Token de leitura.** Um admin global cria um token com nome e uma lista
  explícita de workspaces. O token (`cappy_read_…`) aparece só na resposta da
  criação; no banco fica o sha256. Dá para listar (sem o token) e revogar.
  Admin global que não é super admin só libera workspaces que enxerga no
  relatório de uso. Lista vazia não é aceita (não existe token "para tudo").
- **Uso por ticket.** `GET /api/public/usage/tickets` com
  `Authorization: Bearer <token>` devolve uma linha por ticket
  (`conversations.ticket_number`) e workspace, com: número do chamado,
  workspace (id e nome), modelos usados, primeira e última atividade, número de
  conversas, número de perguntas (mensagens do usuário: consulta = pergunta),
  tokens de entrada, saída, leitura e gravação de cache, custo em US$ e em R$.
- **Mesmas regras do relatório de uso** (Admin → Relatórios): período em dias
  de `America/Sao_Paulo`, máximo de 366 dias, padrão últimos 30; custo = soma de
  `messages.cost_usd` gravado pelo runtime (sem estimativa local); R$ pela PTAX
  do último dia útil até o fim do período.
- Só entram conversas com ticket preenchido e mensagens dentro do período.
- JSON paginado (`page`, `page_size` até 1000, `total`, `has_next`). CSV traz
  todas as linhas do filtro, UTF-8 com BOM e `;`, como o CSV do relatório.
- Cada chamada válida atualiza `last_used_at` do token.

## Erros

| Situação                                    | Status |
|---------------------------------------------|--------|
| Sem token, token errado ou revogado         | 401    |
| `workspace_id` fora da lista do token       | 403    |
| Período invertido ou acima de 366 dias      | 422    |
| `page_size` fora de 1..1000, `page` < 1     | 422    |

## Fora do escopo

- Tela de tokens no Admin (fica para um PR de UI revisado no Docker local).
- Limite de requisições por token.
- Expiração automática de token.
- Detalhe por conversa ou por mensagem.

## Validação

- `tests/unit/use_cases/test_ticket_usage.py`: agregação, escopo, período, paginação.
- `tests/unit/use_cases/test_api_read_tokens.py`: criação, hash, revogação, autenticação.
- `tests/adapter/test_usage_api_repo_contract.py`: fakes e SQLAlchemy com as mesmas asserções.
- `tests/integration/test_api_public_usage.py`: 401/403/422, paginação, CSV com BOM, rotas de admin.
- Guia do consumidor: `docs/how-to/usage-api.md`.
