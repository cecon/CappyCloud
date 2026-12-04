import { useEffect, useRef } from 'react'
import {
  AuthError,
  attachToRun,
  fetchConversationRun,
  fetchConversationUsage,
  fetchMessages,
  redirectToLogin,
  type ChatMessage,
} from '../../api'
import { finishPendingThoughtTools } from '../../components/chat/thoughtSteps'
import { EMPTY_STREAM_TOOL_STATS } from './constants'
import { buildStreamHandlers } from './streamCallbacks'
import type { ChatPageState } from './useChatPageState'

const ANSWER_POLL_MS = 1500
const ANSWER_POLL_TRIES = 6

/** A própria execução grava a resposta final, alguns segundos depois do fim do stream. */
export async function fetchUntilAnswered(token: string, conversationId: string): Promise<ChatMessage[]> {
  let msgs = await fetchMessages(token, conversationId)
  for (let i = 0; i < ANSWER_POLL_TRIES && msgs.at(-1)?.role !== 'assistant'; i++) {
    await new Promise((resolve) => setTimeout(resolve, ANSWER_POLL_MS))
    msgs = await fetchMessages(token, conversationId)
  }
  return msgs
}

/**
 * Ao abrir uma conversa cujo agente ainda está trabalhando no servidor (trocou
 * de conversa, abriu outra ou deu F5), volta a mostrar o andamento em vez de
 * parecer parada. Enquanto isso o envio fica bloqueado, como num stream normal.
 */
export function useRunReattach(
  st: ChatPageState,
  token: string,
  loadActivityHistory: (conversationId: string, msgs: ChatMessage[]) => Promise<void>,
) {
  const stRef = useRef(st)
  useEffect(() => {
    stRef.current = st
  })
  const { activeId, optimisticConversationIdRef, abortControllerRef } = st

  useEffect(() => {
    // Conversa recém-criada nesta tela já está com o stream aberto.
    if (!activeId || optimisticConversationIdRef.current === activeId) return
    const conversationId = activeId
    const ctrl = new AbortController()
    let owns = false
    void (async () => {
      const s = stRef.current
      try {
        if (!(await fetchConversationRun(token, conversationId))) return
        if (ctrl.signal.aborted || abortControllerRef.current) return
        owns = true
        abortControllerRef.current = ctrl
        const msgs = await fetchMessages(token, conversationId)
        const lastUser = [...msgs].reverse().find((m) => m.role === 'user')
        const startedAt = Date.now()
        s.setStreaming(true)
        s.setThoughtSteps([])
        s.lastTextOffsetRef.current = 0
        s.setStreamStartedAt(startedAt)
        s.setStreamActivityAt(startedAt)
        s.setStreamElapsedMs(0)
        s.setPendingAction(null)
        s.setContextProgress(null)
        s.setSubagentGroups([])
        s.setRuntimeStates([])
        s.setStreamToolStats(EMPTY_STREAM_TOOL_STATS)
        if (lastUser) s.setSessionProgressAnchor({ id: lastUser.id, content: lastUser.content })
        const anchor = lastUser ?? { id: conversationId, role: 'user', content: '', created_at: startedAt.toString() }
        // isActionResume: a timeline ao vivo continua; o histórico por turno vem do servidor no fim.
        await attachToRun(
          token,
          conversationId,
          buildStreamHandlers({ st: s, userMsg: anchor, isActionResume: true, payloadDiagnostics: { current: null }, signal: ctrl.signal }),
        )
        if (ctrl.signal.aborted) return
        const [answered, usage] = await Promise.all([
          fetchUntilAnswered(token, conversationId),
          fetchConversationUsage(token, conversationId),
        ])
        if (ctrl.signal.aborted) return
        s.setMessages(answered)
        s.setConvUsage(usage)
        s.setLiveUsage(null)
        void loadActivityHistory(conversationId, answered)
      } catch (e) {
        if (e instanceof AuthError) redirectToLogin()
        // AbortError: saiu da conversa ou o agente pediu uma ação. Outros: a tela só volta ao estado parado.
      } finally {
        if (owns && abortControllerRef.current === ctrl) {
          abortControllerRef.current = null
          s.setStreaming(false)
          s.setStreamStartedAt(null)
          s.setStreamActivityAt(null)
          s.setThoughtSteps((prev) => finishPendingThoughtTools(prev))
        }
      }
    })()
    return () => ctrl.abort()
  }, [activeId, token, loadActivityHistory, optimisticConversationIdRef, abortControllerRef])
}
