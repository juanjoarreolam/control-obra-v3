"""Cotizaciones y comparativo: compras captura lo que ofrece cada proveedor y elige por insumo.

En el sintético el cemento gris (MAT-CEM) cuesta 200 por bulto en Opus; con «1 kilo = 0.02
bulto» son 4 por kilo y con «1 tonelada = 20 bulto», 4,000 por tonelada.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

from almacen import unidades
from compras import bolsa, comparativo, cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Condiciones, Precio
from compras.models import Cotizacion, Flete, FormaDePago
from compras.tests.utiles import arboleda
from presupuesto.models import TipoRecurso
from presupuesto.tests.utiles import archivo_sintetico, publicar_sintetico, recursos_con

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def tonelada(g, cemento):
    return unidades.definir(g.compras, cemento, "tonelada", D("20"))


def _proveedor(g, nombre):
    return proveedores.obtener_o_dar_de_alta(g.compras, nombre)


def _requisitar(g, partida, insumo, cantidad, unidad=None):
    requisicion = requisiciones.crear(g.residente, g.obra)
    renglones = requisiciones.agregar(requisicion, [partida], insumo, D(cantidad), unidad=unidad)
    requisiciones.enviar(g.residente, requisicion)
    return renglones


def test_un_insumo_con_tres_cotizaciones_muestra_el_comparativo_con_el_costo_de_opus(
    g, cemento, kilo, tonelada
):
    _requisitar(g, g.muros(1), cemento, "100", unidad=kilo)
    cotizaciones.capturar(
        g.compras, g.obra, _proveedor(g, "Cemex"), [Precio(cemento, D("4.5"), kilo)]
    )
    cotizaciones.capturar(
        g.compras, g.obra, _proveedor(g, "Holcim"), [Precio(cemento, D("4100"), tonelada)]
    )
    cotizaciones.capturar(g.compras, g.obra, _proveedor(g, "El Clavo"), [Precio(cemento, D("210"))])

    resultado = comparativo.de(cemento)

    assert (resultado.unidad, resultado.cantidad, resultado.costo_de_opus) == (
        "kilo",
        D("100"),
        D("4"),
    )
    assert [
        (o.proveedor.nombre, o.precio, o.unidad, o.costo_de_opus, o.precio_comparable, o.importe)
        for o in resultado.ofertas
    ] == [
        ("Holcim", D("4100"), "tonelada", D("4000"), D("4.1"), D("410")),
        ("El Clavo", D("210"), "bulto", D("200"), D("4.2"), D("420")),
        ("Cemex", D("4.5"), "kilo", D("4"), D("4.5"), D("450")),
    ]
    assert [o.diferencia for o in resultado.ofertas] == [D("0.025"), D("0.05"), D("0.125")]
    assert resultado.elegida is None


def test_con_una_sola_cotizacion_ya_hay_proveedor_para_el_pedido(g, cemento):
    renglones = _requisitar(g, g.muros(1), cemento, "3")
    cemex = _proveedor(g, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("195"))])

    resultado = comparativo.de(cemento)

    assert resultado.elegida.proveedor == cemex
    assert not resultado.elegida_a_mano
    assert comparativo.listos_para_pedir(g.obra) == {cemex: [resultado]}
    assert resultado.por_pedir == renglones


def test_con_varias_cotizaciones_compras_elige_el_proveedor_del_insumo(g, cemento):
    _requisitar(g, g.muros(1), cemento, "3")
    cemex, holcim = _proveedor(g, "Cemex"), _proveedor(g, "Holcim")
    for proveedor, precio in ((cemex, "195"), (holcim, "190")):
        cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(cemento, D(precio))])
    assert comparativo.de(cemento).elegida is None
    assert comparativo.listos_para_pedir(g.obra) == {}

    comparativo.elegir(g.compras, cemento, cemex)

    resultado = comparativo.de(cemento)
    assert (resultado.elegida.proveedor, resultado.elegida.precio) == (cemex, D("195"))
    assert resultado.elegida_a_mano
    assert list(comparativo.listos_para_pedir(g.obra)) == [cemex]
    comparativo.elegir(g.compras, cemento, holcim)
    assert comparativo.de(cemento).elegida.proveedor == holcim


def test_no_se_elige_un_proveedor_que_no_cotizo_el_insumo(g, cemento):
    cotizaciones.capturar(g.compras, g.obra, _proveedor(g, "Cemex"), [Precio(cemento, D("195"))])

    with pytest.raises(comparativo.EleccionRechazada, match="no ha cotizado"):
        comparativo.elegir(g.compras, cemento, _proveedor(g, "Holcim"))


def test_cuenta_el_ultimo_precio_de_cada_proveedor_y_los_anteriores_quedan_registrados(g, cemento):
    cemex = _proveedor(g, "Cemex")
    primera = cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(cemento, D("190"))], fecha=datetime.date(2026, 9, 1)
    )
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(cemento, D("205"))], fecha=datetime.date(2026, 10, 1)
    )

    assert [o.precio for o in comparativo.de(cemento).ofertas] == [D("205")]
    assert [r.precio for r in primera.renglones.all()] == [D("190")]


def test_un_articulo_de_la_bolsa_se_cotiza_en_su_unidad_y_sin_costo_de_opus(g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    clavo = _proveedor(g, "El Clavo")
    cotizaciones.capturar(g.compras, g.obra, clavo, [Precio(guantes, D("45"))])

    resultado = comparativo.de(guantes)

    assert resultado.es_de_la_bolsa
    assert (resultado.unidad, resultado.cantidad, resultado.costo_de_opus) == ("par", D("12"), None)
    (oferta,) = resultado.ofertas
    assert (oferta.precio, oferta.unidad, oferta.costo_de_opus, oferta.importe) == (
        D("45"),
        "par",
        None,
        D("540"),
    )
    assert oferta.diferencia is None
    assert resultado.elegida == oferta
    assert resultado.por_pedir == [guantes]


def test_sin_nada_por_pedir_el_comparativo_va_en_la_unidad_de_opus_o_en_la_del_articulo(
    g, cemento, kilo
):
    """Así lo ve quien autoriza un pedido: lo que pidió ya no está por pedir."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    clavo = _proveedor(g, "El Clavo")
    cotizaciones.capturar(
        g.compras, g.obra, clavo, [Precio(cemento, D("4.5"), kilo), Precio(guantes, D("45"))]
    )
    bolsa.cancelar(g.residente, guantes, "Ya no hace falta")

    de_cemento, de_guantes = comparativo.de(cemento), comparativo.de(guantes)

    assert (de_cemento.unidad, de_cemento.cantidad, de_cemento.costo_de_opus) == (
        "bulto",
        D("0"),
        D("200"),
    )
    assert [(o.precio_comparable, o.diferencia) for o in de_cemento.ofertas] == [
        (D("225"), D("0.125"))
    ]
    assert de_cemento.por_pedir == []
    assert (de_guantes.unidad, de_guantes.cantidad, de_guantes.costo_de_opus) == ("par", 0, None)
    assert de_guantes.es_de_la_bolsa
    assert de_guantes.por_pedir == []
    assert [o.precio_comparable for o in de_guantes.ofertas] == [D("45")]


def test_el_comparativo_de_un_item_solo_lee_lo_por_pedir_de_ese_item(
    g, cemento, kilo, django_assert_num_queries
):
    """Lo por pedir de ese item, sus cotizaciones y su elección: el de un insumo no consulta la
    bolsa y el de un artículo no consulta renglones de requisición."""
    _requisitar(g, g.muros(1), cemento, "100", unidad=kilo)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        _proveedor(g, "El Clavo"),
        [Precio(cemento, D("4.5"), kilo), Precio(guantes, D("45"))],
    )

    assert cemento.obra == guantes.obra == g.obra  # ya cargada, para no contarla

    with django_assert_num_queries(3):
        de_cemento = comparativo.de(cemento)
    with django_assert_num_queries(3):
        de_guantes = comparativo.de(guantes)

    assert (de_cemento.unidad, de_cemento.cantidad, de_cemento.costo_de_opus) == (
        "kilo",
        D("100"),
        D("4"),
    )
    assert [o.precio_comparable for o in de_cemento.ofertas] == [D("4.5")]
    assert [r.insumo for r in de_cemento.por_pedir] == [cemento]
    assert (de_guantes.unidad, de_guantes.cantidad, de_guantes.costo_de_opus) == (
        "par",
        D("12"),
        None,
    )
    assert [o.precio_comparable for o in de_guantes.ofertas] == [D("45")]
    assert de_guantes.por_pedir == [guantes]


def test_por_cotizar_es_lo_por_pedir_de_requisiciones_enviadas_y_de_la_bolsa(g, cemento):
    _requisitar(g, g.muros(1), cemento, "3")
    _requisitar(g, g.muros(2), cemento, "2")
    (arena,) = _requisitar(g, g.muros(1), g.insumo("MAT-ARE"), "0.5")
    requisiciones.cancelar_renglon(g.residente, arena, "Ya no hace falta")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(3)], g.insumo("EQ-REV"), D("1"))
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))

    pendientes = comparativo.por_cotizar(g.obra)

    assert [(p.item, p.cantidad, p.unidad) for p in pendientes] == [
        (cemento, D("5"), "bulto"),
        (guantes, D("12"), "par"),
    ]


def test_el_comparativo_va_en_la_unidad_mas_usada_en_lo_por_pedir(g, cemento, kilo):
    _requisitar(g, g.muros(1), cemento, "1")
    _requisitar(g, g.muros(2), cemento, "50", unidad=kilo)
    _requisitar(g, g.muros(3), cemento, "25", unidad=kilo)

    resultado = comparativo.de(cemento)

    assert (resultado.unidad, resultado.cantidad, resultado.costo_de_opus) == (
        "kilo",
        D("125"),
        D("4"),
    )


def test_una_cotizacion_sin_precios_validos_no_se_captura(g, cemento, kilo):
    cemex = _proveedor(g, "Cemex")
    otra = arboleda(obra="Otra obra", sufijo="-otra")
    # De otra clave: la unidad de otra obra con la misma clave sí aplica (ADR 0019).
    lata_de_la_arena = unidades.definir(otra.compras, otra.insumo("MAT-ARE"), "lata", D("0.019"))

    for precios, mensaje in (
        ([], "al menos un precio"),
        ([Precio(cemento, D("0"))], "mayor que cero"),
        ([Precio(otra.insumo("MAT-CEM"), D("190"))], "no es de esta obra"),
        ([Precio(cemento, D("190"), lata_de_la_arena)], "«lata» no es una unidad"),
        ([Precio(cemento, D("190")), Precio(cemento, D("4"), kilo)], "dos veces"),
    ):
        with pytest.raises(cotizaciones.CotizacionRechazada, match=mensaje):
            cotizaciones.capturar(g.compras, g.obra, cemex, precios)


def test_corregir_una_cotizacion_reemplaza_sus_precios_y_sus_condiciones(g, cemento, kilo):
    arena = g.insumo("MAT-ARE")
    cemex = _proveedor(g, "Cemex")
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(cemento, D("1950"))],
        condiciones=Condiciones(
            dias_de_entrega=3,
            forma_de_pago=FormaDePago.CREDITO,
            dias_de_credito=30,
            otras="Descarga por cuenta de la obra",
        ),
    )

    cotizaciones.corregir(
        g.compras,
        cotizacion,
        [Precio(cemento, D("3.9"), kilo), Precio(arena, D("310"))],
        fecha=datetime.date(2026, 10, 14),
        condiciones=Condiciones(dias_de_entrega=2, forma_de_pago=FormaDePago.CONTADO),
    )

    cotizacion.refresh_from_db()
    assert (
        cotizacion.fecha,
        cotizacion.dias_de_entrega,
        cotizacion.forma_de_pago,
        cotizacion.dias_de_credito,
        cotizacion.otras_condiciones,
    ) == (datetime.date(2026, 10, 14), 2, FormaDePago.CONTADO, None, "")
    assert [(r.item, r.precio, r.unidad, r.factor) for r in cotizacion.renglones.all()] == [
        (cemento, D("3.9"), "kilo", D("0.02")),
        (arena, D("310"), "m3", D("1")),
    ]


# Condiciones de la cotización.


def test_una_cotizacion_se_captura_con_vigencia_entrega_flete_y_forma_de_pago(g, cemento):
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        _proveedor(g, "Cemex"),
        [Precio(cemento, D("195"))],
        fecha=datetime.date(2026, 10, 14),
        condiciones=Condiciones(
            vigencia=datetime.date(2026, 10, 31),
            dias_de_entrega=3,
            flete=Flete.INCLUIDO,
            forma_de_pago=FormaDePago.CREDITO,
            dias_de_credito=30,
            otras="  Descarga por cuenta de la obra ",
        ),
    )

    cotizacion.refresh_from_db()
    assert (
        cotizacion.vigencia,
        cotizacion.dias_de_entrega,
        cotizacion.flete,
        cotizacion.forma_de_pago,
        cotizacion.dias_de_credito,
        cotizacion.otras_condiciones,
    ) == (
        datetime.date(2026, 10, 31),
        3,
        Flete.INCLUIDO,
        FormaDePago.CREDITO,
        30,
        "Descarga por cuenta de la obra",
    )


def test_las_condiciones_que_no_cuadran_no_se_capturan(g, cemento):
    cemex = _proveedor(g, "Cemex")
    el_14 = datetime.date(2026, 10, 14)

    for condiciones, mensaje in (
        (Condiciones(dias_de_credito=30), "solo con crédito"),
        (Condiciones(forma_de_pago=FormaDePago.CONTADO, dias_de_credito=30), "solo con crédito"),
        (Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=0), "mayores que cero"),
        (Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=1000), "hasta 999"),
        (Condiciones(dias_de_entrega=-1), "no pueden ser negativos"),
        (Condiciones(vigencia=datetime.date(2026, 10, 13)), "anterior a la fecha"),
        (Condiciones(flete="a medias"), "flete"),
        (Condiciones(forma_de_pago="trueque"), "forma de pago"),
    ):
        with pytest.raises(cotizaciones.CotizacionRechazada, match=mensaje):
            cotizaciones.capturar(
                g.compras,
                g.obra,
                cemex,
                [Precio(cemento, D("195"))],
                fecha=el_14,
                condiciones=condiciones,
            )
    assert not cemex.cotizaciones.exists()


@pytest.fixture
def el_23_de_noche(time_machine) -> datetime.date:
    """Las 23:30 del 23 de diciembre de 2026 en la obra: en UTC ya es el 24."""
    time_machine.move_to(datetime.datetime(2026, 12, 24, 5, 30, tzinfo=datetime.UTC), tick=False)
    return datetime.date(2026, 12, 23)


@pytest.mark.parametrize("fecha", [datetime.date(2026, 12, 24), datetime.date(2027, 12, 23)])
def test_una_cotizacion_con_fecha_futura_no_se_captura(g, cemento, el_23_de_noche, fecha):
    cemex = _proveedor(g, "Cemex")

    with pytest.raises(
        cotizaciones.CotizacionRechazada,
        match="La fecha de la cotización no puede ser futura",
    ):
        cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("100"))], fecha=fecha)

    assert not cemex.cotizaciones.exists()
    # Control: la de hoy sí.
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(cemento, D("100"))], fecha=el_23_de_noche
    )
    assert cemex.cotizaciones.get().fecha == el_23_de_noche


def test_una_cotizacion_no_se_corrige_a_una_fecha_futura(g, cemento, el_23_de_noche):
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        _proveedor(g, "Cemex"),
        [Precio(cemento, D("100"))],
        fecha=datetime.date(2026, 12, 20),
    )
    precios = [Precio(cemento, D("120"))]

    with pytest.raises(cotizaciones.CotizacionRechazada, match="no puede ser futura"):
        cotizaciones.corregir(
            g.compras, cotizacion, precios, fecha=el_23_de_noche + datetime.timedelta(days=1)
        )

    cotizacion.refresh_from_db()
    assert cotizacion.fecha == datetime.date(2026, 12, 20)
    assert cotizacion.renglones.get().precio == D("100")
    # Control: a la de hoy sí se corrige.
    cotizaciones.corregir(g.compras, cotizacion, precios, fecha=el_23_de_noche)
    cotizacion.refresh_from_db()
    assert (cotizacion.fecha, cotizacion.renglones.get().precio) == (el_23_de_noche, D("120"))


def test_una_cotizacion_lleva_hasta_999_dias_de_credito(g, cemento):
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        _proveedor(g, "Cemex"),
        [Precio(cemento, D("195"))],
        condiciones=Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=999),
    )

    cotizacion.refresh_from_db()
    assert cotizacion.dias_de_credito == 999


def test_una_cotizacion_sin_condiciones_se_sigue_capturando(g, cemento):
    cotizacion = cotizaciones.capturar(
        g.compras, g.obra, _proveedor(g, "Cemex"), [Precio(cemento, D("195"))]
    )

    cotizacion.refresh_from_db()
    assert (
        cotizacion.vigencia,
        cotizacion.dias_de_entrega,
        cotizacion.flete,
        cotizacion.forma_de_pago,
        cotizacion.dias_de_credito,
        cotizacion.otras_condiciones,
    ) == (None, None, "", "", None, "")


def test_el_comparativo_marca_vencida_la_oferta_que_paso_su_vigencia_y_se_puede_elegir(g, cemento):
    _requisitar(g, g.muros(1), cemento, "3")
    hoy = timezone.localdate()
    hace_10_dias = hoy - datetime.timedelta(days=10)
    cemex, holcim, clavo = (_proveedor(g, n) for n in ("Cemex", "Holcim", "El Clavo"))
    for proveedor, precio, vigencia in (
        (cemex, "190", hoy - datetime.timedelta(days=1)),
        (holcim, "195", hoy),
        (clavo, "200", None),
    ):
        cotizaciones.capturar(
            g.compras,
            g.obra,
            proveedor,
            [Precio(cemento, D(precio))],
            fecha=hace_10_dias,
            condiciones=Condiciones(vigencia=vigencia, flete=Flete.APARTE),
        )

    resultado = comparativo.de(cemento)

    assert [(o.proveedor.nombre, o.vencida) for o in resultado.ofertas] == [
        ("Cemex", True),
        ("Holcim", False),
        ("El Clavo", False),
    ]
    assert [o.cotizacion.flete for o in resultado.ofertas] == [Flete.APARTE] * 3
    comparativo.elegir(g.compras, cemento, cemex)
    assert comparativo.de(cemento).elegida.proveedor == cemex


# Corregir con items que ya no se cotizan.


@pytest.fixture
def ya_no_se_cotizan(g, cemento, kilo):
    """Una cotización con el cemento a 4.5 por kilo y tres items que después ya no se cotizan:
    los guantes (cancelados), las botas (rechazadas) y la arena, cotizada por viaje (7 m3),
    que una versión nueva del presupuesto clasifica como mano de obra."""
    arena = g.insumo("MAT-ARE")
    viaje = unidades.definir(g.compras, arena, "viaje", D("7"))
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    botas = bolsa.pedir(g.residente, g.obra, "Botas dieléctricas", "par", D("3"))
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        _proveedor(g, "El Clavo"),
        [
            Precio(cemento, D("4.5"), kilo),
            Precio(guantes, D("45")),
            Precio(botas, D("610")),
            Precio(arena, D("1800"), viaje),
        ],
    )
    bolsa.cancelar(g.residente, guantes, "Ya no hace falta")
    bolsa.rechazar(g.compras, botas, "Las da el subcontratista")
    publicar_sintetico(
        g.obra,
        archivo_sintetico(recursos=recursos_con("MAT-ARE", TipoRecurso=TipoRecurso.MANO_DE_OBRA)),
    )
    arena.refresh_from_db()
    guantes.refresh_from_db()
    botas.refresh_from_db()
    return cotizacion, guantes, botas, arena, viaje


def _renglones(cotizacion):
    return [(r.item, r.precio, r.unidad, r.factor) for r in cotizacion.renglones.all()]


def _corregir(g, cotizacion, precios):
    cotizaciones.corregir(g.compras, cotizacion, precios, fecha=cotizacion.fecha)


def test_corregir_conserva_tal_cual_lo_que_ya_no_se_cotiza_si_no_cambia(
    g, cemento, kilo, ya_no_se_cotizan
):
    cotizacion, guantes, botas, arena, viaje = ya_no_se_cotizan
    # El viaje de arena pasa a 6 m3: el renglón conserva los 7 con que se capturó.
    unidades.cambiar_factor(g.compras, viaje, D("6"), obra=g.obra)

    _corregir(
        g,
        cotizacion,
        [
            Precio(cemento, D("4.8"), kilo),
            Precio(guantes, D("45")),
            Precio(botas, D("610")),
            Precio(arena, D("1800"), viaje),
        ],
    )

    assert _renglones(cotizacion) == [
        (cemento, D("4.8"), "kilo", D("0.02")),
        (guantes, D("45"), "par", None),
        (botas, D("610"), "par", None),
        (arena, D("1800"), "viaje", D("7")),
    ]
    (conservado,) = [r for r in cotizacion.renglones.all() if r.insumo == arena]
    assert conservado.unidad_de_compra == viaje


def test_corregir_rechaza_cambiar_lo_que_ya_no_se_cotiza_y_la_cotizacion_no_cambia(
    g, cemento, kilo, ya_no_se_cotizan
):
    cotizacion, guantes, botas, arena, viaje = ya_no_se_cotizan
    antes = _renglones(cotizacion)
    de_siempre = {
        guantes: Precio(guantes, D("45")),
        botas: Precio(botas, D("610")),
        arena: Precio(arena, D("1800"), viaje),
    }
    for cambiado, mensaje in (
        (Precio(guantes, D("46")), f"{guantes} está cancelado."),
        (Precio(botas, D("600")), f"{botas} está rechazado."),
        (Precio(arena, D("1750"), viaje), f"«{arena}» no se requisita."),
        (Precio(arena, D("1800")), f"«{arena}» no se requisita."),
    ):
        precios = [Precio(cemento, D("4.8"), kilo), *de_siempre.values()]
        precios = [cambiado if p.item == cambiado.item else p for p in precios]

        with pytest.raises(cotizaciones.CotizacionRechazada) as error:
            _corregir(g, cotizacion, precios)

        assert str(error.value) == mensaje
        assert _renglones(cotizacion) == antes

    # Control: la misma llamada con sus precios de siempre corrige el cemento.
    _corregir(g, cotizacion, [Precio(cemento, D("4.8"), kilo), *de_siempre.values()])
    assert _renglones(cotizacion)[0] == (cemento, D("4.8"), "kilo", D("0.02"))


def test_corregir_quita_lo_que_ya_no_se_cotiza_si_se_borra_su_precio(
    g, cemento, kilo, ya_no_se_cotizan
):
    cotizacion, _, botas, _, _ = ya_no_se_cotizan

    _corregir(g, cotizacion, [Precio(cemento, D("4.8"), kilo), Precio(botas, D("610"))])

    assert _renglones(cotizacion) == [
        (cemento, D("4.8"), "kilo", D("0.02")),
        (botas, D("610"), "par", None),
    ]


def test_lo_que_ya_no_se_cotiza_no_se_agrega_a_una_cotizacion(g, cemento, kilo, ya_no_se_cotizan):
    _, guantes, botas, arena, viaje = ya_no_se_cotizan
    otra = cotizaciones.capturar(
        g.compras, g.obra, _proveedor(g, "Cemex"), [Precio(cemento, D("4.6"), kilo)]
    )
    for precio, mensaje in (
        (Precio(guantes, D("45")), f"{guantes} está cancelado."),
        (Precio(botas, D("610")), f"{botas} está rechazado."),
        (Precio(arena, D("1800"), viaje), f"«{arena}» no se requisita."),
    ):
        with pytest.raises(cotizaciones.CotizacionRechazada) as al_capturar:
            cotizaciones.capturar(
                g.compras, g.obra, _proveedor(g, "Holcim"), [Precio(cemento, D("4.7")), precio]
            )
        assert str(al_capturar.value) == mensaje

        # Corregir otra cotización tampoco lo agrega, con el mismo precio que tiene en la primera.
        with pytest.raises(cotizaciones.CotizacionRechazada) as al_corregir:
            _corregir(g, otra, [Precio(cemento, D("4.6"), kilo), precio])
        assert str(al_corregir.value) == mensaje

    # Control: el cemento sí se agrega y se corrige.
    _corregir(g, otra, [Precio(cemento, D("4.9"), kilo)])
    assert _renglones(otra) == [(cemento, D("4.9"), "kilo", D("0.02"))]
    assert not Cotizacion.objects.filter(proveedor__nombre="Holcim").exists()
