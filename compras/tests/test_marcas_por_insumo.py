"""Las marcas del insumo en la requisición (#632): «rebasa el saldo» en la lista de insumos y en su
lote, y la línea «Rebasa el saldo por…» del renglón. Sin enviar, salen de lo que rebasa hoy el
saldo por requisitar (`requisiciones.lo_que_rebasa`, #759), no de que el renglón guarde motivo;
enviada, del exceso que registró al enviarse. La explosión de «Muros» pide 4 bulto de cemento gris
(MAT-CEM) y 0.8 m3 de arena (MAT-ARE) por lote."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import por_insumo, propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.tests.utiles import arboleda, lo_que_dice_el_renglon, otro_residente
from presupuesto import vigente
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    url = reverse("compras:requisicion", args=[requisicion.pk])
    respuesta = client.get(url, en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _con_marca(html: str, donde: str, fila: str, marca: str) -> dict[str, bool]:
    """{nombre de cada `fila` de `donde`: si lleva `marca`}."""
    return {
        texto(elemento(una, "[data-nombre]")): marca in una
        for una in elementos(elemento(html, donde), fila)
    }


def _insumos(html: str, marca: str) -> dict[str, bool]:
    return _con_marca(html, "[data-insumos]", "[data-insumo]", marca)


def _lotes(html: str, marca: str) -> dict[str, bool]:
    return _con_marca(html, "[data-lotes]", "[data-lote]", marca)


def test_el_insumo_que_rebasa_el_saldo_lo_dice_en_la_lista_y_en_su_lote(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("5"), motivo="Merma")
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.1"))
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk)

    assert _insumos(html, "data-rebasa") == {"Arena": False, "Cemento gris": True}
    assert texto(elemento(elemento(html, f'[data-insumo="{cemento.pk}"]'), "[data-rebasa]")) == (
        "rebasa el saldo"
    )
    assert _lotes(html, "data-rebasa") == {
        "Todos los lotes 2": False,
        "Entrega de Edificio 1": True,
        "Entrega de Edificio 2": False,
    }
    en_el_1 = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)
    (renglon,) = borrador.renglones.filter(insumo=cemento, partida=g.muros(1))
    assert "Rebasa el saldo por 1 bulto. Motivo: Merma" in lo_que_dice_el_renglon(en_el_1, renglon)


def test_en_la_enviada_la_marca_sale_del_exceso_registrado(g):
    """La lectura por insumo (`por_insumo`, la usará la enviada: #623) marca lo que su renglón
    dice «Rebasa el saldo por…» (`_avisos_del_renglon.html`): el exceso que quedó al enviarse,
    aunque su motivo viniera vacío."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("5"), motivo="Merma")
    requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.1"))
    requisiciones.enviar(g.residente, requisicion)
    requisicion.renglones.filter(insumo=cemento).update(motivo_de_exceso="")
    renglones = requisicion.renglones.select_related(
        "insumo", *vigente.para_nombrar(partida="partida", lote="lote")
    )

    marcas = {d.insumo.clave: d.marcas.rebasa for d in por_insumo.por_insumo(renglones)}

    assert marcas == {"MAT-ARE": False, "MAT-CEM": True}
    assert requisicion.renglones.get(insumo=cemento).exceso == D("1")


def test_la_enviada_con_motivo_y_sin_exceso_registrado_lo_dice_como_hoy(client, g):
    """Una enviada de antes de que el envío registrara el exceso guarda el motivo sin exceso: sigue
    marcada y diciendo «Rebasa el saldo. Motivo: Merma», como hoy («la enviada, como hoy», #759).
    Control: el lote y el renglón sin motivo de la misma enviada, sin marca."""
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (en_el_1,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("4"))
    (en_el_2,) = requisiciones.agregar(requisicion, [g.muros(2)], cemento, D("3"))
    requisiciones.enviar(g.residente, requisicion)
    requisicion.renglones.filter(pk=en_el_1.pk).update(motivo_de_exceso="Merma", exceso=None)
    client.force_login(g.residente)

    html = _pantalla(client, requisicion, insumo=cemento.pk, lote=g.muros(1).lote_id)

    assert _insumos(html, "data-rebasa") == {"Cemento gris": True}
    assert _lotes(html, "data-rebasa") == {
        "Todos los lotes 2": False,
        "Entrega de Edificio 1": True,
        "Entrega de Edificio 2": False,
    }
    assert "Rebasa el saldo. Motivo: Merma" in lo_que_dice_el_renglon(html, en_el_1)
    en_el_2_html = _pantalla(client, requisicion, insumo=cemento.pk, lote=g.muros(2).lote_id)
    assert "Muros" in lo_que_dice_el_renglon(en_el_2_html, en_el_2)  # control: es el renglón
    assert "Rebasa el saldo" not in lo_que_dice_el_renglon(en_el_2_html, en_el_2)


def test_sin_enviar_la_marca_no_contesta_sin_que_se_lea_lo_que_rebasa(g):
    """Sin enviar, la marca sale de lo que rebasa hoy, que deja en cada renglón quien lo lee con
    `requisiciones.lo_que_rebasa` (la pantalla): sin esa lectura no contesta «no rebasa» callada,
    falla. Control: con ella, marca lo que rebasa."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("5"), motivo="Merma")
    renglones = list(
        borrador.renglones.select_related(
            "insumo", *vigente.para_nombrar(partida="partida", lote="lote")
        )
    )

    with pytest.raises(RuntimeError, match="lo_que_rebasa"):
        por_insumo.por_insumo(renglones)

    rebases = requisiciones.lo_que_rebasa(borrador, renglones)
    for renglon in renglones:
        renglon.rebase_de_hoy = rebases[renglon.pk]
    assert [d.marcas.rebasa for d in por_insumo.por_insumo(renglones)] == [True]


def test_lo_agregado_por_partida_con_motivo_solo_marca_el_lote_que_hoy_rebasa(client, g):
    """13 bulto en Muros de los tres edificios, con «Merma»: quedan 5, 4 y 4, y el motivo se guarda
    en los tres (`_Suma.guardar`), pero solo el Edificio 1 rebasa."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        borrador, [g.muros(1), g.muros(2), g.muros(3)], cemento, D("13"), motivo="Merma"
    )
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk)

    assert _insumos(html, "data-rebasa") == {"Cemento gris": True}
    assert _lotes(html, "data-rebasa") == {
        "Todos los lotes 3": False,
        "Entrega de Edificio 1": True,
        "Entrega de Edificio 2": False,
        "Entrega de Edificio 3": False,
    }
    muros = {r.partida_id: r for r in borrador.renglones.all()}
    en_el_1 = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)
    assert "Rebasa el saldo por 1 bulto. Motivo: Merma" in lo_que_dice_el_renglon(
        en_el_1, muros[g.muros(1).pk]
    )
    en_el_2 = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(2).lote_id)
    del_2 = lo_que_dice_el_renglon(en_el_2, muros[g.muros(2).pk])
    assert "Muros" in del_2  # control: es el renglón
    assert "Rebasa el saldo" not in del_2
    # Nada guardado cambia: los tres conservan su cantidad y «Merma».
    assert sorted(
        (r.partida_id, r.cantidad, r.motivo_de_exceso) for r in borrador.renglones.all()
    ) == sorted(
        [
            (g.muros(1).pk, D("5"), "Merma"),
            (g.muros(2).pk, D("4"), "Merma"),
            (g.muros(3).pk, D("4"), "Merma"),
        ]
    )


def test_el_motivo_guardado_sin_rebasar_hoy_no_marca(client, g):
    """4 de 4 con «Merma» guardado, como cuando el campo del motivo se esconde sin vaciarse: no
    rebasa. Control: la arena del mismo borrador, 0.9 de 0.8 con «Merma», sí."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    (del_cemento,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("4"), motivo="Merma")
    (de_la_arena,) = requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.9"), motivo="Merma")
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk)

    assert _insumos(html, "data-rebasa") == {"Arena": True, "Cemento gris": False}
    assert _lotes(html, "data-rebasa") == {
        "Todos los lotes 1": False,
        "Entrega de Edificio 1": False,
    }
    en_el_1 = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)
    assert "Muros" in lo_que_dice_el_renglon(en_el_1, del_cemento)  # control: es el renglón
    assert "Rebasa el saldo" not in lo_que_dice_el_renglon(en_el_1, del_cemento)
    la_arena = _pantalla(client, borrador, insumo=arena.pk, lote=g.muros(1).lote_id)
    assert _lotes(la_arena, "data-rebasa")["Entrega de Edificio 1"] is True
    assert "Rebasa el saldo por 0.1 m3. Motivo: Merma" in lo_que_dice_el_renglon(
        la_arena, de_la_arena
    )
    # El motivo se queda guardado.
    del_cemento.refresh_from_db()
    assert del_cemento.motivo_de_exceso == "Merma"


def _con_lo_que_envia_otro(g, *, motivo: str = ""):
    """El borrador del residente lleva 3 bulto de cemento en Muros del Edificio 2 (con `motivo`) y
    1 en Muros del Edificio 1; otro residente tiene sin enviar R-1, con 3 bulto en Muros del
    Edificio 2. Devuelve el borrador, sus dos renglones y R-1 con su autor."""
    cemento = g.insumo("MAT-CEM")
    otro = otro_residente(g)
    suya = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(suya, [g.muros(2)], cemento, D("3"))
    borrador = requisiciones.crear(g.residente, g.obra)
    (en_el_2,) = requisiciones.agregar(borrador, [g.muros(2)], cemento, D("3"), motivo=motivo)
    (en_el_1,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    return borrador, en_el_2, en_el_1, suya, otro


def test_lo_que_empezo_a_rebasar_porque_otro_envio_pide_el_motivo_al_enviar(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador, en_el_2, en_el_1, suya, otro = _con_lo_que_envia_otro(g)
    requisiciones.enviar(otro, suya)  # al Edificio 2 le queda 1 bulto
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(2).lote_id)

    assert _insumos(html, "data-rebasa") == {"Cemento gris": True}
    assert _lotes(html, "data-rebasa") == {
        "Todos los lotes 2": False,
        "Entrega de Edificio 1": False,
        "Entrega de Edificio 2": True,
    }
    assert "Rebasa el saldo por 2 bulto: al enviar te pide el motivo" in lo_que_dice_el_renglon(
        html, en_el_2
    )

    antes_de_enviar = client.post(reverse("compras:enviar", args=[borrador.pk]))

    assert antes_de_enviar.status_code == 200
    motivos = elemento(antes_de_enviar.text, "[data-renglones]")
    assert f'name="motivo-{en_el_2.pk}"' in motivos
    assert f'name="motivo-{en_el_1.pk}"' not in antes_de_enviar.text


def test_lo_que_empezo_a_rebasar_con_su_motivo_guardado_se_envia_con_el(client, g):
    """El motivo que se guardó sin rebasar vale al enviar, si para entonces rebasa (#56)."""
    cemento = g.insumo("MAT-CEM")
    borrador, en_el_2, _, suya, otro = _con_lo_que_envia_otro(g, motivo="Urge")
    client.force_login(g.residente)
    en_el_2_antes = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(2).lote_id)
    assert _lotes(en_el_2_antes, "data-rebasa")["Entrega de Edificio 2"] is False  # control
    assert "Rebasa el saldo" not in lo_que_dice_el_renglon(en_el_2_antes, en_el_2)

    requisiciones.enviar(otro, suya)

    html = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(2).lote_id)
    assert _insumos(html, "data-rebasa") == {"Cemento gris": True}
    assert _lotes(html, "data-rebasa")["Entrega de Edificio 2"] is True
    assert "Rebasa el saldo por 2 bulto. Motivo: Urge" in lo_que_dice_el_renglon(html, en_el_2)

    enviada = client.post(reverse("compras:enviar", args=[borrador.pk]))

    assert enviada.status_code == 302
    en_el_2.refresh_from_db()
    assert (en_el_2.exceso, en_el_2.motivo_de_exceso) == (D("2"), "Urge")


def _propuesta(g, time_machine, *, con_r1: bool):
    """La propuesta de la semana del 26/10/2026: 4 bulto de cemento y 0.8 m3 de arena en Muros del
    Edificio 1, y, `con_r1`, R-1 enviada antes con 3 bulto de cemento ahí: la propuesta no resta
    lo requisitado (ADR 0013). Devuelve la propuesta y su renglón del cemento."""
    # Hoy es el martes 20/10/2026, como en las pruebas del programa: la del 26/10 es la siguiente.
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    cemento, arena, muros = g.insumo("MAT-CEM"), g.insumo("MAT-ARE"), g.muros(1)
    if con_r1:
        r1 = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(r1, [muros], cemento, D("3"))
        requisiciones.enviar(g.residente, r1)
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(cemento, muros, D("4")), Propuesto(arena, muros, D("0.8"))],
        necesidades={},
    )
    return propuesta, propuesta.renglones.get(insumo=cemento)


def test_lo_propuesto_que_rebasa_se_marca_antes_de_enviar_con_el_motivo_de_la_app(
    client, g, time_machine
):
    propuesta, propuesto = _propuesta(g, time_machine, con_r1=True)
    client.force_login(g.residente)

    html = _pantalla(client, propuesta, insumo=propuesto.insumo_id, lote=g.muros(1).lote_id)

    assert _insumos(html, "data-rebasa") == {"Arena": False, "Cemento gris": True}
    assert _lotes(html, "data-rebasa")["Entrega de Edificio 1"] is True
    renglon = lo_que_dice_el_renglon(html, propuesto)
    assert "Propuesto: 4 bulto" in renglon
    assert "Rebasa el saldo por 3 bulto. Motivo: programa de la semana del 26/10/2026" in renglon

    enviada = client.post(reverse("compras:enviar", args=[propuesta.pk]))  # sin pedir motivo

    assert enviada.status_code == 302
    propuesto.refresh_from_db()
    assert (propuesto.exceso, propuesto.motivo_de_exceso) == (
        D("3"),
        "programa de la semana del 26/10/2026",
    )


def test_lo_propuesto_que_no_rebasa_solo_dice_lo_propuesto(client, g, time_machine):
    propuesta, propuesto = _propuesta(g, time_machine, con_r1=False)
    client.force_login(g.residente)

    html = _pantalla(client, propuesta, insumo=propuesto.insumo_id, lote=g.muros(1).lote_id)

    assert _insumos(html, "data-rebasa") == {"Arena": False, "Cemento gris": False}
    assert _lotes(html, "data-rebasa")["Entrega de Edificio 1"] is False
    assert "Propuesto: 4 bulto" in lo_que_dice_el_renglon(html, propuesto)
    assert "Rebasa el saldo" not in lo_que_dice_el_renglon(html, propuesto)


def test_la_enviada_dice_lo_que_registro_aunque_despues_se_envie_mas(client, g):
    cemento = g.insumo("MAT-CEM")
    r1 = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(r1, [g.muros(1)], cemento, D("5"), motivo="Merma")
    requisiciones.enviar(g.residente, r1)
    client.force_login(g.residente)
    en_el_1 = {"insumo": cemento.pk, "lote": g.muros(1).lote_id}

    assert "Rebasa el saldo por 1 bulto. Motivo: Merma" in lo_que_dice_el_renglon(
        _pantalla(client, r1, **en_el_1), renglon
    )

    r2 = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(r2, [g.muros(1)], cemento, D("2"), motivo="Urge")
    requisiciones.enviar(g.residente, r2)

    assert "Rebasa el saldo por 1 bulto. Motivo: Merma" in lo_que_dice_el_renglon(
        _pantalla(client, r1, **en_el_1), renglon
    )
    assert (
        "Rebasa el saldo por 2 bulto. Motivo: Urge"
        in lo_que_dice_el_renglon(  # control: R-2 sí rebasa
            _pantalla(client, r2, **en_el_1), r2.renglones.get()
        )
    )


def test_un_exceso_menor_a_0_0001_se_lee_con_todos_sus_decimales(client, g):
    """3,060.104 kilo (1 kilo = 0.02 bulto) son 61.20208 bulto, y la Cimentación pide 61.20204:
    rebasa por 0.00004, que con `cifra` diría «0». Sin enviar y enviada, la misma línea."""
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    borrador = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        borrador, [g.cimentacion(3)], cemento, D("3060.104"), unidad=kilo, motivo="Merma"
    )
    client.force_login(g.residente)
    en_el_3 = {"insumo": cemento.pk, "lote": g.cimentacion(3).lote_id}
    linea = "Rebasa el saldo por 0.00004 bulto. Motivo: Merma"

    assert linea in lo_que_dice_el_renglon(_pantalla(client, borrador, **en_el_3), renglon)

    requisiciones.enviar(g.residente, borrador)

    assert linea in lo_que_dice_el_renglon(_pantalla(client, borrador, **en_el_3), renglon)
    renglon.refresh_from_db()
    assert renglon.exceso == D("0.00004")


@pytest.mark.parametrize(
    ("cantidad", "motivo", "rebasa"), [("4", "", False), ("4.0001", "Merma", True)]
)
def test_lo_que_pide_la_explosion_exacto_no_rebasa(client, g, cantidad, motivo, rebasa):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D(cantidad), motivo=motivo)
    client.force_login(g.residente)

    html = _pantalla(client, borrador)

    assert _insumos(html, "data-rebasa") == {"Cemento gris": rebasa}
    assert _lotes(html, "data-rebasa")["Entrega de Edificio 1"] is rebasa
