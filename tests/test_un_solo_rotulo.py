"""Los rótulos de lo que no tiene grupo se escriben en un solo lugar (spec #329): «Todo el
edificio» y «Sin área» (`presupuesto.agrupar`), «Sin manzana», «Sin etapa», «Fuera de los lotes» y
«La obra no tiene presupuestos con lotes…» (`presupuesto.ficha_del_lote`), «Sin partida de control»
(`presupuesto.partidas`), «Comparten almacén, bolsa, nómina y reporte de costo…» y
«De toda la obra: vivienda y urbanización» (`presupuesto.tipo_de_presupuesto`), «A nivel obra
(sin partida)» (`compras.previas`) y «Todas las obras» (`obras.asignaciones`). Las plantillas los
piden con `{% rotulo %}` o `{% de_toda_la_obra obra %}` (`presupuesto/templatetags/rotulos.py`),
con `partida.etiqueta_o_rotulo` o con la etiqueta del grupo; el código, con la constante.

La guarda busca el texto entre comillas en el código (no en las pruebas, las migraciones ni los
scripts) y fuera de los comentarios en las plantillas."""

import re
from pathlib import Path

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent

# Cada rótulo y el único archivo que lo escribe.
ROTULOS = {
    "Todo el edificio": "presupuesto/agrupar.py",
    "Sin área": "presupuesto/agrupar.py",
    "Sin manzana": "presupuesto/ficha_del_lote.py",
    "Sin etapa": "presupuesto/ficha_del_lote.py",
    "Fuera de los lotes": "presupuesto/ficha_del_lote.py",
    "La obra no tiene presupuestos con lotes: la etapa y la manzana filtran solo lotes.": (
        "presupuesto/ficha_del_lote.py"
    ),
    "Sin partida de control": "presupuesto/partidas.py",
    # «Vivienda» y «Urbanización» a secas no: son también otras palabras de la app (las
    # viviendas del prototipo, la vivienda horizontal, las áreas de urbanización).
    (
        "Comparten almacén, bolsa, nómina y reporte de costo; "
        "el avance y el programa se leen aparte."
    ): "presupuesto/tipo_de_presupuesto.py",
    "De toda la obra: vivienda y urbanización": "presupuesto/tipo_de_presupuesto.py",
    "A nivel obra (sin partida)": "compras/previas.py",
    "Todas las obras": "obras/asignaciones.py",
}

# `.claude` guarda los worktrees de los agentes (copias del repo en otras ramas) y `docs`, la
# guía visual, que cita los rótulos de las pantallas.
_FUERA = {
    ".venv",
    "node_modules",
    "migrations",
    "tests",
    "scripts",
    ".git",
    ".claude",
    "docs",
    "staticfiles",
}
_COMENTARIOS = re.compile(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}|\{#.*?#\}", re.S)


def _archivos(patron: str) -> list[Path]:
    return archivos(patron, _FUERA)


def escritos_a_mano(raiz: Path = RAIZ) -> list[str]:
    hallados = []
    for ruta in _archivos("*.py"):
        nombre = ruta.relative_to(raiz).as_posix()
        texto = ruta.read_text(encoding="utf-8")
        for rotulo, dueno in ROTULOS.items():
            if nombre != dueno and re.search(rf"[\"']{re.escape(rotulo)}[\"']", texto):
                hallados.append(f"{nombre}: «{rotulo}»")
    for ruta in _archivos("*.html"):
        texto = _COMENTARIOS.sub("", ruta.read_text(encoding="utf-8"))
        for rotulo in ROTULOS:
            if rotulo in texto:
                hallados.append(f"{ruta.relative_to(raiz).as_posix()}: «{rotulo}»")
    return hallados


def test_ningun_rotulo_se_escribe_fuera_de_su_lugar():
    hallados = escritos_a_mano()
    assert not hallados, "Usa la constante o {% rotulo %}:\n" + "\n".join(hallados)


def test_la_guarda_ve_cada_rotulo_donde_vive():
    """El control positivo: cada rótulo sí está en su archivo, así que la guarda lo reconocería
    escrito en otro."""
    for rotulo, dueno in ROTULOS.items():
        assert rotulo in (RAIZ / dueno).read_text(encoding="utf-8"), rotulo


def test_la_guarda_lee_el_codigo_y_las_plantillas_que_piden_los_rotulos():
    """El otro control positivo: el recorrido sí da el código de cada rótulo y las plantillas que
    los piden; si no diera ningún archivo, la guarda pasaría sin haber leído nada."""
    codigo = {ruta.relative_to(RAIZ).as_posix() for ruta in _archivos("*.py")}
    plantillas = {ruta.relative_to(RAIZ).as_posix() for ruta in _archivos("*.html")}
    con_rotulo = {
        "avance/templates/avance/obra.html",
        "compras/templates/compras/_lotes.html",
        "presupuesto/templates/presupuesto/_etiqueta_de_ubicacion.html",
    }

    assert set(ROTULOS.values()) <= codigo
    assert con_rotulo <= plantillas
    for relativo in con_rotulo:
        assert "{% rotulo " in (RAIZ / relativo).read_text(encoding="utf-8"), relativo
