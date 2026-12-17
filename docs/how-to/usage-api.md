# API de uso por ticket (somente leitura)

Para times parceiros (ex.: Copiloto / suporte) cruzarem o uso do CappyCloud
com o Zendesk sem acesso direto ao banco. A API devolve **uma linha por ticket
(chamado) e workspace**, com modelos, datas, conversas, perguntas, tokens e
custo em US$ e R$.

## 1. Pedir um token

Um administrador global do CappyCloud cria o token e escolhe quais workspaces
ele pode ler. O token aparece **uma única vez**; guarde-o num cofre de senhas ou
numa variável de ambiente. Se vazar, peça a revogação e um token novo.

Para o administrador (com o token de sessão de admin em `$ADMIN_JWT`):

```bash
# Criar (a resposta traz o campo "token" só desta vez)
curl -X POST "$CAPPY/api/admin/api-tokens" \
  -H "Authorization: Bearer $ADMIN_JWT" -H "Content-Type: application/json" \
  -d '{"name": "Copiloto - Zendesk", "workspace_ids": ["<uuid do workspace>"]}'

# Listar (sem o token) e revogar
curl "$CAPPY/api/admin/api-tokens" -H "Authorization: Bearer $ADMIN_JWT"
curl -X POST "$CAPPY/api/admin/api-tokens/<id>/revoke" -H "Authorization: Bearer $ADMIN_JWT"
```

Os ids dos workspaces aparecem em Admin → Relatórios (filtro de workspace) ou em
`GET /api/admin/reports/options`.

## 2. Endpoint

```
GET <endereço do CappyCloud>/api/public/usage/tickets
Authorization: Bearer cappy_read_...
```

| Parâmetro      | Padrão              | Observação                                                   |
|----------------|---------------------|--------------------------------------------------------------|
| `from`         | 29 dias antes de `to` | Data `AAAA-MM-DD`, fuso `America/Sao_Paulo`                 |
| `to`           | hoje                | Inclusive. Período máximo: 366 dias                          |
| `workspace_id` | todos os do token   | Pedir um workspace fora do token dá 403                      |
| `page`         | 1                   | Só JSON                                                      |
| `page_size`    | 100                 | Máximo 1000. Só JSON                                         |
| `format`       | `json`              | `json` ou `csv`                                              |

Respostas de erro: **401** sem token, token errado ou revogado; **403**
workspace fora do token; **422** parâmetro inválido (datas, período acima de
366 dias, `page_size` acima de 1000).

### Campos de cada linha

| Campo                 | Significado                                                        |
|-----------------------|--------------------------------------------------------------------|
| `ticket_number`       | Número do chamado gravado na conversa                              |
| `workspace_id`, `workspace_name` | Workspace da conversa                                   |
| `models`              | Modelos que responderam no período (lista; no CSV, separados por vírgula) |
| `first_activity_at`, `last_activity_at` | Primeira e última mensagem do ticket no período (fuso de São Paulo) |
| `conversations`       | Conversas do ticket com mensagem no período                        |
| `questions`           | Perguntas = mensagens do usuário (a "consulta" do relatório)       |
| `prompt_tokens`, `completion_tokens` | Tokens de entrada e de saída                        |
| `cache_read_tokens`, `cache_write_tokens` | Parte da entrada lida/gravada em cache (0 quando o runtime não informou) |
| `cost_usd`            | Soma do custo gravado em cada resposta (`messages.cost_usd`), sem estimativa |
| `cost_brl`            | `cost_usd` × PTAX do último dia útil até `to`; vazio se o Banco Central não respondeu |

O JSON traz ainda `total`, `page`, `page_size`, `has_next`, `filters` e `brl`
(cotação usada: `rate`, `quoted_on`, `source`).

Regras importantes:

- Só entram conversas com número de chamado preenchido.
- O período filtra **mensagens**: um ticket aberto antes de `from` aparece com
  o uso que teve dentro do período.
- O mesmo número de chamado em dois workspaces vira duas linhas.
- A ordem é por nome do workspace e depois número do chamado. Como os dados
  mudam com o uso, para um retrato fechado de um período prefira o CSV.

## 3. Python (`requests`)

```python
import os

import requests

BASE = "https://<endereço do CappyCloud>/api/public/usage/tickets"
HEADERS = {"Authorization": f"Bearer {os.environ['CAPPY_READ_TOKEN']}"}


def uso_por_ticket(inicio: str, fim: str, workspace_id: str | None = None) -> list[dict]:
    linhas, pagina = [], 1
    while True:
        params = {"from": inicio, "to": fim, "page": pagina, "page_size": 1000}
        if workspace_id:
            params["workspace_id"] = workspace_id
        resp = requests.get(BASE, headers=HEADERS, params=params, timeout=60)
        resp.raise_for_status()
        corpo = resp.json()
        linhas.extend(corpo["items"])
        if not corpo["has_next"]:
            return linhas
        pagina += 1


linhas = uso_por_ticket("2026-11-01", "2026-11-30")
print(len(linhas), "tickets;", sum(l["cost_brl"] or 0 for l in linhas), "R$")
```

Com pandas, o CSV vem inteiro numa chamada:

```python
import io

import pandas as pd
import requests

resp = requests.get(
    BASE,
    headers=HEADERS,
    params={"from": "2026-11-01", "to": "2026-11-30", "format": "csv"},
    timeout=120,
)
resp.raise_for_status()
df = pd.read_csv(io.BytesIO(resp.content), sep=";", encoding="utf-8-sig",
                 dtype={"ticket_number": str})
```

## 4. Power BI

1. **Obter dados → Web → Avançado.**
2. Partes da URL: `https://<endereço do CappyCloud>/api/public/usage/tickets?format=csv&from=2026-11-01&to=2026-11-30`
3. Em **Parâmetros de cabeçalho de solicitação HTTP**: nome `Authorization`,
   valor `Bearer cappy_read_...`.
4. Autenticação: **Anônimo** (o token vai no cabeçalho).
5. O Power BI reconhece o CSV; confira se o delimitador ficou **ponto e
   vírgula** e se a codificação é **UTF-8 (65001)**. Defina `ticket_number`
   como texto e as colunas de custo como número decimal (separador `.`,
   localidade "Inglês (Estados Unidos)" na alteração de tipo).

Para datas dinâmicas, troque a URL por uma expressão M, por exemplo
`"...&from=" & Date.ToText(Date.AddDays(DateTime.Date(DateTime.LocalNow()), -30), "yyyy-MM-dd")`.
No Power BI Service, a atualização agendada aceita esse cabeçalho com fonte Web
anônima.

## 5. Excel

- **Dados → Obter dados → De outras fontes → Da Web → Avançado**, com a mesma
  URL e o mesmo cabeçalho `Authorization` do Power BI. O Power Query do Excel
  funciona igual.
- Abrir o arquivo `.csv` baixado direto no Excel também funciona: ele vem em
  UTF-8 com BOM (acentos certos) e separado por `;`. Os valores usam ponto como
  separador decimal; se o Excel estiver em português, importe pelo Power Query
  e escolha a localidade "Inglês (Estados Unidos)" para as colunas de custo.

## 6. Segurança

- O token só lê os workspaces escolhidos na criação. Não dá acesso a conversas,
  mensagens ou a qualquer outra rota.
- No banco fica só o sha256 do token; nem o administrador consegue vê-lo de novo.
- `last_used_at` mostra o último uso; tokens parados podem ser revogados.
- Não coloque o token em planilhas compartilhadas nem em URLs: use sempre o
  cabeçalho `Authorization`.
