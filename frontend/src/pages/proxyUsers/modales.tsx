import { traducir } from '../../i18n'
import { useState } from 'react'
import { IconClose, IconChevronUp, IconChevronDown } from '../../components/Icons'
import Modal from '../../components/Modal'
import { normalizarUsername } from '../../utils/usernames'
import { TAMANO_UNITS, VELOCIDAD_UNITS, detectarUnidad } from '../../utils/quotaUnits'
import { Quota, CopyField } from './partes'
import { mensajeError } from '../../utils/errores'

export function PasswordModal({ username, onClose, onSetPassword, onGenerate }: {
  username: string
  onClose: () => void
  onSetPassword: (password: string) => Promise<void>
  onGenerate: () => Promise<string>
}) {
  const [mode, setMode] = useState<'choose' | 'manual' | 'result'>('choose')
  const [manualPassword, setManualPassword] = useState('')
  const [result, setResult] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const handleGenerate = async () => {
    setBusy(true)
    setErr('')
    try {
      const pass = await onGenerate()
      setResult(pass)
      setMode('result')
    } catch (e) {
      setErr(mensajeError(e))
    } finally {
      setBusy(false)
    }
  }

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      await onSetPassword(manualPassword)
      setResult(manualPassword)
      setMode('result')
    } catch (e) {
      setErr(mensajeError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-xl p-6 w-full max-w-md" onClick={e => e.stopPropagation()}>
        <h2 className="text-xl font-bold mb-1">Contraseña de "{username}"</h2>

        {mode === 'choose' && (
          <>
            <p className="text-sm text-ink-3 mb-5">{traducir("Elegí cómo asignar la nueva contraseña.")}</p>
            <div className="space-y-3">
              <button onClick={handleGenerate} disabled={busy}
                className="w-full btn btn-primary disabled:opacity-50">
                {busy ? traducir('Generando…') : traducir('Generar automática')}
              </button>
              <button onClick={() => setMode('manual')} disabled={busy}
                className="w-full px-4 py-2 rounded-lg font-medium border border-line hover:bg-brand-50 transition">{traducir("Establecer una propia")}</button>
            </div>
            {err && <div className="mt-4 bg-danger-soft text-danger text-[13px] p-3 rounded-lg">{err}</div>}
            <button onClick={onClose} className="mt-4 text-sm text-ink-3 hover:text-ink-2 w-full text-center">{traducir("Cancelar")}</button>
          </>
        )}

        {mode === 'manual' && (
          <form onSubmit={handleManualSubmit}>
            <label htmlFor="proxyuser-new-password" className="field-label block mb-1.5 mt-4">{traducir("Contraseña nueva")}</label>
            <input id="proxyuser-new-password" type="text" value={manualPassword} onChange={e => setManualPassword(e.target.value)}
              className="input font-mono" minLength={8} required autoFocus
              placeholder={traducir("Al menos 8 caracteres")} />
            {err && <div className="mt-3 bg-danger-soft text-danger text-[13px] p-3 rounded-lg">{err}</div>}
            <div className="flex gap-2 mt-4">
              <button type="button" onClick={() => setMode('choose')}
                className="flex-1 px-4 py-2 rounded-lg font-medium border border-line hover:bg-brand-50 transition">{traducir("Atrás")}</button>
              <button type="submit" disabled={busy} className="flex-1 btn btn-primary disabled:opacity-50">
                {busy ? traducir('Guardando…') : traducir('Guardar')}
              </button>
            </div>
          </form>
        )}

        {mode === 'result' && (
          <>
            <p className="text-sm text-ink-3 mb-3 mt-2">{traducir("Guardala ahora: no se puede volver a ver una vez que cierres esta ventana.")}</p>
            <CopyField value={result} onCopied={() => {}} />
            <button onClick={onClose} className="mt-5 btn btn-primary w-full">{traducir("Listo")}</button>
          </>
        )}
      </div>
    </div>
  )
}

/**
 * Configurar / editar / quitar la cuota de navegación de uno o varios
 * usuarios (locales o LDAP, da igual). Con más de un nombre en
 * `usernames` es el modo "aplicar en bloque": no hay valores previos que
 * precargar ni opción de "quitar" (cada usuario puede tener o no cuota
 * ya, no tiene sentido "quitarles a todos"). Mismo patrón visual que
 * PasswordModal -un diálogo aparte en vez de un formulario más en la
 * fila, porque son varios campos relacionados entre sí.
 */
export function QuotaModal({ usernames, existing, onClose, onSave, onRemove }: {
  usernames: string[]
  existing?: Quota
  onClose: () => void
  onSave: (data: {
    quota_bytes: number; quota_period: string; quota_action: string
    quota_throttle_bytes_per_sec?: number
  }) => Promise<void>
  onRemove?: () => Promise<void>
}) {
  const esBulk = usernames.length > 1
  const tamanoUnidadInicial = existing ? detectarUnidad(existing.quota_bytes, TAMANO_UNITS) : 1073741824
  const [tamano, setTamano] = useState(
    existing ? Math.round((existing.quota_bytes / tamanoUnidadInicial) * 100) / 100 : 5
  )
  const [tamanoUnidad, setTamanoUnidad] = useState(tamanoUnidadInicial)
  const [periodo, setPeriodo] = useState(existing?.quota_period || 'monthly')
  const [accion, setAccion] = useState(existing?.quota_action || 'cut')
  const velocidadUnidadInicial = existing?.quota_throttle_bytes_per_sec
    ? detectarUnidad(existing.quota_throttle_bytes_per_sec, VELOCIDAD_UNITS)
    : 1024
  const [velocidad, setVelocidad] = useState(
    existing?.quota_throttle_bytes_per_sec
      ? Math.round((existing.quota_throttle_bytes_per_sec / velocidadUnidadInicial) * 100) / 100
      : 128
  )
  const [velocidadUnidad, setVelocidadUnidad] = useState(velocidadUnidadInicial)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      await onSave({
        quota_bytes: Math.round(tamano * tamanoUnidad),
        quota_period: periodo,
        quota_action: accion,
        quota_throttle_bytes_per_sec: accion === 'throttle' ? Math.round(velocidad * velocidadUnidad) : undefined,
      })
      onClose()
    } catch (e) {
      setErr(mensajeError(e))
    } finally {
      setBusy(false)
    }
  }

  const handleRemove = async () => {
    if (!onRemove) return
    setBusy(true)
    setErr('')
    try {
      await onRemove()
      onClose()
    } catch (e) {
      setErr(mensajeError(e))
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-xl p-6 w-full max-w-md" onClick={e => e.stopPropagation()}>
        <h2 className="text-xl font-bold mb-1">
          {esBulk
            ? traducir("Aplicar cuota a {n} usuarios", { n: usernames.length })
            : traducir("Cuota de navegación de \"{u}\"", { u: usernames[0] })}
        </h2>
        <p className="text-sm text-ink-3 mb-5">
          {esBulk
            ? traducir("Se aplica la misma configuración a todos los seleccionados, reemplazando la cuota que ya tuvieran.")
            : traducir("Límite de datos por periodo. Se resetea solo al empezar el siguiente.")}
        </p>
        <form onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="quota-size" className="field-label">{traducir("Tamaño de la cuota")}</label>
            <div className="flex gap-2">
              <input id="quota-size" type="number" min="0.1" step="0.1" value={tamano}
                onChange={e => setTamano(parseFloat(e.target.value) || 0)} className="input flex-1" required />
              <select value={tamanoUnidad} onChange={e => setTamanoUnidad(parseInt(e.target.value))} className="input w-28">
                {TAMANO_UNITS.map(u => <option key={u.value} value={u.value}>{u.label}</option>)}
              </select>
            </div>
          </div>
          <div className="field">
            <label htmlFor="quota-period" className="field-label">{traducir("Periodo")}</label>
            <select id="quota-period" value={periodo} onChange={e => setPeriodo(e.target.value as any)} className="input">
              <option value="daily">{traducir("Diario")}</option>
              <option value="weekly">{traducir("Semanal")}</option>
              <option value="monthly">{traducir("Mensual")}</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="quota-action" className="field-label">{traducir("Al agotarse")}</label>
            <select id="quota-action" value={accion} onChange={e => setAccion(e.target.value as any)} className="input">
              <option value="cut">{traducir("Cortar la navegación hasta el próximo periodo")}</option>
              <option value="throttle">{traducir("Limitar la velocidad en vez de cortar")}</option>
            </select>
          </div>
          {accion === 'throttle' && (
            <div className="field">
              <label htmlFor="quota-throttle" className="field-label">{traducir("Velocidad límite")}</label>
              <div className="flex gap-2">
                <input id="quota-throttle" type="number" min="1" step="1" value={velocidad}
                  onChange={e => setVelocidad(parseFloat(e.target.value) || 0)} className="input flex-1" required />
                <select value={velocidadUnidad} onChange={e => setVelocidadUnidad(parseInt(e.target.value))} className="input w-28">
                  {VELOCIDAD_UNITS.map(u => <option key={u.value} value={u.value}>{u.label}</option>)}
                </select>
              </div>
            </div>
          )}
          {err && <div className="mb-4 bg-danger-soft text-danger text-[13px] p-3 rounded-lg">{err}</div>}
          <div className="flex gap-2 mt-2">
            {existing && onRemove && (
              <button type="button" onClick={handleRemove} disabled={busy}
                className="btn btn-danger disabled:opacity-50">{traducir("Quitar cuota")}</button>
            )}
            <button type="button" onClick={onClose} disabled={busy}
              className="flex-1 px-4 py-2 rounded-lg font-medium border border-line hover:bg-brand-50 transition">
              {traducir("Cancelar")}
            </button>
            <button type="submit" disabled={busy} className="flex-1 btn btn-primary disabled:opacity-50">
              {busy ? traducir('Guardando…') : traducir('Guardar')}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

// Antes era un <form> siempre incrustado en la página, que aparecía como
// una tabla más entre el aviso y el listado -mismo cambio de criterio que
// ya se hizo con "Agregar nodo" en Panel Central: un modal separa
// claramente la acción de "estoy creando algo nuevo" de la lista de abajo.
// Pedido en vivo, 2026-09-27.
export function ModalCrearUsuario({ newUser, setNewUser, error, onSave, onClose }: {
  newUser: { username: string; display_name: string; email: string; password: string }
  setNewUser: (v: { username: string; display_name: string; email: string; password: string }) => void
  error: string
  onSave: (e: React.FormEvent) => void
  onClose: () => void
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl w-full max-w-lg shadow-lg overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-6 py-4 border-b border-line-soft">
          <h2 className="text-lg font-bold text-ink">{traducir("Nuevo usuario local")}</h2>
          <button onClick={onClose} aria-label={traducir("Cerrar")}
            className="w-8 h-8 flex items-center justify-center rounded-lg text-ink-3 hover:bg-line-soft hover:text-ink transition flex-none">
            <IconClose className="w-4 h-4" />
          </button>
        </div>
        <form onSubmit={onSave} className="px-6 py-4">
          <div className="space-y-4">
            <div>
              <label htmlFor="proxyuser-username" className="field-label block mb-1.5">{traducir("Usuario")}</label>
              <input
                id="proxyuser-username"
                type="text" value={newUser.username}
                onChange={e => setNewUser({ ...newUser, username: normalizarUsername(e.target.value) })}
                className="input font-mono text-sm"
                required autoFocus
              />
              <p className="field-help mt-1">{traducir("Solo letras, números, punto, guion y guion bajo, sin espacios ni acentos.")}</p>
            </div>
            <div>
              <label htmlFor="proxyuser-display-name" className="field-label block mb-1.5">{traducir("Nombre para mostrar")}</label>
              <input
                id="proxyuser-display-name"
                type="text" value={newUser.display_name}
                onChange={e => setNewUser({ ...newUser, display_name: e.target.value })}
                className="input" placeholder={traducir("ej: Juan Pérez")}
              />
              <p className="field-help mt-1">{traducir("Opcional -mismo campo que ya usan los usuarios LDAP, para identificar a la persona además del usuario.")}</p>
            </div>
            <div>
              <label htmlFor="proxyuser-email" className="field-label block mb-1.5">{traducir("Correo electrónico")}</label>
              <input
                id="proxyuser-email"
                type="email" value={newUser.email}
                onChange={e => setNewUser({ ...newUser, email: e.target.value })}
                className="input" placeholder="usuario@empresa.com"
              />
              <p className="field-help mt-1">{traducir("Opcional. Sirve para identificar a la persona; si no lo pones, queda en blanco.")}</p>
            </div>
            <div>
              <label htmlFor="proxyuser-password" className="field-label block mb-1.5">{traducir("Contraseña")}</label>
              <input
                id="proxyuser-password"
                type="password" value={newUser.password}
                onChange={e => setNewUser({ ...newUser, password: e.target.value })}
                className="input"
                required
              />
            </div>
          </div>
          {error && <div className="mt-4 bg-danger-soft text-danger text-[13px] p-3 rounded-lg">{error}</div>}
          <div className="mt-5 flex justify-end gap-3">
            <button type="button" onClick={onClose} className="btn btn-outline">{traducir("Cancelar")}</button>
            <button type="submit" className="btn btn-primary">{traducir("Crear Usuario")}</button>
          </div>
        </form>
      </div>
    </div>
  )
}

/** Editar el nombre para mostrar de un usuario local ya creado -antes solo
 * se podía poner al crearlo, sin forma de corregirlo después. */
export function ModalEditarUsuario({ username, displayName, email, onClose, onSave }: {
  username: string
  displayName: string
  email: string
  onClose: () => void
  onSave: (displayName: string, email: string) => Promise<void>
}) {
  const [value, setValue] = useState(displayName)
  const [correo, setCorreo] = useState(email)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      await onSave(value, correo)
      onClose()
    } catch (e) {
      setErr(mensajeError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={traducir('Editar usuario "{u}"', { u: username })} onClose={onClose}>
      <form onSubmit={handleSubmit}>
        <label htmlFor="edit-display-name" className="field-label block mb-1.5">{traducir("Nombre para mostrar")}</label>
        <input
          id="edit-display-name"
          type="text" value={value} onChange={e => setValue(e.target.value)}
          className="input" placeholder={traducir("ej: Juan Pérez")} autoFocus
        />
        <label htmlFor="edit-email" className="field-label block mb-1.5 mt-4">{traducir("Correo electrónico")}</label>
        <input id="edit-email" type="email" value={correo} onChange={e => setCorreo(e.target.value)}
          className="input" placeholder="usuario@empresa.com" />
        {err && <div className="mt-3 bg-danger-soft text-danger text-[13px] p-3 rounded-lg">{err}</div>}
        <div className="mt-5 flex items-center gap-3">
          <button type="submit" disabled={busy} className="btn btn-primary disabled:opacity-50">
            {busy ? traducir('Guardando…') : traducir('Guardar')}
          </button>
          <button type="button" onClick={onClose} className="text-sm text-ink-3 hover:text-ink-2">{traducir("Cancelar")}</button>
        </div>
      </form>
    </Modal>
  )
}

/** Encabezado de columna que ordena la tabla al hacer clic (otro clic invierte). */
export function ThOrden<K extends string>({ clave, orden, onClick, children }: {
  clave: K
  orden: { clave: K; asc: boolean }
  onClick: (k: K) => void
  children: React.ReactNode
}) {
  const activo = orden.clave === clave
  return (
    <th className="text-left" aria-sort={activo ? (orden.asc ? 'ascending' : 'descending') : 'none'}>
      <button type="button" onClick={() => onClick(clave)}
        className={`inline-flex items-center gap-1 uppercase tracking-[inherit] font-bold hover:text-ink ${activo ? 'text-ink' : ''}`}>
        {children}
        {activo
          ? (orden.asc ? <IconChevronUp className="w-3 h-3" /> : <IconChevronDown className="w-3 h-3" />)
          : <span className="w-3 h-3 opacity-25"><IconChevronDown className="w-3 h-3" /></span>}
      </button>
    </th>
  )
}
