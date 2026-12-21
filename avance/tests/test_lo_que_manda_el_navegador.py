"""Lo que el navegador manda al capturar el avance, desde la partida y desde la hoja del lote: el
motivo y el comentario (`cuentas.enviados.texto`) se guardan sin el carácter nulo, y el maistro se
busca entre los de la obra."""

import pytest
from django.urls import reverse

from avance import capturas
from avance.tests.rejilla import en_porcentaje
from avance.tests.utiles import edificio_1_con_diez, el_maistro
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

CON_NULO = {"motivo": "Se\0 demolió", "comentario": "Con\0 grúa"}


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def residente(obra):
    usuario = crear_usuario("residente")
    asignar(usuario, "residente", obra)
    return usuario


def test_en_la_partida_y_en_la_hoja_del_lote(client, obra, control, residente, archivos_en_memoria):
    """Las dos bajan de 75 a 50 %, que pide motivo: una desde su pantalla y otra desde la hoja."""
    uno, dos, *_ = edificio_1_con_diez(obra, control)
    maistro = el_maistro(obra)
    capturar_con_foto(archivos_en_memoria, residente, obra, [uno, dos], 75, maistro=maistro)
    client.force_login(residente)

    de_la_partida = client.post(
        reverse("avance:partida", args=[uno.pk]), {"paso": "50", "maistro": maistro.pk, **CON_NULO}
    )
    de_la_hoja = client.post(
        reverse("avance:lote", args=[dos.presupuesto.pk, dos.lote_id]),
        {**en_porcentaje([dos], 50, maistro=maistro.pk), **CON_NULO},
    )

    assert (de_la_partida.status_code, de_la_hoja.status_code) == (302, 302)
    for partida in (uno, dos):
        ultima = capturas.historial(partida, partida.lote)[0]
        assert (ultima.paso, ultima.motivo, ultima.comentario) == (50, "Se demolió", "Con grúa")


@pytest.mark.parametrize("activo", [True, False], ids=["activo", "de baja"])
def test_un_maistro_que_no_es_de_la_obra_es_como_el_que_no_existe(
    client, obra, control, residente, activo
):
    uno, *_ = edificio_1_con_diez(obra, control)
    el_maistro(obra)
    ajeno = crear_maistro(crear_obra("Real del Valle"), nombre="Pedro Soto")
    ajeno.activo = activo
    ajeno.save()
    client.force_login(residente)

    for html in _con_el_maistro(client, uno, ajeno.pk):
        assert "Pedro Soto" not in html
        assert _rechazo(html) == "Elige el maistro mayor que hizo el trabajo."
    assert [_rechazo(h) for h in _con_el_maistro(client, uno, 2_000_000_000)] == [
        "Elige el maistro mayor que hizo el trabajo."
    ] * 2


def test_el_maistro_de_la_obra_que_esta_de_baja_se_dice_por_su_nombre(
    client, obra, control, residente
):
    """El control de la prueba de arriba: las dos pantallas sí contestan por el de la obra."""
    uno, *_ = edificio_1_con_diez(obra, control)
    de_baja = crear_maistro(obra, nombre="Efraín Luna")
    de_baja.activo = False
    de_baja.save()
    client.force_login(residente)

    assert [_rechazo(h) for h in _con_el_maistro(client, uno, de_baja.pk)] == [
        "«Efraín Luna» está dado de baja: elige otro maistro."
    ] * 2


def _con_el_maistro(client, partida, pk) -> list[str]:
    """Lo que contestan la pantalla de la partida y la hoja de su lote al capturar el 50 % con el
    maistro de ese pk."""
    respuestas = [
        client.post(reverse("avance:partida", args=[partida.pk]), {"paso": "50", "maistro": pk}),
        client.post(
            reverse("avance:lote", args=[partida.presupuesto.pk, partida.lote_id]),
            en_porcentaje([partida], 50, maistro=pk),
        ),
    ]
    assert [r.status_code for r in respuestas] == [200, 200]
    return [r.text for r in respuestas]


def _rechazo(html: str) -> str:
    return texto(elemento(html, "[data-rechazo]"))
