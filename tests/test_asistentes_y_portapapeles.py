"""Los asistentes que piden o copian llaves esperan a que el historial del portapapeles de Windows
esté apagado antes de la primera, y al terminar dicen cómo vaciarlo. Solo leen el ajuste: lo cambia
la persona. Corre con un doble de powershell.exe, sin tocar el registro."""

from pathlib import Path

import pytest
from django.conf import settings

from tests.en_bash import correr_en_bash, funcion_de_bash

SCRIPTS = Path(settings.BASE_DIR) / "scripts"
DESPLIEGUE = (SCRIPTS / "asistente-despliegue.sh").read_text(encoding="utf-8")
SAT = (SCRIPTS / "asistente-sat.sh").read_text(encoding="utf-8")
ASISTENTES = {"despliegue": DESPLIEGUE, "sat": SAT}

ESPERAR = "esperar_el_historial_apagado"
VACIAR = "decir_como_vaciar_el_portapapeles"

# Contesta una línea de $RESPUESTAS por consulta y anota cada una.
POWERSHELL = r"""
printf '%s\n' "$*" >> "$RESPUESTAS.consultas"
sed -n "$(wc -l < "$RESPUESTAS.consultas")p" "$RESPUESTAS"
"""
MENSAJES = (
    'say() { echo "$1"; }; step() { echo "$1"; }; note() { echo "$1"; }; warn() { echo "$1"; }\n'
)


@pytest.fixture(params=ASISTENTES)
def esperar(request, tmp_path):
    texto = ASISTENTES[request.param]

    def correr(respuestas, entrada):
        guion = tmp_path / "guion.sh"
        guion.write_text(
            "set -euo pipefail\nDIM= RESET= GREEN= YELLOW=\n"
            + MENSAJES
            + funcion_de_bash(texto, "historial_del_portapapeles")
            + funcion_de_bash(texto, ESPERAR)
            + f"{ESPERAR}\necho 'SIGUE CON LA LLAVE'\n",
            encoding="utf-8",
            newline="\n",
        )
        lista = tmp_path / "respuestas"
        lista.write_text("".join(f"{r}\r\n" for r in respuestas), encoding="utf-8", newline="")
        resultado = correr_en_bash(
            guion.as_posix(),
            dobles={"powershell.exe": POWERSHELL},
            carpeta=tmp_path / "dobles",
            entrada=entrada,
            RESPUESTAS=lista.as_posix(),
        )
        consultas = Path(f"{lista}.consultas").read_text(encoding="utf-8")
        assert "EnableClipboardHistory" in consultas
        assert "Set-" not in consultas  # solo lee
        return resultado.stdout.decode("utf-8"), consultas.count("EnableClipboardHistory")

    return correr


def test_con_el_historial_apagado_sigue_sin_preguntar(esperar):
    salida, consultas = esperar(["0"], entrada="")

    assert "SIGUE CON LA LLAVE" in salida
    assert "Apágalo" not in salida
    assert consultas == 1


def test_con_el_historial_encendido_espera_hasta_que_se_apague(esperar):
    salida, consultas = esperar(["1", "1", "0"], entrada="\n\n")

    assert consultas == 3
    assert salida.count("Apágalo") == 2
    assert "SIGUE CON LA LLAVE" in salida


def test_con_el_historial_encendido_y_sin_nadie_que_lo_apague_no_llega_a_la_llave(esperar):
    salida, _ = esperar(["1", "1", "1"], entrada="\n")

    assert "Apágalo" in salida
    assert "SIGUE CON LA LLAVE" not in salida


def test_si_no_se_puede_leer_el_ajuste_pide_revisarlo(esperar):
    salida, _ = esperar([""], entrada="\n")

    assert "No pude leer" in salida
    assert "SIGUE CON LA LLAVE" in salida


def test_el_de_despliegue_espera_antes_de_pedir_la_primera_llave():
    etapas = DESPLIEGUE[DESPLIEGUE.index("\nTOTAL_STAGES=12\n") :]

    assert etapas.index(f"\n{ESPERAR}\n") < etapas.index("\npedir_llave ")
    assert etapas.index(f"\n{ESPERAR}\n") < etapas.index("Create API token")


def test_el_del_sat_espera_antes_de_cualquier_etapa():
    correr = funcion_de_bash(SAT, "run_wizard")

    assert correr.index(f"\n{ESPERAR}\n") < correr.index('"etapa_$n"')


@pytest.mark.parametrize(
    ("de_la_ventana", "codigo", "dice"),
    [(0, 0, "SIGUE LA ETAPA 8"), (1, 1, "bash scripts/asistente-sat.sh 7 8 9")],
    ids=["termina-bien", "falla"],
)
def test_la_etapa_del_token_limpia_el_portapapeles_termine_como_termine(
    tmp_path, de_la_ventana, codigo, dice
):
    """Si la ventana de la cuenta falla después de copiar el token, la etapa se detiene con el
    portapapeles ya limpio y dice cómo vaciarlo."""
    guion = tmp_path / "guion.sh"
    guion.write_text(
        "set -euo pipefail\nAPP=https://obra.test CUENTA=cuenta _STAGE_INDEX=7 TOTAL_STAGES=9\n"
        + MENSAJES
        + "stage() { :; }; pedir_app() { :; }; open_url() { :; }; pause() { :; }\n"
        + 'ok() { echo "$1"; }\n'
        + f"hacer() {{ return {de_la_ventana}; }}\n"
        + funcion_de_bash(SAT, "detener")
        + funcion_de_bash(SAT, VACIAR)
        + funcion_de_bash(SAT, "etapa_7")
        + "etapa_7\necho 'SIGUE LA ETAPA 8'\n",
        encoding="utf-8",
        newline="\n",
    )
    portapapeles = tmp_path / "portapapeles"
    portapapeles.write_text("el token", encoding="utf-8")

    resultado = correr_en_bash(
        guion.as_posix(),
        dobles={"powershell.exe": "", "clip.exe": 'cat > "$PORTAPAPELES"'},
        carpeta=tmp_path / "dobles",
        PORTAPAPELES=portapapeles.as_posix(),
    )

    salida = resultado.stdout.decode("utf-8")
    assert dice in salida
    assert resultado.returncode == codigo
    assert portapapeles.read_text(encoding="utf-8") == " "
    assert ("Borrar datos del portapapeles" in salida) is (de_la_ventana != 0)


@pytest.mark.parametrize("texto", ASISTENTES.values(), ids=ASISTENTES)
def test_al_terminar_dicen_como_vaciarlo(texto):
    """Después de cada `finish`, que limpia la pantalla."""
    renglones = [r.strip() for r in texto.splitlines()]
    finales = [i for i, r in enumerate(renglones) if r == "finish"]

    assert finales
    assert all(renglones[i + 1] == VACIAR for i in finales)
    assert "Borrar datos del portapapeles" in funcion_de_bash(texto, VACIAR)
