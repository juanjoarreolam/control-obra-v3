"""Pantallas del cuadre: el bloque «Cuadre» en el pedido y en sus pagos (#456).

El pedido es el de `test_cuadre` (4,056.79 con IVA), con sus 10 bultos de cemento recibidos
(2,498.29), dos facturas ligadas (A1532 en pesos, con retención; A1533 en dólares) y un pago de
2,481.61: lo facturado rebasa lo recibido por 1.51, y lo pagado rebasa el total de los CFDI por
8.75.
"""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from cfdi.memoria import CANCELADO
from compras import facturas, pagos
from compras.tests import test_cuadre as base
from compras.tests.cfdis import egreso_por, factura_por, uuid_del_egreso
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_usuario
from tests.elementos import elemento, elementos
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

g, almacenista, foto, admin, contabilidad, demo, rosales = (
    base.g,
    base.almacenista,
    base.foto,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
)

PANTALLAS = ["compras:pedido", "compras:pagos_del_pedido"]

MENOS = "\N{MINUS SIGN}"

# Las cifras del pedido de las pruebas que solo lee quien ve costos.
RECIBIDO, FACTURADO, TOTAL_DE_LOS_CFDI, PAGADO = (
    D("2498.29"),
    D("2499.80"),
    D("2472.86"),
    D("2481.61"),
)


@pytest.fixture
def pedido(g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria):
    pedido = base._pedido(g, rosales, demo)
    base._recibir_el_cemento(almacenista, pedido, foto)
    base._ligar(
        g,
        admin,
        pedido,
        # Importe con IVA 2,499.80; total del CFDI, sin los 26.94 retenidos, 2,472.86.
        factura_por(1532, "2155.00", "344.80", retenido="26.94", fecha="2026-11-03T10:15:00"),
        factura_por(1533, "5000.00", "800.00", moneda="USD", fecha="2026-11-04T09:00:00"),
    )
    base._pagar(contabilidad, pedido, "2481.61")
    return pedido


@pytest.fixture
def auditor(g, admin):
    """Ve pedidos y pagos, pero no costos (ningún rol de serie es así)."""
    usuario = crear_usuario("auditor")
    auditoria = Rol.objects.create(
        nombre="Auditoría", permisos=[Accion.VER_PEDIDOS, Accion.VER_PAGOS]
    )
    asignar_rol(admin, usuario, auditoria, g.obra)
    return usuario


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _pantalla(client, quien, nombre: str, pedido):
    client.force_login(quien)
    return client.get(reverse(nombre, args=[pedido.pk]))


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_el_cuadre_muestra_sus_cuatro_cifras_sus_facturas_y_sus_diferencias(
    client, contabilidad, pedido, nombre
):
    cuadre = elemento(_pantalla(client, contabilidad, nombre, pedido).text, "[data-cuadre]")

    cifras = {
        c: _texto(elemento(cuadre, f"[data-cifra={c}]"))
        for c in ("pedido", "recibido", "facturado", "pagado")
    }
    assert cifras == {
        "pedido": "$4,056.79",
        "recibido": "$2,498.29",
        "facturado": "$2,499.80 Contra los pagos, sin lo retenido: $2,472.86",
        "pagado": "$2,481.61",
    }
    assert [_texto(d) for d in elementos(cuadre, "[data-diferencia]")] == [
        "Facturado mayor que lo recibido por $1.51",
        "Pagado mayor que lo facturado por $8.75",
    ]
    assert [_texto(f) for f in elementos(cuadre, "[data-factura]")] == [
        "A1532 · 3 Nov 2026 · $2,499.80 · Vigente",
        "A1533 · 4 Nov 2026 · $5,800.00 USD · Vigente",
    ]
    assert _texto(elemento(cuadre, "[data-otra-moneda]")) == (
        "Lo que no es en pesos no entra a las sumas ni se compara."
    )


def test_un_egreso_en_otra_moneda_tambien_dice_que_no_entra_a_las_sumas(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (factura,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))

    def cuadre() -> str:
        html = _pantalla(client, contabilidad, "compras:pedido", pedido).text
        return elemento(html, "[data-cuadre]")

    assert not elementos(cuadre(), "[data-otra-moneda]")  # control: todo en pesos

    base._subir(admin, egreso_por(88, "100.00", "16.00", (("01", factura.uuid),), moneda="USD"))

    assert [_texto(n) for n in elementos(cuadre(), "[data-otra-moneda]")] == [
        "Lo que no es en pesos no entra a las sumas ni se compara."
    ]
    assert _texto(elemento(cuadre(), "[data-cifra=facturado]")) == "$1,740.00"


def test_un_pedido_sin_facturas_dice_sin_factura_y_no_marca_nada_aunque_tenga_pagos(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    base._pagar(contabilidad, pedido, "500.00")

    cuadre = elemento(
        _pantalla(client, contabilidad, "compras:pedido", pedido).text, "[data-cuadre]"
    )

    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "sin factura"
    assert _texto(elemento(cuadre, "[data-cifra=pagado]")) == "$500.00"
    assert not elementos(cuadre, "[data-diferencia]")
    assert not elementos(cuadre, "[data-factura]")

    # Control: al ligarle una, aparecen lo facturado y sus diferencias.
    base._ligar(g, admin, pedido, factura_por(1, "250.00", "40.00"))

    cuadre = elemento(
        _pantalla(client, contabilidad, "compras:pedido", pedido).text, "[data-cuadre]"
    )
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$290.00"
    assert len(elementos(cuadre, "[data-diferencia]")) == 2


@pytest.mark.parametrize(
    ("nombre", "sin_costos"),
    [("compras:pedido", "almacenista"), ("compras:pagos_del_pedido", "auditor")],
)
def test_quien_no_ve_costos_ve_las_facturas_sin_importes_ni_diferencias(
    client, request, contabilidad, pedido, nombre, sin_costos
):
    quien = request.getfixturevalue(sin_costos)
    respuesta = _pantalla(client, quien, nombre, pedido)

    assert respuesta.status_code == 200
    facturas = elemento(respuesta.text, "[data-facturas-del-pedido]")
    assert [_texto(f) for f in elementos(facturas, "[data-factura]")] == [
        "A1532 · 3 Nov 2026 · Vigente",
        "A1533 · 4 Nov 2026 · Vigente",
    ]
    assert not elementos(respuesta.text, "[data-cuadre]")
    assert not elementos(respuesta.text, "[data-diferencia]")
    for monto in (RECIBIDO, FACTURADO, TOTAL_DE_LOS_CFDI, PAGADO, D("5800.00")):
        assert not muestra_monto(respuesta, monto), monto

    # Control: en la misma pantalla, quien ve costos sí los lee.
    con_costos = _pantalla(client, contabilidad, nombre, pedido)
    for monto in (RECIBIDO, FACTURADO, TOTAL_DE_LOS_CFDI, PAGADO, D("5800.00")):
        assert muestra_monto(con_costos, monto), monto


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_el_cuadre_lista_los_egresos_que_restan_en_negativo_y_marca_las_sustituidas(
    client, g, admin, almacenista, contabilidad, demo, rosales, archivos_en_memoria, nombre
):
    pedido, otro = base._pedido(g, rosales, demo), base._pedido(g, rosales, demo, cemento="5")
    vieja, buena = base._ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1500.00", "240.00", fecha="2026-11-02T10:00:00"),  # 1,740.00
        factura_por(2, "800.00", "0", fecha="2026-11-03T10:00:00"),  # 800.00
    )
    (de_otro,) = base._ligar(g, admin, otro, factura_por(3, "100.00", "16.00"))
    base._subir(
        admin,
        # La que sustituye a la primera se liga sola: 1,400.00 + 224.00.
        factura_por(
            4, "1400.00", "224.00", fecha="2026-11-05T10:00:00", relaciona=(("04", vieja.uuid),)
        ),
        # Una nota de crédito de la segunda, que resta: 200.00 + 32.00.
        egreso_por(88, "200.00", "32.00", (("01", buena.uuid),), fecha="2026-11-06T09:00:00"),
        # Otra que también relaciona una factura del otro pedido: no resta.
        egreso_por(89, "50.00", "8.00", (("01", buena.uuid), ("01", de_otro.uuid))),
    )

    cuadre = elemento(_pantalla(client, contabilidad, nombre, pedido).text, "[data-cuadre]")

    # 800.00 + 1,624.00 - 232.00
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$2,192.00"
    assert [_texto(f) for f in elementos(cuadre, "[data-factura]")] == [
        "A1 · 2 Nov 2026 · $1,740.00 sustituida · Vigente",
        "A2 · 3 Nov 2026 · $800.00 · Vigente",
        "A4 · 5 Nov 2026 · $1,624.00 · Vigente",
    ]
    assert [_texto(e) for e in elementos(cuadre, "[data-egreso]")] == [
        f"88 · 6 Nov 2026 · {MENOS}$232.00 · Vigente"
    ]

    # Quien no ve costos ve la sustituida marcada, sin importes.
    facturas = elemento(
        _pantalla(client, almacenista, "compras:pedido", pedido).text, "[data-facturas-del-pedido]"
    )
    assert [_texto(f) for f in elementos(facturas, "[data-factura]")] == [
        "A1 · 2 Nov 2026 sustituida · Vigente",
        "A2 · 3 Nov 2026 · Vigente",
        "A4 · 5 Nov 2026 · Vigente",
    ]


def test_un_egreso_que_solo_relaciona_una_sustituida_no_resta(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    """(#481) Como el que solo relaciona canceladas: acredita lo que ya no cuenta."""
    pedido = base._pedido(g, rosales, demo)
    (a1,) = base._ligar(g, admin, pedido, factura_por(1, "2500.00", "400.00"))  # 2,900.00
    # A2, por 2,668.00, la sustituye y se liga sola; NC88, por 116.00, solo relaciona a A1.
    a2, nc88 = base._subir(
        admin,
        factura_por(2, "2300.00", "368.00", relaciona=(("04", a1.uuid),)),
        egreso_por(88, "100.00", "16.00", (("01", a1.uuid),)),
    )
    base._pagar(contabilidad, pedido, "2668.00")

    def cuadre() -> str:
        html = _pantalla(client, contabilidad, "compras:pedido", pedido).text
        return elemento(html, "[data-cuadre]")

    def en_el_cuadre(egreso) -> str:
        client.force_login(admin)
        html = client.get(
            reverse("compras:facturas"), {"empresa": demo.pk, "pestana": "egresos_y_pagos"}
        ).text
        (renglon,) = [
            r
            for r in elementos(html, "[data-egreso-o-pago]")
            if _texto(elemento(r, "[data-folio]")) == egreso.folio_mostrado
        ]
        return _texto(elemento(renglon, "[data-en-el-cuadre]"))

    # Cuenta A2 sola: ni A1 (2,900.00) ni las dos, y NC88 no resta (2,552.00).
    assert _texto(elemento(cuadre(), "[data-cifra=facturado]")) == "$2,668.00"
    # Nada se recibió: solo lo facturado sobre lo recibido, y nada de lo pagado.
    assert [_texto(d) for d in elementos(cuadre(), "[data-diferencia]")] == [
        "Facturado mayor que lo recibido por $2,668.00"
    ]
    assert en_el_cuadre(nc88) == (
        f"Del pedido {pedido.folio} · no resta: acredita facturas que ya no cuentan"
    )

    # Control: uno que relaciona a A1 y a A2, que sí cuenta, resta como cualquiera: 58.00.
    (nc89,) = base._subir(
        admin, egreso_por(89, "50.00", "8.00", (("01", a1.uuid), ("01", a2.uuid)))
    )

    assert _texto(elemento(cuadre(), "[data-cifra=facturado]")) == "$2,610.00"
    assert en_el_cuadre(nc89) == f"Resta del pedido {pedido.folio}"
    assert en_el_cuadre(nc88) == (
        f"Del pedido {pedido.folio} · no resta: acredita facturas que ya no cuentan"
    )


def _del_egreso(cuadre: str, folio: str) -> str:
    """El renglón del egreso `folio` en el bloque «Cuadre»."""
    (renglon,) = [e for e in elementos(cuadre, "[data-egreso]") if _texto(e).startswith(folio)]
    return renglon


def _importe(texto: str) -> D:
    """El importe del renglón, sin signo: «A1 · 2 Nov 2026 · $1,740.00 …» da 1740.00."""
    (importe,) = re.findall(r"\$([\d,]+\.\d\d)", texto)
    return D(importe.replace(",", ""))


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_con_impuestos_locales_los_renglones_del_cuadre_suman_lo_facturado(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, nombre
):
    """Cada factura y cada egreso dice lo que suma o resta de lo facturado
    (`Comprobante.consume_del_pedido`), y no su importe con IVA, que no trae los impuestos
    locales."""
    pedido = base._pedido(g, rosales, demo)
    con_hospedaje, _ = base._ligar(
        g,
        admin,
        pedido,
        # 1,160.00 con IVA y un traslado local de 30.00: consume su total.
        factura_por(1, "1000.00", "160.00", locales=("30.00", "0.00")),
        # 2,320.00 con IVA y una retención local de 5.00: consume su importe con IVA.
        factura_por(2, "2000.00", "320.00", locales=("0.00", "5.00")),
    )
    base._subir(
        admin,
        # La mitad de A1: 580.00 con IVA y 15.00 locales.
        egreso_por(88, "500.00", "80.00", (("01", con_hospedaje.uuid),), locales=("15.00", "0.00")),
    )

    cuadre = elemento(_pantalla(client, contabilidad, nombre, pedido).text, "[data-cuadre]")

    suman = [_importe(_texto(f)) for f in elementos(cuadre, "[data-factura]")]
    restan = [_importe(_texto(e)) for e in elementos(cuadre, "[data-egreso]")]
    assert (suman, restan) == ([D("1190.00"), D("2320.00")], [D("595.00")])
    assert f"{MENOS}$595.00" in _texto(_del_egreso(cuadre, "88"))
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == (
        "$2,915.00 Contra los pagos, sin lo retenido: $2,910.00"
    )
    assert sum(suman) - sum(restan) == D("2915.00")


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_el_egreso_que_solo_acredita_una_sustituida_lleva_su_marca_y_lo_sin_marca_suma_lo_facturado(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, nombre
):
    """(#556) Los datos de #481: NC88 solo acredita a A1, que A2 sustituye; NC89 acredita a las
    dos y resta."""
    pedido = base._pedido(g, rosales, demo)
    (a1,) = base._ligar(g, admin, pedido, factura_por(1, "2500.00", "400.00"))  # 2,900.00
    a2, _ = base._subir(
        admin,
        factura_por(2, "2300.00", "368.00", relaciona=(("04", a1.uuid),)),  # 2,668.00
        egreso_por(88, "100.00", "16.00", (("01", a1.uuid),)),  # 116.00
    )

    # Con NC88 solo: lleva su marca, sigue a la vista en negativo y no se resta de A2.
    cuadre = elemento(_pantalla(client, contabilidad, nombre, pedido).text, "[data-cuadre]")

    (nc88,) = elementos(cuadre, "[data-egreso]")
    assert _texto(elemento(nc88, "[data-no-resta]")) == (
        "no resta: acredita facturas que ya no cuentan"
    )
    assert f"{MENOS}$116.00" in _texto(nc88)
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$2,668.00"

    base._subir(
        admin,
        egreso_por(89, "50.00", "8.00", (("01", a1.uuid), ("01", a2.uuid))),  # 58.00
    )

    cuadre = elemento(_pantalla(client, contabilidad, nombre, pedido).text, "[data-cuadre]")

    nc88 = _del_egreso(cuadre, "88")
    assert _texto(elemento(nc88, "[data-no-resta]")) == (
        "no resta: acredita facturas que ya no cuentan"
    )
    assert f"{MENOS}$116.00" in _texto(nc88)
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$2,610.00"
    # Control: NC89 resta y no lleva marca.
    assert "data-no-resta" not in _del_egreso(cuadre, "89")

    # Lo que se ve sin marca suma lo que dice «Facturado».
    cuentan = [
        _importe(_texto(f))
        for f in elementos(cuadre, "[data-factura]")
        if "data-sustituida" not in f and "data-cancelada" not in f
    ]
    restan = [
        _importe(_texto(e)) for e in elementos(cuadre, "[data-egreso]") if "data-no-resta" not in e
    ]
    assert (cuentan, restan) == ([D("2668.00")], [D("58.00")])
    assert sum(cuentan) - sum(restan) == D("2610.00")


def test_el_egreso_que_solo_acredita_canceladas_lleva_su_marca(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """(#556) Como la sustituida: tres ligadas, dos canceladas en el SAT."""
    pedido = base._pedido(g, rosales, demo)
    cancelada, otra_cancelada, vigente = base._ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1000.00", "160.00"),  # 1,160.00
        factura_por(2, "300.00", "48.00"),  # 348.00
        factura_por(3, "1500.00", "240.00"),  # 1,740.00
    )
    base._subir(
        admin,
        egreso_por(88, "100.00", "16.00", (("01", cancelada.uuid), ("03", otra_cancelada.uuid))),
        egreso_por(89, "50.00", "8.00", (("01", cancelada.uuid), ("01", vigente.uuid))),
    )
    for factura in (cancelada, otra_cancelada):
        sat_en_memoria.responder(factura.uuid, CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)

    cuadre = elemento(
        _pantalla(client, contabilidad, "compras:pedido", pedido).text, "[data-cuadre]"
    )

    assert _texto(elemento(_del_egreso(cuadre, "88"), "[data-no-resta]")) == (
        "no resta: acredita facturas que ya no cuentan"
    )
    assert "data-no-resta" not in _del_egreso(cuadre, "89")  # control
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$1,682.00"  # 1,740.00 - 58.00


def test_el_egreso_cancelado_o_en_dolares_dice_un_solo_motivo(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """(#556) Cada uno trae también el motivo siguiente: sale solo el primero."""
    pedido = base._pedido(g, rosales, demo)
    vigente, cancelada = base._ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1500.00", "240.00"),  # 1,740.00
        factura_por(2, "300.00", "48.00"),  # 348.00, cancelada en el SAT
    )
    base._subir(
        admin,
        # Cancelado y en dólares.
        egreso_por(88, "100.00", "16.00", (("01", vigente.uuid),), moneda="USD"),
        # En dólares y solo de la cancelada.
        egreso_por(89, "50.00", "8.00", (("01", cancelada.uuid),), moneda="USD"),
        # Control: vigente, en pesos y de una que cuenta.
        egreso_por(90, "200.00", "32.00", (("01", vigente.uuid),)),  # 232.00
    )
    for uuid in (uuid_del_egreso(88), cancelada.uuid):
        sat_en_memoria.responder(uuid, CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)

    cuadre = elemento(
        _pantalla(client, contabilidad, "compras:pedido", pedido).text, "[data-cuadre]"
    )

    assert [_texto(m) for m in elementos(_del_egreso(cuadre, "88"), "[data-no-resta]")] == [
        "no resta: está cancelado"
    ]
    assert [_texto(m) for m in elementos(_del_egreso(cuadre, "89"), "[data-no-resta]")] == [
        "no resta: no es en pesos"
    ]
    nc90 = _del_egreso(cuadre, "90")
    assert "data-no-resta" not in nc90
    assert f"{MENOS}$232.00" in _texto(nc90)
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$1,508.00"  # 1,740.00 - 232.00


# El egreso que sustituye a otro egreso (#718), con los datos de `test_cuadre`: A1 (2,900.00), el
# 88 (116.00), que la acredita, y el 89 (58.00), que la acredita y sustituye al 88.


def _en_el_cuadre(client, admin, demo, folio: str) -> str:
    """Lo que la pestaña de egresos de la bandeja de facturas dice del egreso `folio` en el
    cuadre."""
    return _texto(elemento(_en_la_bandeja(client, admin, demo, folio), "[data-en-el-cuadre]"))


def _en_la_bandeja(client, admin, demo, folio: str) -> str:
    """El renglón del egreso `folio` en la pestaña de egresos de la bandeja de facturas."""
    client.force_login(admin)
    html = client.get(
        reverse("compras:facturas"), {"empresa": demo.pk, "pestana": "egresos_y_pagos"}
    ).text
    (renglon,) = [
        r
        for r in elementos(html, "[data-egreso-o-pago]")
        if _texto(elemento(r, "[data-folio]")) == folio
    ]
    return renglon


def _el_cuadre(client, contabilidad, pedido) -> str:
    return elemento(_pantalla(client, contabilidad, "compras:pedido", pedido).text, "[data-cuadre]")


def test_el_bloque_dice_que_el_sustituido_no_resta_y_el_que_lo_sustituye_si(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_88(a1), base._el_89(a1))
    base._en_el_sat(uuid_del_egreso(88), estatus.VIGENTE)

    cuadre = _el_cuadre(client, contabilidad, pedido)

    del_88, del_89 = _del_egreso(cuadre, "88"), _del_egreso(cuadre, "89")
    assert _texto(del_88).startswith(f"88 · 4 Nov 2026 · {MENOS}$116.00")
    assert [_texto(m) for m in elementos(del_88, "[data-no-resta]")] == [
        "no resta: lo sustituye otro egreso"
    ]
    assert f"{MENOS}$58.00" in _texto(del_89)
    assert "data-no-resta" not in del_89
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$2,842.00"

    # Después el SAT reporta el 88 cancelado: sigue sin restar, y ahora por eso.
    base._en_el_sat(uuid_del_egreso(88), estatus.CANCELADO)

    cuadre = _el_cuadre(client, contabilidad, pedido)

    assert [_texto(m) for m in elementos(_del_egreso(cuadre, "88"), "[data-no-resta]")] == [
        "no resta: está cancelado"
    ]
    assert "data-no-resta" not in _del_egreso(cuadre, "89")
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$2,842.00"


def test_la_bandeja_de_facturas_dice_que_resta_el_egreso_que_sustituye_y_no_el_sustituido(
    client, g, admin, demo, rosales, archivos_en_memoria
):
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_88(a1))
    # Control: solo el 88, resta.
    assert _en_el_cuadre(client, admin, demo, "88") == f"Resta del pedido {pedido.folio}"

    base._subir(admin, base._el_89(a1))
    base._en_el_sat(uuid_del_egreso(88), estatus.VIGENTE)

    assert _en_el_cuadre(client, admin, demo, "89") == f"Resta del pedido {pedido.folio}"
    assert _en_el_cuadre(client, admin, demo, "88") == (
        f"Del pedido {pedido.folio} · no resta: lo sustituye otro egreso"
    )


def test_la_bandeja_de_facturas_dice_que_resta_el_egreso_que_sustituye_a_uno_sin_subir(
    client, g, admin, demo, rosales, archivos_en_memoria
):
    """Como cuando el script del SAT baja solo los vigentes: el 88 no llega."""
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_89(a1))

    del_89 = _en_la_bandeja(client, admin, demo, "89")

    assert _texto(elemento(del_89, "[data-en-el-cuadre]")) == f"Resta del pedido {pedido.folio}"
    assert _texto(elemento(del_89, "[data-relaciona]")) == (
        "A1 sin subir: 0B6E3D9A-4F1C-4A7E-9D2B-000000000088"
    )


def test_el_egreso_que_solo_relaciona_al_que_sustituye_resta_en_su_lugar_si_ya_se_subio(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    """El 90, de 23.20, solo relaciona al 88, al que sustituye."""
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_90())
    # Sin el 88 subido, el 90 no acredita nada.
    assert _en_el_cuadre(client, admin, demo, "90") == "No resta de ningún pedido"
    assert _texto(elemento(_el_cuadre(client, contabilidad, pedido), "[data-cifra=facturado]")) == (
        "$2,900.00"
    )

    base._subir(admin, base._el_88(a1))

    assert _en_el_cuadre(client, admin, demo, "90") == f"Resta del pedido {pedido.folio}"
    assert _en_el_cuadre(client, admin, demo, "88") == (
        f"Del pedido {pedido.folio} · no resta: lo sustituye otro egreso"
    )
    cuadre = _el_cuadre(client, contabilidad, pedido)
    assert [_texto(m) for m in elementos(_del_egreso(cuadre, "88"), "[data-no-resta]")] == [
        "no resta: lo sustituye otro egreso"
    ]
    assert "data-no-resta" not in _del_egreso(cuadre, "90")
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$2,876.80"


def test_con_el_eslabon_de_en_medio_cancelado_la_bandeja_dice_lo_mismo_que_el_bloque(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    """La cadena de `test_cuadre` (el 88, que acredita A1; el 90, que solo lo sustituye, y el 92,
    que solo sustituye al 90), con el 90 cancelado en el SAT: resta el 92 y el 88 no vuelve a
    restar (#743)."""
    pedido, *_ = base._la_cadena(g, admin, demo, rosales, cancelados=(90,))

    assert _en_el_cuadre(client, admin, demo, "92") == f"Resta del pedido {pedido.folio}"
    assert _en_el_cuadre(client, admin, demo, "88") == (
        f"Del pedido {pedido.folio} · no resta: lo sustituye otro egreso"
    )
    assert _en_el_cuadre(client, admin, demo, "90") == (
        f"Del pedido {pedido.folio} · no resta: está cancelado"
    )
    cuadre = _el_cuadre(client, contabilidad, pedido)
    assert [_texto(m) for m in elementos(_del_egreso(cuadre, "88"), "[data-no-resta]")] == [
        "no resta: lo sustituye otro egreso"
    ]
    assert [_texto(m) for m in elementos(_del_egreso(cuadre, "90"), "[data-no-resta]")] == [
        "no resta: está cancelado"
    ]
    assert "data-no-resta" not in _del_egreso(cuadre, "92")
    assert _texto(elemento(cuadre, "[data-cifra=facturado]")) == "$2,784.00"


def test_la_bandeja_de_facturas_dice_de_que_pedido_es_el_egreso_que_no_es_en_pesos(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, egreso_por(91, "100.00", "16.00", (("01", a1.uuid),), moneda="USD"))

    assert _en_el_cuadre(client, admin, demo, "91") == (
        f"Del pedido {pedido.folio} · no resta: no es en pesos"
    )
    cuadre = _el_cuadre(client, contabilidad, pedido)
    assert [_texto(m) for m in elementos(_del_egreso(cuadre, "91"), "[data-no-resta]")] == [
        "no resta: no es en pesos"
    ]
    # Control: uno en pesos que acredita A1 resta de él.
    base._subir(admin, base._el_88(a1))
    assert _en_el_cuadre(client, admin, demo, "88") == f"Resta del pedido {pedido.folio}"


def test_la_diferencia_de_pago_de_mas_sale_con_lo_que_acredita_el_egreso_que_sustituye(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_88(a1), base._el_89(a1))
    base._en_el_sat(uuid_del_egreso(88), estatus.CANCELADO)
    base._pagar(contabilidad, pedido, "2900.00")

    cuadre = elemento(
        _pantalla(client, contabilidad, "compras:pagos_del_pedido", pedido).text, "[data-cuadre]"
    )

    assert [_texto(d) for d in elementos(cuadre, "[data-diferencia]")] == [
        "Facturado mayor que lo recibido por $2,842.00",
        "Pagado mayor que lo facturado por $58.00",
    ]


def test_una_diferencia_no_impide_registrar_un_pago(client, contabilidad, pedido):
    client.force_login(contabilidad)
    url = reverse("compras:pagos_del_pedido", args=[pedido.pk])

    hoy = timezone.localdate().isoformat()
    pago = {"fecha": [hoy], "monto": ["100"], "referencia": ["SPEI 9"]}
    respuesta = client.post(url, envio_al_abrir(client, url) | pago)

    assert respuesta.status_code == 302
    assert pagos.pagado(pedido) == D("2581.61")
    cuadre = elemento(client.get(url).text, "[data-cuadre]")
    assert _texto(elemento(cuadre, "[data-diferencia=pagado_sobre_facturado]")) == (
        "Pagado mayor que lo facturado por $108.75"
    )
