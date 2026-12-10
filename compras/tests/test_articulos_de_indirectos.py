"""Artículos de indirectos (spec #36, ticket #52): se piden, se cotizan, se piden al proveedor y
se reciben como los de la bolsa de la obra, sin contar en ella. Los datos, en
`compras.tests.indirectos`."""

from decimal import Decimal as D

import pytest
from django.utils import timezone

from almacen import libro, unidades
from compras import bolsa, cotizaciones, devoluciones, pedidos, recepciones
from compras.cotizaciones import Precio
from compras.models import (
    ArticuloDeLaBolsa,
    EstadoDePedido,
    EstadoDeRenglon,
    RenglonDeCotizacion,
)
from compras.tests import indirectos as datos
from compras.tests.indirectos import (
    INDIRECTOS,
    OBRA,
    botas,
    escobas,
    garrafones,
    guantes,
    recibir_completo,
    toner,
)
from obras import avisos
from obras.tests.utiles import asignar, crear_usuario

pytestmark = pytest.mark.django_db

g, s, cemex, robledo, caso = datos.g, datos.s, datos.cemex, datos.robledo, datos.caso
almacenista, foto = datos.almacenista, datos.foto


def _folios_y_bolsas(*articulos) -> list[tuple[str, str]]:
    return [(a.folio, a.bolsa) for a in articulos]


def test_cada_articulo_va_a_su_bolsa_y_las_dos_comparten_la_numeracion(g, s):
    b1, b2, b3 = guantes(g), garrafones(g), toner(g)

    assert _folios_y_bolsas(b1, b2, b3) == [("B-1", OBRA), ("B-2", INDIRECTOS), ("B-3", INDIRECTOS)]
    assert [a.marca for a in (b1, b2, b3)] == [
        "bolsa de la obra",
        "bolsa de indirectos",
        "bolsa de indirectos",
    ]
    # El siguiente es B-4, aunque va a la bolsa de la obra, y el de S es B-5, aunque va a la de
    # indirectos.
    assert _folios_y_bolsas(botas(g), escobas(g, s)) == [("B-4", OBRA), ("B-5", INDIRECTOS)]


def test_una_bolsa_que_no_existe_se_rechaza_y_no_pide_nada(g):
    with pytest.raises(bolsa.BolsaRechazada, match="Elige la bolsa: la de la obra o la de indir"):
        bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"), bolsa="de-nadie")

    assert not ArticuloDeLaBolsa.objects.exists()
    # Control: lo mismo, a la de indirectos, sí se pide.
    pedido = bolsa.pedir(
        g.residente, g.obra, "Guantes de carnaza", "par", D("12"), bolsa=INDIRECTOS
    )
    assert (pedido.folio, pedido.bolsa) == ("B-1", INDIRECTOS)


# Cotizar y pedir al proveedor.


def test_un_pedido_lleva_insumos_y_articulos_de_las_dos_bolsas_y_se_emite_bajo_el_umbral(caso):
    caso.cotizar()

    ca_1 = caso.ca_1()

    assert ca_1.folio == "CA-1"
    assert sorted((r.descripcion, r.cantidad, r.subtotal) for r in ca_1.renglones.all()) == [
        ("Cemento gris", D("10"), D("1900.00")),
        ("Garrafones de agua", D("20"), D("700.00")),
        ("Guantes de carnaza", D("12"), D("120.00")),
    ]
    assert (ca_1.subtotal, ca_1.estado) == (D("2720.00"), EstadoDePedido.EMITIDO)


def test_compras_los_cotiza_en_su_unidad_sin_factor(caso):
    caso.cotizar()

    cotizados = {
        r.articulo.folio: (r.unidad, r.factor, r.precio)
        for r in RenglonDeCotizacion.objects.filter(articulo__isnull=False)
    }

    assert cotizados == {
        "B-1": ("par", None, D("10")),
        "B-2": ("pza", None, D("35")),
        "B-3": ("pza", None, D("1250")),
    }
    # En otra unidad no se cotiza.
    kilo = unidades.definir(caso.g.compras, caso.g.insumo("MAT-CEM"), "kilo", D("0.02"))
    with pytest.raises(cotizaciones.CotizacionRechazada, match="se cotiza en pza"):
        cotizaciones.capturar(
            caso.g.compras, caso.g.obra, caso.cemex, [Precio(caso.b2, D("35"), kilo)]
        )


def test_lo_de_indirectos_no_cuenta_en_el_ahorro_de_compra(caso):
    caso.cotizar()

    ca_1 = caso.ca_1()

    # El del cemento: 10 bultos a $200.00 de Opus contra $190.00. Contando los garrafones, con
    # costo de Opus cero, daría -$600.00.
    assert ca_1.ahorro_de_compra == D("100.00")


# Lo de indirectos no cuenta en la bolsa de la obra.


def test_lo_de_indirectos_no_cuenta_en_lo_comprometido_de_la_bolsa_de_la_obra(caso):
    caso.cotizar()
    caso.ca_1()
    caso.ca_2()

    # Contando los garrafones y el tóner serían $3,320.00.
    assert bolsa.de(caso.g.obra).comprometido == D("120.00")


REBASADA = "La bolsa de la obra quedó rebasada"


def _rebasada(usuario) -> list[str]:
    return [r.aviso.texto for r in avisos.bandeja(usuario) if r.aviso.texto.startswith(REBASADA)]


def test_lo_de_indirectos_no_rebasa_la_bolsa_de_la_obra_y_lo_de_la_bolsa_si(caso):
    g = caso.g
    otro_de_compras = crear_usuario("compras-2")
    asignar(otro_de_compras, "compras", g.obra)
    caso.cotizar()
    caso.ca_1()

    caso.ca_2()  # solo B-3, $2,500.00: contado, la rebasaría

    for quien in (g.direccion, otro_de_compras, g.compras):
        assert _rebasada(quien) == []
    # Control: B-4 lleva lo comprometido a $420.00, sobre los $374.40288 de la bolsa.
    ca_3 = caso.pedido_de_b4(datos.botas(g))
    assert bolsa.de(g.obra).comprometido == D("420.00")
    assert _rebasada(g.direccion) == [f"{REBASADA} con el {ca_3}."]
    assert _rebasada(otro_de_compras) == [f"{REBASADA} con el {ca_3}."]


def test_con_la_bolsa_ya_rebasada_un_pedido_solo_de_indirectos_no_vuelve_a_avisar(caso, s):
    g = caso.g
    caso.cotizar()
    caso.ca_1()
    ca_2 = caso.pedido_de_b4(datos.botas(g))  # B-4 solo, antes que B-3: la rebasa
    assert _rebasada(g.direccion) == [f"{REBASADA} con el {ca_2}."]
    escobas = datos.escobas(g, s)
    cotizaciones.capturar(g.compras, g.obra, caso.cemex, [Precio(escobas, D("45"))])

    pedidos.crear(
        g.compras, g.obra, caso.cemex, caso.robledo, [pedidos.Renglon(escobas, D("3"), D("45"))]
    )

    assert _rebasada(g.direccion) == [f"{REBASADA} con el {ca_2}."]


# Recibir.


def _renglon(pedido, articulo):
    return pedido.renglones.get(articulo=articulo)


def test_al_recibirse_se_dan_por_consumidos_y_solo_el_cemento_entra_al_almacen(
    caso, almacenista, foto
):
    caso.cotizar()
    ca_1 = caso.ca_1()

    recibir_completo(almacenista, ca_1, foto)

    assert libro.existencias(caso.g.obra) == {caso.g.insumo("MAT-CEM").pk: D("10")}
    ca_1.refresh_from_db()
    assert ca_1.estado == EstadoDePedido.CERRADO


@pytest.mark.parametrize(
    ("de", "bolsa_de"),
    [
        ("b2", "Garrafones de agua» es de la bolsa de indirectos"),
        ("b1", "Guantes de carnaza» es de la bolsa de la obra"),
    ],
)
def test_un_articulo_no_se_marca_directo_al_frente_y_el_mensaje_dice_su_bolsa(
    caso, almacenista, foto, de, bolsa_de
):
    caso.cotizar()
    ca_1 = caso.ca_1()
    directo = _renglon(ca_1, getattr(caso, de))

    with pytest.raises(recepciones.RecepcionRechazada) as rechazo:
        recibir_completo(almacenista, ca_1, foto, directo_al_frente=[directo])

    assert str(rechazo.value) == (
        f"«{bolsa_de}: no se marca directo al frente (no entra al almacén)."
    )


def test_lo_recibido_de_indirectos_no_cuenta_en_lo_recibido_de_la_bolsa_de_la_obra(
    caso, almacenista, foto
):
    caso.cotizar()
    ca_1 = caso.ca_1()
    recepcion = recibir_completo(almacenista, ca_1, foto)
    hoy = timezone.localdate()

    # Contando los garrafones serían $820.00.
    assert recepciones.valuado(caso.g.obra, hoy).de_la_bolsa == D("120.00")
    assert recepciones.valuado_por_articulo(caso.g.obra, hoy) == {caso.b1.pk: D("120.00")}

    # El almacenista devuelve 2 garrafones al proveedor.
    garrafones = recepcion.renglones.get(renglon__articulo=caso.b2)
    devoluciones.devolver(almacenista, recepcion, {garrafones: D("2")}, motivo="Llegaron rotos")

    assert recepciones.valuado(caso.g.obra, hoy).de_la_bolsa == D("120.00")
    assert recepciones.valuado_por_articulo(caso.g.obra, hoy) == {caso.b1.pk: D("120.00")}


# Cancelar y rechazar, como en la bolsa de la obra.


def test_quien_lo_pidio_cancela_un_articulo_de_indirectos_con_motivo_antes_de_pedirlo(caso, s):
    with pytest.raises(bolsa.BolsaRechazada, match="Solo quien pidió"):
        bolsa.cancelar(s, caso.b3, "No hace falta")

    bolsa.cancelar(caso.g.residente, caso.b3, "Ya hay tóner en la oficina")

    caso.b3.refresh_from_db()
    assert (caso.b3.estado, caso.b3.motivo) == (
        EstadoDeRenglon.CANCELADO,
        "Ya hay tóner en la oficina",
    )
    assert list(bolsa.por_pedir(caso.g.obra)) == [caso.b1, caso.b2]


def test_ya_pedido_no_se_cancela(caso):
    caso.cotizar()
    caso.ca_1()
    caso.ca_2()

    with pytest.raises(bolsa.BolsaRechazada, match="B-3 Tóner para impresora ya está pedido"):
        bolsa.cancelar(caso.g.residente, caso.b3, "Ya no hace falta")


def _avisos(usuario) -> list[str]:
    return [r.aviso.texto for r in avisos.bandeja(usuario)]


def test_compras_rechaza_y_el_aviso_dice_de_que_bolsa_se_rechazo(caso, s):
    datos.botas(caso.g)
    b5 = datos.escobas(caso.g, s)

    bolsa.rechazar(caso.g.compras, b5, "Lo surte la oficina central")
    bolsa.rechazar(caso.g.compras, caso.b1, "Hay guantes en el almacén")

    b5.refresh_from_db()
    assert (b5.estado, b5.motivo) == (EstadoDeRenglon.RECHAZADO, "Lo surte la oficina central")
    assert _avisos(s) == [
        "Compras rechazó B-5 Escobas de la bolsa de indirectos: Lo surte la oficina central"
    ]
    # Control: el de B-1, de la bolsa de la obra, le llega a R.
    assert _avisos(caso.g.residente) == [
        "Compras rechazó B-1 Guantes de carnaza de la bolsa de la obra: Hay guantes en el almacén"
    ]
