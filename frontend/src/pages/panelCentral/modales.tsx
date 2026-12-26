import { traducir } from '../../i18n'
import { useState, useEffect } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../api/client'
import { formatNumber, formatBytes } from '../../utils/format'
import { IconClose } from '../../components/Icons'
import { FormNodo, NodeStatus, NodoDetalle, hostPuertoDe } from './arbol'

export function BarraProporcion({ etiqueta, valor, maximo, color }: { etiqueta: string; valor: string; maximo: number; color: string }) {
  return (
    <div>
      <div className="flex items-center justify-between text-xs mb-1">
        <span className="truncate" title={etiqueta}>{etiqueta}</span>
        <b className="flex-none ml-2">{valor}</b>
      </div>
      <div className="h-1.5 rounded-full bg-line-soft overflow-hidden">
        <div className="h-full rounded-full" style={{ width: `${Math.max(maximo, 1)}%`, background: color }} />
      </div>
    </div>
  )
}

export function ModalDetalleNodo({ nodo, ruta, onClose }: { nodo: NodeStatus; ruta: number[]; onClose: () => void }) {
  const [detalle, setDetalle] = useState<NodoDetalle | null>(null)
  const [cargando, setCargando] = useState(true)
  const [error, setError] = useState(false)

  useEffect(() => {
    if (ruta.length === 0) return
    setCargando(true)
    setError(false)
    api.getCentralNodeDetallePorRuta(ruta)
      .then(r => {
        if (r.status !== 'ok') setError(true)
        setDetalle(r)
      })
      .catch(() => setError(true))
      .finally(() => setCargando(false))
  }, [ruta.join(',')])

  const maxBytesUsuarios = detalle?.top_users?.length ? Math.max(...detalle.top_users.map(u => u.bytes), 1) : 1
  const maxReqDominios = detalle?.top_domains?.length ? Math.max(...detalle.top_domains.map(d => d.requests), 1) : 1
  const hostPuerto = hostPuertoDe(nodo)

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl w-full max-w-3xl max-h-[85vh] flex flex-col shadow-lg overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-6 py-4 border-b border-line-soft flex-none">
          <div className="flex items-center gap-2 min-w-0">
            <h2 className="text-lg font-bold text-ink truncate">{nodo.name}</h2>
            <span className={nodo.status === 'ok' ? 'pill-ok flex-none' : 'pill-danger flex-none'}>
              {nodo.status === 'ok' ? traducir("En línea") : traducir("Sin conexión")}
            </span>
          </div>
          <button onClick={onClose} aria-label={traducir("Cerrar")}
            className="w-8 h-8 flex items-center justify-center rounded-lg text-ink-3 hover:bg-line-soft hover:text-ink transition flex-none">
            <IconClose className="w-4 h-4" />
          </button>
        </div>
        {hostPuerto && <p className="px-6 pt-3 text-xs text-ink-3 font-mono">{hostPuerto}</p>}
        {!cargando && !error && detalle?.message && (
          <p className="px-6 pt-3 text-xs text-ink-3">{detalle.message}</p>
        )}

        {cargando ? (
          <p className="text-sm text-ink-3 text-center py-12">{traducir("Cargando...")}</p>
        ) : error && !detalle?.top_users && !detalle?.top_domains && !detalle?.connections ? (
          <p className="text-sm text-rose-700 text-center py-12">
            {detalle?.message || traducir("No se pudo obtener el detalle de este nodo.")}
          </p>
        ) : (
          <div className="px-6 py-4 overflow-y-auto">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-5">
              <div>
                <h3 className="text-xs font-bold text-ink uppercase mb-2">{traducir("Top usuarios")}</h3>
                {detalle?.top_users?.length ? (
                  <div className="flex flex-col gap-2">
                    {detalle.top_users.map(u => (
                      <BarraProporcion key={u.user} etiqueta={u.user} valor={formatBytes(u.bytes)}
                        maximo={(u.bytes / maxBytesUsuarios) * 100} color="var(--brand-400)" />
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-ink-3">{traducir("Sin datos todavía.")}</p>
                )}
              </div>
              <div>
                <h3 className="text-xs font-bold text-ink uppercase mb-2">{traducir("Top sitios visitados")}</h3>
                {detalle?.top_domains?.length ? (
                  <div className="flex flex-col gap-2">
                    {detalle.top_domains.map(d => (
                      <BarraProporcion key={d.domain} etiqueta={d.domain} valor={traducir("{n} peticiones", { n: formatNumber(d.requests) })}
                        maximo={(d.requests / maxReqDominios) * 100} color="var(--brand-500)" />
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-ink-3">{traducir("Sin datos todavía.")}</p>
                )}
              </div>
            </div>

            <h3 className="text-xs font-bold text-ink uppercase mb-2">{traducir("Últimas conexiones")}</h3>
            {detalle?.connections?.length ? (
              <table className="table-panel">
                <thead className="bg-brand-50 border-b border-line-soft">
                  <tr>
                    <th className="text-left px-3 py-1.5 text-xs font-medium text-ink-3 uppercase">{traducir("Hora")}</th>
                    <th className="text-left px-3 py-1.5 text-xs font-medium text-ink-3 uppercase">{traducir("Usuario")}</th>
                    <th className="text-left px-3 py-1.5 text-xs font-medium text-ink-3 uppercase">{traducir("Dominio")}</th>
                    <th className="text-left px-3 py-1.5 text-xs font-medium text-ink-3 uppercase">{traducir("Estado")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-50">
                  {detalle.connections.map((c, i) => (
                    <tr key={i} className={c.denied ? 'bg-red-50/40' : ''}>
                      <td className="px-3 py-1.5 text-xs text-ink-3 font-mono whitespace-nowrap">{c.time}</td>
                      <td className="px-3 py-1.5 text-xs font-medium truncate max-w-[140px]" title={c.user}>{c.user}</td>
                      <td className="px-3 py-1.5 text-xs font-mono text-ink-2 truncate max-w-[220px]" title={c.domain}>{c.domain}</td>
                      <td className="px-3 py-1.5 text-xs">
                        <span className={c.denied ? 'pill-danger' : 'pill-ok'}>{c.status}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-xs text-ink-3">{traducir("Sin datos todavía.")}</p>
            )}

            <p className="text-xs text-ink-3 mt-4">
              {traducir("Estos datos se piden aparte, bajo demanda, con la misma cuenta guardada para este nodo -el backend hace de intermediario, la contraseña del nodo remoto nunca llega al navegador.")}
            </p>
          </div>
        )}
      </div>
    </div>
  )
}

// Modal para agregar/editar un nodo -antes era un <form> siempre visible
// dentro de "Nodos configurados", que le robaba espacio a la página incluso
// cerrado (el botón "Cancelar"/"+ Agregar nodo" quedaba lejos del lienzo del
// árbol). Ahora vive en un modal, disparado desde un botón al lado de
// "Actualizar" -mismo lugar donde ya se refresca el árbol- y "Nodos
// configurados" queda solo como la lista. Pedido en vivo, 2026-09-26.
export function ModalFormNodo({ form, setForm, editingId, testing, testResult, onTest, onSave, onClose }: {
  form: FormNodo
  setForm: (f: FormNodo) => void
  editingId: number | null
  testing: boolean
  testResult: { status: string; message?: string; monitoreo_centralizado_remoto?: boolean | null } | null
  onTest: () => void
  onSave: (e: React.FormEvent) => void
  onClose: () => void
}) {
  const esBasicoForm = form.tipo === 'squid_basico'
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl w-full max-w-2xl max-h-[90vh] flex flex-col shadow-lg overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-6 py-4 border-b border-line-soft flex-none">
          <h2 className="text-lg font-bold text-ink">
            {editingId !== null ? traducir("Editar nodo") : traducir("Agregar nodo")}
          </h2>
          <button onClick={onClose} aria-label={traducir("Cerrar")}
            className="w-8 h-8 flex items-center justify-center rounded-lg text-ink-3 hover:bg-line-soft hover:text-ink transition flex-none">
            <IconClose className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={onSave} className="px-6 py-4 overflow-y-auto">
          <div className="mb-4">
            <label className="field-label block mb-1.5">{traducir("Tipo de nodo")}</label>
            <div className="flex flex-col sm:flex-row gap-2">
              <label className={`flex-1 flex items-start gap-2 border rounded-lg px-3 py-2 cursor-pointer ${!esBasicoForm ? 'border-brand-500 bg-brand-50' : 'border-line-soft'}`}>
                <input type="radio" name="node-tipo" className="mt-1" checked={!esBasicoForm}
                  onChange={() => setForm({ ...form, tipo: 'squidmanager' })} />
                <span>
                  <span className="block text-sm font-medium text-ink">{traducir("SquidManager")}</span>
                  <span className="block text-xs text-ink-3">{traducir("Otra instancia de este panel, con usuario y contraseña propios.")}</span>
                </span>
              </label>
              <label className={`flex-1 flex items-start gap-2 border rounded-lg px-3 py-2 cursor-pointer ${esBasicoForm ? 'border-brand-500 bg-brand-50' : 'border-line-soft'}`}>
                <input type="radio" name="node-tipo" className="mt-1" checked={esBasicoForm}
                  onChange={() => setForm({ ...form, tipo: 'squid_basico' })} />
                <span>
                  <span className="block text-sm font-medium text-ink">{traducir("Squid básico")}</span>
                  <span className="block text-xs text-ink-3">{traducir("Un Squid sin SquidManager, sin cuenta -se lee su Cache Manager directo.")}</span>
                </span>
              </label>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label htmlFor="node-name" className="field-label block mb-1.5">{traducir("Nombre")}</label>
              <input id="node-name" type="text" value={form.name}
                onChange={e => setForm({ ...form, name: e.target.value })}
                className="input" placeholder={traducir("ej: Sucursal Norte")} required />
            </div>
            <div>
              <label htmlFor="node-url" className="field-label block mb-1.5">
                {esBasicoForm ? traducir("Dirección de Squid") : traducir("URL del panel remoto")}
              </label>
              <input id="node-url" type="text" value={form.url}
                onChange={e => setForm({ ...form, url: e.target.value })}
                className="input font-mono text-sm" placeholder={esBasicoForm ? "http://10.0.0.9:3128" : "https://10.0.0.5:8443"} required />
              {esBasicoForm && <p className="field-help mt-1">{traducir("Host y puerto donde escucha Squid -no un panel.")}</p>}
            </div>
            {!esBasicoForm && (
              <>
                <div>
                  <label htmlFor="node-username" className="field-label block mb-1.5">{traducir("Usuario")}</label>
                  <input id="node-username" type="text" value={form.username}
                    onChange={e => setForm({ ...form, username: e.target.value })}
                    className="input" required={!esBasicoForm} />
                  <p className="field-help mt-1">{traducir("Recomendado: una cuenta con rol \"Solo lectura\" dedicada a esto en el nodo remoto.")}</p>
                </div>
                <div>
                  <label htmlFor="node-password" className="field-label block mb-1.5">{traducir("Contraseña")}</label>
                  <input id="node-password" type="password" value={form.password}
                    onChange={e => setForm({ ...form, password: e.target.value })}
                    className="input" placeholder={editingId !== null ? traducir("Dejar en blanco para no cambiarla") : ''}
                    required={editingId === null} />
                </div>
              </>
            )}
          </div>

          <label className="flex items-center gap-2 mt-4 cursor-pointer">
            <input type="checkbox" checked={form.enabled} onChange={e => setForm({ ...form, enabled: e.target.checked })} />
            {traducir("Habilitado")}
          </label>

          <div className="flex items-center gap-3 mt-4">
            <button type="button" onClick={onTest} disabled={testing} className="btn btn-outline">
              {testing ? traducir("Probando...") : traducir("Probar conexión")}
            </button>
            <button type="submit" className="btn btn-primary">
              {editingId !== null ? traducir("Guardar cambios") : traducir("Agregar nodo")}
            </button>
          </div>

          {testResult && (
            <div className={`mt-4 note ${
              testResult.status !== 'ok' ? 'note-danger'
                : testResult.monitoreo_centralizado_remoto === false ? 'note-warn'
                  : 'note-ok'
            }`}>
              <p className="note-text">
                {testResult.status !== 'ok'
                  ? testResult.message
                  : testResult.monitoreo_centralizado_remoto === false
                    ? traducir("Conexión exitosa, pero el monitoreo centralizado está deshabilitado en ese nodo: va a aparecer «Sin conexión» en el árbol hasta que lo actives allá (Monitoreo centralizado → Habilitar).")
                    : traducir("Conexión exitosa: el nodo respondió correctamente.")}
              </p>
            </div>
          )}
        </form>
      </div>
    </div>
  )
}
