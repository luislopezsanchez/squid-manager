import { siVisible } from '../utils/visible'
import { traducir } from '../i18n'
import { useState, useEffect, useRef } from 'react'
import { api } from '../api/client'
import { useToast } from '../components/Toast'
import { IconRefresh, IconEdit, IconTrash, IconUpload, IconClose, IconBan, IconLink, IconAlert } from '../components/Icons'
import { LoadingState, ErrorState } from '../components/AsyncState'
import { confirmar } from '../components/ConfirmDialog'
import { FormNodo, Node, NodeStatus, InfoTipCentral, ArbolNodo, ArbolConZoom, ArbolErrorBoundary } from './panelCentral/arbol'
import { ModalDetalleNodo, ModalFormNodo } from './panelCentral/modales'
import { mensajeError } from '../utils/errores'

// "squidmanager" (otra instancia con login) o "squid_basico" (Squid puro,
// sin panel -se lee su Cache Manager directo). Ver MonitoredNode.tipo.
const FORM_VACIO: FormNodo = { name: '', tipo: 'squidmanager', url: '', username: '', password: '', enabled: true }

export default function PanelCentral() {
  const [config, setConfig] = useState<{ enabled: boolean; monitorizar_hijos: boolean; instance_id: string } | null>(null)
  const [savingConfig, setSavingConfig] = useState(false)
  const [nodes, setNodes] = useState<Node[]>([])
  const [raiz, setRaiz] = useState<NodeStatus | null>(null)
  const [loadingEstado, setLoadingEstado] = useState(true)
  const [estadoError, setEstadoError] = useState(false)
  const [ultimaActualizacion, setUltimaActualizacion] = useState<Date | null>(null)
  const [nodoDetalle, setNodoDetalle] = useState<{ nodo: NodeStatus; ruta: number[] } | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [form, setForm] = useState(FORM_VACIO)
  const [testing, setTesting] = useState(false)
  const [syncingId, setSyncingId] = useState<number | null>(null)
  const [testResult, setTestResult] = useState<{ status: string; message?: string; monitoreo_centralizado_remoto?: boolean | null } | null>(null)
  // Transiciones de estado ("nodo caído"/"nodo recuperado") ya notificadas
  // por email/Telegram si esos canales están configurados -ver
  // node_alert_service.py. No depende de que esta pestaña esté abierta en
  // el momento en que pasó -el chequeo lo hace un hilo de fondo en el
  // backend cada un minuto, esto solo muestra lo que ya detectó.
  const [alertas, setAlertas] = useState<{ ts: number; node_name: string; estado: string; mensaje: string }[]>([])
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const { showToast, ToastContainer } = useToast()

  const loadConfig = () => {
    api.getCentralConfig().then(setConfig).catch(() => showToast(traducir("Error al cargar la configuración"), 'error'))
  }

  const handleToggleEnabled = async (checked: boolean) => {
    setSavingConfig(true)
    try {
      const nuevo = await api.updateCentralConfig(checked, config?.monitorizar_hijos ?? true)
      setConfig(nuevo)
      if (checked) { loadNodes(); loadEstado() }
    } catch (e) {
      showToast(`${traducir("Error")}: ${mensajeError(e)}`, 'error')
    } finally {
      setSavingConfig(false)
    }
  }

  const handleToggleMonitorizarHijos = async (checked: boolean) => {
    if (!config) return
    setSavingConfig(true)
    try {
      const nuevo = await api.updateCentralConfig(config.enabled, checked)
      setConfig(nuevo)
      loadEstado()
    } catch (e) {
      showToast(`${traducir("Error")}: ${mensajeError(e)}`, 'error')
    } finally {
      setSavingConfig(false)
    }
  }

  const loadNodes = () => {
    api.listCentralNodes().then(setNodes).catch(() => showToast(traducir("Error al cargar los nodos"), 'error'))
  }

  const loadEstado = () => {
    // self + children tal cual los arma el backend (ya es un árbol real,
    // cada hijo con los suyos propios) -ver central_monitor_service.
    // consultar_arbol_de_todos. Nada se aplana acá.
    api.getCentralDashboard()
      .then(r => {
        setRaiz({
          id: null,
          name: r.self.name,
          tipo: 'squidmanager',
          url: null,
          instance_id: r.self.instance_id,
          squid_port: r.self.squid_port,
          status: r.self.status,
          data: r.self.data,
          children: r.children,
        })
        setUltimaActualizacion(new Date())
        setEstadoError(false)
      })
      .catch(() => { showToast(traducir("Error al consultar el estado de los nodos"), 'error'); setEstadoError(true) })
      .finally(() => setLoadingEstado(false))
  }

  useEffect(() => {
    loadConfig()
  }, [])

  const loadAlertas = () => {
    api.getCentralAlertasRecientes(24, 5).then(setAlertas).catch(() => {})
  }

  useEffect(() => {
    if (!config?.enabled) return
    loadNodes()
    loadEstado()
    loadAlertas()
    // Cada nodo implica un login + un dashboard completo contra otra
    // instancia -no tiene sentido repetirlo cada pocos segundos como el
    // dashboard local, que solo lee de su propio proceso.
    intervalRef.current = setInterval(siVisible(() => { loadEstado(); loadAlertas() }), 30000)
    return () => { if (intervalRef.current) clearInterval(intervalRef.current) }
  }, [config?.enabled])

  // "Cerrar" el aviso de alertas de nodos no debería esconderlo para
  // siempre -solo hasta la más nueva que ya viste. Guardado en
  // localStorage (por navegador, no por servidor -ver la guía de
  // artifact-capabilities sobre no usarlo para nada que necesite
  // compartirse o sobrevivir de forma confiable, que acá no aplica: es
  // pura conveniencia de "ya lo vi"), comparado contra el timestamp de la
  // alerta más nueva: si aparece una transición nueva después de cerrarlo,
  // vuelve a mostrarse solo. Pedido en vivo, 2026-09-27.
  const CLAVE_ALERTAS_VISTAS = 'panelCentral.alertasVistasHasta'
  const [alertaCerrada, setAlertaCerrada] = useState(false)

  useEffect(() => {
    if (alertas.length === 0) return
    try {
      const vistoHasta = Number(localStorage.getItem(CLAVE_ALERTAS_VISTAS) || 0)
      setAlertaCerrada(alertas[0].ts <= vistoHasta)
    } catch {
      setAlertaCerrada(false)
    }
  }, [alertas])

  const cerrarAlertaNodos = () => {
    setAlertaCerrada(true)
    try { localStorage.setItem(CLAVE_ALERTAS_VISTAS, String(alertas[0]?.ts ?? Date.now() / 1000)) } catch { /* per-viewer only, sin problema si falla */ }
  }

  const resetForm = () => {
    setForm(FORM_VACIO)
    setEditingId(null)
    setTestResult(null)
  }

  const handleEdit = (node: Node) => {
    setForm({ name: node.name, tipo: node.tipo, url: node.url, username: node.username ?? '', password: '', enabled: node.enabled })
    setEditingId(node.id)
    setTestResult(null)
    setShowForm(true)
  }

  const esBasicoForm = form.tipo === 'squid_basico'

  const handleTest = async () => {
    if (!form.url || (!esBasicoForm && (!form.username || (!form.password && editingId === null)))) {
      showToast(traducir("Completa URL, usuario y contraseña para probar la conexión"), 'error')
      return
    }
    setTesting(true)
    setTestResult(null)
    try {
      const password = form.password || '***'
      const resultado = await api.testCentralNode({
        tipo: form.tipo, url: form.url, username: esBasicoForm ? undefined : form.username, password: esBasicoForm ? undefined : password,
        // Si la contraseña no se reescribió (queda "***"), esto le permite
        // al backend resolverla contra la guardada de este nodo -sin esto,
        // probar un nodo existente sin tocar la contraseña mandaba el
        // placeholder literal y la prueba fallaba siempre.
        id: editingId ?? undefined,
      })
      setTestResult(resultado)
    } catch (e) {
      setTestResult({ status: 'error', message: mensajeError(e) })
    } finally {
      setTesting(false)
    }
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      if (editingId !== null) {
        const data: any = { name: form.name, tipo: form.tipo, url: form.url, enabled: form.enabled }
        if (!esBasicoForm) {
          data.username = form.username
          if (form.password) data.password = form.password
        }
        await api.updateCentralNode(editingId, data)
        showToast(traducir("Nodo actualizado"))
      } else {
        await api.createCentralNode(form)
        showToast(traducir("Nodo agregado"))
      }
      resetForm()
      setShowForm(false)
      loadNodes()
      loadEstado()
    } catch (e) {
      showToast(`${traducir("Error")}: ${mensajeError(e)}`, 'error')
    }
  }

  const handleDelete = async (node: Node) => {
    if (!(await confirmar(traducir('¿Eliminar el nodo "{n}"?', { n: node.name })))) return
    try {
      await api.deleteCentralNode(node.id)
      showToast(traducir("Nodo eliminado"))
      loadNodes()
      loadEstado()
    } catch (e) {
      showToast(`${traducir("Error")}: ${mensajeError(e)}`, 'error')
    }
  }

  const [togglingId, setTogglingId] = useState<number | null>(null)

  const handleToggleNodeEnabled = async (node: Node) => {
    // Pausar el monitoreo de un nodo puntual sin borrarlo -antes la única
    // forma de hacerlo era abrir "Editar" y destildar "Habilitado" ahí, sin
    // ninguna acción rápida en la fila misma. El campo `enabled` ya existía
    // y el árbol ya lo respeta (consultar_arbol_de_todos filtra por él);
    // solo faltaba esta acción en la UI -encontrado en vivo, 2026-09-26.
    setTogglingId(node.id)
    try {
      const nuevoEstado = !node.enabled
      await api.updateCentralNode(node.id, { enabled: nuevoEstado })
      showToast(nuevoEstado
        ? traducir('Nodo "{n}" reconectado', { n: node.name })
        : traducir('Nodo "{n}" desconectado', { n: node.name }))
      loadNodes()
      loadEstado()
    } catch (e) {
      showToast(`${traducir("Error")}: ${mensajeError(e)}`, 'error')
    } finally {
      setTogglingId(null)
    }
  }

  const handleSync = async (node: Node) => {
    if (!(await confirmar(traducir(
      'Esto SOBRESCRIBE la configuración de "{n}" con la de este servidor (ACLs, reglas, usuarios, grupos, cuotas...). ¿Continuar?',
      { n: node.name },
    )))) return
    setSyncingId(node.id)
    try {
      const resultado = await api.syncCentralNode(node.id)
      if (resultado.status === 'ok') {
        showToast(traducir('Configuración sincronizada a "{n}"', { n: node.name }))
      } else {
        showToast(resultado.message, 'error')
      }
    } catch (e) {
      showToast(`${traducir("Error")}: ${mensajeError(e)}`, 'error')
    } finally {
      setSyncingId(null)
    }
  }

  return (
    <div className="p-6 md:p-7">
      <ToastContainer />
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="page-title">{traducir("Monitoreo centralizado")}</h1>
          <p className="page-sub">{traducir("Métricas de este servidor y de otras instancias de SquidManager, en una sola vista")}</p>
        </div>
      </div>

      {/* Apagado por defecto, mismo patrón que LDAP: el interruptor arriba de
          todo, y el resto de la página (nodos, dashboard) recién aparece una
          vez habilitado -no es solo estético, el backend también rechaza esas
          rutas (listar/crear/editar/borrar nodos propios, probarlos,
          sincronizarlos) con 403 mientras esté apagado (ver
          _requerir_habilitado en routes/central.py). Esto es solo el lado
          SALIENTE -que otro SquidManager consulte a ESTE servidor como nodo
          nunca depende de este interruptor, ver el docstring de
          _requerir_habilitado.
          Antes esto era dos tarjetas verdes con párrafos de texto siempre
          visibles -le robaban altura al lienzo del árbol, que es lo que el
          usuario más quiere ver de un vistazo. Ahora es una barra angosta con
          los dos checkboxes en línea y el texto explicativo movido a un
          tooltip (ícono ℹ, hover o clic): la explicación sigue ahí para quien
          la necesite, pero no ocupa espacio permanente. Pedido en vivo,
          2026-09-26. */}
      <div className={`flex items-center gap-x-5 gap-y-1.5 flex-wrap rounded-lg px-4 py-2 mb-4 border text-sm ${config?.enabled ? 'bg-green-50 border-green-200' : 'bg-brand-50 border-line'}`}>
        <div className="flex items-center gap-2">
          <span className={`inline-flex h-2.5 w-2.5 rounded-full flex-none ${config?.enabled ? 'bg-ok' : 'bg-ink-3'}`} />
          <span className="font-medium text-ink whitespace-nowrap">
            {traducir('Monitoreo centralizado')}
          </span>
        </div>
        <label className="flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={config?.enabled ?? false}
            disabled={!config || savingConfig}
            onChange={e => handleToggleEnabled(e.target.checked)}
          />
          <span className="text-ink-2 whitespace-nowrap">{traducir("Habilitar")}</span>
          <InfoTipCentral>
            <p>
              {traducir("Cada nodo se consulta con una cuenta propia del panel remoto (recomendado: un usuario con rol \"solo lectura\" dedicado a esto). No requiere ningún cambio en Squid ni que los nodos se conozcan entre sí. Mientras esté desactivado, no podés configurar ni consultar nodos propios desde acá -pero si OTRO SquidManager ya te tiene agregado como nodo a vos, te sigue viendo igual: dejarse monitorear nunca depende de este interruptor, solo de que esa cuenta sea válida.")}
            </p>
          </InfoTipCentral>
        </label>
        {config?.enabled && (
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={config?.monitorizar_hijos ?? true}
              disabled={savingConfig}
              onChange={e => handleToggleMonitorizarHijos(e.target.checked)}
            />
            <span className="text-ink-2 whitespace-nowrap">{traducir("Monitorizar mis propios nodos")}</span>
            <InfoTipCentral>
              <p>
                {traducir("Independiente de arriba: este servidor siempre puede seguir siendo visto por otro SquidManager que lo tenga como nodo, esté prendido o apagado \"Habilitar\". Desactivá esto solo si querés que sea un nodo sin hijos propios, sin perder los nodos que ya tengas configurados más abajo.")}
              </p>
            </InfoTipCentral>
          </label>
        )}
      </div>

      {config?.enabled && (
      <>
      {/* Aviso de alertas de nodos: lo mismo que ya se manda por
          email/Telegram si esos canales están configurados (ver
          node_alert_service.py), para que también se note acá sin
          depender de revisar el correo -ni de tener esta pestaña abierta
          en el momento en que pasó, a diferencia del estado en vivo del
          árbol de abajo. Pedido en vivo, 2026-09-27. */}
      {alertas.length > 0 && !alertaCerrada && (
        <div className="relative card p-4 mb-4 flex items-center gap-3 border"
             style={{ borderColor: 'var(--warn)', background: 'var(--warn-soft)' }}>
          <span
            className="absolute -top-2 left-3 px-2 py-0.5 rounded-full text-[9px] font-extrabold uppercase tracking-wide text-white whitespace-nowrap z-10"
            style={{ background: 'var(--warn)', boxShadow: '0 2px 6px -2px rgba(224,160,54,.6)' }}
          >
            {traducir("Alertas de nodos")}
          </span>
          <span className="flex-none" style={{ color: 'var(--warn)' }}>
            <IconAlert className="w-5 h-5" />
          </span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold" style={{ color: 'var(--warn)' }}>
              {alertas.length === 1
                ? traducir("1 cambio de estado detectado recientemente")
                : traducir("{n} cambios de estado detectados recientemente", { n: alertas.length })}
            </p>
            <p className="text-xs text-ink-2 truncate">
              {alertas[0].mensaje}
              {alertas.length > 1 && ` ${traducir("+ {n} más", { n: alertas.length - 1 })}`}
            </p>
          </div>
          <button onClick={cerrarAlertaNodos} aria-label={traducir("Cerrar")}
            className="w-7 h-7 flex-none flex items-center justify-center rounded-lg text-ink-3 hover:bg-black/5 transition">
            <IconClose className="w-4 h-4" />
          </button>
        </div>
      )}
      {loadingEstado ? (
        <LoadingState />
      ) : estadoError && !raiz ? (
        <ErrorState onRetry={loadEstado} />
      ) : raiz ? (
        <div className="card p-5 mb-8">
          <div className="flex items-start justify-between flex-wrap gap-2 mb-4">
            <div>
              <h2 className="text-sm font-bold text-ink">{traducir("Árbol de nodos")}</h2>
              <p className="text-xs text-ink-3 mt-0.5">
                {traducir("El nivel se calcula según qué panel estés mirando -nadie lo asigna a mano")}
              </p>
              {ultimaActualizacion && (
                <p className="text-xs text-ink-3 mt-0.5">
                  {traducir("Última actualización")}: {ultimaActualizacion.toLocaleTimeString()}
                </p>
              )}
            </div>
            {/* Adentro de la propia tarjeta del árbol, no en el encabezado de
                la página: antes había que scrollear hasta arriba de todo
                para refrescar -pedido en vivo, 2026-09-26. "+ Agregar nodo"
                se suma acá mismo por el mismo motivo (antes estaba junto a
                "Nodos configurados", lejos del lienzo) -pedido en vivo,
                2026-09-26. */}
            <div className="flex items-center gap-2 flex-none">
              <button onClick={() => { resetForm(); setShowForm(true) }} className="btn btn-primary flex items-center gap-2">
                {traducir('+ Agregar nodo')}
              </button>
              <button onClick={loadEstado} className="btn btn-outline flex items-center gap-2">
                <IconRefresh className="w-4 h-4" />
                {traducir("Actualizar")}
              </button>
            </div>
          </div>
          <ArbolErrorBoundary onReintentar={loadEstado}>
            <ArbolConZoom dependenciaAjuste={raiz}>
              {/* pt-3: le da a la insignia "Este servidor" (que sobresale del
                  borde de su tarjeta con -top-2.5) un margen real, contado
                  adentro de lo que ArbolConZoom mide para encuadrar el árbol
                  -sin esto, la insignia queda justo en el borde superior y el
                  viewport (overflow: hidden) se la recorta. */}
              <div className="flex justify-center px-4 pt-3">
                <ul className="tree">
                  <ArbolNodo nodo={raiz} esRaiz nivel={1} ruta={[]}
                    onVerMas={(nodo, ruta) => setNodoDetalle({ nodo, ruta })} />
                </ul>
              </div>
            </ArbolConZoom>
          </ArbolErrorBoundary>
        </div>
      ) : null}

      {nodoDetalle && (
        <ModalDetalleNodo nodo={nodoDetalle.nodo} ruta={nodoDetalle.ruta} onClose={() => setNodoDetalle(null)} />
      )}

      {showForm && (
        <ModalFormNodo
          form={form} setForm={setForm} editingId={editingId}
          testing={testing} testResult={testResult}
          onTest={handleTest} onSave={handleSave}
          onClose={() => setShowForm(false)}
        />
      )}

      <h2 className="text-lg font-medium text-ink mb-4">{traducir("Nodos configurados")}</h2>

      {nodes.length === 0 ? (
        <p className="text-ink-3 text-sm">{traducir("No hay nodos remotos configurados todavía.")}</p>
      ) : (
        <div className="card divide-y divide-line-soft">
          {nodes.map(node => (
            <div key={node.id} className="flex items-center justify-between p-4">
              <div>
                <p className="font-medium text-ink flex items-center gap-2">
                  {node.name}
                  <span className={node.enabled ? 'pill-ok' : 'pill-mute'}>
                    {node.enabled ? traducir("Habilitado") : traducir("Deshabilitado")}
                  </span>
                  {node.tipo === 'squid_basico' && <span className="pill-mute">{traducir("Squid básico")}</span>}
                </p>
                <p className="text-xs text-ink-3 font-mono">{node.url}{node.username ? ` · ${node.username}` : ''}</p>
              </div>
              <div className="flex gap-2">
                <button onClick={() => handleToggleNodeEnabled(node)} disabled={togglingId === node.id}
                  className={`btn-icon ${node.enabled ? 'text-rose-600' : 'text-ok'}`}
                  title={node.enabled ? traducir("Desconectar (dejar de monitorear sin borrarlo)") : traducir("Reconectar")}>
                  {node.enabled ? <IconBan className="w-4 h-4" /> : <IconLink className="w-4 h-4" />}
                </button>
                {node.tipo !== 'squid_basico' && (
                  <button onClick={() => handleSync(node)} disabled={syncingId === node.id}
                    className="btn-icon" title={traducir("Sincronizar configuración a este nodo")}>
                    <IconUpload className="w-4 h-4" />
                  </button>
                )}
                <button onClick={() => handleEdit(node)} className="btn-icon" title={traducir("Editar")}>
                  <IconEdit className="w-4 h-4" />
                </button>
                <button onClick={() => handleDelete(node)} className="btn-icon text-rose-600" title={traducir("Eliminar")}>
                  <IconTrash className="w-4 h-4" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
      </>
      )}
    </div>
  )
}
