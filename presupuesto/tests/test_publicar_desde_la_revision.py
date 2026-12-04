"""«Publicar», desde la revisión antes de publicar (spec #808, ticket G1b): con un POST, la vista
revisa sin los avisos de las partidas, que el formulario de publicación no usa, y le pasa esa
revisión a `publicar`, que la usa si, con el presupuesto ya bloqueado, el número de versión no
cambió. Si la publicación sale bien, el archivo se lee una vez y las partidas no se leen para
avisos; si se rechaza, la vista completa los avisos sobre la misma revisión y pinta la página de
hoy. Abrir la revisión (GET) no cambia.

El caso base: el prototipo de cuatro niveles de tres edificios, con «Muro PB» a «Muro N3» elegidas
en el Edificio 1 (la rama modelo) y replicadas en el 2 y el 3. La versión 2 pasa «Muro N1» del
Edificio 2 al 1: la clave «Muro N1 · Entrega de Edificio 1» quedará pendiente sin que el archivo la
mueva."""

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_obra
from presupuesto import publicacion
from presupuesto.forms import ELIGE_EL_NIVEL
from presupuesto.models import Presupuesto
from presupuesto.publicacion import subir
from presupuesto.tests.test_replica_fuera_de_los_lotes import _pendientes
from presupuesto.tests.test_revision_de_la_rama_modelo import _en_una_obra
from presupuesto.tests.utiles import (
    administrador_que_publica,
    con_edificios,
    de_otro_archivo,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    recursos_con,
)
from presupuesto.versiones import vigente_de
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

SIN_MOVERLA = "1 partida de control quedará pendiente sin que el archivo la mueva"
RECHAZO = "Rechazada a propósito, después de la revisión."


@pytest.fixture
def lecturas_del_archivo(monkeypatch):
    """Cada lectura del archivo de Opus en la publicación (`publicacion.leer`), anotada en la
    lista que devuelve; vaciarla cuenta desde ese punto."""
    leidos = []
    leer = publicacion.leer

    def contada(contenido):
        leidos.append(len(contenido))
        return leer(contenido)

    monkeypatch.setattr(publicacion, "leer", contada)
    return leidos


def _caso_base():
    """El presupuesto del caso base y el archivo de su versión 2, subido por el administrador que
    publica."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    administrador = administrador_que_publica()
    archivo = subir(
        administrador, presupuesto.obra, "version.json.gz", con_edificios(3, movidos={2020: 1000})
    )
    return presupuesto, archivo


def _url(archivo) -> str:
    return reverse("presupuesto:revisar", args=[archivo.pk])


def test_publicar_desde_la_revision_no_calcula_las_secciones_ni_lee_otra_vez_el_archivo(
    client, lecturas_del_archivo
):
    presupuesto, archivo = _caso_base()
    client.force_login(administrador_que_publica())
    lecturas_del_archivo.clear()

    with anotar_consultas() as al_publicar:
        respuesta = client.post(_url(archivo), {})

    assert respuesta.status_code == 302
    assert vigente_de(presupuesto).numero == 2
    # Lo mismo que publicar sola: un árbol y dos lecturas de las partidas, y el archivo una vez.
    assert contar(al_publicar) == Conteo(arboles=1, lecturas=2)
    assert len(lecturas_del_archivo) == 1
    # Control: lo que la revisión anunciaba se cumple, la clave queda entre los pendientes.
    comparten = elemento(_pendientes(client, presupuesto), "[data-comparten-lote]")
    (renglon,) = [
        r
        for r in elementos(comparten, "[data-partida]")
        if f'data-partida="{partida_de_opus(1020).pk}"' in r
    ]
    assert "Muro N1" in texto(renglon)
    assert "Entrega de Edificio 1" in texto(elemento(renglon, "[data-ubicacion]"))


def test_publicar_con_la_revision_de_la_vista_no_lee_otra_vez_el_archivo(lecturas_del_archivo):
    presupuesto, archivo = _caso_base()
    revision = publicacion.revisar(archivo, con_avisos=False)
    lecturas_del_archivo.clear()

    publicada = publicacion.publicar(administrador_que_publica(), archivo, revision=revision)

    assert publicada.version.numero == 2
    assert vigente_de(presupuesto) == publicada.version
    assert lecturas_del_archivo == []


def test_publicar_no_modifica_la_revision_del_llamador():
    """Desde el bloqueo, `publicar` sigue con el presupuesto como quedó al bloquearlo, en una copia
    de la revisión: la del llamador se queda con el suyo, que no sabe de la versión nueva."""
    presupuesto, archivo = _caso_base()
    base = vigente_de(presupuesto)
    revision = publicacion.revisar(archivo, con_avisos=False)
    suyo = revision.presupuesto

    publicada = publicacion.publicar(administrador_que_publica(), archivo, revision=revision)

    assert revision.presupuesto is suyo
    assert revision.presupuesto.vigente_id == base.pk
    # Control: sí se publicó, y el presupuesto guardado tiene la versión nueva.
    assert publicada.version.numero == 2
    assert Presupuesto.objects.get(pk=presupuesto.pk).vigente_id == publicada.version.pk


def test_si_otra_publicacion_gano_publicar_revisa_otra_vez_y_publica_la_que_sigue(
    lecturas_del_archivo,
):
    presupuesto, archivo = _caso_base()
    revision = publicacion.revisar(archivo, con_avisos=False)
    assert revision.numero == 2
    # Entre la revisión y el bloqueo, otra publicación del mismo presupuesto gana la versión 2.
    ganadora = publicar_sintetico(presupuesto.obra, con_edificios(4))
    assert ganadora.presupuesto == presupuesto
    assert ganadora.numero == 2
    lecturas_del_archivo.clear()

    publicada = publicacion.publicar(administrador_que_publica(), archivo, revision=revision)

    assert publicada.version.numero == 3
    assert vigente_de(presupuesto) == publicada.version
    # Revisó otra vez, contra la nueva vigente: leyó el archivo.
    assert len(lecturas_del_archivo) == 1


def test_si_la_publicacion_se_rechaza_la_pagina_dice_el_error_y_las_secciones_de_hoy(
    client, monkeypatch, lecturas_del_archivo
):
    """El rechazo sale de dentro de `publicar`, después de su revisión: no se sustituye
    `publicar`."""
    presupuesto, archivo = _caso_base()
    monkeypatch.setattr(publicacion, "_errores_de_nivel", lambda revision, nivel: [RECHAZO])
    client.force_login(administrador_que_publica())
    lecturas_del_archivo.clear()

    respuesta = client.post(_url(archivo), {})

    assert respuesta.status_code == 200
    html = respuesta.text
    assert RECHAZO in elemento(html, "[data-publicar]")
    seccion = elemento(html, "[data-pendientes-sin-moverlas]")
    assert SIN_MOVERLA in seccion
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{partida_de_opus(1020).pk}"' in renglon
    assert texto(renglon) == "Muro N1 · Entrega de Edificio 1"
    assert len(lecturas_del_archivo) == 1
    # Control: no se publicó.
    assert vigente_de(presupuesto).numero == 1


def test_si_el_formulario_de_una_version_siguiente_se_rechaza_la_pagina_dice_las_secciones_de_hoy(
    client, lecturas_del_archivo
):
    """En una versión siguiente el formulario solo se rechaza por una resolución fuera de sus
    opciones. El archivo trae el cemento en saco, y otro presupuesto de la obra lo usa en bulto:
    hay que decidir la clave MAT-CEM."""
    presupuesto, _ = _caso_base()
    obra = presupuesto.obra
    publicar_sintetico(obra, de_otro_archivo())
    administrador = administrador_que_publica()
    contenido = con_edificios(
        3, movidos={2020: 1000}, recursos=recursos_con("MAT-CEM", UnidadMedida="saco")
    )
    archivo = subir(administrador, obra, "version.json.gz", contenido)
    client.force_login(administrador)
    lecturas_del_archivo.clear()

    respuesta = client.post(
        _url(archivo), {"destino": presupuesto.pk, "resolucion-MAT-CEM": "ninguna"}
    )

    assert respuesta.status_code == 200
    html = respuesta.text
    assert "ninguna no es una de las opciones disponibles" in elemento(
        html, "#id_resolucion-MAT-CEM_error"
    )
    seccion = elemento(html, "[data-pendientes-sin-moverlas]")
    assert SIN_MOVERLA in seccion
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{partida_de_opus(1020).pk}"' in renglon
    assert texto(renglon) == "Muro N1 · Entrega de Edificio 1"
    assert len(lecturas_del_archivo) == 1
    # Control: no se publicó.
    assert vigente_de(presupuesto).numero == 1


def test_la_version_base_de_vivienda_sin_nivel_dice_el_error_sin_secciones_de_partidas(
    client, lecturas_del_archivo
):
    obra = crear_obra()
    administrador = administrador_que_publica()
    archivo = subir(administrador, obra, "version.json.gz", con_edificios(3))
    client.force_login(administrador)
    lecturas_del_archivo.clear()

    respuesta = client.post(_url(archivo), {"tipo": "vivienda", "nivel_de_lotificacion": ""})

    assert respuesta.status_code == 200
    html = respuesta.text
    assert ELIGE_EL_NIVEL in elemento(html, "[data-publicar]")
    for marca in (
        "data-sucesion",
        "data-fuera-de-la-rama-modelo",
        "data-fuera-de-los-lotes",
        "data-anidadas",
        "data-pendientes-sin-moverlas",
        "data-pendientes-al-pasar-de-lote",
        "data-pendientes-al-llegar-con-su-lote",
        "data-conceptos-que-salen",
    ):
        assert marca not in html, marca
    assert len(lecturas_del_archivo) == 1
    assert not Presupuesto.objects.filter(obra=obra).exists()


def test_abrir_la_revision_anuncia_la_que_quedara_pendiente_como_hoy(client, lecturas_del_archivo):
    presupuesto, archivo = _caso_base()
    client.force_login(administrador_que_publica())
    lecturas_del_archivo.clear()

    html = client.get(_url(archivo)).text

    seccion = elemento(html, "[data-pendientes-sin-moverlas]")
    assert SIN_MOVERLA in seccion
    (renglon,) = elementos(seccion, "[data-partida]")
    assert texto(renglon) == "Muro N1 · Entrega de Edificio 1"
    assert len(lecturas_del_archivo) == 1
    # Control: abrirla no publica.
    assert vigente_de(presupuesto).numero == 1
