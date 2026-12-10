"""Entregas directas al frente en las pantallas: el almacenista las marca al recibir desde el
celular y el reporte las muestra por partida de control y lote."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro
from compras import recepciones
from compras.tests import test_pantallas_de_recepciones as base
from compras.tests.utiles import campos_por_insumo, casillas_de_directo
from obras.tests.utiles import asignar, crear_usuario
from presupuesto.tests.utiles import muros_del_edificio_1_al_2, publicar_sintetico
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

# Las fixtures de `test_pantallas_de_recepciones`: la obra, el almacenista, la empresa y el
# pedido de 500 kilos de cemento para «Muros» del Edificio 1, a 4.10 el kilo.
g, almacenista, robledo, pedido = base.g, base.almacenista, base.robledo, base.pedido


def test_el_almacenista_marca_lo_que_llego_directo_al_frente(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    url = reverse("compras:recibir", args=[pedido.pk])
    (kilos,) = pedido.renglones.all()

    formulario = client.get(url).content.decode()
    ficha = base._subir_foto(client, pedido, archivos_en_memoria)
    respuesta = client.post(
        url,
        # La cantidad y la casilla, por insumo del pedido, con los nombres que pintó la pantalla,
        # en el formulario recién abierto, con su token.
        envio_al_abrir(client, url)
        | {
            campos_por_insumo(formulario)[kilos.descripcion]: "200",
            casillas_de_directo(formulario)[kilos.descripcion]: "on",
            "foto": ficha,
        },
    )

    assert "Llegó directo al frente" in formulario
    assert "Muros · Entrega de Edificio 1" in formulario
    assert respuesta.status_code == 302
    assert libro.existencia(g.insumo("MAT-CEM")) == 0
    detalle = client.get(respuesta["Location"]).content.decode()
    assert "Directo al frente: Muros · Entrega de Edificio 1" in detalle


def test_el_reporte_muestra_las_entregas_directas_por_partida_y_lote(
    client, g, almacenista, pedido, archivos_en_memoria
):
    (kilos,) = pedido.renglones.all()
    client.force_login(almacenista)  # para subir la foto
    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("200")},
        ficha_de_la_foto=base._subir_foto(client, pedido, archivos_en_memoria),
        remision="4471",
        directo_al_frente={kilos},
    )
    client.force_login(g.residente)

    respuesta = client.get(reverse("compras:entregas_directas", args=[g.obra.pk]))

    texto = respuesta.content.decode()
    assert respuesta.status_code == 200
    assert "Muros" in texto and "Entrega de Edificio 1" in texto
    assert "Cemento gris" in texto and "200 kilo" in texto and "4 bulto" in texto
    assert pedido.folio in texto


def test_quien_no_ve_el_almacen_de_la_obra_no_ve_el_reporte(client, g):
    ajeno = crear_usuario("ajeno")
    client.force_login(ajeno)
    url = reverse("compras:entregas_directas", args=[g.obra.pk])

    assert client.get(url).status_code == 403
    asignar(ajeno, "almacenista", g.obra)
    assert client.get(url).status_code == 200


def test_el_reporte_muestra_el_lote_de_la_requisicion_aunque_la_partida_cambie_de_lote(
    client, g, almacenista, pedido, archivos_en_memoria
):
    (kilos,) = pedido.renglones.all()
    client.force_login(almacenista)  # para subir la foto
    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("200")},
        ficha_de_la_foto=base._subir_foto(client, pedido, archivos_en_memoria),
        directo_al_frente={kilos},
    )
    # «Muros» del Edificio 1 pasa al Edificio 2 en una versión nueva.
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())

    texto = client.get(reverse("compras:entregas_directas", args=[g.obra.pk])).content.decode()

    assert "Entrega de Edificio 1" in texto
    assert "Entrega de Edificio 2" not in texto
