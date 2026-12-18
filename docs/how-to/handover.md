# Handover do CappyCloud

Guia para quem cobre o CappyCloud enquanto o Eduardo está fora (férias de
18/12/2026 a 31/12/2026). Explica como alterar o código, testar, publicar em
produção e acessar a VM.

Este arquivo **não tem senhas nem tokens**. Credenciais ficam com o Eduardo,
no painel do Dokploy (variáveis da stack) ou em arquivos `600` dentro da VM.
Nunca cole token ou senha em chat, issue, PR ou commit.

---

## 1. Visão geral em 2 minutos

| Peça | O que é | Onde |
| --- | --- | --- |
| `web` | Front React (Vite), servido por Nginx | `web/` |
| `api` | FastAPI + o pipeline do agente (`services/cappycloud_agent`, roda no mesmo processo) | `services/api/`, `services/cappycloud_agent/` |
| `sandbox` e `sandbox-protheus` | Containers onde o agente roda (openclaude via gRPC ou Claude CLI), com os repos clonados em `/repos` | `services/sandbox/` |
| `postgres` (pgvector), `redis`, `agentmemory`, `postgres-backup` | Infra de apoio | `infra/dokploy/cappycloud-stack.yml` |

- **Produção:** `https://cappy.cappyfy.com`, numa única VM (cappy-prod), em Docker Swarm gerenciado pelo **Dokploy**. A stack se chama `cappycloud`.
- **Fluxo do agente:** API → TaskDispatcher → runtime no sandbox → LLM. Detalhes em [ARCHITECTURE.md](../ARCHITECTURE.md) e em [agent-runtime-context.md](agent-runtime-context.md).
- **Regras do agente do produto** (o que a Cappy responde e como): `sandbox/CLAUDE.md`. As regras para quem desenvolve estão em [AGENT_RULES.md](../AGENT_RULES.md).

---

## 2. Fazer uma alteração

### 2.1 Preparar a máquina (uma vez)

```powershell
git clone https://github.com/cecon/CappyCloud.git
cd CappyCloud
git config core.hooksPath .githooks   # ativa o pre-push que roda o CI local
```

Backend (Python 3.14, mesma versão do CI):

```powershell
cd services\api
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt -e ".[dev]"
```

Frontend (Node 22+ com pnpm):

```powershell
cd web
pnpm install
```

> **Windows:** o hook chama `python`. Se o `python` do PATH for o atalho da
> Microsoft Store, o hook falha com "Python was not found". Ponha o Python
> da venv na frente do PATH antes do `git push`:
> `$env:PATH = "$PWD\services\api\.venv\Scripts;$env:PATH"`

### 2.2 Ciclo de uma mudança

1. Comece da `main` atualizada e crie uma branch: `git switch -c fix/descricao-curta origin/main`.
2. **Feature ou mudança de arquitetura** (API, frontend, agente, sandbox, banco): use o Spec Kit antes de codar. O passo a passo está em [spec-kit.md](spec-kit.md), e as specs ficam em `specs/`. Bug pequeno pode ir direto.
3. Siga as regras de [AGENT_RULES.md](../AGENT_RULES.md). O CI cobra estas:
   - lógica de negócio só em `app/application/use_cases/`;
   - dependência externa por port + adapter + fake;
   - **máximo de 300 linhas por arquivo de código**;
   - type hints e `mypy` sem erro;
   - cobertura de pelo menos 80%.
4. Mudou o banco? Crie a migration com Alembic em `services/api/alembic/versions/`. Ela roda sozinha quando a API sobe (`init_db` faz `alembic upgrade head`). Confira o SQL antes com `alembic upgrade head --sql`.
5. Faça o commit com mensagem clara e dê `git push`. O hook roda o CI local (seção 3.4) e bloqueia o push se algo falhar. **Não use `--no-verify` nem `CAPPYCLOUD_SKIP_CI_HOOK=1`.**
6. Abra o PR (`gh pr create`) e espere o CI verde.

---

## 3. Testes

### 3.1 Backend (`services/api`)

```powershell
cd services\api
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m ruff format --check .
.\.venv\Scripts\python -m mypy app/
.\.venv\Scripts\python -m pytest                 # tudo, com cobertura (mínimo 80%)
.\.venv\Scripts\python -m pytest tests/unit/ --no-cov -q   # rápido, só unitários
```

- Unitários usam só fakes em memória, sem banco e sem rede.
- Os testes do pipeline do agente (`services/cappycloud_agent`) também ficam em `services/api/tests/unit/` e carregam os módulos com `agent_runtime_test_loader`.
- Mais opções (por camada, arquivo, cobertura em HTML, mutation testing) em [run-tests.md](run-tests.md).

### 3.2 Frontend (`web`)

```powershell
cd web
pnpm run lint
pnpm run build
```

### 3.3 Sandbox (JS, `services/sandbox/tests`)

Esses testes **não rodam no CI** e precisam de caminhos Linux. Rode num container:

```powershell
docker run --rm -v "${PWD}\services\sandbox:/s" -w /s node:22-alpine node --test tests/
```

### 3.4 O que o pre-push e o CI rodam

`scripts/check_ci_before_push.py` (o hook) e o GitHub Actions rodam a mesma coisa:

- **Pre-commit (changed files):** encoding, tamanho de arquivo, migrations.
- **Lint + Type check + Tests:** ruff, mypy e pytest da API.
- **ESLint:** frontend.

### 3.5 Testar a aplicação inteira local (opcional)

```powershell
docker compose up -d --build
```

Sobe postgres, redis, sandbox, agentmemory, api (porta 38000) e web (porta
8013): abra `http://localhost:8013`. Mudança de **layout** deve ser revisada
assim antes do push. Ao terminar, pare tudo:

```powershell
docker stop cappycloud-web cappycloud-api cappycloud-postgres cappycloud-redis
```

---

## 4. Publicar em produção

### 4.1 Como o deploy acontece

Não existe deploy manual. **Merge na `main` = deploy:**

1. O workflow **Container Images** (`.github/workflows/container-images.yml`) detecta quais imagens mudaram: `api`, `web`, `sandbox` ou `agentmemory`.
2. Constrói só essas e publica em `ghcr.io/cecon/cappycloud-*:latest`.
3. O job `redeploy-dokploy` chama o webhook do Dokploy, que faz `docker stack deploy` da stack `cappycloud`.
4. Se a imagem da API mudou, a API sobe e aplica as migrations sozinha.

### 4.2 Regra de horário (importante)

Deploy que **reinicia a API, o sandbox ou o Postgres derruba as conversas em
andamento** do time de suporte. Isso já aconteceu em 08/12/2026.

- Qualquer PR que mexa em `services/api`, `services/cappycloud_agent`, `services/sandbox` ou na stack só pode ser mergeado **fora do horário comercial**: depois das 19h ou antes das 8h (horário de Brasília), ou no fim de semana.
- Durante o dia: deixe o PR pronto e verde e faça o merge à noite.
- Mudança só em `web/` ou só em docs reinicia só o front ou nada. Mesmo assim, prefira a noite.

### 4.3 Passo a passo

```powershell
gh pr checks <N>                          # tudo verde?
gh pr merge <N> --merge                   # merge padrão do repo (não squash)
gh run list --branch main --limit 3       # acha o run "Container Images"
gh run watch <run-id> --exit-status       # espera build + redeploy
```

Depois do deploy, confira:

```powershell
curl.exe -s -o NUL -w "%{http_code}" https://cappy.cappyfy.com/api/public/usage/tickets   # esperado: 401 (API no ar)
```

- Abra `https://cappy.cappyfy.com` e mande uma pergunta curta numa conversa de teste.
- Se o PR tinha migration, confira a versão no banco (seção 5.3): `select version_num from alembic_version;`.
- Logo depois do deploy, a API pode reiniciar 1 ou 2 vezes até o Postgres ficar pronto. É normal.

### 4.4 Voltar atrás (rollback)

```powershell
git switch main; git pull
git revert -m 1 <sha-do-merge>
git switch -c revert/descricao; git push -u origin HEAD
gh pr create --fill
```

Faça o merge desse PR, e o deploy sai sozinho com o código anterior. Se o
problema for uma migration, avalie antes. O revert do código **não** desfaz a
migration; pode ser preciso escrever uma migration nova.

---

## 5. Acessar a VM (cappy-prod)

### 5.1 SSH

O acesso é por chave. Peça ao Eduardo para incluir a sua chave pública em
`~/.ssh/authorized_keys` do usuário da VM. Configuração no `~/.ssh/config`:

```
Host cappy-prod
    HostName 191.235.116.32
    Port 2499
    User mpc-ai-user
    IdentityFile ~/.ssh/<sua-chave>
```

```powershell
ssh cappy-prod
```

> **Windows + Git Bash:** se a chave estiver no ssh-agent do Windows, o `ssh`
> do Git Bash não a enxerga. Use `C:\Windows\System32\OpenSSH\ssh.exe cappy-prod`.

O usuário não está no grupo `docker`: use `sudo -n docker ...`.

### 5.2 Containers e logs

```bash
sudo -n docker service ls | grep cappycloud              # serviços da stack
sudo -n docker service ps cappycloud_api                  # estado/erros da API
C=$(sudo -n docker ps -qf name=^cappycloud_api\. | head -1)
sudo -n docker logs --since 1h $C 2>&1 | tail -100        # logs da API
```

Serviços:
- `cappycloud_api`, `cappycloud_web`, `cappycloud_postgres`, `cappycloud_redis`, `cappycloud_agentmemory`, `cappycloud_postgres-backup`;
- `cappycloud_sandbox`: sandbox principal;
- `cappycloud_sandbox-protheus`: workspaces Protheus, NFS-e, SPED, DeRe, RM e DataSul do Copiloto.

Os logs de um sandbox saem do mesmo jeito, trocando o nome no `name=`.

### 5.3 Banco de produção

```bash
PG=$(sudo -n docker ps -qf name=^cappycloud_postgres\. | head -1)
sudo -n docker exec -i $PG psql -U cappy -d cappycloud <<'SQL'
select version_num from alembic_version;
SQL
```

- **Leitura à vontade. Escrita só com muito cuidado**: faça um `select` antes, use `begin; ... commit;` e prefira fazer pela UI ou pela API quando existir.
- Tabelas que mais aparecem: `workspaces`, `repositories`, `workspace_repositories`, `sandbox_sync_queue`, `ai_providers` (`workspace_ids` é JSON; vazio = global), `ai_models` (a coluna é `active`), `conversations`, `messages`, `message_attachments`, `agent_tasks` e `agent_events` (o que o agente fez em cada turno).

### 5.4 Dokploy

- O painel fica atrás de allowlist de IP; peça o acesso ao Eduardo.
- As variáveis de ambiente (segredos) da stack ficam **só** no Dokploy. **Não leia nem imprima essas variáveis.**
- A fonte da verdade do compose é `infra/dokploy/cappycloud-stack.yml` no repo. Se mudar a stack, mantenha o repo e o Dokploy iguais. O arquivo `infra/swarm/portainer-stack.yml` é legado e não reflete produção.

---

## 6. Operações frequentes

### 6.1 Zip de fontes novo do Alef (Protheus/TSS)

O Alef manda `ARTEFATOS_<data>.zip` pelo Drive. A Cappy só clona git, então os
fontes vão para um espelho:

1. Baixe o zip e extraia num diretório temporário com `Expand-Archive`. O `unzip` do Git Bash estraga nomes com acento.
2. Copie `PROTHEUS/` e `TSS/` por cima de `NFSEXMLENV_IA_LIMPO/` no clone do repo `Proteus`, sem apagar nada. É o repo do Azure DevOps `linxpostos/linx-postos-smartpos/_git/Proteus`. Deixe de fora:
   - as pastas `$tf` (metadado do TFVC);
   - `PROTHEUS/Rdmake Padrao/expedicao` (binários grandes de outros módulos).

   ```powershell
   robocopy <zip>\PROTHEUS <clone>\NFSEXMLENV_IA_LIMPO\PROTHEUS /E /XD '$tf' "<zip>\PROTHEUS\Rdmake Padrao\expedicao"
   robocopy <zip>\TSS <clone>\NFSEXMLENV_IA_LIMPO\TSS /E /XD '$tf'
   ```

3. Faça o commit (`Atualiza artefatos Protheus e TSS a partir do ARTEFATOS_<data>.zip`) e o push na `main`.
4. Sincronize na Cappy os 7 repos que apontam para esse git: PROTEUS, PROTEUS-OC, PROTEUS-NFE, PROTEUS-DERE, PROTEUS-SPED, RM-NFSE e DATASUL-NFSE. Use o botão de sync em Admin → Repositórios, ou rode isto no container da API:

   ```bash
   C=$(sudo -n docker ps -qf name=^cappycloud_api\. | head -1)
   sudo -n docker exec -i $C python - <<'PY'
   import asyncio
   from sqlalchemy import select
   from app.infrastructure.database import async_session_factory
   from app.infrastructure.orm_models import Repository
   from app.adapters.primary.http.repositories_admin import _enqueue_clone
   async def main():
       async with async_session_factory() as s:
           repos = (await s.execute(select(Repository).where(Repository.clone_url.ilike('%_git/Proteus%')))).scalars().all()
           for r in repos:
               await _enqueue_clone(s, r, priority=3); print("queued", r.slug)
           await s.commit()
   asyncio.run(main())
   PY
   ```

   Confira se terminou: `select payload->>'slug', status, last_error from sandbox_sync_queue order by created_at desc limit 10;`. Conversas novas já pegam o commit novo.

### 6.2 Token de leitura da API de uso

- O Alef consome `GET /api/public/usage/tickets` com um token `cappy_read_…`. O guia é [usage-api.md](usage-api.md).
- Para criar um token: `POST /api/admin/api-tokens` (admin global). Para revogar: `POST /api/admin/api-tokens/{id}/revoke`.
- O token em texto aparece uma vez só. O do Alef está em `/root/alef_usage_token` na VM e **não vai por chat**.

### 6.3 Modelos e provedores

- Ficam em Admin → Provedores e Admin → Modelos.
- O provedor `copiloto-nfse-azure` atende os 8 workspaces do Copiloto. `Azure Foundry` é global.
- O `copiloto-nfse-proxy-lynn` está em teste. Há um chamado aberto com o time da Lynn sobre imagens ignoradas e cache baixo.

---

## 7. O que estava em andamento em 18/12/2026

| Item | Estado |
| --- | --- |
| PR #191: `webread` acha artigos movidos da central TOTVS | Pronto; merge e deploy agendados para a noite de 18/12 |
| PR #192: PDF escaneado (só imagem) lido como print | Pronto; mesmo deploy |
| PR #193: agente procura no anexo grande inteiro (`<sessão>/anexos/`) | Pronto; mesmo deploy |
| Benchmark de modelos por chamado (pedido do Alef) | Requisitos fechados (juiz automático + avaliação manual às cegas, um chamado por vez, limite de gasto configurável); falta a spec |
| Chamado com a Lynn (imagens e cache) | Aguardando o time da Lynn |
| IP fixo para o usuário `cappy_readonly` no Postgres | Só reportar ao Eduardo; não abrir porta |

Se um desses deploys der problema: reverta o merge (seção 4.4) e avise o
Alef de que a correção volta depois do dia 31.

---

## 8. Contatos e combinados

- **Alef De Lima Vieira** (Copiloto NFS-e/SPED) é o principal usuário. Os pedidos dele chegam pelo Google Chat. Responda curto e confira no código e no banco antes de afirmar algo técnico.
- Mudança de permissão, escrita arriscada em produção ou qualquer coisa fora do projeto Cappy: espere o Eduardo.
