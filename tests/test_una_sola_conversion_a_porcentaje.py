"""La cantidad acumulada se convierte a % en un solo lugar: las reglas del avance
(`avance.reglas.porcentaje_de`; #23 de la spec #20, ADR 0031). Ahí el 100 solo llega si la
cantidad completa el total y lo demás se trunca con decimales exactos; una copia en una vista o en
una plantilla (la cantidad por 100 entre su total, o esa división truncada) podría redondear, usar
punto flotante o dar 100 sin completar, y la pantalla diría otro % que el guardado.

Una conversión es una cuenta que multiplica por 100 y divide, en la que entra una cantidad (un
nombre con «cant», como `cantidad` o `medida_cantidad`, o la `hecha` de `reglas.Cantidad`) o
el total de una medida (un nombre con «medida»); en una plantilla, también `widthratio` con una
cantidad. El % físico, lo devengado y los demás que multiplican un importe por un % entre 100 no
convierten una cantidad y no la disparan. El % en vivo de la pantalla, en JavaScript, es la otra
copia, que la spec pide con aritmética entera escalada y vigilan sus pruebas en el navegador."""

import re
from pathlib import Path

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent
DONDE_VIVE = "avance/reglas.py"
# Lo oculto (`.claude`, `.venv`, `.git`) y `node_modules` los poda el recorrido común.
_FUERA = {"migrations", "tests", "scripts", "docs"}

_CANTIDAD = r"[\w.]*(?:cant\w*|hecha)\b"
CONVERSIONES = [
    # cantidad × 100 ÷ total (o `//`), con o sin paréntesis: «(cantidad * 100) // total»
    re.compile(rf"{_CANTIDAD}\s*\)?\s*\*\s*100\b[^\n]*?/"),
    # 100 × cantidad ÷ total
    re.compile(rf"\b100\s*\*\s*\(?\s*{_CANTIDAD}[^\n]*?/"),
    # cantidad ÷ total × 100, también truncada: «int(cantidad / total * 100)»
    re.compile(rf"{_CANTIDAD}\s*//?[^\n]*?\*\s*100\b"),
    # lo que sea × 100 ÷ el total de una medida
    re.compile(r"\*\s*100\s*\)?\s*//?\s*\(?\s*[\w.]*medida"),
    # en una plantilla: {% widthratio cantidad total 100 %}
    re.compile(rf"widthratio\s+{_CANTIDAD}\s+\S+\s+100\b"),
]


def _archivos():
    for patron in ("*.py", "*.html"):
        for ruta in archivos(patron, _FUERA):
            yield ruta.relative_to(RAIZ).as_posix(), ruta.read_text(encoding="utf-8")


def conversiones(relativo: str, texto: str) -> list[str]:
    """Cada conversión de una cantidad a % escrita en el archivo, «archivo:línea: lo hallado»,
    fuera de las reglas del avance."""
    if relativo == DONDE_VIVE:
        return []
    hallados = []
    for numero, linea in enumerate(texto.splitlines(), start=1):
        for patron in CONVERSIONES:
            if encontrada := patron.search(linea):
                hallados.append(f"{relativo}:{numero}: {encontrada.group(0).strip()}")
                break
    return hallados


def test_nadie_convierte_una_cantidad_a_porcentaje_fuera_de_las_reglas_del_avance():
    hallados = [h for relativo, texto in _archivos() for h in conversiones(relativo, texto)]

    assert hallados == [], "Usa avance.reglas.porcentaje_de:\n" + "\n".join(hallados)


def test_la_guarda_lee_el_codigo_y_las_plantillas_del_avance():
    """El control positivo: el recorrido sí da las reglas del avance, el código que hace otras
    cuentas con 100 y las plantillas; si no diera ningún archivo, la guarda pasaría sin haber
    leído nada."""
    leidos = {relativo for relativo, _ in _archivos()}

    assert {
        DONDE_VIVE,
        "avance/porcentajes.py",
        "subcontratos/contratos.py",
        "reportes/costo.py",
        "avance/templates/avance/partida.html",
        "avance/templates/avance/hoja.html",
    } <= leidos


def test_la_guarda_ve_una_conversion_sembrada_en_una_vista_y_la_nombra():
    vista = "avance/views.py"

    for sembrada in (
        "paso = int(cantidad * 100 / total)",
        "paso = (medida_cantidad * 100) // medida_total",
        "paso = math.floor(100 * valor.hecha / medida.total)",
        "paso = int(fila.cantidad / fila.total * 100)",
        "paso = int(hecho * 100 / medida.total)",
    ):
        (hallado,) = conversiones(vista, f"def partida(request):\n    {sembrada}\n")
        assert hallado.startswith(f"{vista}:2: "), sembrada


def test_la_guarda_ve_una_conversion_sembrada_en_una_plantilla():
    plantilla = "avance/templates/avance/partida.html"
    sembrada = "<p>{% widthratio c.medida_cantidad c.medida_total 100 %} %</p>"

    assert conversiones(plantilla, sembrada) == [
        f"{plantilla}:1: widthratio c.medida_cantidad c.medida_total 100"
    ]


def test_en_las_reglas_del_avance_la_conversion_no_pone_roja_la_guarda():
    reglas = (RAIZ / DONDE_VIVE).read_text(encoding="utf-8")

    assert conversiones(DONDE_VIVE, reglas) == []
    # Control positivo: la misma conversión, en otro archivo, sí la pone roja.
    assert conversiones("avance/otras_reglas.py", reglas) != []


def test_el_fisico_y_lo_devengado_que_multiplican_un_importe_por_un_porcentaje_no_la_disparan():
    for relativo in ("avance/porcentajes.py", "subcontratos/contratos.py", "reportes/costo.py"):
        texto = (RAIZ / relativo).read_text(encoding="utf-8")
        assert re.search(r"\*\s*100\b|/\s*100\b", texto), relativo  # sí hacen cuentas con 100
        assert conversiones(relativo, texto) == [], relativo
    for cuenta in (
        "ponderado += importe * paso / 100",
        "return self.ponderado * 100 / self.peso",
        "return centavos(precio * (paso - anterior) / 100)",
        "de_costo = real_acumulado * 100 / total",
    ):
        assert conversiones("avance/porcentajes.py", cuenta) == [], cuenta
