"""Las fotos que se suben aparte al borrador de la estimación: a lo más 8 por envío, confirmadas
con el almacenamiento antes del candado del contrato, como las de una captura de avance."""

import pytest
from django.urls import reverse

import archivos
from cobro import borradores
from cobro.models import Contrato, FotoDeLaEstimacion
from cobro.tests.test_fotos_de_la_estimacion import con_foto, foto_suelta
from cobro.tests.utiles import a_mano, en_la_estimacion
from tests.consultas import alrededor_del_candado, anotar_consultas
from tests.elementos import elemento, etiqueta, mensajes, texto

pytestmark = pytest.mark.django_db

YA_USADA = "Esa foto ya se usó: vuelve a subirla."


@pytest.fixture
def banqueta(control, del_valle):
    return a_mano(del_valle, control)


@pytest.fixture
def borrador(control, del_valle, banqueta):
    return borradores.crear(control, del_valle)


@pytest.fixture
def fichas(borrador, archivos_en_memoria):
    """Nueve: una más de las que caben en un envío."""
    return [foto_suelta(borrador, archivos_en_memoria) for _ in range(9)]


def _subidas(borrador) -> int:
    return FotoDeLaEstimacion.objects.filter(estimacion=borrador).count()


def test_un_envio_lleva_a_lo_mas_8_fotos_y_el_de_mas_no_pregunta_por_ellas(
    client, control, borrador, banqueta, fichas, archivos_en_memoria, monkeypatch
):
    consultadas = []
    existe = archivos_en_memoria.existe
    monkeypatch.setattr(
        archivos_en_memoria, "existe", lambda clave: consultadas.append(clave) or existe(clave)
    )
    client.force_login(control)
    url = reverse("cobro:subir_fotos", args=[borrador.pk, banqueta.pk])

    de_mas = client.post(url, {"foto": fichas}, follow=True)

    assert mensajes(de_mas.text) == ["Sube a lo más 8 fotos a la vez."]
    assert (consultadas, _subidas(borrador)) == ([], 0)
    caben = client.post(url, {"foto": fichas[:8]}, follow=True)
    assert mensajes(caben.text) == [f"8 fotos de {banqueta.clave}."]
    assert (len(consultadas), _subidas(borrador)) == (8, 8)


def test_la_pantalla_ofrece_las_mismas_8_que_admite(client, control, borrador, banqueta):
    client.force_login(control)
    html = client.get(reverse("cobro:fotos", args=[borrador.pk, banqueta.pk])).text

    assert 'data-maximo="8"' in etiqueta(html, "[data-subida]")
    assert "(hasta 8 a la vez)" in texto(elemento(html, "[data-subida]"))
    assert borradores.FOTOS == 8


def test_las_fotos_se_confirman_antes_del_candado_del_contrato(
    borrador, banqueta, fichas, monkeypatch
):
    confirmar = archivos.confirmar
    confirmaciones = []  # cuántas consultas iban anotadas al llamar a cada una
    with anotar_consultas() as consultas:

        def anotada(*args, **kwargs):
            confirmaciones.append(len(consultas))
            return confirmar(*args, **kwargs)

        monkeypatch.setattr(archivos, "confirmar", anotada)
        subidas = borradores.subir_fotos(borrador, banqueta, fichas[:3])

    antes, _ = alrededor_del_candado(consultas, de=Contrato)
    assert len(confirmaciones) == 3
    assert all(anotadas <= len(antes) for anotadas in confirmaciones)
    # Control: quedan las tres en el concepto.
    assert len(subidas) == len(en_la_estimacion(borrador, banqueta).fotos) == 3


def test_subir_mas_fotos_no_hace_mas_consultas(borrador, banqueta, fichas):
    with anotar_consultas() as de_una:
        borradores.subir_fotos(borrador, banqueta, fichas[:1])
    with anotar_consultas() as de_siete:
        borradores.subir_fotos(borrador, banqueta, fichas[1:8])

    assert len(de_siete) == len(de_una)
    assert _subidas(borrador) == 8  # control: las guarda


def test_una_foto_repetida_o_ya_usada_rechaza_todo_el_envio(
    obra, control, lotes, muros, borrador, banqueta, fichas, archivos_en_memoria, monkeypatch
):
    del_avance = con_foto(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria)
    nueva, repetida, usada = fichas[:3]
    borradores.subir_fotos(borrador, banqueta, [usada])

    for envio in ([nueva, repetida, repetida], [nueva, usada]):
        with pytest.raises(borradores.EstimacionRechazada) as rechazo:
            borradores.subir_fotos(borrador, banqueta, envio)
        assert str(rechazo.value) == YA_USADA
    # La de una captura de avance no se vuelve a subir aparte: se elige de las propuestas.
    monkeypatch.setattr(archivos, "confirmar", lambda ficha, prefijo: del_avance.clave)
    with pytest.raises(borradores.EstimacionRechazada, match=YA_USADA):
        borradores.subir_fotos(borrador, banqueta, [nueva])
    assert _subidas(borrador) == 1
