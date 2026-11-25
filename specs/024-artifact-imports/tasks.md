# Tasks: importar zip de artefatos

- [x] T001 [US2] Sandbox: `artifact_import.py` (regras, `$tf`, caixa, zip slip, limites) + testes; validar com `ARTEFATOS_24_11.zip` sobre `01ce1b8` = `9048436`.
- [x] T002 [US2][US3] Sandbox: `artifact_import_handler.js` (prévia em worktree, apply com push, descarte, limpeza de 24 h) + rota no `session_server.js` + Dockerfile + teste com repo git local.
- [x] T003 [US1] API: migration, ORM, porta, adapters e fakes (store e sandbox).
- [x] T004 [US1][US2][US3] API: use cases (config, prévia, apply, descarte, painel) + testes unitários.
- [x] T005 [US1][US2][US3] API: router, limite de tamanho, registro no `main.py` + testes de rota (403, 413, repo fora do workspace) e contrato do store.
- [x] T006 [US1][US2][US3] Web: cliente da API, `WorkspaceArtifactsModal`, ação na tabela, nginx.
- [ ] T007 Gates e revisão no Docker local (esperar OK do Eduardo).
- [ ] T008 PR verde.
