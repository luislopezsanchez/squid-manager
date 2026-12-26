import { traducir } from '../i18n'
import { useState, useEffect, useRef } from 'react'
import { api, isSuperadmin } from '../api/client'
import { useToast } from '../components/Toast'
import { IconBell, IconSpinner } from '../components/Icons'
import { LoadingState, ErrorState } from '../components/AsyncState'
import { mensajeError } from '../utils/errores'

// La página vive incluso para quien no es superadmin (puede consultar el
// estado, igual que cualquier otra pantalla de solo lectura), pero las
// acciones que pueden terminar reiniciando servicios quedan reservadas —
// ver la nota de diseño en backend/app/routes/update.py.

// Valor mínimo para el selector de fecha/hora, en el formato que exige un
// <input type="datetime-local"> ("YYYY-MM-DDTHH:mm", en hora LOCAL del
// navegador, no UTC) — evita que se pueda ni siquiera elegir un momento ya
// pasado desde el propio selector, antes de que haga falta el aviso del
// backend.
function minDateTimeLocal(): string {
  const ahora = new Date(Date.now() - Date.now() % 60000) // redondeado al minuto
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${ahora.getFullYear()}-${pad(ahora.getMonth() + 1)}-${pad(ahora.getDate())}T${pad(ahora.getHours())}:${pad(ahora.getMinutes())}`
}

function formatearFecha(iso: string | null): string {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

export default function Actualizaciones() {
  const [estado, setEstado] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)
  const [comprobando, setComprobando] = useState(false)
  const [aprobando, setAprobando] = useState(false)
  const [fechaProgramada, setFechaProgramada] = useState('')
  const [actualizacionLista, setActualizacionLista] = useState(false)
  const { showToast, ToastContainer } = useToast()
  const puedeEscribir = isSuperadmin()
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  // Si el ciclo activo ("vigilando") ya estaba en curso en el render
  // anterior: lo compara el propio efecto de abajo contra este ref para
  // detectar el flanco de bajada (dejó de estar en curso), sin depender de
  // que el commit ya se haya refrescado -ver el comentario del aviso más
  // abajo.
  const veniaVigilandoRef = useRef(false)
  // Commit que estaba instalado la primera vez que esta pestaña vio un ciclo
  // de actualización activo -se fija una sola vez, con useState (no una
  // ref) justamente para que comparar contra él en el efecto de abajo
  // dispare un re-render de forma normal y predecible, sin depender de
  // ningún supuesto sobre el orden de ejecución dentro de un setInterval-.
  // Más confiable que fiarse de apply.status: ese archivo de estado puede
  // perderse a mitad de camino (visto en vivo: el propio upgrade hace un
  // git clean antes de que la protección nueva del .gitignore llegue a
  // estar en el checkout), pero el commit que /health reporta no miente.
  const [commitVigilado, setCommitVigilado] = useState<string | null>(null)

  const cargar = () => api.getUpdateStatus().then(r => { setEstado(r); setLoadError(false) })
    .catch(() => { showToast(traducir("Error al cargar el estado de actualizaciones"), 'error'); setLoadError(true) })

  // Sondeo silencioso: no muestra error si el backend no responde -es
  // exactamente lo esperable mientras el servicio se está reiniciando a
  // mitad de una actualización real-.
  const cargarSilencioso = () => api.getUpdateStatus().then(setEstado).catch(() => {})

  useEffect(() => {
    cargar().finally(() => setLoading(false))
  }, [])

  const enCurso = estado?.apply?.status === 'running' || estado?.apply?.status === 'verificando'
  const yaVencida = !!(estado?.request?.approved && estado?.request?.scheduled_at
    && new Date(estado.request.scheduled_at).getTime() <= Date.now())
  const vigilando = enCurso || yaVencida

  // Efecto 1: mientras haya un ciclo activo, recordar contra qué commit
  // comparar (una sola vez) y sondear seguido para refrescar `estado`.
  useEffect(() => {
    if (vigilando && commitVigilado === null && estado?.check?.local_commit) {
      setCommitVigilado(estado.check.local_commit)
    }
    if (vigilando && !pollRef.current) {
      pollRef.current = setInterval(cargarSilencioso, 4000)
    } else if (!vigilando && pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
    // El ciclo activo acaba de terminar (dejó de estar en curso o vencida):
    // avisar sin depender de que el commit ya se haya refrescado. Bug real,
    // visto en vivo: en una actualización desde una versión sin el
    // mecanismo de resultado por archivo, apply.status pasaba de "running"
    // a "error" pero check.local_commit tardaba otro ciclo de comprobación
    // en refrescarse -la detección vieja, solo por diff de commit, nunca
    // disparaba, y la página se quedaba mostrando "actualización en curso"
    // para siempre pese a que el ciclo ya había terminado-.
    if (veniaVigilandoRef.current && !vigilando) {
      setActualizacionLista(true)
      setCommitVigilado(null)
    }
    veniaVigilandoRef.current = vigilando
    return () => {
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vigilando])

  // Efecto 2: separado a propósito -reacciona a CUALQUIER cambio de
  // `estado.check.local_commit` contra lo que se venía vigilando, sin
  // importar si vino de este sondeo, de "Comprobar ahora" o de otra
  // pestaña-. Nada de lógica de timing manual: es una comparación de
  // valores en cada render, la forma más simple de que no falle.
  useEffect(() => {
    if (commitVigilado && estado?.check?.local_commit && estado.check.local_commit !== commitVigilado) {
      setActualizacionLista(true)
      setCommitVigilado(null)
    }
  }, [estado?.check?.local_commit, commitVigilado])

  const handleComprobar = async () => {
    setComprobando(true)
    try {
      const r = await api.checkUpdateNow()
      setEstado((prev: any) => ({ ...prev, ...r }))
      showToast(
        r.check.update_available
          ? traducir("Hay una actualización disponible")
          : traducir("Ya tenés la última versión"),
        'success',
      )
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    } finally {
      setComprobando(false)
    }
  }

  const handleAprobar = async (paraAhora: boolean) => {
    setAprobando(true)
    try {
      const iso = paraAhora ? null : (fechaProgramada ? new Date(fechaProgramada).toISOString() : null)
      if (!paraAhora && !iso) {
        showToast(traducir("Elegí una fecha y hora para programarla"), 'warning')
        setAprobando(false)
        return
      }
      // Mismo margen que el backend (30s): evita el caso frecuente de elegir
      // "ahora mismo" en el selector y que, para cuando el clic llega al
      // servidor, ya sea un segundo tarde.
      if (!paraAhora && iso && new Date(iso).getTime() < Date.now() - 30000) {
        showToast(traducir("La fecha y hora elegidas ya pasaron — elegí un momento futuro"), 'warning')
        setAprobando(false)
        return
      }
      // Se recuerda ACÁ, no solo en el efecto de sondeo: si el ciclo se
      // dispara "para ahora", el archivo de estado puede pasar de
      // aprobada -> en curso -> listo entre dos renders sin que el efecto
      // llegue a ver el estado intermedio.
      if (!commitVigilado) setCommitVigilado(estado?.check?.local_commit ?? null)
      const r = await api.approveUpdate(iso)
      setEstado((prev: any) => ({ ...prev, ...r }))
      showToast(
        paraAhora
          ? traducir("Actualización aprobada — aplicándose en los próximos segundos")
          : traducir("Actualización programada"),
        'success',
      )
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    } finally {
      setAprobando(false)
    }
  }

  const handleCancelar = async () => {
    try {
      const r = await api.cancelUpdate()
      setEstado((prev: any) => ({ ...prev, ...r }))
      showToast(traducir("Actualización programada cancelada"), 'success')
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    }
  }

  const handleToggleCheck = async (activar: boolean) => {
    try {
      await api.updateCheckConfig(activar)
      setEstado((prev: any) => ({ ...prev, check_enabled: activar }))
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    }
  }

  if (loading) return <LoadingState />
  if (loadError && !estado) return <ErrorState onRetry={cargar} />
  if (!estado) return <div className="p-8 text-center text-ink-3">{traducir("No se pudo cargar el estado")}</div>

  const { check, request, apply } = estado
  const hayPendiente = request?.approved
  // El temporizador del servidor es quien recoge la orden de «Actualizar ahora»: si no responde, no se aplicaría nunca.
  const sinTemporizador = estado.temporizador?.estado === 'no_detectado' || estado.temporizador?.estado === 'detenido'
  const unidadTemporizador = 'squidmanager-autoupdate.timer'  // solo nativo: en Docker se comprueba el servicio `updater`
  const comandoReparar = `cd ${estado.proyecto_dir || '/opt/squid-manager'} && sudo bash ${estado.es_nativo ? 'upgrade-nativo.sh' : 'upgrade-docker.sh'}`

  return (
    <div className="p-6 md:p-7">
      <ToastContainer />
      <h1 className="page-title mb-2">{traducir("Actualizaciones")}</h1>
      <p className="text-sm text-ink-3 mb-6">
        {traducir("Comprueba si hay una versión nueva de SquidManager publicada en GitHub y permite aprobarla — para aplicar de inmediato o programada — sin salir del panel.")}
      </p>

      {actualizacionLista && (
        <div className="card p-4 mb-6 flex items-center gap-3 border" style={{ borderColor: 'var(--ok)', background: 'var(--ok-soft)' }}>
          <span className="stat-icon stat-icon-ok flex-none"><IconBell /></span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold" style={{ color: 'var(--ok)' }}>{traducir("Actualización aplicada")}</p>
            <p className="text-xs text-ink-2">
              {traducir("El servidor ya está corriendo la versión nueva, pero esta pestaña sigue mostrando la anterior. Recargá para ver los cambios.")}
            </p>
          </div>
          <button
            onClick={() => window.location.reload()}
            className="flex-none px-4 py-2 rounded-lg text-sm font-bold text-white transition"
            style={{ background: 'var(--ok)' }}
          >
            {traducir("Recargar página")}
          </button>
        </div>
      )}

      {!estado.es_nativo && (
        <div className="card p-4 mb-6 note-info">
          <p className="text-sm text-ink-2">
            {traducir("Esta instalación corre en modo Docker: un servicio del propio stack (updater) revisa cada pocos segundos si aprobaste una actualización, en vez de aplicarla al instante como en instalación nativa. La diferencia práctica es de unos segundos.")}
          </p>
        </div>
      )}

      {sinTemporizador && (
        <div className="card p-4 mb-6 note-warn" role="alert">
          <p className="text-sm font-semibold text-ink mb-1">{estado.es_nativo ? traducir("El temporizador de actualizaciones del servidor no está activo") : traducir("El servicio de actualizaciones del servidor no está activo")}</p>
          <p className="text-sm text-ink-2">
            {estado.temporizador.estado === 'detenido'
              ? (estado.es_nativo
                ? traducir("El temporizador del servidor dejó de responder (último aviso: {fecha}). Mientras tanto, «Actualizar ahora» y «Programar» no harán nada. Revísalo con systemctl status {unidad}; si no existe, instálalo ejecutando una vez en el servidor:", { fecha: formatearFecha(estado.temporizador.ultimo_latido), unidad: unidadTemporizador })
                : traducir("El servicio de actualizaciones del servidor dejó de responder (último aviso: {fecha}). Mientras tanto, «Actualizar ahora» y «Programar» no harán nada. Revísalo con docker compose logs updater; si no existe, créalo ejecutando una vez en el servidor:", { fecha: formatearFecha(estado.temporizador.ultimo_latido) }))
              : (estado.es_nativo
                ? traducir("Este servidor no está recogiendo las órdenes de actualización: no se detecta su temporizador (no está instalado, o esta instalación es anterior a esta comprobación). Mientras tanto, «Actualizar ahora» y «Programar» no harán nada. Para dejarlo funcionando, ejecuta una vez en el servidor:")
                : traducir("Este servidor no está recogiendo las órdenes de actualización: no se detecta el servicio de actualizaciones (updater) ni el temporizador del servidor. Mientras tanto, «Actualizar ahora» y «Programar» no harán nada. Para dejarlo funcionando, ejecuta una vez en el servidor:"))}
          </p>
          <pre className="text-xs bg-black/[.06] rounded-md p-3 mt-2 overflow-x-auto select-all">{comandoReparar}</pre>
          <p className="text-xs text-ink-3 mt-2">
            {estado.es_nativo
              ? traducir("Esa ejecución instala el temporizador y deja el panel al día; a partir de ahí, las siguientes actualizaciones se aplican desde aquí.")
              : traducir("Esa ejecución levanta el servicio de actualizaciones y deja el panel al día; a partir de ahí, las siguientes actualizaciones se aplican desde aquí.")}
          </p>
        </div>
      )}

      {/* Estado actual */}
      <div className="card p-6 mb-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="font-medium text-ink">{traducir("Versión")}</h2>
          {puedeEscribir && (
            <label className="flex items-center gap-2 cursor-pointer text-sm text-ink-2">
              <input
                type="checkbox"
                checked={estado.check_enabled}
                onChange={e => handleToggleCheck(e.target.checked)}
                className="w-4 h-4 rounded"
              />
              {traducir("Comprobar automáticamente")}
            </label>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
          <div>
            <p className="field-label mb-1">{traducir("Instalada")}</p>
            <p className="font-mono text-ink">v{estado.version_actual} · {check.local_commit || '—'}</p>
          </div>
          <div>
            <p className="field-label mb-1">{traducir("Última en GitHub")}</p>
            <p className="font-mono text-ink">{check.remote_commit || '—'}</p>
          </div>
        </div>

        <p className="text-xs text-ink-3 mt-3">
          {traducir("Última comprobación")}: {formatearFecha(check.last_checked_at)}
          {check.last_check_error && (
            <span className="text-danger"> — {traducir("error")}: {check.last_check_error}</span>
          )}
        </p>

        <button onClick={handleComprobar} disabled={comprobando} className="btn btn-ghost mt-4 disabled:opacity-50">
          {comprobando ? traducir('Comprobando…') : traducir('Comprobar ahora')}
        </button>
      </div>

      {/* Actualización disponible */}
      {check.update_available && (
        <div className="card p-6 mb-6">
          <div className="flex items-center gap-2 mb-4">
            <IconBell className="w-5 h-5 text-brand-600" />
            <h2 className="font-medium text-ink">{traducir("Hay una actualización disponible")}</h2>
          </div>

          {check.commits?.length > 0 && (
            <div className="mb-4">
              <p className="field-label mb-2">{traducir("Novedades")} ({check.commits.length})</p>
              <ul className="space-y-1 max-h-56 overflow-y-auto text-sm border border-line rounded-lg p-3 bg-brand-50">
                {check.commits.map((c: any, i: number) => (
                  <li key={i} className="flex gap-2">
                    <span className="font-mono text-ink-3 flex-none">{c.sha}</span>
                    <span className="text-ink-2">{c.message}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {!puedeEscribir ? (
            <p className="text-sm text-ink-3">{traducir("Solo un superadministrador puede aprobar una actualización.")}</p>
          ) : enCurso ? (
            <p className="text-sm text-ink-2 flex items-center gap-2">
              <IconSpinner className="w-4 h-4 animate-spin" />
              {traducir("Actualización en curso… el panel puede reiniciarse en cualquier momento.")}
            </p>
          ) : hayPendiente ? (
            <div>
              <div className="flex items-center gap-3 flex-wrap">
                <p className="text-sm text-ink-2">
                  {traducir("Programada para")}: <strong>{formatearFecha(request.scheduled_at)}</strong>
                  {' '}({traducir("aprobada por")} {request.requested_by})
                </p>
                <button onClick={handleCancelar} className="btn btn-ghost text-sm">{traducir("Cancelar")}</button>
              </div>
              {request.atrasada && sinTemporizador ? (
                <p className="text-xs text-danger mt-2">
                  {estado.es_nativo
                    ? traducir("La orden quedó guardada pero el servidor no la recoge porque su temporizador no está activo (ver el aviso de arriba). Cancélala y ejecuta en el servidor el comando indicado.")
                    : traducir("La orden quedó guardada pero el servidor no la recoge porque el servicio de actualizaciones no está activo (ver el aviso de arriba). Cancélala y ejecuta en el servidor el comando indicado.")}
                </p>
              ) : request.atrasada ? (
                <p className="text-xs text-danger mt-2">
                  {estado.es_nativo
                    ? traducir("Ya pasó bastante de la hora programada y todavía no se aplicó — el temporizador que la aplica puede estar caído. Cancelá y avisá a quien administra el servidor si sigue así (revisar: systemctl status {unidad}).", {
                      unidad: 'squidmanager-autoupdate.timer',
                    })
                    : traducir("Ya pasó bastante de la hora programada y todavía no se aplicó — el servicio que la aplica puede estar caído. Cancelá y avisá a quien administra el servidor si sigue así (revisar: docker compose logs updater).")}
                </p>
              ) : (
                <p className="text-xs text-ink-3 mt-2">
                  {traducir("Se revisa una vez por minuto: puede tardar hasta un minuto después de la hora elegida en arrancar.")}
                </p>
              )}
            </div>
          ) : (
            <div className="flex items-center gap-3 flex-wrap">
              <button onClick={() => handleAprobar(true)} disabled={aprobando} className="btn btn-primary disabled:opacity-50">
                {aprobando ? traducir('Aprobando…') : traducir('Actualizar ahora')}
              </button>
              <span className="text-sm text-ink-3">{traducir("o")}</span>
              <input
                type="datetime-local"
                value={fechaProgramada}
                min={minDateTimeLocal()}
                onChange={e => setFechaProgramada(e.target.value)}
                className="input w-auto"
              />
              <button onClick={() => handleAprobar(false)} disabled={aprobando} className="btn btn-ghost disabled:opacity-50">
                {traducir('Programar')}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Resultado de la última actualización aplicada */}
      {apply?.status === 'ok' || apply?.status === 'error' ? (
        <div className="card p-6">
          <h2 className="font-medium text-ink mb-3">{traducir("Última actualización aplicada")}</h2>
          <p className="text-sm mb-2">
            <span className={apply.status === 'ok' ? 'text-ok font-medium' : 'text-danger font-medium'}>
              {apply.status === 'ok' ? `✓ ${traducir('Correcta')}` : `✗ ${traducir('Falló')}`}
            </span>
            {' '}— {formatearFecha(apply.finished_at)}
            {apply.commit && <> · <span className="font-mono text-ink-3">{apply.commit}</span></>}
          </p>
          {apply.log_tail && (
            <pre className="text-xs bg-black/[.06] rounded-md p-3 overflow-x-auto max-h-56 whitespace-pre-wrap">
              {apply.log_tail}
            </pre>
          )}
        </div>
      ) : null}
    </div>
  )
}
