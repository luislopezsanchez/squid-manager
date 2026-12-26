import { siVisible } from '../utils/visible'
import { traducir, cambiarIdioma, idiomaActual, IDIOMAS, type Idioma } from '../i18n'
import { Outlet, NavLink, useNavigate, useLocation } from 'react-router-dom'
import { useState, useEffect, useRef } from 'react'
import { ConfirmHost } from './ConfirmDialog'
import { useModulos } from '../utils/modules'
import { clearToken, api, canWrite, isSuperadmin, getRole } from '../api/client'
import { mensajeError } from '../utils/errores'
import {
  IconDashboard, IconUsers, IconTag, IconRules, IconGauge, IconLink, IconGroups,
  IconSettings, IconLock, IconAudit, IconBackup, IconLogs, IconBell, IconShield, IconSend,
  IconBolt, IconKey, IconLogout, IconSpinner, IconEye, IconGlobe, IconAssistant, IconArchive,
  IconChevronDown, IconActivity, IconTool, IconInfo, IconFile, IconMail, IconRefresh,
  IconClose, IconSearch,
} from './Icons'

type Item = { to: string; label: string; Icon: (p: { className?: string }) => JSX.Element }
// id estable, independiente del titulo traducido: el titulo cambia segun
// el idioma, pero la clave que se guarda en localStorage (que grupo quedo
// abierto/cerrado) no puede depender de eso.
// Icon del grupo: distinto del icono de sus items (no se repite ninguno),
// para que se reconozca la seccion de un vistazo incluso cerrada -antes
// el encabezado no tenia icono, solo texto en mayusculas.
type Grupo = { id: string; titulo: string; Icon: (p: { className?: string }) => JSX.Element; items: Item[] }

// Que grupo queda abierto entre sesiones, por admin -en el navegador de
// cada uno, no en el backend: es una preferencia de pantalla, no un dato
// que valga la pena sincronizar entre dispositivos. Acordeon exclusivo -a
// pedido del usuario tras probarlo en vivo: con varios grupos abiertos a
// la vez el menu seguia siendo largo. Se guarda como "cual esta abierto"
// (o null si estan todos cerrados), no un set de colapsados: abrir uno
// cierra los demas por diseño, no por accidente.
const CLAVE_ABIERTO = 'squidmanager:menu-abierto'

// Etiqueta de cada paso que reporta GET /squid/apply-progress -mismos
// nombres que apply_progress.py en el backend. "iniciando" y cualquier
// paso no mapeado caen al texto genérico "Aplicando…" que ya se mostraba
// antes de que existiera esta barra de progreso.
const PASO_LABELS: Record<string, string> = {
  archivos_acl: traducir("Escribiendo listas de dominios…"),
  validando: traducir("Validando configuración…"),
  dns: traducir("Comprobando servidores DNS…"),
  proxy_padre: traducir("Comprobando proxy padre…"),
  escribiendo: traducir("Escribiendo configuración…"),
  auxiliares: traducir("Escribiendo archivos auxiliares…"),
  recargando: traducir("Recargando Squid…"),
}

function leerAbierto(): string | null {
  try {
    return localStorage.getItem(CLAVE_ABIERTO)
  } catch {
    return null
  }
}

export default function Layout() {
  const navigate = useNavigate()
  const location = useLocation()
  const { modulos } = useModulos()
  const [grupoManual, setGrupoManual] = useState<string | null>(leerAbierto)
  const [applying, setApplying] = useState(false)
  const [applyProgress, setApplyProgress] = useState<{ paso: string; pct: number } | null>(null)
  const [pending, setPending] = useState(false)
  const [toast, setToast] = useState<{ msg: string; type: 'success' | 'error' | 'warning' } | null>(null)
  const [version, setVersion] = useState<{ version: string; update_available: boolean } | null>(null)
  // Detecta, desde CUALQUIER página (no solo /actualizaciones), que una
  // actualización que estaba aprobada/programada ya terminó -por si el
  // admin navegó a otro lado mientras esperaba la hora programada-. Mismo
  // diseño de dos efectos que Actualizaciones.tsx: nada de lógica de
  // timing manual, solo comparar valores en cada render.
  const [, setCommitVigilado] = useState<string | null>(null)
  const [actualizado, setActualizado] = useState(false)
  const fastPollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  // Flanco de bajada de "vigilando", igual que en Actualizaciones.tsx: avisa
  // apenas el ciclo activo termina, sin depender de que check.local_commit
  // ya se haya refrescado -puede quedar rezagado un rato, y ahí la
  // detección vieja (solo por diff de commit) nunca disparaba.
  const veniaVigilandoRef = useRef(false)

  const readOnly = !canWrite()

  const checkPending = () => {
    api.getPending().then(r => setPending(r.dirty)).catch(() => {})
  }

  const checkVersion = () => {
    api.getUpdateStatus()
      .then(r => {
        setVersion({ version: r.version_actual, update_available: !!r.check?.update_available })
        const enCurso = r.apply?.status === 'running' || r.apply?.status === 'verificando'
        const yaVencida = !!(r.request?.approved && r.request?.scheduled_at
          && new Date(r.request.scheduled_at).getTime() <= Date.now())
        const vigilando = enCurso || yaVencida
        if (vigilando) {
          setCommitVigilado(prev => prev ?? (r.check?.local_commit ?? null))
          if (!fastPollRef.current) {
            fastPollRef.current = setInterval(checkVersion, 4000)
          }
        } else if (fastPollRef.current) {
          clearInterval(fastPollRef.current)
          fastPollRef.current = null
        }
        setCommitVigilado(prev => {
          if (prev && r.check?.local_commit && r.check.local_commit !== prev) {
            setActualizado(true)
            return null
          }
          return prev
        })
        // El ciclo activo acaba de terminar: avisar sin depender de que el
        // commit ya se haya refrescado (ver el comentario del ref arriba).
        if (veniaVigilandoRef.current && !vigilando) {
          setActualizado(true)
          setCommitVigilado(null)
        }
        veniaVigilandoRef.current = vigilando
      })
      .catch(() => {})
  }

  useEffect(() => {
    checkPending()
    checkVersion()
    const interval = setInterval(siVisible(checkPending), 5000)
    // La comprobación real contra GitHub la hace el backend cada 6 h; acá
    // solo se relee el estado ya calculado, así que alcanza con sondear
    // bastante menos seguido -salvo mientras haya un ciclo activo, ver
    // checkVersion(), que ahí pasa a cada 4s por su cuenta-.
    const intervalVersion = setInterval(siVisible(checkVersion), 5 * 60 * 1000)
    // Refresco inmediato cuando una pantalla guarda un cambio que requiere
    // Aplicar, en vez de esperar hasta 5s a que llegue el próximo sondeo.
    window.addEventListener('squidmanager:cambio-pendiente', checkPending)
    return () => {
      clearInterval(interval)
      clearInterval(intervalVersion)
      if (fastPollRef.current) clearInterval(fastPollRef.current)
      window.removeEventListener('squidmanager:cambio-pendiente', checkPending)
    }
  }, [])

  const handleLogout = async () => {
    // Cierra la sesión también en el servidor; si falla (sin red, token ya caducado) se sale igual.
    await api.logout().catch(() => undefined)
    clearToken()
    navigate('/login')
  }

  const showToast = (msg: string, type: 'success' | 'error' | 'warning') => {
    setToast({ msg, type })
    // Igual que el toast compartido (ver components/Toast.tsx): error y
    // warning se quedan hasta que el usuario los cierra a proposito. Un
    // fallo real de "Aplicar cambios" (ACL invalida, error de Squid, etc.)
    // que desaparece solo a los 6s no deja tiempo ni de leerlo -reportado
    // en vivo por un usuario que no llego a copiar el mensaje-.
    if (type === 'success') {
      setTimeout(() => setToast(null), 6000)
    }
  }

  const handleApply = async () => {
    if (!canWrite()) {
      showToast(traducir("Tu cuenta es de solo lectura: no puede aplicar cambios."), 'warning')
      return
    }
    setApplying(true)
    setApplyProgress({ paso: '', pct: 0 })
    setToast(null)
    // La petición de aplicar puede tardar varios minutos con una ACL de
    // archivo grande (ver squid_service.py); este intervalo aparte solo
    // consulta EN QUÉ PASO va, para poder mostrar una barra en vez de dejar
    // el botón girando sin ninguna pista de si sigue vivo.
    const poll = setInterval(() => {
      api.getApplyProgress().then(p => setApplyProgress({ paso: p.paso, pct: p.pct })).catch(() => {})
    }, 800)
    try {
      const result = await api.applyConfig()
      if (result.status === 'ok') {
        showToast(traducir("Cambios aplicados. Squid está usando la configuración nueva."), 'success')
        setPending(false)
      } else {
        showToast(result.message, 'warning')
      }
    } catch (e) {
      showToast(mensajeError(e), 'error')
    } finally {
      clearInterval(poll)
      setApplying(false)
      setApplyProgress(null)
      checkPending()
    }
  }

  // Dashboard vive fuera de los grupos colapsables: es lo primero que ve
  // el admin al loguearse, tiene que estar a un clic sin abrir nada -antes
  // ese lugar fijo lo ocupaba Asistente, que ahora pasa a vivir dentro del
  // grupo "Ayuda" (uso frecuente pero no es lo que se espera ver de
  // entrada al abrir el panel).
  const dashboard: Item = { to: '/', label: traducir("Dashboard"), Icon: IconDashboard }

  // Reorganizado en 5 grupos en vez de 3 (2026-09-09): "Sistema" habia
  // crecido a 9 items, dificil de escanear, y no habia ningun lugar para
  // reportes/estadisticas (actividad de red, cache, cuotas) ni para una futura
  // seccion de cluster/monitoreo centralizado. El grupo "central" (2026-09-19)
  // es esa seccion, agregada recien cuando la funcion existio, no antes: un
  // grupo vacio no aporta nada al menu.
  // Los grupos sin items no se renderizan (ver el filter() de abajo), asi
  // que agregar "Reportes y estadisticas" como grupo ya armado, aunque
  // estos items no existen todavia.
  const grupos: Grupo[] = [
    {
      id: 'vigilancia',
      titulo: traducir("Vigilancia"),
      Icon: IconEye,
      items: [
        { to: '/logs', label: traducir("Registros"), Icon: IconLogs },
        { to: '/logs-historico', label: traducir("Histórico"), Icon: IconArchive },
        { to: '/audit', label: traducir("Auditoría"), Icon: IconAudit },
      ],
    },
    {
      id: 'reportes',
      titulo: traducir("Análisis"),
      Icon: IconActivity,
      items: [
        { to: '/reportes/actividad', label: traducir("Actividad de red"), Icon: IconGauge },
        { to: '/reportes/cache', label: traducir("Estado del caché"), Icon: IconArchive },
        { to: '/reportes/rendimiento', label: traducir("Latencia y errores"), Icon: IconRefresh },
        { to: '/reportes/tendencias', label: traducir("Tendencias"), Icon: IconActivity },
        { to: '/reportes/panorama', label: traducir("Panorama"), Icon: IconDashboard },
        // Cuotas por usuario/grupo se suma aca cuando exista.
      ],
    },
    {
      id: 'politicas',
      titulo: traducir("Gestión"),
      Icon: IconShield,
      items: [
        { to: '/users', label: traducir("Usuarios"), Icon: IconUsers },
        { to: '/groups', label: traducir("Grupos"), Icon: IconGroups },
        { to: '/acls', label: traducir("ACLs"), Icon: IconTag },
        { to: '/categorias', label: traducir("Categorías de dominios"), Icon: IconArchive },
        { to: '/rules', label: traducir("Reglas de acceso"), Icon: IconRules },
        { to: '/delay-pools', label: traducir("Ancho de banda"), Icon: IconGauge },
        { to: '/cuotas', label: traducir("Cuotas"), Icon: IconGauge },
        { to: '/buscar', label: traducir("Buscar referencias"), Icon: IconSearch },
      ],
    },
    {
      id: 'integraciones',
      titulo: traducir("Integraciones"),
      Icon: IconGlobe,
      items: [
        { to: '/ldap', label: 'LDAP', Icon: IconLink },
        { to: '/kerberos', label: 'Kerberos', Icon: IconKey },
        { to: '/syslog', label: traducir("Syslog externo"), Icon: IconSend },
        { to: '/parent-proxy', label: traducir("Proxy padre"), Icon: IconLink },
        { to: '/notifications', label: traducir("Notificaciones"), Icon: IconBell },
      ],
    },
    {
      id: 'sistema',
      titulo: traducir("Sistema"),
      Icon: IconTool,
      items: [
        { to: '/certificate', label: traducir("Certificado"), Icon: IconLock },
        { to: '/settings', label: traducir("Configuración"), Icon: IconSettings },
        { to: '/smtp', label: traducir("SMTP"), Icon: IconMail },
        { to: '/modulos', label: traducir("Módulos"), Icon: IconTool },
        { to: '/backup', label: traducir("Backup y migración"), Icon: IconBackup },
        ...(isSuperadmin() ? [{ to: '/admins', label: traducir("Administradores"), Icon: IconShield }] : []),
      ],
    },
    {
      id: 'ayuda',
      titulo: traducir("Ayuda"),
      Icon: IconInfo,
      items: [
        ...(modulos.asistente ? [{ to: '/asistente', label: traducir("Asistente AI"), Icon: IconAssistant }] : []),
        { to: '/documentacion', label: traducir("Documentación"), Icon: IconFile },
        { to: '/contacto', label: traducir("Contacto"), Icon: IconMail },
      ],
    },
  ].filter(g => g.items.length > 0 && (g.id !== 'reportes' || modulos.analisis))

  const grupoActivoId = grupos.find(g => g.items.some(it => it.to === '/'
    ? location.pathname === '/'
    : location.pathname.startsWith(it.to)))?.id

  // Acordeon exclusivo: como mucho un grupo abierto a la vez, para que el
  // menu no vuelva a crecer aunque haya 5 secciones. Mientras el admin no
  // haya tocado nada (grupoManual === null, primera carga sin preferencia
  // guardada) se abre solo el grupo de la pagina en la que esta parado.
  // En cuanto hace clic en un encabezado, esa eleccion manda del todo -
  // incluso pudiendo dejar TODO cerrado ('' guardado a proposito, no
  // null-, que el usuario pidio explicitamente poder hacer- y ya no se
  // fuerza a abrir el grupo activo solo por estar navegando ahi: es el
  // comportamiento esperado de un acordeon normal, no una excepcion.
  const grupoAbierto = (id: string) =>
    grupoManual === null ? id === grupoActivoId : grupoManual === id

  const toggleGrupo = (id: string) => {
    const nuevo = grupoAbierto(id) ? '' : id
    setGrupoManual(nuevo)
    try {
      localStorage.setItem(CLAVE_ABIERTO, nuevo)
    } catch {
      // localStorage puede fallar (modo privado, cuota) -no es critico,
      // la preferencia simplemente no sobrevive al reload.
    }
  }

  const navClass = ({ isActive }: { isActive: boolean }) =>
    [
      'flex items-center gap-3 px-2.5 py-2.5 rounded-lg text-[15.5px] transition',
      isActive
        ? 'text-white font-semibold bg-white/[.14] ring-1 ring-inset ring-brand-300/25'
        : 'text-[#B9D2E0] font-medium hover:bg-white/[.07] hover:text-white',
    ].join(' ')

  return (
    <div className="min-h-screen flex bg-ground">
      {/* ---------- Barra lateral ---------- */}
      <aside
        className="w-[248px] fixed h-screen flex flex-col overflow-y-auto z-20"
        style={{ background: 'var(--side-gradient)' }}
      >
        {/* Trama de circuito, guiño a los del logo */}
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 opacity-[.16]"
          style={{
            backgroundImage:
              'linear-gradient(to right, rgba(127,208,226,.5) 1px, transparent 1px),' +
              'linear-gradient(to bottom, rgba(127,208,226,.5) 1px, transparent 1px)',
            backgroundSize: '34px 34px',
            maskImage: 'radial-gradient(circle at 30% 10%, #000 0%, transparent 62%)',
            WebkitMaskImage: 'radial-gradient(circle at 30% 10%, #000 0%, transparent 62%)',
          }}
        />

        {/* Marca: lleva al Dashboard, como es esperable en cualquier panel. */}
        <NavLink to="/" className="relative flex items-center gap-3 px-4 pt-5 pb-4">
          <img
            src="/brand/logo-128.png"
            alt=""
            width={42}
            height={40}
            className="w-[42px] h-auto"
            style={{ filter: 'drop-shadow(0 0 10px rgba(127,208,226,.28))' }}
          />
          <div className="flex flex-col leading-tight">
            <span className="text-[17px] font-extrabold text-white tracking-tight">{traducir("SquidManager")}</span>
            <span className="text-[10.5px] font-semibold uppercase tracking-[.1em] text-brand-300">{traducir("Proxy")}</span>
          </div>
        </NavLink>

        {/* Versión + aviso de actualización disponible */}
        {version && (
          <NavLink
            to="/actualizaciones"
            className="relative mx-4 mb-3 flex items-center justify-between px-2.5 py-1.5 rounded-lg
                       text-[11px] font-medium text-[#B9D2E0]/75 hover:bg-white/[.07] hover:text-white transition"
            title={traducir("Ver actualizaciones")}
          >
            <span className="font-mono">v{version.version}</span>
            <span className="relative">
              <IconBell className={`w-[15px] h-[15px] ${version.update_available ? 'text-brand-300' : 'opacity-50'}`} />
              {version.update_available && (
                <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-warn ring-2 ring-[#0f2f4a]" />
              )}
            </span>
          </NavLink>
        )}

        {/* Navegación */}
        <nav className="relative flex-1 px-3 pb-3">
          {/* Dashboard: fijo, fuera de los grupos colapsables -es lo primero
              que se espera ver al entrar, tiene que estar a un clic. */}
          {/* Panel central: opción suelta sobre el Dashboard, solo si el módulo
              está activado en Sistema → Módulos (apagado por defecto). */}
          {modulos.panel_central && (
            <NavLink to="/panel-central" className={(p) => `${navClass(p)} mb-1`}>
              {({ isActive }) => (
                <>
                  <IconGlobe className={`w-[21px] h-[21px] flex-none ${isActive ? 'text-brand-300' : 'opacity-85'}`} />
                  {traducir("Panel central")}
                </>
              )}
            </NavLink>
          )}
          <NavLink to={dashboard.to} end className={(p) => `${navClass(p)} mb-2`}>
            {({ isActive }) => (
              <>
                <dashboard.Icon className={`w-[21px] h-[21px] flex-none ${isActive ? 'text-brand-300' : 'opacity-85'}`} />
                {dashboard.label}
              </>
            )}
          </NavLink>

          {grupos.map(grupo => {
            const abierto = grupoAbierto(grupo.id)
            return (
              <div key={grupo.id} className="mt-3 first:mt-1">
                {/* Encabezado: etiqueta de seccion, no un boton mas -sin caja
                    de fondo, con icono propio y una linea divisoria fina en
                    vez del bg-white/[.10] solido de antes (que se leia igual
                    que un item mas de la lista, mismo tamano de caja). */}
                <button
                  type="button"
                  onClick={() => toggleGrupo(grupo.id)}
                  aria-expanded={abierto}
                  className={[
                    'w-full flex items-center gap-2 px-2.5 pb-1.5 border-b',
                    'text-[12px] font-medium uppercase tracking-[.12em] transition',
                    abierto
                      ? 'text-white border-white/[.14]'
                      : 'text-[#8FB3C9] border-white/[.08] hover:text-white',
                  ].join(' ')}
                >
                  <grupo.Icon className={`w-[15px] h-[15px] flex-none ${abierto ? 'text-brand-300' : 'opacity-80'}`} />
                  <span className="flex-1 text-left">{grupo.titulo}</span>
                  <IconChevronDown
                    className={`w-3.5 h-3.5 flex-none transition-transform ${abierto ? 'text-brand-300' : 'opacity-70 -rotate-90'}`}
                  />
                </button>
                {abierto && (
                  // Sangria + guia vertical: conecta visualmente los items con
                  // su encabezado, en vez de agruparlos solo por proximidad.
                  <div className="flex flex-col gap-0.5 mt-1.5 ml-[9px] pl-3 border-l border-white/[.10]">
                    {grupo.items.map(({ to, label, Icon }) => (
                      <NavLink key={to} to={to} end={to === '/'} className={navClass}>
                        {({ isActive }) => (
                          <>
                            <Icon className={`w-[21px] h-[21px] flex-none ${isActive ? 'text-brand-300' : 'opacity-85'}`} />
                            {label}
                          </>
                        )}
                      </NavLink>
                    ))}
                  </div>
                )}
              </div>
            )
          })}
        </nav>

        {/* Pie: aplicar cambios y sesión */}
        <div className="relative px-3 pb-4 pt-3 border-t border-white/10">
          {!readOnly && (
            <>
              <button
                onClick={handleApply}
                disabled={applying}
                className={`w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-[10px]
                            text-[14px] font-bold text-white transition
                            ${applying ? 'opacity-60 cursor-not-allowed' : 'hover:brightness-110'}`}
                style={{
                  background: pending
                    ? 'linear-gradient(135deg, #E0A036, #C77C15)'
                    : 'linear-gradient(135deg, var(--brand-400), var(--brand-500))',
                  boxShadow: pending
                    ? '0 4px 14px -4px rgba(199,124,21,.6)'
                    : '0 4px 14px -4px rgba(72,179,208,.6)',
                }}
              >
                {applying ? (
                  <>
                    <IconSpinner className="w-4 h-4 animate-spin" />{traducir("Aplicando…")}</>
                ) : (
                  <>
                    <IconBolt className="w-4 h-4" />{traducir("Aplicar cambios")}</>
                )}
              </button>
              {applying ? (
                <div className="mt-2">
                  <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
                    <div
                      className="h-full rounded-full transition-all duration-500 ease-out"
                      style={{
                        width: `${Math.max(applyProgress?.pct || 0, 6)}%`,
                        background: 'linear-gradient(90deg, var(--brand-400), var(--brand-500))',
                      }}
                    />
                  </div>
                  <p className="text-[11px] text-center mt-1.5 text-[#B9D2E0]/70">
                    {(applyProgress?.paso && PASO_LABELS[applyProgress.paso]) || traducir("Aplicando…")}
                  </p>
                </div>
              ) : (
                <p className="text-[11px] text-center mt-2 text-[#B9D2E0]/60">
                  {pending
                    ? traducir("Hay cambios sin aplicar")
                    : traducir("Squid está al día")}
                </p>
              )}
            </>
          )}

          <div className="mt-3 pt-3 border-t border-white/10 flex flex-col gap-0.5">
            {/* Selector de idioma. Cambiarlo recarga la pagina: los textos se
                resuelven al cargar el modulo, asi que es la unica forma de que
                toda la interfaz quede coherente de una vez. */}
            <label className="flex items-center gap-3 px-2.5 py-2.5 rounded-lg text-[15px] font-medium
                              text-[#B9D2E0] hover:bg-white/[.07] hover:text-white transition cursor-pointer">
              <IconGlobe className="w-[19px] h-[19px] flex-none opacity-85" />
              <select
                aria-label={traducir("Idioma")}
                value={idiomaActual()}
                onChange={e => cambiarIdioma(e.target.value as Idioma)}
                className="bg-transparent border-0 outline-none cursor-pointer w-full text-[15px]"
              >
                {IDIOMAS.map(i => (
                  <option key={i.codigo} value={i.codigo} className="text-ink">
                    {i.nombre}
                  </option>
                ))}
              </select>
            </label>
            <NavLink
              to="/cambiar-contrasena"
              className="flex items-center gap-3 px-2.5 py-2.5 rounded-lg text-[15px] font-medium
                         text-[#B9D2E0] hover:bg-white/[.07] hover:text-white transition"
            >
              <IconKey className="w-[19px] h-[19px] flex-none opacity-85" />{traducir("Cambiar contraseña")}</NavLink>
            <button
              onClick={handleLogout}
              className="flex items-center gap-3 px-2.5 py-2.5 rounded-lg text-[15px] font-medium
                         text-[#B9D2E0] hover:bg-danger/25 hover:text-white transition text-left"
            >
              <IconLogout className="w-[19px] h-[19px] flex-none opacity-85" />{traducir("Cerrar sesión")}</button>
          </div>
        </div>
      </aside>

      {/* ---------- Contenido ---------- */}
      <main className="flex-1 ml-[248px] min-w-0">
        {/* Aviso global de cambios sin aplicar: antes solo se veía en el
            Dashboard (o entrecerrando los ojos al botón de la barra
            lateral, que solo cambia de color) -en cualquier otra pantalla,
            guardar un cambio no dejaba ninguna señal visible de que hacía
            falta un paso más. Vive acá, en Layout, para que aparezca en
            TODA página sin que cada una tenga que implementarlo por su
            cuenta. */}
        {pending && !readOnly && !applying && (
          <div className="flex items-center gap-3 px-6 py-2 text-[13px] font-medium border-b"
               style={{ background: 'var(--warn-soft)', color: 'var(--warn)', borderColor: 'var(--warn)' }}>
            <IconBolt className="w-4 h-4 flex-none" />
            <span className="flex-1">
              {traducir("Hay cambios sin aplicar: Squid sigue usando la configuración anterior hasta que pulses «Aplicar cambios».")}
            </span>
            <button
              onClick={handleApply}
              className="flex-none px-3 py-1 rounded-md text-xs font-bold text-white transition"
              style={{ background: 'var(--warn)' }}
            >
              {traducir("Aplicar ahora")}
            </button>
          </div>
        )}
        {actualizado && (
          <div className="flex items-center gap-3 px-6 py-2 text-[13px] font-medium border-b"
               style={{ background: 'var(--ok-soft)', color: 'var(--ok)', borderColor: 'var(--ok)' }}>
            <IconBell className="w-4 h-4 flex-none" />
            <span className="flex-1">
              {traducir("Se aplicó una actualización de SquidManager. Recargá la página para ver la versión nueva.")}
            </span>
            <button
              onClick={() => window.location.reload()}
              className="flex-none px-3 py-1 rounded-md text-xs font-bold text-white transition"
              style={{ background: 'var(--ok)' }}
            >
              {traducir("Recargar")}
            </button>
          </div>
        )}
        {readOnly && (
          <div className="flex items-center gap-2 px-6 py-2 text-[13px] font-medium bg-warn-soft text-warn border-b border-warn/20">
            <IconEye className="w-4 h-4 flex-none" />
            Cuenta de solo lectura ({getRole()}): puedes consultarlo todo, pero no guardar cambios.
          </div>
        )}
        <Outlet />
        <ConfirmHost />
      </main>

      {/* ---------- Aviso emergente ---------- */}
      {toast && (
        <div className="fixed bottom-6 right-6 z-50 animate-slide-in max-w-md">
          <div
            className={`card flex items-start gap-3 p-4 shadow-lg
              ${toast.type === 'success' ? 'note-ok' : toast.type === 'warning' ? 'note-warn' : 'note-danger'}`}
          >
            <span
              className={`stat-icon flex-none ${
                toast.type === 'success' ? 'stat-icon-ok' : toast.type === 'warning' ? 'stat-icon-warn' : ''
              }`}
              style={toast.type === 'error' ? { background: 'var(--danger-soft)', color: 'var(--danger)' } : undefined}
            >
              {toast.type === 'success' ? <IconShield /> : <IconBolt />}
            </span>
            <p className="text-[13.5px] text-ink-2 leading-snug flex-1">{toast.msg}</p>
            <button
              onClick={() => setToast(null)}
              aria-label={traducir("Cerrar")}
              className="flex-none text-ink-3 hover:text-ink pt-1"
            >
              <IconClose className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
