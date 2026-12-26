import { traducir } from '../i18n'
import { useState, useEffect } from 'react'
import { api, notificarCambioPendiente } from '../api/client'
import { useToast } from '../components/Toast'
import { LoadingState, ErrorState } from '../components/AsyncState'
import { ZonaHoraria } from '../components/ZonaHoraria'
import { mensajeError } from '../utils/errores'

interface Setting {
  value: string
  category: string
  description: string | null
}

const CATEGORIES = [
  { key: 'network', label: traducir("Red") },
  { key: 'cache', label: traducir("Caché") },
  { key: 'security', label: traducir("Seguridad") },
  { key: 'logging', label: traducir("Registros") },
  { key: 'general', label: traducir("General") },
]

// Ajustes cuyo valor solo puede ser uno de un conjunto fijo y conocido: un
// <select> evita el typo silencioso que un <input> de texto libre no detecta
// (p. ej. "flase" en ssl_bump_enabled, que el generador interpreta como
// "true" por defecto y activa la interceptación de HTTPS sin que nadie lo
// pidiera). Se declara aparte, keyed por el nombre del ajuste, para poder
// sumar otros campos de valores conocidos sin tocar el resto del componente.
const ENUM_SETTINGS: Record<string, { value: string; label: string }[]> = {
  ssl_bump_enabled: [
    { value: 'true', label: traducir('Sí — interceptar HTTPS para filtrar por dominio') },
    { value: 'false', label: traducir('No — solo tunelizar (splice), sin filtrar dentro de HTTPS') },
  ],
  proxy_auth_scheme: [
    { value: 'basic', label: traducir('Basic — usuario y contraseña en claro (cifrado solo por HTTPS/SSL Bump)') },
    { value: 'digest', label: traducir('Digest — el navegador nunca envía la contraseña, solo un hash (RFC 2617). Solo usuarios locales, no LDAP.') },
    { value: 'none', label: traducir('Sin autenticación local — solo para un proxy hijo con proxy padre configurado (el control de acceso lo hace el padre)') },
  ],
}

export default function Settings() {
  const [settings, setSettings] = useState<Record<string, Setting>>({})
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)
  const [saving, setSaving] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [testingDns, setTestingDns] = useState(false)
  const [dnsResult, setDnsResult] = useState<{ ok: boolean; message: string } | null>(null)
  const { showToast, ToastContainer } = useToast()

  // Un DNS que no responde no rompe una web: deja de resolver todas a la vez.
  // Por eso se puede comprobar antes de guardar, y no solo al aplicar.
  const handleTestDns = async () => {
    setTestingDns(true)
    setDnsResult(null)
    try {
      setDnsResult(await api.testDns(settings['dns_nameservers']?.value || ''))
    } catch (e) {
      setDnsResult({ ok: false, message: mensajeError(e) })
    } finally {
      setTestingDns(false)
    }
  }

  const loadSettings = () => {
    api.getSettings().then(r => { setSettings(r); setLoadError(false) })
      .catch(() => { showToast(traducir("Error al cargar configuración"), 'error'); setLoadError(true) })
      .finally(() => setLoading(false))
  }

  useEffect(() => { loadSettings() }, [])

  const handleSave = async (key: string) => {
    setSaving(key)
    setError('')
    try {
      const setting = settings[key]
      await api.updateSetting(key, setting.value, setting.category, setting.description || '')
      notificarCambioPendiente()
      showToast(traducir('Configuración «{k}» guardada correctamente', { k: key }))
    } catch (e) {
      setError(mensajeError(e))
      showToast(`Error al guardar: ${mensajeError(e)}`, 'error')
    } finally {
      setSaving(null)
    }
  }

  const updateValue = (key: string, value: string) => {
    setSettings({ ...settings, [key]: { ...settings[key], value } })
  }

  if (loading) return <LoadingState />
  if (loadError && Object.keys(settings).length === 0) return <ErrorState onRetry={loadSettings} />

  return (
    <div className="p-6 md:p-7">
      <ToastContainer />
      <h1 className="page-title mb-2">{traducir("Configuración de Squid")}</h1>
      <p className="text-sm text-ink-3 mb-6">
        {traducir("Parámetros generales del proxy.")}{' '}
        <span className="font-medium text-ink-2">
          {traducir("Guardar aquí no los aplica todavía")}
        </span>
        {': '}{traducir("cada ajuste se guarda en la BD, pero Squid no lo usa hasta pulsar «Aplicar cambios» arriba.")}
      </p>

      <ZonaHoraria />

      {error && <div className="mb-4 bg-danger-soft text-danger text-[13px] p-3 rounded-lg">{error}</div>}

      {CATEGORIES.map(cat => {
        const catSettings = Object.entries(settings).filter(([_, s]) => s.category === cat.key)
        if (catSettings.length === 0) return null

        return (
          <div key={cat.key} className="mb-8">
            <h2 className="text-lg font-bold text-ink mb-3">{cat.label}</h2>
            <div className="card divide-y divide-line-soft">
              {catSettings.map(([key, setting]) => (
                <div key={key} className="p-4">
                  <div className="flex items-center gap-4">
                    <div className="flex-1">
                      <label htmlFor={`setting-${key}`} className="block text-sm font-mono font-medium text-ink-2">{key}</label>
                      {setting.description && <p className="text-xs text-ink-3 mt-0.5">{setting.description}</p>}
                    </div>
                    <div className="flex-1">
                      {ENUM_SETTINGS[key] ? (
                        <select
                          id={`setting-${key}`}
                          value={setting.value}
                          onChange={e => updateValue(key, e.target.value)}
                          className="w-full px-3 py-1.5 border border-line rounded-lg focus:ring-2 focus:ring-primary-500 text-sm"
                        >
                          {ENUM_SETTINGS[key].map(opt => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                          ))}
                        </select>
                      ) : (
                        <input
                          id={`setting-${key}`}
                          type="text"
                          value={setting.value}
                          onChange={e => {
                            updateValue(key, e.target.value)
                            if (key === 'dns_nameservers') setDnsResult(null)
                          }}
                          placeholder={key === 'dns_nameservers' ? '172.27.0.1 1.1.1.1' : undefined}
                          className="w-full px-3 py-1.5 border border-line rounded-lg focus:ring-2 focus:ring-primary-500 font-mono text-sm"
                        />
                      )}
                    </div>
                    {key === 'dns_nameservers' && (
                      <button
                        onClick={handleTestDns}
                        disabled={testingDns}
                        className="btn btn-ghost btn-sm"
                        title={traducir("Consulta a esos servidores para ver si responden, sin guardar nada")}
                      >
                        {testingDns ? traducir('Probando...') : traducir('Probar')}
                      </button>
                    )}
                    <button
                      onClick={() => handleSave(key)}
                      disabled={saving === key}
                      className="btn btn-primary btn-sm"
                      title={traducir("Se guarda ya mismo; Squid no lo usa hasta pulsar «Aplicar cambios» arriba")}
                    >
                      {saving === key ? '...' : <>{traducir('Guardar')} <span className="text-amber-300 font-bold" aria-hidden="true">*</span></>}
                    </button>
                  </div>

                  {key === 'dns_nameservers' && dnsResult && (
                    <div
                      className={`mt-3 text-[13px] p-2.5 rounded-lg ${
                        dnsResult.ok ? 'bg-success-soft text-success' : 'bg-danger-soft text-danger'
                      }`}
                    >
                      {dnsResult.ok ? '✓ ' : '✕ '}{dnsResult.message}
                    </div>
                  )}

                  {key === 'proxy_auth_scheme' && setting.value === 'none' && (
                    <div className="mt-3 text-[13px] p-2.5 rounded-lg bg-amber-50 text-amber-800 border border-amber-200">
                      ⚠ {traducir('Este proxy no pedirá usuario ni contraseña a sus clientes: cualquiera que llegue al puerto navega directamente. Solo tiene sentido si hay un proxy padre configurado y habilitado (es quien hace el control de acceso real) — al aplicar, el panel lo exige y rechaza el cambio si no lo hay.')}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )
      })}
    </div>
  )
}