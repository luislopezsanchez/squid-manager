import { siVisible } from '../utils/visible'
import { traducir } from '../i18n'
import { useState, useEffect, useCallback } from 'react'
import { IconChevronLeft, IconChevronRight, IconDownload, IconSpinner, IconStop } from '../components/Icons'
import { api } from '../api/client'
import { useToast } from '../components/Toast'
import { LoadingState } from '../components/AsyncState'
import { confirmar } from '../components/ConfirmDialog'
import { useDescarga } from '../utils/descarga'
import { mensajeError } from '../utils/errores'

interface LogEntry {
  timestamp: number
  time: string
  elapsed_ms: number
  client_ip: string
  action: string
  status: number
  bytes: number
  method: string
  url: string
  domain: string
  user: string
  hierarchy: string
  content_type: string
  denied: boolean
}

interface LogStats {
  total_entries: number
  users: string[]
  statuses: number[]
  top_domains: string[]
}

function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i]
}

function statusColor(status: number): string {
  if (status >= 200 && status < 300) return 'pill-ok'
  if (status >= 300 && status < 400) return 'pill-info'
  if (status >= 400 && status < 500) return 'pill-danger'
  if (status >= 500) return 'bg-orange-100 text-orange-700'
  return 'pill-mute'
}

export default function LogsViewer() {
  const [entries, setEntries] = useState<LogEntry[]>([])
  const [stats, setStats] = useState<LogStats | null>(null)
  const [total, setTotal] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [truncated, setTruncated] = useState(false)
  const [loading, setLoading] = useState(true)
  const [offset, setOffset] = useState(0)
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [exportFormat, setExportFormat] = useState<'csv' | 'ndjson' | 'raw'>('csv')
  const limit = 50

  // Filtros
  const [fUser, setFUser] = useState('')
  const [fStatus, setFStatus] = useState('')
  const [fDomain, setFDomain] = useState('')
  const [fDenied, setFDenied] = useState(false)
  const [disconnecting, setDisconnecting] = useState('')
  // IPs con conexiones abiertas AHORA (memoria viva de Squid). El botón de cortar solo
  // tiene sentido para ellas: en una fila vieja no habría nada que terminar.
  const [ipsActivas, setIpsActivas] = useState<Set<string> | null>(null)

  const { showToast, ToastContainer } = useToast()

  const handleDisconnect = async (ip: string) => {
    if (disconnecting) return
    if (!(await confirmar(traducir("¿Terminar las conexiones abiertas de {ip}? Esto no le bloquea la navegación futura, solo corta lo que ya está en curso.", { ip })))) return
    setDisconnecting(ip)
    try {
      const result = await api.disconnectClient(ip)
      showToast(result.message)
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    } finally {
      setDisconnecting('')
    }
  }

  const loadLogs = useCallback(() => {
    setLoading(true)
    api.getLogs({
      limit, offset,
      user: fUser || undefined,
      status: fStatus ? Number(fStatus) : undefined,
      domain: fDomain || undefined,
      denied: fDenied,
    }).then(data => {
      setEntries(data.entries)
      setTotal(data.total)
      setHasMore(!!data.has_more)
      setTruncated(!!data.truncated)
    }).catch(e => showToast(e.message, 'error')).finally(() => setLoading(false))
  }, [offset, fUser, fStatus, fDomain, fDenied])

  const cargarActivas = useCallback(() => {
    api.getActiveConnections()
      .then((r: any) => setIpsActivas(r.error ? null : new Set<string>((r.clientes || []).filter((c: any) => c.conexiones_activas > 0).map((c: any) => c.address))))
      .catch(() => setIpsActivas(null))
  }, [])

  const loadStats = useCallback(() => {
    api.getLogStats().then(setStats).catch(() => {})
  }, [])

  useEffect(() => { loadLogs() }, [loadLogs])
  useEffect(() => { cargarActivas() }, [cargarActivas, entries])
  // Las opciones de los filtros no cambian cada 5 s: se piden una sola vez.
  useEffect(() => { loadStats() }, [loadStats])

  useEffect(() => {
    if (!autoRefresh) return
    const id = setInterval(siVisible(() => { loadLogs() }), 5000)
    return () => clearInterval(id)
  }, [autoRefresh, loadLogs])

  // Extensión y nombre por formato: cada uno apunta a una audiencia distinta
  // (hoja de cálculo, ingesta en un SIEM/ELK/Splunk, o una herramienta ya
  // hecha para el log nativo de Squid, como AWStats o SARG).
  const EXPORT_EXT: Record<typeof exportFormat, string> = { csv: 'csv', ndjson: 'ndjson', raw: 'log' }

  const { descargando, descargar, etiqueta: etiquetaDescarga } = useDescarga(showToast)

  const handleExport = () => {
    const url = api.exportLogs({
      format: exportFormat,
      user: fUser || undefined, status: fStatus ? Number(fStatus) : undefined,
      domain: fDomain || undefined, denied: fDenied,
    })
    descargar(
      url,
      `squid-logs-${new Date().toISOString().slice(0, 19).replace(/:/g, '')}.${EXPORT_EXT[exportFormat]}`,
      `Logs exportados (${exportFormat.toUpperCase()})`,
    )
  }

  const handleResetFilters = () => {
    setFUser(''); setFStatus(''); setFDomain(''); setFDenied(false); setOffset(0)
  }

  // Solo bloquea con el spinner la primera carga -antes esta página no
  // mostraba ningún indicador (`loading` se guardaba pero nunca se leía) y la
  // tabla arrancaba vacía sin explicación durante ese primer instante. Los
  // refrescos posteriores (auto-actualizar, cambiar de filtro) no deben
  // tapar la tabla: siguen mostrando lo último cargado mientras llega lo nuevo.
  if (loading && entries.length === 0) return <LoadingState />

  return (
    <div className="p-6 md:p-7">
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold" style={{ color: '#0A2C48' }}>{traducir("Logs de Squid")}</h1>
        <div className="flex items-center gap-4">
          {autoRefresh && (
            <span className="flex items-center gap-1 text-xs text-ok">
              <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse"></span>{traducir("EN VIVO")}</span>
          )}
          <label className="flex items-center gap-2 text-sm text-ink-2 cursor-pointer">
            <input type="checkbox" checked={autoRefresh} onChange={e => setAutoRefresh(e.target.checked)}
              className="w-4 h-4 rounded" style={{ accentColor: '#0B497C' }} />{traducir("Auto-actualizar (5s)")}</label>
          {/* Tres formatos para audiencias distintas: CSV para abrir en una
              hoja de cálculo, NDJSON para ingesta en un SIEM/ELK/Splunk (un
              objeto por línea, el estándar para eso), y el log nativo de
              Squid sin tocar, para herramientas ya hechas para ese formato
              (AWStats, SARG, el módulo Squid de Splunk/ELK). */}
          <div className="flex items-center rounded-lg overflow-hidden border border-line-soft">
            <select
              value={exportFormat}
              onChange={e => setExportFormat(e.target.value as typeof exportFormat)}
              className="text-sm px-2.5 py-2 border-0 bg-white text-ink-2 focus:outline-none"
              title={traducir("Formato de exportación")}
            >
              <option value="csv">CSV</option>
              <option value="ndjson">{traducir("NDJSON (SIEM / ELK / Splunk)")}</option>
              <option value="raw">{traducir("Log nativo de Squid (.log)")}</option>
            </select>
            <button onClick={handleExport} disabled={descargando}
              className="px-4 py-2 text-white text-sm font-medium inline-flex items-center gap-1.5 h-full disabled:opacity-70"
              style={{ backgroundColor: '#0B497C' }}>
              {descargando ? <IconSpinner className="w-4 h-4 animate-spin" /> : <IconDownload className="w-4 h-4" />}
              {descargando ? etiquetaDescarga : traducir("Exportar")}</button>
          </div>
        </div>
      </div>

      {/* Filtros */}
      <div className="card p-4 mb-6">
        <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
          <div>
            <label htmlFor="logs-filter-user" className="block text-xs font-medium text-ink-3 mb-1">{traducir("Usuario")}</label>
            <select id="logs-filter-user" value={fUser} onChange={e => { setFUser(e.target.value); setOffset(0) }}
              className="input text-sm">
              <option value="">{traducir("Todos")}</option>
              {stats?.users.map(u => <option key={u} value={u}>{u}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="logs-filter-status" className="block text-xs font-medium text-ink-3 mb-1">{traducir("Estado HTTP")}</label>
            <select id="logs-filter-status" value={fStatus} onChange={e => { setFStatus(e.target.value); setOffset(0) }}
              className="input text-sm">
              <option value="">{traducir("Todos")}</option>
              {stats?.statuses.map(s => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="logs-filter-domain" className="block text-xs font-medium text-ink-3 mb-1">{traducir("Dominio")}</label>
            <input id="logs-filter-domain" type="text" value={fDomain} placeholder={traducir("ej: youtube.com")}
              onChange={e => { setFDomain(e.target.value); setOffset(0) }}
              className="input text-sm" />
          </div>
          <div className="flex items-end">
            <label className="flex items-center gap-2 text-sm text-ink-2 cursor-pointer">
              <input type="checkbox" checked={fDenied} onChange={e => { setFDenied(e.target.checked); setOffset(0) }}
                className="w-4 h-4 rounded" style={{ accentColor: '#dc2626' }} />{traducir("Solo bloqueados")}</label>
          </div>
          <div className="flex items-end">
            <button onClick={handleResetFilters}
              className="input text-sm text-ink-2 hover:bg-brand-50">{traducir("Limpiar filtros")}</button>
          </div>
        </div>
      </div>

      {/* Resumen. Los dos números vienen de dos lecturas EN VIVO independientes
          del access.log (una para los filtros, otra para la tabla), tomadas en
          instantes distintos sobre un archivo que sigue creciendo mientras
          tanto — así que pueden no coincidir exactamente entre sí, y el de la
          derecha puede incluso superar al de la izquierda un instante. No es
          que "filtradas" sea un subconjunto roto de "total": son dos conteos
          en vivo, no una foto fija. */}
      {stats && (
        <div className="flex gap-4 mb-6 text-sm">
          <div className="bg-white rounded-lg border border-line-soft px-4 py-2">
            <span className="text-ink-3">{traducir("Peticiones en las últimas 24 h:")} </span>
            <span className="font-bold text-ink">{stats.total_entries}</span>
          </div>
          <div className="bg-white rounded-lg border border-line-soft px-4 py-2">
            <span className="text-ink-3">{traducir("Coinciden con el filtro:")}</span>
            <span className="font-bold text-ink">{total}{hasMore ? '+' : ''}</span>
          </div>
        </div>
      )}

      {/* Tabla de logs */}
      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="table-panel">
            <thead className="bg-brand-50 border-b border-line-soft sticky top-0">
              <tr>
                <th className="text-left px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Hora")}</th>
                <th className="text-left px-4 py-2 text-xs font-medium text-ink-3 uppercase">IP</th>
                <th className="text-left px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Usuario")}</th>
                <th className="text-left px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Método")}</th>
                <th className="text-left px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Dominio")}</th>
                <th className="text-left px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Estado")}</th>
                <th className="text-right px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Bytes")}</th>
                <th className="text-right px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Tiempo")}</th>
                <th className="text-right px-4 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Acciones")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-50">
              {entries.map((e, i) => (
                <tr key={i} className={`hover:bg-brand-50 ${e.denied ? 'bg-red-50/40' : ''}`}>
                  <td className="px-4 py-2 text-xs text-ink-3 font-mono whitespace-nowrap">{e.time}</td>
                  <td className="px-4 py-2 text-xs font-mono text-ink-2">{e.client_ip}</td>
                  <td className="px-4 py-2 text-xs font-medium">{e.user}</td>
                  <td className="px-4 py-2 text-xs font-mono text-ink-2">{e.method}</td>
                  <td className="px-4 py-2 text-xs font-mono text-ink-2 max-w-xs truncate" title={e.url}>{e.domain}</td>
                  <td className="px-4 py-2">
                    <span className={`px-2 py-0.5 text-xs font-medium rounded-full ${statusColor(e.status)}`}>{e.status}</span>
                  </td>
                  <td className="px-4 py-2 text-right text-xs font-mono text-ink-3">{formatBytes(e.bytes)}</td>
                  <td className="px-4 py-2 text-right text-xs font-mono text-ink-3">{e.elapsed_ms}ms</td>
                  <td className="px-4 py-2 text-right">
                    {ipsActivas === null || ipsActivas.has(e.client_ip) ? (
                      <button onClick={() => handleDisconnect(e.client_ip)} disabled={disconnecting === e.client_ip}
                        className="btn-icon btn-icon-danger"
                        title={traducir("Termina las conexiones que este cliente tenga abiertas ahora mismo -no le bloquea el acceso futuro")}
                        aria-label={traducir('Terminar conexión')}>
                        {disconnecting === e.client_ip ? <IconSpinner className="animate-spin" /> : <IconStop />}
                      </button>
                    ) : (
                      <span className="text-xs text-ink-3" title={traducir("Este cliente no tiene ninguna conexión abierta ahora mismo")}>{traducir("Sin conexión activa")}</span>
                    )}
                  </td>
                </tr>
              ))}
              {entries.length === 0 && (
                <tr><td colSpan={9} className="px-6 py-8 text-center text-ink-3">{traducir("Sin resultados con estos filtros")}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Paginación */}
      <div className="flex items-center justify-between mt-4 text-sm">
        <span className="text-ink-3">{total === 0 ? traducir("Sin resultados") : `${offset + 1}–${offset + entries.length}`}{hasMore ? ` ${traducir("(hay más)")}` : ''}{truncated && !hasMore ? ` · ${traducir("búsqueda acotada: afiná el filtro para ver más")}` : ''}</span>
        <div className="flex gap-2">
          <button onClick={() => setOffset(Math.max(0, offset - limit))} disabled={offset === 0}
            className="px-3 py-1.5 border border-line rounded-lg disabled:opacity-40 hover:bg-brand-50 inline-flex items-center gap-1.5"><IconChevronLeft className="w-3.5 h-3.5" />{traducir("Anterior")}</button>
          <button onClick={() => setOffset(offset + limit)} disabled={!hasMore}
            className="px-3 py-1.5 border border-line rounded-lg disabled:opacity-40 hover:bg-brand-50 inline-flex items-center gap-1.5">Siguiente<IconChevronRight className="w-3.5 h-3.5" /></button>
        </div>
      </div>

      <ToastContainer />
    </div>
  )
}