import { traducir } from '../i18n'
import React, { useState, useEffect } from 'react'
import { api, setToken } from '../api/client'
import AuthShell from '../components/AuthShell'
import { IconSpinner, IconAlert } from '../components/Icons'
import { mensajeError } from '../utils/errores'

export default function Login() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [version, setVersion] = useState('')

  // "SquidManager vX.Y" quedaba escrito a mano y se desincronizaba con cada
  // release -llegó a mostrar v0.6 estando ya en v0.20-. /health devuelve la
  // versión real que corre en este servidor en concreto.
  useEffect(() => {
    api.health().then(h => h.version && setVersion(h.version)).catch(() => {})
  }, [])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      const data = await api.login(username, password)
      setToken(data.access_token)
      if (data.role) localStorage.setItem('role', data.role)
      // Una contraseña que conoce quien creó la cuenta no sirve como secreto:
      // se cambia antes de entrar al panel.
      if (data.must_change_password) {
        localStorage.setItem('mustChangePassword', '1')
        window.location.href = '/cambiar-contrasena'
        return
      }
      localStorage.removeItem('mustChangePassword')
      window.location.href = '/'
    } catch (err) {
      setError(mensajeError(err) || 'No se pudo iniciar sesión')
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthShell
      titulo="SquidManager"
      subtitulo="Panel de gestión del proxy"
      pie={version ? `SquidManager v${version}` : 'SquidManager'}
    >
      <form onSubmit={handleSubmit}>
        <div className="field">
          <label className="field-label" htmlFor="usuario">{traducir("Usuario")}</label>
          <input
            id="usuario"
            type="text"
            className="input"
            value={username}
            onChange={e => setUsername(e.target.value)}
            autoComplete="username"
            autoFocus
            required
          />
        </div>

        <div className="field">
          <label className="field-label" htmlFor="clave">{traducir("Contraseña")}</label>
          <input
            id="clave"
            type="password"
            className="input"
            value={password}
            onChange={e => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </div>

        {error && (
          <div className="flex items-start gap-2.5 bg-danger-soft text-danger text-[13px] p-3 rounded-lg mb-4">
            <IconAlert className="w-4 h-4 flex-none mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <button type="submit" disabled={loading} className="btn btn-primary w-full py-2.5 text-[14.5px]">
          {loading ? (
            <>
              <IconSpinner className="w-5 h-5 animate-spin" />{traducir("Entrando…")}</>
          ) : (
            'Entrar'
          )}
        </button>
      </form>
    </AuthShell>
  )
}
