"""Pantalla de partidas de control: elegir en la rama modelo, quitar y ver los pendientes."""

import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, versiones, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    CURADO,
    FUERA_DE_LOS_LOTES,
    MALLA,
    con_control_de_obra,
    con_edificios,
    con_muros_de_conceptos,
    con_nombres,
    con_un_concepto_fuera_de_los_lotes,
    concepto_del_muro,
    de_cada_posicion,
    edificio_4_en_lugar_del_3,
    modificado_en_opus,
    muro,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    prototipo_de_muros,
    publicar_sintetico,
    rama_modelo_rehecha,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def presupuesto():
    return publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto


@pytest.fixture
def control(presupuesto):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", presupuesto.obra)
    return usuario


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def _url(presupuesto, **parametros):
    url = reverse("presupuesto:partidas", args=[presupuesto.pk])
    return url + ("?" + "&".join(f"{k}={v}" for k, v in parametros.items()) if parametros else "")


def test_control_de_obra_elige_en_la_rama_modelo_y_la_app_replica(client, presupuesto, control):
    client.force_login(control)
    muros = renglon_de_opus(presupuesto, 21)

    pantalla = client.get(_url(presupuesto))
    assert "Rama modelo" in pantalla.text
    assert "6 conceptos sin partida" in pantalla.text
    elegida = client.post(_url(presupuesto), {"renglon": [muros.pk]}, follow=True)

    assert "1 partida de control elegida y 2 réplicas en los demás lotes" in elegida.text
    assert [p.renglon.opus_id for p in vigente.partidas(presupuesto)] == [21, 11, 31]
    assert "3 conceptos sin partida" in elegida.text


def test_elegir_dentro_de_una_partida_muestra_el_rechazo(client, presupuesto, control):
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 20)])
    client.force_login(control)

    respuesta = client.post(
        _url(presupuesto), {"renglon": [renglon_de_opus(presupuesto, 21).pk]}, follow=True
    )

    assert "«Muros» está dentro de la partida «Entrega de Edificio 1»" in respuesta.text
    assert len(vigente.partidas(presupuesto)) == 3


def test_en_otro_lote_se_elige_solo_ahi(client, presupuesto, control):
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    edificio_3 = vigente.lotes(presupuesto)[2]
    cimentacion_del_3 = renglon_de_opus(presupuesto, 33)
    client.force_login(control)

    pantalla = client.get(_url(presupuesto, lote=edificio_3.pk))
    # La rama de ese lote, no la modelo: el selector de lotes los nombra a todos.
    rama = elemento(pantalla.text, "[data-rama]")
    assert 'id="la-rama">Entrega de Edificio 3</h2>' in rama
    assert "Lo que elijas aquí es solo para este lote." in rama
    assert f'name="renglon" value="{cimentacion_del_3.pk}"' in rama
    client.post(_url(presupuesto, lote=edificio_3.pk), {"renglon": [cimentacion_del_3.pk]})

    assert [p.renglon.opus_id for p in vigente.partidas(presupuesto)] == [21, 11, 33, 31]


def test_control_de_obra_quita_una_partida_de_la_rama_modelo(client, presupuesto, control):
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    muros = PartidaDeControl.objects.get(renglon__opus_id=21)
    client.force_login(control)

    respuesta = client.post(_url(presupuesto), {"quitar": muros.pk}, follow=True)

    assert _mensajes(respuesta) == ["Muros quitada en 3 lotes."]
    assert vigente.partidas(presupuesto) == []


def _ventana_de_quitar(html: str, partida) -> str:
    """La ventana que abre el «Quitar» de la partida en la rama. Fuera de ella, nada la quita."""
    fila = elemento(html, f"[data-opcion={partida.renglon_id}]")
    abre = etiqueta(fila, "[data-abre-quitar]")
    ventana = elemento(fila, f"#quitar-partida-{partida.pk}")
    assert 'type="button"' in abre and f'popovertarget="quitar-partida-{partida.pk}"' in abre
    quita = f'name="quitar" value="{partida.pk}"'
    assert (ventana.count(quita), fila.count(quita)) == (1, 1)
    return ventana


def test_quitar_pregunta_antes_y_dice_en_cuantos_lotes(client, presupuesto, control):
    """El Edificio 3 se retiró con su réplica de «Muros» y llegó el 4: se van cuatro partidas, de
    los tres lotes de hoy. La réplica del 2 se quita sola, de su lote."""
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    publicar_sintetico(presupuesto.obra, edificio_4_en_lugar_del_3())
    muros = PartidaDeControl.objects.get(renglon__opus_id=21)
    del_2 = PartidaDeControl.objects.get(renglon__opus_id=11)
    assert PartidaDeControl.objects.count() == 4
    client.force_login(control)

    en_la_modelo = client.get(_url(presupuesto)).text
    en_el_2 = client.get(_url(presupuesto, lote=del_2.lote_id)).text

    se_pierde = (
        "Sus insumos no se podrán requisitar hasta que elijas otra partida. Lo que escribiste en "
        "la rama sin guardar se pierde."
    )
    cual = f"#quitar-partida-{muros.pk}-cual"
    assert texto(elemento(_ventana_de_quitar(en_la_modelo, muros), cual)) == (
        f"Se quita «Muros» en los 3 lotes. {se_pierde}"
    )
    cual = f"#quitar-partida-{del_2.pk}-cual"
    assert texto(elemento(_ventana_de_quitar(en_el_2, del_2), cual)) == (
        f"Se quita «Muros» en Entrega de Edificio 2. {se_pierde}"
    )

    respuesta = client.post(_url(presupuesto), {"quitar": muros.pk}, follow=True)

    assert _mensajes(respuesta) == ["Muros quitada en 3 lotes."]
    assert PartidaDeControl.objects.count() == 0


def _dos_de_una_posicion_en_el_edificio_1(obra, control):
    """El «Muro N1» del Edificio 3 (3020) pasa al Edificio 1 rehecho, que ya tiene el suyo
    (51020): los dos quedan de más, y el 51020 manda en la posición (como en
    `test_partidas_con_usos`)."""
    presupuesto = rama_modelo_rehecha(obra, control)
    publicar_sintetico(obra, con_edificios(4, rehechos=(1,), movidos={3020: 51000}))
    return presupuesto


def test_quitar_una_partida_de_mas_dice_solo_su_lote(client):
    presupuesto, lotes = con_control_de_obra(client, _dos_de_una_posicion_en_el_edificio_1)
    de_mas, sin_repetir = partida_de_opus(51020), partida_de_opus(3030)
    url = _url(presupuesto, lote=lotes[51000].pk)

    en_el_1 = client.get(url).text
    en_la_modelo = client.get(_url(presupuesto)).text

    cual = f"#quitar-partida-{de_mas.pk}-cual"
    dice = texto(elemento(_ventana_de_quitar(en_el_1, de_mas), cual))
    assert dice.startswith("Se quita «Muro N1» en Entrega de Edificio 1. ")
    # Control: el «Muro N2» de la rama modelo, sin repetir, se quita de su posición entera.
    cual = f"#quitar-partida-{sin_repetir.pk}-cual"
    dice = texto(elemento(_ventana_de_quitar(en_la_modelo, sin_repetir), cual))
    assert dice.startswith("Se quita «Muro N2» en los 4 lotes. ")

    respuesta = client.post(url, {"quitar": de_mas.pk}, follow=True)

    assert _mensajes(respuesta) == ["Muro N1 quitada."]
    assert de_cada_posicion(presupuesto)["Muro N1"] == [3020, 2020, 4020]


def test_quien_solo_ve_presupuestos_ve_las_partidas_pero_no_las_elige(client, presupuesto):
    residente = crear_usuario("residente")
    asignar(residente, "residente", presupuesto.obra)
    client.force_login(residente)

    pantalla = client.get(_url(presupuesto))
    respuesta = client.post(_url(presupuesto), {"renglon": [renglon_de_opus(presupuesto, 21).pk]})

    assert pantalla.status_code == 200
    assert 'name="renglon"' not in pantalla.text
    assert respuesta.status_code == 403
    assert vigente.partidas(presupuesto) == []


def test_el_presupuesto_enlaza_a_sus_partidas_de_control(client, presupuesto, control):
    client.force_login(control)

    pantalla = client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk]))

    assert _url(presupuesto) in pantalla.text


def test_la_partida_que_cambia_de_lote_se_avisa_al_revisar_y_queda_pendiente(
    client, presupuesto, control
):
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    administrador = crear_administrador()
    archivo = subir(administrador, presupuesto.obra, "movido.json.gz", muros_del_edificio_1_al_2())
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(administrador)

    revision = client.get(url)
    assert "1 partida de control sale de la rama modelo" in revision.text
    assert "Muros · Entrega de Edificio 1" in revision.text
    publicada = client.post(url, {}, follow=True)
    assert publicada.status_code == 200
    assert presupuesto.versiones.count() == 2

    client.force_login(control)
    pantalla = client.get(_url(presupuesto))
    assert "1 partida de control salió de la rama modelo" in pantalla.text
    (fila,) = elementos(elemento(pantalla.text, "[data-fuera-de-la-rama-modelo]"), "[data-partida]")
    assert "Muros" in fila
    assert "Entrega de Edificio 2 · Todo el edificio" in elemento(fila, "[data-ubicacion]")


def test_la_partida_que_queda_dentro_de_otra_se_avisa_al_revisar_y_queda_pendiente(
    client, presupuesto, control
):
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, 23), renglon_de_opus(presupuesto, 21)]
    )
    administrador = crear_administrador()
    archivo = subir(
        administrador, presupuesto.obra, "anidada.json.gz", muros_dentro_de_la_cimentacion()
    )
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(administrador)

    revision = client.get(url)
    assert "1 partida de control queda dentro de otra" in revision.text
    assert "«Muros · Entrega de Edificio 1» dentro de «Cimentación · Entrega de Edificio 1»" in (
        revision.text
    )
    publicada = client.post(url, {}, follow=True)
    assert publicada.status_code == 200
    assert presupuesto.versiones.count() == 2

    client.force_login(control)
    pantalla = client.get(_url(presupuesto))
    assert "1 partida de control quedó dentro de otra" in pantalla.text
    (fila,) = elementos(elemento(pantalla.text, "[data-anidadas]"), "[data-partida]")
    muros = PartidaDeControl.objects.get(renglon__opus_id=21)
    assert f'data-partida="{muros.pk}"' in fila.split(">")[0]
    assert "Entrega de Edificio 1 · Todo el edificio" in elemento(fila, "[data-ubicacion]")
    assert "Cimentación" in fila


@pytest.fixture
def prototipo():
    """El sintético con el nivel en el nombre: «Muro N1» y «Escalera PB» en cada edificio."""
    contenido = con_nombres(muros="Muro N1", cimentacion="Escalera PB")
    return publicar_sintetico(crear_obra(), contenido, nivel_de_lotificacion=2).presupuesto


def _etiquetas(presupuesto):
    return [(p.renglon.opus_id, p.etiqueta) for p in vigente.partidas(presupuesto)]


def _elegido(pantalla, nombre: str) -> str | None:
    """El valor elegido en el select `nombre` de la pantalla."""
    select = re.search(rf'<select name="{nombre}"[^>]*>(.*?)</select>', pantalla.text, re.S)
    if select is None:
        return None
    elegida = re.search(r'<option value="([^"]*)" selected>', select.group(1))
    return elegida and elegida.group(1)


def test_al_elegir_se_ve_el_nivel_propuesto_y_se_guarda_el_que_confirma_control(client, prototipo):
    control = crear_usuario("control")
    asignar(control, "control-de-obra", prototipo.obra)
    client.force_login(control)
    muros, escalera = (renglon_de_opus(prototipo, i) for i in (21, 23))

    pantalla = client.get(_url(prototipo))
    assert _elegido(pantalla, f"etiqueta-renglon-{muros.pk}") == "N1"
    assert _elegido(pantalla, f"etiqueta-renglon-{escalera.pk}") == "PB"
    client.post(
        _url(prototipo),
        {
            "renglon": [muros.pk, escalera.pk],
            f"etiqueta-renglon-{muros.pk}": "N2",
            f"etiqueta-renglon-{escalera.pk}": "PB",
        },
    )

    assert _etiquetas(prototipo) == [
        (23, "PB"),
        (21, "N2"),
        (13, "PB"),
        (11, "N2"),
        (33, "PB"),
        (31, "N2"),
    ]


def test_la_etiqueta_se_corrige_en_la_rama_modelo_y_cambia_en_todos_los_lotes(client, prototipo):
    control = crear_usuario("control")
    asignar(control, "control-de-obra", prototipo.obra)
    partidas.elegir(control, prototipo, [renglon_de_opus(prototipo, i) for i in (21, 23)])
    muros = PartidaDeControl.objects.get(renglon__opus_id=21)
    escalera = PartidaDeControl.objects.get(renglon__opus_id=23)
    client.force_login(control)

    pantalla = client.get(_url(prototipo))
    assert "Niveles del prototipo: PB, N1" in pantalla.text
    assert _elegido(pantalla, f"etiqueta-partida-{muros.pk}") == "N1"
    respuesta = client.post(
        _url(prototipo),
        {f"etiqueta-partida-{muros.pk}": "N3", f"etiqueta-partida-{escalera.pk}": "PB"},
        follow=True,
    )

    assert "1 etiqueta de ubicación cambiada y 2 réplicas en los demás lotes" in respuesta.text
    assert _etiquetas(prototipo) == [
        (23, "PB"),
        (21, "N3"),
        (13, "PB"),
        (11, "N3"),
        (33, "PB"),
        (31, "N3"),
    ]
    assert "Niveles del prototipo: PB, N3" in respuesta.text


def test_en_otro_lote_la_etiqueta_de_una_replica_solo_se_ve(client, prototipo):
    control = crear_usuario("control")
    asignar(control, "control-de-obra", prototipo.obra)
    partidas.elegir(control, prototipo, [renglon_de_opus(prototipo, 21)])
    replica = PartidaDeControl.objects.get(renglon__opus_id=31)
    client.force_login(control)
    url = _url(prototipo, lote=replica.lote.pk)

    pantalla = client.get(url)
    respuesta = client.post(url, {f"etiqueta-partida-{replica.pk}": "N2"}, follow=True)

    assert f'name="etiqueta-partida-{replica.pk}"' not in pantalla.text
    assert "N1 · se cambia en la rama modelo" in pantalla.text
    assert "se cambia en la rama modelo." in respuesta.text
    assert PartidaDeControl.objects.get(pk=replica.pk).etiqueta == "N1"


def test_sin_lotes_la_etiqueta_es_texto_libre_con_el_lugar_propuesto(client):
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", presupuesto.obra)
    client.force_login(control)
    muros = renglon_de_opus(presupuesto, 21)

    pantalla = client.get(_url(presupuesto))
    assert f'name="etiqueta-renglon-{muros.pk}" value="Entrega de Edificio 1"' in pantalla.text
    # La rama nombra el tipo, no «sin lotes» (glosario).
    assert texto(elemento(pantalla.text, "[data-sobre-todo-el-arbol]")) == (
        "Presupuesto de urbanización: las partidas se eligen sobre todo el árbol."
    )
    assert "Presupuesto sin lotes" not in pantalla.text
    client.post(
        _url(presupuesto), {"renglon": [muros.pk], f"etiqueta-renglon-{muros.pk}": "Calle sur"}
    )

    assert _etiquetas(presupuesto) == [(21, "Calle sur")]


def test_sin_lotes_se_elige_y_se_etiqueta_el_area_sin_pedir_etapa(client):
    """ADR 0024: aunque la obra tenga etapas en su catálogo, ni lo que se elige ni lo ya elegido
    las ofrece, y lo que se escriba de más no estorba: el área sí se captura."""
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    etapa = ficha_del_lote.nueva_etapa(presupuesto.obra, "Etapa norte")
    control = crear_usuario("control")
    asignar(control, "control-de-obra", presupuesto.obra)
    client.force_login(control)
    calle, pozo = (renglon_de_opus(presupuesto, i) for i in (21, 13))

    elegida = client.post(
        _url(presupuesto),
        {
            "renglon": [calle.pk],
            f"etiqueta-renglon-{calle.pk}": "Calle sur",
            f"etapa-renglon-{calle.pk}": etapa.pk,
        },
        follow=True,
    )
    (partida,) = vigente.partidas(presupuesto)
    contenido = elemento(elegida.text, "#contenido")
    ya_elegida = elemento(contenido, f"[data-opcion={calle.pk}]")
    por_elegir = elemento(contenido, f"[data-opcion={pozo.pk}]")
    etiquetada = client.post(
        _url(presupuesto),
        {f"etiqueta-partida-{partida.pk}": "Calle norte", f"etapa-partida-{partida.pk}": etapa.pk},
        follow=True,
    )

    assert partida.etiqueta == "Calle sur"
    assert f'name="etiqueta-partida-{partida.pk}" value="Calle sur"' in ya_elegida
    assert f'name="etiqueta-renglon-{pozo.pk}" value="Entrega de Edificio 2"' in por_elegir
    assert "1 etiqueta de ubicación cambiada" in etiquetada.text
    assert [p.etiqueta for p in vigente.partidas(presupuesto)] == ["Calle norte"]
    # La etiqueta sí; de la etapa, ni el campo, ni el catálogo, ni la explicación.
    assert "etapa" not in contenido.lower()


def test_la_pantalla_de_partidas_ya_no_da_de_alta_etapas(client):
    """Las da de alta la ficha del lote; sin lotes, ninguna hace falta."""
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", presupuesto.obra)
    client.force_login(control)

    pantalla = client.get(_url(presupuesto))
    respuesta = client.post(_url(presupuesto), {"nueva_etapa": "Etapa norte"}, follow=True)

    # Control: control de obra sí puede editar aquí; lo que falta es solo el alta.
    assert 'name="renglon"' in elemento(pantalla.text, "[data-formulario-de-la-rama]")
    assert 'name="nueva_etapa"' not in pantalla.text
    assert "Otra etapa" not in pantalla.text
    assert "dada de alta" not in respuesta.text
    assert ficha_del_lote.etapas(presupuesto.obra) == []


def test_quien_solo_ve_las_partidas_ve_el_area_sin_etapa(client):
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    ficha_del_lote.nueva_etapa(presupuesto.obra, "Etapa sur")
    calle = renglon_de_opus(presupuesto, 21)
    partidas.elegir(crear_usuario("control"), presupuesto, [calle])
    residente = crear_usuario("residente")
    asignar(residente, "residente", presupuesto.obra)
    client.force_login(residente)

    pantalla = client.get(_url(presupuesto))

    ubicacion = elemento(elemento(pantalla.text, f"[data-opcion={calle.pk}]"), "[data-ubicacion]")
    assert "Entrega de Edificio 1" in ubicacion
    assert "<input" not in ubicacion
    assert "Etapa sur" not in pantalla.text


def test_quien_solo_ve_presupuestos_ve_las_etiquetas_sin_cambiarlas(client, prototipo):
    control = crear_usuario("control")
    partidas.elegir(control, prototipo, [renglon_de_opus(prototipo, i) for i in (21, 23)])
    muros = PartidaDeControl.objects.get(renglon__opus_id=21)
    residente = crear_usuario("residente")
    asignar(residente, "residente", prototipo.obra)
    client.force_login(residente)

    pantalla = client.get(_url(prototipo))
    respuesta = client.post(_url(prototipo), {f"etiqueta-partida-{muros.pk}": "N3"})

    assert "Niveles del prototipo: PB, N1" in pantalla.text
    assert "etiqueta-partida-" not in pantalla.text
    assert respuesta.status_code == 403
    assert PartidaDeControl.objects.get(pk=muros.pk).etiqueta == "N1"


def test_las_etiquetas_no_muestran_montos(client, prototipo):
    control = crear_usuario("control")
    asignar(control, "control-de-obra", prototipo.obra)
    partidas.elegir(control, prototipo, [renglon_de_opus(prototipo, 21)])
    muros = renglon_de_opus(prototipo, 21)
    client.force_login(control)
    con_montos = client.get(reverse("presupuesto:renglon", args=[prototipo.pk, muros.pk]))

    pantalla = client.get(_url(prototipo))

    # Control de obra ve costos sin la bolsa: el importe de «Muro N1» sin su `(%)mo` (40 × 2.40).
    assert muestra_monto(con_montos, "4440.00")
    assert not muestra_monto(pantalla, "4440.00")
    assert not muestra_monto(pantalla, "4536.00")


# Los conceptos de cada agrupador, plegados debajo de él (spec #320): «MURO N1» y «MURO N2» de
# cada edificio, con los mismos tres textos de concepto e importes distintos.


@pytest.fixture
def muros():
    return prototipo_de_muros(crear_obra())


def _control_de(presupuesto):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", presupuesto.obra)
    return usuario


def _pk(presupuesto, opus_id) -> int:
    return renglon_de_opus(presupuesto, opus_id).pk


def _casillas(html) -> list[str]:
    return re.findall(r'name="renglon" value="(\d+)"', html)


def test_la_rama_muestra_los_conceptos_de_cada_agrupador_plegados_dentro_de_el(client, muros):
    control = _control_de(muros)
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    client.force_login(control)

    pantalla = client.get(_url(muros)).text

    n1 = elemento(pantalla, f"[data-agrupador={_pk(muros, muro(1, 1))}]")
    n2 = elemento(pantalla, f"[data-agrupador={_pk(muros, muro(1, 2))}]")
    conceptos_n1 = elemento(n1, "[data-conceptos]")
    assert "<details" in conceptos_n1 and " open" not in conceptos_n1.split(">")[0]
    assert "3 conceptos · 1 ya es partida" in elemento(conceptos_n1, "[data-cuantos]")
    assert [c.split('"')[1] for c in re.findall(r'data-opcion="\d+"', conceptos_n1)] == [
        str(_pk(muros, concepto_del_muro(1, 1, cual))) for cual in (CIMBRA, MALLA, CONCRETO)
    ]
    # La cimbra y el concreto se eligen; la malla ya es partida. Ninguno es de «MURO N2».
    assert _casillas(conceptos_n1) == [
        str(_pk(muros, concepto_del_muro(1, 1, cual))) for cual in (CIMBRA, CONCRETO)
    ]
    assert "Concreto en muro" in conceptos_n1
    assert "3 conceptos" in elemento(n2, "[data-cuantos]")
    assert "ya es partida" not in n2
    assert _casillas(elemento(n2, "[data-conceptos]")) == [
        str(_pk(muros, concepto_del_muro(1, 2, cual))) for cual in (CIMBRA, MALLA, CONCRETO)
    ]


def test_control_de_obra_elige_conceptos_con_la_etiqueta_que_propone_su_agrupador(client, muros):
    client.force_login(_control_de(muros))
    cimbra_n1, concreto_n1, malla_n2 = (
        _pk(muros, concepto_del_muro(1, nivel, cual))
        for nivel, cual in ((1, CIMBRA), (1, CONCRETO), (2, MALLA))
    )

    pantalla = client.get(_url(muros))
    # El mismo texto de concepto en dos muros: el nivel sale del nombre de su agrupador.
    assert _elegido(pantalla, f"etiqueta-renglon-{cimbra_n1}") == "N1"
    assert _elegido(pantalla, f"etiqueta-renglon-{malla_n2}") == "N2"
    respuesta = client.post(
        _url(muros),
        {
            "renglon": [cimbra_n1, concreto_n1, malla_n2],
            f"etiqueta-renglon-{cimbra_n1}": "N1",
            f"etiqueta-renglon-{concreto_n1}": "",
            f"etiqueta-renglon-{malla_n2}": "N2",
        },
        follow=True,
    )

    assert "3 partidas de control elegidas y 6 réplicas en los demás lotes" in respuesta.text
    assert [(p.renglon.opus_id, p.etiqueta) for p in vigente.partidas(muros)][:3] == [
        (concepto_del_muro(1, 1, CIMBRA), "N1"),
        (concepto_del_muro(1, 1, CONCRETO), ""),
        (concepto_del_muro(1, 2, MALLA), "N2"),
    ]
    elegida = elemento(respuesta.text, f"[data-opcion={malla_n2}]")
    assert "etiqueta--partida" in elegida
    assert 'name="quitar"' in elegida


def test_un_concepto_dentro_de_una_partida_no_se_elige_y_dice_por_que(client, muros):
    control = _control_de(muros)
    elegidos = [muro(1, 1), concepto_del_muro(1, 2, MALLA)]
    partidas.elegir(control, muros, [renglon_de_opus(muros, i) for i in elegidos])
    client.force_login(control)
    malla_n1, cimbra_n2 = (
        _pk(muros, concepto_del_muro(1, nivel, cual)) for nivel, cual in ((1, MALLA), (2, CIMBRA))
    )

    pantalla = client.get(_url(muros)).text
    respuesta = client.post(_url(muros), {"renglon": [malla_n1]}, follow=True)

    dentro = elemento(pantalla, f"[data-opcion={malla_n1}]")
    assert _casillas(dentro) == []
    assert (
        "«MURO N1 › Malla electrosoldada en muro» está dentro de la partida «MURO N1»"
        in elemento(dentro, "[data-motivo]")
    )
    # Un agrupador que contiene a un concepto elegido tampoco, y su hermano sí se elige.
    muro_n2 = elemento(pantalla, f"[data-opcion={_pk(muros, muro(1, 2))}]")
    assert _casillas(muro_n2) == []
    assert "«MURO N2» contiene la partida «MURO N2 › Malla electrosoldada en muro»" in elemento(
        muro_n2, "[data-motivo]"
    )
    assert _casillas(elemento(pantalla, f"[data-opcion={cimbra_n2}]")) == [str(cimbra_n2)]
    assert _mensajes(respuesta) == [
        "«MURO N1 › Malla electrosoldada en muro» está dentro de la partida «MURO N1»."
    ]
    assert len(vigente.partidas(muros)) == 6


def _motivo(pantalla, presupuesto, opus_id) -> str:
    """El motivo por el que no se elige el renglón, en su fila."""
    fila = elemento(pantalla, f"[data-opcion={_pk(presupuesto, opus_id)}]")
    return texto(elemento(fila, "[data-motivo]"))


def test_un_agrupador_que_contiene_partidas_las_nombra_con_su_nombre_una_vez_cada_una(
    client, muros
):
    control = _control_de(muros)
    malla = renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))
    partidas.elegir(control, muros, [malla], nombres={malla: "Malla"})
    colado = [renglon_de_opus(muros, concepto_del_muro(1, 1, c)) for c in (CIMBRA, CONCRETO)]
    partidas.juntar(control, muros, colado, "Colado")
    client.force_login(control)

    pantalla = client.get(_url(muros)).text

    # El colado va primero (su cimbra viene antes que la malla) y una sola vez, aunque ocupe dos
    # renglones.
    motivo = _motivo(pantalla, muros, muro(1, 1))
    assert motivo == "«MURO N1» contiene las partidas «MURO N1 › Colado» y «MURO N1 › Malla»"
    assert "Malla electrosoldada en muro" not in motivo
    # Control: el renglón de la malla sí trae su descripción de Opus.
    fila_de_la_malla = elemento(pantalla, f"[data-opcion={malla.pk}]")
    assert "Malla electrosoldada en muro" in fila_de_la_malla


def test_un_concepto_dentro_de_una_partida_con_nombre_corto_la_nombra_con_el(client, muros):
    control = _control_de(muros)
    muro_n1, muro_n2 = (renglon_de_opus(muros, muro(1, nivel)) for nivel in (1, 2))
    partidas.elegir(control, muros, [muro_n1, muro_n2], nombres={muro_n1: "Muro de arranque"})
    client.force_login(control)

    pantalla = client.get(_url(muros)).text

    assert _motivo(pantalla, muros, concepto_del_muro(1, 1, MALLA)) == (
        "«MURO N1 › Malla electrosoldada en muro» está dentro de la partida «Muro de arranque»"
    )
    # Control: sin nombre corto, con su nombre de Opus.
    assert _motivo(pantalla, muros, concepto_del_muro(1, 2, MALLA)) == (
        "«MURO N2 › Malla electrosoldada en muro» está dentro de la partida «MURO N2»"
    )


def test_una_partida_de_agrupador_sin_nombre_corto_se_nombra_con_su_clave_como_en_la_hoja(client):
    presupuesto = prototipo_de_muros(crear_obra(), claves_de_los_muros={2: "M-02"})
    control = _control_de(presupuesto)
    muro_n1, muro_n2 = (renglon_de_opus(presupuesto, muro(1, nivel)) for nivel in (1, 2))
    partidas.elegir(control, presupuesto, [muro_n1, muro_n2])
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text

    # Como `PartidaDeControl.nombre`, lo que muestran la hoja, la requisición y el programa.
    assert PartidaDeControl.objects.get(renglon=muro_n2).nombre == "M-02 MURO N2"
    assert _motivo(pantalla, presupuesto, concepto_del_muro(1, 2, MALLA)) == (
        "«MURO N2 › Malla electrosoldada en muro» está dentro de la partida «M-02 MURO N2»"
    )
    assert _motivo(pantalla, presupuesto, 1000) == (
        "«Entrega de Edificio 1» contiene las partidas «MURO N1» y «M-02 MURO N2»"
    )


def test_los_nombres_de_las_partidas_contenidas_no_consultan_una_por_una(muros):
    control = _control_de(muros)
    malla = renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))
    partidas.elegir(control, muros, [malla], nombres={malla: "Malla"})
    with CaptureQueriesContext(connection) as con_una:
        partidas.rama(muros)
    resto = [concepto_del_muro(1, n, c) for n, c in ((1, CIMBRA), (2, CIMBRA), (2, MALLA))]
    partidas.elegir(
        control,
        muros,
        [renglon_de_opus(muros, c) for c in resto],
        nombres={renglon_de_opus(muros, c): f"Corto {c}" for c in resto},
    )

    with CaptureQueriesContext(connection) as con_cuatro:
        rama = partidas.rama(muros)

    assert len(con_cuatro) == len(con_una)
    # Control: el lote sí las nombra, con sus nombres cortos.
    assert rama.opciones[0].motivo == (
        "«Entrega de Edificio 1» contiene las partidas «MURO N1 › Corto 1101», «MURO N1 ›"
        " Malla», «MURO N2 › Corto 1201» y «MURO N2 › Corto 1202»"
    )


def test_un_agrupador_que_contiene_muchas_partidas_nombra_las_primeras_y_cuenta_las_demas(client):
    presupuesto = prototipo_de_muros(crear_obra(), con_curado_en=(1, 2, 3))
    control = _control_de(presupuesto)
    conceptos = [
        concepto_del_muro(1, nivel, cual)
        for nivel in (1, 2)
        for cual in (CIMBRA, MALLA, CONCRETO, CURADO)
    ]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, c) for c in conceptos])
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text

    assert _motivo(pantalla, presupuesto, 1000) == (
        "«Entrega de Edificio 1» contiene las partidas «MURO N1 › Cimbra de muro», «MURO N1 ›"
        " Malla electrosoldada en muro», «MURO N1 › Concreto en muro», «MURO N1 › Curado de"
        " muro», «MURO N2 › Cimbra de muro» y 3 más"
    )
    # Control: con 4, el «MURO N2» las nombra todas.
    assert _motivo(pantalla, presupuesto, muro(1, 2)) == (
        "«MURO N2» contiene las partidas «MURO N2 › Cimbra de muro», «MURO N2 › Malla"
        " electrosoldada en muro», «MURO N2 › Concreto en muro» y «MURO N2 › Curado de muro»"
    )


def test_quien_solo_ve_presupuestos_ve_los_conceptos_sin_casillas(client, muros):
    residente = crear_usuario("residente")
    asignar(residente, "residente", muros.obra)
    malla_n1 = _pk(muros, concepto_del_muro(1, 1, MALLA))

    client.force_login(_control_de(muros))
    de_control = elemento(client.get(_url(muros)).text, f"[data-opcion={malla_n1}]")
    client.force_login(residente)
    pantalla = client.get(_url(muros)).text

    assert _casillas(de_control) == [str(malla_n1)]
    assert "etiqueta-renglon-" in de_control
    del_residente = elemento(pantalla, f"[data-opcion={malla_n1}]")
    assert "Malla electrosoldada en muro" in del_residente
    assert "3 conceptos" in elemento(
        elemento(pantalla, f"[data-agrupador={_pk(muros, muro(1, 1))}]"), "[data-cuantos]"
    )
    assert 'name="renglon"' not in pantalla
    assert "etiqueta-renglon-" not in pantalla


def test_la_rama_no_muestra_importes_ni_precios_de_los_conceptos(client, muros):
    control = _control_de(muros)
    residente = crear_usuario("residente")
    asignar(residente, "residente", muros.obra)
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    montos = ("97000.00", "133000.00", "215000.00", "445000.00", "133.00", "2150.00")
    client.force_login(control)
    con_montos = client.get(reverse("presupuesto:renglon", args=[muros.pk, _pk(muros, muro(1, 1))]))

    pantallas = [client.get(_url(muros))]
    client.force_login(residente)
    pantallas.append(client.get(_url(muros)))

    assert all(muestra_monto(con_montos, monto) for monto in montos)
    for pantalla in pantallas:
        assert "Malla electrosoldada en muro" in pantalla.text
        assert not any(muestra_monto(pantalla, monto) for monto in montos)


# El nombre corto de una partida (spec #320): se pone, cambia y borra en la rama modelo (o en una
# partida elegida a mano en otro lote) y se replica; en una réplica solo se ve.


def _campos_del_nombre(html) -> list[tuple[str, str]]:
    """(pk de la partida, valor) de los campos del nombre corto en `html`."""
    return re.findall(r'name="nombre-partida-(\d+)" value="([^"]*)"', html)


def _partida(presupuesto, opus_id) -> PartidaDeControl:
    return PartidaDeControl.objects.get(renglon=renglon_de_opus(presupuesto, opus_id))


def test_control_de_obra_pone_cambia_y_borra_el_nombre_corto_en_la_rama_modelo(client, muros):
    control = _control_de(muros)
    elegidos = [concepto_del_muro(1, 1, MALLA), concepto_del_muro(1, 2, MALLA)]
    partidas.elegir(control, muros, [renglon_de_opus(muros, i) for i in elegidos])
    malla_n1, malla_n2 = (_partida(muros, i) for i in elegidos)
    edificio_2 = vigente.lotes(muros)[1]
    client.force_login(control)

    def cortos():
        """El nombre corto de la malla de N1 y los de sus dos réplicas."""
        malla_n1.refresh_from_db()
        replicas = PartidaDeControl.objects.filter(modelo=malla_n1).order_by("pk")
        return [malla_n1.nombre_corto, *(p.nombre_corto for p in replicas)]

    # Antes: un campo vacío por partida, que el lector de pantalla distingue por su agrupador
    # (dos conceptos con el mismo texto).
    pantalla = client.get(_url(muros)).text
    de_la_malla_n1 = elemento(pantalla, f"[data-opcion={malla_n1.renglon_id}]")
    assert _campos_del_nombre(de_la_malla_n1) == [(str(malla_n1.pk), "")]
    assert 'aria-label="Nombre corto de MURO N1 › Malla electrosoldada en muro"' in de_la_malla_n1
    assert 'aria-label="Nombre corto de MURO N2 › Malla electrosoldada en muro"' in elemento(
        pantalla, f"[data-opcion={malla_n2.renglon_id}]"
    )

    # Pone. El formulario manda todos los campos; solo cambió el nombre corto de la malla de N1.
    con_nombre = client.post(
        _url(muros),
        {
            f"nombre-partida-{malla_n1.pk}": "  Malla 6-6 ",
            f"nombre-partida-{malla_n2.pk}": "",
            f"etiqueta-partida-{malla_n1.pk}": "N1",
            f"etiqueta-partida-{malla_n2.pk}": "N2",
        },
        follow=True,
    )
    assert _mensajes(con_nombre) == ["1 nombre corto cambiado y 2 réplicas en los demás lotes."]
    assert cortos() == ["Malla 6-6", "Malla 6-6", "Malla 6-6"]
    assert _campos_del_nombre(
        elemento(con_nombre.text, f"[data-opcion={malla_n1.renglon_id}]")
    ) == [(str(malla_n1.pk), "Malla 6-6")]
    en_el_2 = client.get(_url(muros, lote=edificio_2.pk)).text
    replica = elemento(en_el_2, f"[data-opcion={_pk(muros, concepto_del_muro(2, 1, MALLA))}]")
    assert "Malla 6-6" in elemento(replica, "[data-nombre-corto]")
    assert _campos_del_nombre(en_el_2) == []
    assert "se cambia en la rama modelo" in replica

    # Cambia.
    cambiado = client.post(_url(muros), {f"nombre-partida-{malla_n1.pk}": "Malla"}, follow=True)
    assert _mensajes(cambiado) == ["1 nombre corto cambiado y 2 réplicas en los demás lotes."]
    assert cortos() == ["Malla", "Malla", "Malla"]

    # Borra: vuelve el de Opus.
    borrado = client.post(_url(muros), {f"nombre-partida-{malla_n1.pk}": ""}, follow=True)
    assert _mensajes(borrado) == ["1 nombre corto cambiado y 2 réplicas en los demás lotes."]
    assert cortos() == ["", "", ""]
    assert malla_n1.nombre == "MURO N1 › Malla electrosoldada en muro"


def test_varios_nombres_cortos_se_cuentan_en_plural(client, muros):
    control = _control_de(muros)
    elegidos = [concepto_del_muro(1, 1, MALLA), concepto_del_muro(1, 2, MALLA)]
    partidas.elegir(control, muros, [renglon_de_opus(muros, i) for i in elegidos])
    malla_n1, malla_n2 = (_partida(muros, i) for i in elegidos)
    client.force_login(control)

    respuesta = client.post(
        _url(muros),
        {f"nombre-partida-{malla_n1.pk}": "Malla", f"nombre-partida-{malla_n2.pk}": "Malla 2"},
        follow=True,
    )

    assert _mensajes(respuesta) == ["2 nombres cortos cambiados y 4 réplicas en los demás lotes."]


def test_sin_permiso_de_elegir_no_se_pone_el_nombre_corto(client, muros):
    control = _control_de(muros)
    residente = crear_usuario("residente")
    asignar(residente, "residente", muros.obra)
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    malla = _partida(muros, concepto_del_muro(1, 1, MALLA))

    client.force_login(residente)
    rechazada = client.post(_url(muros), {f"nombre-partida-{malla.pk}": "Fierro"})
    malla.refresh_from_db()
    assert rechazada.status_code == 403
    assert malla.nombre_corto == ""

    # Control: el mismo envío de control de obra sí lo pone.
    client.force_login(control)
    client.post(_url(muros), {f"nombre-partida-{malla.pk}": "Fierro"})
    malla.refresh_from_db()
    assert malla.nombre_corto == "Fierro"


def test_la_raiz_no_se_elige_aunque_el_envio_la_traiga(client):
    # Sin lotes ni partidas: la pantalla no ofrece la raíz, pero un envío armado puede traerla.
    presupuesto = publicar_sintetico(crear_obra()).presupuesto
    control = _control_de(presupuesto)
    client.force_login(control)

    raiz = client.post(_url(presupuesto), {"renglon": [_pk(presupuesto, 1)]}, follow=True)
    assert _mensajes(raiz) == ["«Arboleda sintético» no es un agrupador ni un concepto."]
    assert vigente.partidas(presupuesto) == []

    # Control: el mismo envío con un agrupador sí lo elige.
    muros = client.post(_url(presupuesto), {"renglon": [_pk(presupuesto, 21)]}, follow=True)
    assert _mensajes(muros) == ["1 partida de control elegida."]
    assert [p.renglon.opus_id for p in vigente.partidas(presupuesto)] == [21]


def test_una_partida_elegida_a_mano_en_otro_lote_se_nombra_ahi(client, muros):
    control = _control_de(muros)
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    partidas.nombrar(control, muros, {_partida(muros, concepto_del_muro(1, 1, MALLA)): "Malla"})
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(2, 2, CIMBRA))])
    cimbra_del_2 = _partida(muros, concepto_del_muro(2, 2, CIMBRA))
    replica = _partida(muros, concepto_del_muro(2, 1, MALLA))
    edificio_2 = vigente.lotes(muros)[1]
    client.force_login(control)

    pantalla = client.get(_url(muros, lote=edificio_2.pk)).text
    respuesta = client.post(
        _url(muros, lote=edificio_2.pk),
        {f"nombre-partida-{cimbra_del_2.pk}": "Cimbra del 2"},
        follow=True,
    ).text

    assert cimbra_del_2.modelo_id is None and replica.modelo_id is not None
    assert _campos_del_nombre(pantalla) == [(str(cimbra_del_2.pk), "")]
    assert "Malla" in elemento(
        elemento(pantalla, f"[data-opcion={replica.renglon_id}]"), "[data-nombre-corto]"
    )
    assert "1 nombre corto cambiado." in respuesta
    cimbra_del_2.refresh_from_db()
    assert cimbra_del_2.nombre == "MURO N2 › Cimbra del 2"


def test_el_nombre_corto_de_una_replica_no_se_cambia_desde_la_pantalla(client, muros):
    control = _control_de(muros)
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    replica = _partida(muros, concepto_del_muro(2, 1, MALLA))
    client.force_login(control)

    respuesta = client.post(_url(muros), {f"nombre-partida-{replica.pk}": "Malla"}, follow=True)

    assert (
        "El nombre corto de «MURO N1 › Malla electrosoldada en muro · Entrega de Edificio 2» se"
        " cambia en la rama modelo" in respuesta.text
    )
    assert not PartidaDeControl.objects.filter(nombre_corto="Malla").exists()


def test_quien_solo_ve_presupuestos_ve_el_nombre_corto_sin_campo(client, muros):
    control = _control_de(muros)
    residente = crear_usuario("residente")
    asignar(residente, "residente", muros.obra)
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    malla = _partida(muros, concepto_del_muro(1, 1, MALLA))
    partidas.nombrar(control, muros, {malla: "Malla 6-6"})

    client.force_login(control)
    de_control = elemento(client.get(_url(muros)).text, f"[data-opcion={malla.renglon_id}]")
    client.force_login(residente)
    pantalla = client.get(_url(muros)).text

    assert _campos_del_nombre(de_control) == [(str(malla.pk), "Malla 6-6")]
    assert "Malla 6-6" in elemento(
        elemento(pantalla, f"[data-opcion={malla.renglon_id}]"), "[data-nombre-corto]"
    )
    assert "nombre-partida-" not in pantalla


def test_el_campo_de_la_etiqueta_de_un_concepto_se_nombra_con_su_agrupador(client, muros):
    client.force_login(_control_de(muros))
    cimbra_n1, cimbra_n2 = (_pk(muros, concepto_del_muro(1, nivel, CIMBRA)) for nivel in (1, 2))

    pantalla = client.get(_url(muros)).text

    assert 'aria-label="Nivel de MURO N1 › Cimbra de muro"' in elemento(
        pantalla, f"[data-opcion={cimbra_n1}]"
    )
    assert 'aria-label="Nivel de MURO N2 › Cimbra de muro"' in elemento(
        pantalla, f"[data-opcion={cimbra_n2}]"
    )
    # Un agrupador se nombra como hoy, solo con su descripción.
    assert 'aria-label="Nivel de MURO N1"' in elemento(
        pantalla, f"[data-opcion={_pk(muros, muro(1, 1))}]"
    )


# Los pendientes (spec #329): los conceptos sin partida por lote › agrupador, cada lote plegado
# con su cuenta y cada agrupador con su liga a la fila de la rama; las partidas retiradas, las
# que salieron de la rama modelo y las anidadas, con su lote y su etiqueta. Sin montos.


def _nodo(presupuesto, opus_id):
    arbol = versiones.arbol_de(versiones.vigente_de(presupuesto))
    return arbol.nodo(renglon_de_opus(presupuesto, opus_id))


def _sin_partida(html) -> list[str]:
    """Los pk de los conceptos sin partida de `html`, en orden."""
    return re.findall(r'data-concepto-sin-partida="(\d+)"', html)


def test_los_pendientes_listan_los_conceptos_sin_partida_por_lote_y_agrupador(client, muros):
    control = _control_de(muros)
    edificio_1, edificio_2, edificio_3 = vigente.lotes(muros)
    # La malla de «MURO N1» en la rama modelo (y sus réplicas); en el Edificio 3, además, la
    # cimbra de «MURO N2», solo ahí.
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(3, 2, CIMBRA))])
    client.force_login(control)

    pantalla = client.get(_url(muros)).text

    pendientes = elemento(pantalla, "[data-pendientes]")
    assert "14 conceptos sin partida" in elemento(pendientes, "[data-resumen]")
    lotes = elementos(pendientes, "[data-lote-sin-partida]")
    assert [re.search(r'data-lote-sin-partida="(\d+)"', lote).group(1) for lote in lotes] == [
        str(edificio_1.pk),
        str(edificio_2.pk),
        str(edificio_3.pk),
    ]
    for lote, cuantos in zip(lotes, (5, 5, 4), strict=True):
        assert " open" not in lote.split(">")[0]  # Plegado.
        assert f"{cuantos} conceptos sin partida" in elemento(lote, "[data-cuenta-del-lote]")
    del_3 = lotes[2]
    assert "Entrega de Edificio 3" in del_3.split("</summary>")[0]
    n1, n2 = elementos(del_3, "[data-agrupador-sin-partida]")
    assert "MURO N1" in elemento(n1, "[data-banda]") and "2" in elemento(n1, "[data-cuenta]")
    assert _sin_partida(n1) == [
        str(_pk(muros, concepto_del_muro(3, 1, cual))) for cual in (CIMBRA, CONCRETO)
    ]
    assert "MURO N2" in elemento(n2, "[data-banda]")
    assert _sin_partida(n2) == [
        str(_pk(muros, concepto_del_muro(3, 2, cual))) for cual in (MALLA, CONCRETO)
    ]
    concreto = _nodo(muros, concepto_del_muro(3, 2, CONCRETO))
    fila = elemento(n2, f"[data-concepto-sin-partida={concreto.renglon_id}]")
    assert all(dato in fila for dato in (concreto.clave, "Concreto en muro", concreto.unidad))
    # Los otros lotes tienen sus propios muros: la cimbra del N2 del Edificio 1 sí falta.
    assert str(_pk(muros, concepto_del_muro(1, 2, CIMBRA))) in _sin_partida(lotes[0])
    assert str(_pk(muros, concepto_del_muro(1, 2, CIMBRA))) not in _sin_partida(del_3)


def _solo_retira_una_partida(obra, control):
    """Los cuatro muros del prototipo de tres edificios, elegidos y replicados (ningún concepto
    sin partida), tras una versión que solo le quita al Edificio 3 su «Muro N3». Devuelve el
    presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    publicar_sintetico(obra, con_edificios(3, formas={3: ("PB", "N1", "N2")}))
    return presupuesto


def test_sin_conceptos_sin_partida_los_pendientes_no_dicen_cero(client):
    presupuesto, _ = con_control_de_obra(client, _solo_retira_una_partida)

    pantalla = client.get(_url(presupuesto)).text

    pendientes = elemento(pantalla, "[data-pendientes]")
    assert elementos(pendientes, "[data-resumen]") == []
    assert "0 conceptos sin partida" not in pantalla
    # Control: «Por revisar» abre con lo que sí hay, la partida retirada.
    assert "1 partida retirada: ya no está en la versión vigente." in elemento(
        pendientes, "[data-cuantas-retiradas]"
    )


def test_cada_agrupador_de_pendientes_lleva_a_su_fila_en_la_rama(client, muros):
    control = _control_de(muros)
    partidas.elegir(control, muros, [renglon_de_opus(muros, concepto_del_muro(1, 1, MALLA))])
    edificio_3 = vigente.lotes(muros)[2]
    n2_del_3 = _pk(muros, muro(3, 2))
    client.force_login(control)

    pantalla = client.get(_url(muros)).text

    banda = elemento(pantalla, f"[data-agrupador-sin-partida={n2_del_3}]")
    enlace = f"{_url(muros, lote=edificio_3.pk)}#rama-agrupador-{n2_del_3}"
    assert f'href="{enlace}"' in elemento(banda, "[data-enlace]")
    rama = client.get(_url(muros, lote=edificio_3.pk)).text
    fila = elemento(rama, f"#rama-agrupador-{n2_del_3}")
    assert f'data-agrupador="{n2_del_3}"' in fila.split(">")[0]
    assert f'name="renglon" value="{n2_del_3}"' in fila


def test_sin_lotes_los_pendientes_se_agrupan_por_agrupador_bajo_sin_partida(client):
    presupuesto = publicar_sintetico(crear_obra(), con_muros_de_conceptos(2)).presupuesto
    control = _control_de(presupuesto)
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, concepto_del_muro(1, 1, MALLA))]
    )
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text

    pendientes = elemento(pantalla, "[data-pendientes]")
    assert "11 conceptos sin partida" in elemento(pendientes, "[data-resumen]")
    (todos,) = elementos(pendientes, "[data-lote-sin-partida]")
    assert "Sin partida" in todos.split("</summary>")[0]
    assert "Fuera de los lotes" not in pantalla
    agrupadores = elementos(todos, "[data-agrupador-sin-partida]")
    assert [re.search(r'data-agrupador-sin-partida="(\d+)"', a).group(1) for a in agrupadores] == [
        str(_pk(presupuesto, muro(edificio, nivel))) for edificio in (1, 2) for nivel in (1, 2)
    ]
    n1_del_1, n1_del_2 = agrupadores[0], agrupadores[2]
    # El mismo «MURO N1» en dos áreas: la banda dice de cuál.
    assert "Entrega de Edificio 1 › MURO N1" in elemento(n1_del_1, "[data-banda]")
    assert "Entrega de Edificio 2 › MURO N1" in elemento(n1_del_2, "[data-banda]")
    assert "2" in elemento(n1_del_1, "[data-cuenta]") and "3" in elemento(n1_del_2, "[data-cuenta]")
    pk = _pk(presupuesto, muro(1, 1))
    assert f'href="{_url(presupuesto)}#rama-agrupador-{pk}"' in elemento(n1_del_1, "[data-enlace]")


def test_los_pendientes_no_muestran_importes(client, muros):
    control = _control_de(muros)
    client.force_login(control)
    montos = ("97000.00", "133000.00", "215000.00", "445000.00", "97.00", "2150.00")
    con_montos = client.get(reverse("presupuesto:renglon", args=[muros.pk, _pk(muros, muro(1, 1))]))

    pendientes = elemento(client.get(_url(muros)).text, "[data-pendientes]")

    assert all(muestra_monto(con_montos, monto) for monto in montos)
    assert "Concreto en muro" in pendientes
    assert not any(muestra_monto(pendientes, monto) for monto in montos)


def test_los_pendientes_no_llegan_a_la_plantilla_con_montos(client, muros):
    """README, Convenciones: los montos que el usuario no debe ver no se pasan a la plantilla.
    Ni el nodo (con su `.total`) ni un `importe` viajan en lo que pinta los pendientes."""
    client.force_login(_control_de(muros))

    sin_partida = client.get(_url(muros)).context["sin_partida"]

    agrupadores = [a for del_lote in sin_partida for a in del_lote["agrupadores"]]
    conceptos = [c for a in agrupadores for c in a["conceptos"]]
    assert any(c["descripcion"] == "Concreto en muro" for c in conceptos)
    for cosa in [*sin_partida, *agrupadores]:
        assert "importe" not in cosa
    for concepto in conceptos:
        assert concepto["total"] is None
        assert concepto["precio_unitario"] is None
        assert not any(hasattr(valor, "total") for valor in concepto.values())


def test_las_partidas_retiradas_se_listan_con_su_lote_y_su_etiqueta(client, presupuesto, control):
    muros = renglon_de_opus(presupuesto, 21)
    partidas.elegir(control, presupuesto, [muros], {muros.pk: "N1"})
    # Edificio 3 pierde «Muros» (31): su réplica queda retirada.
    publicar_sintetico(presupuesto.obra, modificado_en_opus())
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text
    retiradas = elemento(pantalla, "[data-retiradas]")

    (fila,) = elementos(retiradas, "[data-partida]")
    retirada = PartidaDeControl.objects.get(renglon__opus_id=31)
    assert f'data-partida="{retirada.pk}"' in fila.split(">")[0]
    assert "Muros" in fila
    assert "Entrega de Edificio 3 · N1" in elemento(fila, "[data-ubicacion]")
    assert "Entrega de Edificio 1" not in retiradas
    assert "1 partida retirada: ya no está en la versión vigente." in elemento(
        pantalla, "[data-cuantas-retiradas]"
    )


def test_lo_fuera_de_los_lotes_va_al_final_aunque_en_el_arbol_salga_primero(client):
    """El concepto fuera de los lotes está antes del primer lote en el árbol: en los pendientes
    sale después de todos los lotes, como «Fuera de los lotes»."""
    presupuesto = publicar_sintetico(
        crear_obra(), con_un_concepto_fuera_de_los_lotes(), nivel_de_lotificacion=2
    ).presupuesto
    client.force_login(_control_de(presupuesto))

    pendientes = elemento(client.get(_url(presupuesto)).text, "[data-pendientes]")

    lotes = elementos(pendientes, "[data-lote-sin-partida]")
    marcas = [re.search(r'data-lote-sin-partida="([^"]*)"', lote).group(1) for lote in lotes]
    assert marcas == [str(lote.pk) for lote in vigente.lotes(presupuesto)] + [""]
    assert "Fuera de los lotes" in lotes[-1].split("</summary>")[0]
    assert f'data-concepto-sin-partida="{_pk(presupuesto, FUERA_DE_LOS_LOTES)}"' in lotes[-1]


# Elegir de una vez los conceptos sin partida, en la rama modelo o sin lotes, con una ventana
# emergente que confirma cuántas partidas crea.

_DE_UNA_VEZ = {"conceptos_sin_partida": ""}


def test_control_de_obra_elige_de_una_vez_los_conceptos_sin_partida_en_la_rama_modelo(client):
    # Ya es partida el «MURO N2»: faltan los tres conceptos del «MURO N1». Los de los Edificios 2
    # y 3 no tienen malla: esas réplicas no casan y se nombran.
    presupuesto = prototipo_de_muros(crear_obra(), sin_malla_en=(2, 3))
    control = _control_de(presupuesto)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, muro(1, 2))])
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text
    respuesta = client.post(_url(presupuesto), _DE_UNA_VEZ, follow=True)

    de_una_vez = elemento(pantalla, "[data-conceptos-sin-partida]")
    assert "Elegir los 3 conceptos sin partida, con sus réplicas en los otros 2 lotes" in de_una_vez
    assert 'popovertarget="elegir-sin-partida"' in de_una_vez
    # El envío vive en la ventana emergente, con lo que va a crear.
    emergente = elemento(pantalla, "#elegir-sin-partida")
    assert "popover" in emergente.split(">")[0]
    assert "Se crearán 3 partidas de control, con sus réplicas en los otros 2 lotes." in (
        elemento(emergente, "[data-confirmacion]")
    )
    assert 'name="conceptos_sin_partida"' in emergente
    malla = "«MURO N1 › Malla electrosoldada en muro»"
    assert _mensajes(respuesta) == [
        "3 partidas de control elegidas y 4 réplicas en los demás lotes.",
        f"No casaron: {malla} en «Entrega de Edificio 2»; {malla} en «Entrega de Edificio 3»."
        " Lo que haga falta se elige a mano en esos lotes.",
    ]
    assert len(vigente.partidas(presupuesto)) == 3 + 7
    assert "data-conceptos-sin-partida" not in respuesta.text


def test_con_muchas_replicas_que_no_casan_solo_se_cuentan(client):
    # El Edificio 1 trae un cuarto concepto en cada muro (el curado) que los otros 3 no tienen:
    # 6 réplicas no casan, en 3 lotes.
    presupuesto = prototipo_de_muros(crear_obra(), edificios=4, con_curado_en=(1,))
    client.force_login(_control_de(presupuesto))

    respuesta = client.post(_url(presupuesto), _DE_UNA_VEZ, follow=True)

    assert _mensajes(respuesta) == [
        "8 partidas de control elegidas y 18 réplicas en los demás lotes.",
        "No casaron 6 réplicas, en 3 lotes. Lo que haga falta se elige a mano en esos lotes.",
        "4 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en"
        " cada uno.",
    ]


def test_las_replicas_que_no_casan_se_nombran_en_el_orden_del_arbol(client):
    # La primera versión trae los edificios 1 y 3; la segunda agrega el 2 entre ellos: su lote
    # es el más nuevo, pero en el árbol va antes que el 3. Ni el 2 ni el 3 tienen «Muro N1».
    obra = crear_obra()
    sin_n1 = ("PB", "N2", "N3")
    publicar_sintetico(
        obra, con_edificios(3, sin=(2,), formas={3: sin_n1}), nivel_de_lotificacion=2
    )
    presupuesto = publicar_sintetico(obra, con_edificios(3, formas={2: sin_n1, 3: sin_n1}))
    presupuesto = presupuesto.presupuesto
    client.force_login(_control_de(presupuesto))

    respuesta = client.post(_url(presupuesto), _DE_UNA_VEZ, follow=True)

    # Lo último es el aviso de las viviendas, por los primeros niveles del prototipo.
    (_, no_casaron, _) = _mensajes(respuesta)
    assert no_casaron.startswith("No casaron: ")
    assert re.findall(r"en «([^»]+)»", no_casaron) == [
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]


def test_un_solo_concepto_sin_partida_se_dice_en_singular(client):
    # Ya son partida todos los del Edificio 1 menos la malla del «MURO N1», que el Edificio 2 no
    # tiene.
    presupuesto = prototipo_de_muros(crear_obra(), edificios=2, sin_malla_en=(2,))
    control = _control_de(presupuesto)
    elegidos = [concepto_del_muro(1, 1, CIMBRA), concepto_del_muro(1, 1, CONCRETO), muro(1, 2)]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in elegidos])
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text
    respuesta = client.post(_url(presupuesto), _DE_UNA_VEZ, follow=True)

    assert "Elegir el concepto sin partida, con su réplica en el otro lote" in elemento(
        pantalla, "[data-conceptos-sin-partida]"
    )
    assert "Se creará 1 partida de control, con su réplica en el otro lote." in elemento(
        pantalla, "[data-confirmacion]"
    )
    assert _mensajes(respuesta) == [
        "1 partida de control elegida.",
        "No casó: «MURO N1 › Malla electrosoldada en muro» en «Entrega de Edificio 2»."
        " Lo que haga falta se elige a mano en ese lote.",
    ]


def test_se_eligen_en_el_lote_que_se_ve_mientras_no_hay_rama_modelo_y_despues_solo_en_ella(
    client, muros
):
    edificio_2, edificio_3 = vigente.lotes(muros)[1:]
    client.force_login(_control_de(muros))

    # Sin rama modelo, el Edificio 2 se ve como rama modelo y lo queda.
    elegidas = client.post(_url(muros, lote=edificio_2.pk), _DE_UNA_VEZ, follow=True)
    muros.refresh_from_db()
    rechazo = client.post(_url(muros, lote=edificio_3.pk), _DE_UNA_VEZ, follow=True)

    assert muros.rama_modelo == edificio_2
    assert _mensajes(elegidas) == [
        "6 partidas de control elegidas y 12 réplicas en los demás lotes.",
        "3 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en"
        " cada uno.",
    ]
    assert _mensajes(rechazo) == [
        "Los conceptos sin partida se eligen de una vez solo en la rama modelo, no en "
        "«Entrega de Edificio 3»."
    ]
    assert len(vigente.partidas(muros)) == 18


def test_elegir_de_una_vez_no_se_ofrece_en_otro_lote_ni_a_quien_solo_ve(client, muros):
    residente = crear_usuario("residente")
    asignar(residente, "residente", muros.obra)
    edificio_2 = vigente.lotes(muros)[1]
    control = _control_de(muros)
    # El «MURO N2» del Edificio 1 lo deja de rama modelo; faltan los tres conceptos del «MURO N1».
    partidas.elegir(control, muros, [renglon_de_opus(muros, muro(1, 2))])

    client.force_login(control)
    en_la_modelo = client.get(_url(muros)).text
    en_otro_lote = client.get(_url(muros, lote=edificio_2.pk)).text
    client.force_login(residente)
    del_residente = client.get(_url(muros)).text
    rechazo = client.post(_url(muros), _DE_UNA_VEZ)

    assert "Elegir los 3 conceptos sin partida" in elemento(
        en_la_modelo, "[data-conceptos-sin-partida]"
    )
    assert "Entrega de Edificio 2</h2>" in elemento(en_otro_lote, "[data-rama]")
    assert "data-conceptos-sin-partida" not in en_otro_lote
    assert "Concreto en muro" in elemento(del_residente, "[data-rama]")
    assert "data-conceptos-sin-partida" not in del_residente
    assert rechazo.status_code == 403
    assert len(vigente.partidas(muros)) == 3


def test_sin_lotes_se_eligen_de_una_vez_los_conceptos_de_todo_el_arbol(client):
    presupuesto = publicar_sintetico(crear_obra(), con_muros_de_conceptos(2)).presupuesto
    client.force_login(_control_de(presupuesto))

    pantalla = client.get(_url(presupuesto)).text
    respuesta = client.post(_url(presupuesto), _DE_UNA_VEZ, follow=True)

    assert "Elegir los 12 conceptos sin partida" in elemento(
        pantalla, "[data-conceptos-sin-partida]"
    )
    assert "réplica" not in elemento(pantalla, "[data-conceptos-sin-partida]")
    assert _mensajes(respuesta) == ["12 partidas de control elegidas."]
