# Respaldos y restauración

La base de `obra.example.com` tiene dos capas de respaldo ([ADR 0004](adr/0004-stack-hosting-y-autenticacion.md)):

| Capa | Dónde | Cuánto se guarda | Para qué |
|---|---|---|---|
| PITR de Render | Dentro de Render | Cualquier minuto de los últimos 3 días | Un error reciente: pierde lo menos posible. |
| `pg_dump` nocturno | Bucket `control-obra-respaldos` de Cloudflare R2, carpetas `diarios/` y `mensuales/` | Los diarios 30 días y el primero de cada mes 365 días | Algo de hace más de 3 días, o que Render no responda. |

Las fotos (bucket `control-obra`, prefijo `fotos/`) no se borran nunca y no tienen respaldo
aparte. El bucket de las fotos es el de siempre y no se renombra; antes los respaldos iban en él,
con prefijo `respaldos/`: esos respaldos viejos se pueden borrar a mano (panel de Cloudflare →
**R2 Object Storage** → `control-obra` → carpeta `respaldos/` → **Delete**) una vez que
`control-obra-respaldos` tenga los suyos. No toques la carpeta `fotos/`.

## Cómo funciona el respaldo nocturno

- El cron job `control-obra-respaldo` de Render (`render.yaml`) corre todos los días a las 03:00
  de Ciudad de México (09:00 UTC) con la imagen de `respaldos/Dockerfile`: `pg_dump` 16 y
  `respaldos/r2.py`.
- Cada respaldo es un archivo de `pg_dump --format=custom` llamado
  `diarios/control-obra-AAAA-MM-DDTHHMMSSZ.dump`, con la hora en UTC. El primero de cada mes se
  sube además, igual, a `mensuales/`.
- Antes de subirlo se comprueba que `pg_restore` lo puede leer.
- El cron nunca borra. La retención la aplica R2 con las reglas del bucket (abajo).
- Si una corrida falla, Render la marca como fallida y avisa por correo (asistente, etapa
  «Avisos»). La salida está en el panel: `control-obra-respaldo` → **Logs**.
- Para respaldar a mano (antes de algo delicado): `control-obra-respaldo` → **Trigger Run**.

## Llaves y reglas de R2

El web y los respaldos usan buckets y llaves distintos, para que comprometer una llave no exponga
lo de la otra. Las crea el asistente de despliegue (`scripts/asistente-despliegue.sh`, etapas 2 y
3); solo viven en el panel de Render, nunca en el repo ni en un `.env`.

| Llave en R2 | Permiso | Bucket | Variables en Render |
|---|---|---|---|
| `control-obra-web` | Object Read & Write | solo `control-obra` (fotos) | `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` de `control-obra` |
| `control-obra-respaldos` | Object Read & Write | solo `control-obra-respaldos` | `R2_RESPALDOS_ACCESS_KEY_ID`, `R2_RESPALDOS_SECRET_ACCESS_KEY` de `control-obra-respaldo` |

R2 no tiene un permiso que escriba sin poder borrar, así que el bucket de respaldos lleva dos
juegos de reglas (bucket → **Settings**):

- **Bucket lock rules** (candado de retención): `diarios/` 30 días y `mensuales/` 365 días.
  Mientras no vence, nadie puede borrar ni sobrescribir un respaldo, ni con la llave de respaldos.
- **Object lifecycle rules**: borrar `diarios/` a los 30 días y `mensuales/` a los 365. Si las
  dos reglas chocan, gana el candado.

Así, la llave del web no alcanza los respaldos, y la de respaldos puede leerlos y subir otros,
pero no borrar ni reemplazar los que hay. Para cambiar una llave: créala de nuevo en R2 con el
mismo permiso y bucket, pégala en **Environment** del servicio (**Save, rebuild, and deploy**) y
borra la vieja en R2.

## ¿Qué capa uso?

- **El daño ocurrió hace menos de 3 días** (se borró o se capturó mal algo): PITR, sección B.
- **El daño es más viejo, o Render perdió la base**: el respaldo de R2, sección C.
- **Solo quiero comprobar que los respaldos sirven**: sección A, cada trimestre.

Un respaldo siempre se restaura **sobre una base vacía** y luego se le aplican las migraciones:
si se despliega una versión después del respaldo, la base tiene un esquema más nuevo que el
respaldo, y restaurar encima (`pg_restore --clean`) truena o deja tablas que el respaldo no
conoce.

## A. Prueba trimestral: restaurar en local

No necesita credenciales de producción: el archivo se baja desde el panel de Cloudflare.

1. Panel de Cloudflare → **R2 Object Storage** → bucket `control-obra-respaldos` → carpeta
   `diarios/` → el respaldo más reciente → **Download**.
2. En Git Bash, desde la raíz del repo, con el Postgres de desarrollo arriba
   (`docker compose up -d --wait`):

   ```bash
   ARCHIVO=~/Downloads/control-obra-2026-10-15T090000Z.dump   # el que bajaste
   docker exec control-obra-v2-db dropdb -U control_obra --if-exists restaurada
   docker exec control-obra-v2-db createdb -U control_obra restaurada   # vacía
   docker exec -i control-obra-v2-db pg_restore -U control_obra --no-owner --no-privileges \
     --exit-on-error -d restaurada < "$ARCHIVO"
   POSTGRES_DB=restaurada uv run python manage.py migrate   # las del código de este checkout
   POSTGRES_DB=restaurada uv run python manage.py runserver 127.0.0.1:8099
   ```

3. Entra en <http://127.0.0.1:8099/> con tu usuario de stage y revisa que estén los datos de
   ayer.
4. Borra la copia, que tiene datos reales (`*.dump` está en `.gitignore`, pero no lo dejes en el
   equipo):

   ```bash
   docker exec control-obra-v2-db dropdb -U control_obra restaurada
   rm "$ARCHIVO"
   ```

## B. Recuperar con PITR (daño de los últimos 3 días)

PITR no sobrescribe la base: crea una instancia nueva con el estado de la hora que elijas. La app
sigue apuntando a `control-obra-db` (así lo fija `render.yaml`), así que el camino es copiar los
datos de la instancia recuperada a la original.

1. Panel de Render → `control-obra-db` → **Recovery** → **Point-in-Time Recovery** →
   **Restore Database**. Nombre: `control-obra-db-recuperada`; hora: justo antes del daño (no
   puede ser de los últimos 10 minutos). **Start Recovery** y espera a que quede **Available**.
2. Sigue la sección C desde el paso 2, con un cambio en el paso 4: el archivo sale de la
   instancia recuperada en vez de R2. Agrega tu IP también a `control-obra-db-recuperada` y:

   ```bash
   MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/trabajo" -w /trabajo postgres:16 \
     pg_dump --format=custom --file=pitr.dump "URL_EXTERNA_DE_LA_RECUPERADA"
   ARCHIVO=pitr.dump
   ```

3. Al terminar, borra `control-obra-db-recuperada` (en su **Settings**): cuesta lo mismo que la
   original mientras exista.

## C. Restaurar un respaldo de R2 en Render

Es la única vez que un equipo local toca la base de producción: la IP se quita al terminar y la
URL no se guarda en ningún archivo.

1. Baja el respaldo como en A.1 (de `diarios/` o, si es de hace más de 30 días, de
   `mensuales/`).
2. **Detén las escrituras.** Suspende `control-obra` y `control-obra-respaldo` (en la lista de
   servicios: marca los dos y elige **Suspend** en el menú de acciones).
3. **Abre la base a tu IP.** `control-obra-db` → **Info** → sección **Networking**: agrega tu IP
   pública con `/32` (la ves en <https://www.cloudflare.com/cdn-cgi/trace>, línea `ip=`). Copia
   la **External Database URL** (también está en el menú **Connect**).
4. **Guarda el estado actual**, por si hay que volver a él:

   ```bash
   URL="URL_EXTERNA_DE_CONTROL_OBRA_DB"   # solo en esta terminal
   MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/trabajo" -w /trabajo postgres:16 \
     pg_dump --format=custom --file=antes-de-restaurar.dump "$URL"
   ```

5. **Restaura y migra.** Desde un checkout de `main` al día (`git switch main && git pull`: las
   migraciones que se aplican son las de ese checkout y deben ser las del código que corre en
   Render):

   ```bash
   bash scripts/restaurar-respaldo.sh "$ARCHIVO" "$URL"
   ```

   Primero comprueba que psql y Django se conectan con la base (si no, no toca nada); la
   contraseña va por variable de entorno, no en la línea de comandos, y puede traer caracteres
   codificados en la URL (`%40` por `@`). Pide escribir el nombre de la base (`control_obra`)
   para seguir. Luego vacía la base y restaura el respaldo en una sola transacción (si algo
   falla, la base queda como estaba) y aplica las migraciones que le falten al respaldo. Si falla
   al migrar, no reanudes: la base ya tiene los datos del respaldo pero no el esquema del código.
   Corrige la causa y vuelve a correr el script (restaura y migra desde cero), o regresa al
   estado anterior con
   `bash scripts/restaurar-respaldo.sh antes-de-restaurar.dump "$URL"`.
6. **Reanuda.** Quita tu IP de **Networking** y reanuda los dos servicios (**Resume**).
7. Entra a <https://obra.example.com> y revisa los datos. Luego **Trigger Run** en
   `control-obra-respaldo` para tener un respaldo del estado restaurado.
8. Borra los archivos locales (`*.dump`) y cierra la terminal donde quedó `URL`.

### Cómo se comprobó

La receta se probó en local con Docker contra un Postgres 16 que imita al de Render (el usuario de
la app es dueño de la base, no superusuario): un respaldo tomado con `compras` dos migraciones
atrás se restauró sobre la misma base ya migrada y con datos posteriores. `pg_restore --clean`
truena (`cannot drop constraint cuentas_usuario_pkey … other objects depend on it`) y no restaura
nada; `scripts/restaurar-respaldo.sh` deja solo los datos del respaldo, aplica las dos migraciones
y `migrate --check` queda limpio. Un respaldo que falla a la mitad de la restauración deja la
base como estaba. También se probó con una contraseña con `@`, `:`, `/` y `%` (codificada en la
URL): psql y Django se conectan con ella y no aparece en los argumentos de ningún `docker run`.
