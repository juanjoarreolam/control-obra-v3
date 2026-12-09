"""El % de una captura de avance se pinta con un solo formato (`avance.porciento`, en las
plantillas el filtro `porciento` de `{% load del_avance %}`), para cualquier entero de 0 a 100
(#22, spec #20). La etiqueta de los pasos (`get_paso_display`) ya no sirve para una captura: sin la
lista de opciones, la plantilla la pinta vacía sin avisar. Tampoco un % escrito a mano, una variable
sin filtro seguida de « %» (`{{ c.paso }} %`, `{{ r.anterior }} %`), que cada pantalla
escribiría a su manera: se vigila cualquiera, no solo la que se llama `paso`, porque el paso
estimado, el base o el de cuando salió del alcance de un contrato también son un % de avance. Los
demás % de la app (IVA, retenciones, el % físico) pasan por `floatformat` y no la ponen roja.

La actividad programada del programa sigue en pasos (su cambio va en la spec del programa): su
etiqueta y sus pasos escritos a mano no ponen roja la guarda."""

import re
from pathlib import Path

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent

# Las pantallas del programa pintan los pasos de la actividad programada, que siguen en pasos.
DEL_PROGRAMA = "programa/"
# Lo oculto (`.claude`, `.venv`, `.git`) y `node_modules` los poda el recorrido común.
_FUERA = {"migrations", "tests", "scripts", "docs"}

ETIQUETA_DE_LOS_PASOS = re.compile(r"get_paso_display")
A_MANO = re.compile(r"\{\{\s*[\w.]+\s*\}\}\s*%")
_COMENTARIOS = re.compile(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}|\{#.*?#\}", re.S)


def _archivos(patron: str):
    for ruta in archivos(patron, _FUERA):
        yield ruta.relative_to(RAIZ).as_posix(), ruta.read_text(encoding="utf-8")


def a_mano_en_plantilla(relativo: str, html: str) -> list[str]:
    """Lo que pinta el % de una captura sin el formato común en una plantilla: la etiqueta de los
    pasos o el paso seguido de « %». Fuera de las del programa y sin contar los comentarios."""
    if relativo.startswith(DEL_PROGRAMA):
        return []
    sin_comentarios = _COMENTARIOS.sub("", html)
    hallados = ETIQUETA_DE_LOS_PASOS.findall(sin_comentarios)
    hallados += A_MANO.findall(sin_comentarios)
    return [f"{relativo}: {hallado}" for hallado in hallados]


def a_mano_en_codigo(relativo: str, codigo: str) -> list[str]:
    """La etiqueta de los pasos en el código, fuera del programa: la representación de texto de una
    captura o de un paso del saldo hecha con ella."""
    if relativo.startswith(DEL_PROGRAMA):
        return []
    return [f"{relativo}: {hallado}" for hallado in ETIQUETA_DE_LOS_PASOS.findall(codigo)]


def test_ninguna_plantilla_pinta_a_mano_el_porcentaje_de_una_captura():
    hallados = [
        h for relativo, html in _archivos("*.html") for h in a_mano_en_plantilla(relativo, html)
    ]

    assert hallados == [], "Usa {{ x.paso|porciento }}:\n" + "\n".join(hallados)


def test_ningun_codigo_pinta_el_porcentaje_de_una_captura_con_la_etiqueta_de_los_pasos():
    hallados = [
        h for relativo, codigo in _archivos("*.py") for h in a_mano_en_codigo(relativo, codigo)
    ]

    assert hallados == [], "Usa avance.porciento.porciento:\n" + "\n".join(hallados)


def test_la_guarda_ve_la_etiqueta_de_los_pasos_y_el_paso_a_mano_en_una_plantilla():
    nueva = "cobro/templates/cobro/nueva.html"

    assert a_mano_en_plantilla(nueva, "<span>{{ foto.captura.get_paso_display }}</span>") == [
        f"{nueva}: get_paso_display"
    ]
    assert a_mano_en_plantilla(nueva, "<span>{{ c.paso }} %</span>") == [
        f"{nueva}: {{{{ c.paso }}}} %"
    ]
    assert a_mano_en_plantilla(nueva, "<span>{{paso}}%</span>") == [f"{nueva}: {{{{paso}}}}%"]
    # Cualquier % de avance escrito a mano, no solo el que se llama `paso`.
    assert a_mano_en_plantilla(nueva, "<td>{{ r.anterior }} %</td>") == [
        f"{nueva}: {{{{ r.anterior }}}} %"
    ]
    # En un comentario no pinta nada.
    assert a_mano_en_plantilla(nueva, "{# {{ c.paso }} % #}<span></span>") == []


def test_la_guarda_ve_la_representacion_de_texto_con_la_etiqueta_de_los_pasos():
    modelo = "avance/models.py"
    codigo = 'return f"{self.partida.en(self.lote)}: {self.get_paso_display()}"\n'

    assert a_mano_en_codigo(modelo, codigo) == [f"{modelo}: get_paso_display"]


def test_control_las_pantallas_del_porcentaje_de_una_captura_usan_el_formato_comun():
    """El control positivo: cada lugar que pinta el % de una captura lo hace con el filtro, y la
    representación de texto con el formato común; así la guarda vigila algo que existe. Y su
    recorrido sí da esos archivos: si no diera ninguno, pasaría sin haber leído nada."""
    con_el_filtro = [
        "cobro/templates/cobro/fotos.html",
        "avance/templates/avance/_fila.html",
        "avance/templates/avance/partida.html",
        "avance/templates/avance/_partida_en_el_lote.html",
        "avance/templates/avance/saldo_lote.html",
        "subcontratos/templates/subcontratos/_renglones.html",
        "subcontratos/templates/subcontratos/_lote_del_alcance.html",
        "subcontratos/templates/subcontratos/contrato.html",
        "reportes/templates/reportes/_filas_por_partida.html",
    ]
    for relativo in con_el_filtro:
        html = (RAIZ / relativo).read_text(encoding="utf-8")
        assert "|porciento" in html and "del_avance" in html, relativo
        assert a_mano_en_plantilla(relativo, html) == [], relativo
    modelos = (RAIZ / "avance/models.py").read_text(encoding="utf-8")
    assert modelos.count("porciento(self.paso)") == 2  # la captura y el paso del saldo
    assert set(con_el_filtro) <= {relativo for relativo, _ in _archivos("*.html")}
    assert "avance/models.py" in {relativo for relativo, _ in _archivos("*.py")}


def test_la_actividad_programada_sigue_en_pasos_sin_poner_roja_la_guarda():
    """La actividad programada conserva su etiqueta de pasos y sus pasos escritos a mano; la misma
    plantilla fuera del programa sí pondría roja la guarda."""
    modelo = (RAIZ / "programa/models.py").read_text(encoding="utf-8")
    assert "get_paso_display" in modelo
    assert a_mano_en_codigo("programa/models.py", modelo) == []
    plantilla = (RAIZ / "programa/templates/programa/_sugerencia.html").read_text(encoding="utf-8")
    assert A_MANO.search(plantilla)
    assert a_mano_en_plantilla("programa/templates/programa/_sugerencia.html", plantilla) == []
    assert a_mano_en_plantilla("avance/templates/avance/_sugerencia.html", plantilla) != []
