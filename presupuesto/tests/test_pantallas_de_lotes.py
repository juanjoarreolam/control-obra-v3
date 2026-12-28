"""Pantallas del nivel de lotificación: elegirlo al publicar la versión base y cambiarlo."""

import re

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente
from presupuesto.models import ArchivoSubido, Presupuesto
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    edificio_4_en_lugar_del_3,
    publicar_arboleda,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def admin():
    return crear_administrador()


def test_al_publicar_la_base_se_elige_el_nivel_propuesto_y_quedan_los_lotes(client, obra, admin):
    archivo = subir(admin, obra, "arboleda.presupuesto.json.gz", archivo_sintetico())
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(admin)

    revision = client.get(url)

    form = revision.context["form"]
    assert form["nivel_de_lotificacion"].initial == 2
    assert "3 agrupadores" in revision.text
    assert "Entrega de Edificio 1, Entrega de Edificio 2, Entrega de Edificio 3" in revision.text
    assert "propuesto" in revision.text

    publicada = client.post(url, {"tipo": "vivienda", "nivel_de_lotificacion": "2"}, follow=True)

    presupuesto = Presupuesto.objects.get(obra=obra)
    assert presupuesto.nivel_de_lotificacion == 2
    assert "3 lotes en el nivel 2" in publicada.text
    assert "Entrega de Edificio 3" in publicada.text


def test_la_base_se_puede_publicar_sin_lotes(client, obra, admin):
    archivo = subir(admin, obra, "urbanizacion.presupuesto.json.gz", archivo_sintetico())
    client.force_login(admin)

    publicada = client.post(
        reverse("presupuesto:revisar", args=[archivo.pk]),
        {"tipo": "urbanizacion", "nivel_de_lotificacion": ""},
        follow=True,
    )

    assert vigente.lotes(Presupuesto.objects.get(obra=obra)) == []
    assert "Presupuesto de urbanización" in elemento(publicada.text, "[data-lotes]")


def test_la_pantalla_del_nivel_muestra_los_niveles_de_la_vigente_sin_leer_el_archivo(
    client, obra, admin
):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    ArchivoSubido.objects.filter(obra=obra).update(contenido=b"")  # ya no se puede leer
    client.force_login(admin)

    pantalla = client.get(reverse("presupuesto:lotificacion", args=[presupuesto.pk]))

    assert pantalla.context["form"]["nivel_de_lotificacion"].initial == 2
    assert "Entrega de Edificio 1, Entrega de Edificio 2, Entrega de Edificio 3" in pantalla.text
    assert "3 de 3 idénticos · propuesto" in pantalla.text


def test_cambiar_el_nivel_con_requisiciones_muestra_el_rechazo(client, obra, admin):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    real = lotificacion._usos_de_lotes._fuentes.get("requisiciones")  # la de compras
    lotificacion.registrar_usos_de_lotes("requisiciones", lambda lotes: [lotes.first().pk])
    client.force_login(admin)
    try:
        respuesta = client.post(
            reverse("presupuesto:lotificacion", args=[presupuesto.pk]),
            {"nivel_de_lotificacion": "3"},
        )
    finally:
        lotificacion.registrar_usos_de_lotes("requisiciones", real)

    assert respuesta.status_code == 200
    # El error del formulario, no el aviso de «Hoy no se puede cambiar», que sale siempre.
    formulario = elemento(respuesta.text, "[data-cambio-de-nivel]")
    assert "No se puede cambiar el nivel de lotificación de «Arboleda sintético»" in formulario
    assert "tiene requisiciones" in formulario
    assert len(vigente.lotes(presupuesto)) == 3


def test_solo_el_administrador_cambia_el_nivel(client, obra):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    client.force_login(control)

    url = reverse("presupuesto:lotificacion", args=[presupuesto.pk])

    assert client.get(url).status_code == 403
    assert (
        "Entrega de Edificio 2"
        in client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).text
    )


def test_la_ruta_de_las_pantallas_de_lotes_lleva_a_la_obra_solo_a_quien_la_ve(client, obra, admin):
    """El administrador las abre sin rol en la obra: su ruta va a la lista de obras, que sí
    abre."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    client.force_login(admin)
    pantallas = [
        reverse("presupuesto:lotificacion", args=[presupuesto.pk]),
        reverse("presupuesto:lotes", args=[obra.pk]),
        reverse("presupuesto:lote", args=[vigente.lotes(presupuesto)[0].pk]),
        reverse("presupuesto:viviendas", args=[presupuesto.pk]),
    ]
    a_la_obra = f'href="{reverse("obras:obra", args=[obra.pk])}">{obra.nombre}</a>'
    a_la_lista = f'href="{reverse("obras:lista")}">{obra.nombre}</a>'

    def rutas():
        return [elemento(client.get(url).text, "[data-migas]") for url in pantallas]

    for ruta in rutas():
        assert a_la_lista in ruta and a_la_obra not in ruta

    asignar(admin, "residente", obra)  # control: con rol en la obra

    for ruta in rutas():
        assert a_la_obra in ruta and a_la_lista not in ruta


def test_los_lotes_de_la_obra_van_presupuesto_por_presupuesto_en_el_orden_comun(
    client, obra, admin
):
    publicados = de_los_cuatro_presupuestos(obra, "Prototipo 10", "Prototipo 2")
    client.force_login(admin)

    respuesta = client.get(reverse("presupuesto:lotes", args=[obra.pk]))

    filas = elementos(elemento(respuesta.text, "[data-lotes]"), "[data-lote]")
    columna = [texto(elemento(fila, "[data-presupuesto-del-lote]")) for fila in filas]
    assert columna == ["Prototipo 2"] * 3 + ["Prototipo 10"] * 3
    # Control: los lotes de cada uno, en el orden de su árbol.
    lotes = [re.search(r'data-lote="(\d+)"', fila)[1] for fila in filas]
    assert lotes == [
        str(lote.pk)
        for nombre in ("Prototipo 2", "Prototipo 10")
        for lote in vigente.lotes(publicados[nombre])
    ]


def _recuadro(client, presupuesto):
    pantalla = client.get(reverse("presupuesto:lotificacion", args=[presupuesto.pk]))
    return elemento(pantalla.text, "[data-hoy-no-se-puede]")


def test_el_recuadro_avisa_de_3_partidas_de_control(client, obra, admin, lotes_requisitados):
    presupuesto = publicar_arboleda(obra, partidas_en=[21])
    assert presupuesto.partidas.count() == 3
    client.force_login(admin)

    recuadro = _recuadro(client, presupuesto)

    assert "Hoy no se puede cambiar:" in recuadro
    assert [texto(li) for li in elementos(recuadro, "[data-causa]")] == [
        "El presupuesto tiene 3 partidas de control: control de obra tiene que quitarlas antes."
    ]


def test_el_recuadro_dice_1_partida_de_control_en_singular(client, obra, admin, lotes_requisitados):
    presupuesto = publicar_arboleda(obra, nivel=None, partidas_en=[21])
    assert presupuesto.partidas.count() == 1
    client.force_login(admin)

    recuadro = _recuadro(client, presupuesto)

    assert "El presupuesto tiene 1 partida de control:" in recuadro
    assert "1 partidas" not in recuadro


def test_el_recuadro_lista_los_lotes_con_requisiciones_sin_renglon_de_partidas(
    client, obra, admin, lotes_requisitados
):
    presupuesto = publicar_arboleda(obra)
    lotes_requisitados.add(vigente.lotes(presupuesto)[0].pk)
    client.force_login(admin)

    recuadro = _recuadro(client, presupuesto)

    assert [texto(li) for li in elementos(recuadro, "[data-causa]")] == [
        "«Entrega de Edificio 1» tiene requisiciones"
    ]


def test_el_recuadro_junta_las_dos_causas_primero_las_partidas(
    client, obra, admin, lotes_requisitados
):
    presupuesto = publicar_arboleda(obra, partidas_en=[21])
    lotes_requisitados.add(vigente.lotes(presupuesto)[0].pk)
    client.force_login(admin)

    recuadro = _recuadro(client, presupuesto)

    assert [texto(li) for li in elementos(recuadro, "[data-causa]")] == [
        "El presupuesto tiene 3 partidas de control: control de obra tiene que quitarlas antes.",
        "«Entrega de Edificio 1» tiene requisiciones",
    ]


def test_el_recuadro_lista_un_lote_retirado_con_requisiciones(
    client, obra, admin, lotes_requisitados
):
    presupuesto = publicar_arboleda(obra)
    publicar_sintetico(obra, edificio_4_en_lugar_del_3())
    lotes_requisitados.add(vigente.lotes_retirados(presupuesto).get().pk)
    client.force_login(admin)

    recuadro = _recuadro(client, presupuesto)

    assert [texto(li) for li in elementos(recuadro, "[data-causa]")] == [
        "«Entrega de Edificio 3» tiene requisiciones"
    ]


def test_con_partidas_el_boton_rechaza_con_lo_que_dice_el_recuadro(
    client, obra, admin, lotes_requisitados
):
    presupuesto = publicar_arboleda(obra, partidas_en=[21])
    client.force_login(admin)

    respuesta = client.post(
        reverse("presupuesto:lotificacion", args=[presupuesto.pk]), {"nivel_de_lotificacion": "3"}
    )

    formulario = elemento(respuesta.text, "[data-cambio-de-nivel]")
    assert (
        "No se puede cambiar el nivel de lotificación de «Arboleda»: tiene 3 partidas de "
        "control. Control de obra tiene que quitarlas antes." in formulario
    )
    assert "3 partidas de control" in elemento(respuesta.text, "[data-hoy-no-se-puede]")
    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion == 2


def test_sin_partidas_ni_requisiciones_no_hay_recuadro_y_el_cambio_pasa(
    client, obra, admin, lotes_requisitados
):
    presupuesto = publicar_arboleda(obra)
    url = reverse("presupuesto:lotificacion", args=[presupuesto.pk])
    client.force_login(admin)

    pantalla = client.get(url)
    cambiada = client.post(url, {"nivel_de_lotificacion": "3"}, follow=True)

    assert pantalla.context["form"]["nivel_de_lotificacion"].initial == 2
    assert "Cambiar nivel" in elemento(pantalla.text, "[data-cambio-de-nivel]")
    assert "Hoy no se puede cambiar" not in pantalla.text
    assert "6 lotes en el nivel 3" in texto(elemento(cambiada.text, "[data-lotes]"))
    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion == 3
    assert len(vigente.lotes(presupuesto)) == 6


def test_el_recuadro_y_el_rechazo_nombran_cada_lote_con_requisiciones(
    client, obra, admin, lotes_requisitados
):
    presupuesto = publicar_arboleda(obra)
    lotes = vigente.lotes(presupuesto)
    lotes_requisitados.update({lotes[2].pk, lotes[0].pk})
    client.force_login(admin)

    respuesta = client.post(
        reverse("presupuesto:lotificacion", args=[presupuesto.pk]), {"nivel_de_lotificacion": "3"}
    )

    recuadro = elemento(respuesta.text, "[data-hoy-no-se-puede]")
    assert [texto(li) for li in elementos(recuadro, "[data-causa]")] == [
        "«Entrega de Edificio 1» tiene requisiciones",
        "«Entrega de Edificio 3» tiene requisiciones",
    ]
    assert (
        "No se puede cambiar el nivel de lotificación de «Arboleda»: «Entrega de Edificio 1» "
        "tiene requisiciones; «Entrega de Edificio 3» tiene requisiciones."
        in texto(elemento(respuesta.text, "[data-cambio-de-nivel]"))
    )
    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion == 2


def test_el_recuadro_de_un_presupuesto_no_dice_lo_de_otro_de_la_obra(
    client, obra, admin, lotes_requisitados
):
    """«Arboleda», sin nada; «Alameda», en la misma obra, con 3 partidas de control y
    requisiciones en su Edificio 2."""
    arboleda = publicar_arboleda(obra)
    alameda = publicar_sintetico(
        obra, de_otro_archivo(), nivel_de_lotificacion=2, nombre="Alameda"
    ).presupuesto
    partidas.elegir(crear_administrador("control"), alameda, [renglon_de_opus(alameda, 21)])
    lotes_requisitados.add(vigente.lotes(alameda)[1].pk)
    url = reverse("presupuesto:lotificacion", args=[arboleda.pk])
    client.force_login(admin)

    de_arboleda = client.get(url)
    de_alameda = _recuadro(client, alameda)
    client.post(url, {"nivel_de_lotificacion": "3"})

    assert "Cambiar nivel" in elemento(de_arboleda.text, "[data-cambio-de-nivel]")
    assert "Hoy no se puede cambiar" not in de_arboleda.text
    arboleda.refresh_from_db()
    assert arboleda.nivel_de_lotificacion == 3
    # Control: el recuadro de «Alameda» sí dice sus dos causas, con su cuenta y su lote.
    assert [texto(li) for li in elementos(de_alameda, "[data-causa]")] == [
        "El presupuesto tiene 3 partidas de control: control de obra tiene que quitarlas antes.",
        "«Entrega de Edificio 2» tiene requisiciones",
    ]
