import { traducir } from '../i18n'
import { useState, useEffect } from 'react'
import { IconCheck, IconClose } from '../components/Icons'
import { api } from '../api/client'
import { useToast } from '../components/Toast'
import { LoadingState, ErrorState } from '../components/AsyncState'
import { mensajeError } from '../utils/errores'

// El facility es una «etiqueta de origen» del mensaje: el SIEM la usa para filtrar o enrutar. No
// cambia lo que se envía ni la seguridad; solo debe ser algo que el receptor sepa distinguir.
const FACILITIES: { id: string; titulo: string; ayuda: string }[] = [
  { id: 'local0', titulo: 'local0 — recomendado', ayuda: 'Uso libre para aplicaciones propias. Es la opción estándar para enviar los logs de una aplicación a un SIEM: no se confunde con los mensajes del sistema operativo. Si dudas, deja esta.' },
  ...['local1', 'local2', 'local3', 'local4', 'local5', 'local6', 'local7'].map(f => ({
    id: f, titulo: f, ayuda: 'Uso libre, igual que local0. Sirve para separar este origen de otras aplicaciones que ya usan local0 en el mismo receptor.',
  })),
  { id: 'user', titulo: 'user', ayuda: 'Mensajes de programas de usuario en general. Muy genérico: se mezcla con lo de otras aplicaciones.' },
  { id: 'daemon', titulo: 'daemon', ayuda: 'Servicios del sistema (demonios). Squid es un demonio, pero muchos receptores ya reservan esta etiqueta para el propio sistema operativo.' },
  { id: 'syslog', titulo: 'syslog', ayuda: 'Reservado para mensajes internos del propio servicio syslog. No es adecuado para un proxy.' },
  { id: 'auth', titulo: 'auth', ayuda: 'Seguridad y autenticación. Úsalo solo si el receptor trata estos logs como eventos de seguridad.' },
  { id: 'authpriv', titulo: 'authpriv', ayuda: 'Autenticación privada (acceso a cuentas). Algunos receptores la tratan como confidencial.' },
]

export default function SyslogConfig() {
  const [config, setConfig] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null)
  const { showToast, ToastContainer } = useToast()

  const cargar = () => {
    setLoading(true)
    api.getSyslogConfig().then(r => { setConfig(r); setLoadError(false) })
      .catch(() => { showToast(traducir("Error al cargar la configuración de syslog"), 'error'); setLoadError(true) })
      .finally(() => setLoading(false))
  }

  useEffect(() => { cargar() }, [])

  const handleSave = async () => {
    setSaving(true)
    try {
      const result = await api.updateSyslogConfig(config)
      showToast(result.message, 'success')
    } catch (e) {
      showToast(`Error: ${mensajeError(e)}`, 'error')
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async () => {
    setTesting(true)
    setTestResult(null)
    try {
      const result = await api.testSyslog(config)
      setTestResult({ ok: result.status === 'ok', message: result.message })
    } catch (e) {
      setTestResult({ ok: false, message: mensajeError(e) })
    } finally {
      setTesting(false)
    }
  }

  if (loading) return <LoadingState />
  if (loadError && !config) return <ErrorState onRetry={cargar} />
  if (!config) return <div className="p-8 text-center text-ink-3">{traducir("No se pudo cargar la configuración")}</div>

  return (
    <div className="p-6 md:p-7">
      <ToastContainer />
      <h1 className="page-title mb-2">{traducir("Syslog externo")}</h1>
      <p className="text-sm text-ink-3 mb-6">{traducir("Reenvía los logs de acceso a un SIEM o herramienta de auditoría externa, en tiempo real. Es un canal opcional: mientras esté apagado, no se manda nada a ningún lado.")}</p>

      {/* Estado */}
      <div className={`rounded-xl p-4 mb-6 border ${config.enabled ? 'bg-green-50 border-green-200' : 'bg-brand-50 border-line'}`}>
        <div className="flex items-center gap-3">
          <span className={`inline-flex h-3 w-3 rounded-full ${config.enabled ? 'bg-ok' : 'bg-ink-3'}`} />
          <span className="font-medium text-ink">
            {config.enabled ? traducir('Reenvío activado') : traducir('Reenvío desactivado')}
          </span>
          <label className="ml-auto flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={config.enabled}
              onChange={e => setConfig({ ...config, enabled: e.target.checked })}
              className="w-5 h-5 rounded text-primary-600"
            />
            <span className="text-sm text-ink-2">{traducir("Habilitar")}</span>
          </label>
        </div>
      </div>

      {/* Configuración */}
      <div className="card p-6 mb-6">
        <h2 className="font-medium text-ink mb-4">{traducir("Destino")}</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="syslog-host" className="field-label block mb-1.5">{traducir("Host")}</label>
            <input id="syslog-host" type="text" value={config.host ?? ''} onChange={e => setConfig({ ...config, host: e.target.value })}
              placeholder={traducir("siem.empresa.com o 10.0.0.5")} className="input font-mono text-sm" />
          </div>
          <div>
            <label htmlFor="syslog-port" className="field-label block mb-1.5">{traducir("Puerto")}</label>
            <input id="syslog-port" type="number" value={config.port} onChange={e => setConfig({ ...config, port: Number(e.target.value) })}
              placeholder="514" className="input font-mono text-sm" />
          </div>
          <div>
            <label htmlFor="syslog-protocol" className="field-label block mb-1.5">{traducir("Protocolo")}</label>
            <select id="syslog-protocol" value={config.protocol} onChange={e => setConfig({ ...config, protocol: e.target.value })} className="input text-sm">
              <option value="udp">{traducir("UDP (más simple, puede perder paquetes)")}</option>
              <option value="tcp">{traducir("TCP (confiable, algo más de carga)")}</option>
            </select>
          </div>
          <div>
            <label htmlFor="syslog-facility" className="field-label block mb-1.5">{traducir("Facility")}</label>
            <select id="syslog-facility" value={config.facility} onChange={e => setConfig({ ...config, facility: e.target.value })} className="input text-sm">
              {FACILITIES.map(f => <option key={f.id} value={f.id}>{f.titulo}</option>)}
            </select>
            <p className="field-help mt-1">{traducir(FACILITIES.find(f => f.id === config.facility)?.ayuda ?? '')}</p>
          </div>
          <div>
            <label htmlFor="syslog-rfc-format" className="field-label block mb-1.5">{traducir("Formato del mensaje syslog")}</label>
            <select id="syslog-rfc-format" value={config.rfc_format} onChange={e => setConfig({ ...config, rfc_format: e.target.value })} className="input text-sm">
              <option value="rfc3164">{traducir("RFC 3164 (clásico, el más compatible)")}</option>
              <option value="rfc5424">{traducir("RFC 5424 (estructurado, con fecha ISO)")}</option>
            </select>
          </div>
          <div>
            <label htmlFor="syslog-log-format" className="field-label block mb-1.5">{traducir("Contenido de cada línea")}</label>
            <select id="syslog-log-format" value={config.log_format} onChange={e => setConfig({ ...config, log_format: e.target.value })} className="input text-sm">
              <option value="raw">{traducir("Log nativo de Squid (para AWStats, SARG, el módulo Squid de Splunk/ELK)")}</option>
              <option value="ndjson">{traducir("JSON (para ingesta genérica en un SIEM)")}</option>
            </select>
          </div>
        </div>

        <div className="flex gap-3 mt-4">
          <button onClick={handleSave} disabled={saving} className="btn btn-primary disabled:opacity-50">
            {saving ? traducir('Guardando...') : traducir('Guardar Configuración')}
          </button>
          <button
            onClick={handleTest}
            disabled={testing || !config.host}
            className="bg-blue-600 text-white px-6 py-2 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-50"
          >
            {testing ? traducir('Enviando...') : traducir('Enviar mensaje de prueba')}
          </button>
        </div>
        <p className="text-xs text-ink-3 mt-2">{traducir("\"Enviar mensaje de prueba\" manda un mensaje ahora mismo con los datos de este formulario, sin necesidad de guardar antes — así se puede probar un destino nuevo sin activarlo todavía.")}</p>

        {testResult && (
          <div className={`mt-4 p-3 rounded-lg flex items-start gap-3 ${
            testResult.ok ? 'bg-green-50 border border-green-100' : 'bg-red-50 border border-red-100'
          }`}>
            <span className={`stat-icon flex-none ${testResult.ok ? 'stat-icon-ok' : 'stat-icon-danger'}`}>
              {testResult.ok ? <IconCheck /> : <IconClose />}
            </span>
            <p className="text-sm text-ink-2">{testResult.message}</p>
          </div>
        )}
      </div>

      <div className="card p-6">
        <h2 className="font-medium text-ink mb-2">{traducir("Cómo funciona")}</h2>
        <ul className="text-sm text-ink-2 space-y-1.5 list-disc pl-5">
          <li>Un proceso en segundo plano sigue el access.log igual que <code className="font-mono text-xs">{traducir("tail -f")}</code>{traducir("y reenvía cada línea nueva al destino configurado — no es una exportación puntual, es continuo mientras esté habilitado.")}</li>
          <li>{traducir("Revisa la configuración cada pocos segundos: activarlo, apagarlo o cambiar el destino surte efecto solo, sin reiniciar nada.")}</li>
          <li>{traducir("Mientras está apagado, no se acumula nada para mandar de golpe al activarlo — solo se reenvía lo que llegue después.")}</li>
          <li>{traducir("UDP no confirma entrega: si el destino no está escuchando, el mensaje se pierde en silencio. TCP si falla la conexión lo reintenta en el siguiente lote.")}</li>
        </ul>
      </div>
    </div>
  )
}
