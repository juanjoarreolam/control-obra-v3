"""El repo es público: ningún archivo versionado nombra a una empresa, una obra o un RFC reales
de quienes usan la app. Los ejemplos de las pruebas, de la demo y de los documentos usan nombres
inventados («Inmobiliaria Zafiro», «el prototipo de demostración»).

La lista de lo que no se escribe va en huellas SHA-256, no en texto, para que esta guarda no
vuelva a publicar los nombres que vigila. De cada archivo se sacan los candidatos con forma de
nombre o de RFC, en minúsculas y con una sola forma de separar sus partes (las separen espacios,
saltos de línea, guiones o guiones bajos), y se compara la huella de cada uno con la lista."""

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
TOPE_DE_TAMANO = 1_000_000  # bytes: más que eso no es texto que alguien escriba a mano

# Las huellas de lo que no se escribe en el repo, ya normalizado como sale de _candidatos.
PROHIBIDAS = {
    "fa8722faa515a56500cc788bf770a66f04f0f7a24a3c9114790bd01b16d3b265",  # palabra número
    "fc5ce3865721ca8111e10ff9907d8264d42ab5bcaac1773d2d2256e2fc7c2470",  # inmobiliaria palabra
    "c1ebfd860a3269c22efe91aee563e8a54b81c6ba5a31e5f2487fa5d519ffc2ad",  # raíz de un RFC
    "babd5a2bb9b05a09e86f15a9c630b799d4df0ae08ab4c50c90af956dadf56ac9",  # raíz de un RFC
    "3c0283dd66f6050d2eb7eea7a3f2a2f64119ee7eaea7a8f4007a9fcbc45c9fd3",  # raíz de un RFC
    "6136639a8b9452f7f8c42b7c13cede5872e64aab1c69f7465e7f15a576cf60c3",  # letra-número
}

_LETRA = "a-záéíóúüñ"
_SEPARA = r"[\s_-]"  # lo que puede ir entre las partes de un nombre o de un RFC
# Un RFC: tres o cuatro letras y la fecha, con o sin la homoclave. Cuenta su raíz, letras y
# fecha, para que tampoco pase con otra homoclave ni sin ella.
_RFC = re.compile(rf"(?<![a-z0-9ñ&])([a-zñ&]{{3,4}}){_SEPARA}?(\d{{6}})(?!\d)")
_PALABRA_NUMERO = re.compile(rf"(?<![{_LETRA}])([{_LETRA}]+){_SEPARA}*(\d+)(?!\d)")
_INMOBILIARIA = re.compile(rf"inmobiliaria{_SEPARA}+([{_LETRA}]+)")
_LETRA_NUMERO = re.compile(rf"(?<![{_LETRA}0-9-])([{_LETRA}]){_SEPARA}+(\d+)(?!\d)")


def _huella(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _candidatos(texto: str) -> set[str]:
    """Lo que en el texto tiene forma de nombre o de RFC, en minúsculas."""
    texto = texto.lower()
    candidatos = {letras + fecha for letras, fecha in _RFC.findall(texto)}
    candidatos.update(f"{palabra} {numero}" for palabra, numero in _PALABRA_NUMERO.findall(texto))
    candidatos.update(f"inmobiliaria {palabra}" for palabra in _INMOBILIARIA.findall(texto))
    candidatos.update(f"{letra}-{numero}" for letra, numero in _LETRA_NUMERO.findall(texto))
    return candidatos


def _versionados():
    salida = subprocess.run(
        ["git", "ls-files", "-z"], cwd=RAIZ, capture_output=True, check=True
    ).stdout
    return [nombre for nombre in salida.decode("utf-8").split("\0") if nombre]


def _archivos_que_nombran(prohibidas: set[str]) -> dict[str, int]:
    """Cada archivo versionado de texto con algún candidato cuya huella está en la lista, con
    cuántos trae. Se salta los binarios y los de más de un mega."""
    encontrados = {}
    for nombre in _versionados():
        ruta = RAIZ / nombre
        if not ruta.is_file() or ruta.stat().st_size > TOPE_DE_TAMANO:
            continue
        contenido = ruta.read_bytes()
        if b"\0" in contenido:
            continue
        texto = contenido.decode("utf-8", errors="ignore")
        nombrados = {c for c in _candidatos(texto) if _huella(c) in prohibidas}
        if nombrados:
            encontrados[nombre] = len(nombrados)
    return encontrados


def test_ningun_archivo_versionado_nombra_a_quien_usa_la_app():
    assert _archivos_que_nombran(PROHIBIDAS) == {}


def test_la_guarda_halla_un_nombre_de_la_lista_en_lo_versionado():
    """Control: con la huella de un nombre inventado que sí está en el repo, lo halla."""
    encontrados = _archivos_que_nombran({_huella("inmobiliaria zafiro")})

    assert "compras/tests/test_rfc.py" in encontrados
    assert "subcontratos/tests/utiles.py" in encontrados


def test_un_rfc_cuenta_por_su_raiz_con_o_sin_espacios_y_en_mayusculas():
    assert _candidatos("rfc=IZA180101AB2") >= {"iza180101"}
    assert _candidatos("«iza 180101 ab2»") >= {"iza180101"}
    assert _candidatos("IZA180101CD9") >= {"iza180101"}  # otra homoclave, misma raíz


@pytest.mark.parametrize(
    "escrito",
    ["IZA180101", "rfc: IZA180101.", "IZA-180101-AB2", "IZA_180101_AB2", "iza 180101\nab2"],
)
def test_un_rfc_cuenta_por_su_raiz_sin_homoclave_o_con_guiones(escrito):
    assert "iza180101" in _candidatos(escrito)


@pytest.mark.parametrize(
    "escrito, nombre",
    [
        ("Torre  12", "torre 12"),
        ("TORRE\n12", "torre 12"),
        ("Torre-12", "torre 12"),
        ("torre_12", "torre 12"),
        ("Torre12", "torre 12"),
        ("Inmobiliaria  Zafiro", "inmobiliaria zafiro"),
        ("INMOBILIARIA\nZAFIRO", "inmobiliaria zafiro"),
        ("inmobiliaria-zafiro", "inmobiliaria zafiro"),
        ("inmobiliaria_zafiro", "inmobiliaria zafiro"),
        ("prototipo X 7", "x-7"),
        ("prototipo X_7", "x-7"),
    ],
)
def test_los_nombres_cuentan_con_cualquier_separacion_entre_sus_partes(escrito, nombre):
    assert nombre in _candidatos(escrito)


def test_los_nombres_cuentan_en_minusculas():
    assert _candidatos("La obra Torre 12 de INMOBILIARIA ZAFIRO, prototipo X-7.") >= {
        "torre 12",
        "inmobiliaria zafiro",
        "x-7",
    }
