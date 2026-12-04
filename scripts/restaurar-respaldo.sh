#!/usr/bin/env bash
#
# Restaura un respaldo de la base (pg_dump --format=custom) sobre una base que ya tiene datos y
# quizá un esquema más nuevo que el del respaldo (docs/respaldos.md, sección C):
#
#   bash scripts/restaurar-respaldo.sh ARCHIVO.dump "postgresql://usuario:clave@host[:puerto]/base"
#
# 1. Vacía la base y restaura el respaldo en UNA sola transacción: si algo falla, queda como
#    estaba. No restaura encima del esquema actual: con un despliegue posterior al respaldo,
#    `pg_restore --clean` truena o deja tablas que el respaldo no conoce.
# 2. Aplica las migraciones de ESTE checkout, que deben ser las del código que corre en Render
#    (git switch main && git pull antes de correrlo).
#
# Antes de tocar la base comprueba que psql y Django se conectan con ella: si Django no pudiera,
# la base quedaría restaurada y sin migrar.
#
# Desde la raíz del repo, en Git Bash, con Docker (psql y pg_restore de la imagen postgres:16) y
# uv. La URL no se guarda en ningún archivo, y la contraseña no va en la línea de comandos de
# ningún programa (se vería en la lista de procesos): psql y Django la reciben por variable de
# entorno, ya decodificada (una «@» en la clave llega en la URL como «%40»).

set -euo pipefail

IMAGEN="postgres:16"   # la misma versión mayor que la base de Render (render.yaml)

if (( $# != 2 )); then
  sed -n '3,6p' "$0" >&2
  exit 2
fi
ARCHIVO="$1"
URL="$2"

[[ -f "$ARCHIVO" ]] || { echo "No encuentro $ARCHIVO." >&2; exit 1; }
[[ -f manage.py ]] || { echo "Córrelo desde la raíz del repo." >&2; exit 1; }
patron='^postgres(ql)?://([^:@/]+):([^@/]+)@([^:/?]+)(:([0-9]+))?/([^/?]+)(\?.*)?$'
if [[ ! "$URL" =~ $patron ]]; then
  echo "La URL no tiene la forma postgresql://usuario:clave@host[:puerto]/base." >&2
  exit 1
fi

# decodificar VALOR deshace el %XX de la URL. Con el printf de bash: el valor no pasa por la
# línea de comandos de otro programa. Primero se duplican las «\» para que %b no las interprete.
decodificar() {
  local valor="${1//\\/\\\\}"
  printf '%b' "${valor//%/\\x}"
}

USUARIO_EN_URL="${BASH_REMATCH[2]}"
SERVIDOR="${BASH_REMATCH[4]}"
PUERTO="${BASH_REMATCH[6]:-5432}"
BASE_EN_URL="${BASH_REMATCH[7]}"
CONSULTA="${BASH_REMATCH[8]}"
USUARIO="$(decodificar "$USUARIO_EN_URL")"
CLAVE="$(decodificar "${BASH_REMATCH[3]}")"
BASE="$(decodificar "$BASE_EN_URL")"
# psql recibe la URL sin la clave (deshace el %XX del usuario y la base por su cuenta) y la
# clave en PGPASSWORD; Django, todo por POSTGRES_*. El sslmode de la URL (Render lo pide en la
# externa) va a los dos en PGSSLMODE, que también lee libpq debajo de Django.
URL_SIN_CLAVE="postgresql://${USUARIO_EN_URL}@${SERVIDOR}:${PUERTO}/${BASE_EN_URL}${CONSULTA}"
export PGPASSWORD="$CLAVE"
if [[ "$CONSULTA" =~ [?\&]sslmode=([^\&]+) ]]; then
  export PGSSLMODE="${BASH_REMATCH[1]}"
fi

# psql OPCIONES… corre psql de la imagen contra la base; la clave entra por -e (sin valor: la
# toma del ambiente de docker, no de sus argumentos).
psql_() {
  docker run --rm -i -e PGPASSWORD -e PGSSLMODE "$IMAGEN" psql --no-psqlrc "$@" "$URL_SIN_CLAVE"
}

# django COMANDO… corre manage.py contra la base.
django() {
  POSTGRES_HOST="$SERVIDOR" POSTGRES_PORT="$PUERTO" POSTGRES_DB="$BASE" \
    POSTGRES_USER="$USUARIO" POSTGRES_PASSWORD="$CLAVE" \
    uv run python manage.py "$@"
}

if ! docker run --rm -i "$IMAGEN" pg_restore --list < "$ARCHIVO" > /dev/null; then
  echo "pg_restore no puede leer $ARCHIVO: no toqué nada." >&2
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

echo "Se BORRA todo lo que hay en la base «$BASE» de $SERVIDOR y queda lo de $ARCHIVO."
read -r -p "Para seguir, escribe el nombre de la base: " respuesta
[[ "$respuesta" == "$BASE" ]] || { echo "No coincide: no toqué nada."; exit 1; }

echo "Restaurando en una sola transacción…"
# El COMMIT va solo si pg_restore terminó bien: si truena a medias, psql llega al final sin él y
# la transacción se deshace. ON_ERROR_STOP hace lo mismo ante cualquier error de SQL.
{
  echo "BEGIN;"
  echo "SET client_min_messages = warning;"
  echo "DROP SCHEMA public CASCADE;"
  echo "CREATE SCHEMA public;"
  docker run --rm -i "$IMAGEN" pg_restore --no-owner --no-privileges --file=- < "$ARCHIVO" \
    || exit 1
  echo "COMMIT;"
} | psql_ --set=ON_ERROR_STOP=1 --quiet --file=- > /dev/null
echo "✓ Respaldo restaurado."

echo "Aplicando las migraciones de este checkout ($(git rev-parse --short HEAD))…"
django migrate --noinput
echo "✓ Listo: la base tiene los datos del respaldo y el esquema de este checkout."
