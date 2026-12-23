"""El traspaso que llega incompleto: si de algún renglón llega menos de lo enviado, quien recibe
escribe por qué, y se avisa a quienes autorizan ajustes en la obra que lo envió, que es la que
perdió el material. No se vuelve ajuste ni pide autorización: el faltante queda a la vista de las
dos obras, como siempre. Si llega todo, la nota sigue siendo opcional y no se avisa a nadie."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, traspasos, unidades
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.models import Aviso
from obras.tests.utiles import asignar, avisos_de, con_rol, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

POR_QUE = "Escribe por qué llegó menos de lo enviado."


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def alameda():
    return crear_obra("Alameda")


@pytest.fixture
def almacenista(arboleda, alameda):
    """Envía desde Arboleda y recibe en Alameda."""
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    asignar(usuario, "almacenista", alameda)
    return usuario


@pytest.fixture
def direccion(arboleda):
    """Dirección de Arboleda: autoriza ajustes en la obra que envía."""
    usuario = crear_usuario("direccion-arboleda")
    asignar(usuario, "direccion", arboleda)
    return usuario


def _con_existencia(insumo, quien, cantidad, costo="100"):
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D(costo), origen=insumo.obra, quien=quien
    )
    return insumo


def _enviado(quien, origen, destino, *por_enviar):
    """El traspaso de `origen` a `destino` con `(insumo, cantidad[, unidad])` por renglón, y sus
    renglones por insumo."""
    traspaso = traspasos.enviar(
        quien, origen, destino, [traspasos.PorEnviar(i, D(c), *u) for i, c, *u in por_enviar]
    )
    return traspaso, {r.insumo: r for r in traspasos.renglones(traspaso)}


def _bultos(arboleda, almacenista, alameda, enviados="10"):
    """Arboleda envía 10 bultos de cemento a Alameda."""
    cemento = _con_existencia(_insumo(arboleda, unidad="bulto"), almacenista, "20")
    traspaso, renglones = _enviado(almacenista, arboleda, alameda, (cemento, enviados))
    return traspaso, renglones[cemento]


def _liga(traspaso, obra) -> str:
    return f"{reverse('almacen:traspaso', args=[traspaso.pk])}?obra={obra.pk}"


@pytest.mark.parametrize("nota", ["", "   "], ids=["sin-nota", "tres-espacios"])
def test_sin_motivo_no_se_recibe_lo_que_llego_incompleto(
    arboleda, alameda, almacenista, direccion, nota
):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    with pytest.raises(traspasos.TraspasoRechazado, match=POR_QUE):
        traspasos.recibir(almacenista, traspaso, {renglon: D("8")}, nota=nota)

    traspaso.refresh_from_db()
    assert traspaso.en_transito
    assert libro.existencias(alameda) == {}
    assert not Aviso.objects.exists()


def test_con_motivo_entra_lo_que_llego_y_avisa_a_direccion_de_la_que_envio(
    arboleda, alameda, almacenista, direccion
):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    traspasos.recibir(almacenista, traspaso, {renglon: D("8")}, nota="Se cayeron 2 en el camino")

    (renglon,) = traspasos.renglones(traspaso)
    assert libro.existencia(renglon.insumo_destino) == D("8")
    assert renglon.faltante == D("2")
    assert avisos_de(direccion) == [
        (
            f"almacenista recibió el {traspaso} en Alameda con faltante en 1 renglón: "
            "Se cayeron 2 en el camino",
            _liga(traspaso, arboleda),
        )
    ]
    assert Aviso.objects.get().obra == arboleda
    assert "$" not in Aviso.objects.get().texto  # sin importes


def test_si_llego_todo_la_nota_es_opcional_y_no_avisa(arboleda, alameda, almacenista, direccion):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    traspasos.recibir(almacenista, traspaso, {renglon: D("10")})

    (renglon,) = traspasos.renglones(traspaso)
    assert libro.existencia(renglon.insumo_destino) == D("10")
    traspaso.refresh_from_db()
    assert not traspaso.en_transito
    assert avisos_de(direccion) == []


def test_medio_bulto_de_menos_tambien_es_faltante(arboleda, alameda, almacenista, direccion):
    """Sin tolerancia: 9.5 de 10 llega incompleto aunque falte menos de una unidad."""
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    with pytest.raises(traspasos.TraspasoRechazado, match=POR_QUE):
        traspasos.recibir(almacenista, traspaso, {renglon: D("9.5")})
    traspaso.refresh_from_db()
    assert traspaso.en_transito

    traspasos.recibir(almacenista, traspaso, {renglon: D("9.5")}, nota="Medio bulto roto")

    (renglon,) = traspasos.renglones(traspaso)
    assert (renglon.recibida, renglon.faltante) == (D("9.5"), D("0.5"))
    assert [t for t, _ in avisos_de(direccion)] == [
        f"almacenista recibió el {traspaso} en Alameda con faltante en 1 renglón: Medio bulto roto"
    ]


@pytest.mark.parametrize(
    ("de_cemento", "renglones"), [("5", "1 renglón"), ("4", "2 renglones")], ids=["uno", "dos"]
)
def test_un_solo_aviso_dice_cuantos_renglones_llegaron_incompletos(
    arboleda, alameda, almacenista, direccion, de_cemento, renglones
):
    cemento = _con_existencia(_insumo(arboleda), almacenista, "9")
    varilla = _con_existencia(_insumo(arboleda, "MAT-VAR"), almacenista, "9")
    traspaso, de = _enviado(almacenista, arboleda, alameda, (cemento, "5"), (varilla, "4"))

    traspasos.recibir(
        almacenista,
        traspaso,
        {de[cemento]: D(de_cemento), de[varilla]: D("3")},
        nota="Faltó al descargar",
    )

    (aviso,) = avisos_de(direccion)
    assert aviso[0] == (
        f"almacenista recibió el {traspaso} en Alameda con faltante en {renglones}: "
        "Faltó al descargar"
    )
    assert Aviso.objects.count() == 1


def test_si_no_llego_nada_pide_el_motivo_y_con_el_entra_cero_y_avisa(
    arboleda, alameda, almacenista, direccion
):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    with pytest.raises(traspasos.TraspasoRechazado, match=POR_QUE):
        traspasos.recibir(almacenista, traspaso, {})
    traspasos.recibir(almacenista, traspaso, {}, nota="Se volcó el camión")

    (renglon,) = traspasos.renglones(traspaso)
    assert (renglon.recibida, renglon.faltante) == (D("0"), D("10"))
    assert libro.existencias(alameda) == {}
    assert [t for t, _ in avisos_de(direccion)] == [
        f"almacenista recibió el {traspaso} en Alameda con faltante en 1 renglón: "
        "Se volcó el camión"
    ]


@pytest.mark.parametrize(
    ("llegan", "nota", "entra", "falta", "avisos"),
    [("38", "Se rompieron 2", "1.9", "2", 1), ("40", "", "2", "0", 0)],
    ids=["38-de-40", "40-de-40"],
)
def test_en_una_unidad_de_compra_el_faltante_es_en_sacos(
    arboleda, alameda, almacenista, direccion, llegan, nota, entra, falta, avisos
):
    cemento = _con_existencia(_insumo(arboleda), almacenista, "3", "4000")
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))
    traspaso, de = _enviado(almacenista, arboleda, alameda, (cemento, "40", saco))

    traspasos.recibir(almacenista, traspaso, {de[cemento]: D(llegan)}, nota=nota)

    (renglon,) = traspasos.renglones(traspaso)
    assert (renglon.nombre_de_unidad, renglon.faltante) == ("saco", D(falta))
    assert libro.existencia(renglon.insumo_destino) == D(entra)
    assert len(avisos_de(direccion)) == avisos


def test_las_60_piezas_completas_no_son_faltante_aunque_la_conversion_deje_residuo(
    arboleda, alameda, almacenista, direccion
):
    piso = _con_existencia(_insumo(arboleda, "MAT-PIS", "M2"), almacenista, "10", "300")
    pza = unidades.definir(almacenista, piso, "PZA", D("0.1666666667"))
    traspaso, de = _enviado(almacenista, arboleda, alameda, (piso, "60", pza))

    traspasos.recibir(almacenista, traspaso, {de[piso]: D("60")})

    (renglon,) = traspasos.renglones(traspaso)
    assert libro.existencia(renglon.insumo_destino) == D("10")
    assert avisos_de(direccion) == []


def test_avisa_a_quienes_autorizan_ajustes_en_la_que_envio_menos_a_quien_recibe(
    arboleda, alameda, almacenista, direccion
):
    # Quien recibe también autoriza ajustes en Arboleda; otra persona también.
    con_rol(direccion, almacenista, arboleda, "ajustes.ver", "ajustes.autorizar")
    otra = con_rol(direccion, crear_usuario("otra"), arboleda, "almacen.ver", "ajustes.autorizar")
    solo_en_alameda = crear_usuario("solo-en-alameda")
    asignar(solo_en_alameda, "direccion", alameda)
    sin_almacen = con_rol(direccion, crear_usuario("sin-almacen"), arboleda, "ajustes.autorizar")
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    traspasos.recibir(almacenista, traspaso, {renglon: D("8")}, nota="Se cayeron 2 en el camino")

    assert avisos_de(almacenista) == []
    assert [e for _, e in avisos_de(otra)] == [_liga(traspaso, arboleda)]
    assert avisos_de(solo_en_alameda) == []
    # Quien autoriza ajustes sin abrir el almacén lo recibe sin liga.
    assert [e for _, e in avisos_de(sin_almacen)] == [""]


def _recibir(client, quien, traspaso, datos):
    client.force_login(quien)
    return client.post(reverse("almacen:recibir_traspaso", args=[traspaso.pk]), datos)


def test_la_pantalla_pide_el_motivo_en_la_nota_y_conserva_lo_capturado(
    client, arboleda, alameda, almacenista, direccion
):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    respuesta = _recibir(client, almacenista, traspaso, {f"recibida-{renglon.pk}": "8"})

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    campo = elemento(html, f"#id_recibida-{renglon.pk}")
    assert 'value="8"' in campo
    assert POR_QUE in texto(elemento(html, "[data-nota]"))
    assert html.count(POR_QUE) == 1  # en el campo de la nota, no arriba del formulario
    traspaso.refresh_from_db()
    assert traspaso.en_transito
    # Control: con el motivo se recibe.
    _recibir(client, almacenista, traspaso, {f"recibida-{renglon.pk}": "8", "nota": "Se cayeron"})
    traspaso.refresh_from_db()
    assert not traspaso.en_transito


def test_la_pantalla_pide_el_motivo_si_de_uno_de_varios_renglones_llego_menos(
    client, arboleda, alameda, almacenista, direccion
):
    cemento = _con_existencia(_insumo(arboleda), almacenista, "9")
    varilla = _con_existencia(_insumo(arboleda, "MAT-VAR"), almacenista, "9")
    traspaso, de = _enviado(almacenista, arboleda, alameda, (cemento, "5"), (varilla, "4"))
    completo = {f"recibida-{de[cemento].pk}": "5", f"recibida-{de[varilla].pk}": "4"}

    respuesta = _recibir(
        client, almacenista, traspaso, completo | {f"recibida-{de[varilla].pk}": "3"}
    )

    assert POR_QUE in texto(elemento(respuesta.content.decode(), "[data-nota]"))
    traspaso.refresh_from_db()
    assert traspaso.en_transito
    # Control: si de los dos llegó todo, se recibe sin nota.
    _recibir(client, almacenista, traspaso, completo)
    traspaso.refresh_from_db()
    assert not traspaso.en_transito


def test_la_cantidad_que_no_es_valida_lleva_su_error_y_no_pide_el_motivo(
    client, arboleda, alameda, almacenista, direccion
):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)

    # 12 de 10 enviados: más de lo enviado no es faltante.
    respuesta = _recibir(client, almacenista, traspaso, {f"recibida-{renglon.pk}": "12"})

    assert respuesta.status_code == 200
    assert list(respuesta.context["form"].errors) == [f"recibida-{renglon.pk}"]
    assert POR_QUE not in respuesta.content.decode()
    traspaso.refresh_from_db()
    assert traspaso.en_transito


def test_el_segundo_envio_del_formulario_dice_que_ya_se_recibio_y_avisa_una_vez(
    client, arboleda, alameda, almacenista, direccion
):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)
    datos = {f"recibida-{renglon.pk}": "8", "nota": "Se cayeron 2 en el camino"}

    _recibir(client, almacenista, traspaso, datos)
    otra_vez = client.post(
        reverse("almacen:recibir_traspaso", args=[traspaso.pk]), datos, follow=True
    )

    assert [str(m) for m in otra_vez.context["messages"]][-1] == f"El {traspaso} ya se recibió."
    assert len(avisos_de(direccion)) == 1
    with pytest.raises(traspasos.TraspasoRechazado, match="ya se recibió"):
        traspasos.recibir(almacenista, traspaso, {renglon: D("8")})


@pytest.mark.parametrize(
    ("llegan", "nota", "rotulo"),
    [("8", "Se cayeron 2 en el camino", "Por qué llegó menos"), ("10", "Bien", "Llegó distinto")],
    ids=["con-faltante", "completo"],
)
def test_el_detalle_nombra_la_nota_como_el_motivo_si_hubo_faltante(
    client, arboleda, alameda, almacenista, direccion, llegan, nota, rotulo
):
    traspaso, renglon = _bultos(arboleda, almacenista, alameda)
    traspasos.recibir(almacenista, traspaso, {renglon: D(llegan)}, nota=nota)
    client.force_login(almacenista)

    html = client.get(_liga(traspaso, alameda)).content.decode()

    assert [texto(e) for e in elementos(html, "[data-nota-de-recepcion]")] == [rotulo, nota]
