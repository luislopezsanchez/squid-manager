import { traducir } from '../../i18n'
import { useState, useEffect, useRef, Component } from 'react'
import type { ReactNode } from 'react'
import { formatRate, formatNumber } from '../../utils/format'
import { IconGlobe, IconInfo } from '../../components/Icons'

export type TipoNodo = 'squidmanager' | 'squid_basico'

export interface FormNodo {
  name: string
  tipo: TipoNodo
  url: string
  username: string
  password: string
  enabled: boolean
}

export interface Node {
  id: number
  name: string
  tipo: TipoNodo
  url: string
  // null en un nodo squid_basico: no tiene cuenta que guardar.
  username: string | null
  password: string | null
  enabled: boolean
}

export interface NodeStatus {
  // null solo en la raíz (este servidor): no es un MonitoredNode de la
  // tabla, no tiene fila propia que editar/borrar ni endpoint de detalle.
  id: number | null
  name: string
  tipo?: TipoNodo
  url: string | null
  instance_id?: string | null
  squid_port?: string | null
  status: 'ok' | 'error'
  message?: string
  // Árbol real (no solo un nivel): cada nodo remoto ya trae SUS propios
  // hijos, resueltos del lado de ESE servidor -ver
  // central_monitor_service.consultar_arbol. Vacío, nunca undefined: así
  // el render recursivo no necesita `?? []` en cada punto de uso.
  children: NodeStatus[]
  data?: {
    // Ausentes en un nodo squid_basico: no hay base de datos ni logs de
    // SquidManager de los que sacar tráfico en tiempo real ni usuarios
    // activos -un Squid puro no lleva esa cuenta.
    traffic?: {
      total_bytes_per_second: number
      active_ips: string[]
      active_users: string[]
      denied_requests_60s: number
    }
    system?: {
      cpu: { percent: number }
      memory: { percent: number }
    }
    // Sale del Cache Manager REAL de Squid (mgr:info), no de la API de
    // SquidManager -null si Squid no responde, sea cual sea el motivo.
    // Es la única forma de distinguir "el panel de SquidManager está
    // arriba" de "Squid, el proxy de verdad, también lo está". En un nodo
    // squid_basico es la fuente PRINCIPAL de datos, no un extra.
    squid_uptime?: number | null
    // Solo presentes en un nodo squid_basico -ver consultar_nodo_basico.
    squid_version?: string | null
    clientes_conectados?: number | null
  }
}

export interface NodoDetalle {
  id: number
  name: string
  status: 'ok' | 'error'
  message?: string
  top_users: { user: string; bytes: number; requests: number }[] | null
  top_domains: { domain: string; requests: number; bytes: number }[] | null
  connections: { time: string; user: string; domain: string; status: number; bytes: number; denied: boolean }[] | null
}

/** Ícono ℹ con explicación al pasar el mouse o al hacer clic (clic para que
 *  funcione igual de bien en pantallas táctiles, donde no hay "hover"). Se
 *  cierra solo al perder el foco -clic en cualquier otro lado de la
 *  página. `anclaje` decide de qué lado del ícono cuelga el globo: "right"
 *  (default, el ícono queda a la derecha de lo que explica) o "left" (el
 *  ícono queda a la IZQUIERDA de lo que explica, como en la tarjeta de un
 *  nodo -angosta, w-60- donde colgar el globo hacia la izquierda lo
 *  sacaría del lienzo). `ancho` angosta el globo para espacios chicos,
 *  como esa misma tarjeta. */
export function InfoTipCentral({ children, anclaje = 'right', ancho }: {
  children: React.ReactNode
  anclaje?: 'left' | 'right'
  ancho?: { min: number; max: number }
}) {
  const [abierto, setAbierto] = useState(false)
  const min = ancho?.min ?? 260
  const max = ancho?.max ?? 360
  return (
    <span className="relative inline-flex items-center group">
      <button
        type="button"
        // stopPropagation: este ícono puede vivir DENTRO de un <label> que
        // envuelve un checkbox (uno por interruptor, en el banner de
        // Monitoreo Centralizado) -sin esto, el clic para abrir el
        // tooltip también le llegaría al <label> y tildaría/destildaría
        // el checkbox sin querer.
        onClick={e => { e.stopPropagation(); setAbierto(a => !a) }}
        onBlur={() => setAbierto(false)}
        title={traducir("Más información")}
        className="flex items-center justify-center text-ink-3 opacity-60 hover:opacity-100 cursor-help"
      >
        <IconInfo className="w-4 h-4" />
      </button>
      <span className={`absolute ${anclaje === 'left' ? 'left-0' : 'right-0'} top-full mt-1.5 ${abierto ? 'block' : 'hidden group-hover:block'}
                       bg-brand-900 text-white text-xs px-3 py-2 rounded-lg
                       whitespace-normal shadow-lg z-30 pointer-events-none`}
            style={{ maxWidth: `${max}px`, minWidth: `${min}px` }}>
        {children}
      </span>
    </span>
  )
}

export function hostPuertoDe(nodo: NodeStatus): string | null {
  if (!nodo.url) return null
  try {
    const u = new URL(nodo.url)
    // squid_port es el puerto que otro SquidManager reportó para SU Squid;
    // un nodo squid_basico no lo tiene (no hay panel que lo reporte), pero
    // su propia `url` YA es host:puerto de Squid, así que el puerto de la
    // URL alcanza.
    const puerto = nodo.squid_port || u.port
    return puerto ? `${u.hostname}:${puerto}` : u.hostname
  } catch {
    return null
  }
}

export function TarjetaNodo({ nodo, esRaiz, nivel, ruta, onVerMas }: {
  nodo: NodeStatus; esRaiz: boolean
  // Nivel calculado en el momento, según la profundidad de ESTE recorrido
  // -nunca guardado en ningún lado, ver docs/project-log.md: el mismo nodo
  // puede ser "nivel 1" visto desde su propio panel y "nivel 2" visto desde
  // el de su padre, no hay un número fijo que asignarle de antemano.
  nivel: number
  // Ids desde el hijo DIRECTO de este servidor hasta este nodo (un hijo
  // directo es una ruta de un solo elemento) -lo que necesita el backend
  // para pedir el detalle de un nieto/bisnieto sin tener sus credenciales:
  // cada salto resuelve un id con las suyas y reenvía el resto. Ver
  // GET /central/nodes/detalle-por-ruta.
  ruta: number[]
  onVerMas: (n: NodeStatus, ruta: number[]) => void
}) {
  const enLinea = nodo.status === 'ok'
  // "En línea" antes solo significaba "el backend de SquidManager respondió
  // al login" -no que Squid, el proxy de verdad, estuviera corriendo ahí.
  // squid_uptime sale del Cache Manager REAL de Squid (no de la API), y da
  // null exactamente cuando Squid no responde -sin importar que el panel
  // de SquidManager siga arriba y conteste perfecto. Bug real, reportado
  // en vivo 2026-09-26: un Squid detenido a propósito seguía viéndose "En
  // línea" en el árbol.
  //
  // OJO: un nodo remoto con una versión vieja de SquidManager (de antes de
  // que existiera este campo) tampoco manda la clave "squid_uptime" -ahí
  // "in" da false. Eso NO es "Squid caído", es "no lo sabemos" -no hay que
  // confundir "no tengo el dato" con "el dato vino null". Reportado en vivo
  // 2026-09-26 contra el .116 (versión vieja, Squid corriendo de verdad).
  const dashboardSoportaSquidUptime = enLinea && !!nodo.data && 'squid_uptime' in nodo.data
  const squidActivo = enLinea && (!dashboardSoportaSquidUptime || nodo.data?.squid_uptime != null)
  const squidCaido = enLinea && dashboardSoportaSquidUptime && !squidActivo
  const hostPuerto = hostPuertoDe(nodo)
  // Un Squid puro no tiene tráfico en tiempo real ni usuarios activos que
  // mostrar -eso sale de la base de datos y los logs de SquidManager, que
  // acá no hay. Se muestra en cambio lo que SÍ sale del propio Squid: su
  // versión y cuántos clientes tiene conectados ahora mismo.
  const esBasico = nodo.tipo === 'squid_basico'
  return (
    <div className={`card p-4 text-left w-60 relative ${
      squidCaido ? 'bg-warn-soft' : enLinea ? 'bg-ok-soft' : 'bg-danger-soft'
    } ${
      esRaiz ? 'border-brand-500 border-2' : squidCaido ? 'border-warn/30' : enLinea ? '' : 'border-rose-200'
    }`}>
      {esRaiz && (
        <span className="absolute -top-2.5 left-3.5 px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wide bg-brand-700 text-white">
          {traducir("Este servidor")}
        </span>
      )}
      <div className="flex items-center justify-between gap-2 mb-1">
        <h3 className="font-medium text-ink flex items-center gap-1.5 min-w-0">
          <IconGlobe className="w-4 h-4 text-ink-3 flex-none" />
          <span className="truncate" title={nodo.name}>{nodo.name}</span>
        </h3>
        <span className={`flex-none ${squidCaido ? 'pill-warn' : enLinea ? 'pill-ok' : 'pill-danger'}`}>
          {squidCaido ? traducir("Squid caído") : enLinea ? traducir("En línea") : traducir("Sin conexión")}
        </span>
      </div>
      <p className="text-[10px] font-bold uppercase tracking-wide text-ink-3 mb-2 flex items-center flex-wrap gap-1">
        <span>{traducir("Nivel {n}", { n: String(nivel) })}{esRaiz ? ` (${traducir("este panel")})` : ''}</span>
        {esBasico && <span className="pill-mute normal-case tracking-normal">{traducir("Squid básico")}</span>}
        {/* Ícono + tooltip en vez de un párrafo largo adentro de la tarjeta
            -el texto completo (versión/uptime no disponibles, la ACL es
            opcional) deformaba el alto de todas las tarjetas del árbol por
            igual, ancladas a la misma fila. Pedido en vivo, 2026-09-26. */}
        {esBasico && enLinea && nodo.message && (
          <InfoTipCentral anclaje="left" ancho={{ min: 220, max: 280 }}>
            <p className="normal-case tracking-normal font-normal">{nodo.message}</p>
          </InfoTipCentral>
        )}
      </p>
      {hostPuerto && <p className="text-xs text-ink-3 font-mono mb-2 truncate">{hostPuerto}</p>}
      {enLinea && nodo.data ? (
        // Mismo grid, mismas clases, en los dos casos -incluido `truncate`
        // en cada etiqueta y valor: una tarjeta de squid_basico con un
        // rótulo más largo ("Clientes conectados") NO puede terminar más
        // alta que sus vecinas por eso -todas las tarjetas del árbol están
        // ancladas a la misma fila. Bug real, reportado en vivo,
        // 2026-09-27: el texto se cortaba a dos líneas y agrandaba la
        // tarjeta entera.
        esBasico ? (
          <div className="grid grid-cols-2 gap-2 text-sm mb-1">
            <div className="min-w-0">
              <p className="text-ink-3 text-xs truncate">{traducir("Versión")}</p>
              <p className="font-medium truncate">{nodo.data.squid_version || '—'}</p>
            </div>
            <div className="min-w-0">
              <p className="text-ink-3 text-xs truncate">{traducir("Clientes")}</p>
              <p className="font-medium truncate">{nodo.data.clientes_conectados != null ? formatNumber(nodo.data.clientes_conectados) : '—'}</p>
            </div>
          </div>
        ) : (
          // OJO: nada de "!" (non-null assertion) acá -eso solo calla a
          // TypeScript, no protege en tiempo de ejecución. `data.traffic`
          // puede faltar en un nodo etiquetado "squidmanager" si ESE nodo
          // remoto corre una versión vieja/incompatible que devuelve otra
          // forma de dashboard -exactamente lo que pasó en vivo,
          // 2026-09-27, al monitorear en espejo dos SquidManager entre sí
          // (cada uno viendo al otro como nodo): uno de los dos corría un
          // build tan viejo que ni siquiera tenía Monitoreo Centralizado,
          // y el "traffic" que faltaba tumbaba TODA la página con una
          // excepción sin capturar. Un problema de UN nodo nunca debería
          // poder tumbar la vista de todos los demás -por eso ?? en vez de
          // asumir que siempre está.
          <div className="grid grid-cols-2 gap-2 text-sm mb-1">
            <div className="min-w-0">
              <p className="text-ink-3 text-xs truncate">{traducir("Tráfico actual")}</p>
              <p className="font-medium truncate">{nodo.data.traffic ? formatRate(nodo.data.traffic.total_bytes_per_second) : '—'}</p>
            </div>
            <div className="min-w-0">
              <p className="text-ink-3 text-xs truncate">{traducir("Usuarios activos")}</p>
              <p className="font-medium truncate">{nodo.data.traffic ? formatNumber(nodo.data.traffic.active_users.length) : '—'}</p>
            </div>
          </div>
        )
      ) : (
        <p className="text-xs text-rose-700 mb-1">{nodo.message}</p>
      )}
      {squidCaido && (
        <p className="text-xs text-amber-800 mb-1">
          {traducir("El panel de SquidManager responde, pero Squid (el proxy) no -su Cache Manager no contestó.")}
        </p>
      )}
      {!esRaiz && (
        <div className="mt-2 pt-2 border-t border-line-soft text-right">
          <button onClick={() => onVerMas(nodo, ruta)} className="text-xs font-medium text-brand-700 hover:underline">
            {traducir("Ver más")} →
          </button>
        </div>
      )}
    </div>
  )
}

export function ArbolNodo({ nodo, esRaiz, nivel, ruta, onVerMas }: {
  nodo: NodeStatus; esRaiz: boolean; nivel: number; ruta: number[]
  onVerMas: (n: NodeStatus, ruta: number[]) => void
}) {
  return (
    <li>
      <TarjetaNodo nodo={nodo} esRaiz={esRaiz} nivel={nivel} ruta={ruta} onVerMas={onVerMas} />
      {nodo.children.length > 0 && (
        <ul>
          {nodo.children.map((hijo, i) => (
            <ArbolNodo
              key={hijo.id ?? `${hijo.name}-${i}`}
              nodo={hijo} esRaiz={false} nivel={nivel + 1}
              ruta={hijo.id !== null ? [...ruta, hijo.id] : ruta}
              onVerMas={onVerMas}
            />
          ))}
        </ul>
      )}
    </li>
  )
}

export const ZOOM_MINIMO = 0.25
export const ZOOM_MAXIMO = 2
export const PASO_ZOOM_RUEDA = 0.0015
export const PASO_ZOOM_BOTON = 0.15

// Viewport de tamaño FIJO (nunca crece, nunca scrollea) para el árbol -antes,
// si el árbol crecía a lo ancho aparecía una barra de scroll horizontal
// dentro de la tarjeta (y una vertical si además crecía en niveles),
// molesto en una laptop de resolución estándar. En vez de eso, el árbol se
// reescala para entrar completo apenas cambia (loadEstado trae un árbol
// nuevo, o la ventana cambia de tamaño), y el usuario puede acercar con la
// rueda del mouse -centrado en el cursor, como Figma/Google Maps, no en el
// centro de la pantalla- y arrastrar para moverse mientras está acercado.
// Pedido en vivo, 2026-09-26.
/** Red de seguridad para el árbol: si CUALQUIER nodo del árbol -el propio
 *  o un remoto anidado varios niveles adentro- trae datos con una forma
 *  inesperada y algo revienta al dibujarlo, esto lo atrapa ahí mismo en
 *  vez de dejar que la excepción suba y tumbe la página ENTERA en blanco
 *  -que es justo lo que le pasó a un nodo remoto viejo/incompatible
 *  (visto en vivo, 2026-09-27, monitoreando dos SquidManager entre sí:
 *  uno de los dos corría una versión sin Monitoreo Centralizado, y su
 *  "dashboard" le faltaba un campo que el otro daba por garantizado).
 *  Un componente de clase porque los error boundaries de React todavía
 *  no tienen equivalente en hooks. */
export class ArbolErrorBoundary extends Component<{ children: ReactNode; onReintentar: () => void }, { rompio: boolean }> {
  state = { rompio: false }

  static getDerivedStateFromError() {
    return { rompio: true }
  }

  componentDidCatch(error: unknown) {
    console.error('Monitoreo Centralizado: error al dibujar el árbol', error)
  }

  render() {
    if (this.state.rompio) {
      return (
        <div className="p-8 text-center">
          <p className="text-sm text-ink-3 mb-3">
            {traducir("No se pudo dibujar el árbol -probablemente un nodo remoto devolvió datos con un formato inesperado. El resto de la página (nodos configurados, configuración) sigue funcionando normalmente.")}
          </p>
          <button
            onClick={() => { this.setState({ rompio: false }); this.props.onReintentar() }}
            className="btn btn-outline"
          >
            {traducir("Reintentar")}
          </button>
        </div>
      )
    }
    return this.props.children
  }
}

export function ArbolConZoom({ children, dependenciaAjuste }: { children: React.ReactNode; dependenciaAjuste: unknown }) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const contenidoRef = useRef<HTMLDivElement>(null)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const arrastreRef = useRef({ activo: false, x: 0, y: 0, panX: 0, panY: 0 })

  const ajustarAPantalla = () => {
    const viewport = viewportRef.current
    const contenido = contenidoRef.current
    if (!viewport || !contenido) return
    // offsetWidth/Height del contenido son su tamaño de LAYOUT, que
    // transform: scale no altera (solo cambia lo pintado) -por eso se puede
    // medir así sin importar el zoom que ya esté aplicado.
    const anchoNatural = contenido.offsetWidth
    const altoNatural = contenido.offsetHeight
    if (anchoNatural === 0 || altoNatural === 0) return
    // Nunca se agranda solo porque sobra espacio (tope en 1): un árbol
    // chico se ve a tamaño real, no estirado.
    const escala = Math.min(1, viewport.clientWidth / anchoNatural, viewport.clientHeight / altoNatural)
    setZoom(escala)
    setPan({
      x: (viewport.clientWidth - anchoNatural * escala) / 2,
      y: (viewport.clientHeight - altoNatural * escala) / 2,
    })
  }

  useEffect(() => {
    ajustarAPantalla()
    window.addEventListener('resize', ajustarAPantalla)
    return () => window.removeEventListener('resize', ajustarAPantalla)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dependenciaAjuste])

  // Se mantiene siempre al día con el zoom actual, sin depender del cierre
  // (closure) de una función vieja -hace falta porque el listener de la
  // rueda se engancha UNA sola vez (ver más abajo) y necesita leer el
  // último valor real en cada evento, no el que existía cuando se creó.
  const zoomRef = useRef(zoom)
  useEffect(() => { zoomRef.current = zoom }, [zoom])

  const zoomHacia = (nuevoZoomSinTope: number, puntoX: number, puntoY: number) => {
    const zoomActual = zoomRef.current
    const nuevoZoom = Math.min(ZOOM_MAXIMO, Math.max(ZOOM_MINIMO, nuevoZoomSinTope))
    const razon = nuevoZoom / zoomActual
    setPan(p => ({ x: puntoX - (puntoX - p.x) * razon, y: puntoY - (puntoY - p.y) * razon }))
    setZoom(nuevoZoom)
    zoomRef.current = nuevoZoom
  }

  // Enganchado a mano con addEventListener (no con la prop onWheel de
  // React): React adjunta wheel como passive por defecto, así que
  // e.preventDefault() ahí NO hace nada de verdad -el navegador igual
  // aplica su propio zoom de página con Ctrl+rueda, aunque el handler de
  // React se ejecute. Bug real, reportado en vivo 2026-09-26: acercaba el
  // navegador entero en vez de solo el lienzo (en la emulación de
  // dispositivo móvil de las herramientas de desarrollo no se nota, porque
  // ese camino de evento es distinto). Con { passive: false } acá si se
  // puede frenar el zoom nativo de verdad.
  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return
    const onWheelNativo = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      const rect = viewport.getBoundingClientRect()
      zoomHacia(zoomRef.current * (1 - e.deltaY * PASO_ZOOM_RUEDA), e.clientX - rect.left, e.clientY - rect.top)
    }
    viewport.addEventListener('wheel', onWheelNativo, { passive: false })
    return () => viewport.removeEventListener('wheel', onWheelNativo)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const zoomBoton = (delta: number) => {
    const viewport = viewportRef.current
    if (!viewport) return
    zoomHacia(zoomRef.current + delta, viewport.clientWidth / 2, viewport.clientHeight / 2)
  }

  const handleMouseDown = (e: React.MouseEvent) => {
    arrastreRef.current = { activo: true, x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y }
  }

  // A nivel window, no del viewport: arrastrar y sacar el cursor un
  // momento del lienzo (fácil, el viewport mide apenas 440px de alto) no
  // debe cortar el movimiento -mismo criterio que Google Maps, donde
  // arrastrar sigue funcionando aunque el cursor se salga del mapa
  // mientras el botón sigue apretado. Antes se escuchaba mousemove/mouseup
  // solo sobre el viewport (con onMouseLeave cortando el arrastre apenas
  // el cursor salía), y el arrastre se sentía roto -bug real, reportado en
  // vivo 2026-09-26.
  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!arrastreRef.current.activo) return
      const a = arrastreRef.current
      setPan({ x: a.panX + (e.clientX - a.x), y: a.panY + (e.clientY - a.y) })
    }
    const onUp = () => { arrastreRef.current.activo = false }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    return () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
  }, [])

  return (
    <div className="relative">
      <div
        ref={viewportRef}
        className="relative h-[620px] overflow-hidden rounded-lg bg-ground/60 cursor-grab active:cursor-grabbing select-none"
        onMouseDown={handleMouseDown}
      >
        <div
          ref={contenidoRef}
          className="absolute top-0 left-0 inline-block"
          style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`, transformOrigin: '0 0' }}
        >
          {children}
        </div>
      </div>
      <span className="absolute bottom-2 left-2 text-[11px] text-ink-3 bg-white/80 backdrop-blur rounded px-1.5 py-0.5">
        {traducir("Ctrl + rueda para acercar · clic y arrastrar para mover")}
      </span>
      <div className="absolute bottom-2 right-2 flex items-center gap-0.5 bg-white/95 backdrop-blur rounded-lg border border-line-soft shadow-sm px-1 py-1">
        <button type="button" onClick={() => zoomBoton(-PASO_ZOOM_BOTON)} className="btn-icon w-7 h-7 text-base" title={traducir("Alejar")}>−</button>
        <span className="text-xs text-ink-3 w-11 text-center tabular-nums">{Math.round(zoom * 100)}%</span>
        <button type="button" onClick={() => zoomBoton(PASO_ZOOM_BOTON)} className="btn-icon w-7 h-7 text-base" title={traducir("Acercar")}>+</button>
        <button type="button" onClick={ajustarAPantalla} className="btn-icon text-xs px-2 w-auto" title={traducir("Ajustar a la pantalla")}>
          {traducir("Ajustar")}
        </button>
      </div>
    </div>
  )
}
