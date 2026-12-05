"""Pantallas de la salida con fotos (spec #1, ticket #5): la salida nueva y el envío por concepto
suben las fotos como el avance, el detalle de la salida las muestra y la lista marca las salidas
que llevan.

Caso base: Bosques Arboleda (`obra_con_almacen`), con cemento gris en existencia."""

import json
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import salidas
from almacen.tests.fotos_de_salidas import foto_de_salida
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff cemento en el frente"
RECIBE = {"unidad": "", "recibe": "", "otro": "Don Chuy", "nota": ""}


@pytest.fixture
def g():
    return obra_con_almacen()


def _subir_foto(client, obra, archivos_en_memoria) -> str:
    """Lo que hace static/js/fotos-de-avance.js: pide la subida a la URL del formulario
    (`data-subida`), sube al bucket y devuelve la ficha."""
    respuesta = client.post(
        reverse("almacen:subida_de_foto", args=[obra.pk]),
        {"tipo": "image/jpeg", "tamano": len(FOTO)},
    )
    assert respuesta.status_code == 200
    subida = json.loads(respuesta.content)
    archivos_en_memoria.subir(subida["url"], FOTO, subida["cabeceras"])
    assert subida["ver"].startswith("https://bucket.prueba/")
    return subida["ficha"]


def _captura(g, insumo, partida) -> str:
    return reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={insumo.pk}&p={partida.pk}"


def test_solo_quien_edita_el_almacen_pide_la_url_para_subir_una_foto(
    client, g, archivos_en_memoria
):
    residente = crear_usuario("residente")  # ve las salidas, no las registra
    asignar(residente, "residente", g.obra)
    client.force_login(residente)
    assert client.get(reverse("almacen:salidas", args=[g.obra.pk])).status_code == 200

    url = reverse("almacen:subida_de_foto", args=[g.obra.pk])
    assert client.post(url, {"tipo": "image/jpeg", "tamano": len(FOTO)}).status_code == 403

    # Control positivo: el almacenista sí obtiene su URL firmada.
    client.force_login(g.almacenista)
    assert _subir_foto(client, g.obra, archivos_en_memoria)


def test_la_salida_nueva_sube_fotos_y_las_registra(client, g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url = _captura(g, cemento, g.muros(1))

    formulario = client.get(url).content.decode()
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(2)]
    respuesta = client.post(url, {"cantidad": "3", **RECIBE, "foto": fichas})

    fotos = elemento(formulario, "[data-fotos-de-la-captura]")
    assert 'type="file"' in fotos and "multiple" in fotos
    assert reverse("almacen:subida_de_foto", args=[g.obra.pk]) in formulario
    assert 'data-tope-de-fotos="5"' in fotos
    assert "js/subir-foto.js" in formulario and "js/fotos-de-avance.js" in formulario
    (salida,) = salidas.de_la_obra(g.obra)
    assert respuesta.status_code == 302
    assert respuesta.url == reverse("almacen:salida", args=[salida.pk])
    assert salida.fotos.count() == 2


def test_la_salida_que_vuelve_con_errores_conserva_sus_fotos(client, g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "2")
    client.force_login(g.almacenista)
    ficha = _subir_foto(client, g.obra, archivos_en_memoria)

    respuesta = client.post(
        _captura(g, cemento, g.muros(1)), {"cantidad": "3", **RECIBE, "foto": [ficha]}
    )

    html = respuesta.content.decode()
    assert respuesta.status_code == 200 and "Sale más de la existencia" in html
    subidas = elemento(html, "[data-vistas]")
    assert f'value="{ficha}"' in subidas and 'src="https://bucket.prueba/' in subidas
    assert not salidas.de_la_obra(g.obra).exists()


def test_la_salida_con_seis_fotos_se_rechaza_en_la_pantalla(client, g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(6)]

    respuesta = client.post(
        _captura(g, cemento, g.muros(1)), {"cantidad": "3", **RECIBE, "foto": fichas}
    )

    assert respuesta.status_code == 200
    assert "Una salida lleva a lo más 5 fotos." in respuesta.content.decode()
    assert not salidas.de_la_obra(g.obra).exists()


def test_el_envio_por_concepto_sube_fotos_que_quedan_en_cada_salida(client, g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    salidas.registrar_propuestas("prueba-con-fotos", lambda insumo: [g.muros(1), g.muros(2)])
    try:
        client.force_login(g.almacenista)
        url = reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={cemento.pk}"
        formulario = client.get(url).content.decode()
        fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(2)]
        respuesta = client.post(
            url,
            {
                f"cantidad-{g.muros(1).pk}": "3",
                f"cantidad-{g.muros(2).pk}": "2",
                **RECIBE,
                "foto": fichas,
            },
        )
    finally:
        salidas.registrar_propuestas("prueba-con-fotos", None)

    assert 'type="file"' in elemento(formulario, "[data-fotos-de-la-captura]")
    assert respuesta.status_code == 302
    envio = list(salidas.de_la_obra(g.obra))
    assert len(envio) == 2
    claves = list(archivos_en_memoria.objetos)
    assert [[f.clave for f in s.fotos.all()] for s in envio] == [claves, claves]


def test_el_detalle_muestra_sus_fotos_y_la_lista_marca_las_salidas_con_fotos(
    client, g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    fichas = [foto_de_salida(archivos_en_memoria, g.obra, f"foto {i}".encode()) for i in range(2)]
    con_fotos = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy", fotos=fichas
    )
    sin_fotos = salidas.registrar(g.almacenista, cemento, g.muros(2), D("2"), recibe="Don Chuy")
    client.force_login(g.almacenista)

    def fotos_del_detalle(salida) -> str:
        html = client.get(reverse("almacen:salida", args=[salida.pk])).content.decode()
        return elemento(html, "[data-fotos-de-la-salida]")

    claves = list(archivos_en_memoria.objetos)
    de_la_primera = fotos_del_detalle(con_fotos)
    assert de_la_primera.count("<img") == 2
    assert all(f'src="https://bucket.prueba/{clave}' in de_la_primera for clave in claves)
    de_la_segunda = fotos_del_detalle(sin_fotos)
    assert "<img" not in de_la_segunda and "Sin fotos" in de_la_segunda

    lista = client.get(reverse("almacen:salidas", args=[g.obra.pk])).content.decode()
    renglones = {pk: elemento(lista, f"[data-salida={pk}]") for pk in (con_fotos.pk, sin_fotos.pk)}
    assert "data-con-fotos" in renglones[con_fotos.pk]
    assert "data-con-fotos" not in renglones[sin_fotos.pk]
    assert len(elementos(lista, "[data-con-fotos]")) == 1
