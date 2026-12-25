# Instalación nativa (sin Docker)

**Español · [English](instalacion-nativa.en.md) · [Português](instalacion-nativa.pt.md)**

SquidManager puede desplegarse sin Docker, con Squid, el panel, PostgreSQL y
nginx corriendo como servicios del sistema. Es la alternativa al despliegue con
contenedores, no un complemento: en una misma máquina se usa uno **o** el otro.

Para quién tiene sentido:

- Redes donde la política interna no permite Docker.
- Un equipo que ya hace de proxy y donde meter un runtime de contenedores es
  añadir una pieza que nadie quería.
- Appliances o máquinas pequeñas, donde ahorrarse la capa de contenedores se
  nota.

## Requisitos

- Ubuntu 24.04 o Debian 12, x86_64 (hace falta Python 3.11 o más nuevo: Ubuntu 22.04 trae 3.10 y las dependencias ya no lo admiten).
- Acceso root.
- Salida a internet para descargar paquetes y clonar el repositorio.

> ⚠️ **Ubuntu 26.04 todavía no está soportado.** Trae Python 3.14 por
> defecto, y `psycopg[binary]` y `pydantic-core` no tienen binarios
> compilados para esa versión (`pydantic-core` ni siquiera compila desde
> código fuente: su toolchain de Rust —PyO3 0.22— no soporta Python 3.14
> en absoluto). El paso 8 del instalador falla con `ERROR: Could not find
> a version that satisfies the requirement psycopg-binary==3.2.3`. Usa
> Ubuntu 24.04 o Debian 12 hasta que el ecosistema Python se ponga al día.

## Instalación

```bash
wget https://raw.githubusercontent.com/luislopezsanchez/squid-manager/main/install-nativo.sh
less install-nativo.sh          # revisa qué va a hacer en tu servidor
chmod +x install-nativo.sh
sudo ./install-nativo.sh
```

Al terminar imprime la URL del panel y la contraseña inicial de `admin`, que hay
que cambiar en el primer acceso.

Se puede ajustar con variables de entorno:

```bash
WEB_PORT=8080 PROXY_PORT=3130 sudo -E ./install-nativo.sh
```

| Variable | Por defecto | Qué es |
|---|---|---|
| `WEB_PORT` | `3000` | Puerto del panel |
| `PROXY_PORT` | `3128` | Puerto del proxy |
| `API_PORT` | `8000` | Puerto interno de la API (solo escucha en localhost) |
| `INSTALL_DIR` | `/opt/squid-manager` | Dónde vive el código |
| `APP_USER` | `squidmgr` | Usuario con el que corre el panel |
| `BRANCH` | `main` | Rama del repositorio a desplegar |

## Si tu servidor sale a Internet por un proxy corporativo

El instalador descarga paquetes (`apt`), el repositorio (`git`), las dependencias de Python (`pip`) y las de
la interfaz (`npm`), así que necesita salir por el proxy, y el panel lo necesita después para comprobar y
aplicar actualizaciones. La forma más cómoda es con el script, que además prueba la salida **antes** de
instalar:

```bash
git clone https://github.com/luislopezsanchez/squid-manager.git && cd squid-manager
cp proxy.conf.example proxy.conf && nano proxy.conf     # servidor, puerto y credenciales
sudo ./install-tras-proxy.sh --nativo
```

Deja el proxy guardado en `/etc/squidmanager/proxy.env` (solo `root`) y lo usan el instalador, el panel y las
actualizaciones, también las programadas. Si solo descargaste `install-nativo.sh`, exporta el proxy y usa
`sudo -E`; el instalador lo detecta y lo guarda él mismo:

```bash
export https_proxy='http://USUARIO:CLAVE@IP_PROXY:PUERTO' http_proxy="$https_proxy"
sudo -E ./install-nativo.sh
```

La guía completa (CA corporativa, destinos internos, manual) está en
[instalacion-tras-proxy.md](instalacion-tras-proxy.md#instalación-nativa-sin-docker).

---

## Recién instalado, el proxy no deja pasar a nadie

Es deliberado, y conviene saberlo antes de probar.

Entre que Squid arranca y que existe una configuración de verdad hay unos
segundos. La configuración de ese hueco **niega todo salvo `localhost`**: si
permitiera la red local, cualquiera del rango privado podría usar el proxy sin
credenciales durante ese rato —y durante todo el tiempo que pasara hasta que
alguien entrara al panel—.

El panel sustituye ese arranque por la configuración definitiva, con
autenticación, en cuanto el backend levanta. El instalador lo comprueba antes de
terminar y avisa si no ha llegado a pasar.

Consecuencia práctica: **recién instalado no navega nadie**, porque todavía no
hay ningún usuario del proxy. Crea el primero en el panel, en *Usuarios → Nuevo
usuario*, y a partir de ahí el proxy pide usuario y contraseña.

```bash
# sin credenciales: 407, que es lo correcto
curl -x http://IP_DEL_SERVIDOR:3128 -o /dev/null -w "%{http_code}\n" http://example.com
```

## Qué instala, y por qué así

### `squid-openssl`, no `squid`

Debian y Ubuntu empaquetan Squid dos veces. El paquete `squid` a secas es la
variante **GnuTLS**: no trae `--with-openssl`, no trae `--enable-ssl-crtd` y no
incluye `security_file_certgen`. Con él, el SSL Bump del panel no puede
funcionar, y el fallo aparecería mucho más tarde y sin relación aparente con la
causa.

`squid-openssl` sí trae todo lo que el proyecto necesita —OpenSSL, ssl-crtd,
delay pools, autenticación básica NCSA y LDAP, 65536 descriptores— así que **no
hay que compilar nada**. El instalador lo comprueba explícitamente y aborta si
el binario que encuentra no está compilado con OpenSSL.

Los dos paquetes instalan el mismo binario `/usr/sbin/squid` y no pueden
convivir: instalar uno desinstala el otro.

### Privilegios: usuario propio y tres órdenes

El panel **no corre como root**. Se crea el usuario `squidmgr`, cuyo grupo
primario es `proxy`, y un fichero de sudoers con tres órdenes literales, sin
comodines:

```
squidmgr ALL=(root) NOPASSWD: /usr/sbin/squid -f /etc/squid/squid.conf -k reconfigure
squidmgr ALL=(root) NOPASSWD: /usr/sbin/squid -k parse -f /etc/squid/squid.conf.candidate
squidmgr ALL=(root) NOPASSWD: /usr/bin/systemctl restart squid
```

Es bastante menos de lo que concede el modo Docker, donde el backend necesita el
socket del daemon —que es equivalente a root en la máquina—.

Que el grupo primario sea `proxy` no es un detalle: es lo que permite al panel
escribir los ficheros que Squid tiene que leer (el htpasswd de los usuarios, la
configuración de LDAP) sin necesidad de `chown`, que exigiría privilegios. Los
ficheros con secretos se crean con modo 640 y grupo `proxy`, de modo que sólo
root, el panel y Squid pueden leerlos.

### Base de datos

PostgreSQL en la misma máquina. **SQLite no sirve**: hay nueve operaciones en
las migraciones (`drop_column`, `drop_constraint`, `create_foreign_key`…) que
SQLite no soporta sin `batch_alter_table`, y el proyecto no lo usa.

### Rotación de logs

El paquete de Squid trae su propio `/etc/logrotate.d/squid`; el instalador lo
aparta como `squid.dpkg-orig` y pone el del proyecto. La diferencia importa: el
nuestro fuerza a Squid a reabrir el fichero después de rotarlo. Sin eso, Squid
sigue escribiendo en el fichero ya renombrado, `/var/log/squid/access.log` deja
de existir, y el panel se queda a cero —tarjetas, gráficas, registros y
estadísticas salen todas de ahí— mientras la navegación sigue funcionando con
normalidad, así que nada delata el fallo.

## Diferencias de comportamiento frente a Docker

Son tres, todas deliberadas.

**El puerto vive en el `squid.conf`.** En Docker, Squid escucha siempre en un
puerto interno fijo y Docker publica hacia fuera el que elige el panel. En
nativo no hay traducción: Squid escucha directamente donde diga el panel, y
cambiar de puerto es reescribir el fichero y reiniciar el servicio, sin recrear
nada.

**El tráfico se mide de la máquina entera**, no de una interfaz virtual
dedicada al proxy. En un equipo que hace de proxy y poco más la diferencia es
despreciable; si la máquina hace otras cosas, su tráfico también cuenta en la
tarjeta de tráfico en tiempo real.

**El estado se consulta a systemd.** El panel muestra `active` / `failed` en
lugar de `running` / `exited`.

## Operación

```bash
systemctl status squid squidmanager nginx    # estado
journalctl -u squidmanager -f                # registros del panel
journalctl -u squid -f                       # registros de Squid
```

Configuración en `/opt/squid-manager/.env`. Tras editarla:

```bash
systemctl restart squidmanager
```

## Recuperar el acceso si se pierde la contraseña

```bash
cd /opt/squid-manager
sudo ./reset-admin-password.sh
```

Resetea la contraseña de `admin` sin necesitar la actual (genera una nueva y
la muestra una única vez) — igual que `pihole -a -p` en Pi-hole. Reactiva la
cuenta e invalida cualquier sesión ya abierta. Ver
[docs/production.md](production.md#recuperar-el-acceso-si-se-pierde-la-contraseña)
para más opciones (fijar una contraseña elegida, resetear otro admin).

## Actualizar

`upgrade-nativo.sh` es la forma recomendada — un script aparte del
instalador, que se baja fresco cada vez, hace un backup de la base, trae el
código nuevo de forma segura y recién ahí corre el `install-nativo.sh` ya
actualizado (que es quien preserva tu configuración y repara lo que un
`git pull` a secas nunca vuelve a tocar: paquete de PostgreSQL, drop-in de
Kerberos, rotación de logs):

```bash
cd /opt/squid-manager
wget -O upgrade-nativo.sh https://raw.githubusercontent.com/luislopezsanchez/squid-manager/main/upgrade-nativo.sh
sudo BRANCH=main bash upgrade-nativo.sh
```

Ver [docs/actualizacion.md](actualizacion.md) para el detalle completo —
incluido por qué no alcanza con re-correr `install-nativo.sh` a mano—, el
comando manual equivalente y qué hacer si algo falla a mitad de camino.

### Actualizar desde una version sin Kerberos

Si la instalación es de antes de la versión 0.18.0 y usa (o va a usar)
Kerberos/Negotiate, y preferís el camino manual en vez de re-correr el
instalador, hace falta un paso más, una sola vez — una instalación nueva ya
lo trae el propio instalador, y volver a correrlo también lo repara solo:

```bash
sudo mkdir -p /etc/systemd/system/squid.service.d
sudo tee /etc/systemd/system/squid.service.d/squidmanager-kerberos.conf > /dev/null <<'EOF'
[Service]
Environment=KRB5_CONFIG=/etc/squid/krb5.conf
EOF
sudo systemctl daemon-reload
sudo systemctl restart squid
```

Sin esto, Squid no ve la variable de entorno que le dice dónde está el
`/etc/squid/krb5.conf` que el panel genera al aplicar cambios: la
autenticación Negotiate falla siempre con `Bad encryption type` pese a un
keytab correcto (ver [docs/kerberos.md](kerberos.md)). El `daemon-reload` solo
recarga la definición del servicio; hace falta además el `restart` porque las
variables de entorno de un proceso se fijan al arrancarlo, no se pueden
inyectar en uno que ya está corriendo.

## Desinstalar

```bash
sudo systemctl disable --now squidmanager squid
sudo rm -f /etc/systemd/system/squidmanager.service /etc/sudoers.d/squidmanager
sudo rm -f /etc/nginx/sites-enabled/squidmanager
sudo systemctl daemon-reload && sudo systemctl reload nginx
sudo rm -rf /opt/squid-manager
```

La base de datos, `/etc/squid` y los certificados se conservan a propósito:
bórralos aparte si de verdad quieres empezar de cero.
