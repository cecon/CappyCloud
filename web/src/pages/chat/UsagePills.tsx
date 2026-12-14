import type { ConversationUsage, DoneEvent } from '../../api'
import styles from '../../components/chat.module.css'
import { costPillTitle, fallbackReasonLabel, formatCostUsd } from './formatting'

const COST_LEVEL_CLASS: Record<string, string | undefined> = {
  low: styles.costLevelLow,
  medium: styles.costLevelMedium,
  high: styles.costLevelHigh,
  alert: styles.costLevelHigh,
}

/** Aviso chamativo quando a conversa já custou bem mais que a média do workspace. */
export function CostAlert({ convUsage }: { convUsage: ConversationUsage }) {
  if (convUsage.cost_level !== 'alert' || !convUsage.average_cost_usd) return null
  const times = convUsage.total_cost_usd / convUsage.average_cost_usd
  return (
    <div className={styles.costAlert} role="alert">
      <span className={styles.icon} aria-hidden="true">warning</span>
      <span>
        Esta conversa já custou <strong>{formatCostUsd(convUsage.total_cost_usd)}</strong>,{' '}
        {times.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}x a média do workspace
        ({formatCostUsd(convUsage.average_cost_usd)}). Para um assunto novo, abra uma conversa nova:
        cada pergunta aqui reenvia todo o histórico. Perguntas diretas, com o arquivo ou a regra
        que importa, também gastam menos.
      </span>
    </div>
  )
}

/** Pílulas de uso (tokens, custo e fallback de modelo) da barra de contexto. */
export function UsagePills({ convUsage, liveUsage }: {
  convUsage: ConversationUsage
  liveUsage: DoneEvent | null
}) {
  const hasUsageMeta =
    convUsage.total_prompt_tokens > 0 ||
    convUsage.total_completion_tokens > 0 ||
    (liveUsage ? liveUsage.prompt_tokens > 0 || liveUsage.completion_tokens > 0 : false) ||
    !!liveUsage?.fallback
  if (!hasUsageMeta) return null
  const levelClass = convUsage.cost_level ? COST_LEVEL_CLASS[convUsage.cost_level] ?? '' : ''
  return (
              <>
              {(convUsage.total_prompt_tokens > 0 || convUsage.total_completion_tokens > 0) && (
                <div
                  className={`${styles.chatContextPill} ${levelClass}`}
                  title={costPillTitle(convUsage)}
                  data-cost-level={convUsage.cost_level ?? undefined}
                >
                  <span className={`${styles.icon} ${styles.chatContextIcon}`}>insights</span>
                  <span className={styles.chatContextText}>
                    {(convUsage.total_prompt_tokens + convUsage.total_completion_tokens).toLocaleString('pt-BR')} tok
                    · {formatCostUsd(convUsage.total_cost_usd)}
                  </span>
                </div>
              )}
              {liveUsage && (liveUsage.prompt_tokens > 0 || liveUsage.completion_tokens > 0) && (
                <div
                  className={styles.chatContextPill}
                  title="Último turno (ainda não consolidado nos totais)"
                >
                  <span className={`${styles.icon} ${styles.chatContextIcon}`}>bolt</span>
                  <span className={styles.chatContextText}>
                    +{liveUsage.prompt_tokens + liveUsage.completion_tokens} tok agora
                  </span>
                </div>
              )}
              {liveUsage?.fallback && (
                <div
                  className={`${styles.chatContextPill} ${styles.chatContextPillNotice}`}
                  title={`Selecionado: ${liveUsage.fallback.selected_model} | final: ${liveUsage.fallback.final_model}`}
                >
                  <span className={`${styles.icon} ${styles.chatContextIcon}`}>swap_horiz</span>
                  <span className={styles.chatContextText}>
                    final {liveUsage.fallback.final_model}
                  </span>
                  <span className={styles.chatContextReason}>
                    {fallbackReasonLabel(liveUsage.fallback.reason)}
                  </span>
                </div>
              )}
              </>
  )
}
