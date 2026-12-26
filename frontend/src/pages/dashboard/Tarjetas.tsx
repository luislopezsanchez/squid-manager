import { traducir } from '../../i18n'
import { IconActivity, IconArrowDown, IconArrowUp, IconBolt, IconDashboard, IconGauge, IconLink } from '../../components/Icons'
import { formatRate, formatNumber } from '../../utils/format'
import { DashboardData, InfoTip, Sparkline, MultiGauge } from './partes'

export function TarjetasPrincipales({ t, sparkTraffic, sparkRequests, sparkConnections, sparkCache }: { t: DashboardData['traffic']; sparkTraffic: number[]; sparkRequests: number[]; sparkConnections: number[]; sparkCache: number[] }) {
  return (
    <>
      {/* Métricas principales - 5 tarjetas con tendencia.
          Con un grid de columnas fijas (1/2/3/5), 5 tarjetas nunca reparten
          parejo salvo en 1 o 5 columnas: en el rango intermedio (p.ej. una
          laptop de 1366px, que cae justo en 3 columnas) sobra media fila
          vacía -eso es lo que se veía "deformado". Con flex-wrap en cambio
          cada fila se reparte el ancho disponible entre las tarjetas que
          entran en ELLA, así que una fila incompleta (2 tarjetas, o 1 sola)
          se estira para ocupar todo el ancho en vez de dejar un hueco -se
          ve bien en cualquier resolución sin tener que afinar breakpoints
          a mano para este número impar de tarjetas. */}
      {/* Por debajo de 2xl (1536px) las 5 tarjetas se achican en vez de
          amontonarse en menos columnas: min-w bajó de 230 a 150 (entran las
          5 sin envolver en el ancho de una laptop), padding/tipografía/icono
          se reducen con 2xl: y el sparkline se oculta -es lo que más espacio
          pedía y, a diferencia del número, no es algo que se pierda de
          vista: la tendencia real está en el gráfico grande de más abajo.
          El corte es 2xl y no xl a propósito: a un ancho apenas mayor a
          1280px (ej. 1300-1400px) el modo "completo" (texto sm, icono
          32px) no entraba cómodo -el título se cortaba con "..." o, peor,
          envolvía a dos líneas de forma dispareja entre tarjetas. Recién a
          partir de 1536px hay margen real para el tamaño completo; entre
          1280 y 1536 estas tarjetas siguen compactas aunque la fila de
          Tráfico+Sistema de abajo (que corta en xl) ya haya pasado a dos
          columnas -son anchos disponibles distintos (1/5 de la fila acá,
          2/5 allá), así que no tienen por qué compartir el mismo corte. */}
      <div className="flex flex-wrap gap-4 mb-6">
        <div className="card border border-line-soft flex-1 min-w-[150px] max-w-[380px] p-3 2xl:p-5">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <h3 className="text-[11px] 2xl:text-sm text-ink-3 truncate 2xl:whitespace-normal 2xl:overflow-visible 2xl:text-clip">{traducir("Tráfico actual")}</h3>
              <InfoTip position="bottom" text={traducir("Velocidad de datos que pasa por el proxy ahora mismo: bajada (del Internet hacia los clientes) y subida (de los clientes hacia Internet). El gráfico muestra la tendencia de los últimos minutos.")} />
            </div>
            <span className="stat-icon w-6 h-6 2xl:w-8 2xl:h-8 [&>svg]:w-3 [&>svg]:h-3 2xl:[&>svg]:w-[17px] 2xl:[&>svg]:h-[17px]"><IconDashboard /></span>
          </div>
          <p className="text-lg 2xl:text-2xl font-bold tabular truncate" style={{ color: '#0B497C' }}>{formatRate(t.total_bytes_per_second)}</p>
          <div className="hidden 2xl:block"><Sparkline values={sparkTraffic} color="#0B497C" /></div>
          <div className="flex justify-between text-[10px] 2xl:text-xs text-ink-3 gap-1">
            <span className="flex items-center gap-1 truncate"><IconArrowDown className="w-3 h-3 flex-none" />{formatRate(t.rx_bytes_per_second)}</span>
            <span className="flex items-center gap-1 truncate"><IconArrowUp className="w-3 h-3 flex-none" />{formatRate(t.tx_bytes_per_second)}</span>
          </div>
        </div>

        <div className="card border border-line-soft flex-1 min-w-[150px] max-w-[380px] p-3 2xl:p-5">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <h3 className="text-[11px] 2xl:text-sm text-ink-3 truncate 2xl:whitespace-normal 2xl:overflow-visible 2xl:text-clip">{traducir("Peticiones (60s)")}</h3>
              <InfoTip position="bottom" text={traducir("Cuántas solicitudes HTTP procesó el proxy en el último minuto. RPM = peticiones por minuto. OK = sirvió sin denegar; denegadas = bloqueadas por política de acceso (403/407).")} />
            </div>
            <span className="stat-icon w-6 h-6 2xl:w-8 2xl:h-8 [&>svg]:w-3 [&>svg]:h-3 2xl:[&>svg]:w-[17px] 2xl:[&>svg]:h-[17px]"><IconGauge /></span>
          </div>
          <p className="text-lg 2xl:text-2xl font-bold tabular truncate" style={{ color: '#2E93BC' }}>{formatNumber(t.total_requests_60s)}</p>
          <div className="hidden 2xl:block"><Sparkline values={sparkRequests} color="#2E93BC" /></div>
          <p className="text-[10px] 2xl:text-xs text-ink-3 truncate">
            {traducir("{ok} OK · {denegadas} denegadas", {
              ok: t.total_requests_60s - t.denied_requests_60s,
              denegadas: t.denied_requests_60s,
            })}
            <span className="ml-2 text-ink-2 font-medium">{formatNumber(t.requests_per_minute)} {traducir("rpm")}</span>
          </p>
        </div>

        <div className="card border border-line-soft flex-1 min-w-[150px] max-w-[380px] p-3 2xl:p-5">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <h3 className="text-[11px] 2xl:text-sm text-ink-3 truncate 2xl:whitespace-normal 2xl:overflow-visible 2xl:text-clip">{traducir("Conexiones activas")}</h3>
              <InfoTip position="bottom" text={traducir("Direcciones IP distintas que generaron tráfico en el último minuto. «Autenticados» son las que enviaron un usuario válido: una IP puede tener tráfico sin usuario (ruido de fondo del navegador) por eso son números distintos.")} />
            </div>
            <span className="stat-icon w-6 h-6 2xl:w-8 2xl:h-8 [&>svg]:w-3 [&>svg]:h-3 2xl:[&>svg]:w-[17px] 2xl:[&>svg]:h-[17px]"><IconLink /></span>
          </div>
          <p className="text-lg 2xl:text-2xl font-bold tabular truncate" style={{ color: '#0A2C48' }}>{t.active_ips.length}</p>
          <div className="hidden 2xl:block"><Sparkline values={sparkConnections} color="#0A2C48" /></div>
          {/* "IPs" y "autenticados" son poblaciones distintas: una IP puede
              generar tráfico entero sin que ninguna petición traiga un
              usuario válido (típico del ruido de fondo del navegador). Decir
              "N usuarios" ahí sugería que era un subconjunto del número de
              arriba, y "1 conexión · 0 usuarios" se leía como contradicción. */}
          <p className="text-[10px] 2xl:text-xs text-ink-3 truncate">
            {traducir(
              t.active_ips.length === 1
                ? "1 IP · {n} autenticados"
                : "{ips} IPs · {n} autenticados",
              { ips: t.active_ips.length, n: t.active_users.length },
            )}
          </p>
        </div>

        {/* Aciertos de caché: es la métrica que dice si el proxy está
            ahorrando tráfico de verdad, que es su razón de ser. Ocupa el sitio
            de la RAM del proxy, que ya se muestra en la tarjeta Sistema. */}
        <div className="card border border-line-soft flex-1 min-w-[150px] max-w-[380px] p-3 2xl:p-5">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <h3 className="text-[11px] 2xl:text-sm text-ink-3 truncate 2xl:whitespace-normal 2xl:overflow-visible 2xl:text-clip">{traducir("Aciertos de caché (60s)")}</h3>
              <InfoTip position="bottom" text={traducir("Porcentaje de peticiones que Squid sirvió desde su caché sin ir a Internet. Más alto = menos tráfico saliente y respuestas más rápidas. «Sin peticiones cacheables» significa que no hubo contenido cacheable, no que la caché falle.")} />
            </div>
            <span className="stat-icon w-6 h-6 2xl:w-8 2xl:h-8 [&>svg]:w-3 [&>svg]:h-3 2xl:[&>svg]:w-[17px] 2xl:[&>svg]:h-[17px]"><IconBolt /></span>
          </div>
          {/* Igual que el resto de las tarjetas: sin datos se muestra como 0,
              no con un símbolo especial. El subtítulo de abajo ya aclara que
              es "sin peticiones cacheables" y no un acierto real del 0%. */}
          <p className="text-lg 2xl:text-2xl font-bold tabular truncate" style={{ color: '#2F9E75' }}>
            {t.cache_hit_ratio ?? 0}%
          </p>
          <div className="hidden 2xl:block"><Sparkline values={sparkCache} color="#2F9E75" /></div>
          <p className="text-[10px] 2xl:text-xs text-ink-3 tabular truncate">
            {t.cache_hit_ratio === null
              ? traducir("Sin peticiones cacheables")
              : traducir("{hits} desde caché · {fallos} al origen", {
                  hits: t.cache_hits,
                  fallos: t.cache_misses,
                })}
          </p>
        </div>

        {/* Tarjeta "Salud de las peticiones" con MultiGauge: mismo estilo
            visual que los gauges de Sistema (size=100, stroke=9,
            strokeLinecap round, icono + valor + label en el centro, detail
            debajo). La leyenda va a la derecha, vertical, para aprovechar el
            ancho de la tarjeta en la fila de 5. */}
        <div className="card border border-line-soft flex-1 min-w-[150px] max-w-[380px] flex flex-col p-3 2xl:p-5">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <h3 className="text-[11px] 2xl:text-sm text-ink-3 truncate 2xl:whitespace-normal 2xl:overflow-visible 2xl:text-clip">{traducir("Salud de las peticiones")}</h3>
              <InfoTip position="bottom" text={traducir("Resultado de las peticiones del último minuto. Verde (2xx) = correctas. Azul (3xx) = redirecciones. Amarillo (4xx) = error del cliente o bloqueo. Rojo (5xx) = el servidor falló.")} />
            </div>
            <span className="stat-icon w-6 h-6 2xl:w-8 2xl:h-8 [&>svg]:w-3 [&>svg]:h-3 2xl:[&>svg]:w-[17px] 2xl:[&>svg]:h-[17px]"><IconActivity /></span>
          </div>
          {(() => {
            const total = t.total_requests_60s
            const segments = [
              { count: t.http_codes['2xx'], color: '#2F9E75' },
              { count: t.http_codes['3xx'], color: '#48B3D0' },
              { count: t.http_codes['4xx'], color: '#E0A036' },
              { count: t.http_codes['5xx'], color: '#C0392F' },
              { count: t.http_codes.other, color: '#95A5A6' },
            ]
            if (total === 0) {
              return <div className="flex-1 grid place-items-center text-sm text-ink-3 py-6">{traducir("Sin peticiones")}</div>
            }
            {/* "Otros" (sin código de respuesta: conexión cortada antes de
                tiempo, cliente que aborta, etc.) se dibuja en el anillo
                (color #95A5A6, ver `segments` arriba) pero antes no tenía
                fila propia acá ni entraba en el resumen "OK · errores" de
                abajo -el total del centro no cerraba con lo que se veía
                listado, como si esas peticiones hubieran desaparecido. */}
            const legendItems = [
              { label: '2xx', desc: 'OK', count: t.http_codes['2xx'], color: '#2F9E75' },
              { label: '3xx', desc: traducir('Redir.'), count: t.http_codes['3xx'], color: '#48B3D0' },
              { label: '4xx', desc: traducir('Cliente'), count: t.http_codes['4xx'], color: '#E0A036' },
              { label: '5xx', desc: traducir('Servidor'), count: t.http_codes['5xx'], color: '#C0392F' },
              { label: traducir('Otros'), desc: traducir('Sin código'), count: t.http_codes.other, color: '#95A5A6' },
            ].filter(s => s.count > 0)
            const okCount = t.http_codes['2xx'] + t.http_codes['3xx']
            const errCount = t.http_codes['4xx'] + t.http_codes['5xx']

            return (
              <>
                {/* Compacta (debajo de xl): el anillo con leyenda no entra en
                    una tarjeta tan angosta -mismo criterio que el resto de la
                    fila, número grande + un resumen de una sola línea. */}
                <div className="2xl:hidden">
                  <p className="text-lg font-bold tabular truncate" style={{ color: 'var(--ink)' }}>{formatNumber(total)}</p>
                  <p className="flex items-center gap-1 text-[10px] text-ink-3 mt-1 truncate">
                    <span className="w-1.5 h-1.5 rounded-full flex-none" style={{ background: '#2F9E75' }} />
                    <span className="tabular">{okCount} OK</span>
                    {errCount > 0 && (
                      <>
                        <span className="w-1.5 h-1.5 rounded-full flex-none ml-1" style={{ background: '#C0392F' }} />
                        <span className="tabular">{errCount} {traducir("err")}</span>
                      </>
                    )}
                  </p>
                </div>

                {/* Completa (xl y más ancho): anillo + leyenda, como ya estaba. */}
                <div className="hidden 2xl:flex items-center gap-2 flex-1">
                  <MultiGauge
                    segments={segments}
                    total={total}
                    label={traducir("peticiones")}
                    detail=""
                    Icon={IconActivity}
                  />
                  {/* Leyenda vertical a la derecha + resumen al pie */}
                  <div className="flex flex-col gap-1.5 text-[11px] flex-1 min-w-0">
                    {legendItems.map(s => (
                      <div key={s.label} className="flex items-center gap-2">
                        <span className="w-2.5 h-2.5 rounded-sm flex-none" style={{ backgroundColor: s.color }} />
                        <span className="font-medium text-ink-2 tabular">{s.label}</span>
                        <span className="text-ink-3 text-[10px] truncate">{s.desc}</span>
                        <span className="ml-auto font-semibold tabular text-ink">{s.count}</span>
                      </div>
                    ))}
                    <div className="mt-1 pt-1.5 border-t border-line-soft text-[10px] text-ink-3 tabular">
                      {okCount} {traducir("OK")} · {errCount} {traducir("errores")}
                      {t.http_codes.other > 0 && <> · {t.http_codes.other} {traducir("otros")}</>}
                    </div>
                  </div>
                </div>
              </>
            )
          })()}
        </div>
      </div>
    </>
  )
}
