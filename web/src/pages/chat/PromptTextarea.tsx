import { useLayoutEffect, useState } from 'react'
import styles from '../../components/chat.module.css'

/** Altura máxima recolhida (px): cerca de 10 linhas, depois rola. */
export const COLLAPSED_MAX_PX = 240
/**
 * Expandida, a caixa usa a altura da tela menos este espaço (px), que guarda a
 * barra de ferramentas, o campo do chamado e o aviso: o botão de enviar nunca sai da tela.
 */
export const EXPANDED_CHROME_PX = 280

interface PromptTextareaProps {
  inputRef: React.RefObject<HTMLTextAreaElement | null>
  value: string
  placeholder: string
  disabled: boolean
  onChange: (value: string) => void
  onPaste: (e: React.ClipboardEvent<HTMLTextAreaElement>) => void
  onKeyDown: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void
}

/**
 * Caixa do prompt da tela inicial: cresce com o texto (inclusive quando uma
 * sugestão preenche um prompt longo) e tem botão para expandir ou recolher.
 */
export function PromptTextarea({
  inputRef,
  value,
  placeholder,
  disabled,
  onChange,
  onPaste,
  onKeyDown,
}: PromptTextareaProps) {
  const [expanded, setExpanded] = useState(false)
  const [overflows, setOverflows] = useState(false)

  useLayoutEffect(() => {
    const el = inputRef.current
    if (!el) return
    // Expandida, as sugestões somem (CSS) e a caixa ocupa a tela, menos as barras.
    const maxPx = expanded
      ? Math.max(COLLAPSED_MAX_PX, window.innerHeight - EXPANDED_CHROME_PX)
      : COLLAPSED_MAX_PX
    el.style.height = 'auto'
    const full = el.scrollHeight
    el.style.height = `${Math.min(full, maxPx)}px`
    el.style.overflowY = full > maxPx ? 'auto' : 'hidden'
    setOverflows(full > COLLAPSED_MAX_PX)
  }, [value, expanded, inputRef])

  const showToggle = overflows || expanded

  return (
    <>
      <textarea
        ref={inputRef}
        className={styles.commandTextarea}
        placeholder={placeholder}
        rows={2}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onPaste={onPaste}
        onKeyDown={onKeyDown}
        disabled={disabled}
      />
      {showToggle && (
        <button
          type="button"
          className={styles.promptExpandBtn}
          title={expanded ? 'Recolher caixa de texto' : 'Expandir caixa de texto'}
          aria-label={expanded ? 'Recolher caixa de texto' : 'Expandir caixa de texto'}
          aria-pressed={expanded}
          onClick={() => {
            setExpanded((v) => !v)
            inputRef.current?.focus()
          }}
        >
          <span className={styles.icon}>{expanded ? 'close_fullscreen' : 'open_in_full'}</span>
        </button>
      )}
    </>
  )
}
