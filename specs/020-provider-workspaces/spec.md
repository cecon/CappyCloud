# 020 — Provider de IA restrito a workspaces

## Pedido

Alef (admin do PROTHEUS-azure), 2026-12-04: as chaves do Azure Foundry
(`copiloto-nfse-azure`) e do proxy Lynn (`copiloto-nfse-proxy-lynn`) são do
projeto dele, mas conversas de outros projetos (emsys, autosystem, seller,
smartpos) usaram esses modelos. O acesso por usuário (`user_ai_model_access`)
não resolve sozinho: em 29/10 os modelos foram liberados em massa, e quem está
num workspace do Protheus e em outro projeto continuaria gastando a chave nos
dois. Ele também vai criar outros copilotos, então a regra não pode ser fixa no
Protheus.

## Comportamento

- Cada provider tem uma lista de workspaces que podem usá-lo
  (`ai_providers.workspace_ids`). Lista vazia = todos (comportamento anterior).
- Para usar um modelo, valem as duas regras: o usuário precisa ter o modelo
  liberado (admin global dispensa) **e** a conversa tem que estar num workspace
  da lista do provider.
- Conversa sem workspace (por repositório) só usa providers sem lista.
- A regra vale nos três pontos em que o modelo é resolvido: criação da
  conversa, envio de mensagem e conferência do modelo informado pelo runtime.
- O seletor de modelo do chat só mostra os modelos que valem para o workspace
  da conversa (ou o escolhido na conversa nova). Se o modelo escolhido sair da
  lista, o chat volta para o padrão dos que valem.
- Admin → Provedores: a edição do provider tem o campo "Workspaces que podem
  usar"; a tabela mostra "Só em: …" ou "Todos os workspaces".

## Plano técnico

- Migração `5d2b7c41e9a0`: coluna `workspace_ids JSONB NOT NULL DEFAULT '[]'`.
- Regra pura `provider_allows_workspace` em `app/domain/value_objects.py`.
- `SQLAlchemyAiModelAccessPolicy` recebe `workspace_id` e filtra as candidatas
  (`keep_workspace_models`); o port `AiModelAccessPolicy` ganha o parâmetro.
- `GET /api/ai-models` devolve `workspace_ids` de cada modelo (do provider) e
  aceita `workspace_id` / `scoped=true` para filtrar no servidor.
- `PATCH`/`POST /api/admin/providers` aceitam `workspace_ids` (422 para id
  inexistente).
- Web: `modelsForWorkspace` filtra a lista em `useChatSelection`; campo
  `MultiSelect` no `ProviderFormModal`.

## Tarefas

- [x] Migração, ORM e regra de domínio.
- [x] Política de acesso e chamadas (criação, stream, conferência final).
- [x] Endpoints de lista de modelos e de providers.
- [x] Web: filtro no chat, campo e coluna em Admin → Provedores.
- [x] Testes (API e web).
- [ ] Depois do deploy: restringir `copiloto-nfse-azure` e
      `copiloto-nfse-proxy-lynn` aos workspaces do Alef.

## Fora do escopo

- Restrição por modelo individual (a unidade é o provider, que é onde fica a
  chave).
- Remover as liberações por usuário antigas: as de fora dos workspaces do Alef
  foram apagadas à mão em 2026-12-04 (34 linhas, 9 pessoas).
