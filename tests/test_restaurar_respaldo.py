"""`scripts/restaurar-respaldo.sh` (docs/respaldos.md, secciones B y C): la dirección de la base se
pide sin mostrarla, su contraseña solo viaja por el ambiente, antes de borrar nada el guion guarda
una copia de lo que hay en una carpeta fuera del repo, y solo restaura un archivo cuya huella
registró el cron de respaldos (o, si es anterior al registro, con «sin huella»). Corre con dobles de
docker y de uv: no toca ninguna base."""

import hashlib
import re
import sys
from pathlib import Path

import pytest
from django.conf import settings

from tests.en_bash import correr_en_bash

RAIZ = Path(settings.BASE_DIR)
GUION = "scripts/restaurar-respaldo.sh"
CLAVE = "cl@ve:de/prueba"
DIRECCION = "postgresql://dueno:cl%40ve%3Ade%2Fprueba@destino.test/obra_uno?sslmode=require"
CLAVE_RECUPERADA = "otra-de-prueba"
RECUPERADA = f"postgresql://dueno:{CLAVE_RECUPERADA}@recuperada.test:6543/obra_uno"
COMO_ESTABA = (
    "No se pudo restaurar: la base quedó como estaba. Si se cortó la conexión al final, revisa la "
    "base antes de reanudar los servicios."
)

# Anota cada llamada (sus argumentos y la clave que le llegó por el ambiente) y contesta como el
# programa que correría en el contenedor. La tabla de huellas de la base sale de REGISTRO, un
# renglón por respaldo («nombre sha256 subido»); sin el archivo, la tabla no existe. Con
# FALLA=<lo que falla>, eso truena: un programa, la lectura de la copia previa, lo que psql
# restaura, la conexión de Django o migrar. Con PYTHON,
# además anota la clave que recibe un programa que no es de bash, como docker y uv de verdad: cada
# uno lee la suya, y la del otro puede venir ya en el ambiente de quien corre las pruebas.
_CLAVE_QUE_RECIBE = r"""
if [[ -n "${PYTHON-}" ]]; then
  "$PYTHON" -c "import os; print(os.environ.get('LA_SUYA'))" < /dev/null > "$BITACORA.clave-$$"
fi
"""
DOCKER = (
    _CLAVE_QUE_RECIBE.replace("LA_SUYA", "PGPASSWORD")
    + r"""
printf 'docker %s | clave=%s ssl=%s\n' "$*" "${PGPASSWORD-}" "${PGSSLMODE-}" >> "$BITACORA"
servidor=$(sed -E 's/.*@([a-z.]+).*/\1/' <<< "$*")
case " $* " in
  *" pg_dump "*)
    printf 'lo que tiene %s' "$servidor"
    [[ "${FALLA-}" != pg_dump ]] ;;
  *" pg_restore --list "*)
    [[ "$(cat)" != "lo que tiene"* || "${FALLA-}" != leer-la-copia ]] ;;
  *" pg_restore "*)
    printf -- '-- restaura: '; cat; echo
    [[ "${FALLA-}" != pg_restore ]] ;;
  *" psql "*"to_regclass('public.respaldo_huella')"*)
    if [[ -f "${REGISTRO-}" ]]; then echo t; else echo f; fi ;;
  *" psql "*"--set=huella="*)
    huella=$(sed -E 's/.*--set=huella=([^ ]*).*/\1/' <<< "$*")
    fecha=$(sed -E 's/.*--set=fecha=([^ ]*).*/\1/' <<< "$*")
    cat > "$BITACORA.consulta"
    iguales=""
    anteriores=0
    while read -r nombre suya subido; do
      if [[ "$suya" == "$huella" ]]; then iguales+="${iguales:+, }$nombre"; fi
      if [[ "$subido" < "$fecha" ]]; then anteriores=$((anteriores + 1)); fi
    done < "$REGISTRO"
    printf '%s|%s\n' "$iguales" "$anteriores" ;;
  *" psql "*)
    cat >> "$BITACORA.sql"
    [[ "${FALLA-}" != psql && ( "${FALLA-}" != restaurar || "$*" != *ON_ERROR_STOP* ) ]] ;;
esac
"""
)
UV = (
    _CLAVE_QUE_RECIBE.replace("LA_SUYA", "POSTGRES_PASSWORD")
    + r"""
printf 'uv %s | clave=%s servidor=%s\n' \
  "$*" "${POSTGRES_PASSWORD-}" "${POSTGRES_HOST-}" >> "$BITACORA"
case "${FALLA-}" in
  django) [[ "$*" != *" shell "* ]] ;;
  migrar) [[ "$*" != *" migrate "* ]] ;;
esac
"""
)


def _huella(texto):
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


# El registro empezó el 1 de diciembre; el respaldo de anoche es el del archivo de las pruebas.
PRIMERO = (
    "diarios/control-obra-2026-12-01T090004Z.dump",
    _huella("otro día"),
    "2026-12-01T09:01:10Z",
)
ANOCHE = "diarios/control-obra-2026-12-20T090007Z.dump"


@pytest.fixture
def restaurar(tmp_path):
    respaldo = tmp_path / "respaldo.dump"
    respaldo.write_text("el respaldo elegido", encoding="utf-8")
    casa = tmp_path / "casa"
    casa.mkdir()

    class Corrida:
        bitacora = tmp_path / "bitacora"
        sql = tmp_path / "bitacora.sql"
        consulta = tmp_path / "bitacora.consulta"
        archivo = respaldo.as_posix()
        # None: la base no tiene la tabla.
        huellas = [PRIMERO, (ANOCHE, _huella("el respaldo elegido"), "2026-12-20T09:01:30Z")]

        def otro_archivo(self, nombre, contenido):
            archivo = tmp_path / "bajados" / nombre
            archivo.parent.mkdir(exist_ok=True)
            archivo.write_text(contenido, encoding="utf-8")
            return archivo.as_posix()

        def __call__(self, *argumentos, teclea, **ambiente):
            registro = tmp_path / "registro"
            if self.huellas is not None:
                registro.write_text(
                    "".join(" ".join(renglon) + "\n" for renglon in self.huellas), encoding="utf-8"
                )
            resultado = correr_en_bash(
                GUION,
                *argumentos,
                dobles={"docker": DOCKER, "uv": UV},
                carpeta=tmp_path / "dobles",
                entrada="".join(f"{renglon}\n" for renglon in teclea),
                cwd=RAIZ,
                HOME=str(casa),
                BITACORA=self.bitacora.as_posix(),
                REGISTRO=registro.as_posix(),
                **ambiente,
            )
            self.salida = resultado.stdout.decode("utf-8")
            return resultado.returncode

        @property
        def llamadas(self):
            if not self.bitacora.exists():
                return []
            return self.bitacora.read_text(encoding="utf-8").splitlines()

        @property
        def la_consulta(self):
            [llamada] = [ll for ll in self.llamadas if "--set=huella=" in ll]
            return llamada

        @property
        def claves(self):
            return [a.read_text(encoding="utf-8").strip() for a in tmp_path.glob("*.clave-*")]

        @property
        def copias(self):
            return {
                re.sub(r"-\d{4}-.*", "", copia.name): copia.read_text(encoding="utf-8")
                for copia in casa.rglob("*")
                if copia.is_file()
            }

        @property
        def restaurado(self):
            return self.sql.read_text(encoding="utf-8") if self.sql.exists() else ""

    return Corrida()


def test_pide_la_direccion_y_restaura_el_archivo(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"]) == 0, restaurar.salida

    sql = restaurar.restaurado
    assert "-- restaura: el respaldo elegido" in sql
    # Una sola transacción: abre antes de borrar y confirma al final.
    assert sql.count("BEGIN;") == 1
    assert sql.index("BEGIN;") < sql.index("DROP SCHEMA") < sql.index("COMMIT;")
    assert sql.rstrip().endswith("COMMIT;")
    assert "uv run python manage.py migrate --noinput" in restaurar.llamadas[-1]
    assert f"clave={CLAVE} servidor=destino.test" in restaurar.llamadas[-1]


def test_la_clave_llega_por_el_ambiente_y_ni_se_muestra_ni_va_en_los_argumentos(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"]) == 0, restaurar.salida

    con_la_base = [ll for ll in restaurar.llamadas if "@destino.test" in ll]
    assert any(" pg_dump " in ll for ll in con_la_base)
    assert any(" psql " in ll for ll in con_la_base)
    for llamada in restaurar.llamadas:
        argumentos, _, ambiente = llamada.partition(" | ")
        assert CLAVE not in argumentos
        assert "cl%40ve" not in argumentos
        if llamada in con_la_base:
            assert ambiente == f"clave={CLAVE} ssl=require"
    assert CLAVE not in restaurar.salida
    assert "cl%40ve" not in restaurar.salida
    assert "destino.test" in restaurar.salida  # control: la salida sí dice de qué base habla


def test_la_direccion_se_lee_sin_eco():
    """Lo que se teclea en las pruebas entra por una tubería, donde nunca hay eco: lo que apaga el
    de la terminal es el `-s` de `read`. El nombre con que se confirma sí se ve."""
    guion = (RAIZ / GUION).read_text(encoding="utf-8")
    lecturas = re.findall(r"""\bread((?: -\w+)+)(?: "[^"]*")? (\w+)""", guion)

    assert {variable: "s" in opciones for opciones, variable in lecturas} == {
        "url": True,
        "respuesta": False,
    }


def test_una_clave_que_empieza_con_diagonal_llega_tal_cual_a_docker_y_a_django(restaurar):
    """Git Bash cambia por una ruta de Windows la variable de ambiente que parece ruta, al abrir un
    programa que no es suyo."""
    direccion = "postgresql://dueno:%2Fabc%2Fde@destino.test/obra_uno"

    assert (
        restaurar(
            restaurar.archivo,
            teclea=[direccion, "obra_uno"],
            PYTHON=Path(sys.executable).as_posix(),
        )
        == 0
    ), restaurar.salida

    con_clave = [ll for ll in restaurar.llamadas if "clave=/abc/de" in ll]
    assert {ll.split()[0] for ll in con_clave} == {"docker", "uv"}
    assert restaurar.claves.count("/abc/de") == len(con_clave)
    assert set(restaurar.claves) <= {"/abc/de", "None"}  # None: antes de pedir la dirección


@pytest.mark.parametrize("con_el_archivo", [False, True])
def test_no_recibe_la_direccion_por_argumento(restaurar, con_el_archivo):
    argumentos = [restaurar.archivo, DIRECCION] if con_el_archivo else [DIRECCION]

    assert restaurar(*argumentos, teclea=["obra_uno"]) == 2

    assert restaurar.llamadas == []
    assert "cl%40ve" not in restaurar.salida
    assert "bash scripts/restaurar-respaldo.sh ARCHIVO.dump" in restaurar.salida


def test_antes_de_borrar_guarda_lo_que_hay_fuera_del_repo(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"]) == 0, restaurar.salida

    assert restaurar.copias == {"antes-de-restaurar": "lo que tiene destino.test"}
    copia = next(i for i, ll in enumerate(restaurar.llamadas) if " pg_dump " in ll)
    borra = next(
        i
        for i, ll in enumerate(restaurar.llamadas)
        if "ON_ERROR_STOP" in ll and "--set=huella=" not in ll
    )
    assert copia < borra
    assert "/trabajo" not in "".join(restaurar.llamadas)  # no monta la carpeta del repo


def test_si_la_copia_previa_falla_no_toca_la_base(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"], FALLA="pg_dump") == 1

    assert any(" pg_dump " in ll for ll in restaurar.llamadas)  # control: sí lo intentó
    assert "DROP SCHEMA" not in restaurar.restaurado
    assert restaurar.copias == {}  # ni deja una copia a medias que parezca buena


def test_si_la_copia_previa_no_se_puede_leer_no_toca_la_base(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"], FALLA="leer-la-copia") == 1

    assert any(" pg_dump " in ll for ll in restaurar.llamadas)  # control: sí la sacó
    assert "No pude guardarlo: no toqué nada." in restaurar.salida
    assert "DROP SCHEMA" not in restaurar.restaurado
    assert restaurar.copias == {}


@pytest.mark.parametrize(
    ("falla", "dice"), [("psql", "psql no se conecta"), ("django", "Django no se conecta")]
)
def test_si_psql_o_django_no_se_conectan_no_toca_la_base(restaurar, falla, dice):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"], FALLA=falla) == 1

    assert dice in restaurar.salida
    assert any(" psql " in ll for ll in restaurar.llamadas)  # control: sí lo intentó
    assert "DROP SCHEMA" not in restaurar.restaurado
    assert restaurar.copias == {}


def test_si_el_respaldo_truena_a_la_mitad_no_confirma_ni_migra(restaurar):
    """Con todo dentro de una transacción y sin el COMMIT, psql deshace al salir lo que alcanzó a
    hacer."""
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"], FALLA="pg_restore") != 0

    sql = restaurar.restaurado
    assert "-- restaura: el respaldo elegido" in sql  # control: ya iba a la mitad
    assert sql.count("BEGIN;") == 1
    assert sql.index("BEGIN;") < sql.index("DROP SCHEMA")
    assert "COMMIT" not in sql
    assert COMO_ESTABA in restaurar.salida
    assert not any(" migrate " in ll for ll in restaurar.llamadas)
    assert "Listo" not in restaurar.salida


def test_si_la_base_no_acepta_el_respaldo_dice_que_quedo_como_estaba_y_no_migra(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"], FALLA="restaurar") == 1

    assert "-- restaura: el respaldo elegido" in restaurar.restaurado  # control: se lo mandó
    assert COMO_ESTABA in restaurar.salida
    assert "Respaldo restaurado" not in restaurar.salida
    assert not any(" migrate " in ll for ll in restaurar.llamadas)


def test_si_falla_al_migrar_dice_que_la_base_ya_tiene_los_datos_del_respaldo(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"], FALLA="migrar") == 1

    assert " migrate " in restaurar.llamadas[-1]  # control: llegó a migrar
    assert (
        "La base ya tiene los datos del respaldo, pero no se pudo migrar: no reanudes los "
        "servicios (docs/respaldos.md, C.4)."
    ) in restaurar.salida
    assert COMO_ESTABA not in restaurar.salida
    assert "Listo" not in restaurar.salida


def test_si_el_nombre_de_la_base_no_coincide_no_toca_nada(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_dos"]) == 1

    assert "DROP SCHEMA" not in restaurar.restaurado
    assert restaurar.copias == {}


def test_si_se_corta_la_entrada_al_confirmar_dice_que_no_toco_nada(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION]) == 1

    assert "Se BORRA todo lo que hay en la base «obra_uno»" in restaurar.salida  # control: llegó
    assert "Sin entrada: no toqué nada." in restaurar.salida
    assert "DROP SCHEMA" not in restaurar.restaurado
    assert restaurar.copias == {}


def test_con_recuperada_saca_el_respaldo_de_la_instancia_de_pitr(restaurar):
    """Cada base con su propia clave: la de la recuperada no se usa en la de destino."""
    assert restaurar("--recuperada", teclea=[RECUPERADA, DIRECCION, "destino.test"]) == 0, (
        restaurar.salida
    )
    assert "van de recuperada.test:6543 a destino.test:5432" in restaurar.salida

    assert restaurar.copias == {
        "recuperada": "lo que tiene recuperada.test",
        "antes-de-restaurar": "lo que tiene destino.test",
    }
    assert "-- restaura: lo que tiene recuperada.test" in restaurar.restaurado
    de_la_recuperada = [ll for ll in restaurar.llamadas if "@recuperada.test:6543" in ll]
    assert len(de_la_recuperada) == 1
    assert de_la_recuperada[0].endswith(f"| clave={CLAVE_RECUPERADA} ssl=")
    assert CLAVE_RECUPERADA not in restaurar.salida
    # Lo saca él mismo de la instancia recuperada: no hay archivo bajado que comparar.
    assert not any("respaldo_huella" in ll for ll in restaurar.llamadas)
    assert "huella" not in restaurar.salida


def test_con_recuperada_la_misma_instancia_dos_veces_no_toca_nada(restaurar):
    codigo = restaurar("--recuperada", teclea=[RECUPERADA, RECUPERADA, "recuperada.test"])

    assert codigo == 1
    assert "dos veces" in restaurar.salida
    assert any(" pg_dump " in ll for ll in restaurar.llamadas)  # control: la primera sí la leyó
    assert not any(" psql " in ll for ll in restaurar.llamadas)
    assert "DROP SCHEMA" not in restaurar.restaurado


@pytest.mark.parametrize("confirma", ["obra_uno", "recuperada.test"])
def test_con_recuperada_se_confirma_con_el_servidor_de_destino(restaurar, confirma):
    """La instancia recuperada es una copia de la misma base: se llama igual. Lo que distingue a
    una de otra es el servidor."""
    assert restaurar("--recuperada", teclea=[RECUPERADA, DIRECCION, confirma]) == 1

    assert "No coincide: no toqué nada." in restaurar.salida
    assert "DROP SCHEMA" not in restaurar.restaurado
    assert set(restaurar.copias) == {"recuperada"}


def test_corre_la_imagen_fijada_del_respaldo_nocturno(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"]) == 0, restaurar.salida

    [imagen] = re.findall(
        r"^FROM (\S+)", (RAIZ / "respaldos" / "Dockerfile").read_text(encoding="utf-8"), re.M
    )
    de_docker = [ll for ll in restaurar.llamadas if ll.startswith("docker run")]
    assert de_docker
    assert all(f" {imagen} " in ll for ll in de_docker)


# ── La huella del archivo, contra las que registró el cron ────────────────────────────────────

NO_COINCIDE = "la huella no coincide con ningún respaldo registrado"


def test_un_respaldo_registrado_dice_cual_es_y_restaura_aunque_lo_hayan_renombrado(restaurar):
    assert restaurar(restaurar.archivo, teclea=[DIRECCION, "obra_uno"]) == 0, restaurar.salida

    assert f"La huella coincide con el respaldo registrado {ANOCHE}." in restaurar.salida
    assert "-- restaura: el respaldo elegido" in restaurar.restaurado
    assert f"--set=huella={_huella('el respaldo elegido')}" in restaurar.la_consulta
    # Se compara antes de pedir la confirmación.
    assert restaurar.salida.index("La huella coincide") < restaurar.salida.index("Se BORRA")


@pytest.mark.parametrize(
    ("contenido", "teclea", "restaura"),
    [
        # Ni escribiendo «sin huella»: no se la pide.
        ("otro contenido", ["sin huella", "obra_uno"], False),
        ("el respaldo elegido", ["obra_uno"], True),
    ],
)
def test_un_archivo_con_el_nombre_de_ayer_y_otro_contenido_no_se_restaura(
    restaurar, contenido, teclea, restaura
):
    archivo = restaurar.otro_archivo("control-obra-2026-12-20T090007Z.dump", contenido)

    codigo = restaurar(archivo, teclea=[DIRECCION, *teclea])

    assert (codigo == 0) is restaura, restaurar.salida
    assert (NO_COINCIDE in restaurar.salida) is not restaura
    assert ("-- restaura: " in restaurar.restaurado) is restaura
    assert ("antes-de-restaurar" in restaurar.copias) is restaura
    assert ("Se BORRA" in restaurar.salida) is restaura
    # Lo busca con la fecha del nombre: la del respaldo de anoche.
    assert "--set=fecha=2026-12-20T09:00:07Z" in restaurar.la_consulta


@pytest.mark.parametrize(
    "nombre",
    [
        "control-obra-2026-12-21T120000Z.dump",  # posterior al primer renglón, sin el suyo
        "control-obra-2026-12-21T120000Z-3fa1c09b (1).dump",  # el navegador le agrega « (1)»
        "copia.dump",  # sin fecha en el nombre: no se sabe si es anterior al registro
    ],
)
def test_un_archivo_que_no_registro_el_cron_y_no_es_anterior_al_registro_no_se_restaura(
    restaurar, nombre
):
    archivo = restaurar.otro_archivo(nombre, "otro contenido")

    assert restaurar(archivo, teclea=[DIRECCION, "sin huella", "obra_uno"]) == 1

    assert NO_COINCIDE in restaurar.salida
    assert "no toqué nada" in restaurar.salida
    assert "DROP SCHEMA" not in restaurar.restaurado
    assert restaurar.copias == {}


@pytest.mark.parametrize(
    ("teclea", "restaura"),
    [
        (["sin huella", "obra_uno"], True),
        (["obra_uno", "obra_uno"], False),
        (["sin  huella", "obra_uno"], False),
        ([], False),
    ],
)
def test_uno_anterior_al_registro_pide_escribir_sin_huella(restaurar, teclea, restaura):
    archivo = restaurar.otro_archivo("control-obra-2026-06-21T090003Z.dump", "el de junio")

    codigo = restaurar(archivo, teclea=[DIRECCION, *teclea])

    assert "es anterior al primer respaldo registrado" in restaurar.salida
    assert "escribe «sin huella»" in restaurar.salida
    assert (codigo == 0) is restaura, restaurar.salida
    assert ("-- restaura: el de junio" in restaurar.restaurado) is restaura
    assert ("antes-de-restaurar" in restaurar.copias) is restaura
    assert "--set=fecha=2026-06-21T09:00:03Z" in restaurar.la_consulta


@pytest.mark.parametrize(("teclea", "restaura"), [("sin huella", True), ("obra_uno", False)])
def test_si_la_base_no_tiene_el_registro_pide_escribir_sin_huella(restaurar, teclea, restaura):
    """Si Render perdió la base, la nueva no tiene la tabla."""
    restaurar.huellas = None

    codigo = restaurar(restaurar.archivo, teclea=[DIRECCION, teclea, "obra_uno"])

    assert "La base no tiene el registro de huellas" in restaurar.salida
    assert (codigo == 0) is restaura, restaurar.salida
    assert ("-- restaura: el respaldo elegido" in restaurar.restaurado) is restaura
    assert not restaurar.consulta.exists()  # sin la tabla, no la consulta


@pytest.mark.django_db
def test_la_consulta_de_la_huella_corre_en_postgres():
    """La de verdad, con los valores como variables de psql, en la base de pruebas: la tabla se
    deshace con la transacción de la prueba."""
    from django.db import connection

    from respaldos import r2

    guion = (RAIZ / GUION).read_text(encoding="utf-8")
    [consulta] = re.findall(r'^CONSULTA_HUELLA="([^"]*)"$', guion, re.M)
    sql, variables = r2.sql_para_anotar({"diarios/a.dump": "a" * 64, "diarios/b.dump": "b" * 64})
    para_psycopg = re.compile(r":'(\w+)'")
    with connection.cursor() as cursor:
        cursor.execute(para_psycopg.sub(r"%(\1)s", sql), variables)
        cursor.execute(
            "UPDATE public.respaldo_huella SET subido = %s WHERE nombre = 'diarios/a.dump'",
            ["2026-12-01T09:01:10Z"],
        )
        cursor.execute(
            "UPDATE public.respaldo_huella SET subido = %s WHERE nombre = 'diarios/b.dump'",
            ["2026-12-20T09:01:30Z"],
        )

        def contesta(huella, fecha):
            cursor.execute(
                para_psycopg.sub(r"%(\1)s", consulta), {"huella": huella, "fecha": fecha}
            )
            return cursor.fetchall()

        assert contesta("b" * 64, "2026-12-20T09:00:07Z") == [("diarios/b.dump", 1)]
        assert contesta("c" * 64, "2026-12-20T09:00:07Z") == [("", 1)]
        assert contesta("c" * 64, "2026-06-21T09:00:03Z") == [("", 0)]
        assert contesta("c" * 64, "infinity") == [("", 2)]
