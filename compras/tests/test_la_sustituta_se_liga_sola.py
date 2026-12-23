"""Una factura que sustituye (04) a una ligada se liga sola solo si es del mismo proveedor y de la
misma empresa, el SAT la reporta «Vigente», está en pesos y no vale más que lo que sustituye; si no,
queda por ligar con su razón a la vista y la sustituida sigue contando mientras la nueva siga por
ligar (ADR 0035).

COD-7, de la Constructora Obra Demo (COD150311QX2) a María Rosales (ROGM750312K45): una varilla a
$1,800.00 más IVA, $2,088.00, con A1 ligada por lo mismo. Las sustitutas se suben en XML
(`cfdis.factura_por`, con su folio y sus cifras); lo demás se guarda directo en la base
(`ligar_al_pedido.Escenario`).
"""

from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from cfdi.memoria import NO_ENCONTRADO
from cfdi.memoria import VIGENTE as VIGENTE_EN_EL_SAT
from compras import comparacion_por_linea, cuadre, empresas, facturas, lo_marcado, por_pagar
from compras.models import (
    Comprobante,
    EstadoDePedido,
    Pedido,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.cfdis import EMISOR, OTRO_EMISOR, RECEPTOR, factura_por, facturas_distintas
from compras.tests.cfdis import uuid_de_la_factura as uuid_de
from compras.tests.ligar_al_pedido import LAGUNA, LIGADA, SIN_CONSULTAR, Escenario, dia, validado
from compras.tests.ligar_en_facturas import pedir_las_casillas
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

OTRO_EMISOR_U_OTRA_EMPRESA = (
    "Dice sustituir un comprobante de otro emisor o de otra empresa: se liga a mano."
)


@pytest.fixture
def c():
    """COD-7 con A1 ligada; Renata liga y ve costos en la obra."""
    admin = crear_administrador("admin-de-la-sustituta")
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    rosales = validado(admin, "María Rosales Gómez", EMISOR)
    obra = crear_obra("Bosques del Sur")
    c = Escenario(admin, demo, None, obra, None, None, rosales, None)
    c.pedido("COD-7", obra, (("Varilla corrugada 3/8", "1", "1800.00"),))
    _ligada(c, "A-1", "2088.00", "COD-7")
    c.renata = con_rol(
        admin, crear_usuario("renata"), obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    return c


def _ligada(c, folio: str, importe: str, pedido: str, **kw) -> Comprobante:
    return c.factura(
        folio, importe, dia(11, 2), emisor=EMISOR, pedido=c.pedidos[pedido], situacion=LIGADA, **kw
    )


def _por_ligar(c, folio: str, importe: str, **kw) -> Comprobante:
    return c.factura(folio, importe, dia(11, 5), emisor=EMISOR, **kw)


def _egreso(c, folio: str, importe: str, *acredita: str) -> Comprobante:
    """El egreso de María Rosales que acredita las facturas con esos folios."""
    return c.factura(
        folio, importe, dia(11, 8), emisor=EMISOR, tipo=TipoDeComprobante.EGRESO, acredita=acredita
    )


def _subir(c, folio: int, subtotal: str, iva: str, *sustituye: str, **kw):
    """Sube a mano la factura A`folio` que sustituye a las de los folios `sustituye`."""
    relaciona = tuple(("04", c.facturas[f].uuid) for f in sustituye)
    (resultado,) = facturas.subir(
        c.admin, [(f"A{folio}.xml", factura_por(folio, subtotal, iva, relaciona=relaciona, **kw))]
    )
    return resultado


def _de_nuevo(comprobante) -> Comprobante:
    return Comprobante.objects.get(pk=comprobante.pk)


def _facturado(c, pedido: str = "COD-7") -> D:
    return cuadre.de(c.pedidos[pedido]).facturado


def _se_ligo_al(comprobante) -> str | None:
    comprobante = _de_nuevo(comprobante)
    if comprobante.situacion != SituacionDeLaFactura.LIGADA:
        return None
    return comprobante.pedido.folio


# Se liga sola.


def test_la_que_vale_menos_se_liga_sola_y_cuenta_ella(c, sat_en_memoria, archivos_en_memoria):
    resultado = _subir(c, 20, "1724.14", "275.86", "A-1")  # $2,000.00

    assert resultado.motivo == "Se ligó sola al pedido COD-7: sustituye a A-1."
    assert _se_ligo_al(resultado.comprobante) == "COD-7"
    assert _facturado(c) == D("2000.00")


@pytest.mark.parametrize(
    ("subtotal", "iva", "se_liga", "motivo"),
    [
        ("1800.86", "288.14", True, "Se ligó sola al pedido COD-7: sustituye a A-1."),
        (
            "1800.87",
            "288.14",
            False,
            "Vale $2,089.01 y lo que sustituye vale $2,088.00: se liga a mano.",
        ),
    ],
    ids=["2089.00", "2089.01"],
)
def test_vale_lo_mismo_con_un_peso_de_tolerancia(
    c, sat_en_memoria, archivos_en_memoria, subtotal, iva, se_liga, motivo
):
    resultado = _subir(c, 21, subtotal, iva, "A-1")

    assert resultado.motivo == motivo
    assert _se_ligo_al(resultado.comprobante) == ("COD-7" if se_liga else None)
    assert _facturado(c) == (D(subtotal) + D(iva) if se_liga else D("2088.00"))


def test_la_que_vale_diez_veces_mas_queda_por_ligar_y_no_sube_lo_por_pagar(
    c, sat_en_memoria, archivos_en_memoria
):
    resultado = _subir(c, 22, "18000.00", "2880.00", "A-1")  # $20,880.00

    assert resultado.motivo == (
        "Vale $20,880.00 y lo que sustituye vale $2,088.00: se liga a mano."
    )
    assert _se_ligo_al(resultado.comprobante) is None
    assert _facturado(c) == D("2088.00")
    assert por_pagar.de(c.pedidos["COD-7"]).por_pagar == D("2088.00")


def test_la_que_sustituye_a_dos_del_mismo_pedido_se_liga_si_no_pasa_de_su_suma(
    c, sat_en_memoria, archivos_en_memoria
):
    _ligada(c, "A-3", "1160.00", "COD-7")  # A1 + A3 = $3,248.00

    no_pasa = _subir(c, 23, "2800.00", "448.00", "A-1", "A-3")  # $3,248.00
    pasa = _subir(c, 24, "2844.83", "455.17", "A-1", "A-3")  # $3,300.00

    assert no_pasa.motivo == "Se ligó sola al pedido COD-7: sustituye a A-1, A-3."
    assert pasa.motivo == "Vale $3,300.00 y lo que sustituye vale $3,248.00: se liga a mano."
    assert (_se_ligo_al(no_pasa.comprobante), _se_ligo_al(pasa.comprobante)) == ("COD-7", None)


def test_lo_que_sustituye_vale_lo_que_consume_menos_el_egreso_que_dejaria_de_restar(
    c, sat_en_memoria, archivos_en_memoria
):
    """NC-8 acredita a A-1 y le resta $348.00: de A-1 cuentan $1,740.00. Con A-1 sustituida, NC-8
    dejaría de restar, así que la que la sustituye por sus $2,088.00 subiría lo facturado."""
    _egreso(c, "NC-8", "348.00", "A-1")
    cod7 = c.pedidos["COD-7"]
    assert (_facturado(c), por_pagar.de(cod7).por_pagar) == (D("1740.00"), D("1740.00"))

    vale_mas = _subir(c, 40, "1800.00", "288.00", "A-1")  # $2,088.00
    pasa_por_un_centavo = _subir(c, 41, "1500.87", "240.14", "A-1")  # $1,741.01

    assert vale_mas.motivo == "Vale $2,088.00 y lo que sustituye vale $1,740.00: se liga a mano."
    assert pasa_por_un_centavo.motivo == (
        "Vale $1,741.01 y lo que sustituye vale $1,740.00: se liga a mano."
    )
    assert _se_ligo_al(vale_mas.comprobante) is None
    assert _se_ligo_al(pasa_por_un_centavo.comprobante) is None
    assert (_facturado(c), por_pagar.de(cod7).por_pagar) == (D("1740.00"), D("1740.00"))
    # Control: la que no pasa de eso, con el peso de tolerancia, sí se liga sola.
    no_pasa = _subir(c, 42, "1500.86", "240.14", "A-1")  # $1,741.00
    assert no_pasa.motivo == "Se ligó sola al pedido COD-7: sustituye a A-1."
    assert _facturado(c) == D("1741.00")


def test_el_egreso_que_seguiria_restando_no_le_quita_valor_a_lo_que_sustituye(
    c, sat_en_memoria, archivos_en_memoria
):
    """NC-8 acredita a A-1 y a A-3: sustituida A-1, sigue restando por A-3, que cuenta."""
    _ligada(c, "A-3", "1160.00", "COD-7")
    _egreso(c, "NC-8", "348.00", "A-1", "A-3")
    assert _facturado(c) == D("2900.00")  # 2,088.00 + 1,160.00 - 348.00

    resultado = _subir(c, 43, "1800.00", "288.00", "A-1")  # $2,088.00

    assert resultado.motivo == "Se ligó sola al pedido COD-7: sustituye a A-1."
    assert _facturado(c) == D("2900.00")


def test_la_que_sustituye_a_una_ligada_y_a_una_por_ligar_se_liga_sola_y_esa_ya_no_se_liga(
    c, sat_en_memoria, archivos_en_memoria
):
    """Basta con que las que sustituye y están ligadas sean de un mismo pedido (ADR 0035): A-5,
    por ligar, no le impide ligarse sola, y ya no se liga."""
    a5 = _por_ligar(c, "A-5", "1160.00")
    cod7 = c.pedidos["COD-7"]
    assert facturas.candidatas(c.renata, cod7) == [a5]  # control: hoy se le liga

    resultado = _subir(c, 44, "1724.14", "275.86", "A-1", "A-5")  # $2,000.00

    assert resultado.motivo == "Se ligó sola al pedido COD-7: sustituye a A-1."
    assert _se_ligo_al(resultado.comprobante) == "COD-7"
    assert _facturado(c) == D("2000.00")
    assert facturas.candidatas(c.renata, cod7) == []
    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(c.renata, _de_nuevo(a5), cod7)
    sustituta = resultado.comprobante.folio_mostrado
    assert str(rechazo.value) == (
        f"La factura A-5 está sustituida por {sustituta}: ya no se liga. Liga {sustituta} en su "
        "lugar."
    )
    assert _de_nuevo(a5).situacion == SituacionDeLaFactura.POR_LIGAR


# No se liga sola: su razón.


def test_la_que_sustituye_facturas_de_dos_pedidos_no_se_liga_sola(
    c, sat_en_memoria, archivos_en_memoria
):
    c.pedido("COD-9", c.encinos, (("Alambre recocido", "1", "1000.00"),))
    _ligada(c, "A-4", "1160.00", "COD-9")

    resultado = _subir(c, 25, "2700.00", "432.00", "A-1", "A-4")  # $3,132.00

    assert resultado.motivo == "Sustituye facturas de pedidos distintos."
    assert _se_ligo_al(resultado.comprobante) is None
    assert (_facturado(c), _facturado(c, "COD-9")) == (D("2088.00"), D("1160.00"))


def test_la_que_esta_en_dolares_no_se_liga_sola(c, sat_en_memoria, archivos_en_memoria):
    resultado = _subir(c, 26, "100.00", "16.00", "A-1", moneda="USD")

    assert resultado.motivo == "Está en dólares."
    assert _se_ligo_al(resultado.comprobante) is None
    assert _facturado(c) == D("2088.00")


def test_la_que_sustituye_a_una_en_dolares_no_se_liga_sola(c, sat_en_memoria, archivos_en_memoria):
    """A-5, ligada en dólares por 2,088.00, no cuenta en el pedido. S, en pesos por $2,000.00, no
    pasa de esa cifra, pero son pesos contra dólares: no se comparan."""
    _ligada(c, "A-5", "2088.00", "COD-7", moneda="USD")
    assert _facturado(c) == D("2088.00")  # solo A-1

    resultado = _subir(c, 33, "1724.14", "275.86", "A-5")  # $2,000.00

    assert resultado.motivo == "Lo que sustituye está en dólares."
    assert _se_ligo_al(resultado.comprobante) is None
    assert _facturado(c) == D("2088.00")
    # Control: la misma, sustituyendo a A-1, que está en pesos, sí se liga sola.
    en_pesos = _subir(c, 34, "1724.14", "275.86", "A-1")
    assert en_pesos.motivo == "Se ligó sola al pedido COD-7: sustituye a A-1."


def test_la_que_el_sat_no_encuentra_no_se_liga_sola_y_a1_sigue_contando(
    c, sat_en_memoria, archivos_en_memoria
):
    sat_en_memoria.responder(uuid_de(27), NO_ENCONTRADO)

    resultado = _subir(c, 27, "1724.14", "275.86", "A-1")

    assert resultado.motivo == "El SAT aún no la reconoce como vigente (No Encontrado)."
    assert _se_ligo_al(resultado.comprobante) is None
    assert _facturado(c) == D("2088.00")


def test_la_que_el_sat_reporta_con_otro_estado_no_se_liga_sola_aunque_cuente(
    c, sat_en_memoria, archivos_en_memoria
):
    """Se liga sola solo la que el SAT reporta exactamente «Vigente». «Expirado» cuenta como
    vigente para lo demás (se liga a mano y suma), pero no la liga sola."""
    sat_en_memoria.responder(uuid_de(36), replace(VIGENTE_EN_EL_SAT, estado="Expirado"))

    resultado = _subir(c, 36, "1724.14", "275.86", "A-1")

    assert resultado.motivo == "El SAT aún no la reconoce como vigente (Expirado)."
    assert _se_ligo_al(resultado.comprobante) is None
    assert _facturado(c) == D("2088.00")
    # Control: a mano sí se liga, y cuenta ella en lugar de A-1.
    facturas.ligar(c.renata, _de_nuevo(resultado.comprobante), c.pedidos["COD-7"])
    assert _facturado(c) == D("2000.00")


def test_la_que_sustituye_a_la_ligada_de_un_pedido_que_ya_no_esta_emitido_no_se_liga_sola(
    c, sat_en_memoria, archivos_en_memoria
):
    c.pedido("COD-9", c.encinos, (("Alambre recocido", "1", "1000.00"),))  # otro, emitido
    Pedido.objects.filter(pk=c.pedidos["COD-7"].pk).update(estado=EstadoDePedido.CANCELADO)

    resultado = _subir(c, 37, "1724.14", "275.86", "A-1")

    assert resultado.motivo == "El pedido ya no está emitido ni cerrado."
    assert _se_ligo_al(resultado.comprobante) is None


def test_la_sin_consultar_no_se_liga_sola_hasta_que_la_reconsulta_del_script_la_da_vigente(
    c, sat_en_memoria, archivos_en_memoria
):
    s = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",), sat=SIN_CONSULTAR)
    assert facturas.por_que_no_se_liga_sola(c.renata, s) == (
        "El SAT aún no la reconoce como vigente (Sin consultar)."
    )
    assert _facturado(c) == D("2088.00")  # A1 cuenta

    facturas.subir(c.admin, facturas_distintas(1, 2), por_el_script=True)

    assert _se_ligo_al(s) == "COD-7"
    assert _facturado(c) == D("2000.00")


def test_la_que_sustituye_a_una_ya_sustituida_por_otra_ligada_no_se_liga_sola(
    c, sat_en_memoria, archivos_en_memoria
):
    _ligada(c, "T-1", "2088.00", "COD-7", sustituye=("A-1",))
    assert _facturado(c) == D("2088.00")  # T, en lugar de A1

    resultado = _subir(c, 28, "1800.00", "288.00", "A-1")  # $2,088.00

    assert resultado.motivo == "Lo que sustituye ya lo sustituye otra factura ligada."
    assert _se_ligo_al(resultado.comprobante) is None
    assert _facturado(c) == D("2088.00")


def test_el_script_recibe_que_no_se_ligo_sola_sin_cifras_ni_folios(
    c, sat_en_memoria, archivos_en_memoria
):
    _ligada(c, "A-3", "1160.00", "COD-7")
    a_a1, a_a3 = ((("04", c.facturas[folio].uuid),) for folio in ("A-1", "A-3"))
    no_se_liga, no_sustituye, se_liga = facturas.subir(
        c.admin,
        [
            ("A29.xml", factura_por(29, "18000.00", "2880.00", relaciona=a_a1)),
            ("A30.xml", factura_por(30, "1724.14", "275.86")),  # control: no sustituye nada
            ("A35.xml", factura_por(35, "1000.00", "160.00", relaciona=a_a3)),  # $1,160.00
        ],
        por_el_script=True,
    )

    assert no_se_liga.motivo == "No se ligó sola: queda por ligar; la razón está en la bandeja."
    assert no_sustituye.motivo == ""
    # Control: la que sí se ligó sola lo dice completo, también al script.
    assert se_liga.motivo == "Se ligó sola al pedido COD-7: sustituye a A-3."
    assert (_se_ligo_al(no_se_liga.comprobante), _se_ligo_al(se_liga.comprobante)) == (
        None,
        "COD-7",
    )


def test_la_bandeja_dice_por_que_no_se_ligo_sola(client, c, sat_en_memoria, archivos_en_memoria):
    s = _subir(c, 31, "18000.00", "2880.00", "A-1").comprobante
    sin_sustituir = _por_ligar(c, "A-8", "1160.00")

    def detalle(factura) -> str:
        client.force_login(c.renata)
        html = client.get(
            reverse("compras:facturas"),
            {"empresa": c.promotora.pk, "pestana": "por_ligar", "factura": factura.pk},
        ).text
        return elemento(html, "#detalle")

    assert texto(elemento(detalle(s), "[data-no-se-ligo-sola]")) == (
        "No se ligó sola: Vale $20,880.00 y lo que sustituye vale $2,088.00: se liga a mano."
    )
    # Control: la que no dice sustituir a nadie no trae la razón, y el detalle sí la muestra.
    con_a8 = detalle(sin_sustituir)
    assert "data-no-se-ligo-sola" not in con_a8
    assert "A-8" in texto(con_a8)


def _detalle(client, c, factura, quien=None) -> str:
    """El detalle de `factura` en «Por ligar» de la bandeja, como lo ve `quien` (sin decirlo,
    Renata)."""
    client.force_login(quien or c.renata)
    html = client.get(
        reverse("compras:facturas"),
        {"empresa": c.promotora.pk, "pestana": "por_ligar", "factura": factura.pk},
    ).text
    return elemento(html, "#detalle")


def test_la_que_ya_cumple_todo_tras_revisar_su_estatus_a_mano_dice_que_se_liga_a_mano(
    client, c, sat_en_memoria, archivos_en_memoria
):
    """S llegó «Sin consultar» y quedó por ligar; «Revisar estatus» a mano la deja «Vigente», y
    ni esa revisión ni el siguiente envío del script la ligan: la bandeja dice que se liga a
    mano."""
    s = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",), sat=SIN_CONSULTAR)
    client.force_login(c.renata)

    client.post(reverse("compras:revisar_estatus_de_la_factura", args=[s.pk]))

    assert _de_nuevo(s).estado == "Vigente"
    assert texto(elemento(_detalle(client, c, s), "[data-no-se-ligo-sola]")) == (
        "No se ligó sola: Sustituye a A-1, ligada al pedido COD-7: se liga a mano."
    )
    assert _facturado(c) == D("2088.00")  # A1 sigue contando
    facturas.subir(c.admin, facturas_distintas(1, 2), por_el_script=True)
    assert _se_ligo_al(s) is None
    assert _facturado(c) == D("2088.00")
    # Control: la que vale más que A-1 dice su propia razón, no esa.
    vale_mas = _subir(c, 45, "18000.00", "2880.00", "A-1").comprobante  # $20,880.00
    assert texto(elemento(_detalle(client, c, vale_mas), "[data-no-se-ligo-sola]")) == (
        "No se ligó sola: Vale $20,880.00 y lo que sustituye vale $2,088.00: se liga a mano."
    )


def test_a_quien_no_lee_el_pedido_de_la_que_sustituye_no_se_lo_nombra(client, c):
    """Nora liga en otra obra, con un pedido al mismo proveedor: ve la factura, y no los pedidos de
    la obra del COD-7."""
    sur = crear_obra("Bosque Sur")
    c.pedido("COD-9", sur, (("Alambre recocido", "1", "1000.00"),))
    c.nora = con_rol(c.admin, crear_usuario("nora"), sur, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    s = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",))

    detalle = _detalle(client, c, s, c.nora)

    assert texto(elemento(detalle, "[data-no-se-ligo-sola]")) == (
        "No se ligó sola: Sustituye a A-1, ligada a un pedido de otra obra: se liga a mano."
    )
    assert "COD-7" not in detalle
    # Control: quien abre los pedidos de esa obra y el administrador, que los abre todos en
    # «Pedidos por facturar», sí lo leen.
    for quien in (c.renata, c.admin):
        assert texto(elemento(_detalle(client, c, s, quien), "[data-no-se-ligo-sola]")) == (
            "No se ligó sola: Sustituye a A-1, ligada al pedido COD-7: se liga a mano."
        )


# Lo que dice sustituir una de otro emisor o de otra empresa.


def test_la_de_otro_emisor_ligada_a_su_pedido_no_le_quita_lo_que_cuenta_a_a1(c):
    aceros = validado(c.admin, "Aceros del Arboleda", OTRO_EMISOR)
    c.pedido("COD-12", c.encinos, (("Varilla 1/2", "1", "1800.00"),), proveedor=aceros)
    c.factura(
        "AA-5",
        "2088.00",
        dia(11, 6),
        emisor=OTRO_EMISOR,
        pedido=c.pedidos["COD-12"],
        situacion=LIGADA,
        sustituye=("A-1",),
    )

    assert _facturado(c) == D("2088.00")
    assert _facturado(c, "COD-12") == D("2088.00")  # control: ella cuenta en el suyo


def test_la_del_mismo_rfc_en_otra_empresa_no_le_quita_lo_que_cuenta_a_a1(c):
    laguna = empresas.dar_de_alta(c.admin, "Desarrollos Laguna", clave="DL", rfc=LAGUNA)
    c.pedido("DL-3", c.encinos, (("Varilla 3/8", "1", "1800.00"),), empresa=laguna)
    _ligada(c, "A-2", "2088.00", "DL-3", empresa=laguna, sustituye=("A-1",))

    assert _facturado(c) == D("2088.00")
    assert _facturado(c, "DL-3") == D("2088.00")


def test_la_que_dice_sustituir_a_una_de_otro_emisor_no_se_liga_sola(
    c, sat_en_memoria, archivos_en_memoria
):
    aceros = validado(c.admin, "Aceros del Arboleda", OTRO_EMISOR)
    c.pedido("COD-12", c.encinos, (("Varilla 1/2", "1", "1800.00"),), proveedor=aceros)
    c.factura(
        "AA-5",
        "2088.00",
        dia(11, 3),
        emisor=OTRO_EMISOR,
        pedido=c.pedidos["COD-12"],
        situacion=LIGADA,
    )

    resultado = _subir(c, 32, "1724.14", "275.86", "AA-5")

    assert resultado.motivo == OTRO_EMISOR_U_OTRA_EMPRESA
    assert _se_ligo_al(resultado.comprobante) is None
    assert _facturado(c, "COD-12") == D("2088.00")


def test_un_egreso_de_otro_emisor_no_resta_de_la_ligada_que_relaciona(c):
    validado(c.admin, "Aceros del Arboleda", OTRO_EMISOR)
    c.factura(
        "NC-7",
        "1740.00",
        dia(11, 8),
        emisor=OTRO_EMISOR,
        tipo=TipoDeComprobante.EGRESO,
        acredita=("A-1",),
    )
    c.factura(
        "NC-8",
        "348.00",
        dia(11, 9),
        emisor=EMISOR,
        tipo=TipoDeComprobante.EGRESO,
        acredita=("A-1",),
    )

    assert _facturado(c) == D("1740.00")  # 2,088.00 - 348.00: solo resta NC-8, de Rosales


def test_un_egreso_de_otro_emisor_no_sustituye_al_que_resta(c):
    validado(c.admin, "Aceros del Arboleda", OTRO_EMISOR)
    c.factura(
        "NC-8",
        "348.00",
        dia(11, 8),
        emisor=EMISOR,
        tipo=TipoDeComprobante.EGRESO,
        acredita=("A-1",),
    )
    c.factura(
        "NC-9",
        "100.00",
        dia(11, 9),
        emisor=OTRO_EMISOR,
        tipo=TipoDeComprobante.EGRESO,
        sustituye=("NC-8",),
    )

    del_pedido = cuadre.de(c.pedidos["COD-7"])

    assert del_pedido.facturado == D("1740.00")
    assert [e.folio_mostrado for e in del_pedido.egresos_que_restan] == ["NC-8"]


# A mano, y cómo quedaría.


def test_ligada_a_mano_la_sustituta_saca_a_a1_la_barra_lo_dice_y_desligarla_lo_devuelve(client, c):
    s = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",))
    assert _facturado(c) == D("2088.00")  # por ligar, A1 cuenta

    barra = elemento(
        pedir_las_casillas(client, c.renata, c.pedidos["COD-7"], [s.pk]).content.decode(),
        "[data-barra]",
    )
    assert [texto(d) for d in elementos(barra, "[data-deja-de-contar]")] == [
        "A-1 deja de contar: la sustituye S-1"
    ]
    assert texto(elemento(barra, "[data-cuantas]")) == "1 marcada · $2,000.00 con IVA"

    facturas.ligar(c.renata, s, c.pedidos["COD-7"])
    assert _facturado(c) == D("2000.00")

    facturas.desligar(c.renata, _de_nuevo(s), c.pedidos["COD-7"])
    assert _facturado(c) == D("2088.00")


def test_la_barra_sin_sustituta_no_dice_que_deje_de_contar_ninguna(client, c):
    otra = _por_ligar(c, "A-9", "580.00")

    barra = elemento(
        pedir_las_casillas(client, c.renata, c.pedidos["COD-7"], [otra.pk]).content.decode(),
        "[data-barra]",
    )

    assert not elementos(barra, "[data-deja-de-contar]")
    assert texto(elemento(barra, "[data-cuantas]")) == "1 marcada · $580.00 con IVA"


def test_como_quedaria_con_la_sustituta_cuenta_ella_sola_y_sin_ella_vuelve_a1(c):
    s = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",))
    cod7 = c.pedidos["COD-7"]

    con_s = cuadre.como_quedaria(cod7, mas=[s])

    assert con_s.facturado == D("2000.00")
    assert [str(d) for d in con_s.dejan_de_contar] == ["A-1 deja de contar: la sustituye S-1"]
    marcado = lo_marcado.de(cod7, [s], recibido=D(0), tuvo_recepciones=False)
    assert marcado.falta_por_facturar == D("88.00")

    Comprobante.objects.filter(pk=s.pk).update(
        situacion=LIGADA, pedido=cod7, decidida_en=timezone.now()
    )
    sin_s = cuadre.como_quedaria(cod7, menos=[_de_nuevo(s)])
    assert (sin_s.facturado, sin_s.dejan_de_contar) == (D("2088.00"), [])


def test_la_comparacion_por_linea_no_cuenta_juntas_a_la_sustituta_y_a_la_que_sustituye(c):
    s = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",))
    otra = _por_ligar(c, "A-9", "580.00")  # control: no sustituye a nadie

    con_s = comparacion_por_linea.de(c.pedidos["COD-7"], [s], ve_costos=True)
    con_otra = comparacion_por_linea.de(c.pedidos["COD-7"], [otra], ve_costos=True)

    assert [f.factura for f in con_s.ligadas] == []
    assert [f.factura for f in con_otra.ligadas] == [c.facturas["A-1"]]


def test_la_comparacion_por_linea_cuenta_a_a1_si_el_sat_no_encuentra_a_la_que_la_sustituiria(c):
    """La marcada que el SAT no encuentra no sustituye a nadie, tampoco en la comparación."""
    s = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",), sat=NO_ENCONTRADO_GUARDADO)

    con_s = comparacion_por_linea.de(c.pedidos["COD-7"], [s], ve_costos=True)

    assert [f.factura for f in con_s.ligadas] == [c.facturas["A-1"]]


def test_a1_por_ligar_con_su_sustituta_por_ligar_ya_no_se_liga(c):
    a1 = c.facturas["A-1"]
    facturas.desligar(c.renata, a1, c.pedidos["COD-7"])
    _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",))

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(c.renata, _de_nuevo(a1), c.pedidos["COD-7"])

    assert str(rechazo.value) == (
        "La factura A-1 está sustituida por S-1: ya no se liga. Liga S-1 en su lugar."
    )


def test_revisar_el_pedido_consulta_la_que_dice_sustituir_a_su_ligada_aunque_sea_de_otro_emisor(
    c, sat_en_memoria
):
    validado(c.admin, "Aceros del Arboleda", OTRO_EMISOR)
    ajena = c.factura("AA-5", "2088.00", dia(11, 6), emisor=OTRO_EMISOR, sustituye=("A-1",))
    no_encontrada = _por_ligar(c, "S-1", "2000.00", sustituye=("A-1",), sat=NO_ENCONTRADO_GUARDADO)
    cancelada = _por_ligar(c, "S-2", "2000.00", sustituye=("A-1",), sat=CANCELADA_GUARDADA)

    consultados = {f.pk for f in cuadre.de_los_que_depende(c.pedidos["COD-7"])}

    assert consultados == {c.facturas["A-1"].pk, ajena.pk, no_encontrada.pk}
    assert cancelada.pk not in consultados


NO_ENCONTRADO_GUARDADO = {
    "estado": "No Encontrado",
    "codigo_estatus": "N - 602: Comprobante no encontrado.",
    "validacion_efos": "",
}
CANCELADA_GUARDADA = {
    "estado": "Cancelado",
    "codigo_estatus": "S - Comprobante obtenido",
    "validacion_efos": "200",
}
