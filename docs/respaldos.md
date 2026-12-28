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
- Antes de subirlo se comprueba que `pg_restore` lo puede leer y se saca su huella (SHA-256). El
  Log dice `Respaldo subido: diarios/control-obra-….dump sha256=…`, y al terminar de subirlo el cron
  la registra en la tabla `respaldo_huella` de la propia base (nombre, huella y hora). La crea el
  cron, no Django; va en `public`, así que cada respaldo lleva las huellas de los anteriores. El
  diario y el mensual del mismo día son el mismo archivo: dos renglones con la misma huella.
- Solo cuenta como el mensual del mes uno que el cron registró, con fecha de este mes y no
  posterior a la corrida: otro archivo en `mensuales/` no frena el del mes. Si el cron no puede leer
  la tabla (la primera noche aún no existe), sube el mensual de todas formas: mejor uno de más,
  que el candado guarda 365 días, que un mes sin él.
- Si la clave de esa noche ya está ocupada en el bucket, sube con un sufijo al azar
  (`…T090007Z-3fa1c09b.dump`): el candado no deja sobrescribir la que hay.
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
pero no borrar ni reemplazar los que hay. Quien tenga la llave de respaldos lee todos los respaldos
(los datos de la base completa) y puede dejar en el bucket archivos que no hizo el cron. Por eso:

- **No se cifran.** Si se cifraran y se perdiera la llave del cifrado, se perderían todos los
  respaldos a la vez; ese riesgo pesa más que el de que se filtre la llave de R2, que solo vive en
  el panel de Render ([ADR 0004](adr/0004-stack-hosting-y-autenticacion.md)).
- **Cada respaldo deja su huella en la base** (`respaldo_huella`), y `scripts/restaurar-respaldo.sh`
  solo restaura un archivo cuya huella esté ahí (sección C). Un archivo que el cron no subió no
  cuenta como el mensual del mes ni puede ocupar la clave de una noche. Además de los del cron, el
  registro lleva lo que el propio script restauró o guardó antes de restaurar, por su nombre de
  archivo (sin `diarios/` ni `mensuales/`): sirven para restaurarlos otra vez y nunca cuentan
  como el mensual del mes.

Esto cubre una llave de R2 filtrada, no la cuenta de Render: quien la controle puede escribir en la
base, y por tanto en la tabla de huellas, y en el Log. Para cambiar una llave: créala de nuevo en R2 con el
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

3. Compara la huella del archivo con la línea `sha256=` del Log de esa noche
   (`control-obra-respaldo` → **Logs**): deben ser iguales. Render guarda los Logs 7 días, así que
   sirve para un respaldo reciente, no para uno viejo.

   ```bash
   sha256sum "$ARCHIVO"
   ```

   En PowerShell es `Get-FileHash -Algorithm SHA256 <ruta>`, que la escribe en mayúsculas.

4. Entra en <http://127.0.0.1:8099/> con tu usuario de stage y revisa que estén los datos de
   ayer.
5. Borra la copia, que tiene datos reales (`*.dump` está en `.gitignore`, pero no lo dejes en el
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
2. Sigue la sección C desde el paso 2, con un cambio en el paso 4: los datos salen de la
   instancia recuperada en vez de R2. Agrega tu IP también a `control-obra-db-recuperada` y corre:

   ```bash
   bash scripts/restaurar-respaldo.sh --recuperada
   ```

   Pide primero la **External Database URL** de `control-obra-db-recuperada`, guarda lo que tiene
   y sigue con la de `control-obra-db`; si pegas dos veces la misma, se detiene. Las dos bases se
   llaman igual: antes de borrar dice de qué servidor a cuál van los datos y, en lugar del nombre de
   la base, pide escribir el servidor de `control-obra-db`. En el paso 5, lo posterior al respaldo es
   lo posterior a la hora que elegiste.

3. Al terminar, borra `control-obra-db-recuperada` (en su **Settings**): cuesta lo mismo que la
   original mientras exista.

## C. Restaurar un respaldo de R2 en Render

Es la única vez que un equipo local toca la base de producción: la IP se quita y la contraseña de la
base se cambia al terminar. La URL, que lleva la contraseña, solo se pega donde el script la pide: no
se muestra, no queda en el historial de la terminal ni en ningún archivo, y la contraseña no aparece
en los argumentos de ningún programa.

1. Baja el respaldo como en A.1 (de `diarios/` o, si es de hace más de 30 días, de
   `mensuales/`).
2. **Detén las escrituras.** Suspende los tres servicios que usan la base: `control-obra`,
   `control-obra-respaldo` y `control-obra-aviso-sin-programa` (en la lista de servicios: márcalos
   y elige **Suspend** en el menú de acciones).
3. **Abre la base a tu IP.** `control-obra-db` → **Info** → sección **Networking**: agrega tu IP
   pública con `/32` (la ves en <https://www.cloudflare.com/cdn-cgi/trace>, línea `ip=`). Ahí, o en
   el menú **Connect**, está la **External Database URL**, que el script pide en el paso 4. Antes de
   copiarla, apaga el historial del portapapeles de Windows (**Configuración** → **Sistema** →
   **Portapapeles**): si no, la guarda.
4. **Restaura y migra.** Desde un checkout de `main` al día (`git switch main && git pull`: las
   migraciones que se aplican son las de ese checkout y deben ser las del código que corre en
   Render):

   ```bash
   bash scripts/restaurar-respaldo.sh ~/Downloads/control-obra-2026-10-15T090000Z.dump   # el que bajaste
   ```

   Pide la URL sin mostrarla: pégala (la contraseña puede traer caracteres codificados, como `%40`
   por `@`). Primero comprueba que psql y Django se conectan con la base (si no, no toca nada) y
   busca la huella del archivo entre las que registró el cron en esa base (por su valor, no por su
   nombre: el archivo pudo cambiar de nombre al bajarlo):
   - Si está, dice de qué respaldo es y sigue.
   - Si no está y el cron ya registraba respaldos antes de la fecha del nombre del archivo, no es
     uno de los que subió: se detiene sin tocar nada. También si el nombre no trae la fecha.
   - Si es anterior al primer respaldo registrado, o la base no tiene la tabla (Render perdió la
     base), lo avisa y pide escribir `sin huella` para seguir.

   Con `--recuperada` no compara: los datos salen de la instancia recuperada. Luego pide escribir
   el nombre de la base (`control_obra`) para seguir. Guarda una copia de lo que hay
   en `~/control-obra-restauracion/`, fuera del repo, por si hay que volver a ese estado; si no
   puede, no toca nada. Luego vacía la base y restaura el respaldo en una sola transacción (si algo
   falla, la base queda como estaba, y el script lo dice) y aplica las migraciones que le falten al
   respaldo. Si falla al migrar, también lo dice: no reanudes, la base ya tiene los datos del
   respaldo pero no el esquema del código.
   Corrige la causa y vuelve a correr el script (restaura y migra desde cero), o regresa al
   estado anterior con el comando que el script dice al guardar la copia
   (`antes-de-restaurar-….dump`).

   El registro de huellas no se pierde al restaurar. El respaldo trae la tabla como estaba al
   sacarlo, sin su propio renglón ni los de las noches siguientes; el script, en la misma
   transacción, le repone a la base los renglones que tenía y anota, por su nombre de archivo, el
   respaldo restaurado y la copia previa si su huella no estaba. Por eso reconoce después el mismo
   respaldo, la copia `antes-de-restaurar-….dump` y los respaldos que el cron subió después del
   restaurado, y sigue sin restaurar un archivo que nadie registró.

   Si la conexión se cortó justo al confirmar, el script no puede saber si la restauración alcanzó
   a entrar. Antes de reanudar, mira el último cambio del historial (la URL va sin la contraseña:
   psql la pide):

   ```bash
   docker run --rm -it "$(sed -n 's/^FROM //p' respaldos/Dockerfile)" psql -c "select max(cuando) from cuentas_cambio" "postgresql://USUARIO@SERVIDOR/BASE?sslmode=require"
   ```

   Si es posterior a la hora del respaldo, la base quedó como estaba; si no, trátala como
   restaurada y sin migrar: vuelve a correr el script, sin borrar la primera copia
   `antes-de-restaurar-….dump`, que es la del estado anterior.
5. **Rehaz lo que se le quitó a alguien después del respaldo.** También las cuentas vuelven como
   estaban al sacarlo: quien se dio de baja después entra otra vez con sus roles, y vuelven a servir
   una contraseña que ya se había restablecido y un token del script que ya se había revocado o
   regenerado. Ciérralos en la base antes de reanudar:
   1. Saca la lista del historial de cambios que quedó en la copia previa (cuentan los renglones
      posteriores al respaldo; cada hora trae su zona, y `+00` es UTC). Si Render perdió la base, la
      copia no lo trae: haz la lista con quien da de alta a los usuarios.

      ```bash
      docker run --rm -i "$(sed -n 's/^FROM //p' respaldos/Dockerfile)" pg_restore --data-only --table=cuentas_cambio --file=- < ~/control-obra-restauracion/antes-de-restaurar-….dump | grep -E 'Dio de baja a |Cambió a |Restableció la contraseña|Quitó a | rol |token del script'
      ```

   2. Desactiva a quien se dio de baja, a quien se le quitó un rol o dejó de ser administrador y a
      quien se le restableció la contraseña (nunca a todos los administradores: alguien tiene que
      entrar a terminar), y borra el token si se revocó o se regeneró. Como arriba, la URL va sin la
      contraseña:

      ```bash
      docker run --rm -it "$(sed -n 's/^FROM //p' respaldos/Dockerfile)" psql -c "update cuentas_usuario set is_active = false where username in ('USUARIO1', 'USUARIO2')" "postgresql://USUARIO@SERVIDOR/BASE?sslmode=require"
      docker run --rm -it "$(sed -n 's/^FROM //p' respaldos/Dockerfile)" psql -c "delete from compras_tokendelscript" "postgresql://USUARIO@SERVIDOR/BASE?sslmode=require"
      ```

   3. En cuanto la app abra (paso 6), termina en ella, empezando por los permisos que se le quitaron
      a un rol: quita los roles, restablece las contraseñas, reactiva a quien sigue trabajando y
      genera el token nuevo.
6. **Reanuda.** Quita tu IP de **Networking** y reanuda los tres servicios (**Resume**).
7. Entra a <https://obra.example.com> y revisa los datos. Luego **Trigger Run** en
   `control-obra-respaldo` para tener un respaldo del estado restaurado.
8. **Cambia la contraseña de la base**, que estuvo en este equipo. Render no la cambia: da de alta
   otro usuario, con otra contraseña, y retira el de antes
   ([su guía](https://render.com/docs/postgresql-credentials)).
   1. `control-obra-db` → **Info** → **Credential Rotation** → **+ New default credential** →
      **Create Credential**.
   2. En el Blueprint `control-obra`, **Manual Sync**: pasa el usuario y la contraseña nuevos a los
      servicios que los toman de la base. Vuelve a desplegarlos.
   3. Comprueba que ya nadie entra con el usuario de antes. Sirve hasta que lo borres, así que no
      basta con que la app abra:
      - En **Environment** de los tres servicios está el usuario nuevo: `POSTGRES_USER` en
        `control-obra` y en `control-obra-aviso-sin-programa`, `PGUSER` en
        `control-obra-respaldo`.
      - La app abre, y **Trigger Run** en los otros dos termina bien.
      - En `control-obra` → **Shell** (cambia `control_obra` por el usuario de antes, si es otro):

        ```bash
        uv run --no-sync python manage.py shell --command '
        from django.db import connection
        with connection.cursor() as c:
            c.execute("""SELECT current_user,
                (SELECT count(*) FROM pg_stat_activity WHERE usename = %s),
                pg_has_role(current_user, tableowner, %s)
                FROM pg_tables WHERE tablename = %s""",
                ["control_obra", "USAGE", "django_migrations"])
            print(c.fetchone())'
        ```

        Debe salir el usuario nuevo, `0` conexiones del de antes y `True`: el nuevo puede cambiar
        las tablas, que son del original. Con `False` no borres el de antes: las migraciones de la
        siguiente versión fallarían, aunque hoy todo abra.
   4. Solo entonces, borra el usuario de antes en **Credential Rotation** (el bote de basura).
9. Borra lo que quedó en el equipo, que tiene datos reales: la carpeta `~/control-obra-restauracion/`
   y el respaldo que bajaste. Vacía también el portapapeles (**Configuración** → **Sistema** →
   **Portapapeles** → **Borrar datos del portapapeles**).

### Cómo se comprobó

La receta se probó en local con Docker contra un Postgres 16 que imita al de Render (el usuario de
la app es dueño de la base, no superusuario): un respaldo tomado con `compras` dos migraciones
atrás se restauró sobre la misma base ya migrada y con datos posteriores. `pg_restore --clean`
truena (`cannot drop constraint cuentas_usuario_pkey … other objects depend on it`) y no restaura
nada; `scripts/restaurar-respaldo.sh` deja solo los datos del respaldo, aplica las dos migraciones
y `migrate --check` queda limpio. Un respaldo que falla a la mitad de la restauración deja la
base como estaba. También se probó con una contraseña con `@`, `:`, `/` y `%` (codificada en la
URL): psql y Django se conectan con ella y no aparece en los argumentos de ningún `docker run`.
Después el script cambió: pide la URL, saca él la copia previa y lo de la instancia recuperada,
compara la huella del archivo con las registradas y conserva el registro al restaurar. Eso
lo vigila `tests/test_restaurar_respaldo.py` con dobles de Docker y de Django, sin una base de
verdad (el SQL del registro sí corre en la base de pruebas); al cambiarlo conviene repetir la
prueba en local. Lo del registro se probó así contra un Postgres 16 local, con psql, pg_dump y
pg_restore de verdad: restaurar el respaldo de la noche anterior, restaurarlo otra vez, volver con
la copia previa y restaurar uno posterior terminan bien, y un archivo sin registrar se rechaza.
