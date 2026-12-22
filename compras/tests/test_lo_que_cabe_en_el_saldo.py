"""Lo que cabía en el saldo por requisitar sigue cabiendo al pasar a otra unidad: «Editar
cantidades» y la requisición propuesta convierten con la misma función que sumar a un renglón
(`requisiciones.a_la_unidad_del_renglon`). Sumar está en `test_agregar_suma_al_renglon.py`; lo que
hace el navegador, en `test_unidad_al_editar_en_navegador.py`.

En la obra sintética «Muros» pide por lote 4 bulto de cemento gris (MAT-CEM). 1 caja = 7 bulto: 3
bulto son 0.428571… caja, y 0.4286 caja son 3.0002 bulto."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import TipoDeDocumento
from compras import propuestas, requisiciones, saldo
from compras.models import RenglonDeRequisicion
from compras.propuestas import Propuesto
from compras.tests.utiles import (
    arboleda,
    editar_el_insumo,
    envio_de_la_edicion,
    otro_residente,
)
from cuentas.models import Usuario
from obras import avisos
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

DE_LA_APP = "programa de la semana del 26/10/2026"


@pytest.fixture
def g(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def caja(g, cemento):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


def _dejar_saldo(g, insumo, **por_partida) -> None:
    """Otro residente requisita lo que haga falta para que a cada partida (`muros_1="3"`) le quede
    ese saldo por requisitar de `insumo`."""
    otro = Usuario.objects.filter(username="otro-residente").first() or otro_residente(g)
    suya = requisiciones.crear(otro, g.obra)
    for nombre, queda in por_partida.items():
        cual, edificio = nombre.split("_")
        partida = getattr(g, cual)(int(edificio))
        sobra = saldo.de(partida, insumo).por_requisitar - D(queda)
        requisiciones.agregar(suya, [partida], insumo, sobra)
    requisiciones.enviar(otro, suya)


def _proponer(g, insumo, *renglones, unidad=None):
    """La propuesta con (partida, cantidad) de `insumo`, cuya última requisición fue en `unidad`."""
    if unidad is not None:
        unidades.anotar(insumo, TipoDeDocumento.REQUISICION, unidad)
    return propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(insumo, partida, D(cantidad)) for partida, cantidad in renglones],
        necesidades={},
    )


def _escritos(requisicion) -> list[tuple]:
    return [(r.cantidad, r.unidad) for r in requisicion.renglones.order_by("pk")]


def _enviados(g, requisicion) -> list[tuple]:
    """(exceso, motivo) de cada renglón, tras enviarla el residente."""
    requisiciones.enviar(g.residente, requisicion)
    return [(r.exceso, r.motivo_de_exceso) for r in requisicion.renglones.order_by("pk")]


def _avisos_de_rebase(usuario) -> list[str]:
    textos = [recibido.aviso.texto for recibido in avisos.bandeja(usuario)]
    return [t for t in textos if "rebasa" in t]


# ───── «Editar cantidades» ─────


@pytest.fixture
def con_todo_el_saldo(g, cemento, caja):
    """El borrador con 3 bulto en «Muros» de los Edificios 1 y 2: todo el saldo de cada uno."""
    _dejar_saldo(g, cemento, muros_1="3", muros_2="3")
    borrador = requisiciones.crear(g.residente, g.obra)
    for edificio in (1, 2):
        requisiciones.agregar(borrador, [g.muros(edificio)], cemento, D("3"))
    return borrador


def test_editar_convierte_lo_que_nadie_escribio_sin_rebasar(g, cemento, caja, con_todo_el_saldo):
    """Con un lote elegido, el renglón del otro lote lo convierte el servidor."""
    del_1 = con_todo_el_saldo.renglones.get(partida=g.muros(1))

    requisiciones.editar_cantidades(
        g.residente, con_todo_el_saldo, cemento, {del_1.pk: D("0.4")}, unidad=caja
    )

    assert _escritos(con_todo_el_saldo) == [(D("0.4"), "caja"), (D("0.4285"), "caja")]
    assert _enviados(g, con_todo_el_saldo) == [(None, ""), (None, "")]


def test_escribir_a_mano_lo_que_rebasa_sigue_pidiendo_motivo(g, cemento, caja, con_todo_el_saldo):
    del_1 = con_todo_el_saldo.renglones.get(partida=g.muros(1))

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.editar_cantidades(
            g.residente, con_todo_el_saldo, cemento, {del_1.pk: D("0.4286")}, unidad=caja
        )

    assert str(error.value) == (
        "Rebasa el saldo por requisitar por 0.0000285714 caja: escribe el motivo."
    )
    assert _escritos(con_todo_el_saldo) == [(D("3"), "bulto"), (D("3"), "bulto")]


def test_editar_convierte_como_siempre_lo_que_ya_rebasaba_y_lo_que_cabe_con_holgura(
    g, cemento, caja
):
    _dejar_saldo(g, cemento, muros_1="2.9999", muros_2="3.5")
    borrador = requisiciones.crear(g.residente, g.obra)
    for edificio in (1, 2, 3):
        requisiciones.agregar(borrador, [g.muros(edificio)], cemento, D("3"), motivo="Merma")
    del_3 = borrador.renglones.get(partida=g.muros(3))

    requisiciones.editar_cantidades(
        g.residente, borrador, cemento, {del_3.pk: D("0.1")}, unidad=caja
    )

    assert _escritos(borrador) == [(D("0.4286"), "caja"), (D("0.4286"), "caja"), (D("0.1"), "caja")]
    assert _enviados(g, borrador) == [(D("0.0003"), "Merma"), (None, ""), (None, "")]


def test_lo_que_se_quita_deja_su_saldo_al_repetido_que_se_convierte(g, cemento, caja):
    """Dos renglones de cemento en «Muros» del Edificio 1, los de antes del ADR 0026: 1 y 3 bulto
    con 3 de saldo. Sin el de 1, el de 3 ya cabe y se convierte sin rebasar."""
    _dejar_saldo(g, cemento, muros_1="3")
    borrador = requisiciones.crear(g.residente, g.obra)
    (de_1,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    RenglonDeRequisicion.objects.create(
        requisicion=borrador,
        insumo=cemento,
        partida=g.muros(1),
        lote=g.muros(1).lote,
        unidad="bulto",
        factor=D("1"),
        cantidad=D("3"),
    )

    requisiciones.editar_cantidades(g.residente, borrador, cemento, {de_1.pk: None}, unidad=caja)

    assert _escritos(borrador) == [(D("0.4285"), "caja")]
    assert _enviados(g, borrador) == [(None, "")]


def test_la_pantalla_de_editar_trae_lo_que_cada_renglon_puede_tomar(client, g, cemento):
    """Lo suyo más lo que le falta al lote: con 1 de 3, 3; el que ya rebasa (4 de 3.5), 3.5."""
    _dejar_saldo(g, cemento, muros_1="3", muros_2="3.5")
    borrador = requisiciones.crear(g.residente, g.obra)
    (del_1,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    (del_2,) = requisiciones.agregar(borrador, [g.muros(2)], cemento, D("4"), motivo="Merma")
    client.force_login(g.residente)

    _, edicion = editar_el_insumo(client, borrador, cemento)

    assert 'data-cabe-en-opus="3"' in elemento(edicion, f"#renglon-{del_1.pk}")
    assert 'data-cabe-en-opus="3.5"' in elemento(edicion, f"#renglon-{del_2.pk}")


# ───── La requisición propuesta ─────


def test_la_propuesta_no_rebasa_el_saldo_por_redondeo(g, cemento, caja):
    _dejar_saldo(g, cemento, muros_1="3", cimentacion_1="10")

    propuesta = _proponer(g, cemento, (g.muros(1), "3"), (g.cimentacion(1), "3"), unidad=caja)

    assert _escritos(propuesta) == [(D("0.4285"), "caja"), (D("0.4286"), "caja")]
    assert _enviados(g, propuesta) == [(None, ""), (None, "")]
    assert _avisos_de_rebase(g.direccion) == []


def test_sin_unidad_de_compra_la_propuesta_tampoco_rebasa_por_redondeo(g, cemento):
    _dejar_saldo(g, cemento, cimentacion_1="2.33335", cimentacion_2="10")

    propuesta = _proponer(g, cemento, (g.cimentacion(1), "2.33335"), (g.cimentacion(2), "2.33335"))

    assert _escritos(propuesta) == [(D("2.3333"), "bulto"), (D("2.3334"), "bulto")]
    assert _enviados(g, propuesta) == [(None, ""), (None, "")]


def test_lo_propuesto_que_no_cabe_rebasa_con_el_motivo_del_programa(g, cemento, caja):
    _dejar_saldo(g, cemento, muros_1="3")

    propuesta = _proponer(g, cemento, (g.muros(1), "4"), unidad=caja)

    assert _escritos(propuesta) == [(D("0.5714"), "caja")]  # 3.9998 bulto
    assert _enviados(g, propuesta) == [(D("0.9998"), DE_LA_APP)]
    assert _avisos_de_rebase(g.direccion) == [
        "R-2 de residente rebasa el saldo por requisitar en 1 renglón."
    ]


def test_si_hacia_abajo_queda_en_cero_se_propone_en_la_de_opus(g, cemento, caja):
    _dejar_saldo(g, cemento, muros_1="0.0005", muros_2="3")

    propuesta = _proponer(g, cemento, (g.muros(1), "0.0005"), (g.muros(2), "0.0005"), unidad=caja)

    # Control: con saldo de sobra, 0.0005 bulto son 0.0001 caja, como siempre.
    assert _escritos(propuesta) == [(D("0.0005"), "bulto"), (D("0.0001"), "caja")]
    assert _enviados(g, propuesta) == [(None, ""), (None, "")]


def test_si_tampoco_cabe_en_la_de_opus_se_propone_la_cantidad_exacta(client, g, cemento, caja):
    """0.00007 bulto con ese mismo saldo: a los cuatro decimales de la captura es 0.0001, que
    rebasa, o 0. «Editar cantidades» la acepta de vuelta al cambiar otro renglón; una nueva, con
    hasta cuatro decimales."""
    _dejar_saldo(g, cemento, muros_1="0.00007", muros_2="3")
    propuesta = _proponer(g, cemento, (g.muros(1), "0.00007"), (g.muros(2), "2"), unidad=caja)
    assert _escritos(propuesta) == [(D("0.00007"), "bulto"), (D("0.2857"), "caja")]
    del_2 = propuesta.renglones.get(partida=g.muros(2))
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, propuesta, cemento)

    def guarda(**cambios):
        # Llegan todos los campos, también el que no se tocó.
        return client.post(url, envio_de_la_edicion(edicion, **cambios))

    del_1 = propuesta.renglones.get(partida=g.muros(1))
    rechazada = guarda(**{f"cantidad-{del_1.pk}": "0.00006", f"cantidad-{del_2.pk}": "0.1"})
    assert "Lleva más de 4 decimales." in rechazada.text
    assert guarda(**{f"cantidad-{del_2.pk}": "0.1"}).status_code == 302
    assert _escritos(propuesta) == [(D("0.00007"), "bulto"), (D("0.1"), "caja")]
    assert _enviados(g, propuesta) == [(None, ""), (None, "")]


def _lo_propuesto(client, renglon) -> str:
    """«Propuesto: …», como lo dice el renglón en su lote."""
    url = reverse("compras:requisicion", args=[renglon.requisicion_id])
    html = client.get(url, {"insumo": renglon.insumo_id, "lote": renglon.lote_id}).text
    return texto(elemento(elemento(html, f"#renglon-{renglon.pk}"), "[data-propuesto]"))


def test_lo_propuesto_y_el_motivo_de_la_app_usan_la_cifra_que_se_escribio(client, g, cemento, caja):
    _dejar_saldo(g, cemento, muros_1="3")
    propuesta = _proponer(g, cemento, (g.muros(1), "3"), unidad=caja)
    renglon = propuesta.renglones.get()
    client.force_login(g.residente)
    assert _lo_propuesto(client, renglon) == "Propuesto: 0.4285 caja"

    with pytest.raises(requisiciones.FaltaMotivo):
        requisiciones.editar_cantidades(g.residente, propuesta, cemento, {renglon.pk: D("0.4286")})

    # Control: lo que se escribió conserva el de la app si otro se lleva el saldo.
    _dejar_saldo(g, cemento, muros_1="2")
    assert _enviados(g, propuesta) == [(D("0.9995"), DE_LA_APP)]


def test_pasar_lo_propuesto_a_otra_unidad_tambien_lo_escribe_sin_rebasar(client, g, cemento, caja):
    _dejar_saldo(g, cemento, muros_1="3")
    propuesta = _proponer(g, cemento, (g.muros(1), "3"))
    renglon = propuesta.renglones.get()

    with pytest.raises(requisiciones.FaltaMotivo):
        requisiciones.editar_cantidades(
            g.residente, propuesta, cemento, {renglon.pk: D("0.4286")}, unidad=caja
        )
    requisiciones.editar_cantidades(
        g.residente, propuesta, cemento, {renglon.pk: D("0.4285")}, unidad=caja
    )

    client.force_login(g.residente)
    assert _lo_propuesto(client, renglon) == "Propuesto: 0.4285 caja"


@pytest.mark.parametrize("al_generar", ["bulto", "caja"])
def test_al_volver_a_su_unidad_lo_propuesto_es_lo_que_propuso_el_programa(
    client, g, cemento, caja, al_generar
):
    """3 bulto propuestos, escritos 0.4285 caja (al generarla o al cambiar de unidad) para no
    rebasar: de regreso en bulto son 3, no los 2.9995 de esas cajas, y pedirlos no los sube."""
    _dejar_saldo(g, cemento, muros_1="3")
    en_caja = al_generar == "caja"
    propuesta = _proponer(g, cemento, (g.muros(1), "3"), unidad=caja if en_caja else None)
    renglon = propuesta.renglones.get()

    def pasa(cantidad, unidad):
        requisiciones.editar_cantidades(
            g.residente, propuesta, cemento, {renglon.pk: D(cantidad)}, unidad=unidad
        )

    client.force_login(g.residente)
    if not en_caja:
        pasa("0.4285", caja)
    assert _lo_propuesto(client, renglon) == "Propuesto: 0.4285 caja"
    pasa("3", None)

    assert _lo_propuesto(client, renglon) == "Propuesto: 3 bulto"
    _dejar_saldo(g, cemento, muros_1="2")
    assert _enviados(g, propuesta) == [(D("1"), DE_LA_APP)]


def test_en_una_propuesta_de_antes_cambiar_de_unidad_no_toca_lo_propuesto(client, g, cemento, caja):
    """La generada antes de guardar aparte lo que propuso el programa lo tiene en el renglón."""
    _dejar_saldo(g, cemento, muros_1="3")
    propuesta = _proponer(g, cemento, (g.muros(1), "3"))
    del propuesta.programa["propuesto"]
    propuesta.save()
    renglon = propuesta.renglones.get()

    for cantidad, unidad in (("0.4285", caja), ("3", None)):
        requisiciones.editar_cantidades(
            g.residente, propuesta, cemento, {renglon.pk: D(cantidad)}, unidad=unidad
        )

    client.force_login(g.residente)
    assert _lo_propuesto(client, renglon) == "Propuesto: 3 bulto"


def test_una_propuesta_ya_generada_se_envia_sin_pedir_un_motivo_nuevo(client, g, cemento, caja):
    """La de antes: 0.4286 caja, al medio hacia arriba, con los 3 bulto propuestos guardados."""
    _dejar_saldo(g, cemento, muros_1="3")
    propuesta = _proponer(g, cemento, (g.muros(1), "3"), unidad=caja)
    renglon = propuesta.renglones.get()
    renglon.cantidad, renglon.cantidad_propuesta = D("0.4286"), D("3")
    renglon.save()
    client.force_login(g.residente)
    assert _lo_propuesto(client, renglon) == "Propuesto: 0.4286 caja"

    assert _enviados(g, propuesta) == [(D("0.0002"), DE_LA_APP)]
    assert _escritos(propuesta) == [(D("0.4286"), "caja")]
