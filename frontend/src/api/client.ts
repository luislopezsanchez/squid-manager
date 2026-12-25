import { idiomaActual, traducir } from '../i18n'
const API_BASE = '/api'

/** Rango de fechas libre (timestamps unix), alternativa a las ventanas fijas
 * (1h/24h/7d/30d) para los reportes de Actividad de red. */
export type RangoFechas = { desde: number; hasta: number }

function _rangoQuery(rango?: RangoFechas): string {
  return rango ? `&desde=${rango.desde}&hasta=${rango.hasta}` : ''
}

export function getToken(): string | null {
  return localStorage.getItem('token')
}

export function setToken(token: string) {
  localStorage.setItem('token', token)
}

export function clearToken() {
  localStorage.removeItem('token')
  localStorage.removeItem('role')
  localStorage.removeItem('mustChangePassword')
}

/** Rol del administrador conectado: superadmin, admin o viewer. */
export function getRole(): string {
  return localStorage.getItem('role') || 'admin'
}

/** Quien entra con una cuenta local del proxy (no de administrador) solo ve el portal de autoservicio. */
export function isProxyUser(): boolean {
  return getRole() === 'user'
}

/** Un viewer solo consulta: la API rechaza cualquier escritura suya con 403. */
export function canWrite(): boolean {
  return getRole() !== 'viewer'
}

export function isSuperadmin(): boolean {
  return getRole() === 'superadmin'
}

// Layout sondea /squid/pending cada 5s para pintar "Aplicar cambios" en rojo.
// Sin esto, guardar un ajuste y mirar el botón antes de que pase ese sondeo
// hace parecer que el guardado no marcó nada pendiente. Cualquier pantalla
// que guarda un cambio que sí requiere Aplicar (ACLs, reglas, delay pools,
// ajustes generales, proxy padre, Kerberos) llama a esto justo después de
// guardar con éxito, y Layout refresca el indicador al instante en vez de
// esperar el próximo sondeo.
export function notificarCambioPendiente() {
  window.dispatchEvent(new Event('squidmanager:cambio-pendiente'))
}

/**
 * Convierte el `detail` de un error de FastAPI en un mensaje legible.
 *
 * Puede llegar como texto ("El usuario ya existe"), como una lista de
 * errores de validacion de Pydantic ([{loc, msg, type}, ...]) o ausente.
 */
function extraerMensajeError(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map(d => {
        if (d && typeof d === 'object' && 'msg' in d) {
          const campo = Array.isArray((d as any).loc) ? (d as any).loc.at(-1) : null
          return campo ? `${campo}: ${(d as any).msg}` : String((d as any).msg)
        }
        return typeof d === 'string' ? d : JSON.stringify(d)
      })
      .join(' · ')
  }
  return fallback
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    // Con FormData (subida de archivos) NO se fija Content-Type: el navegador
    // necesita poner el suyo con el boundary del multipart. Si lo forzamos a
    // application/json aquí, el backend no puede parsear el archivo.
    ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    // El backend traduce sus mensajes de error con esta cabecera. Se manda el
    // idioma ELEGIDO en el panel, no el del navegador: son cosas distintas, y
    // sin esto la aplicacion contestaria en espanol en cuanto algo fallara.
    'Accept-Language': idiomaActual(),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers as Record<string, string> || {}),
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers })

  if (res.status === 401) {
    clearToken()
    window.location.href = '/login'
    throw new Error('La sesión ha caducado. Vuelve a iniciar sesión.')
  }

  if (res.status === 403) {
    const error = await res.json().catch(() => ({ detail: null }))
    throw new Error(extraerMensajeError(error.detail, 'Tu cuenta no tiene permiso para esta acción'))
  }

  if (!res.ok) {
    // 413: lo corta nginx ANTES de que la peticion llegue al backend (ver
    // client_max_body_size en install-nativo.sh/frontend/nginx.conf), asi
    // que la respuesta es su pagina de error HTML de siempre, no JSON del
    // backend -res.json() falla, y sin este caso especial el usuario veia
    // el mensaje generico "Error 413" sin ninguna pista de que significa
    // ni que limite supero (reportado en vivo: una carga masiva de ACL con
    // un archivo grande).
    if (res.status === 413) {
      throw new Error(traducir('El archivo supera el tamaño máximo permitido (250 MB).'))
    }
    const error = await res.json().catch(() => ({ detail: null }))
    throw new Error(extraerMensajeError(error.detail, `Error ${res.status}`))
  }

  if (res.status === 204) return undefined as T
  return res.json()
}

// Los listados de usuarios (locales y LDAP) vienen paginados del servidor (máx. 5000 por petición). Las pantallas
// filtran y paginan en el navegador, así que piden todas las páginas: sin esto, con más de 1000 usuarios sólo
// se veían los primeros 1000 (y el resto no aparecía ni en búsquedas, ni en grupos, ni en cuotas).
const POR_PETICION = 5000
async function listarTodo(ruta: string): Promise<any[]> {
  const todos: any[] = []
  for (let offset = 0; ; offset += POR_PETICION) {
    const pagina = await request<any[]>(`${ruta}?limit=${POR_PETICION}&offset=${offset}`)
    todos.push(...pagina)
    if (pagina.length < POR_PETICION) return todos
  }
}

export interface EstadoCanal {
  estado: 'sin_actividad' | 'ok' | 'con_errores' | 'pausado'
  fallos_seguidos: number
  descartados: number
  ultimo_error: string | null
  ultimo_error_en: number | null
  ultimo_ok_en: number | null
  pausado_segundos: number
}

export const api = {
  // Función genérica para requests GET con query params
  request: <T = any>(path: string) => request<T>(path),

  // Fuera de /api a propósito, igual que en el backend: es lo que consulta
  // un balanceador o un monitor, y en la pantalla de login (sin token
  // todavía) sirve para mostrar la versión real que corre, no una que quedó
  // escrita a mano y se desincroniza con cada release.
  health: () => fetch('/health').then(r => r.json()),

  // Auth
  // Cierra la sesion en el servidor (auditoria 2026-12-24, ACC-3). fetch directo: un 401 aqui no debe redirigir.
  logout: () => {
    const token = getToken()
    return token
      ? fetch(`${API_BASE}/auth/logout`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } }).then(() => undefined)
      : Promise.resolve()
  },
  login: (username: string, password: string) => {
    const formData = new URLSearchParams()
    formData.append('username', username)
    formData.append('password', password)
    return fetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        'Accept-Language': idiomaActual(),
      },
      body: formData,
    }).then(async r => {
      if (!r.ok) {
        const err = await r.json().catch(() => ({ detail: null }))
        throw new Error(err.detail || 'Credenciales inválidas')
      }
      return r.json()
    })
  },

  // Proxy Users
  listUsers: () => listarTodo('/proxy-users/'),
  createUser: (data: any) => request<any>('/proxy-users/', { method: 'POST', body: JSON.stringify(data) }),
  updateUser: (id: number, data: any) => request<any>(`/proxy-users/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteUser: (id: number) => request<void>(`/proxy-users/${id}`, { method: 'DELETE' }),
  toggleUser: (id: number) => request<any>(`/proxy-users/${id}/toggle`, { method: 'PATCH' }),
  // Acciones en bloque, carga masiva y exportación de usuarios
  bulkUsers: (action: 'enable' | 'disable' | 'delete' | 'reset_password', usernames: string[]) =>
    request<any>('/proxy-users/bulk', { method: 'POST', body: JSON.stringify({ action, usernames }) }),
  importUsers: (file: File, modo: string, simular: boolean) => {
    const f = new FormData()
    f.append('file', file)
    f.append('modo', modo)
    f.append('simular', String(simular))
    f.append('segundo_plano', 'true') // el panel siempre importa en segundo plano: hasta 20 000 filas, con barra de progreso
    return request<any>('/proxy-users/import', { method: 'POST', body: f })
  },
  buscarUsuarios: (q: string, limit = 50) =>
    request<{ usuarios: { username: string; origen: 'local' | 'ldap' }[]; hay_mas: boolean }>(`/users/buscar?q=${encodeURIComponent(q)}&limit=${limit}`),
  resumenUsuarios: () => request<{ local: number; ldap: number; ldap_ausentes: number }>('/users/resumen'),
  importUsersEstado: (tarea: string) => request<any>(`/proxy-users/import/estado/${tarea}`),
  exportUsersUrl: (format: 'csv' | 'xlsx') => `${API_BASE}/proxy-users/export?format=${format}`,
  importTemplateUrl: (format: 'csv' | 'xlsx') => `${API_BASE}/proxy-users/import-template?format=${format}`,

  // ACLs
  listAcls: (params: { isCategory?: boolean } = {}) => {
    const qs = new URLSearchParams()
    if (params.isCategory !== undefined) qs.append('is_category', String(params.isCategory))
    const suffix = qs.toString() ? `?${qs}` : ''
    return request<any[]>(`/acls/${suffix}`)
  },
  getAclUsage: () => request<Record<string, string[]>>('/acls/usage'),
  createAcl: (data: any) => request<any>('/acls/', { method: 'POST', body: JSON.stringify(data) }),
  updateAcl: (id: number, data: any) => request<any>(`/acls/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  bulkAcls: (ids: number[], accion: 'delete' | 'enable' | 'disable') =>
    request<{ hechas: string[]; omitidas: { id: number; name: string | null; motivo: string }[] }>('/acls/bulk', { method: 'POST', body: JSON.stringify({ ids, accion }) }),
  deleteAcl: (id: number) => request<void>(`/acls/${id}`, { method: 'DELETE' }),

  // Access Rules
  listAccessRules: () => request<any[]>('/access-rules/'),
  createAccessRule: (data: any) => request<any>('/access-rules/', { method: 'POST', body: JSON.stringify(data) }),
  updateAccessRule: (id: number, data: any) => request<any>(`/access-rules/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteAccessRule: (id: number) => request<void>(`/access-rules/${id}`, { method: 'DELETE' }),
  reorderRules: (ruleIds: number[]) => request<any[]>('/access-rules/reorder', { method: 'PUT', body: JSON.stringify({ rule_ids: ruleIds }) }),

  // Squid Config
  getSquidStatus: () => request<any>('/squid/status'),
  startSquid: () => request<{ ok: boolean; message: string }>('/squid/start', { method: 'POST' }),
  previewConfig: () => request<any>('/squid/preview'),
  applyConfig: () => request<any>('/squid/apply', { method: 'POST' }),
  getApplyProgress: () => request<{ activo: boolean; paso: string; pct: number }>('/squid/apply-progress'),
  getSettings: () => request<any>('/squid/settings'),
  updateSetting: (key: string, value: string, category: string, description: string) =>
    request<any>('/squid/settings', { method: 'PUT', body: JSON.stringify({ key, value, category, description }) }),
  // Comprueba unos servidores DNS sin guardarlos: mejor descubrir que no
  // responden aqui que cuando ya nadie puede navegar.
  testDns: (servers: string) =>
    request<{ ok: boolean; message: string }>('/squid/dns/test', { method: 'POST', body: JSON.stringify({ servers }) }),

  // Proxy padre: salida a Internet a traves de otro proxy.
  getParentProxy: () => request<any>('/parent-proxy/config'),
  updateParentProxy: (data: any) =>
    request<any>('/parent-proxy/config', { method: 'PUT', body: JSON.stringify(data) }),
  // Pregunta al padre sin guardar: mejor descubrir aqui que no responde
  // que cuando ya nadie puede navegar.
  testParentProxy: (data: any) =>
    request<{ ok: boolean; message: string }>('/parent-proxy/test', { method: 'POST', body: JSON.stringify(data) }),

  // LDAP
  getLdapConfig: () => request<any>('/ldap/config'),
  updateLdapConfig: (data: any) => request<any>('/ldap/config', { method: 'PUT', body: JSON.stringify(data) }),
  testLdap: (data: any) => request<any>('/ldap/test', { method: 'POST', body: JSON.stringify(data) }),

  // Kerberos / Negotiate (SSO transparente contra un AD)
  getKerberosConfig: () => request<any>('/kerberos/config'),
  updateKerberosConfig: (data: any) => request<any>('/kerberos/config', { method: 'PUT', body: JSON.stringify(data) }),
  uploadKeytab: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return request<any>('/kerberos/keytab', { method: 'POST', body: formData })
  },
  deleteKeytab: () => request<any>('/kerberos/keytab', { method: 'DELETE' }),
  kerberosAdSetupScriptUrl: () => `${API_BASE}/kerberos/ad-setup-script`,

  // Asistente de IA (opcional, apagado por defecto): responde consultas de
  // uso del panel usando la documentación del proyecto como única fuente.
  getAiConfig: () => request<any>('/ai/config'),
  updateAiConfig: (data: any) => request<any>('/ai/config', { method: 'PUT', body: JSON.stringify(data) }),
  reindexarDocumentacion: () => request<any>('/ai/reindexar', { method: 'POST' }),
  preguntarAsistente: (pregunta: string) =>
    request<any>('/ai/preguntar', { method: 'POST', body: JSON.stringify({ pregunta }) }),
  listAiProviders: () => request<any[]>('/ai/proveedores'),
  probarProveedorAi: (provider: string, api_key?: string, base_url?: string) =>
    request<any>('/ai/probar-proveedor', { method: 'POST', body: JSON.stringify({ provider, api_key, base_url }) }),

  // Actualizaciones (solo instalación nativa): comprueba, aprueba/programa
  // y cancela una actualización contra el repositorio de GitHub del
  // proyecto. El panel nunca ejecuta nada con privilegios — ver
  // backend/app/services/update_service.py.
  getUpdateStatus: () => request<any>('/update/estado'),
  checkUpdateNow: () => request<any>('/update/comprobar', { method: 'POST' }),
  approveUpdate: (scheduled_at: string | null) =>
    request<any>('/update/aprobar', { method: 'POST', body: JSON.stringify({ scheduled_at }) }),
  cancelUpdate: () => request<any>('/update/cancelar', { method: 'POST' }),
  updateCheckConfig: (check_enabled: boolean) =>
    request<any>('/update/config', { method: 'PUT', body: JSON.stringify({ check_enabled }) }),

  // Estadisticas de cache (Cache Manager de Squid: mgr:info + mgr:storedir).
  getCacheStats: () => request<any>('/cache-manager/stats'),
  getActiveConnections: () => request<any>('/cache-manager/active-connections'),

  // Termina las conexiones ya abiertas de un cliente (conntrack) -no bloquea
  // peticiones futuras, solo corta lo que ya esta en curso ahora mismo.
  disconnectClient: (ip: string) =>
    request<{ status: string; message: string }>('/network/disconnect', {
      method: 'POST', body: JSON.stringify({ ip }),
    }),

  // Cuotas de navegacion: por nombre de usuario, sirve igual para uno
  // local o uno importado de LDAP.
  listQuotas: () => request<any[]>('/quotas/'),
  setQuota: (username: string, data: any) =>
    request<any>(`/quotas/${encodeURIComponent(username)}`, { method: 'PUT', body: JSON.stringify(data) }),
  setQuotaBulk: (usernames: string[], data: any) =>
    request<{ aplicadas: any[]; errores: string[] }>('/quotas/bulk', {
      method: 'POST', body: JSON.stringify({ usernames, ...data }),
    }),
  removeQuota: (username: string) =>
    request<void>(`/quotas/${encodeURIComponent(username)}`, { method: 'DELETE' }),

  // Cuotas de navegacion "pool compartido": mismo concepto pero por
  // nombre de GRUPO local en vez de por usuario -ver GroupQuota.
  listGroupQuotas: () => request<any[]>('/group-quotas/'),
  setGroupQuota: (groupName: string, data: any) =>
    request<any>(`/group-quotas/${encodeURIComponent(groupName)}`, { method: 'PUT', body: JSON.stringify(data) }),
  removeGroupQuota: (groupName: string) =>
    request<void>(`/group-quotas/${encodeURIComponent(groupName)}`, { method: 'DELETE' }),

  // Contacto (Ayuda > Contacto): reporta un error o sugerencia sobre
  // SquidManager mismo al soporte del producto.
  getContactInfo: () => request<any>('/contact/info'),
  sendContact: (data: { categoria: string; mensaje: string; email_respuesta?: string }) =>
    request<any>('/contact', { method: 'POST', body: JSON.stringify(data) }),

  // Syslog externo (opcional, apagado por defecto)
  getSyslogConfig: () => request<any>('/syslog/config'),
  updateSyslogConfig: (data: any) => request<any>('/syslog/config', { method: 'PUT', body: JSON.stringify(data) }),
  testSyslog: (data: any) => request<any>('/syslog/test', { method: 'POST', body: JSON.stringify(data) }),
  disableMissingLdapUsers: () => request<{ status: string; deshabilitados: number }>('/ldap/users/disable-missing', { method: 'POST' }),
  syncLdapUsers: () => request<any>('/ldap/sync', { method: 'POST' }),
  listLdapUsers: () => listarTodo('/ldap/users'),
  toggleLdapUser: (id: number) => request<any>(`/ldap/users/${id}/toggle`, { method: 'PATCH' }),
  listLdapGroups: () => request<{ groups: string[]; total?: number; truncado?: boolean }>('/ldap/groups'),

  // Buscador global de referencias (dónde aparece un usuario, dominio, ACL...)
  searchReferences: (q: string) => request<any>(`/search/references?q=${encodeURIComponent(q)}`),

  // Grupos de usuarios
  listGroups: () => request<any[]>('/groups/'),
  createGroup: (data: any) => request<any>('/groups/', { method: 'POST', body: JSON.stringify(data) }),
  updateGroup: (id: number, data: any) => request<any>(`/groups/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteGroup: (id: number) => request<void>(`/groups/${id}`, { method: 'DELETE' }),
  addGroupMember: (id: number, username: string) => request<any>(`/groups/${id}/members`, { method: 'POST', body: JSON.stringify({ username }) }),
  removeGroupMember: (id: number, username: string) => request<any>(`/groups/${id}/members/${username}`, { method: 'DELETE' }),

  // Delay Pools
  listDelayPools: () => request<any[]>('/delay-pools/'),
  createDelayPool: (data: any) => request<any>('/delay-pools/', { method: 'POST', body: JSON.stringify(data) }),
  updateDelayPool: (id: number, data: any) => request<any>(`/delay-pools/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteDelayPool: (id: number) => request<void>(`/delay-pools/${id}`, { method: 'DELETE' }),
  listModules: () => request<any[]>('/modules/'),
  setModule: (key: string, enabled: boolean) => request<any>(`/modules/${key}`, { method: 'PUT', body: JSON.stringify({ enabled }) }),
  getDelayPoolPresets: () => request<any[]>('/delay-pools/presets'),

  // Monitoreo centralizado: nodos remotos de SquidManager que este panel
  // consulta para ver sus métricas junto a las propias. Apagado por
  // defecto (getCentralConfig/updateCentralConfig): con enabled=false el
  // resto de estas rutas devuelve 403, no solo se ocultan en el frontend.
  // monitorizar_hijos es independiente: con enabled=true pero esto en
  // false, este servidor sigue respondiendo si otro lo tiene como nodo,
  // pero deja de recorrer sus propios nodos configurados (útil para ser
  // hijo de otro sin tener hijos propios, sin perder esa configuración).
  getCentralConfig: () => request<{ enabled: boolean; monitorizar_hijos: boolean; instance_id: string }>('/central/config'),
  updateCentralConfig: (enabled: boolean, monitorizar_hijos: boolean) =>
    request<{ enabled: boolean; monitorizar_hijos: boolean; instance_id: string }>(
      '/central/config', { method: 'PUT', body: JSON.stringify({ enabled, monitorizar_hijos }) },
    ),
  listCentralNodes: () => request<any[]>('/central/nodes'),
  createCentralNode: (data: any) => request<any>('/central/nodes', { method: 'POST', body: JSON.stringify(data) }),
  updateCentralNode: (id: number, data: any) => request<any>(`/central/nodes/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteCentralNode: (id: number) => request<void>(`/central/nodes/${id}`, { method: 'DELETE' }),
  testCentralNode: (data: { tipo?: string; url: string; username?: string; password?: string; id?: number }) =>
    request<any>('/central/test', { method: 'POST', body: JSON.stringify(data) }),
  // { self: {instance_id, name, status, data}, children: [{...igual, + children propios}] }
  getCentralDashboard: (profundidad?: number) =>
    request<{ self: any; children: any[] }>(`/central/dashboard${profundidad != null ? `?profundidad=${profundidad}` : ''}`),
  syncCentralNode: (id: number) => request<any>(`/central/nodes/${id}/sync`, { method: 'POST' }),
  // Top usuarios/dominios y últimas conexiones de CUALQUIER nodo del árbol
  // (no solo un hijo directo), pedidos bajo demanda para el modal "Ver más"
  // -no en cada refresco del árbol. `ruta` es la lista de ids desde el hijo
  // DIRECTO de este servidor hacia el nodo pedido (un hijo directo es una
  // ruta de un solo elemento); cada salto la resuelve un id a la vez con
  // sus propias credenciales. Ver GET /central/nodes/detalle-por-ruta.
  getCentralNodeDetallePorRuta: (ruta: number[]) =>
    request<any>(`/central/nodes/detalle-por-ruta?ruta=${ruta.join(',')}`),
  // Transiciones de estado ("nodo caído"/"nodo recuperado") ya notificadas
  // por email/Telegram si esos canales están configurados -ver
  // node_alert_service.py. Mismo patrón que getAnomaliasRecientes.
  getCentralAlertasRecientes: (horas = 24, limit = 10) =>
    request<any>(`/central/alertas-recientes?horas=${horas}&limit=${limit}`),

  // Audit
  listAudit: (limit = 100, offset = 0) => request<any>(`/audit/?limit=${limit}&offset=${offset}`),
  auditStats: () => request<any>('/audit/stats'),
  exportAuditUrl: (params: { format?: 'csv' | 'ndjson'; entity?: string; action?: string; desde?: string; hasta?: string } = {}) => {
    const qs = new URLSearchParams()
    qs.append('format', params.format ?? 'csv')
    if (params.entity) qs.append('entity', params.entity)
    if (params.action) qs.append('action', params.action)
    if (params.desde) qs.append('desde', params.desde)
    if (params.hasta) qs.append('hasta', params.hasta)
    return `${API_BASE}/audit/export?${qs.toString()}`
  },

  // Métricas.
  //
  // Se piden por /panel y NO por /metrics, que es el mismo endpoint con otro
  // nombre. Los bloqueadores de anuncios y los filtros de privacidad cortan
  // por defecto cualquier URL que contenga «metrics» porque la asocian a
  // telemetría: la petición no llega a salir del navegador, en el servidor no
  // queda ni rastro, y el dashboard se queda cargando para siempre sin que
  // nada explique por qué. Quien administra un proxy suele llevar bloqueador,
  // así que no era un caso raro.
  getDashboard: () => request<any>('/panel/dashboard'),
  // Liviano a propósito: /panel/dashboard completo calcula de más (CPU/RAM,
  // timeline, conexiones recientes, cuotas en riesgo) para lo que hace
  // falta acá -solo la lista de usuarios conectados ahora. Ver
  // routes/metrics.py::usuarios_conectados_route.
  getUsuariosConectados: () => request<string[]>('/panel/usuarios-conectados'),
  getTraffic: (seconds = 60) => request<any>(`/panel/traffic?seconds=${seconds}`),
  getTimeline: (seconds = 60, interval = 5) => request<any>(`/panel/timeline?seconds=${seconds}&interval=${interval}`),
  getConnections: (limit = 20) => request<any>(`/panel/connections?limit=${limit}`),
  // Mismos endpoints que ya alimentan las tarjetas "Top" del dashboard
  // (con limit=10, fijo) -aca con el limit que pida quien llama, para la
  // pagina de "Actividad de red".
  getTopUsers: (limit = 20, ventana?: string, sortBy?: 'bytes' | 'requests', rango?: RangoFechas) =>
    request<any>(`/panel/top-users?limit=${limit}${ventana ? `&ventana=${ventana}` : ''}${sortBy ? `&sort_by=${sortBy}` : ''}${_rangoQuery(rango)}`),
  getTopDomains: (limit = 20, denied = false, ventana?: string, sortBy?: 'bytes' | 'requests', rango?: RangoFechas) =>
    request<any>(`/panel/top-domains?limit=${limit}&denied=${denied}${ventana ? `&ventana=${ventana}` : ''}${sortBy ? `&sort_by=${sortBy}` : ''}${_rangoQuery(rango)}`),
  getTopBlockedUsers: (limit = 20, ventana?: string, rango?: RangoFechas) =>
    request<any>(`/panel/top-blocked-users?limit=${limit}${ventana ? `&ventana=${ventana}` : ''}${_rangoQuery(rango)}`),
  getIpsCompartidas: (limit = 20, ventana?: string, rango?: RangoFechas) =>
    request<any>(`/panel/ips-compartidas?limit=${limit}${ventana ? `&ventana=${ventana}` : ''}${_rangoQuery(rango)}`),
  // Estado ACTUAL, no depende de ninguna ventana de tiempo -a diferencia
  // del resto de Actividad de red, esto no viene del access.log sino de
  // NavigationQuota/GroupQuota (ver quota_service.cuotas_excedidas).
  getCuotasExcedidas: () => request<any[]>('/panel/cuotas-excedidas'),
  getTotalesActividad: (ventana?: string, rango?: RangoFechas) => {
    const params = [
      ventana ? `ventana=${ventana}` : '',
      rango ? `desde=${rango.desde}&hasta=${rango.hasta}` : '',
    ].filter(Boolean).join('&')
    return request<any>(`/panel/totales-actividad${params ? `?${params}` : ''}`)
  },
  actividadExportPdfUrl: (ventana?: string, rango?: RangoFechas) =>
    `${API_BASE}/panel/actividad/export-pdf?${rango ? `desde=${rango.desde}&hasta=${rango.hasta}` : ventana ? `ventana=${ventana}` : ''}`,
  getActividadSerie: (tipo: string, ventana?: string, rango?: RangoFechas) =>
    request<{ granularidad: 'minuto' | 'hora' | 'dia'; puntos: Record<string, number>[] }>(
      `/panel/actividad-serie?tipo=${tipo}${ventana ? `&ventana=${ventana}` : ''}${_rangoQuery(rango)}`
    ),
  getRendimientoSerie: (ventana: string) => request<{ granularidad: 'hora' | 'dia'; puntos: Record<string, number>[] }>(`/panel/rendimiento-serie?ventana=${ventana}`),
  getTimezone: () => request<any>('/system/timezone'),
  setTimezone: (zona: string | null) => request<any>('/system/timezone', { method: 'PUT', body: JSON.stringify({ zona }) }),
  sendDailyReportNow: () => request<any>('/notifications/daily-report/send-now', { method: 'POST' }),
  getAnomaliasRecientes: (horas = 24, limit = 10) =>
    request<any>(`/panel/anomalias-recientes?horas=${horas}&limit=${limit}`),
  getVolumenPorPeriodo: (ventana?: string) =>
    request<{ granularidad: 'minuto' | 'hora' | 'dia'; puntos: { timestamp: number; bytes: number; requests: number }[] }>(
      `/panel/volumen-por-periodo${ventana ? `?ventana=${ventana}` : ''}`
    ),
  getPanorama: (ventana: '24h' | '7d' | '30d') => request<any>(`/panel/panorama?ventana=${ventana}`),
  getTendenciaTrafico: (params: { user?: string; domain?: string; ventana?: string; buckets?: number }) => {
    const qs = new URLSearchParams()
    if (params.user) qs.set('user', params.user)
    if (params.domain) qs.set('domain', params.domain)
    if (params.ventana) qs.set('ventana', params.ventana)
    qs.set('buckets', String(params.buckets || 20))
    return request<any>(`/panel/tendencia-trafico?${qs.toString()}`)
  },
  getDetalle: (params: { user?: string; domain?: string; ventana?: string; limit?: number; denied?: boolean; errors?: boolean }) => {
    const qs = new URLSearchParams()
    if (params.user) qs.set('user', params.user)
    if (params.domain) qs.set('domain', params.domain)
    if (params.ventana) qs.set('ventana', params.ventana)
    qs.set('limit', String(params.limit || 50))
    if (params.denied) qs.set('denied', 'true')
    if (params.errors) qs.set('errors', 'true')
    return request<any>(`/panel/detalle?${qs.toString()}`)
  },
  getLatencia: (limit = 10, ventana?: string) =>
    request<any>(`/panel/latencia?limit=${limit}${ventana ? `&ventana=${ventana}` : ''}`),
  getHttpErrors: (limit = 10, ventana?: string) =>
    request<any>(`/panel/errores-http?limit=${limit}${ventana ? `&ventana=${ventana}` : ''}`),

  // Admins
  listAdmins: () => request<any>('/admins/'),
  createAdmin: (data: any) => request<any>('/admins/', { method: 'POST', body: JSON.stringify(data) }),
  updateAdmin: (id: number, data: any) => request<any>(`/admins/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteAdmin: (id: number) => request<any>(`/admins/${id}`, { method: 'DELETE' }),
  changePassword: (current: string, newPass: string) => request<any>('/admins/change-password', { method: 'PUT', body: JSON.stringify({ current_password: current, new_password: newPass }) }),

  // Portal de autoservicio (usuarios locales del proxy)
  selfMe: () => request<{ username: string; display_name: string | null; email: string | null; expires_at: string | null }>('/self/me'),
  selfDashboard: (ventana: '7d' | '30d') => request<any>(`/self/dashboard?ventana=${ventana}`),
  selfChangePassword: (current: string, newPass: string) => request<any>('/self/change-password', { method: 'PUT', body: JSON.stringify({ current_password: current, new_password: newPass }) }),

  // Backup
  exportBackup: () => `${API_BASE}/backup/export`,
  restoreBackup: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return request<any>('/backup/restore', { method: 'POST', body: formData })
  },
  exportBackupV2Url: () => `${API_BASE}/backup/export-v2`,
  restoreBackupV2: (file: File, contrasena: string, modo: 'combinar' | 'reemplazar', simular: boolean, aplicar: boolean) => {
    const formData = new FormData()
    formData.append('file', file)
    if (contrasena) formData.append('contrasena', contrasena)
    formData.append('modo', modo)
    formData.append('simular', String(simular))
    formData.append('aplicar', String(aplicar))
    return request<any>('/backup/restore-v2', { method: 'POST', body: formData })
  },
  analyzeSquidConf: (files: File[]) => {
    const formData = new FormData()
    for (const f of files) formData.append('files', f)
    return request<any>('/backup/analyze-squid-conf', { method: 'POST', body: formData })
  },
  applySquidImport: (token: string, importarUsuarios = true, importarDns = true) => {
    const formData = new FormData()
    formData.append('token', token)
    formData.append('importar_usuarios', String(importarUsuarios))
    formData.append('importar_dns', String(importarDns))
    return request<any>('/backup/apply-squid-import', { method: 'POST', body: formData })
  },

  // ACLs: carga masiva de dominios desde archivo
  bulkUploadDomains: (file: File, aclName: string, modo: 'reemplazar' | 'agregar', aclType: string, description?: string, isCategory?: boolean) => {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('acl_name', aclName)
    formData.append('modo', modo)
    formData.append('acl_type', aclType)
    if (description) formData.append('description', description)
    if (isCategory) formData.append('is_category', 'true')
    return request<any>('/acls/bulk-domains', { method: 'POST', body: formData })
  },

  // Categorías: preset predefinido (HaGeZi) y sincronización manual
  loadHagenziPreset: () => request<any>('/acls/hagezi-preset', { method: 'POST' }),
  syncCategoryNow: (id: number) => request<any>(`/acls/${id}/sync-now`, { method: 'POST' }),

  // Logs
  getLogs: (params: { limit?: number; offset?: number; user?: string; status?: number; domain?: string; ip?: string; denied?: boolean } = {}) => {
    const qs = new URLSearchParams()
    if (params.limit) qs.append('limit', String(params.limit))
    if (params.offset) qs.append('offset', String(params.offset))
    if (params.user) qs.append('user', params.user)
    if (params.status) qs.append('status', String(params.status))
    if (params.domain) qs.append('domain', params.domain)
    if (params.ip) qs.append('ip', params.ip)
    if (params.denied) qs.append('denied', 'true')
    const q = qs.toString()
    return request<any>(`/logs/access${q ? '?' + q : ''}`)
  },
  getLogStats: () => request<any>('/logs/stats'),
  exportLogs: (params: { format?: 'csv' | 'ndjson' | 'raw'; user?: string; status?: number; domain?: string; ip?: string; denied?: boolean } = {}) => {
    const qs = new URLSearchParams()
    qs.append('format', params.format ?? 'csv')
    if (params.user) qs.append('user', params.user)
    if (params.status) qs.append('status', String(params.status))
    if (params.domain) qs.append('domain', params.domain)
    if (params.ip) qs.append('ip', params.ip)
    if (params.denied) qs.append('denied', 'true')
    return `${API_BASE}/logs/export?${qs.toString()}`
  },

  // Histórico de logs (meses ya consolidados en frío)
  getHistoricalMonths: () => request<any[]>('/logs/historical/months'),
  getHistoricalMonthIndex: (year: number, month: number) =>
    request<any>(`/logs/historical/${year}/${month}`),
  getHistoricalEntries: (year: number, month: number, params: {
    limit?: number; offset?: number; user?: string; status?: number; domain?: string; ip?: string; denied?: boolean
  } = {}) => {
    const qs = new URLSearchParams()
    if (params.limit) qs.append('limit', String(params.limit))
    if (params.offset) qs.append('offset', String(params.offset))
    if (params.user) qs.append('user', params.user)
    if (params.status) qs.append('status', String(params.status))
    if (params.domain) qs.append('domain', params.domain)
    if (params.ip) qs.append('ip', params.ip)
    if (params.denied) qs.append('denied', 'true')
    const q = qs.toString()
    return request<any>(`/logs/historical/${year}/${month}/entries${q ? '?' + q : ''}`)
  },
  exportHistoricalLogs: (year: number, month: number, params: {
    format?: 'csv' | 'ndjson'; user?: string; status?: number; domain?: string; ip?: string; denied?: boolean
  } = {}) => {
    const qs = new URLSearchParams()
    qs.append('format', params.format ?? 'csv')
    if (params.user) qs.append('user', params.user)
    if (params.status) qs.append('status', String(params.status))
    if (params.domain) qs.append('domain', params.domain)
    if (params.ip) qs.append('ip', params.ip)
    if (params.denied) qs.append('denied', 'true')
    return `${API_BASE}/logs/historical/${year}/${month}/export?${qs.toString()}`
  },
  deleteHistoricalMonth: (year: number, month: number) =>
    request<{ ok: boolean; message: string }>(`/logs/historical/${year}/${month}`, { method: 'DELETE' }),

  // Notifications
  getNotificationConfig: () => request<any>('/notifications/config'),
  updateNotificationConfig: (data: any) => request<any>('/notifications/config', { method: 'PUT', body: JSON.stringify(data) }),
  testEmail: (data: any) => request<any>('/notifications/test-email', { method: 'POST', body: JSON.stringify(data) }),
  testTelegram: (data: any) => request<any>('/notifications/test-telegram', { method: 'POST', body: JSON.stringify(data) }),
  getNotificationEstado: () => request<Record<string, EstadoCanal>>('/notifications/estado'),
  testXmpp: (data: any) => request<any>('/notifications/test-xmpp', { method: 'POST', body: JSON.stringify(data) }),

  // SMTP (Sistema > SMTP): servidor de correo compartido por Notificaciones y Contacto.
  getSmtpConfig: () => request<any>('/smtp/config'),
  updateSmtpConfig: (data: any) => request<any>('/smtp/config', { method: 'PUT', body: JSON.stringify(data) }),
  testSmtp: (data: any) => request<any>('/smtp/test', { method: 'POST', body: JSON.stringify(data) }),

  // Session management
  resetPassword: (id: number) => request<any>(`/proxy-users/${id}/reset-password`, { method: 'POST' }),
  getPending: () => request<{ dirty: boolean }>('/squid/pending'),
}