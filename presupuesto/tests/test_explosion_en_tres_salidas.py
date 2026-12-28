"""La pantalla, el Excel y la impresión de la explosión, con las mismas opciones, traen las mismas
filas y los mismos totales (spec #515, «Testing Decisions»; #522 y #523). Se comparan leyendo las
tres salidas, no `explotar`: cada insumo con su cantidad y sus dos importes, el total y, dividida,
cada sección (por presupuesto, en la de la obra) con sus filas y su subtotal.

Las cifras se comparan como números: la pantalla y la hoja pintan las cantidades a cuatro
decimales y los importes a centavos; el Excel lleva la cantidad completa (se redondea igual para
compararla) y los importes a centavos."""

import io
import re
from decimal import ROUND_HALF_UP, Decimal
from html import unescape

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.tests.utiles import (
    MUROS_DEL_1,
    modificado_en_opus,
    obra_de_dos_presupuestos,
    prototipo_de_partidas_de_opus,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

VERTICAL = 3  # «Vivienda vertical», con los tres edificios del prototipo
_CUATRO = Decimal("0.0001")


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def compras(client, obra):
    usuario = crear_usuario("compras-tres-salidas")
    asignar(usuario, "compras", obra)
    client.force_login(usuario)
    return client


def _cifra(valor):
    """Una celda o un texto como número si lo es («1,476.56», «$3,686.36»); si no, el texto."""
    if isinstance(valor, int | float):
        return Decimal(str(valor))
    if isinstance(valor, str):
        limpio = valor.replace("$", "").replace(",", "").strip()
        if re.fullmatch(r"-?\d+(\.\d+)?", limpio):
            return Decimal(limpio)
        return valor.strip()
    return valor


def _cantidad(valor):
    cifra = _cifra(valor)
    return cifra.quantize(_CUATRO, ROUND_HALF_UP) if isinstance(cifra, Decimal) else cifra


def _filas_de_la_pagina(html) -> list[tuple]:
    return [
        (
            texto(elemento(fila, "[data-clave]")),
            _cantidad(texto(elemento(fila, "[data-cantidad]"))),
            _cifra(texto(elemento(fila, "[data-importe-a-salario-base]"))),
            _cifra(texto(elemento(fila, "[data-importe-a-salario-real]"))),
        )
        for fila in elementos(html, "[data-insumo]")
    ]


def _importes_de_la_pagina(html, que) -> tuple:
    return tuple(
        _cifra(texto(elemento(html, f"[data-{que}-a-salario-{salario}]")))
        for salario in ("base", "real")
    )


def _de_la_pagina(html, nombres: dict[str, str]) -> dict:
    """Lo que trae la pantalla o la hoja de impresión: las filas y el total, y cada sección por
    (presupuesto, etiqueta) con sus filas y su subtotal. `nombres`: el de cada presupuesto por su
    pk, como lo dice el Excel."""
    total = elemento(html, "[data-total]")
    secciones = {}
    for suyo in elementos(html, "[data-presupuesto]") or [html]:
        pk = re.match(r'<[^>]* data-presupuesto="(\d+)"', suyo)
        presupuesto = nombres[pk[1]] if pk else None
        for seccion in elementos(suyo, "[data-seccion]"):
            etiqueta = unescape(re.match(r'<tbody[^>]* data-seccion="([^"]*)"', seccion)[1])
            secciones[(presupuesto, etiqueta)] = (
                _filas_de_la_pagina(seccion),
                _importes_de_la_pagina(seccion, "subtotal"),
            )
    return {
        "filas": _filas_de_la_pagina(total),
        "total": _importes_de_la_pagina(total, "total"),
        "secciones": secciones,
    }


def _del_excel(contenido: bytes) -> dict:
    (hoja,) = load_workbook(io.BytesIO(contenido)).worksheets
    bloques = [[]]
    for renglon in hoja.iter_rows(values_only=True):
        if all(celda is None for celda in renglon):
            bloques.append([])
        else:
            bloques[-1].append(renglon)
    _, (columnas, *filas), *pie = bloques
    filas = [dict(zip(columnas, fila, strict=False)) for fila in filas]
    totales = [dict(zip(columnas, fila, strict=False)) for fila in (pie[0] if pie else [])]

    def fila(f):
        return (
            f["Clave"],
            _cantidad(f["Cantidad"]),
            _cifra(f["A salario base"]),
            _cifra(f["A salario real"]),
        )

    def importes(t):
        return (_cifra(t["A salario base"]), _cifra(t["A salario real"]))

    secciones = {}
    for f in filas:
        if f["División"] is not None:
            secciones.setdefault((f["Presupuesto"], f["División"]), []).append(fila(f))
    subtotales = {
        (t["Presupuesto"], t["División"]): importes(t) for t in totales if t["Insumo"] == "Subtotal"
    }
    (total,) = [t for t in totales if t["Insumo"].startswith("Total")]
    sin_dividir = [fila(f) for f in filas if f["División"] is None]
    return {
        "filas": sin_dividir,
        "total": importes(total),
        "secciones": {llave: (suyas, subtotales[llave]) for llave, suyas in secciones.items()},
    }


def _tres(client, pantalla, excel, impresa, consulta, nombres) -> tuple[dict, dict, dict]:
    def html(url):
        respuesta = client.get(url + consulta)
        assert respuesta.status_code == 200
        return respuesta.text

    archivo = client.get(excel + consulta)
    assert archivo.status_code == 200
    return (
        _de_la_pagina(html(pantalla), nombres),
        _del_excel(archivo.content),
        _de_la_pagina(html(impresa), nombres),
    )


def _iguales(pantalla, excel, impresa, *, dividida: bool) -> None:
    assert pantalla["filas"] == impresa["filas"]
    assert pantalla["total"] == excel["total"] == impresa["total"]
    assert all(isinstance(cifra, Decimal) for cifra in pantalla["total"])
    assert len(pantalla["filas"]) >= 6
    if dividida:
        # El Excel no repite la tabla del total: cada insumo va en su sección.
        assert excel["filas"] == []
        assert pantalla["secciones"] == excel["secciones"] == impresa["secciones"]
        assert len(pantalla["secciones"]) >= 3
    else:
        assert pantalla["filas"] == excel["filas"]
        assert pantalla["secciones"] == excel["secciones"] == impresa["secciones"] == {}


@pytest.mark.parametrize("division", ["sin", "concepto", "partida-de-opus"])
def test_las_tres_salidas_de_un_renglon_traen_las_mismas_filas_y_totales(compras, obra, division):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    renglon = renglon_de_opus(presupuesto, VERTICAL).pk
    rutas = [
        reverse(f"presupuesto:{ruta}", args=[presupuesto.pk, renglon])
        for ruta in ("explosion", "explosion_excel", "explosion_impresa")
    ]

    pantalla, excel, impresa = _tres(compras, *rutas, f"?division={division}", {})

    _iguales(pantalla, excel, impresa, dividida=division != "sin")


@pytest.mark.parametrize("division", ["sin", "concepto", "partida-de-opus"])
def test_las_tres_salidas_de_la_obra_traen_las_mismas_filas_y_totales(compras, obra, division):
    presupuestos = obra_de_dos_presupuestos(obra)
    nombres = {str(p.pk): p.nombre for p in presupuestos}
    rutas = [
        reverse(f"presupuesto:{ruta}", args=[obra.pk])
        for ruta in (
            "explosion_de_la_obra",
            "explosion_de_la_obra_excel",
            "explosion_de_la_obra_impresa",
        )
    ]

    pantalla, excel, impresa = _tres(compras, *rutas, f"?division={division}", nombres)

    _iguales(pantalla, excel, impresa, dividida=division != "sin")
    if division != "sin":
        # Cada presupuesto con sus secciones.
        assert {presupuesto for presupuesto, _ in pantalla["secciones"]} == set(nombres.values())


def test_la_de_una_version_anterior_avisa_en_las_tres_que_sus_insumos_son_los_de_hoy(compras, obra):
    """La versión 1 trae el cemento en bulto y la 2, en kg: el insumo es uno solo en la obra, así
    que la explosión de la 1 también lo dice en kg."""
    presupuesto = publicar_sintetico(obra).presupuesto
    en_kg = recursos_con("MAT-CEM", UnidadMedida="kg")
    publicar_sintetico(obra, modificado_en_opus(recursos=en_kg))
    args = [presupuesto.pk, renglon_de_opus(presupuesto, MUROS_DEL_1).pk]

    def de_la_version(numero):
        """Lo que avisan la pantalla, la hoja de impresión y el Excel, y el renglón del cemento en
        cada una."""
        avisos, cemento = [], []
        for ruta in ("explosion", "explosion_impresa"):
            html = compras.get(
                reverse(f"presupuesto:{ruta}", args=args) + f"?version={numero}"
            ).text
            avisos.append([texto(a) for a in elementos(html, "[data-insumos-de-hoy]")])
            total = elementos(elemento(html, "[data-total]"), "[data-insumo]")
            cemento += [texto(fila) for fila in total if "MAT-CEM" in fila]
        excel = compras.get(
            reverse("presupuesto:explosion_excel", args=args) + f"?version={numero}"
        )
        (hoja,) = load_workbook(io.BytesIO(excel.content)).worksheets
        renglones = list(hoja.iter_rows(values_only=True))
        avisos.append([r[1] for r in renglones if r[0] == "Nota"])
        cemento += [" ".join(str(c) for c in r if c) for r in renglones if "MAT-CEM" in r]
        return avisos, cemento

    aviso = (
        "Las cantidades son las de la versión 1, pero la unidad, la descripción y el tipo de cada "
        "insumo son los de hoy: pudieron cambiar desde entonces."
    )
    avisos, cemento = de_la_version(1)
    assert avisos == [[aviso]] * 3
    assert len(cemento) == 3 and all(" kg " in fila for fila in cemento)
    # Control: la vigente trae el mismo cemento en kg y no avisa nada.
    avisos, cemento = de_la_version(2)
    assert avisos == [[], [], []]
    assert len(cemento) == 3 and all(" kg " in fila for fila in cemento)
