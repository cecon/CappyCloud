# Feature Specification: Importar zip de artefatos para um repositório espelho

**Feature Branch**: `feat/artifact-imports`
**Created**: 2026-11-25
**Status**: Draft
**Input**: o repositório git `Proteus` (Azure DevOps linxpostos) só existe para espelhar os fontes TSS/Protheus que o Alef (admin do workspace PROTHEUS-azure) manda em zip, porque os originais estão em TFVC e a Cappy só clona git. Hoje o Eduardo aplica cada `ARTEFATOS_DD_MM.zip` à mão no clone local, faz commit e push e sincroniza os repositórios PROTEUS e PROTEUS-OC na Cappy. O Eduardo quer que o próprio Alef faça isso pela tela de admin.

## Fluxo manual que a feature substitui

1. O Alef manda `ARTEFATOS_DD_MM.zip` (~34 MB, ~6.800 entradas, raiz `ARTEFATOS/PROTHEUS` e `ARTEFATOS/TSS`).
2. Extrai ignorando a pasta de cache `$tf`.
3. Copia `ARTEFATOS/PROTHEUS` → `NFSEXMLENV_IA_LIMPO/PROTHEUS` e `ARTEFATOS/TSS` → `NFSEXMLENV_IA_LIMPO/TSS`, sobrescrevendo e adicionando, sem apagar nada.
4. Em `ABRASF_IA_LIMPO/TSS`, atualiza só os arquivos que já existem.
5. Commit "Atualiza artefatos Protheus e TSS a partir do <zip> (<data>)" e push no `main`.
6. Sincroniza os repositórios PROTEUS e PROTEUS-OC na Cappy.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Super admin configura o mapeamento de um repositório (Priority: P1)

O super admin abre Admin → Workspaces → PROTHEUS-azure → "Importar artefatos", escolhe o repositório PROTEUS e cadastra as regras: pasta do zip → pasta do repositório, modo (sobrescrever e adicionar / só atualizar existentes), pastas ignoradas (`$tf`), branch e mensagem do commit.

**Independent Test**: salvar as três regras do Proteus; recarregar a tela mostra as mesmas regras; admin de workspace não consegue salvar (403).

**Acceptance Scenarios**:

1. **Given** super admin, **When** salva regras válidas, **Then** o repositório passa a aceitar importação.
2. **Given** regra com `..`, caminho absoluto ou destino `.git`, **When** salva, **Then** recebe 422 com a regra recusada.
3. **Given** admin de workspace, **When** tenta salvar regras, **Then** recebe 403 e vê as regras só para leitura.

### User Story 2 - Admin do workspace sobe o zip e vê o que vai mudar (Priority: P1)

O Alef abre a mesma tela, escolhe PROTEUS e envia `ARTEFATOS_25_11.zip`. A Cappy aplica o zip numa cópia de trabalho do repositório (no sandbox, a partir do último `main` do remoto) e mostra o resumo: arquivos novos, alterados, sem mudança, ignorados e fora das regras, com a lista dos novos e alterados.

**Independent Test**: com o clone no commit `01ce1b8`, enviar `ARTEFATOS_24_11.zip` mostra 90 arquivos (os mesmos do commit `9048436`).

**Acceptance Scenarios**:

1. **Given** repositório com regras, **When** o admin envia um zip válido, **Then** vê contagens por tipo e a lista de arquivos novos/alterados antes de confirmar.
2. **Given** zip sem nenhuma mudança, **When** envia, **Then** vê "nada para enviar" e nada fica pendente.
3. **Given** zip com entrada `../x`, caminho absoluto ou link simbólico, **When** envia, **Then** a importação é recusada inteira com a entrada problemática na mensagem, e nada é escrito.
4. **Given** zip maior que o limite, **When** envia, **Then** recebe 413 antes de chegar ao sandbox.
5. **Given** zip cujas pastas não batem com nenhuma regra, **When** envia, **Then** recebe erro listando as pastas encontradas no zip.

### User Story 3 - Admin confirma e a Cappy publica (Priority: P1)

O Alef confere o resumo e clica "Confirmar e enviar". A Cappy faz o commit (autor = e-mail do Alef), o push no `main` usando o PAT já cadastrado no provider do repositório (sem mostrá-lo) e enfileira a sincronização de todos os repositórios do catálogo que apontam para o mesmo remoto (PROTEUS e PROTEUS-OC).

**Acceptance Scenarios**:

1. **Given** prévia pendente, **When** confirma, **Then** o commit aparece no remoto com a mensagem configurada e a importação fica "enviada" com o hash.
2. **Given** alguém deu push no `main` depois da prévia, **When** confirma, **Then** o push é recusado sem forçar, a importação fica "falhou" e a mensagem pede para enviar o zip de novo.
3. **Given** prévia pendente, **When** clica "Descartar", **Then** a cópia de trabalho é apagada e nada vai para o remoto.
4. **Given** importação enviada, **When** abre o histórico, **Then** vê quem enviou, quando, o zip, as contagens e o commit.

### Edge Cases

- Nome do zip com outra caixa (`Foo.PRW` no repo, `foo.prw` no zip): sobrescreve o arquivo existente, não cria irmão (os fontes vêm do Windows).
- Mesmo arquivo do zip alimenta duas regras (TSS → NFSEXMLENV e ABRASF): cada regra conta à parte.
- Duas prévias abertas para o mesmo repositório: cada uma tem sua cópia; a que confirmar por último falha se o `main` andou.
- Prévia esquecida: apagada após 24 h (no sandbox) e marcada "expirada" ao tentar confirmar.
- Repositório sem provider/PAT: a prévia funciona com o clone existente, o push falha com a mensagem do git (sem credenciais na mensagem).
- Zip bomb: o total descompactado é checado pelo cabeçalho e de novo durante a escrita.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Cada repositório do catálogo MUST poder ter uma configuração de importação: regras (origem no zip, destino no repo, modo `upsert` ou `update_only`), pastas ignoradas, branch (padrão: `default_branch`) e modelo de mensagem com `{zip}` e `{date}`.
- **FR-002**: Só super admin MUST alterar a configuração; super admin e admins do workspace que contém o repositório MUST lê-la.
- **FR-003**: Super admin e admin do workspace MUST conseguir enviar um zip para um repositório do workspace que tenha configuração.
- **FR-004**: A API MUST recusar zip acima de `ARTIFACT_IMPORT_MAX_MB` (padrão 200 MB) com 413.
- **FR-005**: O sandbox MUST validar todas as entradas antes de escrever: sem `..`, caminho absoluto, letra de drive, NUL ou link simbólico; limite de entradas e de total descompactado.
- **FR-006**: A aplicação MUST nunca apagar arquivo; `upsert` sobrescreve e adiciona, `update_only` só sobrescreve existentes; comparação de nomes sem diferenciar maiúsculas.
- **FR-007**: A prévia MUST rodar numa cópia de trabalho separada (worktree a partir de `origin/<branch>` atualizado), sem mexer no clone usado pelas conversas.
- **FR-008**: A prévia MUST devolver contagens e a lista de arquivos novos e alterados (até 500 de cada, com o total).
- **FR-009**: Confirmar MUST commitar com autor = e-mail de quem enviou e fazer push sem `--force`; depois MUST enfileirar `clone_repo` para todos os repositórios com o mesmo `clone_url`.
- **FR-010**: Cada importação MUST ficar registrada (quem, quando, repositório, workspace, zip, tamanho, contagens, estado, commit, erro).
- **FR-011**: O PAT MUST continuar só no banco (criptografado) e no sandbox; nunca na resposta da API nem em mensagens de erro.

### Key Entities

- **Configuração de importação** (`repositories.artifact_import`, JSON): `rules`, `ignore`, `branch`, `commit_message`.
- **Importação** (`artifact_imports`): id, repository_id, workspace_id, user_id, filename, size_bytes, status (`previewed` | `no_changes` | `applied` | `failed` | `discarded`), summary (JSON), base_commit, commit_sha, error, created_at, finished_at.

### Runtime Context, Security & Evidence

- Permissão: `require_workspace_manager` (`services/api/app/adapters/primary/http/deps_auth.py`) e checagem de que o repositório pertence ao workspace (ADR-005).
- O clone fica em `/repos/<slug>` no sandbox do repositório; o PAT vem do provider (`_decrypt_provider_token`, `repositories_admin.py`) e já é enviado ao sandbox pelo `clone_repo`.
- Validação do algoritmo com dados reais: aplicar `ARTEFATOS_24_11.zip` no commit `01ce1b8` do Proteus gera exatamente a árvore do commit `9048436` (90 arquivos).

## Success Criteria *(mandatory)*

- **SC-001**: O Alef atualiza o Proteus sozinho, do upload ao commit no remoto, em menos de 5 minutos.
- **SC-002**: O resultado é o mesmo do fluxo manual (comprovado com o zip de 24/11).
- **SC-003**: Nenhuma rota devolve o PAT; zips maliciosos dos testes não escrevem nada fora da cópia de trabalho.

## Assumptions

- O sandbox tem `python3` e `git` (já tem).
- O remoto aceita push com o PAT do provider (o do Eduardo, já salvo).
- Nada é apagado no repositório: arquivo removido no TFVC continua no espelho (como hoje).
