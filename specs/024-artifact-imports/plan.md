# Implementation Plan: Importar zip de artefatos

**Branch**: `feat/artifact-imports` | **Date**: 2026-11-25 | **Spec**: [spec.md](spec.md)

## Summary

O admin envia o zip pela API, que confere permissão, tamanho e configuração e repassa o arquivo ao sandbox do repositório. O sandbox cria um worktree a partir de `origin/<branch>`, aplica o zip com `artifact_import.py` (regras, sem apagar, nomes sem caixa, proteção contra zip slip) e devolve o resumo do diff. Ao confirmar, o sandbox commita e faz push com o PAT do provider; a API registra o commit e enfileira `clone_repo` para todos os repositórios do mesmo remoto.

## Technical Context

**Language/Version**: Python 3.12 / FastAPI (API); Node 20 + Python 3 stdlib (sandbox); TypeScript / React (web)
**Storage**: PostgreSQL — coluna `repositories.artifact_import` (JSONB) e tabela `artifact_imports`
**Testing**: ruff, ruff format, mypy, pytest (unit com fakes, adapter com SQLite); pytest do `artifact_import.py`; `node --test` do handler; vitest, eslint, tsc
**Constraints**: zip até 200 MB; PAT nunca sai do banco/sandbox; nada é apagado no repo
**Scale/Scope**: 1 repositório espelho hoje (Proteus), ~1 zip por semana

## Constitution Check

- **I. Spec antes do código**: esta spec/plano/tarefas.
- **II. Hexagonal**: regras em `application/use_cases/artifact_imports.py`; portas `ports/artifact_imports.py` (`ArtifactImportStore` para o banco, `ArtifactImportSandbox` para o sandbox); adapters em `adapters/secondary/persistence/sqlalchemy_artifact_import_store.py` e `adapters/secondary/sandbox_artifact_import_client.py`; fakes em `tests/fakes_artifact_imports.py`. Router só traduz HTTP.
- **III. Gates**: ruff, format, mypy, pytest ≥ 80%, vitest, eslint, tsc.
- **IV. Segurança**: permissão na API (`require_workspace_manager` + repositório do workspace); validação de caminhos no sandbox antes de escrever; limite de tamanho na API, no nginx e no sandbox; push sem `--force`; erros com credencial redigida.
- **VI. UX**: mensagens em português; prévia antes de publicar.

## Design

### Dados
- Migration `add_artifact_imports`: `repositories.artifact_import JSONB NULL`; tabela `artifact_imports` (FKs para repositories/workspaces com CASCADE, users com SET NULL).

### Sandbox (`services/sandbox`)
- `artifact_import.py`: aplica o zip numa pasta e imprime o resumo JSON (testado com o zip real).
- `artifact_import_handler.js`:
  - `POST /repos/:slug/artifact-imports/:id?branch=` — corpo = zip; cabeçalho `X-Artifact-Import` (base64 JSON: regras, clone_url, token, provider_type). Trava do clone (`/repos/.locks/<slug>.lock`), `git fetch <url-com-token> <branch>`, `git worktree add --detach`, roda o Python, `git add -A`, `git diff --cached --name-status`. Sem mudança: apaga o worktree. Limpa importações com mais de 24 h.
  - `POST /repos/:slug/artifact-imports/:id/apply` — commit (autor do corpo), `git push <url-com-token> HEAD:refs/heads/<branch>`, avança o clone principal se estiver nessa branch (só fast-forward), apaga o worktree.
  - `DELETE /repos/:slug/artifact-imports/:id` — apaga worktree e arquivos.

### API
- `ports/artifact_imports.py`: dataclasses `ImportConfig`, `ImportRule`, `RepoTarget`, `ImportRecord`, `PreviewResult`; ABCs `ArtifactImportStore` e `ArtifactImportSandbox`.
- `domain/value_objects.py`: `validate_import_path` (sem `..`, absoluto, drive, `.git`).
- `use_cases/artifact_imports.py`: `GetImportPanel`, `SaveImportConfig` (super admin), `PreviewImport`, `ApplyImport`, `DiscardImport`.
- Router `admin_artifact_imports.py` (prefixo `/admin/workspaces/{workspace_id}/artifact-imports`, `require_workspace_manager`):
  - `GET ""` → repositórios do workspace com config + histórico (20 últimos)
  - `PUT /repositories/{repository_id}/config` (super admin)
  - `POST /repositories/{repository_id}` (multipart `file`) → prévia
  - `POST /{import_id}/apply`, `DELETE /{import_id}`
- `config.artifact_import_max_bytes` (env `ARTIFACT_IMPORT_MAX_MB`, padrão 200).
- `web/nginx.conf`: `client_max_body_size 210m` só nessas rotas.

### Frontend
- `api/artifactImports.ts`; `components/WorkspaceArtifactsModal.tsx` (escolha do repositório, regras — edição só super admin —, upload, prévia com contagens e lista, confirmar/descartar, histórico).
- `WorkspacesTable`: ação "Importar artefatos" (ícone de zip).

## Project Structure

```
services/sandbox/{artifact_import.py,artifact_import_handler.js,session_server.js,Dockerfile}
services/sandbox/tests/{test_artifact_import.py,artifact_import_handler.test.js}
services/api/alembic/versions/20261125_120000_add_artifact_imports.py
services/api/app/{ports/artifact_imports.py,application/use_cases/artifact_imports.py}
services/api/app/adapters/secondary/{persistence/sqlalchemy_artifact_import_store.py,sandbox_artifact_import_client.py}
services/api/app/adapters/primary/http/admin_artifact_imports.py
services/api/app/infrastructure/{orm_models_artifact_imports.py,config.py}
services/api/tests/{fakes_artifact_imports.py,unit/use_cases/test_artifact_imports.py,adapter/test_artifact_import_store.py,adapter/test_admin_artifact_imports.py}
web/src/{api/artifactImports.ts,components/WorkspaceArtifactsModal.tsx,pages/admin-workspaces/WorkspacesTable.tsx,pages/AdminWorkspacesPage.tsx}
web/nginx.conf
```

## Complexity Tracking

Nenhuma violação.
