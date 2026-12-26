import { traducir } from '../../i18n'
import { IconInfo } from '../../components/Icons'
import { formatNumber } from '../../utils/format'
import { monotonePath } from '../../utils/chart'

export interface TimelinePoint {
  time: string
  timestamp: number
  rx_bytes: number
  tx_bytes: number
  total_bytes: number
  requests: number
  denied: number
  connections: number
  mem_percent: number
  cache_hit_ratio: number | null
}

export interface DashboardData {
  traffic: {
    rx_bytes_per_second: number
    tx_bytes_per_second: number
    total_bytes_per_second: number
    rx_avg_60s: number
    tx_avg_60s: number
    rx_total: number
    tx_total: number
    total_requests_60s: number
    denied_requests_60s: number
    requests_per_minute: number
    http_codes: { '2xx': number; '3xx': number; '4xx': number; '5xx': number; 'other': number }
    active_ips: string[]
    active_users: string[]
    active_users_detalle: { user: string; conectado_desde_segundos: number }[]
    cache_hits: number
    cache_misses: number
    cache_hit_ratio: number | null
    cache_bytes_saved: number
    latency_avg_ms: number | null
    latency_p50_ms: number | null
    latency_p95_ms: number | null
  }
  top_users: { user: string; bytes: number; requests: number }[]
  top_domains: { domain: string; requests: number; bytes: number }[]
  top_blocked: { domain: string; requests: number; bytes: number }[]
  ips_compartidas: { ip: string; usuarios: string[]; requests: number; primera_vez?: number; ultima_vez?: number }[]
  system: {
    cpu: { percent: number; load_1?: number; load_5?: number; load_15?: number }
    memory: { total: number; used: number; percent: number }
    disk: { total: number; used: number; free: number; percent: number }
    swap: { total: number; used: number; free: number; percent: number }
  }
  timeline: TimelinePoint[]
  connections: {
    time: string; ip: string; user: string; method: string
    domain: string; status: number; bytes: number; denied: boolean
  }[]
  squid_uptime: number | null
  quotas_en_riesgo: number
  total_proxy_users: number
}

// monotonePath/niceCeilBytes se movieron a utils/chart.ts: Tendencias.tsx
// los necesita igual, y una segunda copia se hubiera podido desincronizar.

/** Tooltip de información: icono ℹ que muestra un texto al pasar el mouse.
 *  `position` controla si el tooltip aparece arriba o abajo del icono:
 *  las tarjetas de la fila superior están pegadas al borde del área de
 *  contenido, así que un tooltip hacia arriba se corta fuera de pantalla. */
export function InfoTip({ text, position = 'top' }: { text: string; position?: 'top' | 'bottom' }) {
  const posClass = position === 'bottom'
    ? 'top-full mt-1.5'
    : 'bottom-full mb-1.5'
  return (
    <span className="relative inline-flex items-center group">
      <IconInfo className="w-3.5 h-3.5 text-ink-3 opacity-60 hover:opacity-100 cursor-help" />
      <span className={`absolute right-0 ${posClass} hidden group-hover:block
                       bg-brand-900 text-white text-xs px-3 py-2 rounded-lg
                       whitespace-normal shadow-lg z-30 pointer-events-none`}
            style={{ maxWidth: '280px', minWidth: '160px' }}>
        {text}
      </span>
    </span>
  )
}

/**
 * Mini gráfico de tendencia para las tarjetas de resumen.
 *
 * El valor instantáneo por sí solo no dice si el número viene subiendo,
 * bajando o lleva plano un rato; esta silueta es la que aporta ese contexto.
 */
export function Sparkline({ values, color }: { values: number[]; color: string }) {
  if (values.length < 2) {
    return <div className="h-9 flex items-end text-[11px] text-ink-3">{traducir("Recogiendo datos…")}</div>
  }

  const max = Math.max(...values)
  const min = Math.min(...values)
  const range = max - min || 1
  const step = 100 / (values.length - 1)
  const points = values.map((v, i): [number, number] => [i * step, 100 - ((v - min) / range) * 92 - 4])
  const line = monotonePath(points)
  const area = `${line} L100,100 L0,100 Z`
  const gradId = `spark-${color.replace(/[^a-zA-Z0-9]/g, '')}`

  return (
    <svg className="w-full h-9" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.28" />
          <stop offset="100%" stopColor={color} stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#${gradId})`} />
      <path d={line} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke"
            strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

/** Indicador circular con múltiples segmentos, mismo estilo visual que Gauge.
 *  Mismas dimensiones (116px), mismo strokeWidth (9), misma tipografía y
 *  disposición del centro (icono + valor + label) y el detail debajo.
 *  La única diferencia: en vez de un arco de un color, varios arcos
 *  proporcionales cada uno con su color. Pensado para "Salud de las
 *  peticiones" — así coincide visualmente con CPU/RAM/Disco/SWAP. */
export function MultiGauge({ segments, total, label, detail, Icon }: {
  segments: { count: number; color: string }[]
  total: number
  label: string
  detail: string
  Icon: (p: { className?: string }) => JSX.Element
}) {
  const size = 100
  const stroke = 9
  const radius = (size - stroke) / 2
  const circumference = 2 * Math.PI * radius
  let offset = 0

  return (
    <div className="flex flex-col items-center">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} style={{ transform: 'rotate(-90deg)' }}>
          <circle cx={size / 2} cy={size / 2} r={radius} fill="none"
                  stroke="var(--line-soft)" strokeWidth={stroke} />
          {total > 0 && segments.map((seg, i) => {
            if (seg.count === 0) return null
            const pct = seg.count / total
            const dash = pct * circumference
            const el = (
              <circle key={i} cx={size / 2} cy={size / 2} r={radius} fill="none"
                      stroke={seg.color} strokeWidth={stroke} strokeLinecap="round"
                      strokeDasharray={`${dash} ${circumference - dash}`}
                      strokeDashoffset={-offset}
                      style={{ transition: 'stroke-dasharray .6s ease' }} />
            )
            offset += dash
            return el
          })}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-0.5">
          <span className="stat-icon" style={{ width: 22, height: 22 }}><Icon /></span>
          <span className="text-lg font-extrabold leading-none tabular" style={{ color: 'var(--ink)' }}>
            {formatNumber(total)}
          </span>
          <span className="text-[10px] font-semibold text-ink-3">{label}</span>
        </div>
      </div>
      {detail && <span className="text-[11px] text-ink-3 mt-2 tabular">{detail}</span>}
    </div>
  )
}

/** Umbral de color para un porcentaje de uso de sistema (CPU/RAM/Disco/SWAP):
 * por encima de cierto uso el número deja de ser un dato neutro y pasa a ser
 * un aviso -antes un 97% de disco se veía exactamente igual que un 10%, sin
 * ninguna señal de que hiciera falta mirarlo. */
export function sysColor(pct: number): string {
  if (pct >= 90) return 'var(--danger)'
  if (pct >= 75) return 'var(--warn)'
  return 'var(--ink-2)'
}

/** Una métrica de sistema del header (icono + valor + etiqueta), coloreada
 * según sysColor -antes era JSX repetido 4 veces (CPU/RAM/Disco/SWAP) sin
 * ningún umbral; sacarla a una función evita que el umbral se aplique
 * distinto en una de las cuatro por copiar y pegar mal. */
export function SysMetric({ Icon, pct, label }: {
  Icon: (p: { className?: string }) => JSX.Element; pct: number; label: string
}) {
  return (
    <span className="flex items-center gap-1" style={{ color: sysColor(pct) }}>
      <Icon className="w-3.5 h-3.5" />
      <span className="font-bold tabular">{pct}%</span>
      <span className="text-[10px]">{label}</span>
    </span>
  )
}

/** "Conectado desde hace X" de una fila de Usuarios conectados ahora -mismas
 * claves de traducción que ya usa el eje temporal del gráfico de tráfico,
 * para no duplicar "hace N segundos/minutos" con otra redacción. */
export function formatDesde(segundos: number): string {
  if (segundos < 60) return traducir("Hace {n} s", { n: Math.round(segundos) })
  const min = Math.round(segundos / 60)
  if (min < 60) return traducir("Hace {n} min", { n: min })
  const h = Math.floor(min / 60)
  return traducir("Hace {n}h {m}m", { n: h, m: min % 60 })
}

/** Etiqueta flotante sobre el borde superior de un aviso, identificando de
 * qué tipo es la notificación (Squid caído, anomalías) -antes las dos
 * decían "Nuevo" sin distinguir "esto es solo informativo" de "esto es
 * serio y hay que mirarlo ya". El color (`tone`) es lo que marca esa
 * diferencia: "danger" para lo urgente, "warn" para lo que conviene
 * revisar pronto.
 *
 * Se probó -y se descartó- usar la misma etiqueta como reemplazo del
 * <h3> en las 13 tarjetas de contenido del dashboard: con una sola
 * tarjeta se notaba, pero con todas repitiendo el mismo chip azul dejaba
 * de leerse como una señal y competía con los datos en vez de acompañarlos
 * -exactamente lo que se quería evitar (priorizar el gráfico sobre el
 * texto). El tono "brand" queda definido por si en el futuro hace falta
 * para otro aviso informativo, pero ninguna tarjeta de contenido debería
 * volver a usar este componente. */
export function CardBadge({ text, tone = 'brand' }: { text: string; tone?: 'brand' | 'danger' | 'warn' }) {
  const estilo = {
    brand: { bg: 'var(--brand-700)', sombra: 'rgba(11,73,124,.6)' },
    danger: { bg: 'var(--danger)', sombra: 'rgba(192,57,47,.6)' },
    warn: { bg: 'var(--warn)', sombra: 'rgba(224,160,54,.6)' },
  }[tone]
  return (
    <span
      className="absolute -top-2 left-3 px-2 py-0.5 rounded-full text-[9px] font-extrabold uppercase tracking-wide text-white whitespace-nowrap z-10"
      style={{ background: estilo.bg, boxShadow: `0 2px 6px -2px ${estilo.sombra}` }}
    >
      {text}
    </span>
  )
}

/** Formatea segundos de uptime como "Xd Yh Zm" o "Yh Zm" o "Zm". */
export function formatUptime(segundos: number | null | undefined): string {
  if (segundos == null || segundos < 0) return '—'
  const d = Math.floor(segundos / 86400)
  const h = Math.floor((segundos % 86400) / 3600)
  const m = Math.floor((segundos % 3600) / 60)
  if (d > 0) return `${d}d ${h}h ${m}m`
  if (h > 0) return `${h}h ${m}m`
  return `${m}m`
}

// Caché de "arranque instantáneo": el primer montaje del Dashboard (entrar
// recién logueado, o recargar la página) esperaba a que resolvieran 5+
// pedidos en paralelo -tráfico, tops, IPs compartidas...- mostrando una
// pantalla de carga vacía mientras tanto, aunque un segundo antes ya
// hubiera estado viendo datos frescos. sessionStorage (por pestaña, se
// pierde al cerrarla -no localStorage: son métricas de tráfico, no algo
// que valga la pena conservar días) guarda el último payload completo;
// se muestra de entrada mientras el pedido real corre atrás, con el mismo
// aviso de "no se pudo actualizar, mostrando lo último conocido" que ya
// existía para un refresco fallido -acá cubre además "esto puede tener
// hasta unos segundos, todavía no llegó la respuesta nueva".
export const CLAVE_CACHE_DASHBOARD = 'dashboard.cache.v1'

export function leerCacheDashboard(): DashboardData | null {
  try {
    const crudo = sessionStorage.getItem(CLAVE_CACHE_DASHBOARD)
    return crudo ? (JSON.parse(crudo) as DashboardData) : null
  } catch {
    return null
  }
}

export function guardarCacheDashboard(d: DashboardData) {
  try {
    sessionStorage.setItem(CLAVE_CACHE_DASHBOARD, JSON.stringify(d))
  } catch {
    // Cuota llena o modo privado: no es crítico, solo se pierde el
    // arranque instantáneo la próxima vez.
  }
}
