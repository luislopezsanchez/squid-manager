import { traducir } from '../../i18n'
import { Link } from 'react-router-dom'
import { IconShield } from '../../components/Icons'
import { formatBytes, formatFechaHora } from '../../utils/format'
import { DashboardData, InfoTip } from './partes'

export function TopListas({ data, userSort, setUserSort, domainSort, setDomainSort, sortedUsers, topUserValue }: { data: DashboardData; userSort: 'bytes' | 'requests'; setUserSort: (v: 'bytes' | 'requests') => void; domainSort: 'bytes' | 'requests'; setDomainSort: (v: 'bytes' | 'requests') => void; sortedUsers: DashboardData['top_users']; topUserValue: number }) {
  return (
    <>
      {/* Top usuarios + Top dominios + Top bloqueados + Cuentas en un mismo equipo */}
      <div className="grid grid-cols-1 lg:grid-cols-2 2xl:grid-cols-4 gap-4 mb-6">
        <div className="card p-6">
          <div className="flex items-baseline justify-between mb-1">
            <div className="flex items-center gap-1.5">
              <h3 className="font-medium text-ink">{traducir("Top usuarios")}</h3>
              <InfoTip text={traducir("Quién consume más ancho de banda o hace más peticiones. Un consumo alto no es necesariamente un problema, pero es el primer lugar donde mirar si el enlace va lento o si conviene revisar una cuota.")} />
            </div>
            {/* El criterio de orden era ambiguo: se mostraban bytes y peticiones
                sin decir cuál mandaba. Ahora se elige y se ve cuál está activo. */}
            <div className="flex text-xs rounded-md overflow-hidden border border-line">
              <button
                onClick={() => setUserSort('bytes')}
                className={`px-2 py-0.5 transition ${userSort === 'bytes' ? 'bg-brand-700 text-white' : 'text-ink-3 hover:bg-brand-50'}`}
              >{traducir("Datos")}</button>
              <button
                onClick={() => setUserSort('requests')}
                className={`px-2 py-0.5 transition ${userSort === 'requests' ? 'bg-brand-700 text-white' : 'text-ink-3 hover:bg-brand-50'}`}
              >{traducir("Peticiones")}</button>
            </div>
          </div>
          <p className="text-[11px] text-ink-3 mb-4">
            {userSort === 'bytes'
              ? traducir("Ordenado por datos transferidos · últimas 24 horas")
              : traducir("Ordenado por número de peticiones · últimas 24 horas")}
          </p>
          {sortedUsers.length === 0 ? (
            <p className="text-sm text-ink-3">{traducir("Sin datos")}</p>
          ) : (
            <div className="space-y-3">
              {sortedUsers.map((u, i) => {
                const value = userSort === 'bytes' ? u.bytes : u.requests
                const share = (value / topUserValue) * 100
                return (
                  <div key={i}>
                    <div className="flex items-center justify-between text-sm mb-1">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="w-5 h-5 rounded-full text-xs flex items-center justify-center text-white flex-none" style={{ backgroundColor: '#0B497C' }}>{i + 1}</span>
                        <span className="font-medium truncate">{u.user}</span>
                      </div>
                      <div className="text-right flex-none ml-2">
                        <span className="font-semibold tabular">
                          {userSort === 'bytes' ? formatBytes(u.bytes) : `${u.requests} req`}
                        </span>
                        <span className="text-xs text-ink-3 ml-2 tabular">
                          {userSort === 'bytes' ? `${u.requests} req` : formatBytes(u.bytes)}
                        </span>
                      </div>
                    </div>
                    <div className="h-1.5 bg-line-soft rounded-full overflow-hidden">
                      <div className="h-full rounded-full transition-all duration-500"
                           style={{ width: `${share}%`, backgroundColor: '#48B3D0' }} />
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        <div className="card p-6">
          <div className="flex items-baseline justify-between mb-1">
            <div className="flex items-center gap-1.5">
              <h3 className="font-medium text-ink">{traducir("Top sitios visitados")}</h3>
              <InfoTip text={traducir("Qué dominios se piden más veces o consumen más datos. Sirve para decidir con datos reales si vale la pena sumar una ACL nueva: si algo no productivo aparece seguido aquí, es candidato a bloquear.")} />
            </div>
            {/* Mismo criterio que "Top usuarios": antes solo se podía ordenar
                por peticiones, aunque el backend ya traía los bytes de cada
                dominio -un dominio con pocas peticiones pero una descarga
                grande quedaba invisible sin forma de verlo. */}
            <div className="flex text-xs rounded-md overflow-hidden border border-line">
              <button
                onClick={() => setDomainSort('bytes')}
                className={`px-2 py-0.5 transition ${domainSort === 'bytes' ? 'bg-brand-700 text-white' : 'text-ink-3 hover:bg-brand-50'}`}
              >{traducir("Datos")}</button>
              <button
                onClick={() => setDomainSort('requests')}
                className={`px-2 py-0.5 transition ${domainSort === 'requests' ? 'bg-brand-700 text-white' : 'text-ink-3 hover:bg-brand-50'}`}
              >{traducir("Peticiones")}</button>
            </div>
          </div>
          <p className="text-[11px] text-ink-3 mb-4">
            {domainSort === 'bytes'
              ? traducir("Por datos transferidos · últimas 24 horas")
              : traducir("Por número de peticiones · últimas 24 horas")}
          </p>
          {data.top_domains.length === 0 ? (
            <p className="text-sm text-ink-3">{traducir("Sin datos")}</p>
          ) : (
            <div className="space-y-2">
              {data.top_domains.map((d, i) => (
                <div key={i} className="flex items-center justify-between text-sm">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="w-5 h-5 rounded-full text-xs flex items-center justify-center text-white flex-none" style={{ backgroundColor: '#48B3D0' }}>{i + 1}</span>
                    <span className="font-mono text-xs truncate">{d.domain}</span>
                  </div>
                  <span className="text-xs text-ink-3 ml-2 tabular flex-none">
                    {domainSort === 'bytes' ? formatBytes(d.bytes) : d.requests}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card p-6">
          <div className="flex items-baseline justify-between mb-1">
            <div className="flex items-center gap-1.5">
              <h3 className="font-medium text-ink">{traducir("Top sitios bloqueados")}</h3>
              <InfoTip text={traducir("Contra qué dominios está chocando la política de acceso ahora mismo. Si un dominio se repite mucho, la regla que lo bloquea está funcionando de verdad, no es solo teoría en la configuración.")} />
            </div>
          </div>
          <p className="text-[11px] text-ink-3 mb-4">{traducir("Por número de bloqueos · últimas 24 horas")}</p>
          {data.top_blocked.length === 0 ? (
            <p className="text-sm text-ink-3">{traducir("Sin bloqueos")}</p>
          ) : (
            <div className="space-y-2">
              {data.top_blocked.map((d, i) => (
                <div key={i} className="flex items-center justify-between text-sm">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="w-5 h-5 rounded-full text-xs flex items-center justify-center text-white bg-red-500 flex-none">{i + 1}</span>
                    <span className="font-mono text-xs truncate">{d.domain}</span>
                  </div>
                  <span className="text-xs text-ink-3 ml-2 tabular flex-none">{d.requests}x</span>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Reemplaza a "Usuarios con más peticiones denegadas": mismo dato
            que ya se armó para la pestaña "IPs compartidas" de Actividad de
            red (get_ips_compartidas), acá solo el top 4 con link a la vista
            completa -es una señal de seguridad real (cuenta compartida,
            credenciales que circulan), no otro ranking de bloqueos más. */}
        <div className="card p-6 flex flex-col">
          <div className="flex items-baseline justify-between mb-1">
            <div className="flex items-center gap-1.5">
              <IconShield className="w-4 h-4 text-ink-3" />
              <h3 className="font-medium text-ink">{traducir("Cuentas en un mismo equipo")}</h3>
              <InfoTip text={traducir("Direcciones IP desde las que navegó más de un usuario autenticado distinto. No es un veredicto -puede ser un equipo compartido de verdad-, pero es una señal que vale la pena revisar: credenciales que circulan entre personas se ven así.")} />
            </div>
          </div>
          <p className="text-[11px] text-ink-3 mb-4">{traducir("Mismo equipo (IP), más de una cuenta autenticada · últimas 24 horas. Cada caso sale de la lista 24 h después de la última vez que se vio.")}</p>
          {data.ips_compartidas.length === 0 ? (
            <p className="text-sm text-ink-3">{traducir("No se detectaron IPs con más de un usuario en esta ventana.")}</p>
          ) : (
            <div className="space-y-3 flex-1">
              {data.ips_compartidas.map((row, i) => (
                <div key={row.ip} className="flex items-center justify-between text-sm gap-2">
                  <div className="min-w-0">
                    <span className="font-mono text-xs text-ink-2">{row.ip}</span>
                    <p className="text-[11px] text-ink-3 truncate">{row.usuarios.join(', ')}</p>
                    {row.primera_vez && row.ultima_vez && (
                      <p className="text-[11px] text-ink-3 tabular">
                        {traducir("Visto")}: {formatFechaHora(row.primera_vez)} → {formatFechaHora(row.ultima_vez)}
                      </p>
                    )}
                  </div>
                  <span className="pill-warn px-2 py-0.5 rounded-full text-[10px] font-bold flex-none">
                    {traducir("{n} cuentas", { n: row.usuarios.length })}
                  </span>
                </div>
              ))}
            </div>
          )}
          <Link to="/reportes/actividad" className="text-[11px] font-semibold mt-3 pt-3 border-t border-line-soft" style={{ color: 'var(--brand-700)' }}>
            {traducir("Ver todas en Actividad de red →")}
          </Link>
        </div>
      </div>

      {/* Últimas conexiones */}
      <div className="card overflow-hidden">
        <div className="flex items-center gap-1.5 p-6 pb-4">
          <h3 className="font-medium text-ink">{traducir("Últimas conexiones")}</h3>
          <InfoTip text={traducir("Las peticiones más recientes registradas en el access.log de Squid. Cada fila es una transacción completa: qué IP la hizo, qué usuario (si se autenticó), a qué dominio fue, el código de respuesta y cuántos datos se transfirieron.")} />
        </div>
        <div className="overflow-x-auto">
          <table className="table-panel">
            <thead className="bg-brand-50 border-y border-line-soft">
              <tr>
                <th className="text-left px-6 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Hora")}</th>
                <th className="text-left px-6 py-2 text-xs font-medium text-ink-3 uppercase">IP</th>
                <th className="text-left px-6 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Usuario")}</th>
                <th className="text-left px-6 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Dominio")}</th>
                <th className="text-left px-6 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Estado")}</th>
                <th className="text-right px-6 py-2 text-xs font-medium text-ink-3 uppercase">{traducir("Bytes")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-50">
              {data.connections.map((c, i) => (
                <tr key={i} className="hover:bg-brand-50">
                  <td className="px-6 py-2 text-xs text-ink-3 font-mono">{c.time}</td>
                  <td className="px-6 py-2 text-xs font-mono text-ink-2">{c.ip}</td>
                  <td className="px-6 py-2 text-xs font-medium">{c.user}</td>
                  <td className="px-6 py-2 text-xs font-mono text-ink-2 max-w-xs truncate">{c.domain}</td>
                  <td className="px-6 py-2">
                    <span className={`px-2 py-0.5 text-xs font-medium rounded-full ${
                      c.denied ? 'pill-danger' : 'pill-ok'
                    }`}>{c.status}</span>
                  </td>
                  <td className="px-6 py-2 text-right text-xs font-mono text-ink-3">{formatBytes(c.bytes)}</td>
                </tr>
              ))}
              {data.connections.length === 0 && (
                <tr><td colSpan={6} className="px-6 py-8 text-center text-ink-3">{traducir("Sin conexiones recientes")}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
