#!/usr/bin/env bash
#
# Restaura un respaldo de la base (pg_dump --format=custom) sobre una base que ya tiene datos y
# quizá un esquema más nuevo que el del respaldo (docs/respaldos.md, sección C):
#
#   bash scripts/restaurar-respaldo.sh ARCHIVO.dump
#   bash scripts/restaurar-respaldo.sh --recuperada   # lo que tiene la instancia que creó PITR
#
# Pide la dirección de la base (postgresql://usuario:clave@host[:puerto]/base) sin mostrarla; con
# --recuperada, antes la de la instancia recuperada.
#
# 1. Guarda una copia de lo que hay en la base, fuera del repo (CARPETA), por si hay que volver.
# 2. Vacía la base y restaura el respaldo en UNA sola transacción: si algo falla, queda como
#    estaba. No restaura encima del esquema actual: con un despliegue posterior al respaldo,
#    `pg_restore --clean` truena o deja tablas que el respaldo no conoce.
# 3. Aplica las migraciones de ESTE checkout, que deben ser las del código que corre en Render
#    (git switch main && git pull antes de correrlo).
#
# Antes de tocar la base comprueba que psql y Django se conectan con ella: si Django no pudiera,
# la base quedaría restaurada y sin migrar. Luego busca la huella (SHA-256) del archivo entre las que
# registró el cron de respaldos (respaldos/r2.py) en la tabla respaldo_huella de esa base, por su
# valor y no por su nombre, que pudo cambiar al bajarlo. Si está, dice de qué respaldo es y sigue. Si
# no está y el registro ya tenía respaldos antes de la fecha del nombre del archivo, no es uno de los
# que subió el cron: no toca nada. Si es anterior al primer registro, o la base no tiene la tabla
# (Render la perdió), lo avisa y pide escribir «sin huella» para seguir. Con --recuperada no compara:
# lo saca él mismo de la instancia recuperada.
#
# El registro de huellas no se pierde al restaurar. El respaldo trae la tabla como estaba al sacarlo:
# sin su propio renglón (el cron lo anota después de subirlo) y sin los de las noches siguientes. Por
# eso, en la misma transacción, la base queda con los renglones del respaldo, los que tenía antes y,
# si su huella no estaba, uno del archivo restaurado y otro de la copia previa. Así el guion reconoce
# después el mismo respaldo (para volver a correrlo si falla al migrar), la copia previa (para volver
# al estado anterior) y los respaldos que el cron subió después del restaurado.
#
# Desde la raíz del repo, en Git Bash, con Docker (los programas de Postgres, de la imagen del
# respaldo nocturno) y uv. La dirección no se recibe por argumento (quedaría en el historial de la
# terminal) ni se guarda en ningún archivo, y la contraseña no va en la línea de comandos de ningún
# programa (se vería en la lista de procesos): los de Postgres y Django la reciben por variable de
# entorno, ya decodificada (una «@» en la clave llega en la URL como «%40»).

set -euo pipefail
# Git Bash cambia por una ruta de Windows la variable que empieza con «/» al abrir docker o uv: las
# de la contraseña van tal cual.
export MSYS2_ENV_CONV_EXCL='PGPASSWORD;POSTGRES_PASSWORD'

CARPETA="$HOME/control-obra-restauracion"   # fuera del repo: las copias llevan datos reales

if (( $# != 1 )) || [[ "$1" == *://* ]]; then   # una dirección no es un archivo: ni se repite
  sed -n '3,10p' "$0" >&2
  exit 2
fi
ARCHIVO="$1"

[[ "$ARCHIVO" == --recuperada || -f "$ARCHIVO" ]] || { echo "No encuentro $ARCHIVO." >&2; exit 1; }
[[ -f manage.py ]] || { echo "Córrelo desde la raíz del repo." >&2; exit 1; }
# La que fija respaldos/Dockerfile: la misma versión mayor que la base de Render (render.yaml).
IMAGEN="$(sed -n 's/^FROM //p' respaldos/Dockerfile)"

# decodificar VALOR deshace el %XX de la URL. Con el printf de bash: el valor no pasa por la
# línea de comandos de otro programa. Primero se duplican las «\» para que %b no las interprete.
decodificar() {
  local valor="${1//\\/\\\\}"
  printf '%b' "${valor//%/\\x}"
}

# pedir_base "DE QUIÉN" lee la dirección de una base sin mostrarla: con ella corren psql_, guardar y
# django hasta que se pida otra.
pedir_base() {
  local url usuario_en_url base_en_url consulta
  local patron='^postgres(ql)?://([^:@/]+):([^@/]+)@([^:/?]+)(:([0-9]+))?/([^/?]+)(\?.*)?$'
  printf 'External Database URL de %s (no se muestra): ' "$1"
  IFS= read -rs url || [[ -n "$url" ]] || { printf '\nSin entrada: no toqué nada.\n' >&2; exit 1; }
  printf '\n'
  url="${url//[[:space:]]/}"
  if [[ ! "$url" =~ $patron ]]; then
    echo "La URL no tiene la forma postgresql://usuario:clave@host[:puerto]/base: no toqué nada." >&2
    exit 1
  fi
  usuario_en_url="${BASH_REMATCH[2]}"
  CLAVE="${BASH_REMATCH[3]}"
  SERVIDOR="${BASH_REMATCH[4]}"
  PUERTO="${BASH_REMATCH[6]:-5432}"
  base_en_url="${BASH_REMATCH[7]}"
  consulta="${BASH_REMATCH[8]}"
  USUARIO="$(decodificar "$usuario_en_url")"
  CLAVE="$(decodificar "$CLAVE")"
  BASE="$(decodificar "$base_en_url")"
  # psql y pg_dump reciben la URL sin la clave (deshacen el %XX del usuario y la base por su
  # cuenta) y la clave en PGPASSWORD; Django, todo por POSTGRES_*. El sslmode de la URL (Render lo
  # pide en la externa) va a todos en PGSSLMODE, que también lee libpq debajo de Django.
  URL_SIN_CLAVE="postgresql://${usuario_en_url}@${SERVIDOR}:${PUERTO}/${base_en_url}${consulta}"
  export PGPASSWORD="$CLAVE"
  unset PGSSLMODE
  if [[ "$consulta" =~ [?\&]sslmode=([^\&]+) ]]; then
    export PGSSLMODE="${BASH_REMATCH[1]}"
  fi
}

# en_la_base PROGRAMA OPCIONES… corre un programa de la imagen contra la base; la clave entra por -e
# (sin valor: la toma del ambiente de docker, no de sus argumentos).
en_la_base() {
  docker run --rm -i -e PGPASSWORD -e PGSSLMODE "$IMAGEN" "$@" "$URL_SIN_CLAVE"
}

psql_() { en_la_base psql --no-psqlrc "$@"; }

# huella_de ARCHIVO dice su SHA-256.
huella_de() {
  local huella
  huella="$(sha256sum < "$1")"
  printf '%s' "${huella%% *}"
}

# El registro de huellas, alrededor de la restauración y en su transacción. La tabla es la del cron
# (respaldos/r2.py): se crea si falta, porque la base o el respaldo pueden no traerla. Antes de
# vaciar la base se apartan sus renglones; después de restaurar se reponen los que el respaldo no
# trae y se anotan el archivo restaurado y la copia previa, por su nombre de archivo, si su huella no
# está ya registrada.
CREAR_EL_REGISTRO="CREATE TABLE IF NOT EXISTS public.respaldo_huella (nombre text primary key, sha256 text not null, subido timestamptz not null default now());"
APARTAR_EL_REGISTRO="CREATE TEMP TABLE registro_de_antes AS SELECT nombre, sha256, subido FROM public.respaldo_huella;"
REPONER_EL_REGISTRO="INSERT INTO public.respaldo_huella (nombre, sha256, subido) SELECT nombre, sha256, subido FROM pg_temp.registro_de_antes ON CONFLICT (nombre) DO NOTHING;"
ANOTAR_EN_EL_REGISTRO="INSERT INTO public.respaldo_huella (nombre, sha256) SELECT nuevo.nombre, nuevo.sha256 FROM (VALUES (:'nombre_del_restaurado', :'huella_del_restaurado'), (:'nombre_de_la_copia', :'huella_de_la_copia')) AS nuevo (nombre, sha256) WHERE NOT EXISTS (SELECT 1 FROM public.respaldo_huella AS ya WHERE ya.sha256 = nuevo.sha256) ON CONFLICT (nombre) DO UPDATE SET sha256 = EXCLUDED.sha256, subido = now();"

# Qué respaldos registrados tienen la huella del archivo, y cuántos se registraron antes de su fecha.
CONSULTA_HUELLA="SELECT coalesce(string_agg(nombre, ', ' ORDER BY nombre) FILTER (WHERE sha256 = :'huella'), ''), count(*) FILTER (WHERE subido < :'fecha'::timestamptz) FROM public.respaldo_huella;"

# comprobar_huella sigue solo si el archivo es un respaldo que registró el cron, o si es anterior al
# registro y se escribe «sin huella».
comprobar_huella() {
  local huella="$HUELLA" fecha=infinity hay_tabla registro iguales anteriores
  # La fecha del nombre, en UTC. Sin ella, cualquier registro es anterior: no hay cómo saber si el
  # archivo es de antes de que el cron registrara huellas.
  if [[ "$(basename "$ARCHIVO")" =~ control-obra-([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z ]]; then
    fecha="${BASH_REMATCH[1]}T${BASH_REMATCH[2]}:${BASH_REMATCH[3]}:${BASH_REMATCH[4]}Z"
  fi
  hay_tabla="$(psql_ --tuples-only --no-align \
    --command="SELECT to_regclass('public.respaldo_huella') IS NOT NULL" < /dev/null)" \
    || { echo "psql no pudo leer el registro de huellas: no toqué nada." >&2; exit 1; }
  if [[ "$hay_tabla" == t ]]; then
    registro="$(psql_ --tuples-only --no-align --set=ON_ERROR_STOP=1 --set=huella="$huella" \
      --set=fecha="$fecha" --file=- <<< "$CONSULTA_HUELLA")" \
      || { echo "psql no pudo leer el registro de huellas: no toqué nada." >&2; exit 1; }
    iguales="${registro%%|*}"
    anteriores="${registro##*|}"
    [[ "$registro" == *"|"* && "$anteriores" =~ ^[0-9]+$ ]] \
      || { echo "psql no contestó lo que esperaba del registro de huellas: no toqué nada." >&2; exit 1; }
    if [[ -n "$iguales" ]]; then
      echo "La huella coincide con el respaldo registrado $iguales."
      return
    fi
    if (( anteriores > 0 )); then
      echo "En $ARCHIVO $NO_COINCIDE, y el cron ya registraba respaldos antes de su fecha (no es uno de los que subió): no toqué nada." >&2
      exit 1
    fi
    echo "En $ARCHIVO $NO_COINCIDE: es anterior al primer respaldo registrado."
  else
    echo "La base no tiene el registro de huellas (la tabla respaldo_huella): no puedo comprobar $ARCHIVO."
  fi
  echo "Para seguir sin comprobarlo, escribe «sin huella»."
  read -r -p "> " respuesta \
    || { printf '\nSin entrada: no toqué nada.\n' >&2; exit 1; }
  [[ "$respuesta" == "sin huella" ]] || { echo "No coincide: no toqué nada."; exit 1; }
}
NO_COINCIDE="la huella no coincide con ningún respaldo registrado"

legible() { docker run --rm -i "$IMAGEN" pg_restore --list < "$1" > /dev/null; }

# guardar NOMBRE saca con pg_dump lo que hay en la base a un archivo de CARPETA y deja su ruta en
# GUARDADO. Si no termina bien, no deja el archivo a medias.
guardar() {
  mkdir -p "$CARPETA"
  GUARDADO="$CARPETA/$1-$(date -u +%Y-%m-%dT%H%M%SZ).dump"
  if ! (umask 077; en_la_base pg_dump --format=custom < /dev/null > "$GUARDADO") \
    || ! legible "$GUARDADO"; then
    rm -f "$GUARDADO"
    return 1
  fi
}

# django COMANDO… corre manage.py contra la base.
django() {
  POSTGRES_HOST="$SERVIDOR" POSTGRES_PORT="$PUERTO" POSTGRES_DB="$BASE" \
    POSTGRES_USER="$USUARIO" POSTGRES_PASSWORD="$CLAVE" \
    uv run python manage.py "$@"
}

RECUPERADA=""   # con --recuperada, el servidor y el puerto de donde salen los datos
if [[ "$ARCHIVO" == --recuperada ]]; then
  pedir_base "la instancia recuperada"
  RECUPERADA="$SERVIDOR:$PUERTO"
  echo "Sacando lo que tiene la base «$BASE» de $SERVIDOR…"
  guardar recuperada || { echo "No pude sacarlo: no toqué nada." >&2; exit 1; }
  ARCHIVO="$GUARDADO"
elif ! legible "$ARCHIVO"; then
  echo "pg_restore no puede leer $ARCHIVO: no toqué nada." >&2
  exit 1
fi
HUELLA="$(huella_de "$ARCHIVO")"
pedir_base "la base que se va a restaurar"
if [[ "$SERVIDOR:$PUERTO" == "$RECUPERADA" ]]; then
  echo "Pegaste dos veces la dirección de la instancia recuperada: no toqué nada." >&2
  exit 1
fi
if ! psql_ --quiet --command="select 1" < /dev/null > /dev/null; then
  echo "psql no se conecta con la base: no toqué nada." >&2
  exit 1
fi
if ! django shell --command="from django.db import connection; connection.ensure_connection()"
then
  echo "Django no se conecta con la base (revisa la URL y el .env): no toqué nada." >&2
  exit 1
fi
[[ -n "$RECUPERADA" ]] || comprobar_huella

echo "Se BORRA todo lo que hay en la base «$BASE» de $SERVIDOR y queda lo de $ARCHIVO."
CONFIRMA="$BASE"
PIDE="el nombre de la base"
if [[ -n "$RECUPERADA" ]]; then
  # La recuperada es una copia de la misma base y se llama igual: las distingue el servidor.
  echo "Los datos van de $RECUPERADA a $SERVIDOR:$PUERTO."
  CONFIRMA="$SERVIDOR"
  PIDE="el servidor de la base que se va a borrar (sin el puerto)"
fi
read -r -p "Para seguir, escribe $PIDE: " respuesta \
  || { printf '\nSin entrada: no toqué nada.\n' >&2; exit 1; }
[[ "$respuesta" == "$CONFIRMA" ]] || { echo "No coincide: no toqué nada."; exit 1; }

echo "Guardando antes lo que hay…"
guardar antes-de-restaurar || { echo "No pude guardarlo: no toqué nada." >&2; exit 1; }
echo "✓ Quedó en $GUARDADO"
echo "  Para volver a ese estado: bash scripts/restaurar-respaldo.sh \"$GUARDADO\""

HUELLA_DE_LA_COPIA="$(huella_de "$GUARDADO")"

echo "Restaurando en una sola transacción…"
# El COMMIT va solo si pg_restore terminó bien: si truena a medias, psql llega al final sin él y
# la transacción se deshace. ON_ERROR_STOP hace lo mismo ante cualquier error de SQL. Los nombres y
# las huellas que se anotan en el registro van como variables de psql, que las cita.
if ! {
  echo "BEGIN;"
  echo "SET client_min_messages = warning;"
  echo "$CREAR_EL_REGISTRO"
  echo "$APARTAR_EL_REGISTRO"
  echo "DROP SCHEMA public CASCADE;"
  echo "CREATE SCHEMA public;"
  docker run --rm -i "$IMAGEN" pg_restore --no-owner --no-privileges --file=- < "$ARCHIVO" \
    || exit 1
  echo "$CREAR_EL_REGISTRO"
  echo "$REPONER_EL_REGISTRO"
  echo "$ANOTAR_EN_EL_REGISTRO"
  echo "COMMIT;"
} | psql_ --set=ON_ERROR_STOP=1 --quiet \
  --set=nombre_del_restaurado="$(basename "$ARCHIVO")" --set=huella_del_restaurado="$HUELLA" \
  --set=nombre_de_la_copia="$(basename "$GUARDADO")" --set=huella_de_la_copia="$HUELLA_DE_LA_COPIA" \
  --file=- > /dev/null
then
  # Si la conexión se corta justo al confirmar, no se sabe si el COMMIT alcanzó a entrar.
  echo "No se pudo restaurar: la base quedó como estaba. Si se cortó la conexión al final, revisa la base antes de reanudar los servicios." >&2
  exit 1
fi
echo "✓ Respaldo restaurado."

echo "Aplicando las migraciones de este checkout ($(git rev-parse --short HEAD))…"
django migrate --noinput || {
  echo "La base ya tiene los datos del respaldo, pero no se pudo migrar: no reanudes los servicios (docs/respaldos.md, C.4)." >&2
  exit 1
}
echo "✓ Listo: la base tiene los datos del respaldo y el esquema de este checkout."
echo "  Antes de reanudar los servicios, rehaz lo que se le quitó a alguien después del respaldo"
echo "  (docs/respaldos.md, C.5): las bajas, los cambios de rol, las contraseñas restablecidas y el"
echo "  token del script revocado volvieron a como estaban."
echo "  Al terminar de revisarla (docs/respaldos.md, sección C): quita tu IP, cambia la contraseña de"
echo "  la base y borra $CARPETA, que tiene datos reales."
