import { siVisible } from '../utils/visible'
import { traducir } from '../i18n'
import { useState, useEffect, useLayoutEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import { IconActivity, IconAlert, IconBackup, IconBolt, IconCheck, IconClose, IconUsers, IconRefresh, IconSearch, IconCrown, IconChevronRight } from '../components/Icons'
import { api, canWrite } from '../api/client'
import { useToast } from '../components/Toast'
import { LoadingState, ErrorState } from '../components/AsyncState'
import { formatBytes, formatRate } from '../utils/format'
import { monotonePath, niceCeilBytes, formatearEtiquetaGranularidad, formatearFechaCompletaGranularidad, type Granularidad } from '../utils/chart'
import { LineAreaChart } from '../components/LineAreaChart'
import { TimelinePoint, DashboardData, InfoTip, SysMetric, formatDesde, CardBadge, formatUptime, leerCacheDashboard, guardarCacheDashboard } from './dashboard/partes'
import { TopListas } from './dashboard/TopListas'
import { TarjetasPrincipales } from './dashboard/Tarjetas'
import { mensajeError } from '../utils/errores'

export default function Dashboard() {
  const [data, setData] = useState<DashboardData | null>(() => leerCacheDashboard())
  const [loading, setLoading] = useState(() => leerCacheDashboard() === null)
  const [loadError, setLoadError] = useState(false)
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [userSort, setUserSort] = useState<'bytes' | 'requests'>('bytes')
  const [domainSort, setDomainSort] = useState<'bytes' | 'requests'>('requests')
  const [squidStatus, setSquidStatus] = useState<{ running: boolean } | null>(null)
  const [startingSquid, setStartingSquid] = useState(false)
  const [anomalias, setAnomalias] = useState<{ ts: number; asunto: string; mensaje: string }[]>([])
  const [anomaliaCerrada, setAnomaliaCerrada] = useState(false)
  const [buscarConectado, setBuscarConectado] = useState('')
  // "Tráfico de red en tiempo real": 'vivo' es el comportamiento de
  // siempre (bajada/subida separadas, buffer de 5 min en memoria). Para un
  // rango más largo no hay bajada/subida por separado guardada en ningún
  // lado -Squid no registra el tamaño de subida en el access.log por
  // defecto, así que ahí solo se puede mostrar el TOTAL (mismo dato que ya
  // usa Panorama en "Volumen de tráfico").
  const [rangoTrafico, setRangoTrafico] = useState<'vivo' | '24h' | '7d' | '30d'>('vivo')
  const [volumenHistorico, setVolumenHistorico] = useState<{ granularidad: Granularidad; puntos: { timestamp: number; bytes: number; requests: number }[] } | null>(null)
  const [volumenLoading, setVolumenLoading] = useState(false)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  // "Usuarios conectados ahora" toma este alto por JS, no por CSS: el
  // pedido explícito es que "Tráfico" NUNCA crezca para igualar a la otra
  // -manda su propio contenido, punto- y que sea la tarjeta de usuarios la
  // que se ajuste a lo que mida esa. Un stretch de flexbox no alcanza para
  // eso: iguala a la más alta de las dos, sea cual sea -si el contenido de
  // Usuarios fuera más alto, terminaría estirando a Tráfico también, justo
  // lo que no se quiere. Midiendo el alto real de Tráfico y aplicándoselo
  // directo a la otra tarjeta, manda una sola punta, siempre la misma.
  const trafficCardRef = useRef<HTMLDivElement>(null)
  const [trafficCardHeight, setTrafficCardHeight] = useState<number | null>(null)
  const listaConectadosRef = useRef<HTMLDivElement>(null)
  const [listaConectadosHeight, setListaConectadosHeight] = useState<number | null>(null)
  const { showToast, ToastContainer } = useToast()

  const loadData = () => {
    // Las métricas en vivo (tráfico, peticiones, conexiones, caché, sistema,
    // salud) salen del dashboard unificado, que lee los últimos 60s del
    // access.log y el buffer de network stats. Los rankings TOP, en cambio,
    // son acumulativos: con 60s casi siempre salen vacíos o con un único
    // registro. Por eso se piden SIEMPRE sobre las últimas 24h, sin selector
    // de tiempo que confunda -cada métrica usa la ventana que le conviene.
    Promise.all([
      api.getDashboard(),
      api.getTopUsers(6, '24h', 'bytes'),
      api.getTopDomains(10, false, '24h', domainSort),
      api.getTopDomains(10, true, '24h'),
      api.getIpsCompartidas(4, '24h'),
    ]).then(([dash, users, domains, blocked, compartidas]) => {
      const nuevo = {
        ...dash,
        top_users: users,
        top_domains: domains,
        top_blocked: blocked,
        ips_compartidas: compartidas,
      }
      setData(nuevo)
      guardarCacheDashboard(nuevo)
      setLoadError(false)
    }).catch(e => {
      // Sin esto, un fallo (sesión vencida, red caída, timeout) dejaba
      // `data` en null para siempre: la pantalla se quedaba en "Cargando
      // métricas..." sin ningún aviso -solo se veía en la consola.
      console.error(e)
      setLoadError(true)
    }).finally(() => setLoading(false))
    // Estado real del servicio (systemctl/contenedor), no algo que se pueda
    // inferir de las métricas: el access.log puede seguir teniendo tráfico
    // "viejo" un rato después de que Squid se cae, así que solo esto dice de
    // verdad si está corriendo ahora mismo.
    api.getSquidStatus().then(setSquidStatus).catch(() => {})
    // Anomalías ya notificadas por email/Telegram (ver anomaly_service.py):
    // esto es para que se vean también acá, para quien no tiene esos canales
    // configurados o no los revisa.
    api.getAnomaliasRecientes(24, 5).then(setAnomalias).catch(() => {})
  }

  // "Ya la vi": mismo patrón que las alertas de nodos de Panel Central -se
  // guarda el timestamp de la anomalía más nueva vista, por localStorage
  // (por-navegador, sin problema si falla); si aparece una anomalía más
  // nueva después de cerrarlo, vuelve a mostrarse sola.
  const CLAVE_ANOMALIAS_VISTAS = 'dashboard.anomaliasVistasHasta'

  useEffect(() => {
    if (anomalias.length === 0) return
    try {
      const vistoHasta = Number(localStorage.getItem(CLAVE_ANOMALIAS_VISTAS) || 0)
      setAnomaliaCerrada(anomalias[0].ts <= vistoHasta)
    } catch {
      setAnomaliaCerrada(false)
    }
  }, [anomalias])

  const cerrarAlertaAnomalias = () => {
    setAnomaliaCerrada(true)
    try { localStorage.setItem(CLAVE_ANOMALIAS_VISTAS, String(anomalias[0]?.ts ?? Date.now() / 1000)) } catch { /* per-viewer only */ }
  }

  const handleStartSquid = async () => {
    setStartingSquid(true)
    try {
      const result = await api.startSquid()
      showToast(result.message, result.ok ? 'success' : 'warning')
    } catch (e) {
      showToast(mensajeError(e), 'error')
    } finally {
      setStartingSquid(false)
      loadData()
    }
  }

  useEffect(() => {
    const el = trafficCardRef.current
    if (!el) return
    // getBoundingClientRect(), no entries[0].contentRect: contentRect mide
    // solo el área de contenido, SIN el padding (p-6) ni el borde -con eso,
    // la tarjeta de al lado quedaba más baja que "Tráfico" en vez de
    // igualarla de verdad.
    const ro = new ResizeObserver(() => {
      setTrafficCardHeight(el.getBoundingClientRect().height)
    })
    ro.observe(el)
    return () => ro.disconnect()
    // !!data (no `data`) a propósito: `data` cambia de referencia en CADA
    // sondeo de 5s, así que dependiendo de eso este efecto desconectaría y
    // reconectaría el observer sin necesidad en cada refresco. rangoTrafico
    // sí importa: cambiar a un rango histórico cambia el contenido visible
    // (leyenda, nota al pie) y por lo tanto el alto real de la tarjeta.
  }, [!!data, rangoTrafico])

  // Cuántas filas de "Usuarios conectados ahora" entran sin desbordar: se
  // mide el alto REAL disponible para la lista, en vez de calcularlo
  // restando constantes aproximadas -eso dejaba espacio en blanco cada vez
  // que el alto real de esos elementos no coincidía con lo estimado (ver
  // reporte del usuario, 2026-09-28).
  //
  // useLayoutEffect (no un ResizeObserver) a propósito: el contenedor de la
  // lista es un hijo flex-1 dentro de una tarjeta de alto fijo
  // (trafficCardHeight) -su tamaño real queda determinado por el reparto de
  // flexbox apenas se aplica ese alto, INDEPENDIENTEMENTE de cuántas filas
  // haya adentro en ese momento. Medirlo con un ResizeObserver corría el
  // riesgo de una sola medición temprana (con la tarjeta todavía sin alto
  // fijo, achicada a su contenido) que después nunca se repetía si el
  // tamaño del contenedor no volvía a cambiar -dejando trabado un número de
  // filas mucho menor al real (se vio en vivo: solo 3 de 13 cabían, sobraba
  // media tarjeta vacía). Midiendo en cambio en un useLayoutEffect atado a
  // trafficCardHeight, la lectura ocurre siempre DESPUÉS de que React ya
  // aplicó el alto fijo al DOM y ANTES de pintar, así que ya ve el tamaño
  // final -sin importar cuántas filas se hayan renderizado hasta ahora.
  // OJO: a propósito NO hay un ResizeObserver acá además de este
  // useLayoutEffect -se probó agregar uno "de refuerzo" sobre este mismo
  // contenedor (listaConectadosRef) y causó un ciclo: medir cambia
  // filasQueEntran, eso cambia cuántas filas hay adentro, el navegador
  // vuelve a disparar el resize del contenedor, se mide de nuevo... el
  // resultado se sintió como la página "mareada"/trabada (reportado en
  // vivo, 2026-09-28). Este efecto es seguro porque depende de
  // trafficCardHeight, que Usuarios nunca modifica (la relación es
  // estrictamente unidireccional) -no hay forma de que se retroalimente.
  useLayoutEffect(() => {
    const el = listaConectadosRef.current
    if (!el || trafficCardHeight == null) return
    setListaConectadosHeight(el.getBoundingClientRect().height)
  }, [trafficCardHeight])

  useEffect(() => {
    loadData()
    if (autoRefresh) {
      intervalRef.current = setInterval(siVisible(loadData), 5000)
    }
    return () => { if (intervalRef.current) clearInterval(intervalRef.current) }
    // domainSort entra a propósito: igual que top_users ya hace con su
    // propio sort_by, cambiar el orden pide de nuevo al backend en vez de
    // reordenar en el cliente la misma lista de 10 -si no, un dominio con
    // pocas peticiones pero muchos bytes (una descarga grande) seguía
    // invisible porque nunca llegó a estar entre los 10 por peticiones.
  }, [autoRefresh, domainSort])

  // Volumen histórico (24h/semana/mes) para "Tráfico de red en tiempo
  // real": solo se pide cuando el admin elige un rango que no es 'vivo'
  // -evita una llamada de más en el caso común (dashboard recién abierto,
  // rango en vivo). 60s de intervalo alcanza: a diferencia del tráfico en
  // vivo, acá cada balde ya es de minutos/horas/días, no tiene sentido
  // refrescar cada 5s.
  useEffect(() => {
    if (rangoTrafico === 'vivo') { setVolumenHistorico(null); return }
    let cancelado = false
    const cargar = () => {
      setVolumenLoading(true)
      api.getVolumenPorPeriodo(rangoTrafico).then(r => {
        if (!cancelado) setVolumenHistorico(r)
      }).finally(() => { if (!cancelado) setVolumenLoading(false) })
    }
    cargar()
    const interval = setInterval(siVisible(cargar), 60000)
    return () => { cancelado = true; clearInterval(interval) }
  }, [rangoTrafico])

  if (loading) return <LoadingState text={traducir("Cargando métricas...")} />
  if (!data) return <ErrorState text={traducir("No se pudieron cargar las métricas del panel. Revisá la conexión o volvé a intentar.")} onRetry={loadData} />

  const t = data.traffic
  const s = data.system
  const timeline = data.timeline
  // Tope del eje redondeado, y nunca por debajo de 1 KB/s: con el proxy en
  // reposo la escala se calculaba sobre unos pocos bytes y las marcas salían
  // con cifras como "887.3 B/s", que no dicen nada.
  const maxBytes = niceCeilBytes(Math.max(...timeline.map(p => p.total_bytes), 0))

  // Series para los mini gráficos de las tarjetas de resumen.
  const sparkTraffic = timeline.map(p => p.total_bytes)
  const sparkRequests = timeline.map(p => p.requests)
  const sparkConnections = timeline.map(p => p.connections)

  // Lista de "Usuarios conectados ahora": active_users_detalle no siempre
  // trae a TODOS los de active_users (el tracking en memoria de
  // metrics_service recién arranca a contar desde que el dashboard empieza
  // a sondear a alguien -ver _actualizar_conectados), así que a los que
  // todavía no tienen detalle se los agrega igual, sin tiempo ("Recién").
  // Del más reciente al más antiguo (el backend los da al revés, para otro
  // uso): los que no tienen detalle todavía son, por definición, los más
  // nuevos -van primero-, y el resto ordenado ascendente por segundos
  // conectado (menos segundos = se conectó hace menos rato).
  const conectadosDetalle = [
    ...t.active_users
      .filter(u => !t.active_users_detalle.some(d => d.user === u))
      .map(user => ({ user, conectado_desde_segundos: null as number | null })),
    ...[...t.active_users_detalle].sort((a, b) => a.conectado_desde_segundos - b.conectado_desde_segundos),
  ]
  const filtroConectados = buscarConectado.trim().toLowerCase()
  const conectadosFiltrados = filtroConectados
    ? conectadosDetalle.filter(d => d.user.toLowerCase().includes(filtroConectados))
    : conectadosDetalle

  // Cuántas filas entran sin desbordar: se usa el alto REAL medido del
  // contenedor de la lista (listaConectadosHeight, ver ResizeObserver más
  // arriba), no una resta de constantes aproximadas -así el resultado es
  // exacto sin importar cuánto midan en verdad el encabezado, la barra de
  // ocupación o el buscador en cada resolución. "Lo que no entra, con un
  // aviso de que hay más" en vez de una barra de desplazamiento -que acá
  // afeaba la tarjeta más que ayudaba.
  // 32 (no 38 como antes): el avatar mide 24px, con eso sobra margen para
  // centrarlo bien -y una fila más chica deja menos "resto sin usar" cada
  // vez que listaConectadosHeight no es un múltiplo exacto del alto de
  // fila (con floor(), lo que sobra es siempre MENOS de un alto de fila:
  // cuanto más chica la fila, más chico ese resto).
  const ALTO_FILA_CONECTADO = 32
  const filasQueEntran = listaConectadosHeight
    ? Math.max(1, Math.floor(listaConectadosHeight / ALTO_FILA_CONECTADO))
    : 6
  const hayMasSinBuscar = !filtroConectados && conectadosDetalle.length > filasQueEntran
  // Antes se mostraban filasQueEntran-1 (se reservaba una fila para el
  // aviso "+N más", que en ese momento vivía DENTRO de la lista, como una
  // línea más al pie). Ese aviso se mudó al encabezado de la tarjeta (ver
  // el Link "+N más — ver todos" más abajo, dentro del header) y acá quedó
  // el -1 sin sacar: reservaba una fila entera de más, vacía, cada vez que
  // sobraban usuarios -exactamente el espacio en blanco reportado en vivo
  // varias veces, 2026-09-28 (confirmado con el inspector del navegador:
  // el contenedor medía 237.5px, entraban 7 filas de 32px, pero solo se
  // mostraban 6). Ahora se usan las filasQueEntran completas.
  const conectadosAMostrar = filtroConectados
    ? conectadosFiltrados
    : conectadosDetalle.slice(0, filasQueEntran)
  const ocultosSinBuscar = hayMasSinBuscar ? conectadosDetalle.length - filasQueEntran : 0

  // Ocupación de cuentas habilitadas: reemplaza a la dona -misma lectura
  // ("cuántos de los habilitados están conectados ahora"), en una sola
  // línea que no compite por alto con la lista.
  const pctConectados = data.total_proxy_users > 0
    ? (t.active_users.length / data.total_proxy_users) * 100
    : 0

  // Mismo bloque en dos lugares distintos según la resolución (ver más
  // abajo, en el JSX): en lg/"Compacta" y 2xl/"Amplia" va en su propia fila
  // debajo del encabezado; en xl/"Estándar" va DENTRO del encabezado, en el
  // espacio que deja libre el ícono+título+subtítulo (que ahí se esconde,
  // reemplazado por la etiqueta del borde). Una sola definición evita
  // repetir el texto/markup dos veces.
  const bloqueOcupacion = (
    <>
      <div className="flex items-center justify-between gap-2 text-[11px] text-ink-3">
        <span className="truncate min-w-0">{traducir("Ocupación de cuentas habilitadas")}</span>
        <span className="font-bold text-ink tabular flex-none">
          {traducir("{n} de {total}", { n: t.active_users.length, total: data.total_proxy_users })}
        </span>
      </div>
      <div className="w-full h-1.5 bg-line-soft rounded-full overflow-hidden">
        <div className="h-full rounded-full" style={{ width: `${pctConectados}%`, backgroundColor: '#48B3D0', transition: 'width .6s ease' }} />
      </div>
    </>
  )

  // Quién lleva más tiempo conectado de corrido -resalta esa fila con
  // corona en todas las resoluciones; maxSegundosConectado además alimenta
  // la barra de progreso por fila (solo 2xl/"Amplia", mockup acordado
  // 2026-09-28).
  const masTiempoConectado = t.active_users_detalle.length > 0
    ? t.active_users_detalle.reduce((max, d) => d.conectado_desde_segundos > max.conectado_desde_segundos ? d : max)
    : null
  const maxSegundosConectado = masTiempoConectado?.conectado_desde_segundos || 1
  // Los tramos sin peticiones cacheables llegan como null. Dibujarlos como 0
  // se ve como una caída real a "0% de aciertos", cuando en realidad no hubo
  // nada que cachear — así que se arrastra el último valor real conocido en
  // vez de cortar a cero; solo si TODAVÍA no hay ningún dato real se usa 0.
  const sparkCache: number[] = (() => {
    let ultimo = 0
    return timeline.map(p => {
      if (p.cache_hit_ratio !== null) ultimo = p.cache_hit_ratio
      return ultimo
    })
  })()

  // Ordenación explícita del top de usuarios: antes se mostraban las dos
  // cifras sin indicar cuál mandaba en el orden.
  const sortedUsers = [...data.top_users].sort((a, b) =>
    userSort === 'bytes' ? b.bytes - a.bytes : b.requests - a.requests
  )
  const topUserValue = Math.max(
    ...sortedUsers.map(u => (userSort === 'bytes' ? u.bytes : u.requests)), 1
  )

  // Puntos del gráfico de área: el ancho de banda es una magnitud continua,
  // así que se dibuja como área y no como barras sueltas.
  //
  // La posición horizontal sale del instante de cada muestra, no de su índice:
  // las muestras se toman cuando el panel consulta, y si se espacian de forma
  // irregular repartirlas por igual desplazaría los picos en el tiempo.
  const spanStart = timeline.length ? timeline[0].timestamp : 0
  const spanEnd = timeline.length ? timeline[timeline.length - 1].timestamp : 0
  const span = spanEnd - spanStart || 1
  const xFor = (p: TimelinePoint, i: number) =>
    span > 1 ? ((p.timestamp - spanStart) / span) * 100 : (i / Math.max(timeline.length - 1, 1)) * 100

  const chartPath = (key: 'rx_bytes' | 'tx_bytes') => {
    if (timeline.length < 2) return { line: '', area: '' }
    const pts = timeline.map((p, i): [number, number] => [xFor(p, i), 100 - (p[key] / maxBytes) * 100])
    const line = monotonePath(pts)
    return { line, area: `${line} L100,100 L0,100 Z` }
  }
  const rxPath = chartPath('rx_bytes')
  const txPath = chartPath('tx_bytes')

  return (
    <div className="p-6 md:p-7">
      <ToastContainer />
      {/* Header */}
      <div className="flex items-center justify-between mb-6 flex-wrap gap-3">
        <h1 className="text-2xl font-bold" style={{ color: '#0A2C48' }}>{traducir("Dashboard")}</h1>
        <div className="flex items-center gap-3 flex-wrap">
          {/* Sistema, versión minimalista: permanente en el header, en todas
              las resoluciones -ya no existe una tarjeta "Sistema" aparte (ver
              el comentario en la fila de Tráfico, más abajo), así que este es
              el único lugar donde se muestran estos datos. Los mismos iconos
              que ya usan los gauges que tenía esa tarjeta, sin el color
              por-métrica: a este tamaño (14px) un círculo de progreso no se
              lee, así que se prioriza el número. */}
          <div className="flex items-center gap-2.5 text-ink-3 text-xs bg-line-soft border border-line rounded-full px-3 py-1.5">
            <SysMetric Icon={IconBolt} pct={s.cpu.percent} label="CPU" />
            <span className="w-px h-3.5 bg-line" />
            <SysMetric Icon={IconActivity} pct={s.memory.percent} label="RAM" />
            <span className="w-px h-3.5 bg-line" />
            <SysMetric Icon={IconBackup} pct={s.disk.percent} label={traducir("Disco")} />
            {s.swap && s.swap.total > 0 && (
              <>
                <span className="w-px h-3.5 bg-line" />
                <SysMetric Icon={IconActivity} pct={s.swap.percent} label="SWAP" />
              </>
            )}
            <span className="w-px h-3.5 bg-line" />
            <span className="flex items-center gap-1">
              <IconCheck className="w-3.5 h-3.5" />
              <span className="font-bold text-ink-2 tabular">{formatUptime(data.squid_uptime)}</span>
            </span>
          </div>

          {autoRefresh && (
            <span className="flex items-center gap-1 text-xs text-ok">
              <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse"></span>{traducir("EN VIVO")}</span>
          )}
          <label className="flex items-center gap-2 text-sm text-ink-2 cursor-pointer">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={e => setAutoRefresh(e.target.checked)}
              className="w-4 h-4 rounded"
              style={{ accentColor: '#0B497C' }}
            />{traducir("Auto-actualizar (5s)")}</label>
        </div>
      </div>

      {/* Aviso de Squid caído: el más urgente posible -si el proxy no está
          corriendo, nadie navega, sin importar qué digan las demás métricas.
          Va primero, antes que cualquier otro aviso. */}
      {squidStatus && !squidStatus.running && (
        <div className="relative card p-4 mt-2 mb-6 flex items-center gap-3 border"
             style={{ borderColor: 'var(--danger)', background: 'var(--danger-soft)' }}>
          <CardBadge text={traducir('Alerta crítica')} tone="danger" />
          <span className="stat-icon flex-none" style={{ background: 'transparent', color: 'var(--danger)' }}>
            <IconAlert />
          </span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold" style={{ color: 'var(--danger)' }}>{traducir("Squid no está respondiendo")}</p>
            <p className="text-xs text-ink-2">{traducir("El servicio del proxy está detenido: nadie puede navegar a través de él mientras tanto.")}</p>
          </div>
          {canWrite() && (
            <button
              onClick={handleStartSquid}
              disabled={startingSquid}
              className="flex-none flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold text-white transition disabled:opacity-60"
              style={{ background: 'var(--danger)' }}
            >
              <IconRefresh className="w-4 h-4" />
              {startingSquid ? traducir('Iniciando…') : traducir('Iniciar Squid')}
            </button>
          )}
        </div>
      )}

      {/* Aviso de anomalías: lo mismo que ya se manda por email/Telegram si
          esos canales están configurados (ver anomaly_service.py), para que
          también se note acá sin depender de revisar el correo.
          Cerrable: se guarda el timestamp de la más nueva vista en
          localStorage (por-navegador, no crítico si falla) igual que ya
          hace Panel Central con sus alertas de nodos -si aparece una
          anomalía más nueva después de cerrarlo, vuelve a mostrarse sola. */}
      {anomalias.length > 0 && !anomaliaCerrada && (
        <div className="relative card p-4 mt-2 mb-6 flex items-center gap-3 border"
             style={{ borderColor: 'var(--warn)', background: 'var(--warn-soft)' }}>
          <CardBadge text={traducir('Alerta de seguridad')} tone="warn" />
          <span className="stat-icon flex-none" style={{ background: 'transparent', color: 'var(--warn)' }}>
            <IconAlert />
          </span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold" style={{ color: 'var(--warn)' }}>
              {anomalias.length === 1
                ? traducir("1 anomalía detectada recientemente")
                : traducir("{n} anomalías detectadas recientemente", { n: anomalias.length })}
            </p>
            <p className="text-xs text-ink-2 truncate">
              {anomalias[0].mensaje}
              {anomalias.length > 1 && ` ${traducir("+ {n} más", { n: anomalias.length - 1 })}`}
            </p>
          </div>
          <button onClick={cerrarAlertaAnomalias} aria-label={traducir("Cerrar")}
            className="w-7 h-7 flex-none flex items-center justify-center rounded-lg text-ink-3 hover:bg-black/5 transition">
            <IconClose className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Aviso de refresco fallido: si ya había datos en pantalla, un fallo
          puntual (red, timeout) no debe tirar todo el dashboard -se sigue
          mostrando lo último conocido, solo se avisa que no es lo más
          reciente. El caso "nunca cargó" no llega acá: ese corta antes,
          ver el `if (!data)` de más arriba. */}
      {loadError && (
        <div className="card p-3 mb-6 flex items-center gap-2 border text-sm"
             style={{ borderColor: 'var(--warn)', background: 'var(--warn-soft)' }}>
          <span className="flex-none" style={{ color: 'var(--warn)' }}><IconAlert className="w-4 h-4" /></span>
          <span style={{ color: 'var(--warn)' }}>{traducir("No se pudo actualizar el panel; mostrando los últimos datos conocidos.")}</span>
        </div>
      )}

      {/* Aviso de cuotas por agotarse: solo aparece si hay alguien en esa
          situación -a diferencia de las 4 tarjetas de arriba, que siempre
          se muestran, esto ocuparía espacio en blanco la mayor parte del
          tiempo si fuera una tarjeta fija. */}
      {data.quotas_en_riesgo > 0 && (
        <Link to="/users" className="card p-4 mb-6 flex items-center gap-3 border hover:brightness-95 transition"
              style={{ borderColor: 'var(--warn)', background: 'var(--warn-soft)' }}>
          <span className="stat-icon flex-none" style={{ background: 'transparent', color: 'var(--warn)' }}>
            <IconUsers />
          </span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold" style={{ color: 'var(--warn)' }}>
              {data.quotas_en_riesgo === 1
                ? traducir("1 usuario está por agotar su cuota de navegación")
                : traducir("{n} usuarios están por agotar su cuota de navegación", { n: data.quotas_en_riesgo })}
            </p>
            <p className="text-xs text-ink-2">{traducir("Ya consumieron 80% o más de su límite del periodo. Ver en Gestión → Usuarios.")}</p>
          </div>
        </Link>
      )}

      <TarjetasPrincipales t={t} sparkTraffic={sparkTraffic} sparkRequests={sparkRequests} sparkConnections={sparkConnections} sparkCache={sparkCache} />

      {/* Tráfico de red en tiempo real + Usuarios conectados ahora, lado a
          lado. "Tráfico" manda su propio alto (nunca crece para igualar a
          la otra); "Usuarios conectados ahora" se ajusta al alto medido de
          "Tráfico" por JS (ver trafficCardHeight/ResizeObserver), con la
          lista de conectados a la izquierda y el resumen (Total en línea +
          Tiempo de conexión) a la derecha -mismo criterio que el mockup
          pedido en vivo, 2026-09-27. "Sistema" (CPU/RAM/Disco/SWAP) vive en
          el header, no acá.
          flex-wrap + min-width en cada tarjeta (no un breakpoint lg:) para
          que "al lado de la otra" no dependa de que el ancho de CONTENIDO
          (ventana menos la barra lateral) cruce justo los 1024px de lg: -en
          una laptop común, con la barra lateral ya puesta, el contenido
          puede quedar por debajo de eso aunque la ventana se vea "ancha".
          Con flex-wrap, se apilan solas únicamente si de verdad no entran
          las dos anchos mínimos lado a lado. */}
      <div className="flex flex-wrap items-start gap-4 mb-6">
      <div ref={trafficCardRef} className="card p-6 flex flex-col flex-[1.4] min-w-[420px] xl:flex-1 2xl:flex-[1.4]">
          <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
            <div className="flex items-center gap-1.5">
              <h3 className="font-medium text-ink">{traducir("Tráfico de red en tiempo real")}</h3>
              <InfoTip text={traducir("Velocidad de datos que pasa por el proxy. Bajada = del Internet hacia los clientes. Subida = de los clientes hacia Internet. \"En vivo\" muestra los últimos minutos, muestreados cada 5 segundos; un rango más largo muestra el total transferido (Squid no registra bajada y subida por separado para ventanas largas).")} />
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <div className="flex text-xs rounded-md overflow-hidden border border-line">
                {([
                  ['vivo', traducir('En vivo')],
                  ['24h', traducir('Últimas 24 h')],
                  ['7d', traducir('Última semana')],
                  ['30d', traducir('El mes')],
                ] as const).map(([id, label]) => (
                  <button key={id} onClick={() => setRangoTrafico(id)}
                    className={`px-2 py-1 transition ${rangoTrafico === id ? 'bg-brand-700 text-white' : 'text-ink-3 hover:bg-brand-50'}`}
                  >{label}</button>
                ))}
              </div>
              <span className="text-xs text-ink-3 tabular">
                {rangoTrafico === 'vivo'
                  ? traducir("Promedio: bajada {bajada} · subida {subida}", {
                      bajada: formatRate(t.rx_avg_60s),
                      subida: formatRate(t.tx_avg_60s),
                    })
                  : traducir("Total del periodo: {total}", {
                      total: formatBytes((volumenHistorico?.puntos ?? []).reduce((acc, p) => acc + p.bytes, 0)),
                    })}
              </span>
            </div>
          </div>

          {rangoTrafico === 'vivo' ? (
            <>
              <div className="flex gap-2" style={{ height: '220px' }}>
                {/* Eje Y */}
                <div className="flex flex-col justify-between text-[10px] text-ink-3 font-mono text-right pr-1" style={{ width: '64px' }}>
                  <span>{formatRate(maxBytes)}</span>
                  <span>{formatRate(maxBytes * 0.75)}</span>
                  <span>{formatRate(maxBytes * 0.5)}</span>
                  <span>{formatRate(maxBytes * 0.25)}</span>
                  <span>0</span>
                </div>

                {/* Área del gráfico */}
                <div className="relative flex-1 overflow-hidden">
                  {/* Rejilla */}
                  <div className="absolute inset-0 flex flex-col justify-between pointer-events-none">
                    {[0, 1, 2, 3, 4].map(i => (
                      <div key={i} className="border-t border-line-soft w-full" style={{ height: '0' }} />
                    ))}
                  </div>

                  {timeline.length < 2 ? (
                    <div className="absolute inset-0 grid place-items-center text-sm text-ink-3">{traducir("Recogiendo datos…")}</div>
                  ) : (
                    <>
                      <svg className="absolute inset-0 w-full h-full" viewBox="0 0 100 100"
                           preserveAspectRatio="none" aria-hidden="true">
                        <defs>
                          <linearGradient id="rxGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#0B497C" stopOpacity="0.30" />
                            <stop offset="100%" stopColor="#0B497C" stopOpacity="0.03" />
                          </linearGradient>
                          <linearGradient id="txGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#48B3D0" stopOpacity="0.30" />
                            <stop offset="100%" stopColor="#48B3D0" stopOpacity="0.03" />
                          </linearGradient>
                        </defs>
                        <path d={rxPath.area} fill="url(#rxGrad)" />
                        <path d={rxPath.line} fill="none" stroke="#0B497C" strokeWidth="2"
                              vectorEffect="non-scaling-stroke" strokeLinejoin="round" strokeLinecap="round" />
                        <path d={txPath.area} fill="url(#txGrad)" />
                        <path d={txPath.line} fill="none" stroke="#48B3D0" strokeWidth="2"
                              vectorEffect="non-scaling-stroke" strokeLinejoin="round" strokeLinecap="round" />
                      </svg>

                      {/* Capa invisible para los tooltips: cada zona se coloca sobre
                          la posición real de su muestra, no repartida por igual. */}
                      <div className="absolute inset-0">
                        {timeline.map((point, i) => {
                          const x = xFor(point, i)
                          const width = 100 / timeline.length
                          return (
                            <div
                              key={i}
                              className="absolute top-0 h-full group"
                              style={{ left: `${Math.max(0, x - width / 2)}%`, width: `${width}%` }}
                            >
                              <div className="absolute inset-y-0 left-1/2 w-px bg-brand-300 opacity-0 group-hover:opacity-100 transition-opacity" />
                              <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1 hidden group-hover:block bg-brand-900 text-white text-xs px-2 py-1 rounded whitespace-nowrap z-20 pointer-events-none">
                                {point.time}<br />
                                Bajada {formatRate(point.rx_bytes)}<br />
                                Subida {formatRate(point.tx_bytes)}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </>
                  )}
                </div>
              </div>

              {/* Eje temporal: el rango sale de las marcas reales de las muestras. */}
              <div className="flex justify-between text-xs text-ink-3 mt-2 pl-[72px]">
                <span>{span > 90
                  ? traducir("Hace {n} min", { n: Math.round(span / 60) })
                  : traducir("Hace {n} s", { n: Math.round(span) })}</span>
                <span>{traducir("Ahora")}</span>
              </div>

              {/* Leyenda */}
              <div className="flex gap-4 mt-3 text-xs items-center">
                <span className="flex items-center gap-1">
                  <span className="w-3 h-3 rounded-sm" style={{ backgroundColor: '#0B497C' }}></span>{traducir("Bajada")}</span>
                <span className="flex items-center gap-1">
                  <span className="w-3 h-3 rounded-sm" style={{ backgroundColor: '#48B3D0' }}></span>{traducir("Subida")}</span>
                <span className="text-ink-3 ml-auto tabular">
                  {traducir("{puntos} puntos · {segundos}s de histórico", {
                    puntos: timeline.length,
                    segundos: Math.round(span),
                  })}
                </span>
              </div>
            </>
          ) : (
            <>
              {volumenLoading && !volumenHistorico ? (
                <div className="grid place-items-center text-sm text-ink-3" style={{ height: '220px' }}>
                  {traducir("Cargando…")}
                </div>
              ) : !volumenHistorico || volumenHistorico.puntos.length === 0 ? (
                <div className="grid place-items-center text-sm text-ink-3" style={{ height: '220px' }}>
                  {traducir("Sin datos todavía.")}
                </div>
              ) : (() => {
                const puntos = volumenHistorico.puntos
                const granularidad = volumenHistorico.granularidad
                const valores = puntos.map(p => p.bytes)
                const techo = niceCeilBytes(Math.max(...valores, 1))
                const paso = Math.max(1, Math.ceil(puntos.length / 10))
                const ejeXLabels = puntos.map((p, i) => (i % paso === 0 ? formatearEtiquetaGranularidad(p.timestamp, granularidad) : ''))
                return (
                  <LineAreaChart
                    valores={valores}
                    techo={techo}
                    formatearValor={formatBytes}
                    ejeXLabels={ejeXLabels}
                    tooltipFor={i => `${formatearFechaCompletaGranularidad(puntos[i].timestamp, granularidad)} — ${formatBytes(puntos[i].bytes)}`}
                  />
                )
              })()}
              <p className="text-[11px] text-ink-3 mt-3">
                {traducir("Total transferido por franja (no distingue bajada de subida en este rango).")}
              </p>
            </>
          )}
        </div>

      {/* Usuarios conectados ahora: al lado de "Tráfico", ajustada al alto
          medido de esa tarjeta (nunca al revés, ver trafficCardHeight).
          min-h-0 en cada nivel de este árbol es lo que de verdad fija el
          alto: sin él, un div normal se niega a encogerse por debajo del
          alto natural de su contenido, y ESE alto inflado se le contagiaría
          de vuelta a "Tráfico".
          xl:w-[380px] (ancho fijo, no flexible) -en xl/"Estándar" (ver
          convención de resoluciones acordada, 2026-09-28) el mínimo de esta
          tarjeta (560px) terminaba empatando o superando al de "Tráfico"
          (420px), dejando un hueco enorme entre el nombre y el tiempo en
          cada fila; con ancho fijo más angosto ese sobrante se lo queda
          "Tráfico" (xl:flex-1 en su propio div). 380px (no menos) porque
          la fila del encabezado en xl combina la barra de ocupación con el
          pill "N en línea" + el aviso "+N más" en una sola línea (ver
          bloqueOcupacion más abajo): angostarla más de acá hace que esa
          combinación no entre. En lg/"Compacta" y por debajo se mantiene
          el flex-1 original -ahí no se reportó ese problema-, y en
          2xl/"Amplia" está pendiente un rediseño propio de esta sección (a
          definir). */}
      <div
        className="relative flex-1 min-w-[560px] xl:flex-none xl:w-[380px] xl:min-w-0 2xl:flex-1 2xl:w-auto 2xl:min-w-[560px]"
        style={trafficCardHeight ? { height: trafficCardHeight } : undefined}
      >
        {/* Etiqueta con el nombre de la tarjeta (xl/"Estándar" y
            2xl/"Amplia" -mismo criterio en las dos desde 2026-09-28)
            AFUERA de la tarjeta con overflow-hidden: puesta adentro (como se
            había hecho primero) el propio recorte de la tarjeta le comía la
            mitad de arriba -por eso se veía cortada. Este div externo, sin
            overflow-hidden, es lo que la deja asomar sobre el borde sin que
            nada la tape. */}
        <div className="hidden xl:block">
          <CardBadge text={traducir("Usuarios conectados ahora")} tone="brand" />
        </div>
        <div className="card p-6 flex flex-col gap-4 h-full min-h-0 overflow-hidden">
          {/* En lg/"Compacta" va el encabezado completo de siempre, con la
              ocupación en su propia fila debajo. En xl/"Estándar" el nombre
              ya está en la etiqueta del borde, así que en su lugar entra la
              barra de ocupación (mismo bloque, ver bloqueOcupacion) -ahí
              gana el ancho libre que dejó el ícono+título+subtítulo, y el
              pill "N en línea" + el aviso de "+N más" quedan apilados a la
              derecha. En 2xl/"Amplia" esta fila entera se oculta: "N en
              línea" y "13 de 173" quedan representados en la columna
              derecha (caja "Total en línea" + dona), así el buscador y la
              lista suben y ganan alto -pedido del usuario, 2026-09-28. */}
          <div className="flex items-center justify-between gap-3 flex-none 2xl:hidden">
            <div className="flex items-center gap-2.5 xl:hidden">
              <span className="stat-icon w-9 h-9">
                <IconUsers className="w-5 h-5" />
              </span>
              <div>
                <h3 className="font-medium text-ink leading-tight">{traducir("Usuarios conectados ahora")}</h3>
                <p className="text-[11px] text-ink-3">{traducir("Lista de usuarios actualmente en línea en el sistema")}</p>
              </div>
            </div>
            <div className="hidden xl:flex flex-1 min-w-0 flex-col gap-1">
              {bloqueOcupacion}
            </div>
            {/* El único verde de la tarjeta: "en línea" es justo el caso
                semántico -mismo criterio que "EN VIVO" en el header- que
                amerita ese color; todo lo demás usa la paleta azul del resto
                del dashboard (ver "Top usuarios" y los stat-icon de arriba). */}
            <div className="flex flex-col items-end gap-1 flex-none">
              <span className="pill-ok px-2 py-1 rounded-full text-xs font-bold flex items-center gap-1.5 flex-none whitespace-nowrap">
                <span className="w-1.5 h-1.5 rounded-full animate-pulse" style={{ background: 'var(--ok)' }} />
                {traducir("{n} en línea", { n: t.active_users.length })}
              </span>
              {/* Movido acá desde el pie de la lista: dejarlo ahí competía por
                  alto con las filas -el usuario pidió liberar ese espacio para
                  mostrar más usuarios conectados (2026-09-28). Es un enlace
                  real (no solo texto) a Usuarios filtrado por "conectado
                  ahora" -mismo criterio de "cientos o miles de usuarios,
                  listalos en otro lado con su propio buscador" que ya usan
                  "Ver todas en Actividad de red" y "Ver tendencia de {u}" en
                  esta misma pantalla, en vez de un modal con una lista
                  propia (que en algún momento también necesitaría
                  paginación aparte). */}
              {ocultosSinBuscar > 0 && (
                <Link
                  to="/users?conectado=1"
                  className="text-[11px] font-semibold whitespace-nowrap hover:underline"
                  style={{ color: 'var(--brand-700)' }}
                >
                  {traducir("+ {n} más — ver todos →", { n: ocultosSinBuscar })}
                </Link>
              )}
            </div>
          </div>

          {/* Ocupación de cuentas habilitadas en su propia fila: solo en
              lg/"Compacta" -en xl y 2xl ya está arriba, adentro del
              encabezado (bloqueOcupacion). */}
          <div className="flex flex-col gap-1 flex-none xl:hidden">
            {bloqueOcupacion}
          </div>

          {/* Buscador: en una empresa con cientos de usuarios habituales, la
              lista completa no sirve para responder rápido "¿fulano está
              conectado ahora?" -este filtro sí. */}
          <div className="relative flex-none">
            <IconSearch className="w-4 h-4 text-ink-3 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={buscarConectado}
              onChange={e => setBuscarConectado(e.target.value)}
              placeholder={traducir("Buscar usuario conectado...")}
              className="input w-full pl-9"
            />
          </div>

          {/* gap-4 (no gap-0) porque en 2xl/"Amplia" esta fila pasa a tener
              dos columnas -lista + "Total en línea"- que en xl no entraban
              juntas por el ancho angosto de esa resolución. En
              lg/"Compacta" y xl/"Estándar" la columna derecha queda oculta
              y la lista ocupa todo el ancho como hasta ahora. */}
          <div className="flex gap-4 flex-1 min-h-0">
            {/* max-w acá (no solo flex-1): el nombre de cada fila usa
                flex-1 para separarse del tiempo, así que si esta columna
                puede crecer sin techo, "Conectado" siempre termina pegado
                al borde derecho de la tarjeta -lejos del nombre- sin
                importar cuánto ancho real haga falta. Con un tope, la
                columna deja de estirarse de más y "Conectado" queda cerca
                de "Usuario"; lo que sobra se lo queda "Total en línea" de
                al lado (pedido en vivo, 2026-09-28). 440px (no 340px): esa
                columna ya no necesita crecer con el ancho libre -tiene un
                ancho fijo propio, ver más abajo-, así que ese espacio de
                sobra pasa para acá, dándole más aire a la barrita de cada
                fila (pedido en vivo, 2026-09-28, segunda vuelta). */}
            <div className="flex flex-col flex-1 min-h-0 min-w-0 max-w-[440px]">
              {/* Encabezado de columnas en una sola línea -"Conectado" en vez de
                  "Tiempo conectado" para que nunca haga wrap a dos líneas. */}
              <div className="flex items-center justify-between px-2.5 pb-1 text-[10px] font-bold uppercase tracking-wide text-ink-3 flex-none">
                <span>{traducir("Usuario")}</span>
                <span>{traducir("Conectado")}</span>
              </div>
              <div ref={listaConectadosRef} className="flex flex-col flex-1 min-h-0 overflow-hidden">
                {conectadosAMostrar.length === 0 ? (
                  <p className="text-sm text-ink-3 py-2 px-2.5">
                    {filtroConectados
                      ? traducir("«{q}» no está conectado ahora", { q: buscarConectado })
                      : traducir("Nadie autenticado en este momento")}
                  </p>
                ) : conectadosAMostrar.map(d => {
                  const esElQueMas = masTiempoConectado?.user === d.user
                  const tiempo = d.conectado_desde_segundos != null ? formatDesde(d.conectado_desde_segundos) : traducir("Recién")
                  const pct = d.conectado_desde_segundos != null
                    ? Math.max(4, (d.conectado_desde_segundos / maxSegundosConectado) * 100)
                    : 4
                  return (
                    <div
                      key={d.user}
                      className={`flex items-center gap-2.5 px-2.5 rounded-lg flex-none ${esElQueMas ? 'bg-brand-50' : ''}`}
                      style={{ height: ALTO_FILA_CONECTADO }}
                    >
                      <span className="w-6 h-6 rounded-full bg-brand-50 text-brand-600 flex items-center justify-center flex-none">
                        <IconUsers className="w-3.5 h-3.5" />
                      </span>
                      {/* flex-1 hasta 2xl (como siempre): el nombre se separa
                          del tiempo usando el ancho que sobre. En
                          2xl/"Amplia" pasa a ancho fijo y ESE espacio lo
                          usa la barrita de al lado (mockup acordado
                          2026-09-28) -en vez de competir los dos por el
                          mismo espacio. */}
                      <span className="flex-1 min-w-0 2xl:flex-none 2xl:w-[104px] flex items-center gap-1.5">
                        <span className={`text-sm truncate ${esElQueMas ? 'font-semibold' : 'font-medium'} text-ink`}>{d.user}</span>
                        {esElQueMas && <IconCrown className="w-3.5 h-3.5 text-warn flex-none" />}
                      </span>
                      <div className="hidden 2xl:block flex-1 min-w-0">
                        <div className="w-full h-1.5 bg-line-soft rounded-full overflow-hidden">
                          <div className="h-full rounded-full bg-ok" style={{ width: `${pct}%`, transition: 'width .6s ease' }} />
                        </div>
                      </div>
                      <span className={`text-xs flex-none tabular ${esElQueMas ? 'font-bold text-ink' : 'text-ink-3'}`}>
                        {tiempo}
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Columna derecha: solo en 2xl/"Amplia". Antes era una dona
                dentro de una caja con su propio borde -"caja dentro de la
                tarjeta", pesada visualmente, y una dona no es el mejor
                lenguaje acá: el denominador (cuentas habilitadas) es
                grande y lo que importa (conectados ahora) casi siempre va
                a ser un % chico, así que el círculo se ve "vacío" casi
                siempre por diseño, no por error. Se reemplaza por el mismo
                lenguaje que ya usan las tarjetas de estadística de arriba
                del dashboard (Tráfico actual, Peticiones...): número
                grande + etiqueta, sin caja propia -el separador vertical
                (border-l) ya alcanza para distinguirla de la lista, no
                hace falta una segunda (crítica de diseño pedida en vivo,
                2026-09-28).
                flex-none w-52 (no flex-1): el contenido de esta columna
                -ícono, número, etiquetas y el pill- no necesita más que
                eso; dejarla crecer con todo el ancho libre de la tarjeta
                angostaba de más la lista de al lado, justo donde va la
                barrita de cada fila. Con ancho fijo, lo que sobra pasa a
                la lista (pedido en vivo, 2026-09-28, segunda vuelta). */}
            <div className="hidden 2xl:flex flex-col items-center justify-center gap-3 flex-none w-52 border-l border-line-soft pl-4">
              <div className="w-full flex flex-col items-center text-center">
                <span className="stat-icon w-9 h-9 mb-2">
                  <IconUsers className="w-5 h-5" />
                </span>
                <p className="stat-value">{t.active_users.length}</p>
                <p className="stat-label">{traducir("usuarios en línea")}</p>
                <p className="text-[11px] text-ink-3 mt-1">
                  {traducir("{n} de {total} habilitados", { n: t.active_users.length, total: data.total_proxy_users })}
                </p>
                {/* Reemplaza al "+N más — ver todos" del encabezado de xl:
                    mismo destino (/users?conectado=1), acá como una tarjeta
                    clicable en vez de una línea de texto -hay más lugar. El
                    texto no repite el número de arriba (antes decía "N en
                    línea" dos veces en la misma columna) -describe la
                    acción del enlace, no el dato. */}
                <Link
                  to="/users?conectado=1"
                  className="mt-3 w-full flex items-center gap-2 rounded-lg bg-ok-soft px-2.5 py-2 hover:opacity-90 transition"
                >
                  <span className="flex-1 min-w-0 text-left">
                    <span className="block text-sm font-bold text-ok">{traducir("Ver usuarios en línea")}</span>
                    <span className="block text-[10px] text-ink-3 truncate">{traducir("Abre la lista completa")}</span>
                  </span>
                  <IconChevronRight className="w-3.5 h-3.5 text-ok flex-none" />
                </Link>
              </div>
            </div>
          </div>
        </div>
      </div>
      </div>

      <TopListas data={data} userSort={userSort} setUserSort={setUserSort} domainSort={domainSort} setDomainSort={setDomainSort} sortedUsers={sortedUsers} topUserValue={topUserValue} />
    </div>
  )
}
