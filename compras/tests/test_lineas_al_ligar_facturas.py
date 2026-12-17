"""El resto del encabezado y la tabla de líneas del pedido en «Ligar facturas al pedido» (spec
#129, ticket #134): cada línea con lo que sigue pedido, lo emitido cuando difiere y lo recibido
neto; el pie del pedido entero; el renglón contra lo recibido (o «sin recepciones»), «se emitió $X»
y las facturas del proveedor ligadas a otros pedidos. Los montos, solo a quien ve costos en la
obra. Los datos, en `compras/tests/lineas_al_ligar.py`."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import cuadre
from compras.models import TipoDeComprobante
from compras.tests.ligar_al_pedido import dia
from compras.tests.lineas_al_ligar import CINTA, CODO, DELTA, PEGAMENTO, TUBO, caso
from compras.tests.utiles import requisitar
from cuentas.tests.montos import MENOS, muestra_monto
from obras.asignaciones import quitar_rol
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

REBASA = "Facturado mayor que lo recibido"


@pytest.fixture
def c():
    return caso()


def _abrir(client, quien, pedido):
    client.force_login(quien)
    respuesta = client.get(reverse("compras:ligar_facturas", args=[pedido.pk]))
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _lineas(html: str) -> list[dict[str, str]]:
    """Cada fila de la tabla de líneas: el texto de cada uno de sus datos (`data-de-linea`)."""
    filas = elementos(elemento(html, "[data-lineas]"), "[data-linea]")
    return [
        {
            dato: texto(elemento(fila, f"[data-de-linea={dato}]"))
            for dato in re.findall(r'data-de-linea="(\w+)"', fila)
        }
        for fila in filas
    ]


def _de(html: str, *datos: str) -> list[tuple[str, ...]]:
    return [tuple(linea.get(d) for d in datos) for linea in _lineas(html)]


def _pie(html: str) -> dict[str, str]:
    pie = elemento(elemento(html, "[data-lineas]"), "[data-pie-del-pedido]")
    return {d: texto(elemento(pie, f"[data-dato={d}]")) for d in ("subtotal", "iva", "total")}


def _en_el_encabezado(html: str, marca: str) -> str | None:
    """El texto del renglón `marca` del encabezado, o None si no sale."""
    hallados = elementos(elemento(html, "[data-encabezado]"), f"[{marca}]")
    return texto(hallados[0]) if hallados else None


def _contra_lo_recibido(html: str) -> str | None:
    return _en_el_encabezado(html, "data-contra-lo-recibido")


def _total(html: str) -> str:
    return texto(elemento(elemento(html, "[data-encabezado]"), "[data-dato=total]"))


def _fd_740(c, importe: str):
    return c.factura("FD-740", importe, c.pedidos["PE-431"])


# Cada línea con su SKU, su descripción, lo que sigue pedido, su precio y su importe.


def test_cada_linea_sale_con_su_sku_su_descripcion_lo_que_sigue_pedido_su_precio_y_su_importe(
    client, c
):
    html = _abrir(client, c.renata, c.pe412)

    assert _de(html, "sku", "descripcion", "cantidad", "emitido", "precio", "importe") == [
        ("TUB-PVC-4", TUBO, "12 pza", "se emitieron 16", "$392.00", "$4,704.00"),
        ("", CODO, "80 pza", None, "$54.00", "$4,320.00"),
        ("PEG-500", PEGAMENTO, "0 pza", "se emitieron 10", "$135.00", "$0.00"),
        ("", CINTA, "20 rollo", None, "$18.50", "$370.00"),
    ]


def test_l1_junta_sus_dos_renglones_en_una_sola_linea(client, c):
    html = _abrir(client, c.renata, c.pe412)

    cantidades = [cantidad for (cantidad,) in _de(html, "cantidad")]
    assert len(cantidades) == 4
    assert "10 pza" not in cantidades
    assert "6 pza" not in cantidades
    assert cantidades[0] == "12 pza"  # control: la línea junta los dos


# Una línea devuelta o cancelada por completo sigue a la vista, en 0.


def test_la_linea_devuelta_entera_sigue_a_la_vista_en_cero(client, c):
    html = _abrir(client, c.renata, c.pe412)

    [l3] = [linea for linea in _lineas(html) if linea["descripcion"] == PEGAMENTO]
    assert (l3["cantidad"], l3["emitido"], l3["importe"]) == ("0 pza", "se emitieron 10", "$0.00")


def test_la_linea_cancelada_entera_sigue_a_la_vista_en_cero(client, c):
    [cinta] = c.renglones[CINTA]
    c.dejar_de_contar(cinta, "20")

    html = _abrir(client, c.renata, c.pe412)

    assert len(_lineas(html)) == 4
    assert _de(html, "descripcion", "cantidad", "emitido", "importe")[3] == (
        CINTA,
        "0 rollo",
        "se emitieron 20",
        "$0.00",
    )


# Lo recibido neto de cada línea, o «—» si el pedido no tuvo ninguna recepción.


def test_cada_linea_dice_su_recibido_neto(client, c):
    html = _abrir(client, c.renata, c.pe412)

    assert _de(html, "descripcion", "recibido") == [
        (TUBO, "9"),
        (CODO, "80"),
        (PEGAMENTO, "0"),  # 10 recibidas - 10 devueltas
        (CINTA, "5"),
    ]


def test_sin_ninguna_recepcion_lo_recibido_es_una_raya(client, c):
    html = _abrir(client, c.renata, c.pedidos["PE-432"])

    assert _de(html, "descripcion", "cantidad", "recibido") == [
        ("Disco de corte 4 1/2 pulg", "30 pza", "—")
    ]


def test_con_la_recepcion_devuelta_entera_lo_recibido_es_cero_y_no_una_raya(client, c):
    html = _abrir(client, c.renata, c.pedidos["PE-433"])

    assert _de(html, "descripcion", "cantidad", "emitido", "recibido") == [
        ("Válvula check 2 pulg", "0 pza", "se emitieron 10", "0")
    ]


# El pie: el pedido entero, de lo que sigue pedido.


def test_el_pie_es_el_del_pedido_entero_de_lo_que_sigue_pedido(client, c):
    html = _abrir(client, c.renata, c.pe412)

    assert _pie(html) == {"subtotal": "$9,394.00", "iva": "$1,503.04", "total": "$10,897.04"}
    assert "$14,281.92" not in elemento(html, "[data-pie-del-pedido]")


def test_el_pie_lleva_el_ajuste_de_iva_y_no_la_suma_de_las_filas(client, c):
    html = _abrir(client, c.renata, c.pedidos["PE-425"])

    assert _de(html, "importe") == [("$1,250.00",), ("$1,250.00",)]
    assert _pie(html) == {
        "subtotal": "$2,500.00",
        "iva": f"$399.60, con ajuste de {MENOS}$0.40",
        "total": "$2,899.60",
    }


# El renglón contra lo recibido: recibido - ya facturado, con un peso de tolerancia.


def test_contra_lo_recibido_dice_lo_que_falta(client, c):
    html = _abrir(client, c.renata, c.pe412)

    assert _contra_lo_recibido(html) == "contra lo recibido: falta $3,410.98"


@pytest.mark.parametrize(
    ("importe", "dice"),
    [
        ("10440.00", f"{REBASA} por $1,160.00"),
        ("9281.01", f"{REBASA} por $1.01"),
        ("9281.00", "contra lo recibido: igual"),  # rebasa por $1.00: el borde
        ("9280.50", "contra lo recibido: igual"),
        ("9279.50", "contra lo recibido: igual"),  # falta $0.50
        ("9279.00", "contra lo recibido: igual"),  # falta $1.00: el otro borde
        ("9278.99", "contra lo recibido: falta $1.01"),
    ],
)
def test_contra_lo_recibido_con_un_peso_de_tolerancia_hacia_los_dos_lados(client, c, importe, dice):
    _fd_740(c, importe)

    html = _abrir(client, c.renata, c.pedidos["PE-431"])

    assert _contra_lo_recibido(html) == dice
    encabezado = texto(elemento(html, "[data-encabezado]"))
    assert (REBASA in encabezado) is dice.startswith(REBASA)
    assert ("falta $" in encabezado) is ("falta" in dice)


@pytest.mark.parametrize(
    ("diferencia", "igual", "falta", "rebasa"),
    [
        ("-1160.00", False, None, D("1160.00")),
        ("-1.01", False, None, D("1.01")),
        ("-1.00", True, None, None),
        ("0.00", True, None, None),
        ("1.00", True, None, None),
        ("1.01", False, D("1.01"), None),
    ],
)
def test_la_regla_contra_lo_recibido_da_una_sola_de_las_tres(diferencia, igual, falta, rebasa):
    """Lo que pide la suma de lo marcado (#136): la regla sola, sin el orden de la plantilla."""
    contra = cuadre.ContraLoRecibido(D(diferencia))

    assert (contra.igual, contra.falta) == (igual, falta)
    if rebasa is None:
        assert contra.rebasa is None
    else:
        assert contra.rebasa == cuadre.Diferencia(
            cuadre.TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO, rebasa
        )


def test_contra_lo_recibido_resta_el_egreso_que_acredita_a_la_ligada(client, c):
    _fd_740(c, "10440.00")
    c.facturas.factura(
        "NC-20",
        "1160.00",
        dia(11, 5),
        emisor=DELTA,
        tipo=TipoDeComprobante.EGRESO,
        acredita=("FD-740",),
    )

    html = _abrir(client, c.renata, c.pedidos["PE-431"])

    assert _contra_lo_recibido(html) == "contra lo recibido: igual"
    assert REBASA not in html


def test_sin_ligadas_contra_lo_recibido_falta_todo_lo_recibido(client, c):
    html = _abrir(client, c.renata, c.pedidos["PE-431"])

    assert _contra_lo_recibido(html) == "contra lo recibido: falta $9,280.00"


def _diferencias_del_cuadre(client, pedido) -> list[str]:
    html = client.get(reverse("compras:pedido", args=[pedido.pk])).content.decode()
    return [texto(d) for d in elementos(elemento(html, "[data-cuadre]"), "[data-diferencia]")]


def test_cuando_rebasa_dice_lo_mismo_que_el_bloque_de_cuadre(client, c):
    pe431 = c.pedidos["PE-431"]
    _fd_740(c, "10440.00")

    pantalla = _contra_lo_recibido(_abrir(client, c.renata, pe431))

    assert pantalla == f"{REBASA} por $1,160.00"
    assert pantalla in _diferencias_del_cuadre(client, pe431)


def test_con_un_peso_de_mas_ni_la_pantalla_ni_el_cuadre_dicen_que_rebasa(client, c):
    pe431 = c.pedidos["PE-431"]
    _fd_740(c, "9281.00")

    html = _abrir(client, c.renata, pe431)

    assert REBASA not in html
    assert _contra_lo_recibido(html) == "contra lo recibido: igual"
    assert not any(REBASA in d for d in _diferencias_del_cuadre(client, pe431))


# «sin recepciones» en lugar del renglón: lo decide que existan recepciones, no el monto.


def test_sin_recepciones_no_dice_el_renglon_aunque_el_cuadre_diga_que_rebasa(client, c):
    pe432 = c.pedidos["PE-432"]
    c.factura("FD-750", "2320.00", pe432)

    html = _abrir(client, c.renata, pe432)

    assert _en_el_encabezado(html, "data-sin-recepciones") == "sin recepciones"
    assert _contra_lo_recibido(html) is None
    assert "contra lo recibido" not in html
    assert REBASA not in html
    assert f"{REBASA} por $2,320.00" in _diferencias_del_cuadre(client, pe432)  # control


def test_con_la_recepcion_devuelta_entera_dice_el_renglon_contra_cero(client, c):
    pe433 = c.pedidos["PE-433"]
    c.factura("FD-755", "580.00", pe433)

    html = _abrir(client, c.renata, pe433)

    assert _contra_lo_recibido(html) == f"{REBASA} por $580.00"
    assert "sin recepciones" not in html


def test_sin_ligadas_lo_decide_la_existencia_de_recepciones_y_no_la_cifra(client, c):
    con_recepcion = _abrir(client, c.renata, c.pedidos["PE-433"])
    sin_recepciones = _abrir(client, c.renata, c.pedidos["PE-432"])

    # Los dos: $0.00 recibido - $0.00 facturado.
    assert _contra_lo_recibido(con_recepcion) == "contra lo recibido: igual"
    assert "sin recepciones" not in con_recepcion
    assert _en_el_encabezado(sin_recepciones, "data-sin-recepciones") == "sin recepciones"
    assert "contra lo recibido: igual" not in sin_recepciones


# «se emitió $X», cuando lo que sigue pedido es menos que lo emitido.


def test_se_emitio_cuando_el_total_que_sigue_pedido_es_menor(client, c):
    html = _abrir(client, c.renata, c.pe412)

    assert _total(html) == "$10,897.04"
    assert _en_el_encabezado(html, "data-se-emitio") == "se emitió $14,281.92"


def test_sin_nada_cancelado_ni_devuelto_no_dice_se_emitio(client, c):
    html = _abrir(client, c.renata, c.pedidos["PE-431"])

    assert _total(html) == "$11,600.00"  # control: el total sí sale
    assert _en_el_encabezado(html, "data-se-emitio") is None
    assert "se emitió" not in html


def test_devuelto_entero_el_total_es_cero_y_se_emitio_lo_de_antes(client, c):
    html = _abrir(client, c.renata, c.pedidos["PE-433"])

    assert _total(html) == "$0.00"
    assert _en_el_encabezado(html, "data-se-emitio") == "se emitió $5,800.00"


# Las facturas del proveedor ligadas a otros pedidos.


def _otras_ligadas(html: str) -> tuple[str | None, list[tuple[str, str]], str | None]:
    """El renglón (su primera frase), las facturas con folio y enlace (folio, dirección) y el
    «y M en obras que no ves»; (None, [], None) si el renglón no sale."""
    hallados = elementos(elemento(html, "[data-encabezado]"), "[data-otras-ligadas]")
    if not hallados:
        return None, [], None
    renglon = hallados[0]
    ligas = [
        (texto(a), re.search(r'href="([^"]+)"', a)[1])
        for a in elementos(renglon, "[data-otra-ligada]")
    ]
    aparte = elementos(renglon, "[data-en-obras-que-no-ves]")
    return (
        texto(elemento(renglon, "[data-cuantas]")),
        ligas,
        texto(aparte[0]) if aparte else None,
    )


def _a_la_pantalla(pedido) -> str:
    return reverse("compras:ligar_facturas", args=[pedido.pk])


def test_las_ligadas_a_otros_pedidos_en_obras_que_ve_salen_con_folio_y_enlace(client, c):
    html = _abrir(client, c.renata, c.pe412)

    pe415 = _a_la_pantalla(c.pedidos["PE-415"])
    assert _otras_ligadas(html) == (
        "3 facturas de este proveedor ligadas a otros pedidos",
        [("BV-1316", pe415), ("BV-1319", pe415)],
        "y 1 en obras que no ves",
    )
    assert "BV-1320" not in html
    assert "PE-420" not in html


def test_no_cuentan_las_de_otra_empresa_ni_las_del_mismo_pedido(client, c):
    html = _abrir(client, c.renata, c.pe412)

    otras = elemento(html, "[data-otras-ligadas]")
    assert "BV-1330" not in otras
    assert "BV-1301" not in otras
    assert "BV-1301" in elemento(html, "[data-ligadas]")  # control: es ligada de este
    assert _otras_ligadas(html)[0].startswith("3 ")


def test_el_administrador_sin_rol_ve_las_tres_con_folio_y_enlace(client, c):
    html = _abrir(client, c.paula, c.pe412)

    pe415 = _a_la_pantalla(c.pedidos["PE-415"])
    assert _otras_ligadas(html) == (
        "3 facturas de este proveedor ligadas a otros pedidos",
        [
            ("BV-1316", pe415),
            ("BV-1319", pe415),
            ("BV-1320", _a_la_pantalla(c.pedidos["PE-420"])),
        ],
        None,
    )
    assert "en obras que no ves" not in html


def test_sin_ligadas_a_otros_pedidos_el_renglon_no_sale(client, c):
    html = _abrir(client, c.renata, c.pedidos["PE-418"])

    assert _otras_ligadas(html) == (None, [], None)
    assert "ligadas a otros pedidos" not in html
    assert _total(html) == "$2,784.00"  # control: el encabezado sí sale


def test_si_deja_de_ligar_en_la_otra_obra_las_cuenta_sin_folio_ni_enlace(client, c):
    quitar_rol(c.admin, c.renata.asignaciones.get(obra=c.facturas.mirador))

    html = _abrir(client, c.renata, c.pe412)

    assert _otras_ligadas(html) == (
        "3 facturas de este proveedor ligadas a otros pedidos",
        [],
        "y 3 en obras que no ves",
    )
    for folio in ("BV-1316", "BV-1319", "BV-1320"):
        assert folio not in html


# Los montos, solo a quien ve costos en la obra.

MONTOS = ("392.00", "4704.00", "9394.00", "1503.04", "10897.04", "3410.98", "14281.92")


def test_los_montos_de_las_lineas_y_del_encabezado_solo_le_llegan_a_quien_ve_costos(client, c):
    de_renata = _abrir(client, c.renata, c.pe412)
    de_paula = _abrir(client, c.paula, c.pe412)

    for monto in MONTOS:
        assert muestra_monto(de_renata, monto), monto
        assert not muestra_monto(de_paula, monto), monto


def test_el_administrador_sin_rol_ve_de_cada_linea_lo_que_no_es_monto(client, c):
    html = _abrir(client, c.paula, c.pe412)

    # Sin las celdas de la comparación por línea (ticket #143), que tienen sus propias pruebas.
    sin_la_comparacion = {
        dato: valor
        for dato, valor in _lineas(html)[0].items()
        if dato not in ("comparacion", "conceptos")
    }
    assert sin_la_comparacion == {
        "sku": "TUB-PVC-4",
        "descripcion": TUBO,
        "cantidad": "12 pza",
        "emitido": "se emitieron 16",
        "recibido": "9",
    }
    assert "data-pie-del-pedido" not in html
    assert "contra lo recibido" not in html
    assert "se emitió" not in html


# Pintar la tabla de líneas corre en un número fijo de consultas.


def _con_renglones(c, folio: str, de_requisicion: int, de_la_bolsa: int):
    """Un pedido a Ferretera Delta con renglones de requisición y de la bolsa, todo recibido y con
    1 devuelta de cada renglón de pk par."""
    pedido = c.pedido(folio, c.encinos, c.delta)
    renglones = [
        c.de_requisicion(
            pedido,
            requisitar(c.g, (c.g.muros(n + 1), "MAT-ARE", "3")).renglones.get(),
            "Tubo",
            "3",
            "pza",
            "392.00",
        )
        for n in range(de_requisicion)
    ] + [c.de_la_bolsa(pedido, f"Artículo {n}", "2", "pza", "1.00") for n in range(de_la_bolsa)]
    recepcion = c.recibir(pedido, {r: r.cantidad for r in renglones})
    c.devolver(recepcion, {r: "1" for r in renglones if r.pk % 2 == 0})
    return pedido


def _consultas(client, quien, pedido) -> int:
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        assert client.get(reverse("compras:ligar_facturas", args=[pedido.pk])).status_code == 200
    return len(consultas)


def test_pintar_la_tabla_de_lineas_corre_en_un_numero_fijo_de_consultas(client, c):
    chico = _con_renglones(c, "PE-440", 1, 2)
    grande = _con_renglones(c, "PE-441", 2, 100)
    assert (chico.renglones.count(), grande.renglones.count()) == (3, 102)

    assert _consultas(client, c.renata, chico) == _consultas(client, c.renata, grande)
    assert len(_lineas(_abrir(client, c.renata, grande))) == 101  # control: las pintó todas
