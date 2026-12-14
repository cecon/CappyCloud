# 022 — Aviso de custo na conversa

## Contexto

Pedido do Alef (TOTVS, 14/12/2026): até existir alerta no Google Chat, mostrar na
própria tela quando o uso está alto, para o usuário ter mais consciência do custo.

- O custo do topo da conversa fica verde abaixo da média, amarelo perto dela e
  vermelho acima.
- Bem acima da média, aparece um aviso chamativo.

## Regra

- **Média:** custo médio por conversa no mesmo workspace, nos últimos 30 dias,
  contando só conversas com custo. Se o workspace tiver menos de 10 conversas
  nesse período, usa a média de todos os workspaces.
- **Faixas** (custo da conversa ÷ média):
  - abaixo de 0,8: verde (`low`);
  - de 0,8 a 1,2: amarelo (`medium`);
  - acima de 1,2: vermelho (`high`);
  - a partir de 2: vermelho com aviso (`alert`). Em produção, isso fica perto do
    percentil 90 das conversas.
- **Aviso:** diz quanto a conversa custou e quantas vezes a média ela já é. Sugere
  abrir uma conversa nova para um assunto novo e fazer perguntas diretas.

## Contrato

`GET /api/conversations/{id}/usage` ganha dois campos opcionais:

- `average_cost_usd: number | null`
- `cost_level: "low" | "medium" | "high" | "alert" | null`

Sem média ou sem custo, os dois vêm `null` e a tela fica como antes.

## Fora do escopo

- Alerta no Google Chat: depende de liberação de app pela TOTVS.
- Limite que bloqueia o envio.
- Média por usuário.

## Validação

- Testes da faixa e da média na API: `tests/unit/test_conversation_cost_level.py`.
- Testes da pílula e do aviso na tela: `web/src/pages/chat/UsagePills.test.tsx`.
- Revisão visual no Docker local antes do PR.
