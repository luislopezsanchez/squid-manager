import { useState } from 'react'

export interface LocalUser {
  source: 'local'
  id: number
  username: string
  // Mismo campo que LdapUserRow.display_name -acá lo escribe el admin a
  // mano al crear el usuario, en vez de venir sincronizado de un
  // directorio.
  display_name: string | null
  email?: string | null
  enabled: boolean
  expires_at: string | null
  created_at: string
}

export interface LdapUserRow {
  source: 'ldap'
  id: number
  username: string
  enabled: boolean
  display_name: string | null
  email: string | null
  en_directorio?: boolean
  created_at: string | null
}

export type UnifiedUser = LocalUser | LdapUserRow

// Cuota de navegación -por nombre de usuario, sirve igual para uno local o
// uno importado de LDAP (ver app/models/navigation_quota.py). Se carga
// aparte (no viene con el usuario) y se cruza por `username`.
export interface Quota {
  id: number
  username: string
  quota_bytes: number
  quota_period: 'daily' | 'weekly' | 'monthly'
  quota_action: 'cut' | 'throttle'
  quota_throttle_bytes_per_sec: number | null
  quota_bytes_used: number
  quota_period_started_at: string | null
  quota_next_reset?: string | null
}

/**
 * Los usuarios LDAP importados antes de este cambio no tienen `created_at`
 * en el navegador hasta que se recargue la página con el backend nuevo, y
 * un registro corrupto igual podría no traerlo — mejor mostrar un guion que
 * el confuso "Invalid Date" de `new Date(undefined)`.
 */
export function formatFechaHora(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value.endsWith('Z') || value.includes('+') ? value : value + 'Z')
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('es-ES', { dateStyle: 'short', timeStyle: 'short' })
}

export function formatFecha(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleDateString('es-ES')
}

/**
 * Copia al portapapeles con reserva: la Clipboard API exige un contexto
 * seguro (HTTPS o localhost) y este panel puede servirse por HTTP plano en
 * la red interna, donde `navigator.clipboard` falla en silencio. El método
 * viejo con un textarea oculto no tiene esa restricción.
 */
async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // sigue al método de reserva
  }
  try {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.focus()
    ta.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(ta)
    return ok
  } catch {
    return false
  }
}

/** Campo de solo lectura con botón de copiar, para mostrar una contraseña nueva. */
export function CopyField({ value, onCopied }: { value: string; onCopied: () => void }) {
  const [copied, setCopied] = useState(false)
  const handleCopy = async () => {
    const ok = await copyToClipboard(value)
    if (ok) {
      setCopied(true)
      onCopied()
      setTimeout(() => setCopied(false), 2000)
    } else {
      onCopied()
    }
  }
  return (
    <div className="flex gap-2">
      <input readOnly value={value} onFocus={e => e.target.select()}
        className="input font-mono text-sm flex-1" />
      <button type="button" onClick={handleCopy}
        className={`px-4 py-2 rounded-lg font-medium text-sm transition ${
          copied ? 'bg-ok text-white' : 'bg-brand-700 text-white hover:bg-brand-600'
        }`}>
        {copied ? 'Copiado' : 'Copiar'}
      </button>
    </div>
  )
}

/**
 * Modal de contraseña de un usuario local: generar una automática o
 * establecer una propia. Antes solo existía la generación automática y el
 * resultado se mostraba en un `alert()` sin forma de copiarlo.
 */
