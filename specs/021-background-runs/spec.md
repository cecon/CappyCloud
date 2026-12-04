# 021 — Execução continua em segundo plano ao trocar de conversa

## Pedido

Alef (admin do PROTHEUS-azure), 2026-12-04: com a Cappy pensando, clicar em
"Nova conversa" (ou abrir outra) parece parar a conversa anterior.

## O que acontecia

- A task do agente já roda em segundo plano (`TaskDispatcher`) e grava a
  resposta final sozinha (`persist_final_message_if_missing`). O servidor não
  parava.
- A tela é que perdia o fio: ao voltar para a conversa não havia como saber
  que ela ainda rodava, então ela parecia parada. Em produção (conversa
  `4a1ee668…`, 11:39) o Alef mandou "Continue", e **esse envio** cancelou a
  execução em andamento e começou outra.
- "Nova conversa" não desligava o stream anterior: quando ele terminava,
  despejava as mensagens da conversa antiga na tela nova.
- Reconexão com `cursor` depois que a task já tinha terminado caía no
  dispatch e rodava a pergunta de novo; e a reconexão gravava só o trecho
  final da resposta.

## Comportamento

- Trocar de conversa ou abrir uma nova só solta a tela do stream; o agente
  segue no servidor.
- Ao abrir uma conversa com execução em andamento (inclusive depois de F5), a
  tela volta a mostrar o andamento desde o início e bloqueia o envio, como num
  stream normal. Ao terminar, carrega a resposta gravada pela própria task.
- Se a execução estiver parada pedindo uma ação, a ação aparece de novo.
- Parar continua cancelando a execução (`POST /cancel`).

## Plano técnico

- `GET /api/conversations/{id}/run` → `{"active": bool}` (task
  `pending|running|paused` da conversa do usuário).
- `GET /api/conversations/{id}/run/stream?cursor=0` → SSE dos eventos da task
  ativa, sem disparar nada e sem gravar mensagem (`StreamMessage.attach`,
  `AgentPort.attach`, `Pipeline.attach`).
- `pipe()` com `cursor` e sem task ativa devolve `done` em vez de disparar de
  novo; reconexão por cursor não grava a resposta parcial
  (`_stream_chunks(persist=False)`).
- Web: `useRunReattach` (checa `/run` ao trocar `activeId` e reconecta com
  `attachToRun`); `detachStream` em "Nova conversa" e ao selecionar conversa;
  streams antigos só mexem na tela se ainda forem o stream atual.
