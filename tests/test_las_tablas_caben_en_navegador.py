"""Las tablas anchas caben en su pantalla, en Chromium (fixture `navegador`) y sobre la demo de la
guía (`scripts/guia/`), que trae documentos, montos y nombres de todos los módulos.

`DESIGN.md` lo promete dos veces: en una laptop (1280 px, con las barras de desplazamiento a la
vista) ninguna pantalla esconde de lado lo que se lee, y en el celular ninguna tabla se desplaza de
lado. Sembrar la demo tarda: todo va en una sola prueba, que junta lo que falla."""

import pytest

from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, se_desborda
from tests.test_sembradores_de_la_guia import sembrar_demo  # noqa: F401 (es un fixture)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_LAS_TABLAS = """() => [...document.querySelectorAll('.tabla')]
  .filter(caja => caja.clientWidth)
  .map(caja => ({
    faltan: caja.scrollWidth - caja.clientWidth,
    columnas: [...caja.querySelectorAll('thead th')].map(th => th.textContent.trim()),
  }))"""


@pytest.fixture
def demo(sembrar_demo):  # noqa: F811
    """Las rutas de la demo sembrada, con los pk de lo que cada una abre."""
    sembrar_demo.sembrar()
    from almacen.models import Traspaso
    from compras.models import Comprobante, Empresa, Pedido
    from obras.models import Obra
    from subcontratos.models import EstadoDeEstimacion, EstimacionDeSubcontrato

    obra = Obra.objects.get(nombre="Residencial Los Fresnos")
    por_autorizar = EstimacionDeSubcontrato.objects.get(estado=EstadoDeEstimacion.POR_AUTORIZAR)
    return {
        "obra": obra.pk,
        "presupuesto": obra.presupuestos.order_by("pk").first().pk,
        "contrato": por_autorizar.contrato_id,
        "estimacion": por_autorizar.pk,
        "traspaso": Traspaso.objects.order_by("pk").first().pk,
        "empresa": Empresa.objects.get().pk,
        "pedido": Pedido.objects.get(numero=1).pk,
        "factura": Comprobante.objects.get(folio="21377").pk,
    }


# La última columna de la tabla más ancha de cada pantalla: el control de que sí está y se midió.
EN_LA_LAPTOP = [
    ("contabilidad", "/compras/obra/{obra}/cuadre/", "Saldo"),
    ("direccion", "/subcontratos/estimacion/{estimacion}/", "Líquido"),
    (
        "compras",
        "/compras/facturas/?empresa={empresa}&pestana=pedidos_por_facturar&pedido={pedido}"
        "&desplegada={factura}",
        "Importe sin IVA",
    ),
    ("contabilidad", "/pagos/", "Fechas"),
    ("direccion", "/pagos/reporte/", "Retenido por devolver"),
    ("direccion", "/reportes/obra/{obra}/costo/", "Desviación"),
    ("direccion", "/reportes/obra/{obra}/bolsa/", "Recibido"),
    ("direccion", "/presupuestos/obra/{obra}/explosion/", "A salario real"),
    ("control", "/almacen/obra/{obra}/salidas/", "Cantidad"),
    ("direccion", "/almacen/obra/{obra}/existencias/", "Unidad de compra"),
]

EN_EL_CELULAR = [
    ("control", "/presupuestos/{presupuesto}/partidas/"),
    ("direccion", "/almacen/traspasos/{traspaso}/?obra={obra}"),
    ("contabilidad", "/pagos/"),
    ("direccion", "/pagos/reporte/"),
    ("direccion", "/pagos/retenido/"),
    ("contabilidad", "/compras/obra/{obra}/cuadre/"),
    ("direccion", "/subcontratos/estimacion/{estimacion}/"),
]


def test_ninguna_tabla_de_la_demo_esconde_columnas_en_la_laptop_ni_se_sale_en_el_celular(
    navegador, demo
):
    from django.contrib.auth import get_user_model

    usuarios = {u.username: u for u in get_user_model().objects.all()}

    def la_abre(quien, ruta, ancho, **como):
        return abrir(navegador, usuarios[quien], ruta.format(**demo), ancho, **como)

    fallas = []
    for quien, ruta, ultima in EN_LA_LAPTOP:
        pagina = la_abre(quien, ruta, LAPTOP, barras=True)
        tablas = pagina.evaluate(_LAS_TABLAS)
        if ultima not in [tabla["columnas"][-1] for tabla in tablas if tabla["columnas"]]:
            fallas.append(f"{ruta}: no está la tabla que termina en «{ultima}»: {tablas}")
        fallas += [
            f"{ruta}: a la tabla que termina en «{t['columnas'][-1:]}» le faltan {t['faltan']} px"
            for t in tablas
            if t["faltan"] > 0
        ]
        pagina.close()

    # En esas tablas, cada persona de la lista de salidas se lee con su rol, sin puntos suspensivos.
    pagina = la_abre("control", "/almacen/obra/{obra}/salidas/", LAPTOP, barras=True)
    personas = pagina.locator(".salidas__persona")
    assert personas.filter(has_text="(almacen)").count() > 0
    fallas += [
        f"en Salidas se corta «{personas.nth(i).inner_text()}»"
        for i in range(personas.count())
        if se_desborda(personas.nth(i))
    ]
    pagina.close()

    # La cifra tenue sigue siendo celda: a la derecha, bajo su encabezado y con la raya del renglón.
    pagina = la_abre("direccion", "/nomina/obra/{obra}/comparacion/", LAPTOP)
    a_salario_real = pagina.locator("[data-a-salario-real]")
    assert a_salario_real.count() > 1
    fallas += [
        f"«A salario real» no es una celda más: {estilo}"
        for estilo in a_salario_real.evaluate_all(
            "celdas => celdas.map(e => { const s = getComputedStyle(e);"
            " return s.display + ' ' + s.textAlign; })"
        )
        if estilo != "table-cell right"
    ]
    pagina.close()

    # En los datos del contrato, el rótulo y el dato van a la mitad, y la empresa se lee entera.
    pagina = la_abre("direccion", "/subcontratos/{contrato}/", LAPTOP)
    empresa = pagina.locator("[data-empresa-del-contrato]")
    ancho_del_dato, ancho_de_la_lista = empresa.evaluate(
        "e => [e.offsetWidth, e.closest('dl').clientWidth]"
    )
    assert "Inmobiliaria Zafiro SA de CV" in empresa.inner_text()
    if se_desborda(empresa) or ancho_del_dato > ancho_de_la_lista / 2 + 1:
        fallas.append(f"la empresa del contrato mide {ancho_del_dato} de {ancho_de_la_lista} px")
    pagina.close()

    for quien, ruta in EN_EL_CELULAR:
        pagina = la_abre(quien, ruta, CELULAR)
        assert pagina.locator("#contenido h1").count() == 1  # control: abrió la pantalla
        if (ancho := ancho_de_la_pagina(pagina)) > CELULAR:
            fallas.append(f"{ruta}: en el celular la página mide {ancho} px")
        pagina.close()

    assert fallas == []
