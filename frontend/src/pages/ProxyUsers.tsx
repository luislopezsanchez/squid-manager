import { siVisible } from '../utils/visible'
import { traducir } from '../i18n'
import { useState, useEffect, useMemo, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, notificarCambioPendiente } from '../api/client'
import { useToast } from '../components/Toast'
import { LoadingState, ErrorState } from '../components/AsyncState'
import { IconClose, IconEdit, IconKey, IconTrash, IconBan, IconCheck, IconDownload, IconUpload, IconSpinner } from '../components/Icons'
import { formatBytes } from '../utils/format'
import Pagination from '../components/Pagination'
import { usePaginacion } from '../hooks/usePaginacion'
import { PERIODO_LABELS } from '../utils/quotaUnits'
import { confirmar } from '../components/ConfirmDialog'
import { CredencialesModal, ImportarUsuariosModal } from '../components/UsuariosMasivo'
import { useDescarga } from '../utils/descarga'
import { LocalUser, LdapUserRow, UnifiedUser, Quota, formatFechaHora, formatFecha } from './proxyUsers/partes'
import { PasswordModal, QuotaModal, ModalCrearUsuario, ModalEditarUsuario, ThOrden } from './proxyUsers/modales'
import { mensajeError } from '../utils/errores'

export default function ProxyUsers() {
  const [localUsers, setLocalUsers] = useState<LocalUser[]>([])
  const [ldapUsers, setLdapUsers] = useState<LdapUserRow[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)
  const [showForm, setShowForm] = useState(false)
  const [newUser, setNewUser] = useState({ username: '', display_name: '', email: '', password: '' })
  const [error, setError] = useState('')
  // La búsqueda vive en la URL (?q=...), no solo en useState: así
  // sobrevive a un F5 -antes se perdía en cada recarga real de la página,
  // aunque el sondeo silencioso de más abajo ya no la perdiera con cada
  // refresco de datos. Pedido en vivo, 2026-09-27 (segunda vez que se pide
  // esto mismo).
  const [urlParams, setUrlParams] = useSearchParams()
  const [search, setSearchState] = useState(() => urlParams.get('q') || '')
  const setSearch = (v: string) => {
    setSearchState(v)
    setUrlParams(prev => {
      const next = new URLSearchParams(prev)
      if (v) next.set('q', v)
      else next.delete('q')
      return next
    }, { replace: true })
  }
  const [sourceFilter, setSourceFilter] = useState<'all' | 'local' | 'ldap'>('all')
  const [statusFilter, setStatusFilter] = useState<'all' | 'enabled' | 'disabled'>('all')
  // Mismo patrón que `search` (?q=...): vive en la URL para que el enlace
  // "ver todos" de la tarjeta "Usuarios conectados ahora" del Dashboard
  // pueda entrar directo con el filtro ya puesto (/users?conectado=1), en
  // vez de un modal con su propia lista y buscador -pedido en vivo,
  // 2026-09-28.
  const [connectedFilter, setConnectedFilterState] = useState<'all' | 'connected'>(
    () => urlParams.get('conectado') === '1' ? 'connected' : 'all'
  )
  const setConnectedFilter = (v: 'all' | 'connected') => {
    setConnectedFilterState(v)
    setUrlParams(prev => {
      const next = new URLSearchParams(prev)
      if (v === 'connected') next.set('conectado', '1')
      else next.delete('conectado')
      return next
    }, { replace: true })
  }
  // Quién está conectado ahora mismo (para el filtro de arriba) -se carga
  // junto con grupos/cuotas, mismo criterio: metadata secundaria que no
  // debe retrasar mostrar la lista de usuarios en sí.
  const [connectedUsers, setConnectedUsers] = useState<Set<string>>(new Set())
  const [passwordModalFor, setPasswordModalFor] = useState<LocalUser | null>(null)
  const [editModalFor, setEditModalFor] = useState<LocalUser | null>(null)
  // null = cerrado; string[] con 1 elemento = editar la cuota de ese
  // usuario; con más de uno = aplicar la misma cuota en bloque.
  const [quotaModalFor, setQuotaModalFor] = useState<string[] | null>(null)
  // Nombre -> grupos a los que pertenece. La membresía se guarda por nombre
  // de usuario, no por id, así que sirve igual para locales y para LDAP.
  const [groupsByUser, setGroupsByUser] = useState<Map<string, string[]>>(new Map())
  // Nombre -> cuota, si tiene una configurada. Igual que groupsByUser: se
  // carga aparte y se cruza por username, sirve para locales y LDAP por
  // igual.
  const [quotasByUser, setQuotasByUser] = useState<Map<string, Quota>>(new Map())
  // Selección para aplicar una cuota a varios usuarios de una vez -sin
  // esto, ponerle una cuota a 50 usuarios importados de AD era repetir el
  // mismo formulario 50 veces.
  const [selected, setSelected] = useState<Set<string>>(new Set())
  // Orden de la tabla: clic en el encabezado alterna ascendente/descendente.
  type ClaveOrden = 'usuario' | 'origen' | 'estado' | 'conexion' | 'grupos' | 'cuota' | 'creado'
  const [orden, setOrden] = useState<{ clave: ClaveOrden; asc: boolean }>({ clave: 'usuario', asc: true })
  const alternarOrden = (clave: ClaveOrden) =>
    setOrden(o => o.clave === clave ? { clave, asc: !o.asc } : { clave, asc: true })
  const [credenciales, setCredenciales] = useState<{ usuario: string; password: string }[] | null>(null)
  const [importarAbierto, setImportarAbierto] = useState(false)
  const [formatoExport, setFormatoExport] = useState<'csv' | 'xlsx'>('xlsx')
  const [masivoBusy, setMasivoBusy] = useState(false)
  // Acciones "en vuelo" por fila, para poder deshabilitar el botón exacto que
  // se apretó y mostrar que está trabajando. Sin esto, bloquear a alguien
  // (que reinicia Squid para purgar credenciales, unos segundos) no daba
  // ninguna señal visual: parecía que el botón no hacía nada, e invitaba a
  // volver a apretarlo — lo que de hecho pasó y encadenó varias acciones
  // reales sobre las mismas cuentas.
  // La comprobación tiene que ser síncrona: `useState` no basta, porque su
  // actualización es asíncrona y varios clics disparados antes del primer
  // re-render leen todos el mismo estado "no pendiente" — es exactamente lo
  // que pasó al probar esto: tres clics seguidos en el mismo botón dispararon
  // tres peticiones reales. El ref se actualiza en el acto; el estado solo
  // se usa para forzar el re-render que muestra el botón deshabilitado.
  const pendingRef = useRef<Set<string>>(new Set())
  const [, forceRender] = useState(0)
  const rowKey = (u: { source: string; id: number }) => `${u.source}-${u.id}`
  const isPending = (u: { source: string; id: number }) => pendingRef.current.has(rowKey(u))
  const setRowPending = (u: { source: string; id: number }, on: boolean) => {
    if (on) pendingRef.current.add(rowKey(u)); else pendingRef.current.delete(rowKey(u))
    forceRender(v => v + 1)
  }
  const { showToast, ToastContainer } = useToast()
  const { descargando: exportando, descargar, etiqueta: etiquetaExport } = useDescarga(showToast)

  const loadUsers = (silent = false, conUsuarios = true) => {
    // silent=true (sondeo periódico, ver el useEffect de más abajo): no
    // vuelve a mostrar la pantalla de carga -eso vaciaba la tabla cada
    // pocos segundos-, solo refresca los datos por detrás. Antes la única
    // forma de ver el consumo de cuota actualizado era recargar la página
    // entera a mano, y eso perdía la búsqueda/filtro en curso -eran, en el
    // fondo, el mismo problema: no había ningún refresco en vivo. Pedido
    // en vivo, 2026-09-27.
    if (!silent) setLoading(true)
    if (conUsuarios) {
      // Cada llamada absorbe su propio error (que LDAP falle no debería tapar
      // la lista local, ni al revés) -pero eso significa que un fallo total
      // (los 2 servicios caídos a la vez, ej. bajo el límite de peticiones)
      // antes se veía como "no hay usuarios", sin ninguna pista de que en
      // realidad la carga falló. `usersFailed` distingue ambos casos.
      let usersFailed = false
      Promise.all([
        api.listUsers().catch(() => { usersFailed = true; return [] }),
        api.listLdapUsers().catch(() => { usersFailed = true; return [] }),
      ]).then(([local, ldap]) => {
        // Un sondeo silencioso que falla (red caída un instante, token por
        // vencer) no debe vaciar la tabla que ya se veía bien: se deja todo
        // como estaba y se reintenta en el próximo ciclo, sin mostrar ni un
        // error ni una lista vacía de la nada.
        if (silent && usersFailed) return
        setLocalUsers(local.map((u: any) => ({ ...u, source: 'local' as const })))
        setLdapUsers(ldap.map((u: any) => ({ ...u, source: 'ldap' as const })))
        setLoadError(usersFailed && local.length === 0 && ldap.length === 0)
      }).finally(() => setLoading(false))
    }

    // Grupos y cuotas son metadata secundaria (solo alimentan el badge de
    // grupo y la barra de cuota de cada fila) -se piden aparte, en vez de
    // en el mismo Promise.all de arriba, para que esperarlas no retrase
    // mostrar la lista de usuarios en sí. Antes las cuatro llamadas se
    // esperaban todas juntas, así que la más lenta de las cuatro (no
    // siempre la misma) demoraba la tabla entera aunque los usuarios ya
    // estuvieran listos.
    Promise.all([
      api.listGroups().catch(() => []),
      api.listQuotas().catch(() => []),
      // Endpoint liviano a propósito (no /panel/dashboard completo, que
      // calcula de más para lo que hace falta acá): pedir el dashboard
      // entero cada 8s desde esta pantalla -encima del propio sondeo de
      // 5s del Dashboard, si estaba abierto a la vez- alcanzaba a saturar
      // el pool de conexiones bajo carga real. Se vio en vivo, 2026-09-28:
      // Usuarios tardaba 10+ segundos en cargar y el filtro de conectados
      // llegaba vacío porque esa llamada pesada directamente fallaba por
      // lenta. Ver routes/metrics.py::usuarios_conectados_route.
      api.getUsuariosConectados().catch(() => []),
    ]).then(([groups, quotas, conectados]) => {
      const map = new Map<string, string[]>()
      for (const g of groups as { name: string; members: string[] }[]) {
        for (const username of g.members) {
          const actuales = map.get(username) ?? []
          actuales.push(g.name)
          map.set(username, actuales)
        }
      }
      setGroupsByUser(map)
      setQuotasByUser(new Map((quotas as Quota[]).map(q => [q.username, q])))
      setConnectedUsers(new Set(conectados as string[]))
    })
  }

  useEffect(() => {
    loadUsers()
    // La lista completa de usuarios (puede ser de miles, locales y LDAP) se vuelve a pedir cada ~minuto; cada 8 s solo
    // lo ligero que cambia a menudo (consumo de cuota, conectados, grupos). Auditoría 2026-12-24, REN-2.
    let ciclo = 0
    const interval = setInterval(siVisible(() => loadUsers(true, ++ciclo % 8 === 0)), 8000)
    return () => clearInterval(interval)
  }, [])

  // Tabla unificada: local y LDAP son la misma cosa desde el punto de vista
  // de "quién puede navegar por el proxy", solo cambia de dónde vienen las
  // credenciales. Verlos por separado obligaba a ir a dos páginas distintas
  // para responder una pregunta tan simple como "¿quién tiene acceso hoy?".
  const allUsers: UnifiedUser[] = useMemo(
    () => [...localUsers, ...ldapUsers].sort((a, b) => a.username.localeCompare(b.username)),
    [localUsers, ldapUsers]
  )

  const filteredUsers = useMemo(() => {
    const q = search.trim().toLowerCase()
    const filtrados = allUsers.filter(u => {
      if (sourceFilter !== 'all' && u.source !== sourceFilter) return false
      if (statusFilter === 'enabled' && !u.enabled) return false
      if (statusFilter === 'disabled' && u.enabled) return false
      if (connectedFilter === 'connected' && !connectedUsers.has(u.username)) return false
      if (!q) return true
      // El correo cuenta para todos (locales y LDAP): se puede buscar a alguien por su email.
      const haystack = `${u.username} ${u.display_name ?? ''} ${u.email ?? ''}`
      return haystack.toLowerCase().includes(q)
    })
    // Orden elegido con el clic en el encabezado (por defecto, por usuario).
    // Los empates se resuelven siempre por nombre para que el orden sea estable.
    const valor = (u: UnifiedUser): number | string => {
      switch (orden.clave) {
        case 'origen': return u.source
        case 'estado': return u.enabled ? 1 : 0
        case 'conexion': return connectedUsers.has(u.username) ? 1 : 0
        case 'grupos': return (groupsByUser.get(u.username) ?? []).length
        case 'cuota': {
          const c = quotasByUser.get(u.username)
          return c && c.quota_bytes ? c.quota_bytes_used / c.quota_bytes : -1
        }
        case 'creado': return u.created_at ? new Date(u.created_at).getTime() : 0
        default: return u.username.toLowerCase()
      }
    }
    const signo = orden.asc ? 1 : -1
    return filtrados.sort((a, b) => {
      const va = valor(a), vb = valor(b)
      const c = typeof va === 'number' && typeof vb === 'number' ? va - vb : String(va).localeCompare(String(vb))
      return c !== 0 ? c * signo : a.username.localeCompare(b.username)
    })
  }, [allUsers, search, sourceFilter, statusFilter, connectedFilter, connectedUsers, orden, groupsByUser, quotasByUser])

  const hayFiltros = search.trim() !== '' || sourceFilter !== 'all' || statusFilter !== 'all' || connectedFilter !== 'all'
  const limpiarFiltros = () => {
    setSearch(''); setSourceFilter('all'); setStatusFilter('all'); setConnectedFilter('all')
  }

  // Paginado en el cliente, no en el servidor: la lista ya se trae entera
  // (local + LDAP combinados, ver loadUsers) porque la búsqueda y los
  // filtros de arriba necesitan verla completa para funcionar -paginar en
  // el servidor hubiera significado perder la búsqueda entre páginas, o
  // rehacer toda esa lógica del lado del backend. Acá solo se corta cuántas
  // filas se DIBUJAN a la vez -con cientos de usuarios (LDAP importa
  // fácil esa cantidad) renderizar la tabla entera de golpe era lento y
  // poco práctico para navegar. Pedido en vivo, 2026-09-27.
  const USUARIOS_POR_PAGINA = 50
  const { pagina, setPagina, totalPaginas } = usePaginacion(filteredUsers.length, USUARIOS_POR_PAGINA)
  useEffect(() => { setPagina(0) }, [search, sourceFilter, statusFilter])
  const usuariosPagina = filteredUsers.slice(
    pagina * USUARIOS_POR_PAGINA, (pagina + 1) * USUARIOS_POR_PAGINA,
  )

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await api.createUser({
        username: newUser.username,
        display_name: newUser.display_name.trim() || undefined,
        email: newUser.email.trim() || undefined,
        password: newUser.password,
        enabled: true,
      })
      setNewUser({ username: '', display_name: '', email: '', password: '' })
      setShowForm(false)
      loadUsers()
      showToast(`Usuario "${newUser.username}" creado correctamente`)
    } catch (err) {
      setError(mensajeError(err))
      showToast(`Error: ${mensajeError(err)}`, 'error')
    }
  }

  const handleToggle = async (u: UnifiedUser) => {
    if (isPending(u)) return
    setRowPending(u, true)
    // Bloquear a alguien purga la caché de credenciales reiniciando Squid,
    // que tarda varios segundos. Sin este aviso, el botón deshabilitado y
    // el texto "Aplicando…" pueden pasar desapercibidos igual.
    if (u.enabled) showToast(traducir("Aplicando… puede tardar unos segundos (reinicia Squid)"), 'info')
    try {
      const result = u.source === 'local' ? await api.toggleUser(u.id) : await api.toggleLdapUser(u.id)
      loadUsers()
      showToast(`Usuario "${result.username}" ${result.enabled ? traducir('activado') : traducir('desactivado')}`)
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    } finally {
      setRowPending(u, false)
    }
  }

  const handleDelete = async (u: LocalUser) => {
    if (isPending(u)) return
    if (!(await confirmar(traducir("¿Eliminar este usuario?")))) return
    setRowPending(u, true)
    showToast(traducir("Eliminando… puede tardar unos segundos (reinicia Squid)"), 'info')
    try {
      await api.deleteUser(u.id)
      // Borrar un usuario que estaba en un grupo quita su membresía de las
      // ACLs del squid.conf -eso sí requiere Aplicar cambios-, pero uno sin
      // grupo no. Se notifica siempre: más barato que un GET de más al
      // topbar que dejar pasar el caso en que sí hacía falta.
      notificarCambioPendiente()
      loadUsers()
      showToast(traducir("Usuario eliminado correctamente"))
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    } finally {
      setRowPending(u, false)
    }
  }

  const handleSaveQuota = async (data: {
    quota_bytes: number; quota_period: string; quota_action: string
    quota_throttle_bytes_per_sec?: number
  }) => {
    if (!quotaModalFor) return
    if (quotaModalFor.length > 1) {
      const result = await api.setQuotaBulk(quotaModalFor, data)
      notificarCambioPendiente()
      loadUsers()
      setSelected(new Set())
      if (result.errores.length > 0) {
        showToast(traducir("{n} cuotas aplicadas, {m} con error: {detalle}", {
          n: result.aplicadas.length, m: result.errores.length, detalle: result.errores.join('; '),
        }), 'error')
      } else {
        showToast(traducir("Cuota aplicada a {n} usuarios", { n: result.aplicadas.length }))
      }
      return
    }
    const username = quotaModalFor[0]
    await api.setQuota(username, data)
    notificarCambioPendiente()
    loadUsers()
    showToast(traducir("Cuota de \"{u}\" guardada", { u: username }))
  }

  const handleRemoveQuota = async () => {
    if (!quotaModalFor || quotaModalFor.length !== 1) return
    const username = quotaModalFor[0]
    await api.removeQuota(username)
    notificarCambioPendiente()
    loadUsers()
    showToast(traducir("Cuota de \"{u}\" quitada", { u: username }))
  }

  const toggleSelected = (username: string) => {
    setSelected(prev => {
      const next = new Set(prev)
      if (next.has(username)) next.delete(username); else next.add(username)
      return next
    })
  }

  const toggleSelectedTodos = () => {
    setSelected(prev =>
      prev.size === filteredUsers.length ? new Set() : new Set(filteredUsers.map(u => u.username))
    )
  }

  // Acciones en bloque sobre la selección. Todas piden confirmación antes de
  // aplicarse; el backend hace el lote entero con un solo reinicio de Squid.
  const accionMasiva = async (accion: 'enable' | 'disable' | 'delete' | 'reset_password') => {
    const nombres = Array.from(selected)
    const n = nombres.length
    const textos = {
      enable: [traducir("¿Habilitar a {n} usuarios seleccionados? Podrán volver a navegar.", { n }), traducir("Habilitar"), 'normal'],
      disable: [traducir("¿Deshabilitar a {n} usuarios seleccionados? Dejarán de poder navegar hasta que los habilites.", { n }), traducir("Deshabilitar"), 'peligro'],
      delete: [traducir("¿Eliminar a {n} usuarios seleccionados? Se borran del sistema y de sus grupos, y no se puede deshacer. Los usuarios LDAP se omiten: se gestionan en el directorio.", { n }), traducir("Eliminar"), 'peligro'],
      reset_password: [traducir("¿Generar credenciales nuevas para {n} usuarios seleccionados? Sus contraseñas actuales dejarán de funcionar y verás las nuevas una sola vez. Los usuarios LDAP se omiten.", { n }), traducir("Generar credenciales"), 'peligro'],
    } as const
    const [mensaje, etiqueta, tono] = textos[accion]
    if (!(await confirmar(mensaje, { confirmar: etiqueta, tono: tono as 'normal' | 'peligro' }))) return
    setMasivoBusy(true)
    try {
      const r = await api.bulkUsers(accion, nombres)
      notificarCambioPendiente()
      loadUsers()
      setSelected(new Set())
      if (r.credenciales?.length) setCredenciales(r.credenciales)
      const aviso = r.omitidos?.length
        ? traducir("{ok} usuarios procesados, {om} omitidos: {detalle}", { ok: r.ok.length, om: r.omitidos.length, detalle: r.omitidos.slice(0, 3).map((o: any) => `${o.usuario} (${o.motivo})`).join('; ') })
        : traducir("{ok} usuarios procesados", { ok: r.ok.length })
      showToast(aviso, r.omitidos?.length ? 'warning' : 'success')
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    } finally {
      setMasivoBusy(false)
    }
  }

  const enabledCount = allUsers.filter(u => u.enabled).length

  return (
    <div className="p-6 md:p-7">
      <ToastContainer />
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="page-title">{traducir("Usuarios")}</h1>
          <p className="text-sm text-ink-3 mt-1">
            {allUsers.length} en total · {enabledCount} pueden navegar ahora mismo
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap justify-end">
          <button onClick={() => setImportarAbierto(true)} className="btn btn-outline" title={traducir("Carga masiva de usuarios desde un archivo CSV, Excel o de texto")}>
            <IconUpload />{traducir("Importar")}
          </button>
          <div className="inline-flex">
            <select value={formatoExport} onChange={e => setFormatoExport(e.target.value as 'csv' | 'xlsx')}
              className="input rounded-r-none w-[88px]" aria-label={traducir("Formato de exportación")}>
              <option value="xlsx">Excel</option>
              <option value="csv">CSV</option>
            </select>
            <button onClick={() => descargar(api.exportUsersUrl(formatoExport), `usuarios-${new Date().toISOString().slice(0, 10)}.${formatoExport}`, traducir('Usuarios exportados'))}
              disabled={exportando} className="btn btn-outline rounded-l-none border-l-0"
              title={traducir("Descarga la lista de usuarios (sin contraseñas)")}>
              {exportando ? <IconSpinner className="animate-spin" /> : <IconDownload />}{exportando ? etiquetaExport : traducir("Exportar")}
            </button>
          </div>
          <button
            onClick={() => { setNewUser({ username: '', display_name: '', email: '', password: '' }); setError(''); setShowForm(true) }}
            className="btn btn-primary"
          >
            {traducir('+ Nuevo Usuario Local')}
          </button>
        </div>
      </div>

      <div className="bg-blue-50 border border-blue-200 rounded-lg p-3 mb-6 text-xs text-blue-800">
        <strong>{traducir("Bloquear acceso")}</strong>{" "}
        {traducir("deshabilita al usuario: no puede navegar hasta que lo vuelvas a habilitar. Es la única forma de interrumpir a alguien de verdad — cambiar solo la contraseña no lo hace, porque el navegador reenvía la que ya tiene guardada sin preguntar nada mientras siga siendo válida. La validación de Squid vive 2 horas por defecto (configurable en credentialsttl).")}{" "}
        {traducir("Los usuarios LDAP se sincronizan desde LDAP / Active Directory, pero se habilitan y deshabilitan desde aquí.")}</div>

      {showForm && (
        <ModalCrearUsuario
          newUser={newUser} setNewUser={setNewUser} error={error}
          onSave={handleCreate} onClose={() => setShowForm(false)}
        />
      )}

      {/* Búsqueda y filtros: antes había que abrir dos páginas distintas
          (Usuarios y LDAP) para saber quién tenía acceso. */}
      <div className="flex flex-col sm:flex-row gap-3 mb-4">
        <input
          type="text"
          value={search}
          onChange={e => setSearch(e.target.value)}
          placeholder={traducir("Buscar por usuario, nombre o email…")}
          className="input flex-1"
        />
        <select value={sourceFilter} onChange={e => setSourceFilter(e.target.value as any)} className="input sm:w-44">
          <option value="all">{traducir("Todos los orígenes")}</option>
          <option value="local">{traducir("Solo locales")}</option>
          <option value="ldap">{traducir("Solo LDAP")}</option>
        </select>
        <select value={statusFilter} onChange={e => setStatusFilter(e.target.value as any)} className="input sm:w-44">
          <option value="all">{traducir("Cualquier estado")}</option>
          <option value="enabled">{traducir("Solo habilitados")}</option>
          <option value="disabled">{traducir("Solo deshabilitados")}</option>
        </select>
        <select value={connectedFilter} onChange={e => setConnectedFilter(e.target.value as any)} className="input sm:w-44">
          <option value="all">{traducir("Conectados o no")}</option>
          <option value="connected">{traducir("Solo conectados ahora")}</option>
        </select>
        {hayFiltros && (
          <button onClick={limpiarFiltros} className="btn btn-outline flex-none" title={traducir("Quita la búsqueda y todos los filtros")}>
            <IconClose />{traducir("Limpiar filtros")}
          </button>
        )}
      </div>

      {/* Barra de acción en bloque: solo aparece con algo seleccionado, para
          no ocupar espacio el resto del tiempo. Poner una cuota a 50
          usuarios uno por uno era justo la queja que motivó esto. */}
      {selected.size > 0 && (
        <div className="flex items-center justify-between bg-brand-50 border border-brand-200 rounded-lg px-4 py-2.5 mb-4">
          <span className="text-sm font-medium text-brand-700">
            {traducir("{n} seleccionados", { n: selected.size })}
          </span>
          <div className="flex items-center gap-2 flex-wrap justify-end">
            <button onClick={() => setQuotaModalFor(Array.from(selected))} disabled={masivoBusy} className="btn btn-primary btn-sm">
              {traducir("Aplicar cuota")}
            </button>
            <button onClick={() => accionMasiva('enable')} disabled={masivoBusy} className="btn btn-outline btn-sm"><IconCheck />{traducir("Habilitar")}</button>
            <button onClick={() => accionMasiva('disable')} disabled={masivoBusy} className="btn btn-outline btn-sm"><IconBan />{traducir("Deshabilitar")}</button>
            <button onClick={() => accionMasiva('reset_password')} disabled={masivoBusy} className="btn btn-outline btn-sm"><IconKey />{traducir("Generar credenciales")}</button>
            <button onClick={() => accionMasiva('delete')} disabled={masivoBusy} className="btn btn-danger btn-sm"><IconTrash />{traducir("Eliminar")}</button>
            {masivoBusy && <IconSpinner className="animate-spin w-4 h-4 text-ink-3" />}
            <button onClick={() => setSelected(new Set())} className="text-sm text-ink-3 hover:text-ink-2 ml-1">
              {traducir("Cancelar selección")}
            </button>
          </div>
        </div>
      )}

      {loading ? (
        <LoadingState />
      ) : loadError ? (
        <ErrorState onRetry={loadUsers} />
      ) : (
        <div className="card overflow-x-auto">
          <table className="table-panel">
            <thead>
              <tr>
                <th className="text-left px-2">
                  <input type="checkbox" checked={filteredUsers.length > 0 && selected.size === filteredUsers.length}
                    onChange={toggleSelectedTodos} title={traducir("Seleccionar todos")} />
                </th>
                <ThOrden clave="usuario" orden={orden} onClick={alternarOrden}>{traducir("Usuario")}</ThOrden>
                <ThOrden clave="origen" orden={orden} onClick={alternarOrden}>{traducir("Origen")}</ThOrden>
                <ThOrden clave="estado" orden={orden} onClick={alternarOrden}>{traducir("Estado")}</ThOrden>
                <ThOrden clave="conexion" orden={orden} onClick={alternarOrden}>{traducir("Conexión")}</ThOrden>
                <ThOrden clave="grupos" orden={orden} onClick={alternarOrden}>{traducir("Grupos")}</ThOrden>
                <ThOrden clave="cuota" orden={orden} onClick={alternarOrden}>{traducir("Cuota")}</ThOrden>
                <ThOrden clave="creado" orden={orden} onClick={alternarOrden}>{traducir("Creado")}</ThOrden>
                <th className="text-right">{traducir("Acciones")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-soft">
              {usuariosPagina.map(u => (
                <tr key={`${u.source}-${u.id}`} className="hover:bg-brand-50">
                  <td className="px-2 py-4">
                    <input type="checkbox" checked={selected.has(u.username)} onChange={() => toggleSelected(u.username)} />
                  </td>
                  <td className="px-6 py-4 font-medium text-ink">
                    <span className="inline-flex items-center gap-1.5">
                      {connectedUsers.has(u.username) && (
                        <span
                          className="w-1.5 h-1.5 rounded-full bg-ok flex-none"
                          title={traducir("Conectado ahora")}
                        />
                      )}
                      {u.username}
                    </span>
                    {u.display_name && (
                      <span className="block text-xs font-normal text-ink-3">{u.display_name}</span>
                    )}
                    {u.email && (
                      <span className="block text-xs font-normal text-ink-3">{u.email}</span>
                    )}
                  </td>
                  <td className="px-6 py-4">
                    <span className={`inline-flex px-2 py-1 text-xs font-medium rounded-full ${
                      u.source === 'local' ? 'bg-brand-50 text-brand-700' : 'bg-purple-50 text-purple-700'
                    }`}>
                      {u.source === 'local' ? 'Local' : 'LDAP'}
                    </span>
                    {u.source === 'ldap' && u.en_directorio === false && (
                      <span className="ml-1 inline-flex px-2 py-1 text-xs font-medium rounded-full pill-mute"
                        title={traducir("La última sincronización no encontró esta cuenta en el directorio.")}>
                        {traducir("Ausente del directorio")}
                      </span>
                    )}
                  </td>
                  <td className="px-6 py-4">
                    <span className={`inline-flex px-2 py-1 text-xs font-medium rounded-full ${
                      u.enabled ? 'pill-ok' : 'pill-danger'
                    }`}>
                      {u.enabled ? traducir('Activo') : traducir('Inactivo')}
                    </span>
                  </td>
                  <td className="px-6 py-4">
                    {/* Columna aparte del punto verde de la columna "Usuario"
                        (ese es para el vistazo rápido al escanear la lista;
                        acá es un estado explícito, mismo criterio que la
                        columna "Estado" de al lado) -pedido en vivo,
                        2026-09-28. */}
                    <span className={`inline-flex items-center gap-1.5 px-2 py-1 text-xs font-medium rounded-full ${
                      connectedUsers.has(u.username) ? 'pill-ok' : 'bg-line-soft text-ink-3'
                    }`}>
                      <span className={`w-1.5 h-1.5 rounded-full flex-none ${connectedUsers.has(u.username) ? 'bg-ok' : 'bg-ink-3'}`} />
                      {connectedUsers.has(u.username) ? traducir('En línea') : traducir('Desconectado')}
                    </span>
                  </td>
                  <td className="px-6 py-4">
                    {(groupsByUser.get(u.username) ?? []).length === 0 ? (
                      <span className="text-xs text-ink-3">—</span>
                    ) : (
                      <div className="flex flex-wrap gap-1 max-w-[220px]">
                        {(groupsByUser.get(u.username) ?? []).map(g => (
                          <span key={g} className="inline-flex px-2 py-0.5 text-xs font-medium rounded-full bg-line-soft text-ink-2">
                            {g}
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="px-6 py-4">
                    {(() => {
                      const cuota = quotasByUser.get(u.username)
                      if (!cuota) {
                        return (
                          <button onClick={() => setQuotaModalFor([u.username])} className="text-xs text-brand-700 hover:underline">
                            {traducir("Configurar")}
                          </button>
                        )
                      }
                      return (
                        <button onClick={() => setQuotaModalFor([u.username])} className="text-left group" title={traducir("Editar cuota")}>
                          <div className="text-xs text-ink-2 group-hover:text-brand-700">
                            {formatBytes(cuota.quota_bytes_used)} / {formatBytes(cuota.quota_bytes)}
                            <span className="text-ink-3"> · {PERIODO_LABELS[cuota.quota_period] || cuota.quota_period}</span>
                          </div>
                          {cuota.quota_next_reset && (
                            <div className="text-[11px] text-ink-3">{traducir("Se restablece")} {formatFechaHora(cuota.quota_next_reset)}</div>
                          )}
                          <div className="w-28 h-1.5 rounded-full bg-line-soft mt-1 overflow-hidden">
                            <div
                              className={`h-full rounded-full ${cuota.quota_bytes_used >= cuota.quota_bytes ? 'bg-danger' : cuota.quota_bytes_used / cuota.quota_bytes > 0.8 ? 'bg-warn' : 'bg-ok'}`}
                              style={{ width: `${Math.min(100, (cuota.quota_bytes_used / cuota.quota_bytes) * 100)}%` }}
                            />
                          </div>
                        </button>
                      )
                    })()}
                  </td>
                  <td className="px-6 py-4 text-sm text-ink-3">
                    {formatFecha(u.created_at)}
                  </td>
                  <td className="px-6 py-4 text-right whitespace-nowrap">
                    <div className="flex items-center justify-end gap-1">
                      {u.source === 'local' && (
                        <button onClick={() => setEditModalFor(u)}
                          className="btn-icon" title={traducir('Editar')}>
                          <IconEdit />
                        </button>
                      )}
                      <button onClick={() => handleToggle(u)}
                        disabled={isPending(u)}
                        className="btn-icon"
                        title={isPending(u) ? traducir('Aplicando…') : u.enabled ? traducir('Bloquea su acceso a internet hasta que lo habilites') : traducir('Permite que navegue a través del proxy')}>
                        {u.enabled ? <IconBan /> : <IconCheck />}
                      </button>
                      {u.source === 'local' && (
                        <>
                          <button onClick={() => setPasswordModalFor(u)}
                            disabled={isPending(u)}
                            className="btn-icon"
                            title={traducir("Genera una contraseña nueva, o establece una tú mismo")}>
                            <IconKey />
                          </button>
                          <button onClick={() => handleDelete(u)}
                            disabled={isPending(u)}
                            className="btn-icon btn-icon-danger"
                            title={isPending(u) ? traducir('Eliminando…') : traducir('Eliminar')}>
                            <IconTrash />
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {filteredUsers.length === 0 && (
                <tr>
                  <td colSpan={9} className="px-6 py-12 text-center text-ink-3">
                    {allUsers.length === 0
                      ? traducir('No hay usuarios. Crea el primero o sincroniza LDAP.') : traducir('Ningún usuario coincide con el filtro.')}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {filteredUsers.length > 0 && (
        <div className="mt-4">
          <Pagination pagina={pagina} totalPaginas={totalPaginas} total={filteredUsers.length}
            porPagina={USUARIOS_POR_PAGINA} onChange={setPagina} />
        </div>
      )}

      {passwordModalFor && (
        <PasswordModal
          username={passwordModalFor.username}
          onClose={() => { setPasswordModalFor(null); loadUsers() }}
          onGenerate={async () => {
            const result = await api.resetPassword(passwordModalFor.id)
            return result.new_password
          }}
          onSetPassword={async (password) => {
            await api.updateUser(passwordModalFor.id, { password })
          }}
        />
      )}

      {editModalFor && (
        <ModalEditarUsuario
          username={editModalFor.username}
          displayName={editModalFor.display_name ?? ''}
          email={editModalFor.email ?? ''}
          onClose={() => setEditModalFor(null)}
          onSave={async (displayName, email) => {
            await api.updateUser(editModalFor.id, { display_name: displayName || null, email })
            showToast(traducir('Usuario actualizado correctamente'))
            loadUsers()
          }}
        />
      )}

      {credenciales && <CredencialesModal credenciales={credenciales} onClose={() => setCredenciales(null)} />}

      {importarAbierto && (
        <ImportarUsuariosModal
          onClose={() => setImportarAbierto(false)}
          onImportado={(r) => {
            notificarCambioPendiente()
            loadUsers()
            showToast(traducir("Importación lista: {c} creados, {a} actualizados", { c: r.creados, a: r.actualizados }))
            if (r.credenciales.length) setCredenciales(r.credenciales)
          }}
        />
      )}

      {quotaModalFor && (
        <QuotaModal
          usernames={quotaModalFor}
          existing={quotaModalFor.length === 1 ? quotasByUser.get(quotaModalFor[0]) : undefined}
          onClose={() => setQuotaModalFor(null)}
          onSave={handleSaveQuota}
          onRemove={quotaModalFor.length === 1 ? handleRemoveQuota : undefined}
        />
      )}
    </div>
  )
}
