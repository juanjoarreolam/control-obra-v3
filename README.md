# Control de Obra

Gestión interna de las obras de la constructora. Monolito Django 6.1 con plantillas del servidor y
HTMX 2.x ([ADR 0004](docs/adr/0004-stack-hosting-y-autenticacion.md)). Vocabulario en
[`CONTEXT.md`](CONTEXT.md); decisiones en [`docs/adr/`](docs/adr/).

## Requisitos

Python 3.13, [uv](https://docs.astral.sh/uv/) y Docker Desktop. Los comandos son para Git Bash en
Windows (en PowerShell funcionan igual, salvo `cp`).

## Puesta en marcha

```bash
uv sync                                  # dependencias exactas de uv.lock en .venv
docker compose up -d --wait              # Postgres 16 de desarrollo (contenedor control-obra-v2-db)
cp .env.example .env                     # y ajusta POSTGRES_DB (ver abajo)
.\scripts\postgres-de-pruebas.ps1 instalar   # Postgres 16 nativo de las pruebas (PowerShell; ver abajo)
.\scripts\postgres-de-pruebas.ps1 env        # su usuario y su clave en el .env de cada worktree
docker exec control-obra-v2-db createdb -U control_obra co_t29   # tu base; falla si ya existe
uv run python manage.py migrate
uv run python manage.py createsuperuser  # el email es opcional
uv run python manage.py runserver 127.0.0.1:8000
```

La app queda en <http://127.0.0.1:8000/> y pide entrar. El admin de Django, solo para
emergencias, está en `/admin-emergencia/`.

### Una base por worktree

El contenedor `control-obra-v2-db` es uno solo para todos los worktrees (el `docker-compose.yml`
fija el nombre del proyecto, así que da igual desde dónde se levante). Cada worktree usa su propia
base para no pisarse con los demás:

- En el `.env` del worktree (no se commitea): `POSTGRES_DB=co_t<n>`, donde `<n>` es el ticket.
- Créala una vez con `docker exec control-obra-v2-db createdb -U control_obra co_t<n>`.
- Las pruebas crean y borran `test_co_t<n>` solas, en el Postgres nativo; no hace falta crearla.

### El Postgres de las pruebas

Las pruebas locales van a un Postgres 16 nativo en `127.0.0.1:5433`, no al de Docker: en Windows
cada consulta al de Docker pasa por el reenvío de puertos de WSL y tarda unos 500 µs, contra 60 µs
del nativo, y una muestra de la suite corre entre 25 y 30 % más rápido (medido el 12 nov 2026).
`scripts/postgres-de-pruebas.ps1 instalar` baja los binarios portátiles de EDB a
`%LOCALAPPDATA%\control-obra-pg` (sin servicio ni administrador), compara el zip con la huella que
guarda el script y deja una tarea que lo arranca al iniciar sesión; `estado`, `arrancar`, `parar` y
`quitar` hacen lo que dicen. Las pruebas lo toman de `POSTGRES_PRUEBAS_PORT=5433` en el `.env`: `config/settings.py` la usa solo bajo pytest,
así que el servidor de desarrollo, con el mismo `.env`, sigue en el de Docker. Sin la variable,
como en el CI, las pruebas van a `POSTGRES_PORT`.

Las pruebas entran con su propio usuario, `control_obra_pruebas`, que no es superusuario: crea
bases y roles (las pruebas crean roles sin `LOGIN` y entran a ellos con `SET ROLE`), pero no
administra el servidor ni corre programas en él. El superusuario, `control_obra`, tiene una clave
al azar que solo guarda `%LOCALAPPDATA%\control-obra-pg\clave-del-superusuario.txt` y que el
script no muestra. `env` le pone al usuario de pruebas una clave nueva y la escribe, con
`POSTGRES_PRUEBAS_USER` y `POSTGRES_PRUEBAS_PASSWORD`, en el `.env` de cada worktree de
`git worktree list`, sin mostrarla; vuelve a correrlo tras crear un worktree, sin pruebas a medias
(pierden la conexión). Avisa de la rama cuyo `config/settings.py` aún no lee esas variables: sus
pruebas fallan al autenticar hasta que traiga `main`. Bajo pytest, `config/settings.py` las usa
en lugar de `POSTGRES_USER` y `POSTGRES_PASSWORD`; sin ellas, como en el CI, usa las de siempre.

Un Postgres instalado antes tiene la clave del de Docker en su superusuario: `rotar` se la cambia,
crea el usuario de pruebas y, si lo confirmas, borra las bases `test_*`, que son del superusuario
y el usuario de pruebas no puede rehacer (las que tengan conexiones se quedan: vuelve a correrlo).
Cada worktree pierde una vez su `--reuse-db`. Luego, `env`.

## Pruebas, lint y arquitectura

```bash
uv run pytest                            # todas; --fail-on-template-vars y --reuse-db ya van en la configuración
uv run pytest --create-db                # rehace la base de pruebas, que --reuse-db conserva entre corridas
uv run pytest -n 8 --dist loadfile       # la suite completa en local: 8 procesos
uv run pytest tests/test_arquitectura.py # solo la prueba de arquitectura
uv run playwright install chromium       # una vez: el Chromium de las pruebas en navegador
uv run pytest -m navegador -n 8 --dist loadfile   # solo las de navegador (Playwright); sin ellas: -m "not navegador"
uv run ruff check . && uv run ruff format --check .   # lint (ruff format . para arreglar)
uv run python manage.py makemigrations --check --dry-run   # migraciones al día
```

La base que conserva `--reuse-db` queda como la dejan las migraciones, roles de serie incluidos:
`conftest.py` la recarga después de cada prueba transaccional. Si cortas una corrida a la mitad de
una de ellas, la siguiente va con `--create-db`: la base pudo quedar con filas de más o sin roles
(sin roles, la corrida se detiene y lo pide). Además lleva autovacuum apagado en cada tabla
(`autovacuum_enabled = false`): `conftest.py` lo apaga al empezar cada corrida, nueva o conservada,
porque un autovacuum a media prueba deja estadísticas con las que una consulta tarda minutos (#495).
Por lo mismo, publicar un presupuesto no corre su `ANALYZE` en las pruebas (#544): `conftest.py` lo
apaga en todas menos en `presupuesto/tests/test_estadisticas_al_publicar.py`, que deja las cifras
de la tabla como las encontró.

En paralelo, cada proceso usa su propia base, `test_<POSTGRES_DB>_gw0`, `_gw1`…
`--dist loadfile` manda cada archivo entero a un proceso: las fixtures de módulo, como el recorrido
de `config/tests/test_el_menu_sigue_las_ligas.py` (entre 35 y 50 s en el CI), se arman una sola
vez. El barrido de permisos (`config/tests/barrido.py`, ADR 0002) pide cada ruta de la app sin
sesión, sin rol, desde otra obra y sin costos, un archivo por actor (`test_barrido_*.py`) para que
se repartan entre las partes del CI. En local van 8 procesos. La laptop (Intel Core Ultra 9 386H, 31 GB) tiene 16 núcleos que no
son iguales: 4 de alto rendimiento, 8 equilibrados y 4 de bajo rendimiento. Medido el 24 nov 2026
con una suite acotada (98 archivos, 1199 pruebas, 3 rondas, la mediana de cada una):

| `-n` | 2 | 3 | 4 | 6 | 8 | 10 |
|---|---|---|---|---|---|---|
| Tiempo | 152.6 s | 102.2 s | 80.5 s | 56.0 s | 46.9 s | 42.1 s |
| Contra `-n 2` | 1.0× | 1.5× | 1.9× | 2.7× | 3.3× | 3.6× |

Hasta 6 procesos cada uno rinde más del 90 %; de 8 a 10 solo se ganan 5 s, y 8 deja núcleos para
el resto de la máquina. La memoria libre no bajó de 14.5 GB con ninguno. La suite completa tardó
4 min 07 s con `-n 8`, contra 10 min 28 s con `-n 2`. Con muchos procesos la marca el archivo más
largo, que corre entero en uno solo: `config/tests/test_la_navegacion_ofrece_lo_que_abre.py`,
unos 131 s. Las de navegador (498) también van con `-n 8`: cada proceso levanta su servidor y su
Chromium, y bajan de 16 min 34 s sin `-n` a 3 min 53 s (8 min 51 s con `-n 2`), con 12.5 GB
libres como mínimo. No corras dos suites a la vez, y apaga `control-obra-v2-mssql` si no vas a importar
un Opus. Para un archivo o un `-k`, sin `-n`. El CI sigue con `-n auto`.

CI (`.github/workflows/ci.yml`) corre lint, arquitectura y migraciones en cada PR y en cada push
a `main`. La suite completa, contra un Postgres 16, solo en una PR que no es borrador: al abrirla
lista o marcarla lista, y al ponerle la etiqueta `suite-completa` y en cada push mientras la
tenga. `/implement-spec` le pone la etiqueta al marcarla lista; antes de fusionar, trae `main` a la rama
si cambió. En `main` no se repite (a mano: `gh workflow run CI --ref main`). Corre en las máquinas de GitHub: el lint, la arquitectura y las migraciones van en un job; después, cada uno en su máquina y
a la vez, las pruebas en 6 partes (`-n auto --dist loadfile`) y las de navegador en 5 (`-n 3 --dist loadfile`).
`--parte K/N` (`tests/partes.py`, plugin que registra `conftest.py`) deja la parte K de N de lo que eligió `-m`, por
archivos completos repartidos por número de pruebas; sin ella corre todo, como en local. Para validar el workflow en local:
`MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/repo" -w /repo rhysd/actionlint:latest`.

## Importador de Opus

Corre en el equipo del administrador, no en el servidor
([ADR 0004](docs/adr/0004-stack-hosting-y-autenticacion.md)). Restaura el respaldo en un SQL
Server de Docker, arma el presupuesto y escribe el archivo que se sube a la app:

```bash
uv run python manage.py importar_opus "ruta/al/respaldo.zip"   # o el .bak directo
# → ruta/al/respaldo.presupuesto.json.gz, y un resumen: agrupadores por nivel, conceptos,
#   importe de los conceptos, cuánto se desvía la explosión de insumos (tope ±0.01 %) y, si
#   las hay, las categorías de mano de obra sin salario base en Opus, por clave y nombre (el
#   archivo se escribe igual), y cuántos renglones en blanco no entraron y de qué agrupador.
```

- Usa el contenedor `control-obra-v2-mssql` (puerto `127.0.0.1:14330`); si está detenido lo
  arranca y, si no existe, lo crea con `MSSQL_ACCEPT_EULA=Y`, `MSSQL_PID` y `MSSQL_SA_PASSWORD`.
  La base restaurada y la copia del `.bak` se borran al terminar.
- Rechaza el respaldo, sin escribir nada, si el árbol no cuadra con el importe de la hoja o la
  explosión no cuadra.
- Un renglón de concepto que quedó en blanco en Opus (sin concepto y sin nada capturado) no
  entra al archivo. Si le capturaron algo, el respaldo se rechaza diciendo dónde está cada uno.
- El formato del archivo (versionado) está documentado en `presupuesto/opus/archivo.py`, que
  también lo lee y lo valida para la app.
- Las pruebas usan un respaldo sintético (`presupuesto/tests/opus_sintetico.py`). Las de los
  respaldos reales (`presupuesto/tests/test_respaldos_reales.py`) se saltan si no están
  `OPUS_ZIP_VIVIENDA`, `OPUS_ZIP_URBANIZACION`, `OPUS_ZIP_CUMBRES` y `MSSQL_SA_PASSWORD` en el
  ambiente. `OPUS_ZIP_CUMBRES` es la ruta al zip de Opus del prototipo de demostración (su ruta
  real sigue en el `.env`), el que da los $3,000.00 de mano de obra a salario base de «ESCALERA 1».
  Los respaldos y los archivos que salen de ellos nunca entran al repo.

## Script de facturas del SAT

Cada madrugada baja del SAT, con la e.firma de cada empresa, las facturas que los proveedores les
emiten, y sube a la app por la entrada del script (`compras:entrada_del_script`), con un token
que solo sirve para eso
([ADR 0025](docs/adr/0025-la-efirma-no-sale-del-equipo-del-administrador.md)), las de un proveedor
validado al que esa empresa le emitió algún pedido; las demás se quedan en resguardo en su cuenta
([ADR 0033](docs/adr/0033-solo-llegan-los-comprobantes-de-proveedores-validados-con-pedidos.md)). Corre en el equipo
del administrador, en una cuenta de Windows creada solo para él y desde un clon propio de esa
cuenta. Es el paquete `sat/`, que no es app de Django; sus dependencias propias (el Administrador
de credenciales y `requests`) van en el grupo `sat`. `satcfdi`, con el que habla con el SAT, va
en las de todos: la app lo usa para verificar el sello de cada comprobante
([ADR 0037](docs/adr/0037-un-comprobante-solo-entra-si-su-sello-coincide-con-su-contenido.md)).

```bash
uv run python -m sat descargar <configuración>   # la tarea de madrugada, en la cuenta del script
uv run python -m sat revisar <configuración>     # sin descargar nada, qué falta; error si algo
uv run python -m sat recordar <estado>           # al iniciar tu sesión, desde tu clon
```

### Instalación

`bash scripts/asistente-sat.sh`, en Git Bash, desde la raíz de tu clon con `main` al día y sin
cambios: lo que corre como la cuenta del script sale de `scripts/asistente-sat.sh` y
`scripts/asistente-sat.ps1` de ahí, y el asistente avisa si no son los de `main` en GitHub. Lo
corre el administrador; ningún agente. Hace falta una USB con el `.cer` y el `.key` de cada
empresa (no se copian a tu cuenta: van de la USB a la del script), sus contraseñas y la facultad
«Subir facturas» en la app. Antes de la primera etapa espera a que el historial del portapapeles
de Windows esté apagado, porque guardaría el token al copiarlo, y al terminar dice cómo vaciarlo.
En nueve etapas:

1. Revisa lo que hace falta: Git instalado para todos los usuarios, el cliente OpenSSH de Windows
   y `gh` con sesión.
2. Crea la cuenta estándar `control-obra-sat`: no es de Administradores y su contraseña no vence.
3. Como esa cuenta: su carpeta `sat\` en su perfil, con permiso solo para ella;
   `C:\ProgramData\control-obra-sat\`, donde deja el estado para el aviso (ella escribe y tu
   cuenta solo lee), y la llave SSH de su clon.
4. Agrega esa llave en GitHub como llave de despliegue de solo lectura.
5. Como esa cuenta: clona `main` en `sat\codigo` (o lo trae al día; solo habla con un servidor que
   tenga las identidades que publica GitHub), instala uv en `sat\uv` (de una versión fija, no la
   última, y solo si su zip tiene la huella SHA-256 que guarda el asistente) y, de `uv.lock`, las dependencias del script, con un Python
   suyo.
6. Como esa cuenta: de cada empresa, su clave, su RFC, su `.cer` y su `.key` y la fecha de
   arranque (lo sugerido: la del primer pedido emitido); escribe `sat\configuracion.toml`.
7. Como esa cuenta: las contraseñas de las e.firmas y el token, tecleados en su ventana, a su
   Administrador de credenciales (servicio `control-obra-sat`; usuarios `efirma <clave>` y
   `token de la app`, los de `sat/servicios.py`).
8. Mete la cuenta en «Usuarios del registro de rendimiento», que le da el permiso de iniciar sesión
   como trabajo por lotes (sin él su tarea no arranca). Registra en el Programador de tareas,
   carpeta `control-obra-sat`: `descargar`, a las 02:00
   como la cuenta del script, haya o no sesión abierta y lo antes posible si el equipo estaba
   apagado a esa hora; y `recordar`, al iniciar tu sesión, a tu nombre y sin elevar. Luego corre
   `recordar` una vez como su tarea, desde tu clon, con `sat/estado-de-ejemplo.json`: sale un
   cuadro de prueba o, si no corre (sin `.venv`, o algo que no importa), dice qué falló.
9. Como esa cuenta, «revisar la instalación».

Lo de «como esa cuenta» corre en otra ventana, tras teclear la contraseña de la cuenta; la cuenta
y las tareas, tras el aviso del Control de cuentas de usuario. Ninguna contraseña, token ni
e.firma pasa por la ventana del asistente ni queda en un archivo. Cada etapa dice qué hizo y cómo
comprobarlo, y se puede repetir: `bash scripts/asistente-sat.sh 7 9` corre solo esas dos.

| Qué | Dónde |
|---|---|
| Las e.firmas, la configuración, el clon y uv | `sat\` en el perfil de `control-obra-sat`: `efirmas\`, `configuracion.toml`, `codigo\`, `uv\`. Solo ella entra. |
| Las solicitudes, el registro de corridas, los XML por UUID y lo que la app ya contestó | `sat\trabajo\`: `solicitudes.json`, `registro.txt`, `archivo\`, `entregadas.json`. |
| Las contraseñas de las e.firmas y el token | El Administrador de credenciales de `control-obra-sat`. |
| El estado para el aviso, sin RFC ni facturas | `C:\ProgramData\control-obra-sat\estado.json`: tu cuenta lo lee. |

### Mantenerlo

- **Traer al día el clon del script**: solo a mano y solo desde `main`, para que corra únicamente
  código que ya fusionaste. Cuando `main` traiga cambios en `sat/`, `cfdi/` o las dependencias:
  `bash scripts/asistente-sat.sh 5 9` (trae `main` de GitHub con su llave, sincroniza sus
  dependencias y revisa). Nunca desde tu clon ni desde una rama.
- **Renovar una e.firma**: `bash scripts/asistente-sat.sh 6 7 9`, con el `.cer` y el `.key`
  nuevos en la USB.
- **Cambiar el token** (regenerado o revocado en «Subir facturas»): `bash scripts/asistente-sat.sh 7 9`.
- **La contraseña de la cuenta**: no la restablezcas, porque Windows perdería lo que la cuenta
  guardó en su Administrador de credenciales. Si se olvida, restablécela como administrador
  (`net user control-obra-sat *`) y repite `7 8 9`.
- **Saber si corre**: «recordar» muestra un cuadro al iniciar tu sesión si algo falla varias noches,
  la app rechaza el token o una e.firma vence en 30 días o menos; también si el estado no se lee,
  con el motivo. Lee el estado solo con la biblioteca estándar y `sat/aviso.py`, para que el cuadro
  salga aunque lo demás no importe en tu clon. Si el script no envía facturas porque una
  empresa de su configuración no está dada de alta en Administración › Empresas (o su RFC ahí es
  otro), el cuadro nombra esa empresa por su clave y dice qué hacer; no lo anuncia como «La app
  falló». Lo que queda en resguardo no se avisa: no es falla ni cuenta como por subir. Una llamada al SAT que no contesta en dos minutos (`ESPERA_DEL_SAT`) se reintenta como
  cualquier otra falla, salvo la solicitud: el SAT pudo registrarla, y repetirla con los mismos
  datos gasta del límite de solicitudes idénticas, así que esa noche cuenta como falla y la
  siguiente pide otra ventana. La descarga de un paquete tiene su propio tope, de 15 minutos
  (`ESPERA_DE_LA_DESCARGA`, a confirmar en la primera corrida: el registro anota cuánto tardó cada
  paquete); la que no termina en él tampoco se reintenta esa noche, porque el SAT deja bajar cada
  paquete 2 veces, y su mensaje dice que fue el tope del script y no el SAT. Un paquete ya guardado
  no se vuelve a bajar. Una empresa que falla por lo que sea (el SAT, un paquete dañado, una
  respuesta que no se esperaba) no detiene a las demás; si la descarga entera no corre (un
  `solicitudes.json` que no se lee), la subida corre igual, y al revés: lo que no corrió cuenta como
  falla de esa noche. Cada archivo de `sat\trabajo\` se escribe entero o se queda como estaba. La
  dirección de la app en `configuracion.toml` debe empezar con `https://`: si no, el script no le
  manda el token y «revisar la instalación» lo nombra. Sin cuadro,
  `C:\ProgramData\control-obra-sat\estado.json` dice cuándo fue la última corrida, y la bandeja de
  facturas, la última vez que el script usó su token, suba algo o no. El registro de cada corrida
  solo lo lee la cuenta del script: dice cada noche cuántas facturas quedaron en resguardo, cuántas
  no se enviaron por una empresa sin alta y, de cada XML que el lector no lee, su motivo (no se
  envía, ni cuenta como por subir o como falla).

### La garantía

La e.firma, la configuración y los XML pertenecen a otra cuenta de Windows. En Windows nativo
Claude Code no tiene sandbox y todo lo que tu cuenta lee lo lee un agente que corre como tú; por
eso el bloqueo lo hace Windows, y en el repo no hay nada que proteger. Se sostiene mientras:

- Claude Code nunca corra «como administrador», y no aceptes una elevación del Control de cuentas
  de usuario que pida una sesión de Claude Code;
- el clon del script solo se actualice a mano desde `main`: así un agente no puede cambiar el
  código que lee la e.firma;
- la contraseña de la cuenta del script no quede donde tu cuenta la lea: ni en un archivo, ni en
  el navegador, ni con `runas /savecred`.

No cubre un proceso elevado, a ti mismo, ni la app en producción, donde las facturas ya subidas
viven por diseño.

## Presupuestos publicados

El administrador sube el archivo del importador en **Presupuesto → Publicar versión**, en el menú de la obra
(sin rol en ella no lo tiene: entra por **Administración → Obras → Publicar versión**),
revisa a qué presupuesto va y qué cambia, y publica: la versión queda vigente al instante
([ADR 0005](docs/adr/0005-versiones-heredan-por-id-de-opus-sin-bloquear.md)).

- Fuera de `presupuesto`, el presupuesto se lee **solo** con `presupuesto.vigente` (árbol,
  explosión de un agrupador en unidad de Opus, renglones retirados), siempre sobre la versión
  vigente. Nadie lee renglones de una versión concreta. El tipo de un presupuesto (vivienda o
  urbanización) no es una lectura del árbol: la regla de su orden, su agrupación y sus rótulos
  viven en `presupuesto.tipo_de_presupuesto`, que importan `avance`, `config`, `programa`,
  `reportes` y `subcontratos`.
- Los presupuestos de una obra se listan con `vigente.lista_de_presupuestos(obra)`, que los trae
  ya en el orden común (la vivienda antes que la urbanización y, en cada tipo, por nombre en
  orden natural), agrupados por tipo y con si la obra trae los dos: quien los pinta, o recorre
  algo presupuesto por presupuesto para pintarlo, los pide ahí y no ordena nada.
  `vigente.presupuestos(obra)` es la consulta, para quien cuenta, suma o filtra en la base. Lo
  vigila `tests/test_un_solo_orden_de_presupuestos.py`, que lleva anotados los recorridos que
  solo suman.
- Lo que cuelga del presupuesto (lotes, partidas de control, requisiciones) apunta a
  `presupuesto.models.Renglon`, la identidad estable de un renglón entre versiones
  (presupuesto × ID de Opus), y los insumos a `presupuesto.models.Insumo` (único por clave en la
  obra).
- Publicar se hace con `presupuesto.publicacion` (`subir`, `revisar`, `publicar`). Al pulsar
  «Publicar», la vista revisa sin los avisos de las partidas y `publicar` usa esa revisión; si la
  publicación se rechaza, `completar_los_avisos` se los calcula sin leer otra vez el archivo. Ya
  publicada, la versión avisa a control de obra lo que le deja (`presupuesto/avisos.py`).
- Una clave del archivo en otra unidad o con otra descripción que en otro presupuesto de la obra es
  un conflicto que quien publica resuelve en la revisión (conservar la de la obra o tomar la del
  archivo). Si la obra comparte almacén, sus claves se comparan además con las de las demás obras
  que surte (`almacenes.choques`, ADR 0038), solo las que se almacenan en alguna: otra unidad solo
  se resuelve conservando la del almacén, y otra descripción se avisa sin detener. `publicar` vuelve
  a comparar siempre, comparta o no, con el almacén ya tomado (ADR 0010).
- Lotes ([ADR 0009](docs/adr/0009-lotes-desde-el-nivel-de-lotificacion-de-opus.md)): al publicar
  la versión base, la pantalla pregunta «¿De qué es este presupuesto?»: con «Vivienda», el
  administrador elige el nivel de lotificación; con «Urbanización», queda sin lotes. La app marca
  «Vivienda» y propone el nivel cuando encuentra uno en el que los hermanos son idénticos, y
  «Urbanización» cuando no. Las versiones siguientes no lo preguntan. Se leen con `vigente.lotes(presupuesto)` y
  `vigente.lotes_retirados(presupuesto)` (el agrupador se retiró o salió del nivel: los lotes
  vigentes nunca se anidan). Una app que cargue cosas a los lotes (requisiciones)
  registra en su `AppConfig.ready` una fuente con `lotificacion.registrar_usos_de_lotes`: así
  `presupuesto` sabe, sin importarla, que el nivel ya no se puede cambiar.
- Partidas de control ([ADR 0001](docs/adr/0001-avance-por-partida-de-control.md)): control de
  obra las elige en **Partidas de control** del presupuesto, una vez sobre la rama modelo; la app
  las replica en los demás lotes por su posición (`presupuesto.partidas`). Ver presupuesto las
  cuenta y dice cuántos conceptos están sin partida, como «Por revisar». Compras las lee con
  `vigente.partidas(presupuesto)` (cada una con su `lote`) y
  `vigente.explosion_por_partida(partidas)` (la explosión de cada una, sin lo de las partidas
  que una versión dejó dentro de ella, de uno o varios presupuestos). Lo demás que compras y el
  almacén preguntan sobre una partida también lo responde `vigente`: sus **posiciones**
  (`posiciones`, `posicion`: la de la rama modelo con sus réplicas), si **admite cargos**
  (`admite_cargos(obra, cargos)`: de otra obra, lote retirado o partida retirada, cada cargo
  como si se preguntara solo, en una consulta y otra si algún lote guardado no es el de hoy de
  ninguna partida de la pregunta; el cargo va al lote de hoy de la partida o al que guardó la
  requisición), su **ruta dentro del lote** (`rutas_en_el_lote`, para las compras previas) y
  qué traer para nombrarla (`para_nombrar`). Compras y el almacén no leen la rama modelo, el presupuesto del renglón ni el
  renglón del lote (`tests/test_el_presupuesto_visto_desde_fuera.py`). Las apps
  que les cargan algo (requisiciones, avance) registran su fuente con
  `partidas.registrar_usos_de_partidas`: una partida con usos ya no se quita. Las que ligan algo a
  una posición y guardan su clave (`cobro.PosicionLigada`, `subcontratos.RenglonDelAlcance`)
  registran además la suya con `partidas.registrar_ligas_de_posicion`: la clave puede estar
  retirada, y la partida que se edita en esa posición tampoco se quita ni cambia sus conceptos.
  Con partidas, el nivel de lotificación no se cambia. Las reglas del árbol (qué partida queda dentro de otra, el
  lote de un renglón, qué partida de la rama modelo cambia de lote) viven una sola vez en
  `versiones.Arbol`, que se arma sin base de datos; la revisión antes de publicar las aplica al
  archivo convertido a ese árbol (`versiones.arbol_del_archivo`).

## Requisiciones

El residente arma la requisición desde el celular en **Inicio → Requisiciones** de la obra, por
dos caminos. «Agregar por partida»: elige la partida de control, los lotes (si marca varios, la
cantidad se reparte según lo que le falta a cada uno), el insumo y la cantidad, en la unidad de
Opus o en una unidad de compra. «Agregar por insumo»: marca varios insumos, los lotes, y escribe
cuánto va a cada partida y lote. Un insumo lleva a lo más un renglón por partida de control y
lote: agregar donde ya tiene uno suma a ese renglón, en los dos caminos ([ADR
0026](docs/adr/0026-un-renglon-por-insumo-partida-y-lote.md)). Tiene a lo más un borrador por
obra, que solo él ve; al enviarlo recibe su folio (`R-n`, consecutivo por obra).

- Dominio en `compras.requisiciones` (`crear`, `agregar`, `agregar_en_celdas`, `editar_cantidades`,
  `quitar_insumo`, `enviar`, `cancelar_renglon`, `rechazar_renglon`, `cancelar`,
  `rechazar_insumo`, `cancelar_insumo`, `recalcular_estado`). «Agregar por insumo» marca varios
  insumos y sus lotes, y su paso de cantidades (`compras.captura_por_insumo`) da una celda por
  insumo, partida y lote con saldo, cada una con lo que le falta de sugerencia;
  `agregar_en_celdas` carga cada cantidad a su partida, sin reparto. Cada insumo se captura ahí en una sola unidad, la de su encabezado
  (`compras.forms.UnidadDelInsumo`), que arranca en la última con que se requisitó. La
  requisición se lee por insumo, sin enviar y enviada (`compras.por_insumo`: cada insumo con sus
  lotes y sus partidas sumados). Sin enviar se corrige por insumo: «Editar cantidades» cambia y
  quita sus renglones de golpe, en una unidad para todos, y «Quitar el insumo» lo saca de todos
  sus lotes. Enviada, cada insumo dice cuántos de sus renglones siguen por pedir y cada lote el
  estado de los suyos; con un lote elegido, cada renglón trae su estado y su botón («Rechazar»
  a compras, «Cancelar renglón» a quien pidió), y el insumo, «Rechazar lo por pedir de este
  insumo» o «Cancelar lo por pedir» (`rechazar_insumo` y `cancelar_insumo`): de una vez, con un
  motivo, sus renglones por pedir de los que nada se ha pedido (`SIN_NADA_PEDIDO`; el pedido en
  parte se queda por pedir) y, al rechazar, un solo aviso a quien pidió. Unidades de
  compra en `almacen.unidades` (con historial; las comparten las obras cuyo insumo tiene la
  misma clave y la misma unidad de Opus, con nombres del catálogo de unidades, ADR 0019; viven
  en el almacén, ver «Dependencias en un solo sentido»). Una corrección de factor la propone
  compras con motivo y vale al autorizarla el administrador, o al corregirla él directo (#369);
  lo ya capturado, también en un borrador, conserva el factor con que se capturó. Dos cantidades
  van en la misma unidad de compra solo si coinciden el nombre (como lo compara el catálogo) y el
  factor (`almacen.unidades.Unidad.es_la_misma`, spec #847): la requisición por insumo suma en la
  de Opus dos kilos de distinto factor, y «Editar cantidades» abre en «La de cada renglón».
- **Saldo por requisitar** = explosión de la partida de control (en su lote) menos los
  descuentos, en unidad de Opus. Se calcula **solo** en `compras.saldo`; cada fuente de
  descuento («requisiciones», luego «compras previas») está en `saldo.DESCUENTOS`. Rebasarlo
  pide motivo y, al enviar, avisa a quienes emiten o autorizan pedidos en la obra. Al sumar a un
  renglón, cambiarlo de unidad o generar la propuesta, la cantidad se convierte a los cuatro
  decimales de la captura, al medio hacia arriba, o hacia abajo si solo así cabe en el saldo
  (`requisiciones.a_la_unidad_del_renglon`): 3 bulto en caja de 7 son 0.4286 y, si solo caben 3,
  0.4285. La propuesta que ni en la unidad de Opus cabe a esos decimales lleva su cantidad exacta.
- Se requisitan material, herramienta, equipo y fletes; la mano de obra, los trabajos y lo
  que está en `(%)mo` no. La regla vive en `presupuesto.models` (`se_compra` para un insumo,
  `que_se_compran` para una consulta): `compras` (`es_requisitable`, `requisitables`) y el
  almacén le preguntan.

### Compras previas a la fecha de corte

En una obra en curso, compras sube **una sola vez** lo comprado antes de la fecha de corte desde
**Cotizaciones → Compras previas**: descarga la plantilla de Excel (`compras.previas.plantilla`,
con las hojas `Insumos` y `Partidas` llenas con los de la obra; el modelo está en
`docs/plantillas/`), la llena y la sube. `compras.previas.cargar` valida todo el archivo (clave
en los presupuestos vigentes, fecha anterior al corte, factor si la unidad es nueva, partida y
lote existentes) y, si algo está mal, no carga nada y señala cada fila. La plantilla se ofrece
mientras la obra no tenga ninguna compra previa, tampoco capturada a mano; con la primera, la
página dice por qué ya no sale y que vuelve al quitarlas todas. Después se corrigen, capturan o
quitan en pantalla con las mismas reglas (`previas.guardar`, `previas.quitar`);
corregirlas y quitarlas queda en el historial de cambios con lo que decían antes. Los
proveedores y las unidades de compra nuevas se dan de alta al cargar, juntos
(`proveedores.obtener_o_dar_de_alta_varios`, `unidades.definir_varias`): con la obra tomada, a
la base se le pide lo mismo traiga el archivo los que traiga. No crean pedidos ni pagos.
El archivo se lee antes de bloquear la obra y trae a lo más 5000 compras (hasta la fila 5001), 30 MB
descomprimido, un millón de etiquetas y 600 mil atributos, y cada celda de texto, hasta los 32,767
caracteres que caben en una de Excel, y entre todas las de la hoja, 30 millones. Todas sus partes
se descomprimen una vez para contar etiquetas y atributos, sin guardarlas; después solo se leen la
hoja «Compras previas» y las partes que dicen cómo leerla (tipos de contenido, libro, relaciones,
estilos y textos compartidos), cada una una vez y sin guardar nada por etiqueta ni el texto que no
cabe en una celda (`archivos.xlsx`); las que no son la hoja ni los textos
compartidos traen entre todas a lo más 50 mil etiquetas y mil formatos de número propios, y cada
parte, 5000 nombres distintos de etiqueta y de atributo, con la dirección de cada espacio de
nombres de hasta 255 letras y cada etiqueta de hasta 1 MB. Sus partes vienen sin comprimir o con
deflate, como las guarda Excel (`archivos.zips`). Un libro dañado se rechaza con su mensaje, y el
guardado como «Libro Open XML estricto», con el de guardarlo como «Libro de Excel (.xlsx)»;
lo que un error cita de una celda se recorta a 100 caracteres. El nombre de una unidad, comparado
como en el catálogo (sin espacios ni puntos), lleva a lo más 40 letras, y el nuevo, también como
se escribió; lo escrito se compara hasta 200 caracteres, y de puros puntos falta la unidad. El
archivo trae a lo más 200 unidades que no están en el catálogo de unidades (con más, el rechazo
manda a agregarlas antes en el catálogo) y el error de una que se parece a otras cita a lo más
cinco. La cantidad por su factor cabe en lo que la compra guarda en unidad de Opus (14 enteros);
si no, se rechaza en su fila (`compras.libro_de_previas`, `compras.previas`).

- Con partida de control descuentan del saldo de esa partida («compras previas» en
  `saldo.DESCUENTOS`). Sin ella quedan a nivel obra: la captura de la requisición muestra el
  **saldo de la obra** del insumo (`saldo.de_la_obra`: explosión de todo el presupuesto −
  requisitado − compras previas) y avisa cuando se agota.
- `previas.precio_por_insumo(obra)`: su precio promedio por unidad de Opus, para el inventario
  inicial y el costo real. `previas.por_obra_y_clave(obras)`: cuánto compró cada obra de cada
  clave y por cuánto, para repartirlo entre varias.

### Bolsa de la obra

`compras.bolsa`: una bolsa por obra, sin partida ni lote. **Total** = importe explotado de los
insumos en `(%)mo` de la raíz de cada presupuesto vigente, redondeado al centavo una sola vez con
la mitad hacia arriba (cambia solo al publicar; `bolsa.total_de` lo saca de una explosión ya
leída, sin leer lo comprometido);
**comprometido** = suma de las fuentes de `bolsa.COMPROMETIDO` (`compras.comprometido` registra
lo pedido);
**disponible** = total − comprometido, al centavo: la bolsa está rebasada si es negativo. Rebasarla
no bloquea: `bolsa.avisar_si_rebasa` avisa a quienes emiten o autorizan pedidos.

El residente pide **artículos de la bolsa** en texto libre con unidad y cantidad (folio `B-n` por
obra, en **Inicio → Bolsa de la obra**) sin ver ningún monto; siguen los estados de un renglón de
requisición (por pedir, pedido, cancelado, rechazado). Los montos solo llegan a la plantilla de
quien puede `VER_BOLSA` (compras y dirección por defecto); por eso la explosión de insumos tampoco
muestra el importe de lo que va en porcentaje, ni lo suma al total, a quien no puede. Ese mismo
permiso abre el **reporte de la bolsa** (**Reportes → Reporte de la bolsa**, y su liga en la bolsa).

### Proveedores, cotizaciones y comparativo

Compras da de alta los **proveedores** (`compras.proveedores`; nombre único sin distinguir
mayúsculas, correo opcional y RFC opcional: sin él es que no factura, y dos no lo comparten) en
**Inicio → Proveedores**: son los mismos en todas las obras. También los da de alta y los edita el
administrador, con la facultad «Subir facturas». Cada edición que cambia algo queda en el historial
de cambios, con lo que decía antes.
El administrador **valida** a cada proveedor una sola vez, para todas las empresas, desde su ficha
o al pie de la bandeja de facturas («Proveedores por validar»: los que tienen RFC y algún pedido
emitido y aún no están validados); sin validación, sus comprobantes no llegan a la app (ADR 0033).
Darlo de alta o capturarle el RFC no lo valida, y validarlo queda en el historial de cambios. Su
ficha dice a todo el que la abre si está validado, por quién y cuándo.
Mientras el proveedor no esté validado, su RFC lo captura, lo cambia y lo quita quien edita
proveedores; el de uno validado solo lo cambia o lo quita el administrador, porque cambiarlo saca
de la app sus comprobantes de todas las empresas. A quien edita pedidos, en la ficha de uno
validado el RFC le sale deshabilitado con la razón, y sigue editando su nombre y su correo.
Sin validación, lo del proveedor sale de la app: si el administrador **le quita la validación**
desde su ficha, o le cambia o le quita el RFC a uno validado (que así la pierde), sus comprobantes
(facturas, egresos y complementos de pago, de todas las empresas) salen de la base y sus XML del
bucket. Antes, la ficha pide confirmar y dice cuántos saldrán. Vuelven al validarlo de nuevo: los que están en el equipo del script suben solos
en la corrida siguiente, y lo que se subió a mano y no esté ahí hay que subirlo de nuevo. Quitarla
y perderla quedan en el historial de cambios, con cuántos comprobantes salieron. Mientras tenga
facturas ligadas a sus pedidos, no se le quita la validación ni su RFC se cambia o se quita: se
desligan antes o, para el RFC, se da de alta otro proveedor. Tampoco mientras algún pago nombre una
de sus facturas, aunque ya no esté ligada (spec #172). En **Inicio → Cotizaciones** de la obra ve lo que está por pedir (renglones de requisiciones enviadas y artículos
de la bolsa) y captura cada **cotización** en una sola pantalla: proveedor, fecha (hoy o antes),
condiciones y un precio sin IVA por cada cosa que cotizó, en la unidad de Opus o en una unidad de
compra (los artículos de la bolsa, en su unidad). Cada renglón guarda unidad y factor.

`compras.comparativo` confronta, por insumo o artículo, el último precio de cada proveedor en la
unidad más usada en lo por pedir (contadas juntas las del mismo nombre; de un nombre con varios
factores, con el de hoy de su unidad de compra), contra el **costo de Opus convertido** a esa
unidad (solo referencia; los artículos de la bolsa no tienen). Compras elige el proveedor; con una sola
cotización ya queda elegido. «Listo para pedir a …», en la lista de Cotizaciones y en el
comparativo, lleva a quien edita pedidos al pedido nuevo de ese proveedor; si la cotización elegida
ya venció, la lista lo dice en su lugar («Elegido: … · venció el …»), y el pedido nuevo, en el
insumo: se pide igual. Precios y costo de Opus solo llegan a la plantilla de quien puede
`VER_COSTOS`. Quien ve costos ve las ofertas de la más barata a la más cara; a quien no, la pantalla
(`compras.views_cotizaciones._vista`) se las ordena por nombre del proveedor, sin distinguir
mayúsculas ni acentos, porque el orden también diría cuál cotizó más barato (ADR 0002).

### Empresas y pedidos

El administrador da de alta las **empresas** del grupo en **Inicio → Empresas**
(`compras.empresas`; razón social, clave corta para los folios, RFC y domicilio para el PDF). El
RFC es obligatorio y único: es el que la reconoce como receptora de una factura. Mientras tenga
comprobantes, su RFC no se cambia: el comprobante no guarda el RFC receptor con que llegó y su
estatus se consulta al SAT con el de la empresa; para un RFC nuevo se da de alta otra empresa. Los
dos RFC se guardan en mayúsculas y sin espacios, con la forma del SAT (`compras.rfc`).
Cada empresa lleva sus propios folios: «CA-1», «CA-2»… y «EN-1» no chocan.

En la pantalla de cada empresa ya dada de alta, el administrador captura además, todo opcional y
cada cambio en el historial (spec #653):

- su **logo**, PNG o JPEG de hasta 2 MB subido directo al bucket con `static/js/adjunto.js`. Al
  guardarlo el servidor abre la imagen, rechaza lo que no sea un PNG o un JPEG legible de hasta 25
  megapíxeles (el mensaje dice cuánto mide la que pasa; una foto JPEG más grande sí se guarda,
  porque se decodifica ya reducida) y guarda una copia reducida a su caja del PDF a 300 dpi
  (`compras/imagenes.py`); cambiarlo no
  sobrescribe nada en el bucket;
- su **uso habitual del CFDI**, una de las once claves de `compras.models.UsoDelCfdi` (también en
  el alta), que el formulario del pedido y el de la solicitud de cotización proponen; al elegir
  otra empresa, `static/js/uso-del-cfdi.js` pasa al habitual de esa.

La **firma de autorización** no es de la empresa sino de la obra (spec #28): a lo más una por
obra, con la imagen, el cargo de quien firma (obligatorio) y su nombre (opcional). Solo el
administrador la sube, la cambia o la quita, en **Administración → Firmas de autorización**
(`compras.firmas_de_autorizacion`, permiso «Dar de alta y editar obras»), que lista todas las
obras con su firma o «Sin firma»; cada cambio queda en el historial. La imagen se sube y se
reduce como el logo, a la caja de la firma.

En **Inicio → Pedidos** de la obra, compras ve lo listo para pedir por proveedor (lo que ya tiene
proveedor en el comparativo) y arma el **pedido** (`compras.pedidos`): empresa (propone la última
usada con ese proveedor), condiciones y, **por insumo del pedido** (los renglones que comparten
insumo, unidad, precio e IVA; cada artículo de la bolsa va aparte: `compras.insumo_del_pedido`,
ADR 0027), su IVA (16, 8 o 0 %), si se quita del pedido y cuánto se pide en cada partida de
control en un lote (por omisión, todo lo que falta, en la unidad de la cotización; la misma
partida en un lote en dos requisiciones es un solo campo, y lo escrito se reparte entre ellas,
primero la más antigua), o su total, que se reparte en orden (`compras.reparto`: la requisición
más antigua primero y, en ella, el orden del árbol). El total puede pasar de lo por pedir si
completa todos los renglones del insumo que van en el pedido: lo de más es el **excedente del
pedido** (spec #78), que pide un motivo por insumo y se divide entre esos renglones en proporción a
lo por pedir de cada uno, con el residuo de decimales al último; los campos de cada partida siguen
topados en lo suyo. El excedente no cambia lo requisitado ni el saldo por requisitar, no vuelve a
quedar por pedir y sale en el detalle del pedido con su motivo, no en el PDF. El precio sin IVA, la
unidad y el factor se copian de la cotización. El pedido nuevo dice con qué crédito quedaría y, si
queda de contado por un insumo aunque otra de sus cotizaciones dé crédito, por cuál; el creado,
«Crédito a 15 días» o «De contado». En la base sigue un renglón de pedido por renglón de
requisición; la pantalla del pedido y su PDF lo leen por insumo (el PDF, un renglón por insumo con
los folios de sus requisiciones). Como la requisición, el pedido nuevo y el creado llevan en cada
insumo los folios de sus requisiciones y dos tablas: la de lotes y la de partidas, agrupada por
lote, sin separar por requisición (spec #745).

- Lo pedido se lleva **por cantidades**: cada renglón de requisición y cada artículo de la bolsa
  guarda su `cantidad_pedida`; se puede pedir en parte y lo que falta sigue por pedir. Un renglón
  pedido en parte ya no se cancela ni se rechaza. Lo pedido de los renglones de requisición y de
  los artículos de la bolsa lo aparta `compras.comprometido` al crear el pedido. Cada campo del
  pedido nuevo se nombra por su lugar, el insumo en su lote y su partida (spec #765): lo escrito
  con la pantalla abierta cae en su lugar aunque otro pedido haya tomado o devuelto alguno de sus
  renglones, y se juzga en su campo contra lo por pedir de hoy. Si otro pedido se llevó todo lo de
  un lugar escrito, el pedido no se crea y el aviso nombra el insumo, la partida y el lote.
- Un envío lleva a lo más 10 000 campos (`DATA_UPLOAD_MAX_NUMBER_FIELDS` en `config/settings.py`,
  para toda petición): caben el pedido nuevo con todo lo por pedir y «Agregar por insumo» con «Lo
  que falta, en todos sus lotes». Si lo que manda la pantalla pasa del tope, lo avisa antes de
  enviar, contando lo que viaja (`compras.campos_por_envio`): el pedido nuevo, con y sin
  JavaScript, que se ponga en 0 el «Total» de algún insumo; «Agregar por insumo», solo sin
  JavaScript (con él solo viajan las celdas llenas), que se marquen menos lotes.
- Al crearlo, el pedido se mide contra el umbral de la obra (`compras.umbral`, ADR 0036): cuenta
  su **valor para el umbral** (lo mayor entre lo pedido con IVA de 16 % por renglón, sin restar el
  ajuste de IVA, y su total) más el de los demás pedidos de la obra al mismo proveedor, de
  cualquier empresa, por autorizar, emitidos (también los ya autorizados) o cerrados, creados hoy o
  en los 6 días anteriores en la hora de la app, por lo que sigue pedido de cada uno. Si rebasa, el
  pedido queda **por autorizar**, sin folio, y avisa a quienes pueden autorizar que rebasa el
  umbral (y si es junto con otros pedidos recientes a ese proveedor), sin montos ni el motivo;
  igual al umbral se emite. Para medirlo, crear toma la obra al final (enmienda del ADR 0010): dos
  pedidos a la vez en la obra se forman en fila y el segundo suma al primero. La medida queda fija
  en el pedido (lo suyo, lo de los recientes y cuáles fueron): no se reevalúa. Quien lo crea
  escribe por qué (spec #2): sin motivo no se crea, y bajo el umbral no se guarda. A quien ve
  costos el formulario se lo pide antes de enviar: junto al motivo sale el aviso de que rebasa el
  umbral, que `static/js/total-del-pedido.js` sigue en vivo con las dos sumas (la real y la del
  umbral) más lo de los pedidos recientes, y que vuelve obligatorio el motivo; dice con qué cuenta
  si no es el total y cuánto viene de otros pedidos. Quien no ve costos lo sabe al enviar. Dirección lo autoriza (se emite con el siguiente folio de la empresa y
  queda en el historial de cambios) o lo rechaza con motivo, viendo las demás cotizaciones de cada
  insumo («Opus vigente»: contra el costo de hoy). En su sección de autorización
  (`compras.autorizacion_del_pedido`) lee el motivo, cuánto rebasa el umbral con lo que contó el
  pedido y lo de los pedidos sumados (con su folio y su estado de hoy; sin ver costos, sin cifras)
  y, si el pedido contó otra cifra que su total, cuál y por qué, y, solo como
  información, las señales: el precio sobre el costo de Opus congelado en el pedido, con el
  porcentaje y la diferencia por unidad, la cotización vencida (con la vigencia que tenía al crear
  el pedido o, si no guardó ninguna, la que diga hoy; toda corrección de una cotización, la use o
  no un pedido, queda en el historial) y el excedente del pedido de cada insumo, con su cantidad y su motivo; sin ver costos, el motivo y las señales sin montos (la
  cantidad del excedente no es un monto: sale igual). El excedente no manda a autorizar: el valor
  para el umbral, con él, se compara con el umbral. El motivo se conserva al autorizar, rechazar o cancelar, junto
  al del rechazo, la cancelación o el cierre (`Pedido.rotulo_del_motivo`). Nadie autoriza lo que
  creó, salvo dirección.
- Cada renglón de un insumo guarda al crear el pedido el **costo de Opus** de su insumo en la
  versión vigente del presupuesto de su partida (`presupuesto.costos_de_opus`, que lo lee del
  archivo con que se publicó; los pedidos de antes lo tomaron con la misma regla en la migración
  `compras.0025`). Con él, el pedido dice a quien ve costos su **ahorro de compra**: ese costo
  menos el precio, por lo que sigue pedido en unidad de Opus y sin IVA; negativo es sobrecosto y
  los artículos de la bolsa no cuentan. Publicar otra versión no lo cambia.
- Quien ve costos escribe además el **ajuste de IVA** de todo el pedido (spec #681), en pesos y con
  su signo, junto al total con IVA de la barra de envío, que lo suma en vivo; vacío vale cero. Se
  suma al IVA que dan los renglones para que el del pedido sea el que cobra el proveedor; se
  rechaza si deja ese IVA bajo cero o si el pedido no lleva IVA, y queda fijo al crearlo. El total
  con el ajuste es el del pedido: el que se paga y el que se compara con la factura. Contra el
  umbral no resta: ahí el IVA cuenta a 16 % y sin el ajuste (el valor para el umbral). Cuando algo vuelve a quedar por pedir, el ajuste baja en proporción al
  IVA calculado de lo que sigue pedido (`Pedido.ajuste_de_iva_para`). El PDF dice el IVA ya
  ajustado, sin renglón aparte, y la pantalla del pedido lo dice junto al IVA a quien ve costos.
- Cancelar (con motivo, mientras no tenga recepciones) o rechazar regresa lo pedido a por pedir,
  sin el excedente del pedido;
  un pedido emitido conserva su folio. Cancelarlo, además, regresa sus facturas ligadas a por
  ligar, aunque tenga un anticipo pagado, y el mensaje las nombra.
- Lo pedido contra la bolsa la compromete por su subtotal **sin IVA**; si la rebasa, avisa.
- El pedido guarda el **uso del CFDI** que compras eligió al crearlo (o ninguno) y ya no cambia;
  al emitirse (al darle folio) toma la **firma de autorización** que su obra tiene en ese
  momento, sea cual sea su empresa, y la conserva; toma la empresa para el folio y después la
  fila de la firma de la obra, sin bloquear la obra (ADR 0010).
- El **PDF** (ReportLab, sin bibliotecas del sistema; `compras/pdf.py`) se arma en cada descarga
  del pedido emitido, solo para quien puede ver costos: el logo actual de la empresa (sin él, su
  razón social) y, debajo, una franja gris con «Entregar en» (la obra y el domicilio de su ficha),
  «Contacto en obra» (el residente de la ficha) y «Compras» (quien creó el pedido), con los
  teléfonos que el administrador captura en **Usuarios**, siempre los actuales; luego «Facturar a»
  con el uso del CFDI junto al proveedor, la tabla y, al pie, las condiciones y la firma
  «Autorizó» a la izquierda de los totales (con la firma del pedido o quien lo autorizó en la app;
  el cancelado sale sin la imagen), y sin «Autorizó» no hay firma. En varias hojas, cada una dice
  «Página n de N», de la segunda en adelante arriba se lee de qué pedido es, y los totales y la
  firma nunca pasan sin al menos un insumo. La solicitud de cotización lleva el mismo encabezado,
  sin franja ni firma. Si el almacenamiento no responde o una imagen no se puede leer, no hay PDF:
  la descarga lo dice para reintentar. `pedidos.correo(pedido)` arma el correo al proveedor con el
  PDF, sin mandarlo: falta configurar el servidor de correo.

### Pagos de pedidos

Contabilidad (o quien tenga «Registrar pagos» en la obra) registra los **pagos** a un proveedor
en **Registrar pago**, de General › Pagos (`pagos:registrar_pago`, spec #172): una transferencia
con sus renglones, cada uno una factura ligada o lo por facturar de un pedido. La página de pagos
de un pedido (`compras:pagos_del_pedido`, ligada desde el pedido) es de consulta: lista lo pagado
del pedido, sus pagos sin factura y los renglones que nombran a sus facturas, con la factura de
cada uno (los de antes de la spec, sin factura y con el folio que se les capturó), y a quien
registra pagos en la obra le da el enlace a «Registrar pago» con los documentos del pedido que se
pueden pagar ya marcados (`compras.pagos.para_registrar`, con la fuente que `pagos` registra en
`compras.pagos.REGISTRAR_PAGO_EN`). Cada renglón de **Pagos** lleva a «Registrar pago» con su
documento marcado. Las dos pantallas avisan de los pagos que nombran una factura que se desligó de
uno de sus pedidos y sigue sin ninguno (`compras.pagos.sin_pedido`): no cuentan en ninguna obra, y
lo que pagaron vuelve a salir por pagar; el monto, solo a quien ve costos. Se paga en parcialidades
y antes de recibir. Un pago cumple dos topes: el de cada renglón (el saldo de su factura menos lo
que de ella espera autorización, o lo que le queda por facturar a su pedido) y el de cada pedido (su
saldo menos lo que espera). Sin validación de CFDI.

- El **saldo por pagar** no se guarda: es lo por pagar del pedido (`compras.por_pagar`): lo que
  cobran sus facturas más lo por facturar, menos lo pagado. Si ya se había pagado más, el saldo
  queda **a favor**. De lo por facturar, cada factura resta lo que consume del pedido: su importe
  con IVA o, si es más, su total más lo retenido.
- **Lo facturado de más** (`compras.facturado_de_mas`): si lo facturado del pedido rebasa el umbral
  de hoy de su obra y lo que sigue pedido, lo que sus facturas cobran por encima de lo pedido
  espera a quien autoriza pedidos en la obra, sin ser quien creó el pedido ni quien ligó sus
  facturas (dirección sí). Lo que pasa de lo pedido no se paga; el saldo se sigue viendo completo, y
  la página de pagos dice, bajo él, cuánto se puede pagar ya y cuánto espera autorización. Lo que se
  puede pagar ya son los dos topes de un pago (el de cada factura y el del pedido) y lo que se
  propone: en «Registrar pago», la factura de la que hoy no se puede pagar nada sale sin casilla ni
  monto y dice por qué, y en **Pagos** la nota va solo en las detenidas. El pedido lleva la sección
  «Facturado de más por autorizar» con las facturas que esperan y, bajo cada una, en qué difiere de
  lo pedido según la comparación por línea (los montos y los precios, solo a quien ve costos), y el
  botón «Autorizar lo facturado de más» a quien puede; sale también en sus pendientes, y al
  ligar lo que deja algo en espera les llega un aviso sin montos. Al autorizar, cada factura guarda
  su parte de más de ese momento y qué facturas contaban: lo que llegue después vuelve a esperar, y
  si una de esas facturas se desliga, se cancela, se sustituye o el SAT no la encuentra, todo lo que
  quede de más vuelve a esperar. No hay rechazo: la salida es desligar la factura.
- Los pagos de un pedido los ven quienes tienen «Ver pagos» o «Registrar pagos» en la obra; los
  montos, solo quien puede ver costos. Su miga vuelve a **Pagos** con la obra elegida, solo a quien
  abre Pagos ahí: `compras` no conoce esa app, así que la vista le pide la liga a
  `compras.pagos.LIGA_A_PAGOS`, donde `pagos` la registra al arrancar.
- **Pagos salió de Compras** (spec #35): lo por pagar de todas las obras está en **Pagos**, de
  General. De serie lo ven contabilidad, que registra, y dirección; compras, control de obra y
  residente ya no tienen «Ver pagos» (migración `cuentas/0019`). Compras conserva el **cuadre de
  los pedidos** de la obra (abajo).

### Facturas de los proveedores

El administrador sube los XML de las facturas, egresos y complementos de pago de todas las
empresas a la vez en **Subir facturas** (`compras:subir_facturas`, desde la bandeja de facturas;
la facultad «Subir facturas» es suya y no se reparte entre roles), sueltos o en un ZIP tal cual.
`compras.facturas.subir` lee cada XML con `cfdi.lector` y dice qué pasó con cada archivo; los de
un ZIP llevan antes su nombre (`octubre.zip/A1532.xml`).

Justo después de leerlo, antes de tocar la base o el bucket, verifica su **sello**
(`cfdi.sello`, con `satcfdi`, sin red;
[ADR 0037](docs/adr/0037-un-comprobante-solo-entra-si-su-sello-coincide-con-su-contenido.md)):
el certificado del XML es del RFC del emisor, tiene el NoCertificado del XML, estaba vigente en la
fecha del comprobante y lo emitió una autoridad del SAT, y el sello coincide con la cadena original
del comprobante y con el SelloCFD del timbre. Así, un XML al que se le cambió algo después de
timbrarse (el tipo, la moneda, un importe, un concepto, un CFDI relacionado) no entra; uno
alterado con el UUID de uno guardado sale rechazado, no repetido. No se verifican el UUID del
timbre ni el SelloSAT: un UUID cambiado pasa el sello, pero el SAT no lo encuentra al consultarlo.
En pruebas, el doble `cfdi.memoria.SelloEnMemoria` (fixture `sello_en_memoria`, en todas) acepta
los XML inventados; las del sello de verdad piden `sello_de_verdad`, que firma con una autoridad y
un certificado de prueba (`cfdi/tests/firmados.py`).

`uv run python -m cfdi <carpeta>` dice, de cada XML de la carpeta, «pasa» o por qué no entraría,
sin copiar ni subir nada: sirve para probar la verificación con facturas reales sin que salgan del
equipo. `manage.py verificar_sellos` lista, de solo lectura, los comprobantes ya guardados cuyo
sello no pasa (UUID, folio, emisor, situación, pedido y motivo) y aparte los que no tienen su XML
en el bucket; lo listado se resuelve sacándolo de la app o desligándolo, salvo las facturas que
algún pago nombra, que van marcadas y no salen de la app. Se corre una vez en Render tras desplegar
la verificación.

A la app solo llega un comprobante si su emisor es un **proveedor validado al que la empresa que
lo recibe le emitió algún pedido**, aunque después se cerrara o se cancelara; no cuentan los pedidos
por autorizar ni los rechazados (ADR 0033, `proveedores.permite`). La subida lo pregunta con el
RFC del receptor y el del emisor, en mayúsculas y sin espacios, antes de guardar el XML en el bucket
y sus filas, y es la misma para lo que sube el administrador y lo que sube el script: lo que no la
cumple no se guarda. Cada archivo sale con uno de cuatro resultados:

- **Nueva**: se guarda con todo lo que trae (`Comprobante`, sus conceptos con sus traslados y
  retenciones, sus CFDI relacionados y los documentos que paga) y su XML original en el bucket,
  en la empresa de su RFC receptor. Una factura queda **por ligar**.
- **Repetida**: el mismo UUID ya estaba; no se vuelve a guardar. Como la subida que la guardó
  pudo cortarse antes de terminar, si nunca se consultó en el SAT se consulta, y si es una
  factura por ligar que sustituye a una ligada, se evalúa para ligarse sola como una nueva.
- **Rechazada**, con su motivo, sin guardar nada ni tirar el resto de la subida: no es un CFDI
  4.0 (el motivo del lector), sus importes no suman su total (con los impuestos locales, a un
  centavo; también en un complemento de pago, que va en ceros) o uno es negativo (los dos
  totales de los impuestos locales sí pueden serlo, y cuentan con su signo), su fecha de emisión
  o de timbrado no va de 2022 a 2099, no es una
  factura, un egreso ni un complemento de pago (un traslado, una nómina), el receptor no es una
  empresa del grupo, su sello no coincide con su contenido (el motivo dice cuál de las
  comprobaciones falló), su emisor no cumple la regla («Su emisor
  no es un proveedor validado al que esa empresa le emitió algún pedido.»; se pregunta antes que
  lo que no cabe) o un dato no cabe en su campo (se revisa antes de guardar el XML en el bucket).
  Si los importes no suman y el comprobante trae un complemento que la app no lee, el motivo lo
  dice: puede llevar un cargo que entra al total.
  De un ZIP se rechazan sin abrirse lo
  que no es `.xml` y un ZIP de adentro; un ZIP dañado, con algún archivo que no viene sin
  comprimir ni con deflate, que trae más de 1000 archivos o que
  descomprimido pesaría más de 40 MB, se rechaza entero. Si el bucket falla al guardar el XML,
  también se rechaza, con el motivo.
- **Por reintentar**, solo en lo que sube el script, por una de tres causas: el receptor no es una
  empresa del grupo (el script baja lo que recibe cada empresa de su configuración, así que casi
  siempre es un alta que falta, o un RFC tecleado distinto), su emisor no cumple la regla, o la
  firmó una autoridad del SAT que esta versión de la app no conoce. No se guarda nada ni se toca
  el bucket. El script no envía lo de una empresa sin alta y deja en resguardo lo que no cumple la
  regla: le llega solo si la lista cambió entre su pregunta y el envío, y entonces lo deja en
  resguardo. La de la autoridad que la app no conoce la reenvía cada noche y la cuenta por subir y
  como falla, para que el cuadro avise a la tercera noche: entra cuando la app se actualice con la
  autoridad nueva (`satcfdi` la trae). El script la reconoce por el código que la entrada contesta
  junto al motivo (`autoridad_desconocida`), no por el texto del motivo. A mano, la misma factura sale rechazada con el mismo
  motivo.

Una subida lleva a lo más 20 comprobantes, sumando los de cada ZIP: con uno más se rechaza entera
con un mensaje, sin guardar nada. Para que ese mensaje salga también con más de 100 archivos
sueltos, Django acepta hasta 500 por envío (`DATA_UPLOAD_MAX_NUMBER_FILES` en
`config/settings.py`). De cada XML se leen a lo más 2 MB y un byte: uno más pesado se rechaza sin
leerse completo.

Cada subida es un renglón del historial de cambios con cuántos archivos tuvo cada resultado (las
del script, también cuántos quedaron por reintentar). El
proveedor de un comprobante no se guarda: es el que tiene el RFC del emisor.

**Sacar de la app.** El administrador saca un comprobante que no debió entrar desde
`compras:sacar_comprobante` (`/compras/facturas/<pk>/sacar/`), a la que llega por «Sacar de la
app» en el detalle de una factura de la bandeja y en cada renglón de la pestaña de egresos y
complementos de pago. La pantalla muestra sus datos y pide el motivo (obligatorio, a lo más 300
caracteres). Sale una factura por ligar o «no es de pedido»; la ligada se rechaza hasta
desligarla en «Pedidos por facturar», y la que algún pago nombra no sale, ligada o no: a esas dos
la bandeja no les ofrece «Sacar de la app». Una factura sin ligar, un egreso o un complemento de
pago sale si sacarlo no cambia lo facturado ni lo pagado de ningún pedido:
`compras.sacar_comprobantes` lo borra dentro de un savepoint, compara lo facturado y lo pagado de
los pedidos de las facturas ligadas que relacionan él y su cadena de sustituciones (de una factura,
los egresos que la relacionan) y de los de las facturas a las que ella sustituye, y si algo cambió
lo deshace y lo rechaza. Por eso no sale la sustituta de una desligada con pagos: sin ella, esa
volvería a contar y se llevaría sus pagos de su último pedido, que volvería a deber lo ya pagado.
Sale con su XML del bucket; queda su UUID con quién, cuándo y el motivo (`ComprobanteSacado`), y un
renglón del historial con su folio, su emisor y el motivo. Si el script lo reenvía, se rechaza («Lo
sacó el administrador el 18/12/2026: …») y el script lo da por entregado; subido a mano, entra como
nuevo y el historial lo dice. Su segundo envío dice «Ese comprobante ya salió de la app.» (ADR 0032).

**Estatus en el SAT.** Ya guardados, la subida pregunta al SAT si cada comprobante nuevo (y cada
repetido que nunca se consultó) sigue vigente: el servicio público de consulta de CFDI, sin
credenciales, con la expresión del QR (`cfdi.estatus`; el cliente SOAP en `cfdi/soap.py`). Guarda
los cinco textos de la respuesta tal como llegan y cuándo llegaron. Espera a lo más 5 s por consulta y 25 s por subida
(`facturas.SEGUNDOS_POR_CONSULTA` y `SEGUNDOS_PARA_CONSULTAR`): lo
que no alcanza, o si el SAT no responde, queda «sin consultar» y cuenta como vigente, para que una
caída del SAT no frene los pagos. Cada envío del script con archivos, en la misma consulta, vuelve a
preguntar por lo guardado que sigue sin consultar (el primero que se subió, primero) y por lo que
el SAT no encontró (el que se consultó hace más, primero), hasta completar los 20 de una subida: de
los lugares que deja lo que sube, hasta 5 son para lo no encontrado, y los que no use van a lo sin
consultar (y al revés, si lo sin consultar no los llena); la subida a mano, la pregunta del script y «Revisar la instalación» no lo hacen. «Revisar
estatus» lo pregunta al momento desde el detalle de la bandeja (quien la abre) y desde el cuadre
del pedido y de sus pagos (quien lo ve), para los comprobantes de los que dependen sus cifras
(`cuadre.de_los_que_depende`): sus facturas y egresos, las facturas que se le desligaron con pagos y
las que sustituyen a unas o a otras, ligadas o no; por eso el botón sale también en un pedido sin
ninguna ligada, si una desligada tiene pagos. A lo más dos consultas esperan
al SAT a la vez (`cfdi.estatus.LUGARES`, ADR 0035): la siguiente dice «El SAT está ocupado,
intenta en un momento.» sin cambiar nada, y la subida guarda lo suyo sin consultar y, a mano, lo
avisa. Una factura cancelada, o que el SAT no encuentra («No Encontrado», con el código que traiga),
sigue a la vista, en gris, pero no cuenta en el cuadre ni se liga hasta que el SAT la reconozca; un
egreso así deja de restar, y una factura así no sustituye a otra ni se liga sola. Una ligada que
pasa a «No Encontrado» no se desliga sola. Cualquier otro estado («Expirado») se muestra tal cual y
cuenta. Si el SAT lista al emisor en el 69-B, el
detalle de la factura lo dice. No hay cron que revise cancelaciones. En pruebas, el doble
`cfdi.memoria.SatEnMemoria` (fixture `sat_en_memoria`, en todas) contesta en lugar del SAT. Sin
confirmar con un CFDI real: el formato del total en la expresión y los textos exactos de la
respuesta.

El script de facturas del SAT sube igual, sin sesión, por la entrada del script
(`compras:entrada_del_script`), con el token que el administrador genera en **Subir facturas**:
ver «Script de facturas del SAT». La pantalla dice cuándo se generó y se usó, y si ya no sirve
porque quien lo generó ya no sube facturas. Si el bucket falla durante un envío del script, la
entrada no rechaza los XML: contesta 503 sin guardar ninguno, y el script los reenvía la noche
siguiente, como todo lo que no le llega con 200. Un envío sin archivos es la pregunta con que el
script empieza cada subida: contesta 400 con los RFC de las empresas de la app, los pares (RFC de
la empresa, RFC del proveedor) de cada proveedor validado con RFC al que esa empresa le emitió
algún pedido y los UUID de los comprobantes que guarda; ni facturas, ni nombres, ni importes, y no
guarda nada más que el uso del token. Con los pares, el script sube solo lo que cumple la regla;
con los UUID, vuelve a evaluar lo que dio por entregado y la app ya no guarda (salvo lo que
contestó «rechazada»), y lo sube si su emisor ya cumple; con las empresas, «revisar la
instalación» nombra la de la configuración que falta dar de alta en Administración › Empresas, y
el script no envía lo suyo, que cuenta por reintentar y como falla de esa noche en el estado para
el aviso. Si la pregunta no tiene respuesta o la app rechaza el token, el script no envía nada esa
noche.

**Bandeja de facturas.** «Facturas», en el menú general, con la cuenta de las por ligar que ve
quien mira, de todas las empresas (sin las canceladas en el SAT ni las sustituidas por otra, que
siguen en la lista, marcadas). La abre quien edita pedidos y ve costos en alguna obra, o el
administrador (`acceso.FACTURAS`); es de la empresa, no de una obra, y muestra los importes a
quien la abre (ADR 0002). Por empresa, con su cuenta, y en cinco pestañas: pedidos por facturar,
por ligar, ligadas, no son de pedido, y egresos y complementos de pago. La primera, la que abre sin
pestaña pedida (la liga del menú y el selector de empresas llevan ahí), es de pedidos y no de
comprobantes (`bandeja.pedidos_por_facturar`): los emitidos o cerrados de la empresa, de las obras
donde quien mira liga (de todas, el administrador), con más de $1 por facturar y alguna factura
candidata, por el número del folio; cada uno con su obra y su falta por facturar (solo a quien ve
costos en su obra). Una línea arriba de la lista dice que solo trae esos y que los demás están en el
cuadre de los pedidos de cada obra. Cada renglón elige el pedido, que sale a la derecha: ahí se liga
(ver «Ligar facturas a un pedido»). Uno elegido que no está en la lista sale arriba de ella con su
nota: «Ya quedó facturado» si, para quien ve su falta, lo facturado queda igual a lo pedido (a lo
más $1 de diferencia), o «Abierto desde el pedido · no está por facturar». Los regresos a «Por
ligar» la nombran. Cada comprobante lo ve quien liga en alguna obra
donde esa empresa le emitió un pedido a su proveedor (también si después se cerró o se canceló;
no uno por autorizar ni rechazado), y el administrador los ve todos (`bandeja.visibles`; ADR 0002,
enmienda del 2026-12-15). Lo que quien mira no ve no sale ni cuenta en ninguna pestaña, empresa ni
en el menú; sus acciones, y el detalle pedido en la dirección, dan 404, como lo que no existe. De
un egreso o un complemento de pago, la factura relacionada que no ve sale solo con su UUID. Arriba,
«Última corrida del script»: la última vez que el script usó el token vigente, la misma para todos.
Junto a la empresa, el filtro «Proveedor» (`bandeja.proveedores_de`): los proveedores con
comprobantes que quien mira ve en esa empresa, por nombre y con cuántas facturas esperan que alguien
las ligue; «Todos», sin elegir. Con uno elegido, las cinco pestañas, sus cuentas, las de las
empresas y la siguiente que espera son solo de él (la del menú, no); el filtro viaja con las ligas
de la bandeja y con lo que contestan sus acciones, y al cambiar de empresa se queda si ese
proveedor tiene ahí comprobantes que quien mira ve. Uno que no ve en esa empresa vale como «Todos».
«Ligadas» y «No son de pedido» van en páginas de 100 (`bandeja.en_pagina`), por la fecha de la
factura, de la más nueva a la más antigua; al cambiar de página se conservan la empresa, la pestaña y
el proveedor, y la liga a una factura abre la página donde está. Junto al filtro, esas dos llevan la
búsqueda «Folio» (`bandeja.con_folio`): halla en todas las páginas las que traen lo escrito en su
serie y folio juntos y, de la que no trae ninguno de los dos, en su UUID. Se conserva al cambiar de
página, al abrir una factura, al cambiar de proveedor y al volver de «Revisar estatus», se suelta al
cambiar de pestaña o de empresa y no cambia ningún número. Las otras tres pestañas van enteras y sin
búsqueda.
A la izquierda la lista y a la derecha el detalle de la elegida: sus datos, sus conceptos, su
estatus si no es vigente y, si está por ligar, los pedidos que se le proponen.

- **Pedidos a {proveedor}** (`facturas.propuestos`): el detalle no liga; se liga desde la
  pestaña «Pedidos por facturar». La tabla muestra los pedidos emitidos o cerrados de su proveedor
  y su empresa en las obras donde quien mira edita pedidos y ve costos, por el número del folio,
  con su total, lo ya facturado y lo que falta por facturar, sin comparar la factura con ellos. Los
  que ya no tienen nada por facturar (les falta un peso o menos, o ya se rebasaron) van al final,
  plegados, con su número, las mismas cifras y el mismo enlace; el número del título los cuenta, y
  una nota dice cuántos hay en obras que no ve. Cada pedido enlaza a la pestaña con él elegido y
  esa factura marcada, desplegada y resaltada, en su ancla, y con el filtro por proveedor si lo
  hay; seguir el enlace no liga nada. Marcar «no es de pedido» avanza a la siguiente que espera, sin pasar por las canceladas
  ni las sustituidas; «Saltar» pasa a ella sin decidir y, si no queda otra que espere, no aparece.
- **Ligar desde la barra** de «Pedidos por facturar» (ticket #156): las marcadas del pedido elegido
  se ligan de un golpe (todas o ninguna, con la huella de las cifras y protegido contra el doble
  envío, ADR 0032), y se vuelve a la pestaña con el mismo pedido
  elegido, el mensaje en su lado derecho y sin la barra; si se rechaza, la pestaña se pinta otra
  vez con la selección, la barra y el motivo de cada factura; el segundo envío vuelve a ella con el
  aviso. «Revisar estatus» vuelve con la selección y con la barra plegada o desplegada
  (`?barra=desplegada`), como estaba. Las acciones conservan sus direcciones bajo el pedido. Lo que
  la persona tiene en la pestaña lo lee, lo conserva en la dirección y lo pinta un solo module, que
  dice qué suelta cada acción (`compras/estado_de_la_pestana.py`).
- **Tomar … como SKU desde la barra** (ticket #159): a quien liga, el par de una línea sin SKU que
  se emparejó por otra regla ofrece «Tomar <número> como SKU», y cada concepto de «No están en el
  pedido», con la lista de las líneas sin SKU. Su confirmación sale dentro del mismo par, con el
  aviso de hoy (o el de un artículo de la bolsa, que solo se escribe en ese pedido), y la barra
  sigue desplegada (`?tomar=`, `?en=` y `?barra=desplegada`). Confirmado, la pestaña vuelve con
  el pedido, la selección y la barra desplegada, con el mensaje en su lado derecho; la acción, su
  candado, el rechazo «esa línea ya tiene SKU» y el aviso de la pareja de una ligada son los de
  hoy (`compras/tomar_el_sku.py`).
- **No es de pedido** (`facturas.marcar`), sin motivo, quien liga en alguna obra; **Regresar a
  por ligar** una marcada, igual. Cada acción guarda quién y cuándo, y queda en el historial de
  cambios. En «Ligadas», el pedido y su obra solo los ve quien abre los pedidos de esa obra; la
  bandeja ya no desliga: cada ligada enlaza a su pedido elegido en «Pedidos por facturar», donde
  se desliga, a quien lo abre ahí.
- La que sustituye (04) a una ligada **se liga sola** al subirse (ADR 0035) solo si el SAT la
  reporta «Vigente», es del mismo emisor y de la misma empresa que lo que sustituye, está en pesos,
  no vale más que eso (sin lo que restan los egresos que con ella dejarían de restar, y con un peso
  de tolerancia), lo que sustituye y está ligado está todo en un mismo pedido y ninguna otra ligada
  lo sustituye ya, a mano se ligaría, y con ella el pedido no tendría facturado de más esperando
  autorización. Si no, queda por ligar y su detalle
  dice por qué («No se ligó sola: …»); la subida a mano lo dice igual, y el script recibe solo que
  no se ligó sola. La que ya cumple todo y sigue por ligar (pasó a «Vigente» con «Revisar estatus»
  a mano, que no liga) dice «Sustituye a A-1, ligada al pedido COD-7: se liga a mano.»; a quien no
  lee ese pedido, «…, ligada a un pedido de otra obra: …». Mientras siga por ligar, la sustituida
  cuenta; ligada a mano, la sustituye, y la barra lo dice antes («A-1 deja de contar: la sustituye
  S-1»). Si se marca para otro pedido, la barra y el mensaje al ligar dicen de cuál es la sustituida
  y, solo si tiene algo pagado, que se queda ahí («A-1, del COD-7, deja de contar: la sustituye S-1;
  lo pagado de A-1 se queda en el COD-7»). También avisan de la que ya no contaba y tiene pagos en
  otro pedido: la que ya se desligó de él («A-1, por ligar, tiene pagos en el COD-7: la sustituye S-1
  y lo pagado se queda en el COD-7») y la que sigue ligada a él y el SAT canceló o no encuentra
  («A-1, cancelada en el SAT, tiene pagos en el COD-7: …», «A-1, que el SAT no encuentra, …»). A
  quien no lee ese pedido le dicen «un pedido de otra obra». Solo avisan: se liga igual; en el
  celular la barra también los enseña. Lo que dice sustituir una factura de otro emisor o de otra
  empresa no se toma en cuenta.
- Los egresos y complementos de pago dicen su importe (el egreso, con IVA y, si es otro, también
  su total), qué facturas relacionan, si el egreso resta de un pedido y su estatus si no es
  vigente. El pedido solo lo lee quien abre los de su obra y el administrador; los demás, «De un
  pedido de otra obra».

**Ligar facturas a un pedido** (spec #150, ADR 0034) se hace en «Pedidos por facturar», con el
pedido elegido. Se llega también desde el pedido y sus pagos (el atajo «Ligar facturas (N por
ligar)» de su cuadre), desde «Ligadas» y desde la tabla «Pedidos a {proveedor}». La dirección de la
pantalla vieja «Ligar facturas al pedido» (`/pedidos/<pk>/facturas/`, `compras:ligar_facturas`)
lleva a la pestaña con el pedido elegido y la selección que traía; a quien no abre la bandeja
(contabilidad, Dirección) le contesta como ella, y sigue viendo las facturas del pedido en su
cuadre. El pedido elegido lo abre quien abre la bandeja y el pedido en su obra
(`acceso.LIGAR_AL_PEDIDO`); solo quien liga (edita pedidos y ve costos ahí) liga, desliga y toma
un SKU. Muestra el pedido con su falta por facturar y cómo queda contra lo recibido, lo que tiene
el pedido (cada línea con lo que le trajeron sus ligadas, `compras/lo_que_tiene_el_pedido.py`), sus
facturas por ligar (`facturas.candidatas`) en una sola lista
(`facturas.en_el_orden_del_pedido`: primero las que se parecen a alguna línea, luego las que no y
al final las de otra moneda, por antigüedad; a quien ve costos, las dos primeras van antes por los
pesos que emparejan y por lo cerca de cero que dejan la falta por facturar, y a quien no, solo por
antigüedad) y sus ligadas (también las que ya no cuentan),
cada una con **Desligar** y el aviso, con cifras, de cómo quedaría lo pagado y de cuánto de lo
pagado nombra a esa factura (`facturas.al_desligar`): se va con ella y, mientras no esté ligada, no
cuenta en ninguna obra; el de una que ya no cuenta (cancelada, sustituida o que el SAT no encuentra),
o que por ligar ya no contaría porque la que la sustituye sigue por ligar, se queda en el pedido
(ADR 0029). De toda
factura sin liga con pagos, la bandeja dice «Con pagos de…» y dónde cuentan. Al marcar sale la
barra: se suma lo que las marcadas consumen del pedido, como en lo facturado del cuadre
(`compras/lo_marcado.py`), y, desplegada, se comparan juntas línea por línea
(`compras/comparacion_por_linea.py`, en los pares que arma
`compras/tabla_de_la_comparacion.py`; a quien no ve costos, solo por SKU y por cantidad, y lo que
no encuentra pareja dice «sin pareja por SKU ni cantidad», ADR 0034); a una línea sin SKU se le ofrece «Tomar …
como SKU» con el número de identificación de un concepto (`compras/tomar_el_sku.py`). Las
marcadas se ligan de un golpe, todas o ninguna (`facturas.ligar_varias`), con la huella de las
cifras que se leyeron al pintar: si cambiaron, o si alguna ya no se liga, se rechaza y la pestaña
se pinta con las cifras de ahora y el motivo de cada una. El botón de ligar lleva consigo las
marcadas con que se pintó y nunca liga otro conjunto: si al pulsarlo las casillas son otras (sin
JavaScript, o con la barra aún en camino), no se liga ninguna y la pestaña vuelve con la selección
de ese momento. «Revisar estatus de las marcadas» consulta al SAT las marcadas, sus cadenas de
sustituciones y los egresos que empezarían a restar.

**Cuadre** (`compras.cuadre`). En el pedido y en sus pagos, para quien ve costos en la obra: lo
pedido, lo recibido, lo facturado y lo pagado, con IVA, lado a lado; sus facturas y egresos, cada
uno con lo que suma o resta en lo facturado y su estatus en el SAT (las sustituidas y canceladas,
marcadas); las diferencias que pasan de un peso (facturado sobre el pedido, facturado sobre lo
recibido, pagado sobre lo facturado), y «Revisar estatus». Lo facturado suma lo que consume del
pedido cada ligada en pesos que no está cancelada, no encontrada en el SAT ni sustituida por una
ligada de su mismo emisor y su misma empresa (su importe con IVA o, si es más, su total más lo
retenido: con sus impuestos locales, `Comprobante.consume_del_pedido`), menos los egresos que
restan, cada uno con esa misma regla: los que acreditan solo facturas ligadas a ese pedido, y alguna
de ellas sigue contando. Un egreso solo acredita y solo sustituye lo de su mismo emisor y su misma
empresa. Un egreso que sustituye (04) a otro egreso acredita lo que
acreditaba aquel: las facturas que relaciona, sin contar al que sustituye, o, si solo relaciona a
ese, las que acreditaba aquel, y así por la cadena; el sustituido deja de restar aunque el SAT aún
lo reporte vigente y aunque el que lo sustituye no reste (en dólares, por ejemplo), mientras alguno
de los que van después de él en la cadena no esté cancelado: si el SAT los cancela a todos, vuelve a
restar. Contra los pagos va el total de los CFDI, que ya resta lo retenido. Sin
facturas que cuenten dice «sin factura». Lo que no es en pesos se lista, pero no entra a las sumas.
Lo pedido es el total del pedido, con su ajuste de IVA; lo recibido lleva el ajuste en proporción al
IVA calculado de lo recibido neto, sin tope (`Pedido.con_iva_de`): un pedido recibido completo
cuadra contra lo pedido. Quien abre el pedido sin ver costos ve sus facturas sin importes. Solo
informa: no bloquea recibir ni pagar, ni avisa.

**Cuadre de los pedidos** (**Compras → Cuadre de los pedidos**, `compras:cuadre`). Lista cada
pedido emitido de la obra (también los cancelados con pagos) con su proveedor y, bajo él, su empresa,
su importe con IVA y lo pagado, las
columnas **Recibido**, **Facturado** y **Diferencias** de su cuadre y su saldo, y se filtra
(`?cuadre=`) por los que tienen alguna diferencia, por tipo de diferencia o por los que están sin
factura; el cuadre de todos sale en un número fijo de consultas (`cuadre.de_varios`). Todo en ella
son montos: la abre quien abre los pedidos o sus pagos y además ve costos
(`compras.acceso.CUADRE`). El folio de cada pedido lleva a sus pagos a quien los abre y, a los
demás, al pedido. Ya no lleva los contratos con contratistas ni el total por pagar de la obra:
están en Pagos.

### Recepciones y existencias

En **Inicio → Recepciones** de la obra, el almacenista (`EDITAR_ALMACEN`) ve los pedidos emitidos
por recibir y registra cada entrega desde el celular: toma la **foto de la remisión** (obligatoria)
con la cámara o la elige de la galería, anota el número de remisión y cuánto llegó de cada insumo
del pedido, en la unidad del pedido (`compras.recepciones`): se acredita en orden a sus renglones
con algo por recibir (`compras.reparto`) y lo de más, al último.

- Se puede recibir **parcial**; recibir **más** de lo pedido, o anotar que llegó algo distinto, se
  permite y avisa a quienes emiten pedidos, con lo pedido y lo que va recibido del insumo. Lo que
  pasa de lo que falta se confirma antes de registrar, en la misma pantalla de Recibir, que dice lo
  escrito en la unidad del pedido y en la de Opus. Cuando llega todo, el pedido queda **cerrado**.
- Mandar otra vez el mismo formulario de Recibir (doble toque, reintento del celular, «Atrás»),
  aunque lleve otra foto u otras cantidades, no registra otra recepción: lleva a la que quedó, con
  un mensaje informativo (el registro común de `cuentas.doble_envio`, ADR 0032). Para registrar
  otra entrega, Recibir se abre de nuevo. La foto de la remisión sirve para una sola recepción.
- Compras **cierra con faltante** desde el pedido: lo que no llegó deja de contar en el importe del
  pedido y vuelve a quedar por pedir, salvo el excedente del pedido, que se consume primero
  (`compras.comprometido`): nunca vuelve más de lo requisitado. Un pedido con recepciones ya no se
  cancela.
- El almacenista o compras registran una **devolución a proveedor** desde la recepción
  (`compras.devoluciones`), con motivo: lo devuelto sale del almacén al costo promedio, vuelve a
  quedar por pedir (como el faltante, sin el excedente del pedido) y deja de contar en el pedido:
  baja su importe y, con él, lo por facturar. Lo que ya está facturado se sigue debiendo hasta que
  llega el egreso del proveedor (su nota de crédito, ADR 0029); si ya estaba pagado, entonces queda
  a favor. Va por insumo: lo
  devuelto se descuenta de sus renglones en orden inverso, empezando por el último acreditado. Se
  devuelve también de un pedido cerrado, que sigue cerrado: lo devuelto se vuelve a pedir en otro
  pedido. Devolver lo que llegó **de más** no cambia el pedido: se cuenta por insumo, así que lo
  malo que el proveedor ya repuso no se vuelve a pedir aunque la reposición se haya acreditado a
  otro lote, y el insumo completo no queda por recibir. Lo recibido de un pedido ya descuenta lo
  devuelto. Lo que llegó **directo al frente** no está en el almacén: no se ofrece ni se acepta
  para devolver.
- La existencia y el costo promedio son de una **clave en un almacén**, no de un insumo de una obra
  (ADR 0038). Cada obra nace con su almacén, con su nombre, y se renombra con ella mientras surta
  solo a ella (`almacen.almacenes`, avisado por la señal del alta y por `obras.parametros.renombrada`:
  `obras` no conoce el almacén). En **Administración › Almacenes**, quien administra obras le cambia
  el nombre, conecta una obra al almacén de otra o la separa: solo la que no tiene historia en su
  almacén (`almacenes.con_historia`), sin un conteo abierto en los que participan, sin un traspaso
  en tránsito que se haya enviado desde ella (`almacenes.con_traspaso_en_camino`), sin un ajuste por
  autorizar en el que deja, de alguien que solo tiene rol en ella, y, para conectarla, con cada clave
  en la misma unidad de Opus. Si trae una clave con otra descripción, no la detiene: la pantalla
  enseña las dos y se conecta al confirmarlo. Todo se revisa con la liga de la obra y los almacenes
  tomados (ADR 0010). El almacén que se queda sin obras se borra. Una obra creada con `bulk_create`,
  que no manda señales, pide el suyo con `almacenes.nace_con`; la que se quede sin él lo recibe al
  mover material por primera vez.
- Lo recibido de una requisición entra a las **existencias** del almacén que surte a la obra en
  unidad de Opus (el libro convierte), al precio sin IVA por unidad de Opus; lo de la bolsa no entra.
  Si el almacén surte a varias obras, entra a la existencia común y mueve el costo promedio común, y
  se devuelve al proveedor solo lo que sigue en la bodega, lo haya sacado la obra que sea. Sin
  existencias iniciales: solo cuenta lo recibido desde la fecha de corte.
- **Inicio → Existencias** (`almacen:existencias`) muestra cada insumo en unidad de Opus y, al
  lado, en la última unidad de compra con que se movió en el almacén («3.5 ton · 70 saco»; sin
  ninguna, solo en la de Opus). «Ver en» la cambia, renglón por renglón, a la de Opus o a
  cualquiera de las que le aplican, y «Otra unidad…» da de alta una nueva en la ventana (quien
  edita el almacén, los pedidos o las requisiciones). Dar de alta no cambia en cuál arranca. El
  costo promedio y el importe solo los ve quien ve costos. «Buscar» deja los que casan. En un
  almacén que surte a varias obras se ve lo mismo desde cualquiera de ellas, un renglón por clave
  (también las que la obra no tiene, con el insumo de otra), y arriba dice de qué almacén se trata y
  a qué obras surte; el permiso y los costos son los de la obra desde la que se entra, y la unidad en
  que arranca cada insumo, la de esa obra. Dar de alta unidades de un insumo, y convertir lo escrito
  en ellas, vale para quien puede en alguna de las obras de su almacén (`almacen.acceso`).
- **Buscar un insumo** es la misma búsqueda en Existencias, la salida, el ajuste, el conteo y «¿Otro
  insumo de la obra?» de la requisición (`presupuesto.buscar_insumos.que_casan`): salen los que
  llevan todas las palabras escritas, en cualquier orden, sin distinguir acentos ni mayúsculas, en
  su descripción o en su clave («3/8 varilla» halla «Varilla corrugada de 3/8»).
- `almacen.libro` es el libro de movimientos: el único que escribe y calcula existencias y
  **costo promedio** (`registrar_entrada`, `registrar_salida`, `existencia(es)`,
  `costo(s)_promedio`, `del_origen`). Cada entrada recalcula el promedio ponderado; las salidas
  salen a él y nunca rebasan la existencia: la que va en una unidad de compra y la cubre salvo el
  residuo de convertir (el tope del resto, `unidades.TOPE_DEL_RESTO`) se la lleva toda
  (`trabajo.lo_que_sale`). Cada movimiento lleva su imputación (una partida de
  control y su lote, fijados el día del registro; vacía = sin partida), la obra de quien es (la de
  su insumo; vacía en un traspaso, un ajuste o un conteo, que son del almacén) y una referencia
  genérica a su origen (aquí, el renglón de recepción): no conoce a compras. El lote lo manda quien
  registra (el de hoy de la partida en la salida, el de la salida en su devolución, el de la
  requisición en la entrega directa); con partida, `lote=` se escribe siempre.
- Toda operación que mueve el almacén abre la **unidad de trabajo** del libro
  (`with libro.unidad_de_trabajo(insumos) as trabajo:`) con todos los insumos que va a tocar:
  bloquea sus existencias de entrada y por pk, y toma los insumos compartidos para que ninguna
  publicación les cambie la unidad mientras tanto (ADR 0010), todo en una consulta, y dentro mueve (`trabajo.salida`, `.entrada`,
  `.entrega_directa`) y lee saldos ya bloqueados. Es reentrante (una anidada que ya está
  cubierta se une sin volver a bloquear) y tiene un solo rechazo, `libro.MovimientoRechazado`,
  que nombra el insumo y la causa: nadie lo traduce, lo atrapa cada vista (y arma su mensaje
  si necesita otro). La usan la salida, la devolución al almacén, el traspaso (los insumos que
  ya existen en el destino entran de entrada; las altas, al final por clave,
  apartada antes con `libro.apartar_claves`), los ajustes y el
  conteo físico (con los insumos de sus diferencias; sus ajustes se unen a ella), la recepción
  (después del pedido) y la devolución a proveedor (que regresa lo comprometido dentro). Es la
  única que bloquea existencias. Los insumos los bloquea también, fuera de ella, quien publica un
  presupuesto: los que pasarían a otra unidad (`libro.bloquear_para_publicar`). Los `registrar_*` del
  libro son atajos de un insumo para las pruebas.
- La cantidad de un movimiento va en su unidad: el valor `almacen.unidades.Cantidad` (cantidad,
  unidad y factor; la unidad de Opus es una más, con factor 1, y vacía en el traspaso) convierte
  a unidad de Opus y de regreso, HALF_UP a diez decimales, y lo parcial por acumulados
  (devolver toda una salida en partes deja en cero lo cargado). Lo que se escribe o se propone en
  una captura va a menos decimales: los cuatro del campo al cambiar de unidad
  (`unidades.convertir_lo_escrito`, y en los renglones de una requisición como dice «Saldo por
  requisitar») y, en lo por pedir de un renglón, el número más corto que dice lo mismo
  (`Cantidad.lo_mas_corto_en`: 1.5 y no 1.4999999997). Un resto de menos de una
  milmillonésima es residuo (`unidades.es_residuo`; entre dos unidades, medido en la más grande).
  El libro convierte él: salidas, devoluciones al almacén, traspasos, ajustes, conteos,
  recepciones y devoluciones a proveedor le mandan el valor. Compras convierte con el mismo valor
  lo que aparta y regresa de cada origen del pedido, lo por pedir en la unidad de la
  cotización, los precios del comparativo y las cantidades en unidad de Opus de requisiciones,
  compras previas, pedidos y recepciones. Nadie más multiplica ni divide por un factor
  (`tests/test_un_solo_redondeo.py`).

### Traspasos entre almacenes

**Inicio → Traspasos** (`almacen:traspasos`, `almacen.traspasos`). El almacenista del origen
(`EDITAR_ALMACEN` ahí) envía a cualquier otro almacén, aunque no tenga rol en ninguna de sus obras:
sale de sus existencias al costo promedio y queda **en tránsito**, a la vista de los dos lados. El
almacenista del destino lo recibe una vez, con lo que llegó (en la unidad en que se envió, nunca
más), y entra a ese mismo costo; el **faltante** queda a la vista de ambos y no vuelve a ningún almacén. Sin
autorización. Si de algún renglón llega menos de lo enviado (sin tolerancia, en su unidad), la
nota de recepción es **obligatoria**: es el motivo («Por qué llegó menos» en el detalle), y un
solo aviso, sin importes, les dice a quienes autorizan ajustes en el origen cuántos renglones
llegaron incompletos y por qué, con la liga al traspaso desde el origen (a quien no abre el
almacén, sin liga). No se vuelve ajuste ni cambia el cuadre. Si llega todo, la nota es opcional y
no se avisa. Si el destino no tiene la clave del insumo, el envío la da de alta allí y el renglón
se señala mientras no esté en sus presupuestos vigentes (`vigente.insumos(obra)`); si la tiene en
otra unidad de Opus, el envío se rechaza.

- **Con un almacén que surte a varias obras**, el traspaso va de un almacén a otro: el origen y el
  destino son `Almacen`, y no obras. Se ofrece cada uno una vez, con las obras que surte («Cumbres:
  surte a Cumbres Etapa 1 y Cumbres Etapa 2»), y nunca el propio. Se envía con `EDITAR_ALMACEN` en
  la obra desde la que se entra, y sale todo lo que hay en su almacén, también lo que compró otra; lo
  recibe quien lo tiene en **alguna** obra del destino, y lo ve quien ve el almacén en alguna de
  cualquiera de los dos (`acceso.desde_cual`). El traspaso sale en la lista de todas esas obras; el
  aviso del faltante y el pendiente de recibirlo llegan una sola vez a cada persona.
- La clave que ninguna obra del destino tiene se da de alta en una que ya tenga historia en su
  almacén o, si no hay, en la primera (`almacenes.donde_dar_de_alta`): la que se acaba de conectar
  no queda amarrada por algo que no movió. El renglón se señala solo si ninguna de sus obras
  presupuesta la clave, y el envío se rechaza si alguna la tiene en otra unidad.
- El traspaso guarda la obra desde la que se envió (`enviado_desde`): mientras va en tránsito, esa
  obra no se conecta a otro almacén ni se separa del suyo (`almacenes.con_traspaso_en_camino`),
  aunque haya enviado material de otra. Quien lo envió lo sigue viendo y se entera de lo que falte.
- El formulario manda también a qué obras surtía cada destino que ofreció. Si el elegido ya no surte
  a las mismas, se quedó sin obras o pasó a ser el que surte al origen, no se envía y se dice por
  qué.

### Salidas, devoluciones y entregas directas

En **Inicio → Salidas** (`almacen:salidas`) el almacenista (`EDITAR_ALMACEN`) da salida desde el
celular, por pasos: qué insumo (de todo lo que hay en el almacén, también lo que compró otra obra
que él surte) y, si llegó con requisiciones, cuánto
va a cada **partida de control y lote** de esas requisiciones, en un solo envío (una salida por
partida, con una sola unidad y un solo «quién recibe», todo o nada), con «le toca» al lado como
guía (lo recibido ahí menos lo que ya salió ahí y no regresó por devolución al almacén; no es un
tope). Con «Agregar otra partida», o si no llegó
con requisiciones, a qué **partida de control** y en qué lote, cuánto (en la unidad de Opus o en
cualquier unidad de compra) y **quién recibe**: un usuario de la obra, un contratista o «Otra
persona», con su nombre escrito; el selector abre en «Elige quién recibe» (`almacen.salidas`).
Con una cantidad ya escrita, «Agregar otra partida» pregunta antes de irse: lo escrito aún no se
registra.

- **En un almacén que surte a varias obras**, la salida es siempre de la obra que usa el material: va
  a una partida suya, cuenta en su consumo al costo promedio común y propone solo las partidas de sus
  requisiciones. La clave que la obra no tiene se ofrece con la nota «No está en los presupuestos
  de…»; al sacarla se da de alta en ella (`almacen.claves`, el mismo lugar que usa el traspaso)
  dentro de la transacción de la salida, así que un rechazo no la deja, y la salida va marcada
  «fuera de explosión». Si otra obra del almacén tiene la clave en otra unidad de Opus, la salida se
  rechaza y dice las dos. En uno de una sola obra no cambia nada.
- Si algo falta o no alcanza, el rechazo lo dice todo junto: el error de quién recibe va en su
  campo y el de la existencia en la cantidad, la página lleva al primero, y lo escrito se conserva.
  También la devolución al almacén que se rechaza vuelve con su cantidad y su nota.
- Una salida **nunca rebasa la existencia**: se rechaza. La que va en una unidad de compra y la
  cubre salvo el residuo de convertir, que nunca pasa de 0.00005 de esa unidad ni de la de Opus
  (60 PZA de «1 PZA = 0.1666666667 M2», 10.000000002 M2, con 10 M2; 60.0001 PZA se rechazan), se
  la lleva toda y la deja en cero, y guarda lo que salió. Igual el envío a varias
  partidas (la última se lleva lo que queda), «Enviar a otra obra», que en un almacén que surte a
  varias se llama «Enviar a otro almacén» (si llega todo, el destino recibe lo que salió), el ajuste
  en menos y la devolución a proveedor; devolver al almacén todo
  lo que queda de una salida regresa lo que salió menos lo ya devuelto. «Fuera de explosión» se
  decide con lo que de verdad sale. Si con ella lo cargado a la partida
  rebasa su explosión (o el insumo no está en ella), se registra igual y queda marcada
  **«fuera de explosión»**: el aviso dice cuánto lleva cargado la partida y cuánto trae en la
  explosión, y que, si no era esa partida, se devuelva al almacén desde la salida. La rebasa solo si se pasa por más de 0.00005 en la unidad de Opus
  (el mismo tope del resto), venga de donde venga: con 10 M2 en la explosión, 60 de esas PZA no
  la rebasan, ni 30, de una salida o directo al frente, y luego 5 M2; un insumo que no está en
  ella se marca siempre. La explosión es la del saldo por requisitar: lo de una partida que
  una versión dejó dentro de otra cuenta en la de adentro, y es la que muestra la captura. Una
  partida retirada del presupuesto vigente no admite salidas.
- **Devolución al almacén**: desde el detalle de la salida (la lista las trae todas, en páginas),
  lo que sobró en el frente regresa (en la unidad de la salida, hasta lo que salió) al costo de esa salida y resta de su partida y
  su lote. Lo cargado a cada partida es `almacen.libro.cargado` (salidas − devoluciones, en
  cantidades por insumo) y el consumo de la obra es `libro.consumo` (importes por partida y
  lote, con la parte de la obra del faltante del inventario inicial en `(None, None)`, entre dos
  fechas locales). `libro.consumido` suma el de cada obra de un almacén.
- **Entrega directa al frente**: al recibir, el almacenista marca «Llegó directo al frente» en el
  insumo, solo si no hay duda del lote (le queda un solo renglón por recibir, o llega justo lo que
  falta); entra y sale a la vez al mismo costo (`libro.registrar_entrega_directa`), cargado a la
  partida y el lote de su requisición (si alguno ya no está en el presupuesto vigente, se
  rechaza), así que no cambia existencias ni costo promedio. El
  **reporte** (`compras:entregas_directas`, desde Recepciones) las agrupa por partida y lote.
- **Fotos** (spec #1): la salida y el envío llevan, si el almacenista quiere, de cero a cinco
  fotos que el celular sube directo al bucket (`almacen:subida_de_foto`, con el componente de las
  fotos de avance); más de cinco se rechaza. Nunca impiden sacar material: la foto que ya lleva
  otra salida sirve igual, y la que va dos veces se guarda una vez. En un envío cada salida lleva
  las mismas; si se rechaza, no queda ninguna y las fichas sirven para intentarlo de nuevo. El
  detalle de la salida las muestra a quien la abre y la lista marca «Con fotos».
- Una partida o un lote con movimientos del almacén ya no se quita (fuente de usos «almacén»).
- `almacen` no conoce las requisiciones: `compras` le registra en `ComprasConfig.ready` de dónde
  vino cada insumo (`salidas.registrar_propuestas`), y la entrega directa la marca
  `compras.recepciones.recibir(..., directo_al_frente=...)`, que llama al libro.

### Ajustes de inventario y conteo físico

Los dos son del almacén, no de una obra. Si surte a varias, la bandeja y el conteo abierto son los
mismos desde todas; basta el permiso en alguna (`almacen.acceso.en_su_almacen`), pero nadie autoriza
lo suyo con el permiso de otra, salvo con Dirección en alguna (`acceso.autoriza_en_su_almacen`). La
pantalla sigue en la obra desde la que se abrió (`?obra=`, `acceso.desde_donde`), y el aviso
(`almacen.avisos_del_almacen`) y el pendiente le llegan a cada persona una sola vez, en una obra
donde puede. Una clave no tiene dos ajustes por autorizar, ni va dos veces en el conteo, aunque se
pidan o se agreguen desde obras distintas.

En **Inicio → Ajustes** de la obra (`almacen:ajustes`), el almacenista (`SOLICITAR_AJUSTES`)
solicita desde el celular un **ajuste de inventario** en más o en menos de un insumo, en cualquier
unidad, con motivo (merma, robo, error de captura) y detalle. **No mueve existencias** hasta que
alguien con `AUTORIZAR_AJUSTES` lo autoriza desde la misma bandeja; nadie autoriza el suyo, salvo
dirección (`almacen.ajustes`).

- Se ajusta y se cuenta el insumo que se almacena (el que se requisita,
  `presupuesto.models.se_compra`) o el que ya tiene existencia, aunque su tipo de recurso
  haya cambiado al publicar una versión (`almacen.ajustes.pasa_por_el_almacen`). Las
  pantallas ofrecen eso (sin buscar, lo que tiene existencia; al buscar, lo que se almacena)
  y las operaciones lo exigen: solicitar un ajuste y agregar al conteo rechazan lo demás, y
  la URL tecleada con otro insumo responde 404.
- Al autorizarse, el ajuste en menos sale al costo promedio y el ajuste en más entra al costo
  promedio (o, si el insumo nunca ha entrado al almacén, al costo de Opus de la obra desde la que
  se pidió); ninguno es costo de una partida ni de una obra.
  Queda en el historial de cambios y avisa a quien lo pidió. Un ajuste en menos no rebasa la
  existencia, y un insumo no tiene dos ajustes por autorizar a la vez.
- **Conteo físico** (`almacen.conteos`): de todo el almacén o de algunos insumos (se agregan
  buscándolos). Se captura a ciegas, sin ver lo registrado; al enviarlo, la app arma un ajuste por
  cada diferencia contra la existencia **al momento de capturar** cada insumo (lo que salga mientras
  se autoriza no se pierde), salvo la de 0.00005 o menos en la unidad de Opus, que en pantalla se
  lee 0 y casi siempre es el resto de convertir, y el conteo se autoriza o rechaza **completo**: si
  un ajuste ya no se puede aplicar, no se aplica ninguno. Sin diferencias se cierra solo. No se
  envía con renglones vacíos (0 si no hay) y hay a lo más un conteo abierto por almacén. No se cuenta
  un insumo con un ajuste por autorizar, ni se solicita un ajuste suelto de uno que está en el
  conteo abierto (se contaría dos veces). Quien lo abrió, quien lo contó (agregó, quitó, contó o
  vació un renglón; guardar sin cambios o cambiar solo la unidad no cuenta) y quien lo envió no lo
  autorizan ni lo rechazan, salvo dirección; la pantalla les dice por qué. Cambiar solo la unidad de
  un renglón ya contado (500 KG a 10 BULTO) conserva lo contado en la unidad de Opus y lo
  registrado, y convierte con el factor con que se contó, aunque se haya corregido después; sin
  JavaScript la cifra no se convierte, y eso sí es volver a contar. En la captura, «Quitar» y
  «Agregar insumo» guardan antes lo contado en los demás renglones, como «Guardar»; lo que no se
  puede guardar se avisa y la acción sigue, salvo que otra persona haya cambiado lo mismo: «Quitar»
  deja el renglón que otra contó después de abrir la pantalla y dice cuánto dice ahora; «Agregar
  insumo» y «Enviar a autorizar» guardan lo demás y se quedan en la pantalla. El renglón que otra ya
  quitó no se vuelve a meter: se dice que ya no está. Al oprimir otra vez, la acción sigue.
- **Lo que se mueve mientras esperan autorización** (salidas, traspasos enviados, devoluciones a
  proveedor): la diferencia queda fija al capturar o solicitar y se aplica sobre la existencia
  del momento de autorizar, así que esos movimientos no se pierden ni se cuentan dos veces. Si
  un ajuste en menos ya no alcanza, **se rechaza al autorizar** (el libro nunca deja la
  existencia negativa) con la existencia que hay: quien autoriza lo rechaza y, si hace falta, se
  vuelve a contar. Lo que llegó **directo al frente** no está en el almacén (entra y sale a la
  vez), y lo que está **en tránsito** de un traspaso ya salió del origen y aún no entra al
  destino: ninguno de los dos cuenta en la existencia contra la que se compara lo contado. Si
  un traspaso ya llegó físicamente, se recibe antes de contarlo.
- `conteos.terminar(quien, conteo)` hace lo mismo con las dos clases de conteo, el físico y el
  inventario inicial: con diferencias, arma los ajustes sin aplicarlos, deja el conteo por
  autorizar y avisa a quienes autorizan ajustes; sin diferencias, se cierra sin ajustes.
- Los importes (al costo promedio, sin IVA) solo los ve quien ve costos.

### Inventario inicial

Una obra que ya estaba en curso en su fecha de corte fija sus existencias **una sola vez** con
un inventario inicial (`conteos.crear_inventario_inicial`); las obras nuevas arrancan en cero y
no lo hacen.
El almacenista (`EDITAR_ALMACEN`) lo abre en **Existencias → Hacer el inventario inicial**: es
un `Conteo` con `inicial`, que arranca con todos los insumos que tienen existencia registrada,
admite otros y se captura en la misma pantalla que el conteo físico. No se envía con renglones
vacíos (0 si no hay) y **se autoriza como el conteo físico**, una sola vez por obra: al enviarlo,
cada diferencia contra lo registrado al capturar cada insumo queda como un ajuste por autorizar,
y quien autoriza ajustes (`AUTORIZAR_AJUSTES`; nadie autoriza lo que abrió, contó o envió,
salvo dirección: `conteos.le_toca_autorizar`) lo autoriza o lo rechaza completo. Sin diferencias se cierra solo. Quien lo autoriza sin abrir el
almacén regresa a Ajustes. Mientras espera, Existencias dice «El inventario inicial espera
autorización», no se abre otro conteo y no se ajusta suelto un insumo contado.

Es del almacén: si surte a varias obras, **entran todas las que no han entrado en otro**
(`ObraDelInventarioInicial`, que se guarda al abrirlo) y al autorizarlo cada diferencia se
reparte entre ellas (`ParteDeAjuste`, fija desde entonces):

- El **sobrante**, por la cantidad que cada una compró antes, y entra al promedio ponderado de
  esas compras. A cada una se le descuenta su parte hasta lo que compró, y lo que rebasa, a las
  demás (`previas.importes`). El de lo que ninguna compró entra al costo de Opus y no se
  descuenta a nadie. Por eso las compras previas de todas las obras se capturan antes de
  autorizarlo: las partes ya no cambian después.
- El **faltante**, por lo que cada una había recibido al contar (`libro.recibido_neto`: recepciones
  al almacén menos devoluciones a proveedor); si ninguna recibió, en partes iguales.
- Si después se conecta una obra en curso **con compras previas**, Existencias ofrece **Hacer otro
  inventario inicial** (`conteos.por_las_que_se_hace_otro`). En ese, solo se reparte el sobrante
  de lo que compraron las que entran; lo demás es un ajuste del almacén, al costo promedio.

La pantalla dice para qué obras es y cuánto toca a cada una. En un almacén de una sola obra toda la
diferencia es de ella y no se dice nada de esto.

- **Lo registrado** es la existencia del libro: recepciones al almacén menos salidas, traspasos
  enviados y devoluciones a proveedor. Una salida registrada antes de contar no es consumo
  previo; lo que sale entre la captura y la autorización se descuenta aparte (si el faltante ya
  no alcanza, no se autoriza nada y la pantalla dice cuánto hay). Lo que llegó directo al frente y lo que está en tránsito de un
  traspaso no están en el almacén: no dan diferencia. Como en cualquier conteo, no se cuenta un
  insumo con un ajuste por autorizar ni se pide un ajuste suelto de uno que está en el
  inventario inicial.

- El **faltante** es consumo previo al conteo: sale al costo promedio, cargado a la obra sin
  partida. El **sobrante** entra al precio de las compras previas del insumo (promedio
  ponderado, `previas.precio_por_insumo`) o, si no las tiene, al costo de Opus; a ese precio lo
  ve quien lo autoriza (`ajustes.importes(..., costo_de_sobrante=...)`). `compras`
  registra ese precio y lo que compró cada obra en su `AppConfig.ready`
  (`conteos.registrar_precios_previos` y `registrar_compras_previas`), porque
  `almacen` no la conoce. En un insumo con compras previas el sobrante era de ellas: el
  reporte de costo se lo descuenta, al importe con que entró y hasta lo comprado, y lo cuenta
  cuando sale (ADR 0016).
- La fecha del inventario inicial es la de su autorización (o la de su cierre, sin
  diferencias). Desde entonces toda salida se registra: no hay otro para esas obras, y un
  faltante posterior es un ajuste que se autoriza (conteo físico o ajuste suelto). Las
  existencias muestran «Inventario inicial del …». Los que se cerraban sin autorización antes de
  esta regla (conteo «cerrado», ajustes «aplicado») siguen siendo el de su obra.
- Uno **rechazado** no cuenta: Existencias vuelve a ofrecer hacerlo.
- Mientras se captura se puede descartar (y abrir otra vez). Lo ve también quien ve el almacén;
  los importes, solo quien ve costos. Al autorizarse queda en el historial de cambios con su
  importe neto.

### Contratos con contratistas

En **Contratos** de la obra (`subcontratos:contratos`), control de
obra o el residente (`subcontratos.editar`, viendo costos) dan de alta el **contrato con
contratista**: subcontrato o destajo, contratista, % de IVA, sus **retenciones al contratista**
(ninguna o varias, cada una con nombre, que no se repite en el contrato sin distinguir
mayúsculas, y su % sobre el importe sin IVA; «Otra retención» agrega una fila más, sin tope),
anticipos (monto sin IVA y fecha) y, si ya iba antes de la app, sus saldos a la fecha de alta
(importe ya estimado, saldo del anticipo por amortizar y lo retenido de cada retención); con
ellos, los anticipos con fecha hasta el alta se dan por pagados y Pagos no los cobra, como dice la
ayuda del alta. Si hay saldo del anticipo por amortizar y ningún anticipo con fecha hasta el alta,
el contrato y sus estimaciones sin autorizar avisan que falta el anticipo original: el % que se
amortiza sale de los anticipos capturados. Folio `C-n` por obra. Dominio en
`subcontratos.contratos`.

- **Alcance por posición**: cada renglón es una posición de cualquier presupuesto de la obra
  (`vigente.Posicion`: la partida de la rama modelo con sus réplicas; en urbanización, la
  partida) a un precio sin IVA, con los lotes que cubre. El monto se deriva (Σ precio × lotes).
  Lo retirado o pendiente no entra (`avance.reglas.por_que_no`).
- Una partida × lote está **a lo más en un alcance vigente** (contrato autorizado, sin lo que un
  cambio quitó): la base lo garantiza. Un borrador no la aparta, pero no se le agrega lo que ya
  es de otro contrato vigente (la app dice cuál).
- Se **envía a autorización** y dirección (`subcontratos.autorizar`; nadie autoriza lo que
  creó, llenó o envió, salvo dirección: `contratos.autores`, que ni un rechazo ni un reenvío
  borran; llenarlo es cambiar su alcance, precios, datos, retenciones o anticipos en borrador, o
  su empresa y sus días de crédito antes de autorizarse) lo autoriza o lo rechaza con motivo, con lo que vuelve a
  borrador y les llega un aviso con el motivo a quien lo capturó y a quien lo envió esa vez.
  Al autorizarse, cada partida × lote guarda su **paso base** (el validado ese día) y su fecha.
  El formulario de autorizar lleva la huella con clave de lo que se autoriza (tipo, contratista,
  alcance con sus precios y su avance base, IVA, retenciones, empresa, días de crédito, anticipos y
  saldos a la fecha de alta; la referencia de Opus no): si cambió desde que se abrió la página, no
  se autoriza y pide revisarlo; reenviado idéntico, sí. Rechazar no la lleva.
- Autorizado ya no se edita: las modificaciones (lotes o posiciones que entran o salen, precio,
  IVA, retenciones, anticipos) son **cambios al contrato** con descripción, que dirección autoriza
  o rechaza (nadie autoriza el que propuso, salvo dirección; el rechazo le avisa, con su motivo,
  a quien lo propuso). Su formulario de autorizar lleva la huella con clave de lo que aplicaría hoy,
  con el precio y el avance de hoy y, si cambia el IVA, lo que falta por pagar del anticipo: si otro
  cambio, una captura o un pago lo movió desde que se abrió la página, no se autoriza y pide
  revisarlo; rechazar no la lleva. Autorizar no avisa. Lo que sale queda quitado con fecha y el paso
  validado ese día (lo que se le sigue estimando a ese contrato) y queda libre para otro desde ese
  mismo día.
- **Cambiar IVA o retenciones** (`subcontratos:datos` de un contrato autorizado) nombra cada
  retención del contrato con su % de hoy: el cambio le propone otro % (también cero), la quita o
  agrega una nueva con nombre y %, y de cada una dice una sola cosa. Solo se quita la que no tiene
  nada retenido a la fecha de alta, no salió en ninguna estimación enviada (aunque ahí retuviera
  cero: lo emitido no se reescribe) ni tiene devoluciones; a las demás se les baja el % a cero.
  El cambio dice, por su nombre, de qué % a qué % pasa cada una, que se agrega o que se quita.
- Las modificaciones son valores (`Entra`, `Sale`, `Precio`, `Iva`, `Retencion`,
  `RetencionNueva`, `SinRetencion`, `Anticipo`, `SinAnticipo`): `contratos.editar` las aplica
  a un borrador y `contratos.proponer_cambio` las guarda en un cambio que se revisa otra vez al
  autorizarlo. El candado es el contrato (`contratos.bloquear`), primero y único (ADR 0010).
- **Fuente de alcance**: `avance` no conoce los contratos; `subcontratos` registra al arrancar
  la fuente de `avance.alcance` (`registrar_fuente_de_alcance`), que responde de qué contratista
  es cada partida × lote (`contratistas`): con ella la captura sabe qué pide maistro mayor y el
  programa dice el responsable de cada actividad.
- Los precios, montos, anticipos, saldos y el comparativo con el **importe de Opus del alcance**
  solo los ve quien ve costos. Lo lee una sola regla (`contratos.lectura_de_opus`): en un
  subcontrato, el importe completo de esas mismas partidas × lotes, con la bolsa de la obra solo
  para quien la ve; en un destajo, su mano de obra como la lee el valor ganado de mano de obra
  (`vigente.mano_de_obra`), a salario base o, si a algún presupuesto vigente de la obra le falta
  (`vigente.les_falta_el_salario_base`, la misma regla que la nómina), a salario real con el aviso
  de la explosión de la obra. El detalle lo suma por renglón y la
  pantalla del renglón lo dice por lote junto al precio (`contratos.opus_de_la_posicion`): una
  cifra si todos los lotes valen lo mismo; si no, el rango y la de cada lote. No tienen importe
  un lote retirado ni el lote viejo de una partida que ya es de otro. Autorizaciones y rechazos
  de contratos y cambios van al historial de cambios y a la bandeja de pendientes de quien
  autoriza.
- El administrador captura en **Contratistas** su RFC (opcional), contacto, teléfono y notas.

### Estimaciones de subcontrato

Desde el contrato autorizado, **Estimaciones** (`subcontratos:estimaciones`) lista las enviadas y
lleva al **borrador** (`subcontratos:borrador`), que control de obra o el residente
(`subcontratos.editar`, viendo costos) capturan y envían. Lo mismo para un subcontrato que para
un destajo. Dominio en `subcontratos.estimaciones` y `subcontratos.caratula`.

- **Renglones**: por partida × lote del alcance (vigente, o quitada por un cambio hasta el paso
  con que salió), la diferencia de dos acumulados: lo que vale la fila de su **paso base** al paso
  al fin del periodo, menos lo que valía de su paso base al paso ya estimado (si nunca se estimó,
  el paso base), cada uno a centavos (enmienda del 2026-11-11 del ADR 0021). Así lo estimado
  suma lo que la fila cuenta en el monto, aunque un renglón difiera un centavo de precio ×
  incremento. El avance cuenta por fecha de captura
  (`capturas.pasos(al=fin)`); no hay periodos cerrados. Lo que bajó entra negativo.
- **Periodo propuesto**: en un destajo, la última semana de la obra terminada (la da `programa`,
  que la registra al arrancar en `estimaciones.registrar_semana_terminada`), recortada para
  empezar después del fin de la anterior autorizada; en un subcontrato, del día siguiente al fin
  de la anterior (o la fecha de alta, en el día de la obra) a hoy. Se puede capturar otro que
  termine hoy o antes y empiece después del fin de la anterior autorizada. Si hoy no cabe ninguno
  (la anterior llega a hoy o, en un destajo, después de la última semana terminada), el borrador
  queda sin periodo ni renglones, dice desde cuándo se estima la siguiente y no se envía.
- **Carátula** (ADR 0012 y su enmienda de la spec #3): importe; amortización = anticipos / monto
  del contrato × importe hasta agotar el saldo por amortizar; subtotal; IVA = % del contrato ×
  subtotal; una fila por retención del contrato = su % × importe sin IVA (solo con importe
  positivo); una por **devolución de retención** (sin IVA); deducciones (texto y monto); líquido =
  subtotal + IVA − Σ retenciones + Σ devoluciones − deducciones. Amortización y cada retención se
  sobrescriben con motivo y un monto de cero o más: lo retenido se le regresa al contratista con
  una devolución, no con una retención negativa («liberación de retención» es solo la del
  cliente). Los saldos arrancan en los de la fecha de alta y se leen por retención: retenido,
  devuelto y por devolver. Lo por devolver no baja de cero en ningún lado: a una retención que se
  devolvió de más (una liberación que la migración pasó a devolución, de un contrato sin lo
  retenido a la fecha de alta) le queda $0.00, y en la carátula una nota junto a él dice «Se le
  devolvió más de lo retenido.»; lo pone el saldo de la retención (`caratula.SaldoDeRetencion`) y
  lo heredan la devolución, Lo retenido y el reporte de pagos. Esa nota está escrita una vez
  (`caratula.SE_LE_DEVOLVIO_DE_MAS`) y las plantillas la piden con
  `{% nota_de_lo_devuelto_de_mas %}`. Con todo en cero (un destajo) el líquido es el importe.
- **Devoluciones de retención**: en el borrador, de una de las retenciones del contrato y por un
  monto mayor que cero, sin rebasar lo que tiene por devolver (lo de la fecha de alta, más lo
  retenido en las autorizadas, menos lo devuelto en ellas y en las demás devoluciones del
  borrador; lo que retiene el propio borrador no cuenta, y nunca es menos de cero), que se ve
  junto a cada retención, en su opción del selector; la devuelta de más dice $0.00 y, fuera del
  selector y junto a él, una nota con su nombre dice «Se le devolvió más de lo retenido.» (dentro
  de la opción no cabe en el selector cerrado), y su devolución se rechaza con $0.00 por
  devolver. Se quita mientras es borrador.
  Las deducciones son descuentos que no se devuelven, y el borrador y la estimación lo dicen.
- El borrador **no guarda lo calculado**: se arma al abrirlo. Uno por contrato y ninguno mientras
  otra está por autorizar. Con importe negativo no se envía, aunque devuelva: lo que bajó queda
  **por descontar** y se resta del importe de la siguiente. Con importe cero solo se envía si
  devuelve algo (la que regresa el fondo de garantía al terminar).
- **Lo retenido** (en **Pagos**, de General, desde la spec #35: `pagos:lo_retenido`): de los
  contratos autorizados de las obras donde el usuario abre Pagos, por obra, por contratista, por
  contrato y por retención, lo retenido (a la fecha de alta y en las estimaciones autorizadas, no
  en las por autorizar ni en el borrador), lo devuelto y lo por devolver, con el total por
  contratista dentro de cada obra, el de cada obra y el general (`subcontratos.retenido`, con la
  aritmética de la carátula; `pagos.lo_retenido` elige los contratos con los filtros de empresa,
  «Sin empresa» incluida, y de obra). Una retención devuelta de más (de dónde sale lo dice
  «Carátula», arriba) queda en $0.00 por devolver, como en la carátula y en la devolución, no resta
  de los totales ni del pasivo del reporte de pagos y su renglón lo dice con la misma nota: «Se le
  devolvió más de lo retenido.».
  El contrato sigue mostrando sus retenciones y lo retenido a la fecha de alta, y la carátula de
  cada estimación, lo retenido, lo devuelto y lo por devolver de cada una.
- **Enviar** congela renglones y carátula, con cada retención y sus devoluciones: un cambio
  posterior al % de una retención no la toca. Dirección (`subcontratos.autorizar`; nadie
  autoriza lo que llenó o envió, salvo dirección: `estimaciones.autores`, que ni un rechazo ni un
  reenvío borran; llenarla es capturarle periodo, amortización, retenciones, deducciones o
  devoluciones, también quitarlas, no el avance) la **autoriza** o la **rechaza** con motivo desde la pantalla
  imprimible (`subcontratos:estimacion`) o la bandeja de pendientes; rechazada vuelve a borrador,
  se recalcula y quien la envió recibe un aviso con el motivo y la liga al borrador de la
  siguiente (sin liga si ya no ve o no edita los contratos). El formulario de autorizar lleva la
  huella con clave de lo que la página muestra (periodo, renglones y carátula): si la estimación
  cambió desde que se abrió, no se autoriza y pide revisarla; reenviada idéntica, sí. Rechazar no
  la lleva. Autorizada no se edita ni se cancela y va al historial de cambios. Quién ve una
  estimación lo decide solo `pantallas.ve_la_estimacion`.
  El candado es el del contrato (`contratos.bloquear`).

### Pagos de contratos con contratistas

Contabilidad (`pagos.registrar`) registra los pagos de un contrato autorizado desde **Pagos del
contrato** (`subcontratos:pagos`, ligada desde el contrato, desde la estimación y desde Pagos), en
parcialidades: a qué se paga (el **anticipo**, sin estimación, o una **estimación autorizada**),
fecha, monto con IVA si el contrato lo lleva, referencia y factura opcional. Dominio en `subcontratos.pagos`; el candado es
el del contrato.

- **Saldos derivados**: de una estimación, su líquido menos sus pagos; del anticipo, lo que sus
  pagos no han cubierto de los anticipos que cuentan, con el IVA de hoy, a centavos: cada pago
  cubre su monto entre uno más el IVA con que se pagó, que guarda al registrarse (ADR 0028). El
  total con IVA del anticipo es lo pagado más lo que falta; si los pagos cubren más que los
  anticipos que cuentan (uno que un cambio quitó ya pagado), lo de más queda a favor con el IVA
  con que se pagó, en proporción a lo pagado. Sin cambio de IVA, es la suma de los anticipos ×
  (1 + IVA del contrato), a centavos, menos los pagos sin estimación. Del contrato, la suma. En un
  contrato que ya iba antes de la app (con algún saldo a la fecha de alta), solo cuentan los
  anticipos con fecha posterior a su alta: los de hasta ese día se dan por pagados y ya van en su
  saldo del anticipo por amortizar, así que Pagos del contrato no los cobra y lo dice en «Qué se
  le debe»; un pago de ellos ya registrado queda a favor. La regla es la de la carátula
  (`caratula.ANTICIPOS_QUE_CUENTAN`) y la leen también Pagos, «Lo por pagar» y el tope del
  pago. No se paga de más, ni una estimación que no está autorizada, ni un contrato que
  no lo está. La carátula amortiza desde el anticipo capturado, pagado o no. El documento ya
  pagado no ofrece «Pagar» ni su estimación, «Registrar pago»; si el contrato ya no debe nada, una
  nota toma el lugar del registro.
- Ven los pagos de un contrato quienes tienen «Ver pagos», «Registrar pagos» o «Ver contratos con
  contratistas»; los montos, solo con «Ver costos». Así control de obra y residente los siguen
  viendo desde el contrato, aunque ya no tengan Pagos. La liga a **Pagos** (con la obra elegida)
  sale solo a quien lo abre en la obra (`compras.pagos.liga_a_pagos`).
- **Lo por pagar** de la bandeja es uno por obra con pedidos, estimaciones y anticipos con saldo,
  y su suma, para quien registra pagos y además ve costos en la obra; lleva a Pagos con esa obra
  elegida. De un pedido cuenta solo lo que se puede pagar ya: el que espera completo la
  autorización de lo facturado de más no sale ahí.
- **Por pagar a contratistas** (**General → Por pagar a contratistas**) es el PDF de una semana de
  lunes a domingo, la misma para todas las obras, que se le manda a recursos humanos: por obra, las
  estimaciones autorizadas en la semana (hora de Ciudad de México) que siguen con saldo y, aparte,
  «Pendiente de semanas anteriores», con el subtotal de cada obra y el total. Cada renglón lleva
  la retención (la suma de las aplicadas) y, aparte, las devoluciones de retención. El saldo es
  el de aquí, a hoy, aunque la semana sea pasada (`pagos.estimaciones_por_pagar`, la misma consulta de
  «Lo por pagar»). Lo abre quien abre los pagos de un contrato y además ve costos, en alguna obra,
  y lleva solo esas obras (`reportes.acceso.POR_PAGAR_A_CONTRATISTAS`).
- Un pago no va al historial de cambios: él mismo dice quién lo registró.

### Pagos (lo por pagar de todas las obras)

**Pagos**, de General (`pagos:lo_por_pagar`, spec #35), junta lo por pagar de las obras donde el
usuario tiene «Ver pagos» o «Registrar pagos» y además ve costos, con los filtros de empresa y de
obra: cada factura con saldo y lo por facturar de cada pedido, cada estimación de subcontrato
autorizada con saldo y cada anticipo al contratista que cuenta con saldo, y aparte lo a favor.
Arriba de la lista va cuánto hay en cada proximidad y el total; con una sola empresa, o filtrada, el
renglón no la dice. De dónde sale cada cifra está en «Cómo se calcula», plegado bajo el título.
Los renglones de un pedido con facturado de más en espera conservan su lugar, su color, sus fechas
y su saldo, y «Registrar pago» propone de ellos lo que se puede pagar ya. La nota va solo en los que
detiene, cada uno con lo suyo: «$X espera autorización» en la factura que espera, y «Su pedido tiene
facturado de más por autorizar: …», con lo que hoy se le puede pagar, en lo que detiene su pedido.
El filtro de empresa sigue ofreciendo la empresa aunque todo su saldo espere. El reporte y el pasivo
al cierre de un día muestran todo lo que se debía.

- **Días de crédito.** Los de un pedido se fijan al crearlo: los menores de las cotizaciones de
  sus renglones, o cero (de contado) si un renglón es de contado, no tiene cotización o la suya no
  los dice. Los de un contrato con contratista se capturan en él, y cada estimación congela los de
  su contrato al autorizarse (las autorizadas antes de Pagos, cero). Unos y otros, hasta 999.
- **Fecha de vencimiento.** Una factura vence en su fecha más los días de crédito de su pedido;
  una estimación, el día de su autorización más los suyos; un anticipo, en su fecha; lo por
  facturar no vence. La **fecha programada** es cuándo piensa pagar contabilidad: la que puso o,
  sin ella, la de vencimiento vigente. Con ellas, cada renglón dice su **proximidad**, con las
  semanas de lunes a domingo (`cuentas.periodos`): vencido, esta semana, la próxima o después.
- **Mover fechas** (`pagos:fechas`, desde el renglón): quien tiene «Registrar pagos» en la obra
  del documento le pone otra fecha de vencimiento o programada, con quién y cuándo, y va al
  historial de cambios; a lo por facturar, solo la programada. La lista dice, bajo un vencimiento
  puesto, cuál era el calculado. Las fechas son del documento: desligar una factura las borra
  (`pagos.fechas`).
- Donde registra pagos, el documento de cada renglón liga a la página para registrar su pago, con
  el monto que esa página propone. «Registrar pago» regresa a la lista con los filtros de empresa y
  de obra con que se vino.
- El **reporte de pagos** (`pagos:reporte`): de una semana o una quincena, por empresa y obra, lo
  pagado en el periodo, lo programado para él y el pasivo al cierre (vencido, por vencer y lo
  retenido por devolver), recalculado con lo que la app sabe hoy, y su Excel (`pagos.reporte`,
  `pagos.excel`).

### Fotos (`archivos`)

El navegador sube las fotos **directo al bucket** con una URL firmada, sin pasar por la app:
`static/js/remision.js` pide la subida (`archivos.subida`: tipo y tamaño firmados, 10 MB como
máximo), reduce la foto a JPEG de 2000 px, hace el `PUT` y deja la ficha firmada en el formulario;
al guardar, `archivos.confirmar` revisa la ficha y que el archivo llegó. Mientras sube un archivo,
el selector y el botón de enviar están deshabilitados, y al minuto sin avanzar la subida se da por
perdida (`static/js/subir-foto.js`) y, si se eligieron varias fotos, las que faltaban ya no se
intentan (`static/js/fotos-de-avance.js`). `archivos.url(clave)` da
una URL temporal para verla. La CSP permite el origen de `R2_ENDPOINT_URL` en `img-src` y
`connect-src`, y el bucket necesita CORS para el dominio de la app (`PUT` y `GET` con
`Content-Type`; lo configura el asistente de despliegue). Las fotos de remisión van con prefijo
`fotos/remisiones/obra-<pk>/pedido-<pk>/` (`recepciones.prefijo_de_fotos`): la ficha solo sirve
para recibir ese pedido, y una sola vez. Las de una salida del almacén van con
`fotos/salidas/obra-<pk>/` (`almacen.salidas.prefijo_de_fotos`): la ficha sirve en cualquier
salida de esa obra, y cada salida de un envío guarda la misma clave. Las que se suben aparte para
un concepto del borrador de
estimación al cliente van con `fotos/estimaciones/obra-<pk>/contrato-<pk>/`
(`cobro.borradores.prefijo_de_fotos`). El logo de una empresa va con `empresas/empresa-<pk>/logo/`
(`compras.empresas`) y la firma de autorización de una obra con
`obras/obra-<pk>/firma-de-autorizacion/` (`compras.firmas_de_autorizacion`), y ahí mismo el
servidor guarda la copia reducida que imprimen los PDF de compras. El PDF definitivo de una
estimación emitida lo guarda el
servidor (`archivos.guardar`) en `estimaciones/obra-<pk>/contrato-<pk>/`
(`cobro.emision.prefijo_de_pdfs`) y la descarga lo sirve por la app, byte a byte, a quien ve
estimaciones al cliente. Si el bucket falla, `archivos` lanza
`AlmacenamientoNoDisponible` (un `ArchivoRechazado` que dice «intenta de nuevo») y deja el
detalle en la bitácora: las pantallas muestran el mensaje en vez de un error 500. El cliente del
bucket espera a lo más 5 s para conectar y 10 s por respuesta, con dos intentos en total
(`archivos/s3.py`): una petición que no contesta se corta sola (gunicorn no la cortaría). La captura de
avance confirma sus fotos antes de bloquear la obra (ADR 0010) y para en la primera que no sirve:
con el bucket caído hace una sola consulta, y la hoja vuelve con el aviso y sin las fotos ya
subidas, sin volver a preguntar por ellas. La salida del almacén hace lo mismo antes de bloquear
el insumo. Lo que comparten esas pantallas (la subida firmada en JSON para `subir-foto.js`, las
fotos de un formulario que vuelve con errores y las URL para verlas) está en `archivos.pantallas`.

**En local**, un S3 en Docker en lugar de R2 (nunca credenciales reales):

```bash
docker compose --profile fotos up -d s3      # SeaweedFS en 127.0.0.1:8333 (control-obra-v2-s3)
# en .env, las R2_* comentadas de .env.example
uv run python scripts/preparar-s3-local.py   # crea el bucket
```

Las pruebas usan el doble `archivos.memoria.EnMemoria` (fixture `archivos_en_memoria`);
`archivos/tests/test_s3.py` corre contra el S3 local solo si `R2_ENDPOINT_URL` apunta a él y el
contenedor responde; si no (y en CI), se salta.

### Bandeja de avisos

`obras.avisos` (en `obras` para que cualquier app de arriba la use) pone un aviso en la bandeja
de sus destinatarios; la barra muestra cuántos hay sin leer. Destinatarios: usuarios concretos
(`a=[...]`) o quienes pueden ciertas acciones en la obra al emitirlo
(`a_quienes_puedan=[Accion...]`); quien lo causó (`de=`) no se lo manda a sí mismo. El texto no
lleva montos. La liga (`enlace=`) llega solo a quien abre su pantalla, según la pregunta del
emisor (`abre=`, del module de acceso de su app); los demás reciben el aviso sin ella. Un aviso
puede no ser de una obra (`obra=None`): va solo a usuarios concretos, sin enlace ni asunto, lo ve
quien tenga algún rol y la bandeja dice «General» en su obra. Así avisa a dirección
`obras.asignaciones` (`con_direccion`: quién tiene Dirección en unas obras o en cualquiera) cuando
alguien recibe Dirección u otro rol que autoriza algo, cuando a alguien le quitan Dirección, cuando
se restablece la contraseña de alguien con rol, cuando dan de baja a quien tiene Dirección, cuando
reactivan a quien conserva Dirección u otro rol que autoriza algo, cuando a
un rol asignado se le agrega una autorización (señales de `cuentas.usuarios` y `cuentas.roles`,
conectadas en `ObrasConfig.ready`) y, con `obras.parametros`, cuando cambia el umbral de una obra.

```python
avisos.avisar(
    obra,
    "R-12 rebasa el saldo por requisitar en 2 renglones.",
    a_quienes_puedan=[Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
    de=request.user,
    enlace=reverse("compras:requisicion", args=[pk]),
    abre=ve_todas_las_requisiciones,
)
```

## Estructura

| Carpeta | Qué hay |
|---|---|
| `config/` | Settings, rutas raíz y la pantalla de inicio. Compone todo: puede importar de cualquier app. El interruptor «Cobro al cliente» (`config/interruptores.py`) cierra con 404 las pantallas de `cobro` y del programa de entregas. |
| `cuentas/` | `Usuario` (`AUTH_USER_MODEL`), contratistas, roles, historial de cambios, entrada y salida, bloqueo por intentos fallidos con la cuenta aparte del navegador conocido (`cuentas/acceso.py`: el único que lee su cookie, firmada), **la pregunta de permisos** (`cuentas/permisos.py`, catálogo en `cuentas/acciones.py`), los lectores del entero, el texto, la fecha y el decimal que manda el navegador (`cuentas/enviados.py`, ver «Convenciones»), **lo que mostraba una pantalla al abrirla** (`cuentas/lo_mostrado.py`: al guardar un usuario, un rol, los parámetros de una obra, un proveedor, una empresa, la firma de una obra o la corrección de un gasto indirecto, lo que la persona no tocó no se reescribe, y si otra cambió lo mismo mientras tanto no se guarda nada y se dice lo de ahora; en el conteo físico y el inventario inicial, el programa de un lote, el saldo inicial de avance y la nómina con sus cuotas se juzga renglón por renglón: se rechaza solo el que otra cambió, menos en la nómina y sus cuotas, donde gana lo último), **la huella de lo que una pantalla mostraba** (`cuentas/huella.py`, con clave y sin cifras legibles: al autorizar una estimación de subcontrato, un contrato con contratista, un cambio al contrato o lo facturado de más de un pedido, si lo que se ve ya cambió no se autoriza y se pide revisar de nuevo) y **el registro común de formularios ya enviados**, único dueño del doble envío (`cuentas/doble_envio.py`, [ADR 0032](docs/adr/0032-el-doble-envio-se-reconoce-con-un-registro-comun.md), ver «Convenciones»). La semana de lunes a domingo y la quincena, las mismas para todas las obras, que usan Cobro, Pagos y Reportes (`cuentas/periodos.py`). |
| `obras/` | Obras y asignación de roles por obra: las dos fuentes que lee `cuentas.permisos`, los roles de un usuario (`asignaciones_de`) y los de los candidatos de una obra para un aviso (`candidatos_en`), en `obras/asignaciones.py` y registradas en `obras/apps.py`. |
| `obras/` (cont.) | El catálogo de maistros mayores de la constructora con sus obras (`obras/maistros.py`): `avance` guarda el de cada captura y `nomina` mantiene el catálogo. Su nombre, su categoría y su baja son de todas sus obras: `cambiar` los cambia solo si quien cambia toca todas las obras donde está, comparando con la fila del maistro tomada (su único candado, ADR 0010), y guarda el último cambio con quién y cuándo. |
| `obras/` (cont.) | La bandeja de avisos (`obras/avisos.py`) y la ficha de la obra con su residente (el «Contacto en obra» del PDF del pedido) y su semana de la obra (su día de inicio); qué impide cambiar ese día lo registran `programa`, `nomina` y `compras` en `obras/ficha.py`. |
| `obras/` (cont.) | Los parámetros de control de la obra (`obras/parametros.py`): cambiar su nombre, su fecha de corte o su umbral de autorización queda en el historial de cambios con lo que decía antes; las cifras del umbral las ve, debajo de la frase del renglón, solo quien ve costos en la obra. Si la obra ya usa su fecha de corte lo pregunta el formulario y, al guardar, otra vez con la obra tomada (`obras/ficha.py`). |
| `obras/` (cont.) | El % de indirectos de la obra (`obras/indirectos.py`, ADR 0030), de 0 a 100 con dos decimales: lo fija en la casa de la obra quien tiene ahí «Fijar el % de indirectos», y el dominio lo vuelve a preguntar. El total de la bolsa de indirectos, que pide el presupuesto, le llega a la casa de la obra por `config/navegacion.py`. |
| `presupuesto/` | Presupuestos publicados, lotes y partidas de control. El costo de Opus de cada insumo en la versión vigente de un presupuesto, leído del archivo con que se publicó (`presupuesto/costos_de_opus.py`), es el que congela cada renglón de pedido. El tipo de cada presupuesto (vivienda o urbanización, spec #525): `presupuesto/tipo_de_presupuesto.py` da la regla del orden en que se listan, su agrupación por tipo y sus rótulos, para esta app y las que los muestran; la lista de los de una obra, ya en ese orden, se pide a `vigente.lista_de_presupuestos` (`tests/test_un_solo_orden_de_presupuestos.py`). La explosión de insumos con opciones (spec #515): `presupuesto/explosion.py` es el único lugar que la filtra por tipo de recurso, la divide (por partida de Opus, por concepto o por partida de control) y la suma, de un renglón o de la obra, con la mano de obra a salario base, a salario real o a ambos; la pantalla, su Excel (`presupuesto/excel_de_la_explosion.py`, sobre la hoja común de los Excel, `presupuesto/hoja_de_excel.py`, que también usa `reportes`) y su hoja de impresión sin menú, que el navegador imprime o guarda como PDF, leen de ahí. Lo que se le dice al usuario cuando a una versión le falta el salario base de su mano de obra (se publicó antes de que el importador leyera salarios, o a tal categoría le falta en Opus) está escrito una vez, en `presupuesto/notas.py`: de ahí lo toman la explosión, su Excel, la revisión antes de publicar, Pagado contra ganado y, en un destajo cuyo importe de Opus va a salario real, el detalle del contrato y la pantalla de su renglón. Qué presupuestos mandan la mano de obra de la obra a salario real lo dice una sola regla, `vigente.les_falta_el_salario_base`, que leen la explosión de la obra, el valor ganado de mano de obra y el importe de Opus del alcance de un destajo. También ahí, la mano de obra con más de un salario base para la misma clave (spec #725): el aviso y sus pesos, que leen la revisión antes de publicar (`presupuesto/templatetags/varios_salarios.py`) y el importador. Si la obra tiene abierto su saldo inicial de avance, para que la revisión avise de la partida de la rama modelo que quedará fuera de los lotes, lo registra `avance` en `presupuesto/publicacion.py` (`registrar_saldo_inicial_abierto`); qué claves chocan con las de otra obra del mismo almacén, `almacen` (`registrar_choques_entre_obras`). La medida del avance de cada partida de control en su lote (su total y su unidad, ADR 0031) la da `vigente.medidas`, y el nombre corto con que la hoja de avance la lista, `presupuesto/nombre_abreviado.py`. El importe de Opus de toda la obra, la suma de sus conceptos en los presupuestos vigentes con la bolsa de la obra o sin ella, lo da `vigente.importe_de_opus`: lo leen el reporte de costo y la bolsa de indirectos. Al publicar una versión, `presupuesto/avisos.py` avisa a quien elige las partidas de control en la obra lo que la versión le deja (cuántas partidas de control pendientes y conceptos sin partida; en la versión base, que elija sus partidas), en la bandeja de `obras/avisos.py`. |
| `compras/` | Requisiciones (sin enviar y enviadas, leídas por insumo en `compras/por_insumo.py`, y las celdas de «Agregar por insumo» en `compras/captura_por_insumo.py`), saldo por requisitar, bolsa de la obra y artículos de indirectos (los que se piden a la bolsa de indirectos, con la misma numeración y la marca de su bolsa, `BolsaDelArticulo`, y no cuentan en la bolsa de la obra), proveedores, cotizaciones, compras previas, empresas (su logo, reducido para el PDF en `compras/imagenes.py`, que con `abrir` es además el único que decodifica una imagen subida, también las de `cobro/`: solo en los formatos que se le piden y hasta 25 megapíxeles, o 40 un plano de conjunto sin transparencia; lo vigila `tests/test_un_solo_abridor_de_imagenes.py`), la firma de autorización de cada obra (`compras/firmas_de_autorizacion.py`), pedidos (leídos por insumo en `compras/insumo_del_pedido.py`, con el reparto en orden y la división del excedente del pedido en proporción de `compras/reparto.py` y lo que dirección lee al autorizarlos en `compras/autorizacion_del_pedido.py`), el SKU del proveedor que el pedido recuerda por proveedor, clave de insumo y unidad para el siguiente (`compras/skus.py`, spec #86), recepciones (lo recibido por insumo en `compras/recibido_por_insumo.py`; lo que las apps de arriba revisan tras cada recepción lo registran en `compras.recepciones.TRAS_RECIBIR`) y facturas de los proveedores: subirlas, ligarlas y su estatus (`compras/facturas.py`), la bandeja de facturas (`compras/bandeja.py`), el cuadre de cada pedido (`compras/cuadre.py`), ligar desde «Pedidos por facturar», con lo que tiene el pedido (`compras/lo_que_tiene_el_pedido.py`), lo que se tiene marcado, desplegado y filtrado ahí (`compras/estado_de_la_pestana.py`), la suma de lo marcado (`compras/lo_marcado.py`), la comparación por línea (`compras/comparacion_por_linea.py`, ADR 0034) y los pares de su barra (`compras/tabla_de_la_comparacion.py`) y «Tomar como SKU» (`compras/tomar_el_sku.py`), y el token del script del SAT (`compras/token_del_script.py`). |
| `almacen/` | Los almacenes y la obra o las obras que surte cada uno (`almacen/almacenes.py`, ADR 0038), con su catálogo en Administración (`almacen/views_almacenes.py`), el libro de movimientos (`almacen/libro.py`) con la existencia y el costo promedio de cada clave en cada almacén, lo que entró por cada obra, lo que usó y lo que tomó de más (`almacen/entre_obras.py`), y las unidades de compra (`almacen/unidades.py`). |
| `almacen/` (cont.) | Las unidades de compra son de la clave, compartidas entre obras (ADR 0019): el catálogo de unidades (`NombreDeUnidad`, su página `almacen:catalogo` en General), la corrección de factor que propone compras y autoriza el administrador, y la unidad por omisión con que arranca cada captura (`UnidadPorOmision`). La ventana «Otra unidad…» es un componente del almacén (`almacen/_selector_de_unidad.html`, `almacen/_ventana_de_unidad.html`, sus rutas JSON en `almacen/views_unidades.py` y el enlace sin JavaScript en `almacen/otra_unidad.py`). |
| `avance/` | Capturas de avance por partida de control y lote (con el maistro mayor en lo que no es de un contratista), porcentajes y saldo inicial de avance. El avance es un % entero que se captura en % o en la cantidad de la medida del avance de la partida (ADR 0031): la conversión vive en `avance/reglas.py`, y el navegador la repite para el % en vivo (`static/js/avance-en-vivo.js`). La hoja de avance de un lote (`avance/hoja.py`) se captura en una rejilla que registra todo en un solo envío (`avance/rejilla.py`). |
| `cobro/` | Cobro al cliente: contratos con sus lotes, anticipos, apoyo complementario, convenios modificatorios, firmantes y planos de conjunto; el catálogo del contrato con sus conceptos ligados a posiciones y sus unidades de conteo terminadas; el borrador de estimación al cliente (unidades estimables, conceptos a mano, fotos) y su carátula (sus fotos, JPEG, PNG o WebP, y sus planos, PNG o PDF, los abre `compras.imagenes.abrir`; lo que no abre sale en el PDF como ilegible); emitir (PDF definitivo guardado), cancelar y el historial del contrato. Apagado de momento, con el programa de entregas: lo enciende `COBRO_AL_CLIENTE` (ver «Variables de entorno»). |
| `subcontratos/` | Contratos con contratistas (subcontratos y destajos): alcance por posición, anticipos, saldos a la fecha de alta, autorización y cambios al contrato (`subcontratos/contratos.py`); qué partida × lote es de qué contratista (`subcontratos/alcance.py`, la fuente de alcance de `avance`); la estimación de subcontrato con su borrador calculado, envío y autorización, que solo vale para lo que la pantalla mostraba (`subcontratos/estimaciones.py`, con la huella con clave de `cuentas/huella.py`), y su carátula con IVA, retenciones al contratista y devoluciones de retención (`subcontratos/caratula.py`); la aritmética de lo retenido a los contratistas de varias obras (`subcontratos/retenido.py`), cuya pantalla está en Pagos. |
| `programa/` | El programa (corte 5): la aritmética de la semana de la obra (`programa/semanas.py`: la semana de una fecha, las 5 visibles y cuál está congelada); las actividades programadas (`programa/actividades.py`) con sus reglas en un solo lugar (`programa/reglas.py`), la hoja por lote y «Programar en varios lotes» (`programa/varios_lotes.py`: varias partidas, cada una a su paso, en la misma semana y en los lotes marcados, con un solo guardado); y el aviso diario de obra sin programa (`programa/avisos.py`, comando `avisar_sin_programa`). |
| `programa/` (cont.) | El cumplimiento semanal, calculado al vuelo desde las capturas de avance (`programa/cumplimiento.py`: cumplidas / programadas por lote, presupuesto y obra en una semana congelada), y la reprogramación sugerida de lo no cumplido en la hoja del lote (`programa/sugerencia.py`), que se acepta de golpe o se descarta. Con el saldo inicial de avance de la obra abierto (`programa/reglas.py`, `avance_conocido`), el programa lee el avance en 0 y lo avisa, la requisición propuesta no se genera y ninguna semana tiene cumplimiento ni sugerencia hasta el cierre. |
| `programa/` (cont.) | El programa de entregas por contrato (`programa/entregas.py`): la fecha comprometida de cada lote con su historial, la entrega con la fecha del acta, el semáforo y la leyenda de entregas para imprimir. Un lote con fecha o entrega ya no sale del contrato (lo registra `programa` en `cobro/contratos.py`). |
| `nomina/` | La mano de obra propia (corte 7, ADR 0015): la pantalla de maistros mayores (alta, edición, baja lógica y obras) con «mantener los maistros», que de cada uno solo nombra las obras donde quien la abre los mantiene: el nombre, la categoría y la baja de uno que está en varias obras los cambia quien los mantiene en todas, quien los mantiene en parte solo lo pone o lo quita en las suyas, y su ficha dice quién lo cambió al último; la nómina semanal, un monto por obra, maistro y semana de la obra guardado en masa (`nomina/semanal.py`), y la nómina previa de la obra (`nomina/previa.py`), sin estados ni autorización. El valor ganado de mano de obra se calcula al consultar, por semana y maistro, con la versión vigente (`nomina/valor_ganado.py`: importe de mano de obra de Opus sin `(%)mo` a salario base, y al lado a salario real, × incremento de paso, redondeado a centavos una vez por semana y maistro, no por captura; si a alguna versión vigente de la obra le falta el salario base de alguna categoría (`vigente.les_falta_el_salario_base`), toda la obra va a salario real; lo capturado sin maistro cuenta «sin maistro» si no lleva la marca de un contratista (`de_contratista`, que la captura guarda si la partida × lote era de uno al capturar); el saldo inicial, que no la lleva, cuenta si la partida × lote no es hoy de un contratista), y la pantalla de pagado contra ganado lo compara con lo pagado (`nomina/comparacion.py`: semanas, acumulados por maistro, total de la obra y nómina previa contra el saldo inicial, la diferencia contra el ganado a salario base, o a salario real con un aviso que dice de cada presupuesto al que le falta el salario base su causa: se publicó antes de que el importador leyera salarios, o a tal categoría le falta el salario en Opus; el ganado y la diferencia piden «ver costos»). Una obra con nóminas semanales ya no cambia los días de su semana (lo registra `nomina` en `obras/ficha.py`). Las cuotas de mano de obra (`nomina/cuotas.py`, spec #36): lo pagado en un mes de IMSS, de Infonavit y de impuesto sobre nómina por obra, ya repartido entre obras, guardado en masa por obra y mes como la nómina semanal; cuentan en el costo real de mano de obra desde el último día de su mes. |
| `pagos/` | Pagos, de General (spec #35): lo por pagar de todas las obras donde el usuario tiene «Ver pagos» o «Registrar pagos» y además ve costos (`pagos/acceso.py`). `pagos/lo_por_pagar.py` lo junta con los filtros de empresa y de obra: un renglón por cada factura con saldo y uno por lo por facturar de cada pedido con folio y vigente, leídos de `compras.por_pagar`, y uno por cada estimación de subcontrato autorizada con saldo y cada anticipo al contratista que cuenta con saldo, de `subcontratos.pagos`; cada renglón con su fecha de vencimiento, su fecha programada, su proximidad (vencido, esta semana, la próxima o después) y el monto que propone la página donde se registra su pago; aparte, lo a favor de cada pedido y de cada contrato, también el de un pedido cancelado con pagos. Las fechas de cada documento y moverlas, en `pagos/fechas.py`. «Registrar pago» de una empresa a un proveedor (spec #172, `pagos/registrar_pago.py`, con su formulario en `pagos/forms.py`): sus documentos con saldo en las obras donde quien paga registra pagos, los que llegan marcados y su captura, que registra `compras.pagos.registrar_transferencia`; se registra una sola vez (ADR 0032). `pagos/lo_retenido.py` lee lo retenido a los contratistas de esas obras (`subcontratos.retenido`) con los mismos filtros; el filtro de empresa (`pagos/filtro.py`) ofrece las empresas con algo por pagar, pagado o retenido, y «Sin empresa» si algún contrato con contratista de esas obras aún no la tiene; pedir en la dirección una obra que el filtro no ofrece da 404, como una que no existe, y con una empresa que no ofrece la pantalla se abre sin ese filtro y lo dice (el Excel del reporte lleva a su pantalla). El reporte de pagos de una semana o una quincena (`pagos/reporte.py`) y su Excel (`pagos/excel.py`). |
| `pagos/` (cont.) | Los gastos indirectos de cada obra (spec #36), su único modelo (`GastoIndirecto`): lo que contabilidad carga a la bolsa de indirectos sin pasar por un pedido, ya pagado y sin IVA, así que no son por pagar; los captura, corrige y quita quien registra pagos en la obra (`pagos/gastos_indirectos.py`); la captura se registra una sola vez (ADR 0032). La bolsa de indirectos de una obra (`pagos/bolsa_de_indirectos.py`, ADR 0030): su total (el % de la obra sobre su importe de Opus sin la bolsa de la obra), lo cargado (lo recibido de los artículos de indirectos, menos lo devuelto, y los gastos indirectos, todo sin IVA), lo disponible, lo cargado a una fecha para el reporte de costo y el aviso de rebase, que revisa también cada recepción (`compras.recepciones.TRAS_RECIBIR`) y liga a la consulta que `reportes` le registra al arrancar. |
| `reportes/` | El reporte de costo de cada obra (corte 8, ADR 0016), sin modelos: todo se calcula al consultar con la versión vigente, sin IVA y acumulado a la fecha que elige quien consulta («Acumulado al»; `reportes/costo.py`), con las notas de pantalla y Excel en `reportes/notas.py`. La vista de la obra compara por tipo de insumo (materiales y equipo, mano de obra, subcontrato) el presupuesto de las partidas de control, el presupuesto ganado (importe de Opus × paso validado) y el costo real (el consumo del almacén; las compras previas, sin lo que de ellas seguía en el almacén al hacer el inventario inicial, que cuenta cuando sale; la nómina previa, las semanales y las cuotas de mano de obra; el devengado de contratistas con lo ya estimado), con la bolsa, el renglón «Indirectos» (el total de la bolsa de indirectos, sin ganado, contra lo cargado a ella a la fecha), lo que no cubre ninguna partida y el cuadre del almacén (comprado + compras previas + traspasos + ajustes − en almacén = consumido, con lo consumido calculado aparte: el consumo y las compras previas; el sobrante que se les descuenta sale de los ajustes). Si la obra comparte almacén, el cuadre es el de todas las obras que surte (`almacen.libro.consumido` suma lo consumido de cada una), solo para quien ve costos en todas, y a su lado va Material entre obras (`almacen/entre_obras.py`: por insumo y obra, cuánto entró, cuánto usó y cuánto tomó), con los renglones de las obras donde los ve quien consulta; quien no ve el cuadre lee aparte lo pagado de los pedidos de la obra. Cada app dueña da su parte a una fecha: `almacen.libro.consumo` (por imputación) y `almacen.libro.consumo_por_dia` (el de la vista por semana, por día, en una lectura), `almacen.libro.cuadre` (las demás cifras del cuadre), `compras.recepciones.valuado`, `compras.previas.importes_de`, `subcontratos.devengado`, `nomina.semanal.por_semana`, `nomina.previa.monto_al`, `nomina.cuotas.por_ultimo_dia`, `pagos.bolsa_de_indirectos.cargado_al`. Lo ve quien tiene «ver reportes» y «ver costos». El reporte de la bolsa (`reportes/de_la_bolsa.py`) dice su total por presupuesto e insumo, lo comprometido y lo disponible de hoy, y lo recibido a una fecha y por semana de la obra; lo ve quien tiene «ver la bolsa». La consulta de la bolsa de indirectos de una obra (la vista `indirectos`, spec #36), sin Excel: su total, lo cargado y lo disponible, sus gastos y sus artículos con lo pedido y lo recibido; la abre quien abre el reporte de costo de la obra. El de ahorro de compra (`reportes/ahorro_de_compra.py`, spec #2) suma por pedido y por insumo el ahorro de compra de los pedidos emitidos o cerrados de la obra, con su Excel; lo ve quien tiene «ver costos» y además «ver reportes» o «ver la bolsa» (de serie, dirección, control de obra, contabilidad y compras; residente no). «Por pagar a contratistas», de General (`reportes/por_pagar.py`, su PDF con ReportLab en `reportes/pdf_por_pagar.py` y sus pantallas en `reportes/views_por_pagar.py`), lleva por obra lo que hay que pagarles a los contratistas en una semana de lunes a domingo, desde los saldos de `subcontratos.pagos`; lo ve quien abre los pagos de un contrato y ve costos en la obra. |
| `archivos/` | Fotos, planos y firmas en el bucket (R2) con subida directa firmada; cada quien pide su formato (`FOTOS`, `PLANOS`, `FIRMAS`; el del logo de la empresa, `LOGOS`, vive en `compras.empresas`). El servidor guarda además los PDF emitidos y los XML de las facturas. `archivos/zips.py` abre los ZIP que alguien sube, con hasta 1,000 entradas, contadas antes de abrirlo, y todas sin comprimir o con deflate, y `archivos/xlsx.py` lee una hoja de un libro de Excel que alguien sube sin armar el libro: solo las partes que hacen falta, cada una una vez. No es app de Django ni capa: no conoce a ninguna. |
| `cfdi/` | El CFDI 4.0 de los proveedores: el lector (`cfdi/lector.py`) da, de los bytes de un XML, el comprobante con sus conceptos, sus relacionados y los documentos que paga, o el motivo del rechazo; la consulta de su estatus en el SAT (`cfdi/estatus.py`), con el cliente SOAP de verdad (`cfdi/soap.py`) y su doble para las pruebas (`cfdi/memoria.py`). No importa Django ni otro paquete del repo: lo usa también el script local de descarga (lo vigila `tests/test_arquitectura.py`). |
| `templates/` | `base.html` (mobile-first), `inicio.html` y los parciales que comparten varias apps (`_banda_de_grupo.html`, `_filtro_de_lotes.html`, `_paginas.html`, `_sin_partidas.html`…). Las de cada app van en `<app>/templates/<app>/`. |
| `static/` | CSS propio, HTMX 2.0.11 servido localmente (sin CDN), el JS de la foto de la remisión y `js/adjunto.js`, que sube tal cual al bucket los planos de conjunto y las imágenes de firma del contrato, el logo de la empresa y la firma de autorización de la obra. `js/uso-del-cfdi.js` pasa el uso del CFDI al habitual de la empresa elegida, en el pedido y en la solicitud de cotización. En el pedido nuevo, `js/pedido-por-insumo.js` muestra un insumo a la vez y sigue lo escrito en la lista y en la tabla de lotes, `js/total-del-insumo.js` reparte el total de cada insumo entre sus partidas en el orden del reparto (uno por encima del «Máx» se queda como se escribió y muestra el motivo del excedente) y `js/total-del-pedido.js` lleva los importes y el total con IVA (cada renglón de pedido redondeado al centavo en enteros, sin el error del flotante, como el pedido), con el ajuste de IVA de todo el pedido; la lista, la tabla de lotes y el total con IVA se recalculan una vez por turno (`js/una-vez-por-turno.js`), no una por cada partida que rellena el total. Los tres leen de `js/lo-que-se-pide.js` lo que se pediría de cada renglón, con la misma cuenta que hace el servidor al recibirlo: con un total por encima del «Máx», la lista, la tabla de lotes, los importes y el total con IVA cuentan el excedente del pedido antes de enviar, y la partida que se pone en cero a mano queda fuera del reparto del total. En el pedido nuevo y en el creado, `js/lote-del-insumo.js` elige el lote de la tabla de partidas de cada insumo sin recargar. `js/otra-unidad.js` abre la ventana «Otra unidad…», y al cambiar de unidad le piden al almacén la conversión de lo escrito (el navegador no hace cuentas) `js/capturas.js` (en las capturas, una cantidad por petición) y, con `js/convertir-cantidades.js` (todos los campos del insumo en una sola petición), `js/unidad-al-editar.js` (en «Editar cantidades» de la requisición), `js/agregar-por-insumo-unidad.js` (en las cantidades de «Agregar por insumo») y `js/salida-por-concepto.js` (en la salida del almacén por partida y lote, donde también la existencia y «Le toca» se leen en la unidad elegida); en todas, mientras convierte, junto al selector se lee «Convirtiendo las cantidades…» y el formulario no se envía. En la revisión antes de publicar, `js/version-base.js` hace que el encabezado «Versión base de «…»» diga el nombre que se escribe (vacío, el del proyecto en Opus). En la requisición, sin enviar o enviada, `js/por-insumo.js` filtra la lista de insumos; sin enviar, `js/editar-cantidades.js` lleva el resumen en vivo de la edición y cambia de lote sin perder lo escrito. En «Agregar por insumo», `js/agregar-por-insumo.js` filtra y cuenta los insumos, `js/agregar-por-insumo-lotes.js` marca los lotes por grupo (con «Fuera de los lotes», que cuenta como un lote) y `js/agregar-por-insumo-ayudas.js` llena las celdas con lo que falta, suma en vivo, muestra el motivo, avisa al rebasar el saldo de la obra (en el insumo con compras previas sin partida) y manda solo las celdas llenas. `js/cantidad-escrita.js` lee una cantidad escrita como el servidor (la coma de miles solo en grupos de tres, la regla de `almacen.cifras.sin_coma_de_miles`, y el signo y el exponente como `Decimal`) para la suma en vivo de esas celdas y el resumen de «Editar cantidades»; los tres scripts del pedido nuevo (la lista, la tabla de lotes, el total del insumo, los importes y lo que viaja al enviar) la leen como su campo decimal, sin la coma de miles ni lo negativo (`cantidadNoNegativa`). `js/imprimir.js` abre el diálogo de imprimir al cargar la hoja de impresión de la explosión de insumos. `js/recargar-al-elegir.js`, que `templates/base.html` carga en todas las páginas, envía el formulario marcado con `data-recargar-al-elegir` al cambiar uno de sus selectores (y oculta su botón si todo lo que muestra son selectores) y guarda en `sessionStorage`, para la página que sigue, lo capturado en los demás formularios; de una captura que volvió con su error y lleva `data-trae-lo-mandado`, guarda todo lo que trae, cambiado o no; con `data-preguntar-al-elegir`, el selector pregunta antes en la emergente de la pantalla si hay cambios sin guardar; con `data-conserva-lo-capturado` en una liga de un formulario («Dar de alta otro proveedor», a media cotización), lo capturado en él vuelve al regresar de esa pantalla. `js/rueda-y-flechas.js`, también en todas, impide que la rueda del ratón o las flechas cambien la cifra del campo de número en que quedó el cursor. |
| `tests/` | Pruebas que no son de una app, como la de arquitectura. Las de cada app van en `<app>/tests/`. Aquí van también las ayudas que comparten: `tests/elementos.py` recorta el elemento que la prueba vigila (y lee los mensajes de la página con su nivel, `mensajes_con_su_nivel`) y `tests/envio.py` da lo que manda un formulario sin JavaScript, leído de su HTML, para enviar lo que la pantalla pinta y contarlo contra el tope de campos por envío (`envio_al_abrir` abre la pantalla y lee lo que manda su formulario protegido, token incluido, con el par del botón que se pulsa si se le dice cuál; `a_donde_envia` dice a dónde lo manda cada botón, y falla si no es de envío). `tests/enviar_una_vez.py` junta las pantallas protegidas contra el doble envío que cada app declara en `<app>/tests/pantallas_protegidas.py`, para su guarda. `tests/bucket_en_el_navegador.py` lleva el bucket de fotos en memoria al navegador, para las pruebas que suben fotos. `tests/partes.py` reparte la suite en las partes del CI (`--parte K/N`). `tests/recorrido.py` es el recorrido común de las guardas que leen todo el repo: poda al bajar lo oculto (`.claude`, `.venv`, `.git`) y `node_modules` (lo vigila `tests/test_recorrido.py`). `tests/enviados.py` da lo que el navegador manda donde va un pk y no es uno («²», «abc», 4,301 cifras, un pk que no existe), y las fechas y las cifras que ninguna pantalla acepta, para las pruebas de pantalla. `tests/en_bash.py` y `tests/en_powershell.py` corren un guion de `scripts/`, o una función suelta, con dobles de los programas que llama. |
| `respaldos/` | Respaldo nocturno con `pg_dump` a R2 y su imagen de Docker. No depende de Django. |
| `sat/` | El script de facturas del SAT ([ADR 0025](docs/adr/0025-la-efirma-no-sale-del-equipo-del-administrador.md)): la corrida de madrugada (`sat/corrida.py`: descarga, subida y estado para el aviso), «revisar la instalación» (`sat/revision.py`) y «recordar» (`sat/aviso.py`, solo con la biblioteca estándar: lo vigila `tests/test_recordar_sin_el_nucleo.py`), con el SAT, la e.firma y la app por interfaces y sus implementaciones de verdad en `sat/servicios.py`; lo que deja en su carpeta lo escribe `sat/en_disco.py`, entero o nada. No es app de Django ni importa Django o las apps, solo `cfdi` (lo vigila `tests/test_arquitectura.py`): ver «Script de facturas del SAT». |
| `scripts/` | `asistente-despliegue.sh`: los pasos manuales del despliegue en Render y Cloudflare. `asistente-sat.sh`, con sus pasos de Windows en `asistente-sat.ps1`: la instalación del script de facturas del SAT. `restaurar-respaldo.sh`: restaurar un respaldo en Render. `medir_pantallas.py`: mide pantallas y guardados contra una copia local de la base (tiempo, consultas, árboles y lecturas de todas las partidas vigentes, y los KB de la página) y no deja nada escrito; su uso, en su docstring. `sembrar_facturas_para_medir.py`: siembra una base local vacía `medir_…` con muchas facturas, para medir las listas de General › Facturas. `postgres-de-pruebas.ps1`: el Postgres nativo de las pruebas (ver «El Postgres de las pruebas»). `ci_local.py`: los pasos del CI en la máquina local, con `-n 8`. `preparar-s3-local.py`: el bucket de fotos en el S3 local (ver «Fotos»). `exportar_diagramas.py`: exporta los diagramas de `docs/diagramas/fuentes/` a SVG, PNG y PDF. `reporte_de_arquitectura.py`: el HTML de una revisión de arquitectura (`docs/agents/revision-de-arquitectura.md`). `guia/`: la guía visual para dirección (la skill `actualizar-guia`; su `README.md`). |

### Dependencias en un solo sentido

`cuentas` → `obras` → `presupuesto` → `almacen` → `compras` → `avance` → `cobro` → `subcontratos` →
`programa` → `nomina` → `pagos` → `reportes`: cada app solo depende de las anteriores. `almacen` va antes que `compras` (#40): lleva el libro de movimientos y no conoce a
compras; la recepción, que vive en compras, le registra las entradas con una referencia a su
origen. Las **unidades de compra** también viven en `almacen` (#44): las usan compras y las
pantallas del almacén (existencias, salidas, conteos), y el almacén no puede preguntarle a
compras. `tests/test_arquitectura.py` falla si, por ejemplo, `obras` importa de `compras`.
Cuenta como dependencia un `import`, un `get_model("app", ...)`, un `{% extends %}` o
`{% include %}` de una plantilla de otra app, un `{% url %}` a una ruta de otra app y una relación
de modelo. Si algo de una app de abajo
necesita reaccionar a una de arriba, la de arriba llama a la de abajo (o se usa una señal
definida abajo), nunca al revés.

### Convenciones

- Toda vista pide sesión (`cuentas.middleware.SesionObligatoria`); las públicas llevan
  `@login_not_required`. Si la sesión terminó, al entrar se regresa a la página donde se estaba, no a
  la ruta del botón; a lo que pide HTMX le contesta `HX-Redirect`.
- Permisos ([ADR 0002](docs/adr/0002-permisos-configurables-con-tope-para-externos.md)): toda vista
  pregunta a `cuentas.permisos` con una acción de `cuentas.acciones.Accion`:
  `exigir(request.user, accion, obra)` (403 sin permiso), `puede(...)` para decidir qué se
  muestra y `filtrar(usuario, accion, consulta, campo="obra")` para listas. Nadie más lee roles
  ni `es_administrador` (lo vigila `tests/test_pregunta_unica.py`). Los montos que el usuario no
  debe ver no se pasan a la plantilla, y cada pantalla con montos lleva su prueba con
  `cuentas.tests.montos.muestra_monto`.
- La Content Security Policy no permite scripts ni estilos en línea, ni `hx-on`/`eval` de HTMX:
  JS y CSS van en `static/` (que ninguna plantilla lleve `hx-on` lo vigila
  `tests/test_htmx_solo_donde_se_usa.py`). El token CSRF ya viaja en cada petición de HTMX (`hx-headers` en
  `base.html`).
- HTMX se carga solo en la pantalla que usa `hx-*` (son 52 KB que el celular descargaría por nada;
  lo vigila `tests/test_htmx_solo_donde_se_usa.py`): hoy, la pestaña «Pedidos por facturar» de la
  bandeja, solo con un pedido elegido (su barra de lo marcado), que lo incluye ella misma con
  `defer`, como los demás scripts de página, y no `base.html`. La regla
  de «petición en curso» (`.htmx-request .boton { opacity: 0.7; cursor: progress }`, en
  `app.css`) pinta los botones del formulario que espera su respuesta.
- Un selector que solo cambia lo que la pantalla muestra se envía solo: su formulario lleva la
  marca `data-recargar-al-elegir` y nada más (DESIGN.md, «Selectores que recargan»). La captura
  de la misma pantalla que vuelve con su error lleva `data-trae-lo-mandado` en su formulario, solo
  cuando la plantilla pinta el error: cambiar el selector conserva lo que se mandó.
- El entero que manda el navegador (un pk en la dirección, en un campo o en el nombre de un campo,
  y también el paso del programa o el número de versión) se lee con `cuentas.enviados`:
  `entero(valor)` da el entero o `None` si no son dígitos ASCII que quepan en un pk, y
  `elegido(consulta, valor)` el registro de la consulta con ese pk, o `None`. Cada vista decide qué
  contesta con `None` (404, ignorarlo o su mensaje). `isdigit` seguido de `int` daba error 500 con
  «²» o con 4,301 cifras (lo vigila `tests/test_un_solo_lector_de_lo_enviado.py`).
- Lo demás que una vista lee sin un formulario de Django va por el mismo módulo: `texto(valor)` (una
  búsqueda, un motivo, un nombre) quita el carácter nulo, que la base no acepta; `fecha(valor)` da la
  fecha, de 2000 a 2100, y `decimal(valor, columna)` la cifra redondeada a los decimales de esa
  columna, si cabe en ella, o `None`. Lo vigila la misma prueba.
- Toda fecha de un formulario de Django es un `cuentas.campos.CampoDeFecha`, del mismo rango (2000 a
  2100) y con el calendario del navegador; en un `ModelForm`, por su `field_classes`. El calendario
  lleva ese rango (`min` y `max`), y el navegador dice que el año no es antes de enviar; la entrada
  de fecha escrita a mano en una plantilla lo toma de `{% primer_dia %}` y `{% ultimo_dia %}`
  (`de_la_pantalla`), o lleva un `max` más temprano. Lo vigila
  `tests/test_un_solo_campo_de_fecha.py`.
- Un formulario que registra existencia o dinero se protege contra el doble envío con el registro
  común de `cuentas.doble_envio` (ADR 0032): su token nace al abrirlo, la pantalla pregunta si ya
  se envió y la operación lo aparta dentro de su transacción. El segundo envío no registra nada y
  lleva a donde llevó el primero, con un mensaje informativo. Lo llevan doce formularios: la salida
  del almacén a una partida y a varios conceptos, la devolución al almacén, el envío de un
  traspaso, la compra previa nueva, el pedido nuevo, Recibir, la devolución a proveedor, «Registrar
  pago», los pagos de un contrato, la captura del gasto indirecto y ligar facturas al pedido (cada
  app declara los suyos en
  `<app>/tests/pantallas_protegidas.py`). La marca de enviar una vez
  (`data-enviar-una-vez`, que deshabilita el botón y, sin conexión, no envía y lo dice) va solo
  con el campo del registro (lo vigila `tests/test_un_solo_registro_del_doble_envio.py`). Los
  pasos, en la receta «Proteger un formulario contra el doble envío» de
  `docs/agents/recetas.md`.
- `--fail-on-template-vars`: una variable inexistente en una plantilla hace fallar la prueba.

## Despliegue y respaldos

`obra.example.com` corre en Render (región Ohio) según [`render.yaml`](render.yaml): el servicio
web con gunicorn (`gunicorn.conf.py`) y WhiteNoise, el Postgres 16, el cron job del respaldo
nocturno a Cloudflare R2 y el del aviso diario de obra sin programa (06:00 en Ciudad de México,
`manage.py avisar_sin_programa`). Cada commit de `main` se despliega solo cuando pasa el CI, y las
migraciones corren antes de arrancar (`preDeployCommand`).

El web atiende con hilos (`gunicorn.conf.py`): Render le pone un solo proceso y, de uno en uno, una
subida que esperaba al SAT dejaba sin contestar el health check. Con hilos gunicorn ya no corta una
petición lenta, así que lo hace la app: pasado un minuto no escribe nada más en la base ni confirma
lo que escribió (`config.cortes`). Cada espera trae además su tope: el SAT y el bucket, el suyo (y
a lo más dos esperan al SAT a la vez); Postgres, 5 s para
conectar y 60 s por consulta; quien se queda a media petición, 10 s sin mandar nada. Ese tope no ve la pausa de quien llega por
Cloudflare, que junta el cuerpo antes de pasarlo: el 21 dic 2026 un envío de 44 s con una pausa de
12 s llegó junto a gunicorn (888 ms en su bitácora). En 512 MB, lo
pesado (subir XML, leer las compras previas, subir o revisar un presupuesto, armar el PDF de una
estimación) corre de uno en uno (`archivos.turno`): quien no alcanza turno recibe un 503 y lo
vuelve a intentar (el script del SAT, en su corrida siguiente).

- **Primera vez:** `bash scripts/asistente-despliegue.sh` guía al administrador por R2, Render,
  el DNS de Cloudflare, el primer usuario, el primer respaldo y la prueba de restauración.
- **Alerta de gasto de 5 USD en Cloudflare:** Manage Account › Billing › Billable Usage › Create
  budget alert, con umbral de 5 USD al mes y el correo del administrador (asistente, etapa 2). Solo
  avisa, una vez por periodo. Si el panel no la ofrece, cada trimestre, con la prueba de restauración
  (`docs/respaldos.md`, sección A), revisa Billable Usage y el tamaño de la carpeta `fotos/`.
- **Respaldos y cómo restaurar:** [`docs/respaldos.md`](docs/respaldos.md).
- **Validar `render.yaml`:**
  `uvx check-jsonschema --schemafile https://render.com/schema/render.yaml.json render.yaml`.
- **Probar el aviso de obra sin programa en local:** `uv run python manage.py
  avisar_sin_programa` contra la base de Docker (la del `.env`). Correrlo dos veces el mismo día
  deja un solo aviso sin leer por usuario.
- **Probar el respaldo en local** contra un S3 en Docker: construye
  `docker build -t control-obra-v2-respaldo respaldos` y córrelo en la red
  `control-obra-v2_default` con `PG*`, `R2_ENDPOINT_URL` y `R2_RESPALDOS_*` apuntando al
  Postgres y al S3 locales.
- **Restaurar en Render** un respaldo sobre una base con un esquema más nuevo:
  `scripts/restaurar-respaldo.sh` (pide la dirección de la base sin mostrarla, comprueba que la
  huella del archivo sea la de un respaldo que registró el cron, guarda fuera del repo una copia de
  lo que hay, vacía la base, restaura en una transacción, conservando el registro de huellas, y
  migra; ver `docs/respaldos.md`, sección C). Los `*.dump` están en `.gitignore`.

## Variables de entorno

En local se leen del `.env` del worktree; las del ambiente ganan.

| Variable | Por defecto | Uso |
|---|---|---|
| `DEBUG` | apagado | `1` en local. |
| `RENDER` | vacía | La define Render: activa HTTPS obligatorio, HSTS, cookies seguras y WhiteNoise. |
| `SECRET_KEY` | una insegura | Obligatoria en Render (`RENDER` definido). |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Separadas por comas. Se le suma `RENDER_EXTERNAL_HOSTNAME`, que define Render. |
| `POSTGRES_DB` | `control_obra` | `co_t<n>` en cada worktree. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | `control_obra` | |
| `POSTGRES_HOST`, `POSTGRES_PORT` | `127.0.0.1`, `5432` | `127.0.0.1` y no `localhost`, que en Windows prueba IPv6. |
| `POSTGRES_PRUEBAS_PORT` | el de `POSTGRES_PORT` | Solo bajo pytest: `5433`, el Postgres nativo de las pruebas locales. El CI no la define. |
| `POSTGRES_PRUEBAS_USER`, `POSTGRES_PRUEBAS_PASSWORD` | los de `POSTGRES_USER` y `POSTGRES_PASSWORD` | Solo bajo pytest: el usuario de las pruebas locales (`control_obra_pruebas`, sin superusuario) y su clave. Las escribe `scripts/postgres-de-pruebas.ps1 env`; vacías cuentan como ausentes. El CI no las define. |
| `PROXIES_DE_CONFIANZA` | `0` | Proxies delante de la app, para leer la IP real de `X-Forwarded-For`. Vacía es como no tenerla; con algo que no es un número nada arranca, tampoco el build (`config/settings.py`). En Render el web no arranca si falta o es menor que 1 (`gunicorn.conf.py`); hoy es `2`. |
| `COBRO_AL_CLIENTE` | apagado | El interruptor «Cobro al cliente» (#487): `1` enciende los contratos con el cliente, sus estimaciones, los firmantes y el programa de entregas. Apagado, sus ligas no salen y sus pantallas responden 404; lo capturado se queda guardado (`config/interruptores.py`). `render.yaml` no lo define: en Render se enciende agregándolo en el panel del servicio. Las pruebas corren encendidas (`conftest.py`). |
| `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | vacías | Cloudflare R2 de las fotos (`archivos`, bucket `control-obra`): la llave del web, que solo alcanza ese bucket. En local, el S3 de Docker (ver «Fotos»); nunca credenciales reales. |
| `R2_RESPALDOS_ACCESS_KEY_ID`, `R2_RESPALDOS_SECRET_ACCESS_KEY`, `R2_RESPALDOS_BUCKET` | vacías | Solo el cron de respaldos (`respaldos/r2.py`, con `R2_ENDPOINT_URL`): otra llave, que solo alcanza el bucket de respaldos ([`docs/respaldos.md`](docs/respaldos.md)). |
| `MSSQL_SA_PASSWORD` | — | Importador de Opus: contraseña de `sa` del SQL Server de Docker. |
| `MSSQL_PID`, `MSSQL_ACCEPT_EULA` | `Developer`, vacía | Importador: edición y licencia al crear el contenedor (`Y` para aceptarla). |
| `OPUS_MSSQL_CONTENEDOR`, `OPUS_MSSQL_PUERTO` | `control-obra-v2-mssql`, `14330` | Importador: contenedor y puerto local de SQL Server. |
