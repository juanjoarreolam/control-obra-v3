"""Requisiciones: borrador, renglones con saldo por requisitar, envío, cancelación y rechazo."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import empresas, pedidos, propuestas, proveedores, requisiciones
from compras.models import EstadoDeRenglon, EstadoDeRequisicion
from compras.propuestas import Propuesto
from compras.tests.utiles import ahora_solo_con, arboleda
from obras import avisos
from obras.tests.utiles import (
    asignar,
    avisos_de,
    con_rol,
    crear_administrador,
    crear_usuario,
    enlaces_de_la_bandeja,
)
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.tests.utiles import (
    edificio_4_en_lugar_del_3,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def test_no_se_puede_crear_otra_requisicion_con_un_borrador_abierto_en_la_misma_obra(g):
    borrador = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.YaHayBorrador) as error:
        requisiciones.crear(g.residente, g.obra)

    assert error.value.borrador == borrador
    assert borrador.estado == EstadoDeRequisicion.BORRADOR


def test_otro_residente_si_puede_tener_su_borrador_en_la_misma_obra(g):
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    requisiciones.crear(g.residente, g.obra)

    assert requisiciones.crear(otro, g.obra).pedida_por == otro


def _textos(usuario):
    return [recibido.aviso.texto for recibido in avisos.bandeja(usuario)]


def test_requisitar_mas_que_el_saldo_pide_motivo(g):
    requisicion = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("5"))

    assert error.value.exceso == D("1")  # saldo: 4 bultos
    assert not requisicion.renglones.exists()

    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("5"), motivo="Se desperdició"
    )
    assert renglon.motivo_de_exceso == "Se desperdició"


def test_al_enviar_lo_que_rebasa_el_saldo_avisa_a_compras_y_direccion(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (cemento,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("5"), motivo="Se desperdició"
    )
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-ARE"), D("0.5"))

    requisiciones.enviar(g.residente, requisicion)

    cemento.refresh_from_db()
    assert cemento.exceso == D("1")
    for usuario in (g.compras, g.direccion):
        assert _textos(usuario) == ["R-1 de residente rebasa el saldo por requisitar en 1 renglón."]
        # Los roles de serie abren la requisición: les llega con su liga.
        assert enlaces_de_la_bandeja(usuario) == [
            reverse("compras:requisicion", args=[requisicion.pk])
        ]
    assert _textos(g.residente) == []


def test_el_aviso_de_rebase_liga_a_la_requisicion_solo_a_quien_la_abre(client, g):
    admin = crear_administrador("admin-de-roles")
    sin_requisiciones = con_rol(admin, crear_usuario("comprador"), g.obra, "pedidos.editar")
    con_requisiciones = con_rol(
        admin, crear_usuario("jefe"), g.obra, "pedidos.editar", "requisiciones.ver"
    )
    # Editar requisiciones abre la pantalla de las propias, no la de otro: le llega sin liga.
    edita_las_suyas = con_rol(
        admin,
        crear_usuario("comprador-que-requisita"),
        g.obra,
        "pedidos.editar",
        "requisiciones.editar",
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("5"), motivo="Se desperdició"
    )

    requisiciones.enviar(g.residente, requisicion)

    texto = "R-1 de residente rebasa el saldo por requisitar en 1 renglón."
    assert _textos(sin_requisiciones) == _textos(edita_las_suyas) == [texto]
    assert enlaces_de_la_bandeja(sin_requisiciones) == [""]
    assert enlaces_de_la_bandeja(edita_las_suyas) == [""]
    liga = reverse("compras:requisicion", args=[requisicion.pk])
    assert enlaces_de_la_bandeja(con_requisiciones) == [liga]
    client.force_login(con_requisiciones)
    assert client.get(liga).status_code == 200
    for sin_liga in (sin_requisiciones, edita_las_suyas):
        client.force_login(sin_liga)
        assert client.get(liga).status_code == 403


def test_la_pantalla_de_la_requisicion_la_abre_quien_la_abre(client, g):
    """La pantalla responde con la pregunta de `compras.acceso`: en Arboleda, «autor» y «editor»
    editan requisiciones y «lector» las ve. El borrador ajeno no existe (404); lo que no se abre,
    403."""
    admin = crear_administrador("admin-de-roles")
    autor = con_rol(admin, crear_usuario("autor"), g.obra, "requisiciones.editar")
    editor = con_rol(admin, crear_usuario("editor"), g.obra, "requisiciones.editar")
    lector = con_rol(admin, crear_usuario("lector"), g.obra, "requisiciones.ver")
    enviada = requisiciones.crear(autor, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.enviar(autor, enviada)
    borrador = requisiciones.crear(autor, g.obra)
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(g.insumo("MAT-CEM"), g.muros(1), D("4"))],
        necesidades={},
    )

    def estado(usuario, requisicion):
        client.force_login(usuario)
        return client.get(reverse("compras:requisicion", args=[requisicion.pk])).status_code

    assert estado(editor, borrador) == 404
    assert estado(editor, enviada) == 403
    assert estado(lector, propuesta) == 403
    assert estado(lector, enviada) == 200  # control
    assert estado(autor, borrador) == 200  # control


def test_si_otro_envio_antes_y_ya_no_alcanza_el_saldo_enviar_pide_motivo(g):
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    mia = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(mia, [g.muros(1)], g.insumo("MAT-CEM"), D("3"))
    suya = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(suya, [g.muros(1)], g.insumo("MAT-CEM"), D("2"))
    requisiciones.enviar(otro, suya)

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.enviar(g.residente, mia)
    assert error.value.renglones == [renglon]
    mia.refresh_from_db()
    assert mia.es_borrador

    requisiciones.enviar(g.residente, mia, motivos={renglon.pk: "Urge"})

    renglon.refresh_from_db()
    assert renglon.motivo_de_exceso == "Urge"
    assert renglon.exceso == D("1")
    assert mia.folio == "R-2"


def test_enviar_deja_sin_motivo_al_renglon_que_no_rebasa_aunque_lo_trajera(g):
    """4 bulto de 4 con «Merma» guardado, como cuando el campo del motivo se esconde sin vaciarse:
    no rebasa, y se envía sin motivo. Control: la arena, 0.9 de 0.8 con «Merma», lo conserva."""
    borrador = requisiciones.crear(g.residente, g.obra)
    (del_cemento,) = requisiciones.agregar(
        borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("4"), motivo="Merma"
    )
    (de_la_arena,) = requisiciones.agregar(
        borrador, [g.muros(1)], g.insumo("MAT-ARE"), D("0.9"), motivo="Merma"
    )
    assert del_cemento.motivo_de_exceso == "Merma"

    requisiciones.enviar(g.residente, borrador)

    del_cemento.refresh_from_db()
    de_la_arena.refresh_from_db()
    assert (del_cemento.exceso, del_cemento.motivo_de_exceso) == (None, "")
    assert (de_la_arena.exceso, de_la_arena.motivo_de_exceso) == (D("0.1"), "Merma")


def test_al_enviar_el_motivo_escrito_gana_al_guardado(g):
    """Los dos renglones rebasan y traen motivo guardado. El que se escribe al enviar (otra pestaña
    lo guardó mientras «Antes de enviar» lo pedía) reemplaza al guardado; al otro le vale el
    suyo."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    (del_1,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("5"), motivo="Merma")
    (del_2,) = requisiciones.agregar(borrador, [g.muros(2)], cemento, D("6"), motivo="Desperdicio")

    requisiciones.enviar(g.residente, borrador, motivos={del_1.pk: "Urge"})

    del_1.refresh_from_db()
    del_2.refresh_from_db()
    assert (del_1.exceso, del_1.motivo_de_exceso) == (D("1"), "Urge")
    assert (del_2.exceso, del_2.motivo_de_exceso) == (D("2"), "Desperdicio")


def _enviada(g, *cargos):
    """Una requisición enviada con (partida, clave, cantidad) en unidad de Opus."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    for partida, clave, cantidad in cargos:
        requisiciones.agregar(requisicion, [partida], g.insumo(clave), D(cantidad))
    return requisiciones.enviar(g.residente, requisicion).requisicion


def _cantidades(renglones):
    return {r.partida.lote.nombre[-1]: r.cantidad for r in renglones}


@pytest.fixture
def faltan_3_1_y_4(g):
    """Cemento en Muros: ya se requisitó 1 bulto del Edificio 1 y 3 del 2 (de 4 en cada uno)."""
    _enviada(g, (g.muros(1), "MAT-CEM", "1"), (g.muros(2), "MAT-CEM", "3"))
    return [g.muros(1), g.muros(2), g.muros(3)]


def test_repartir_entre_tres_lotes_lo_que_falta_en_total_da_a_cada_uno_lo_suyo(g, faltan_3_1_y_4):
    requisicion = requisiciones.crear(g.residente, g.obra)

    renglones = requisiciones.agregar(requisicion, faltan_3_1_y_4, g.insumo("MAT-CEM"), D("8"))

    assert _cantidades(renglones) == {"1": D("3"), "2": D("1"), "3": D("4")}


def test_repartir_menos_de_lo_que_falta_es_proporcional(g, faltan_3_1_y_4):
    requisicion = requisiciones.crear(g.residente, g.obra)

    renglones = requisiciones.agregar(requisicion, faltan_3_1_y_4, g.insumo("MAT-CEM"), D("4"))

    # 4 × (3, 1, 4) / 8 = 1.5, 0.5, 2 → en enteros, como se capturó; el que no recibe nada no
    # lleva renglón.
    assert _cantidades(renglones) == {"1": D("2"), "3": D("2")}


def test_repartir_menos_de_lo_que_falta_en_enteros_no_pasa_a_un_lote_de_su_saldo(g):
    """Faltan 0.9, 0.1 y 2: 2 × (0.9, 0.1, 2) / 3 = 0.6, 0.07, 1.33 → en enteros, 0, 0 y 1. El
    bulto que sobra no va al Edificio 1, el más lejos de su parte: rebasaría por 0.1 su saldo."""
    _enviada(
        g,
        (g.muros(1), "MAT-CEM", "3.1"),
        (g.muros(2), "MAT-CEM", "3.9"),
        (g.muros(3), "MAT-CEM", "2"),
    )
    requisicion = requisiciones.crear(g.residente, g.obra)

    renglones = requisiciones.agregar(
        requisicion, [g.muros(1), g.muros(2), g.muros(3)], g.insumo("MAT-CEM"), D("2")
    )

    assert _cantidades(renglones) == {"3": D("2")}


def test_repartir_con_decimales_reparte_con_esos_decimales(g, faltan_3_1_y_4):
    requisicion = requisiciones.crear(g.residente, g.obra)

    renglones = requisiciones.agregar(requisicion, faltan_3_1_y_4, g.insumo("MAT-CEM"), D("4.0"))

    assert _cantidades(renglones) == {"1": D("1.5"), "2": D("0.5"), "3": D("2")}


def test_repartir_mas_de_lo_que_falta_completa_cada_lote_y_el_resto_pide_motivo(g, faltan_3_1_y_4):
    requisicion = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar(requisicion, faltan_3_1_y_4, g.insumo("MAT-CEM"), D("10"))
    assert error.value.exceso == D("2")

    renglones = requisiciones.agregar(
        requisicion, faltan_3_1_y_4, g.insumo("MAT-CEM"), D("10"), motivo="Merma"
    )
    # Lo que sobra (2) se reparte según la explosión de cada lote (4, 4, 4).
    assert sum(r.cantidad for r in renglones) == D("10")
    assert all(
        c >= falta for c, falta in zip(_cantidades(renglones).values(), (3, 1, 4), strict=True)
    )


# Un total que cabe en lo que falta baja de decimales, hasta 4, antes de pasar a un lote de lo suyo
# (spec #753, A6). Lo que falta en cada lote, en Arboleda: Cimentación 61.20204 bulto de cemento;
# Muros 4 bulto y 0.8 m3 de arena.


def _en_los_tres(partida):
    return [partida(1), partida(2), partida(3)]


def _agregar_sin_motivo(g, partida, clave, cantidad):
    requisicion = requisiciones.crear(g.residente, g.obra)
    return requisiciones.agregar(requisicion, _en_los_tres(partida), g.insumo(clave), D(cantidad))


@pytest.mark.parametrize(
    ("escrito", "partes"),
    [
        ("13", {"1": D("4.4"), "2": D("4.3"), "3": D("4.3")}),
        ("13.0", {"1": D("4.4"), "2": D("4.3"), "3": D("4.3")}),
        ("13.5", {"1": D("4.5"), "2": D("4.5"), "3": D("4.5")}),
    ],
)
def test_repartir_un_total_que_cabe_entre_lotes_de_4_5_no_pasa_a_ninguno_de_lo_suyo(
    g, escrito, partes
):
    """56.70204 ya enviados en cada Cimentación: quedan 4.5. En enteros, 13 daría 5, 4 y 4, y
    pediría motivo por 0.5 bulto; baja a décimos."""
    _enviada(g, *((g.cimentacion(n), "MAT-CEM", "56.70204") for n in (1, 2, 3)))

    renglones = _agregar_sin_motivo(g, g.cimentacion, "MAT-CEM", escrito)

    assert _cantidades(renglones) == partes


def test_repartir_2_m3_de_arena_entre_lotes_de_0_8_baja_a_decimos(g):
    """En enteros, 1, 1 y 0, con motivo por 0.4 m3."""
    renglones = _agregar_sin_motivo(g, g.muros, "MAT-ARE", "2")

    assert _cantidades(renglones) == {"1": D("0.7"), "2": D("0.7"), "3": D("0.6")}


@pytest.mark.parametrize(
    ("escrito", "partes"),
    [
        ("1.3", {"1": D("0.44"), "2": D("0.43"), "3": D("0.43")}),
        ("1", {"1": D("0.4"), "2": D("0.3"), "3": D("0.3")}),
    ],
)
def test_repartir_entre_lotes_de_0_45_baja_hasta_donde_cabe(g, escrito, partes):
    """0.35 m3 ya enviados en cada Muros: quedan 0.45. En décimos, 1.3 daría 0.5, 0.4 y 0.4, con
    motivo por 0.05 m3: baja a centésimos. 1 cabe ya en décimos."""
    _enviada(g, *((g.muros(n), "MAT-ARE", "0.35") for n in (1, 2, 3)))

    renglones = _agregar_sin_motivo(g, g.muros, "MAT-ARE", escrito)

    assert _cantidades(renglones) == partes


def test_repartir_1_m3_de_arena_entre_lotes_de_0_34_baja_dos_decimales(g):
    """0.46 m3 ya enviados en cada Muros: quedan 0.34. En décimos, 1 daría 0.4, 0.3 y 0.3, con
    motivo por 0.06 m3: no se rinde al primer decimal, baja a centésimos."""
    _enviada(g, *((g.muros(n), "MAT-ARE", "0.46") for n in (1, 2, 3)))

    renglones = _agregar_sin_motivo(g, g.muros, "MAT-ARE", "1")

    assert _cantidades(renglones) == {"1": D("0.34"), "2": D("0.33"), "3": D("0.33")}


@pytest.mark.parametrize(
    ("enviado", "escrito", "partes"),
    [
        # Quedan 0.334 en cada una: de enteros a milésimos.
        ("60.86804", "1", {"1": D("0.334"), "2": D("0.333"), "3": D("0.333")}),
        # Quedan 0.3334: de enteros a diezmilésimos, los 4 de la captura.
        ("60.86864", "1", {"1": D("0.3334"), "2": D("0.3333"), "3": D("0.3333")}),
        # Quedan 0.0005: de milésimos a diezmilésimos.
        ("61.20154", "0.001", {"1": D("0.0004"), "2": D("0.0003"), "3": D("0.0003")}),
    ],
)
def test_repartir_un_total_que_cabe_baja_hasta_los_4_decimales_de_la_captura(
    g, enviado, escrito, partes
):
    """Lo que solo cabe a milésimos o a diezmilésimos se reparte ahí, sin pedir motivo."""
    _enviada(g, *((g.cimentacion(n), "MAT-CEM", enviado) for n in (1, 2, 3)))

    renglones = _agregar_sin_motivo(g, g.cimentacion, "MAT-CEM", escrito)

    assert _cantidades(renglones) == partes


def test_repartir_lo_que_ni_a_4_decimales_cabe_pide_motivo_como_hoy(g):
    """61.2016 ya enviados en cada Cimentación: quedan 0.00044, 0.00132 en total. 0.0013 cabe en
    el total, pero a 0.0001 cada lote recibe 0.0004 y el resto pasa a uno de lo suyo."""
    _enviada(g, *((g.cimentacion(n), "MAT-CEM", "61.2016") for n in (1, 2, 3)))
    requisicion = requisiciones.crear(g.residente, g.obra)
    cimentaciones = _en_los_tres(g.cimentacion)

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar(requisicion, cimentaciones, g.insumo("MAT-CEM"), D("0.0013"))
    rebasa = "Rebasa el saldo por requisitar por 0.00006 bulto: escribe el motivo."
    assert str(error.value) == rebasa

    renglones = requisiciones.agregar(
        requisicion, cimentaciones, g.insumo("MAT-CEM"), D("0.0013"), motivo="Merma"
    )
    assert _cantidades(renglones) == {"1": D("0.0005"), "2": D("0.0004"), "3": D("0.0004")}


def test_repartir_lo_que_ni_a_4_decimales_cabe_queda_al_paso_de_lo_tecleado_como_hoy(g):
    """A los Muros les faltan 1.00005, 1.00005 y 0.9999 bulto, 3 en total. 3 cabe en el total,
    pero ni a 0.0001 se reparte sin pasar a un lote de lo suyo: se reparte como antes de bajar
    decimales, en enteros (1, 1 y 1, con 0.0001 de exceso en el Edificio 3), no a diezmilésimos
    (1.0001, 1 y 0.9999, con 0.00005 en el Edificio 1)."""
    _enviada(
        g,
        (g.muros(1), "MAT-CEM", "2.99995"),
        (g.muros(2), "MAT-CEM", "2.99995"),
        (g.muros(3), "MAT-CEM", "3.0001"),
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    muros = _en_los_tres(g.muros)

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar(requisicion, muros, g.insumo("MAT-CEM"), D("3"))
    assert str(error.value) == "Rebasa el saldo por requisitar por 0.0001 bulto: escribe el motivo."

    renglones = requisiciones.agregar(
        requisicion, muros, g.insumo("MAT-CEM"), D("3"), motivo="Merma"
    )
    assert _cantidades(renglones) == {"1": D("1"), "2": D("1"), "3": D("1")}
    requisiciones.enviar(g.residente, requisicion)
    excesos = {r.partida.lote.nombre[-1]: r.exceso for r in requisicion.renglones.all()}
    assert excesos == {"1": None, "2": None, "3": D("0.0001")}


def test_repartir_lo_que_pasa_del_total_sigue_al_paso_de_lo_tecleado(g):
    """A cada Muros le faltan 4: 13 da 5, 4 y 4, con 1 bulto de exceso en el Edificio 1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    muros = _en_los_tres(g.muros)

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar(requisicion, muros, g.insumo("MAT-CEM"), D("13"))
    assert str(error.value) == "Rebasa el saldo por requisitar por 1 bulto: escribe el motivo."

    renglones = requisiciones.agregar(
        requisicion, muros, g.insumo("MAT-CEM"), D("13"), motivo="Merma"
    )
    assert _cantidades(renglones) == {"1": D("5"), "2": D("4"), "3": D("4")}
    requisiciones.enviar(g.residente, requisicion)
    excesos = {r.partida.lote.nombre[-1]: r.exceso for r in requisicion.renglones.all()}
    assert excesos == {"1": D("1"), "2": None, "3": None}


def test_una_partida_retirada_no_admite_requisiciones_nuevas(g):
    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros», y sigue
    requisicion = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya no está en el presupuesto"):
        requisiciones.agregar(requisicion, [muros_del_3], g.insumo("MAT-CEM"), D("1"))
    # Control: el Edificio 3 sigue admitiendo su otra partida.
    requisiciones.agregar(requisicion, [g.cimentacion(3)], g.insumo("MAT-CEM"), D("1"))


def test_un_lote_retirado_no_admite_requisiciones_nuevas(g):
    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())  # se va el Edificio 3 entero
    requisicion = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya no está en el presupuesto"):
        requisiciones.agregar(requisicion, [muros_del_3], g.insumo("MAT-CEM"), D("1"))


def test_un_renglon_en_una_partida_retirada_despues_de_agregarlo_no_se_envia(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.agregar(requisicion, [g.muros(3)], g.insumo("MAT-CEM"), D("1"))
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    with pytest.raises(requisiciones.RequisicionRechazada) as error:
        requisiciones.enviar(g.residente, requisicion)

    assert not isinstance(error.value, requisiciones.FaltaMotivo)
    mensaje = str(error.value)
    assert "«MAT-CEM Cemento gris · Muros · Entrega de Edificio 3» (partida de control" in mensaje
    assert "Edificio 1" not in mensaje
    requisicion.refresh_from_db()
    assert requisicion.es_borrador


def test_un_renglon_en_un_lote_retirado_despues_de_agregarlo_no_se_envia(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.agregar(requisicion, [g.cimentacion(3)], g.insumo("MAT-ARE"), D("0.1"))
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    with pytest.raises(requisiciones.RequisicionRechazada) as error:
        requisiciones.enviar(g.residente, requisicion)

    mensaje = str(error.value)
    assert "«MAT-ARE Arena · Cimentación · Entrega de Edificio 3» (lote retirado)" in mensaje
    assert "Edificio 1" not in mensaje
    requisicion.refresh_from_db()
    assert requisicion.es_borrador


def test_un_renglon_cuyo_lote_se_retiro_se_envia_al_lote_de_hoy_de_su_partida(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (movido,) = requisiciones.agregar(requisicion, [g.muros(3)], g.insumo("MAT-CEM"), D("1"))
    (quieto,) = requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # Muros sigue, en el Edificio 4

    requisiciones.enviar(g.residente, requisicion)

    # Aún no estaba cargado: sigue a su partida, como lo que se agrega hoy.
    assert requisicion.estado == EstadoDeRequisicion.ENVIADA
    movido.refresh_from_db()
    quieto.refresh_from_db()
    assert movido.lote.nombre == "Entrega de Edificio 4"
    assert quieto.lote.nombre == "Entrega de Edificio 1"


def test_un_renglon_movido_se_envia_al_lote_de_hoy_aunque_el_que_dejo_siga_vigente(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (muros,) = requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())  # Muros pasa al Edificio 2
    (cimentacion,) = requisiciones.agregar(
        requisicion, [g.cimentacion(1)], g.insumo("MAT-CEM"), D("1")
    )

    requisiciones.enviar(g.residente, requisicion)

    # El de Muros guardó el Edificio 1, que sigue vigente y es el de hoy de Cimentación.
    assert requisicion.estado == EstadoDeRequisicion.ENVIADA
    muros.refresh_from_db()
    cimentacion.refresh_from_db()
    assert muros.lote.nombre == "Entrega de Edificio 2"
    assert cimentacion.lote.nombre == "Entrega de Edificio 1"


def test_un_renglon_de_una_partida_que_se_fue_con_su_lote_detiene_el_envio_del_que_se_movio(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (muros,) = requisiciones.agregar(requisicion, [g.muros(3)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.agregar(requisicion, [g.cimentacion(3)], g.insumo("MAT-ARE"), D("0.1"))
    # Muros sigue, en el Edificio 4; Cimentación se va con el Edificio 3.
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())

    with pytest.raises(requisiciones.RequisicionRechazada) as error:
        requisiciones.enviar(g.residente, requisicion)

    mensaje = str(error.value)
    assert "«MAT-ARE Arena · Cimentación · Entrega de Edificio 3» (lote retirado)" in mensaje
    assert "Muros" not in mensaje
    requisicion.refresh_from_db()
    muros.refresh_from_db()
    assert requisicion.es_borrador
    assert muros.lote.nombre == "Entrega de Edificio 3"


def test_la_mano_de_obra_y_la_herramienta_en_porcentaje_no_se_requisitan(g):
    requisicion = requisiciones.crear(g.residente, g.obra)

    for clave in ("MO-ALB", "HE-MEN"):
        with pytest.raises(requisiciones.RequisicionRechazada, match="no se requisita"):
            requisiciones.agregar(requisicion, [g.muros(1)], g.insumo(clave), D("1"))


def test_no_se_carga_a_la_partida_de_otra_obra(g):
    otra = arboleda(obra="Real del Valle", sufijo="-rv")
    requisicion = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.RequisicionRechazada, match="Esa partida no es de esta obra"):
        requisiciones.agregar(requisicion, [otra.muros(1)], g.insumo("MAT-CEM"), D("1"))
    with pytest.raises(requisiciones.RequisicionRechazada, match="otra obra"):
        requisiciones.agregar(requisicion, [g.muros(1)], otra.insumo("MAT-CEM"), D("1"))


def test_la_cantidad_debe_ser_mayor_que_cero(g):
    requisicion = requisiciones.crear(g.residente, g.obra)

    with pytest.raises(requisiciones.RequisicionRechazada, match="mayor que cero"):
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("0"))


def test_una_requisicion_enviada_ya_no_cambia(g):
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"))
    (renglon,) = requisicion.renglones.all()

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya se envió"):
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    with pytest.raises(requisiciones.RequisicionRechazada, match="ya se envió"):
        requisiciones.editar_cantidades(
            g.residente, requisicion, g.insumo("MAT-CEM"), {renglon.pk: D("2")}
        )

    renglon.refresh_from_db()
    assert renglon.cantidad == D("1")
    assert requisicion.renglones.count() == 1


def _renglones(requisicion):
    return list(requisicion.renglones.order_by("pk"))


def test_compras_rechaza_un_renglon_con_motivo_y_quien_pidio_recibe_aviso(g):
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"), (g.muros(1), "MAT-ARE", "0.5"))
    cemento, _ = _renglones(requisicion)

    with pytest.raises(requisiciones.RequisicionRechazada, match="motivo"):
        requisiciones.rechazar_renglon(g.compras, cemento, "  ")
    requisiciones.rechazar_renglon(g.compras, cemento, "Hay en almacén")

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.motivo, cemento.resuelto_por) == (
        EstadoDeRenglon.RECHAZADO,
        "Hay en almacén",
        g.compras,
    )
    assert _textos(g.residente) == [
        "Compras rechazó MAT-CEM Cemento gris (Muros · Entrega de Edificio 1) de R-1: "
        "Hay en almacén"
    ]
    requisicion.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.ENVIADA


RECHAZO_DEL_CEMENTO = (
    "Compras rechazó MAT-CEM Cemento gris (Muros · Entrega de Edificio 1) de R-1: Sin existencia"
)


def test_el_aviso_del_rechazo_llega_sin_liga_al_autor_que_ya_no_abre_la_requisicion(g):
    admin = crear_administrador("admin-de-roles")
    autor = con_rol(admin, crear_usuario("autor"), g.obra, "requisiciones.editar")
    requisicion = requisiciones.crear(autor, g.obra)
    (cemento,) = requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.enviar(autor, requisicion)
    ahora_solo_con(autor, g.obra, "pedidos.ver")

    requisiciones.rechazar_renglon(g.compras, cemento, "Sin existencia")

    assert avisos_de(autor) == [(RECHAZO_DEL_CEMENTO, "")]


def test_el_aviso_del_rechazo_llega_con_liga_al_autor_que_abre_la_requisicion(g):
    """Control: el residente de serie edita requisiciones, así que abre la suya."""
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"))
    (cemento,) = _renglones(requisicion)

    requisiciones.rechazar_renglon(g.compras, cemento, "Sin existencia")

    liga = reverse("compras:requisicion", args=[requisicion.pk])
    assert avisos_de(g.residente) == [(RECHAZO_DEL_CEMENTO, liga)]


def test_el_aviso_del_rechazo_conserva_la_liga_aunque_el_rol_cambie_despues(g):
    """La liga se decide al emitir el aviso (#277)."""
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"))
    (cemento,) = _renglones(requisicion)
    requisiciones.rechazar_renglon(g.compras, cemento, "Sin existencia")

    ahora_solo_con(g.residente, g.obra, "pedidos.ver")

    liga = reverse("compras:requisicion", args=[requisicion.pk])
    assert avisos_de(g.residente) == [(RECHAZO_DEL_CEMENTO, liga)]


def test_solo_quien_pidio_cancela_sus_renglones(g):
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"))
    (cemento,) = _renglones(requisicion)

    with pytest.raises(requisiciones.RequisicionRechazada, match="Solo quien pidió"):
        requisiciones.cancelar_renglon(g.compras, cemento, "No")
    requisiciones.cancelar_renglon(g.residente, cemento, "Ya no se necesita")

    cemento.refresh_from_db()
    assert cemento.estado == EstadoDeRenglon.CANCELADO


def test_sin_renglones_por_pedir_ni_pedidos_la_requisicion_queda_cancelada(g):
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"), (g.muros(1), "MAT-ARE", "0.5"))
    cemento, arena = _renglones(requisicion)

    requisiciones.rechazar_renglon(g.compras, cemento, "Hay en almacén")
    requisiciones.cancelar_renglon(g.residente, arena, "Ya no")

    requisicion.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.CANCELADA


def test_cancelar_la_requisicion_cancela_lo_que_falta_por_pedir(g):
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"), (g.muros(1), "MAT-ARE", "0.5"))

    requisiciones.cancelar(g.residente, requisicion, "Cambió el proyecto")

    assert {r.estado for r in _renglones(requisicion)} == {EstadoDeRenglon.CANCELADO}
    assert requisicion.estado == EstadoDeRequisicion.CANCELADA


def _pedir(g, renglon):
    """Pide todo lo que falta del renglón en un pedido."""
    pedidos.crear(
        g.compras,
        g.obra,
        proveedores.obtener_o_dar_de_alta(g.compras, "Cemex"),
        empresas.dar_de_alta(
            crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
        ),
        [pedidos.Renglon(renglon, renglon.por_pedir, D("195"))],
    )


def test_al_pedir_sus_renglones_la_requisicion_pasa_a_parcialmente_pedida_y_atendida(g):
    requisicion = _enviada(g, (g.muros(1), "MAT-CEM", "1"), (g.muros(1), "MAT-ARE", "0.5"))
    cemento, arena = _renglones(requisicion)

    _pedir(g, cemento)
    requisicion.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya está pedido"):
        requisiciones.cancelar_renglon(g.residente, cemento, "Ya no")

    requisiciones.rechazar_renglon(g.compras, arena, "Hay en almacén")
    requisicion.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.ATENDIDA


def test_en_el_borrador_los_renglones_se_quitan_y_el_borrador_se_descarta(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (cemento,) = requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))

    requisiciones.editar_cantidades(
        g.residente, requisicion, g.insumo("MAT-CEM"), {cemento.pk: None}
    )
    assert not requisicion.renglones.exists()

    requisiciones.descartar(g.residente, requisicion)
    assert requisiciones.borrador_de(g.residente, g.obra) is None
    assert requisiciones.crear(g.residente, g.obra).es_borrador


def test_lo_requisitado_conserva_su_lote_y_lo_nuevo_va_al_lote_vigente_de_la_partida(g):
    muros = g.muros(1)
    cemento = g.insumo("MAT-CEM")
    enviada = requisiciones.crear(g.residente, g.obra)
    (antes,) = requisiciones.agregar(enviada, [muros], cemento, D("1"))
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    (en_borrador,) = requisiciones.agregar(borrador, [muros], cemento, D("1"))

    # «Muros» del Edificio 1 pasa al Edificio 2 en una versión nueva.
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())
    requisiciones.enviar(g.residente, borrador)
    nueva = requisiciones.crear(g.residente, g.obra)
    (despues,) = requisiciones.agregar(
        nueva, [PartidaDeControl.objects.get(pk=muros.pk)], cemento, D("1")
    )

    for renglon in (antes, en_borrador, despues):
        renglon.refresh_from_db()
    assert [r.lote.nombre for r in (antes, en_borrador, despues)] == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 2",
    ]


# Varios insumos de golpe: la misma partida de control y lotes, todo o nada.


def _por_insumo(renglones):
    """{clave del insumo: {lote: cantidad}}."""
    por_insumo = {}
    for r in renglones:
        por_insumo.setdefault(r.insumo.clave, {})[r.partida.lote.nombre[-1]] = r.cantidad
    return por_insumo


def test_agregar_varios_insumos_de_golpe_crea_un_renglon_por_insumo_y_lote(g, faltan_3_1_y_4):
    requisicion = requisiciones.crear(g.residente, g.obra)

    renglones = requisiciones.agregar_varios(
        requisicion,
        faltan_3_1_y_4,
        [
            requisiciones.PorAgregar(g.insumo("MAT-CEM"), D("8")),
            requisiciones.PorAgregar(g.insumo("MAT-ARE"), D("2.4")),
        ],
    )

    # El cemento se reparte según lo que le falta a cada lote; la arena, 0.8 m3 en cada uno.
    assert _por_insumo(renglones) == {
        "MAT-CEM": {"1": D("3"), "2": D("1"), "3": D("4")},
        "MAT-ARE": {"1": D("0.8"), "2": D("0.8"), "3": D("0.8")},
    }
    assert requisicion.renglones.count() == 6


def test_si_un_insumo_rebasa_sin_motivo_no_se_agrega_ninguno_y_el_error_dice_cuales(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    clavo = Insumo.objects.create(
        obra=g.obra, clave="MAT-CLA", descripcion="Clavo", unidad="kg", tipo=1, costo=40
    )

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.agregar_varios(
            requisicion,
            [g.muros(1)],
            [
                requisiciones.PorAgregar(cemento, D("4")),  # cabe
                requisiciones.PorAgregar(arena, D("1")),  # rebasa por 0.2 m3
                requisiciones.PorAgregar(clavo, D("3")),  # fuera de la explosión
            ],
        )

    assert not requisicion.renglones.exists()
    assert error.value.por_insumo == {
        arena.pk: "Rebasa el saldo por requisitar por 0.2 m3: escribe el motivo.",
        clavo.pk: "Rebasa el saldo por requisitar por 3 kg: escribe el motivo.",
    }
    assert str(error.value) == (
        "Arena y Clavo rebasan el saldo por requisitar: escribe el motivo de cada uno."
    )


def test_cada_insumo_lleva_su_propio_motivo(g):
    requisicion = requisiciones.crear(g.residente, g.obra)

    renglones = requisiciones.agregar_varios(
        requisicion,
        [g.muros(1)],
        [
            requisiciones.PorAgregar(g.insumo("MAT-CEM"), D("5"), motivo="Se desperdició"),
            requisiciones.PorAgregar(g.insumo("MAT-ARE"), D("1"), motivo="  Llovió  "),
        ],
    )

    assert {r.insumo.clave: r.motivo_de_exceso for r in renglones} == {
        "MAT-CEM": "Se desperdició",
        "MAT-ARE": "Llovió",
    }


def test_las_cantidades_de_un_insumo_solo_las_edita_quien_arma_el_borrador_sin_enviar(g):
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("2"))
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)

    with pytest.raises(requisiciones.RequisicionRechazada, match="Solo quien arma"):
        requisiciones.editar_cantidades(otro, requisicion, cemento, {renglon.pk: D("3")})
    with pytest.raises(requisiciones.RequisicionRechazada, match="negativa"):
        requisiciones.editar_cantidades(g.residente, requisicion, cemento, {renglon.pk: D("-1")})
    renglon.refresh_from_db()
    assert renglon.cantidad == D("2")
    # Control: quien lo arma sí.
    assert requisiciones.editar_cantidades(
        g.residente, requisicion, cemento, {renglon.pk: D("3")}
    ) == requisiciones.Edicion(cambiadas=1, quitados=0)
    requisiciones.enviar(g.residente, requisicion)
    with pytest.raises(requisiciones.RequisicionRechazada, match="ya se envió"):
        requisiciones.editar_cantidades(g.residente, requisicion, cemento, {renglon.pk: D("1")})
    renglon.refresh_from_db()
    assert renglon.cantidad == D("3")
