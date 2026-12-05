"""Pantallas del avance (#194), pensadas para el celular del residente: el lote con sus partidas
agrupadas por etiqueta de ubicación; tocar un paso marca la partida, y las marcadas se mandan
juntas con sus fotos."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from avance import capturas, porcentajes, saldo_inicial
from avance.tests.utiles import alcance_falso, edificio_1_con_diez, el_maistro
from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    CONTRALIGAS,
    EXCAVACION,
    LOSA_PLANA,
    MALLA,
    concepto_de_la_cimentacion,
    concepto_del_muro,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto
from tests.fotos import subida_por_la_pantalla
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db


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


@pytest.fixture
def diez(obra, control):
    """Las diez partidas del Edificio 1, en el orden del árbol: Cimentación, Muros, Muro PB,
    Losa PB, Escalera PB, Muro N1, Losa N1, Muro N2, Losa N2, Pintura."""
    return edificio_1_con_diez(obra, control)


def _url_del_lote(partida):
    return reverse("avance:lote", args=[partida.presupuesto.pk, partida.lote_id])


def _en_orden(html: str, *textos: str) -> bool:
    posiciones = [html.find(texto) for texto in textos]
    return -1 not in posiciones and posiciones == sorted(posiciones)


def test_el_lote_muestra_sus_partidas_agrupadas_por_etiqueta_con_su_paso(
    client, residente, diez, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria,
        residente,
        diez[0].presupuesto.obra,
        [diez[3]],
        75,
        maistro=el_maistro(diez[0].presupuesto.obra),
    )
    client.force_login(residente)

    respuesta = client.get(_url_del_lote(diez[0]))

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert "Entrega de Edificio 1" in html
    titulos = re.findall(r"<h2[^>]*><span>(.*?)</span>", html)
    # Lo sin etiqueta va al final, aunque en el árbol del lote salga primero (Cimentación).
    assert titulos[:4] == ["PB", "N1", "N2", "Todo el edificio"]
    assert _en_orden(html, "Muro PB", "Losa PB", "Muro N1", "Cimentación", "Muros", "Pintura")
    # Losa PB está en 75: su botón de 75 es el actual.
    assert re.search(rf'value="{diez[3].pk}:75"[^>]*aria-pressed="true"', html)
    assert "<script>" not in html  # CSP: nada en línea


def test_tocar_un_paso_abre_el_formulario_con_esa_partida_marcada_y_no_guarda(
    client, obra, residente, diez
):
    client.force_login(residente)
    url = _url_del_lote(diez[0])

    respuesta = client.post(
        url,
        {"tocar": f"{diez[1].pk}:50", "partida": [diez[4].pk], "maistro": el_maistro(obra).pk},
    )

    assert respuesta.status_code == 200
    formulario = elemento(respuesta.content.decode(), "[data-captura-en-masa]")
    assert re.search(r'name="paso" value="50" checked', formulario)
    assert not re.search(r'name="paso" value="(25|75|100)" checked', formulario)
    assert "Sube las fotos y manda" in formulario
    assert re.search(r"data-fotos[^>]*autofocus", formulario)
    renglones = {p.pk: elemento(respuesta.content.decode(), f"#partida-{p.pk}") for p in diez[:5]}
    marcadas = [pk for pk, html in renglones.items() if re.search(r"\bchecked\b", html)]
    assert marcadas == [diez[1].pk, diez[4].pk]  # la tocada y la que ya estaba marcada
    assert set(capturas.pasos(diez).values()) == {0}


def test_tocar_un_paso_con_fotos_ya_subidas_tampoco_guarda(
    client, obra, residente, diez, archivos_en_memoria
):
    client.force_login(residente)
    url = _url_del_lote(diez[0])
    ficha = foto_de_avance(archivos_en_memoria, obra)

    respuesta = client.post(
        url, {"tocar": f"{diez[1].pk}:50", "foto": [ficha], "maistro": el_maistro(obra).pk}
    )

    assert respuesta.status_code == 200
    assert set(capturas.pasos(diez).values()) == {0}
    formulario = elemento(respuesta.content.decode(), "[data-captura-en-masa]")
    assert f'name="foto" value="{ficha}"' in elemento(formulario, "[data-vistas]")
    # Control positivo: la misma foto, mandada con la partida marcada, sí captura.
    client.post(
        url,
        {"partida": [diez[1].pk], "paso": "50", "foto": [ficha], "maistro": el_maistro(obra).pk},
    )
    assert capturas.pasos(diez[:2]) == {
        (diez[0].pk, diez[0].lote_id): 0,
        (diez[1].pk, diez[1].lote_id): 50,
    }


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def test_las_marcadas_van_al_mismo_paso_y_el_motivo_se_pide_una_vez_para_las_que_bajan(
    client, obra, residente, diez, archivos_en_memoria
):
    capturar_con_foto(archivos_en_memoria, residente, obra, diez[:2], 75, maistro=el_maistro(obra))
    client.force_login(residente)
    url = _url_del_lote(diez[0])
    marcadas = {
        "partida": [p.pk for p in diez[:4]],
        "paso": "50",
        "maistro": el_maistro(obra).pk,
        "mandar": "1",
    }

    sin_motivo = client.post(url, marcadas)

    # Vuelve con lo marcado, para escribir el motivo sin marcar todo otra vez.
    html = sin_motivo.content.decode()
    assert "escribe el motivo" in html
    assert re.search(rf'value="{diez[3].pk}"[^>]* checked', html)
    assert not re.search(rf'value="{diez[4].pk}"[^>]* checked', html)
    assert re.search(r'name="paso" value="50" checked', html)
    assert set(capturas.pasos(diez[:4]).values()) == {75, 0}
    sin_foto = client.post(url, {**marcadas, "motivo": "Se demolió"})  # dos suben: piden foto
    assert "foto" in elemento(sin_foto.content.decode(), "[data-rechazo]")
    assert set(capturas.pasos(diez[:4]).values()) == {75, 0}
    foto = foto_de_avance(archivos_en_memoria, obra)
    con_motivo = client.post(url, {**marcadas, "motivo": "Se demolió", "foto": [foto]}, follow=True)
    assert "Avance registrado: 4 partidas al 50 %." in _mensajes(con_motivo)
    assert set(capturas.pasos(diez[:4]).values()) == {50}
    assert [c.motivo for c in capturas.historial(diez[0], diez[0].lote)] == ["Se demolió", ""]
    assert capturas.historial(diez[2], diez[2].lote)[0].motivo == ""  # subió: sin motivo


def test_la_partida_rechaza_subir_sin_foto_y_al_100_con_foto_no_advierte_nada(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = diez[3]
    client.force_login(residente)
    url = reverse("avance:partida", args=[losa.pk])
    datos = {"paso": "100", "maistro": el_maistro(obra).pk}

    sin_foto = client.post(url, datos)

    assert "Subir el paso pide al menos una foto" in elemento(
        sin_foto.content.decode(), "[data-rechazo]"
    )
    assert capturas.pasos([losa]) == {(losa.pk, losa.lote_id): 0}
    ficha = _subir_foto(client, losa, archivos_en_memoria)
    con_foto = client.post(url, {**datos, "foto": [ficha]}, follow=True)
    assert _mensajes(con_foto) == ["Avance registrado: 1 partida al 100 %."]
    assert capturas.pasos([losa]) == {(losa.pk, losa.lote_id): 100}


def test_quien_no_captura_consulta_sin_botones(client, obra, control, diez, archivos_en_memoria):
    losa_pb = diez[3]
    capturar_con_foto(archivos_en_memoria, control, obra, [losa_pb], 75, maistro=el_maistro(obra))
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", obra)
    client.force_login(almacenista)
    url = _url_del_lote(diez[0])

    html = client.get(url).content.decode()

    renglon = elemento(html, f"#partida-{losa_pb.pk}")
    assert "Losa PB" in renglon and "75 %" in renglon
    assert 'name="tocar"' not in html and 'name="partida"' not in html
    assert client.post(url, {"tocar": f"{diez[0].pk}:50"}).status_code == 403
    assert capturas.pasos([diez[0]]) == {(diez[0].pk, diez[0].lote_id): 0}


def test_una_partida_retirada_sigue_visible_con_su_avance_y_sin_botones(
    client, archivos_en_memoria
):
    g = arboleda()
    muros = g.muros(3)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).content.decode()

    _, _, ya_no = html.partition("Ya no son de este lote")
    assert _en_orden(ya_no, "Muros", "50 %", "Retirada")
    assert f'value="{muros.pk}:' not in html
    assert f'value="{g.cimentacion(3).pk}:75"' in html  # la otra sí se captura


def test_un_lote_retirado_se_ve_en_solo_lectura(client, archivos_en_memoria):
    g = arboleda()
    muros = g.muros(3)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del Edificio 3 se va
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).content.decode()

    assert "Lote retirado" in html
    assert _en_orden(html, "Muros", "25 %", "Ahora en Entrega de Edificio 4")
    assert 'name="tocar"' not in html


def test_las_pendientes_tras_una_version_nueva_se_ven_sin_botones(client, archivos_en_memoria):
    g = arboleda()
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(g.residente)

    html = client.get(_url_del_lote(g.muros(1))).content.decode()

    assert html.count("Pendiente para control de obra") == 2  # Muros y la Cimentación que la tiene
    assert 'name="tocar"' not in html
    assert "25 %" in html


def test_un_lote_sin_partidas_dice_que_se_hable_con_control_de_obra(client):
    g = arboleda(con_partidas=False)
    (lote, *_) = vigente.lotes(g.presupuesto)
    client.force_login(g.residente)

    html = client.get(reverse("avance:lote", args=[g.presupuesto.pk, lote.pk])).content.decode()

    assert (
        f"{g.presupuesto.nombre} aún no tiene partidas de control: habla con control de obra"
        in html
    )


def test_la_hoja_no_muestra_importes_ni_a_quien_ve_costos(client):
    g = arboleda()  # «Cimentación» de cada edificio: 13,360.80 en Opus; cada edificio, 17,896.80
    client.force_login(g.direccion)
    assert muestra_monto(
        client.get(
            reverse("presupuesto:renglon", args=[g.presupuesto.pk, g.cimentacion(1).renglon_id])
        ),
        D("13360.80"),
    )

    respuesta = client.get(_url_del_lote(g.cimentacion(1)))

    html = respuesta.content.decode()
    assert respuesta.status_code == 200 and "Avance físico del lote" in html
    assert not muestra_monto(respuesta, D("13360.80"))
    assert not muestra_monto(respuesta, D("17896.80"))
    assert "$" not in html


def test_la_hoja_de_urbanizacion_no_muestra_importes_ni_a_quien_ve_costos(client):
    g = arboleda(nivel_de_lotificacion=None)  # cada edificio es una partida de 17,896.80
    client.force_login(g.direccion)

    respuesta = client.get(reverse("avance:presupuesto", args=[g.presupuesto.pk]))

    html = respuesta.content.decode()
    assert respuesta.status_code == 200 and "Avance físico del presupuesto" in html
    assert not muestra_monto(respuesta, D("17896.80"))
    assert "$" not in html  # ni cuánto importe no cubren las partidas


FOTO = b"\xff\xd8\xff losa terminada"


def _subir_foto(client, partida, archivos_en_memoria, url=None) -> str:
    """Lo que hace static/js/fotos-de-avance.js: pide la subida a la URL del formulario
    (`data-subida`; si no, la de la obra de la partida), sube al bucket y devuelve la ficha."""
    url = url or reverse("avance:subida", args=[partida.presupuesto.obra_id])
    return subida_por_la_pantalla(client, url, archivos_en_memoria, FOTO)


def test_solo_quien_captura_avance_en_la_obra_pide_la_url_para_subir_una_foto(
    client, obra, residente, diez, archivos_en_memoria
):
    almacenista = crear_usuario("almacenista")  # consulta el avance de la obra, no lo captura
    asignar(almacenista, "almacenista", obra)
    url = reverse("avance:subida", args=[obra.pk])
    datos = {"tipo": "image/jpeg", "tamano": len(FOTO)}
    client.force_login(almacenista)
    assert client.get(_url_del_lote(diez[0])).status_code == 200  # sí abre la hoja

    assert client.post(url, datos).status_code == 403

    # Control positivo: el residente, que captura en la obra, sí obtiene su URL firmada.
    client.force_login(residente)
    assert _subir_foto(client, diez[0], archivos_en_memoria)


def test_una_partida_se_captura_con_fotos_y_su_historial_las_muestra(
    client, residente, diez, archivos_en_memoria, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 22, 17, tzinfo=datetime.UTC), tick=False)
    losa = diez[3]
    client.force_login(residente)
    url = reverse("avance:partida", args=[losa.pk])
    formulario = client.get(url).content.decode()
    assert 'type="file"' in formulario and "multiple" in formulario
    assert _en_orden(formulario, "js/subir-foto.js", "js/fotos-de-avance.js")
    assert "<script>" not in formulario  # CSP: nada en línea
    fichas = [_subir_foto(client, losa, archivos_en_memoria) for _ in range(2)]

    maistro = el_maistro(losa.presupuesto.obra).pk
    respuesta = client.post(
        url,
        {"paso": "100", "comentario": "Colada completa", "foto": fichas, "maistro": maistro},
        follow=True,
    )

    assert "Avance registrado: 1 partida al 100 %." in _mensajes(respuesta)
    assert not any("sin foto" in m for m in _mensajes(respuesta))
    html = respuesta.content.decode()
    _, _, historial = html.partition("<h2>Historial</h2>")
    assert _en_orden(historial, "22/10/2026", "residente", "100 %", "Colada completa")
    assert historial.count('src="https://bucket.prueba/') == 2


def test_bajar_una_partida_sin_motivo_vuelve_al_formulario_con_sus_fotos(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = diez[3]
    capturar_con_foto(archivos_en_memoria, residente, obra, [losa], 75, maistro=el_maistro(obra))
    client.force_login(residente)
    url = reverse("avance:partida", args=[losa.pk])
    ficha = _subir_foto(client, losa, archivos_en_memoria)

    respuesta = client.post(url, {"paso": "50", "foto": [ficha]})

    html = respuesta.content.decode()
    assert respuesta.status_code == 200 and "escribe el motivo" in html
    subidas = elemento(html, "[data-vistas]")
    assert f'value="{ficha}"' in subidas and 'src="https://bucket.prueba/' in subidas
    assert capturas.pasos([losa]) == {(losa.pk, losa.lote_id): 75}


def _historial(client, partida) -> str:
    html = client.get(reverse("avance:partida", args=[partida.pk])).content.decode()
    return elemento(html, "[data-historial]")


def test_la_hoja_del_lote_captura_en_masa_con_fotos_que_quedan_en_cada_partida_marcada(
    client, obra, residente, diez, archivos_en_memoria
):
    marcadas, sin_marcar = diez[2:5], diez[5]
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [sin_marcar], 25, maistro=el_maistro(obra)
    )
    client.force_login(residente)
    url = _url_del_lote(diez[0])
    hoja = client.get(url).content.decode()
    formulario = elemento(hoja, "[data-captura-en-masa]")
    assert 'type="file"' in formulario and "multiple" in formulario
    assert _en_orden(hoja, "js/subir-foto.js", "js/fotos-de-avance.js")
    subida = re.search(r'data-subida="([^"]+)"', hoja).group(1)
    fichas = [_subir_foto(client, diez[0], archivos_en_memoria, subida) for _ in range(2)]

    respuesta = client.post(
        url,
        {
            "partida": [p.pk for p in marcadas],
            "paso": "75",
            "foto": fichas,
            "maistro": el_maistro(obra).pk,
            "mandar": "1",
        },
        follow=True,
    )

    assert "Avance registrado: 3 partidas al 75 %." in _mensajes(respuesta)
    for partida in marcadas:
        assert _historial(client, partida).count('src="https://bucket.prueba/') == 2
    # La no marcada solo tiene la foto de su propia captura.
    assert _historial(client, sin_marcar).count('src="https://bucket.prueba/') == 1


def test_la_hoja_confirma_una_ficha_vieja_por_partida_y_rechaza_una_de_otra_obra(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = diez[3]
    vieja = archivos.subida(
        f"fotos/avance/obra-{obra.pk}/partida-{losa.pk}/", "image/jpeg", len(FOTO)
    )
    archivos_en_memoria.subir(vieja.url, FOTO, vieja.cabeceras)
    de_otra_obra = foto_de_avance(archivos_en_memoria, crear_obra("Otra obra"))
    client.force_login(residente)
    url = _url_del_lote(diez[0])
    datos = {"partida": [losa.pk], "paso": "50", "maistro": el_maistro(obra).pk, "mandar": "1"}

    rechazo = client.post(url, {**datos, "foto": [de_otra_obra]})
    assert "no es válida" in elemento(rechazo.content.decode(), "[data-rechazo]")
    assert capturas.pasos([losa]) == {(losa.pk, losa.lote_id): 0}

    client.post(url, {**datos, "foto": [vieja.ficha]})
    (captura,) = capturas.historial(losa, losa.lote)
    assert [f.clave for f in captura.fotos.all()] == [archivos.confirmar(vieja.ficha, "fotos/")]


def test_la_hoja_calcula_sus_porcentajes_solo_cuando_los_va_a_pintar(
    client, obra, residente, diez, archivos_en_memoria, monkeypatch
):
    """Muro, Losa y Escalera de PB y Muro y Losa de N1 pesan 113.40 cada una, de los 18,804 del
    lote: las cifras del lote, de PB y de N1 son distintas, y las dos primeras cambian al capturar.
    """
    muro_pb, losa_pb, escalera_pb, muro_n1, losa_n1 = diez[2:7]
    chuy = el_maistro(obra)
    capturar_con_foto(archivos_en_memoria, residente, obra, [muro_pb, losa_pb], 100, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, residente, obra, [muro_n1], 50, maistro=chuy)
    calculos = []
    original = porcentajes.de_la_hoja

    def contado(la_hoja):
        calculos.append(la_hoja)
        return original(la_hoja)

    monkeypatch.setattr(porcentajes, "de_la_hoja", contado)
    client.force_login(residente)
    url = _url_del_lote(diez[0])

    def cifras(html: str) -> tuple[str, str, str]:
        del_lote = re.search(r">([\d.]+ %)<", elemento(html, "[data-avance-fisico]")).group(1)
        del_grupo = [
            re.sub(r"<[^>]+>", "", elemento(elemento(html, selector), "[data-avance-del-grupo]"))
            for selector in ("[data-grupo=PB]", "[data-grupo=N1]")
        ]
        return (del_lote, *del_grupo)

    # Un GET los pinta.
    assert cifras(client.get(url).text) == ("1.5 %", "66.7 %", "25 %")
    assert len(calculos) == 1

    # Un POST válido redirige: no los calcula, y sí captura.
    calculos.clear()
    valido = client.post(
        url,
        {
            "partida": [escalera_pb.pk],
            "paso": "100",
            "foto": [foto_de_avance(archivos_en_memoria, obra)],
            "maistro": chuy.pk,
            "mandar": "1",
        },
    )
    assert valido.status_code == 302
    assert calculos == []
    assert capturas.pasos([escalera_pb]) == {(escalera_pb.pk, escalera_pb.lote_id): 100}

    # Un POST con error vuelve a pintar la hoja, con las cifras de hoy.
    con_error = client.post(
        url, {"partida": [losa_n1.pk], "paso": "50", "maistro": chuy.pk, "mandar": "1"}
    )
    assert con_error.status_code == 200
    assert "pide al menos una foto" in elemento(con_error.text, "[data-rechazo]")
    assert cifras(con_error.text) == ("2.1 %", "100 %", "25 %")
    assert len(calculos) == 1


def test_las_fotos_de_una_hoja_que_vuelve_con_errores_se_vuelven_a_pintar(
    client, obra, residente, diez, archivos_en_memoria
):
    client.force_login(residente)
    url = _url_del_lote(diez[0])
    ficha = _subir_foto(client, diez[0], archivos_en_memoria)

    respuesta = client.post(url, {"paso": "50", "foto": [ficha], "mandar": "1"})  # sin marcar

    formulario = elemento(respuesta.content.decode(), "[data-captura-en-masa]")
    assert f'value="{ficha}"' in formulario and 'src="https://bucket.prueba/' in formulario


def test_el_historial_de_una_partida_en_un_lote_que_ya_no_es_suyo_es_de_consulta(
    client, archivos_en_memoria
):
    g = arboleda()
    muros = g.muros(3)
    capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [muros],
        25,
        comentario="Antes del cambio",
        maistro=el_maistro(g.obra),
    )
    lote_viejo = muros.lote
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())
    client.force_login(g.residente)

    viejo = client.get(reverse("avance:partida", args=[muros.pk]) + f"?lote={lote_viejo.pk}")
    hoy = client.get(reverse("avance:partida", args=[muros.pk]))

    assert "Antes del cambio" in viejo.content.decode()
    assert 'name="paso"' not in viejo.content.decode()
    assert "Antes del cambio" not in hoy.content.decode()  # en el lote nuevo arranca en 0
    assert 'name="paso"' in hoy.content.decode()


def test_la_partida_en_todos_los_lotes_es_de_consulta(client, archivos_en_memoria):
    g = arboleda()
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 75, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)

    respuesta = client.get(reverse("avance:posicion", args=[g.muros(1).pk]))

    html = respuesta.content.decode()
    assert _en_orden(
        html,
        "Entrega de Edificio 1",
        "0 %",
        "Entrega de Edificio 2",
        "75 %",
        "Entrega de Edificio 3",
    )
    assert 'name="paso"' not in html and 'name="tocar"' not in html


def test_la_partida_y_la_posicion_no_muestran_importes_ni_a_quien_ve_costos(client):
    g = arboleda()
    client.force_login(g.direccion)

    for url in (
        reverse("avance:partida", args=[g.cimentacion(1).pk]),
        reverse("avance:posicion", args=[g.cimentacion(1).pk]),
    ):
        respuesta = client.get(url)
        assert respuesta.status_code == 200
        assert not muestra_monto(respuesta, D("13360.80"))


def test_de_la_obra_a_sus_lotes_y_a_la_hoja_desde_la_navegacion(client, archivos_en_memoria):
    g = arboleda()
    capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [g.muros(1), g.cimentacion(1)],
        100,
        maistro=el_maistro(g.obra),
    )
    client.force_login(g.residente)

    obra = client.get(reverse("avance:obra", args=[g.obra.pk])).content.decode()
    presupuesto = client.get(reverse("avance:presupuesto", args=[g.presupuesto.pk]))

    assert reverse("avance:obra", args=[g.obra.pk]) in obra  # en la navegación de la obra
    assert reverse("avance:presupuesto", args=[g.presupuesto.pk]) in obra
    html = presupuesto.content.decode()
    assert _en_orden(html, "Entrega de Edificio 1", "2 de 2 al 100 %", "Entrega de Edificio 2")
    assert reverse("avance:lote", args=[g.presupuesto.pk, g.muros(2).lote_id]) in html


def test_en_urbanizacion_la_hoja_es_la_del_presupuesto(client, archivos_en_memoria):
    # Los edificios son partidas; su área propuesta, el agrupador del que cuelgan.
    g = arboleda(nivel_de_lotificacion=None)
    (edificio, *_) = vigente.partidas(g.presupuesto)
    client.force_login(g.residente)
    url = reverse("avance:presupuesto", args=[g.presupuesto.pk])

    html = client.get(url).content.decode()
    subida = re.search(r'data-subida="([^"]+)"', html).group(1)
    client.post(
        url,
        {
            "partida": [edificio.pk],
            "paso": "25",
            "foto": [_subir_foto(client, edificio, archivos_en_memoria, subida)],
            "maistro": el_maistro(g.obra).pk,
            "mandar": "1",
        },
    )

    assert (
        re.search(r"<h2[^>]*><span>Vivienda vertical</span>", html)
        and f'value="{edificio.pk}:25"' in html
    )
    assert capturas.pasos([(edificio, None)]) == {(edificio.pk, None): 25}


def test_sin_permisos_en_la_obra_no_se_ve(client, diez):
    client.force_login(crear_usuario("de-otra-obra"))

    assert client.get(_url_del_lote(diez[0])).status_code == 403


# El maistro mayor en las pantallas de captura (#233): uno para toda la hoja, con el último del
# lote propuesto; no aparece en lo de un contratista.

TREINTA = tuple(f"Acabado {n}" for n in range(1, 31))


def _propuesto(html: str):
    """El pk del maistro elegido en el selector, None si no hay elegido, o False sin selector."""
    if 'name="maistro"' not in html:
        return False
    elegido = re.search(r'<option value="(\d+)" selected>', html)
    return int(elegido.group(1)) if elegido else None


def test_la_hoja_de_32_propone_el_ultimo_maistro_del_lote_y_captura_las_32_con_el(
    client, obra, control, residente, archivos_en_memoria
):
    treinta_y_dos = edificio_1_con_diez(obra, control, otras=TREINTA)
    assert len(treinta_y_dos) == 32
    chuy = crear_maistro(obra, nombre="Chuy Ibarra")
    pedro = crear_maistro(obra, nombre="Pedro Soto")
    capturar_con_foto(archivos_en_memoria, residente, obra, [treinta_y_dos[5]], 25, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, residente, obra, [treinta_y_dos[9]], 25, maistro=pedro)
    client.force_login(residente)
    url = _url_del_lote(treinta_y_dos[0])

    html = client.get(url).text
    assert _propuesto(html) == pedro.pk
    assert "Chuy Ibarra" in html  # los activos de la obra, para elegir otro
    marcadas = [p.pk for p in treinta_y_dos]
    foto = foto_de_avance(archivos_en_memoria, obra)
    respuesta = client.post(
        url,
        {"partida": marcadas, "paso": "50", "foto": [foto], "maistro": pedro.pk, "mandar": "1"},
        follow=True,
    )

    assert "Avance registrado: 32 partidas al 50 %." in _mensajes(respuesta)
    ultimas = [capturas.historial(p, p.lote)[0] for p in treinta_y_dos]
    assert {(c.paso, c.maistro) for c in ultimas} == {(50, pedro)}


def test_en_un_lote_sin_capturas_no_propone_maistro_y_sin_elegir_no_captura(
    client, archivos_en_memoria
):
    g = arboleda()
    crear_maistro(g.obra, nombre="Chuy Ibarra")
    client.force_login(g.residente)
    url = _url_del_lote(g.muros(2))

    assert _propuesto(client.get(url).text) is None
    foto = foto_de_avance(archivos_en_memoria, g.obra)
    datos = {"partida": [g.muros(2).pk], "paso": "50", "foto": [foto], "maistro": ""}
    respuesta = client.post(url, {**datos, "mandar": "1"})

    assert respuesta.status_code == 200
    assert "Elige el maistro mayor" in respuesta.text
    assert capturas.pasos([g.muros(2)]) == {(g.muros(2).pk, g.muros(2).lote_id): 0}


def test_tocar_un_paso_conserva_el_maistro_de_la_hoja_y_al_mandar_lo_lleva(
    client, archivos_en_memoria
):
    g = arboleda()
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    crear_maistro(g.obra, nombre="Pedro Soto")
    client.force_login(g.residente)
    url = _url_del_lote(g.muros(1))

    tocado = client.post(url, {"tocar": f"{g.muros(1).pk}:25", "maistro": chuy.pk})
    assert _propuesto(tocado.text) == chuy.pk
    assert not capturas.historial(g.muros(1), g.muros(1).lote)
    foto = foto_de_avance(archivos_en_memoria, g.obra)
    client.post(
        url,
        {
            "partida": [g.muros(1).pk],
            "paso": "25",
            "foto": [foto],
            "maistro": chuy.pk,
            "mandar": "1",
        },
    )

    (captura,) = capturas.historial(g.muros(1), g.muros(1).lote)
    assert (captura.paso, captura.maistro) == (25, chuy)


def test_el_selector_no_aparece_en_lo_de_un_contratista(client, archivos_en_memoria):
    g = arboleda()
    crear_maistro(g.obra, nombre="Chuy Ibarra")
    client.force_login(g.residente)
    with alcance_falso() as alcance:
        alcance.dar(g.muros(1), g.cimentacion(1))

        hoja = client.get(_url_del_lote(g.muros(1))).text
        partida = client.get(reverse("avance:partida", args=[g.muros(1).pk])).text
        foto = foto_de_avance(archivos_en_memoria, g.obra)
        client.post(reverse("avance:partida", args=[g.muros(1).pk]), {"paso": "25", "foto": [foto]})
        con_selector = client.get(_url_del_lote(g.muros(2))).text

    assert _propuesto(hoja) is False and _propuesto(partida) is False
    assert capturas.pasos([g.muros(1)]) == {(g.muros(1).pk, g.muros(1).lote_id): 25}
    assert _propuesto(con_selector) is None


def test_la_partida_pide_maistro_propone_el_del_lote_y_el_historial_lo_muestra(
    client, archivos_en_memoria
):
    g = arboleda()
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.cimentacion(1)], 25, maistro=chuy
    )
    client.force_login(g.residente)
    url = reverse("avance:partida", args=[g.muros(1).pk])

    assert _propuesto(client.get(url).text) == chuy.pk
    foto = foto_de_avance(archivos_en_memoria, g.obra)
    sin_maistro = client.post(url, {"paso": "50", "foto": [foto], "maistro": ""})
    assert "Elige el maistro mayor" in sin_maistro.text
    respuesta = client.post(url, {"paso": "50", "foto": [foto], "maistro": chuy.pk}, follow=True)

    _, _, historial = respuesta.text.partition("<h2>Historial</h2>")
    assert "Chuy Ibarra" in historial
    assert capturas.pasos([g.muros(1)]) == {(g.muros(1).pk, g.muros(1).lote_id): 50}


def test_sin_maistros_en_la_obra_la_hoja_dice_a_quien_pedirlos(client):
    g = arboleda()
    crear_maistro(crear_obra("Real del Valle"), nombre="Pedro Soto")
    client.force_login(g.residente)

    html = client.get(_url_del_lote(g.muros(1))).text

    assert "Pedro Soto" not in html
    assert "no tiene maistros mayores" in html


def test_la_validacion_y_el_detalle_de_un_reporte_ya_no_existen(
    client, obra, residente, diez, archivos_en_memoria
):
    # Toda captura es de la constructora y cuenta desde que se guarda: no hay nada que validar.
    (captura,) = capturar_con_foto(
        archivos_en_memoria, residente, obra, [diez[3]], 50, maistro=el_maistro(obra)
    )
    client.force_login(residente)  # captura avance

    assert client.get(f"/avance/obra/{obra.pk}/validacion/").status_code == 404
    assert client.get(f"/avance/reporte/{captura.pk}/").status_code == 404
    # Control positivo: la misma captura se ve en el historial de su partida.
    assert client.get(reverse("avance:partida", args=[diez[3].pk])).status_code == 200
    assert "50 %" in _historial(client, diez[3])


def _renglones_de_la_hoja(html: str) -> list[tuple[str, str]]:
    """(nombre, paso) de cada renglón de la hoja, en su orden."""
    return [
        (
            re.sub(r"<[^>]+>", "", elemento(renglon, "[data-nombre]")),
            re.sub(r"<[^>]+>", "", elemento(renglon, "[data-paso]")),
        )
        for renglon in elementos(html, "[data-renglon]")
    ]


def test_la_hoja_muestra_el_muro_partido_en_tres_renglones_y_capturar_uno_no_mueve_los_otros(
    client, obra, control, residente, archivos_en_memoria
):
    # Los dos muros del Edificio 1 partidos en sus tres conceptos (ADR 0018), con los mismos
    # textos en N1 y N2, replicados en el Edificio 2.
    presupuesto = prototipo_de_muros(obra, edificios=2)
    conceptos = [
        concepto_del_muro(1, nivel, cual) for nivel in (1, 2) for cual in (CIMBRA, MALLA, CONCRETO)
    ]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, c) for c in conceptos])
    elegidas = {(p.renglon.opus_id, p.lote.nombre): p for p in vigente.partidas(presupuesto)}

    def del_lote(edificio, cual):
        return elegidas[(concepto_del_muro(edificio, 1, cual), f"Entrega de Edificio {edificio}")]

    maistro = el_maistro(obra)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [del_lote(1, MALLA)], 25, maistro=maistro
    )
    client.force_login(residente)
    url = _url_del_lote(del_lote(1, CIMBRA))

    respuesta = client.post(
        url,
        {
            "partida": [del_lote(1, CIMBRA).pk],
            "paso": "75",
            "foto": [foto_de_avance(archivos_en_memoria, obra)],
            "maistro": maistro.pk,
            "mandar": "1",
        },
        follow=True,
    )

    assert "Avance registrado: 1 partida al 75 %." in _mensajes(respuesta)
    assert _renglones_de_la_hoja(client.get(url).content.decode()) == [
        ("MURO N1 › Cimbra de muro", "75 %"),
        ("MURO N1 › Malla electrosoldada en muro", "25 %"),
        ("MURO N1 › Concreto en muro", "0 %"),
        ("MURO N2 › Cimbra de muro", "0 %"),
        ("MURO N2 › Malla electrosoldada en muro", "0 %"),
        ("MURO N2 › Concreto en muro", "0 %"),
    ]
    # La cimbra del Edificio 2 es otra partida × lote: no se movió.
    del_2 = _renglones_de_la_hoja(client.get(_url_del_lote(del_lote(2, CIMBRA))).content.decode())
    assert del_2[:3] == [
        ("MURO N1 › Cimbra de muro", "0 %"),
        ("MURO N1 › Malla electrosoldada en muro", "0 %"),
        ("MURO N1 › Concreto en muro", "0 %"),
    ]


def test_la_hoja_muestra_las_contraligas_en_un_renglon_y_al_100_suben_lo_que_suman(
    client, obra, control, residente, archivos_en_memoria
):
    # Las cuatro contraligas juntas en una partida (ADR 0020), con la losa plana entre la primera
    # y las otras tres, y la excavación y la losa plana como partidas de concepto.
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    del_1 = [concepto_de_la_cimentacion(1, c) for c in CONTRALIGAS]
    partidas.juntar(
        control, presupuesto, [renglon_de_opus(presupuesto, c) for c in del_1], "Contraligas"
    )
    otras = [concepto_de_la_cimentacion(1, c) for c in (EXCAVACION, LOSA_PLANA)]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, c) for c in otras])
    contraligas = next(
        p
        for p in vigente.partidas(presupuesto)
        if p.nombre == "CIMENTACION EDIFICIO › Contraligas" and p.modelo_id is None
    )
    maistro = el_maistro(obra)
    client.force_login(residente)
    url = _url_del_lote(contraligas)
    al_100 = {"partida": [contraligas.pk], "paso": "100", "maistro": maistro.pk, "mandar": "1"}

    antes = client.get(url).content.decode()
    sin_foto = client.post(url, al_100)
    con_foto = client.post(
        url, {**al_100, "foto": [foto_de_avance(archivos_en_memoria, obra)]}, follow=True
    )

    # Un solo renglón, en el lugar de la primera contraliga: después de la excavación y antes
    # de la losa plana. Ningún renglón es una contraliga sola.
    assert _renglones_de_la_hoja(antes) == [
        ("CIMENTACION EDIFICIO › Excavación de cimentación", "0 %"),
        ("CIMENTACION EDIFICIO › Contraligas", "0 %"),
        ("CIMENTACION EDIFICIO › Losa plana de cimentación", "0 %"),
    ]
    # Subir pide foto, como en cualquier partida.
    assert "foto" in elemento(sin_foto.content.decode(), "[data-rechazo]")
    assert "Avance registrado: 1 partida al 100 %." in _mensajes(con_foto)
    # $176,759 de las cuatro contraligas al 100 %, de $458,782 del lote: la excavación ($38,000)
    # y la losa plana ($244,023) siguen en 0.
    html = con_foto.content.decode()
    assert _renglones_de_la_hoja(html)[1] == ("CIMENTACION EDIFICIO › Contraligas", "100 %")
    assert ">38.5 %<" in elemento(html, "[data-avance-fisico]")


def test_en_urbanizacion_lo_que_no_tiene_area_sale_bajo_sin_area_y_lo_demas_bajo_su_area(client):
    g = arboleda(nivel_de_lotificacion=None)
    sin_area, *con_area = vigente.partidas(g.presupuesto)
    PartidaDeControl.objects.filter(pk=sin_area.pk).update(etiqueta="")
    client.force_login(g.residente)

    html = client.get(reverse("avance:presupuesto", args=[g.presupuesto.pk])).content.decode()

    titulos = re.findall(r"<h2[^>]*><span>(.*?)</span>", html)
    # Lo sin área va al final, aunque en el árbol salga primero.
    assert titulos[0] == con_area[0].etiqueta
    assert titulos.index("Sin área") > titulos.index(con_area[-1].etiqueta)
    assert "Todo el edificio" not in titulos


# % libre en la partida (#22, spec #20): los atajos y «Otra», con un % entero escrito, con las
# reglas de hoy. Losa PB es propia y lleva su maistro mayor.


def _por_la_partida(client, partida, **datos):
    """Lo que manda el formulario de la partida, con el maistro de la obra, siguiendo la
    redirección."""
    obra = partida.presupuesto.obra
    return client.post(
        reverse("avance:partida", args=[partida.pk]),
        {"maistro": el_maistro(obra).pk, **datos},
        follow=True,
    )


def _losa_en(paso, obra, residente, diez, archivos_en_memoria):
    losa = diez[3]
    capturar_con_foto(archivos_en_memoria, residente, obra, [losa], paso, maistro=el_maistro(obra))
    return losa


def _paso_de(partida) -> int:
    return capturas.pasos([partida])[(partida.pk, partida.lote_id)]


def test_la_partida_ofrece_los_atajos_y_otra_con_su_campo(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    html = client.get(reverse("avance:partida", args=[losa.pk])).content.decode()

    formulario = elemento(html, "[data-captura-de-avance]")
    atajos = elemento(formulario, "[data-atajos]")
    assert re.findall(r'name="paso" value="(\w+)"', atajos) == [
        "0",
        "25",
        "50",
        "75",
        "100",
        "otra",
    ]
    assert re.findall(r"<span>(\d+ %)</span>", atajos) == ["0 %", "25 %", "50 %", "75 %", "100 %"]
    assert "Otra" in elemento(formulario, "[data-otra]")
    assert re.search(r'<input[^>]*name="otro"', formulario)


def test_otra_al_60_con_foto_registra_60_y_la_cifra_lo_dice(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    respuesta = _por_la_partida(
        client, losa, paso="otra", otro="60", foto=[_subir_foto(client, losa, archivos_en_memoria)]
    )

    assert _mensajes(respuesta) == ["Avance registrado: 1 partida al 60 %."]
    assert _paso_de(losa) == 60
    assert texto(elemento(respuesta.content.decode(), "[data-paso-de-hoy]")) == "60 % paso de hoy"


def test_otra_al_60_sin_foto_se_rechaza_y_sigue_al_50(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    respuesta = _por_la_partida(client, losa, paso="otra", otro="60")

    assert texto(elemento(respuesta.content.decode(), "[data-rechazo]")) == (
        "Subir el paso pide al menos una foto (hasta 5) de cómo quedó."
    )
    assert _paso_de(losa) == 50


def test_otra_al_40_sin_motivo_se_rechaza_y_sigue_al_50(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    respuesta = _por_la_partida(client, losa, paso="otra", otro="40")

    assert texto(elemento(respuesta.content.decode(), "[data-rechazo]")) == (
        f"Para bajar «{losa}» de 50 a 40 % escribe el motivo."
    )
    assert _paso_de(losa) == 50


def test_otra_al_40_con_motivo_registra_40_con_ese_motivo(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    _por_la_partida(client, losa, paso="otra", otro="40", motivo="se demolió la cimbra")

    ultima = capturas.historial(losa, losa.lote)[0]
    assert (ultima.paso, ultima.motivo) == (40, "se demolió la cimbra")


def test_otra_al_mismo_40_no_registra_nada_y_lo_dice(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(40, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    respuesta = _por_la_partida(client, losa, paso="otra", otro="40")

    assert _mensajes(respuesta) == ["Ya estaba en 40 %: no se registró nada."]
    assert len(capturas.historial(losa, losa.lote)) == 1


@pytest.mark.parametrize(
    ("otro", "con", "queda"),
    [
        ("99", {"foto": True}, 99),
        ("100", {"foto": True}, 100),
        ("0", {"motivo": "Se demolió"}, 0),
    ],
    ids=["99_no_100", "100", "0"],
)
def test_otra_en_los_bordes_registra_tal_cual(
    client, obra, residente, diez, archivos_en_memoria, otro, con, queda
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)
    datos = {"motivo": con.get("motivo", "")}
    if con.get("foto"):
        datos["foto"] = [_subir_foto(client, losa, archivos_en_memoria)]

    _por_la_partida(client, losa, paso="otra", otro=otro, **datos)

    assert _paso_de(losa) == queda


@pytest.mark.parametrize("otro", ["101", "-1", "40.5", "abc", ""])
def test_otra_con_lo_que_no_es_un_porcentaje_entero_se_rechaza_y_vuelve_con_el_error(
    client, obra, residente, diez, archivos_en_memoria, otro
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    respuesta = _por_la_partida(
        client,
        losa,
        paso="otra",
        otro=otro,
        motivo="Por si baja",
        foto=[_subir_foto(client, losa, archivos_en_memoria)],
    )

    html = respuesta.content.decode()
    assert texto(elemento(html, "[data-rechazo]")) == "El avance es un % entero de 0 a 100."
    formulario = elemento(html, "[data-captura-de-avance]")
    assert re.search(r'name="paso" value="otra" checked', formulario)
    assert re.search(rf'name="otro"[^>]*value="{re.escape(otro)}"', formulario)
    assert _paso_de(losa) == 50


def test_sin_elegir_atajo_ni_otra_se_rechaza_y_no_registra_nada(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    respuesta = _por_la_partida(
        client, losa, otro="60", foto=[_subir_foto(client, losa, archivos_en_memoria)]
    )

    assert texto(elemento(respuesta.content.decode(), "[data-rechazo]")) == "Elige el paso."
    assert _paso_de(losa) == 50


def test_manda_la_opcion_elegida_el_atajo_aunque_otra_tenga_un_numero_escrito(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(50, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    _por_la_partida(
        client, losa, paso="75", otro="40", foto=[_subir_foto(client, losa, archivos_en_memoria)]
    )
    assert _paso_de(losa) == 75

    _por_la_partida(client, losa, paso="otra", otro="40", motivo="Se demolió")
    assert _paso_de(losa) == 40


def test_quien_solo_consulta_ve_la_cifra_sin_atajos_ni_otra_y_el_residente_si(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(40, obra, residente, diez, archivos_en_memoria)
    almacenista = crear_usuario("almacenista")  # consulta los presupuestos, no captura avance
    asignar(almacenista, "almacenista", obra)
    url = reverse("avance:partida", args=[losa.pk])
    client.force_login(almacenista)

    html = client.get(url).content.decode()

    assert texto(elemento(html, "[data-paso-de-hoy]")) == "40 % paso de hoy"
    assert "data-captura-de-avance" not in html and 'name="paso"' not in html
    assert 'value="otra"' not in html and 'name="otro"' not in html
    client.force_login(residente)
    del_residente = elemento(client.get(url).content.decode(), "[data-captura-de-avance]")
    assert 'name="paso" value="25"' in del_residente and 'value="otra"' in del_residente


def test_sin_capturar_avance_otra_armada_a_mano_da_403_y_no_registra(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(40, obra, residente, diez, archivos_en_memoria)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", obra)
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("avance:partida", args=[losa.pk]),
        {"paso": "otra", "otro": "60", "maistro": el_maistro(obra).pk},
    )

    assert respuesta.status_code == 403
    assert _paso_de(losa) == 40


def test_con_el_saldo_abierto_la_partida_no_ofrece_atajos_ni_otra_y_al_cerrarlo_si(
    client, obra, control, residente, diez
):
    losa = diez[3]
    url = reverse("avance:partida", args=[losa.pk])
    saldo_inicial.abrir(control, obra)
    client.force_login(residente)

    abierto = client.get(url).content.decode()

    assert 'name="paso"' not in abierto and 'value="otra"' not in abierto
    saldo_inicial.cerrar(control, obra)
    cerrado = elemento(client.get(url).content.decode(), "[data-captura-de-avance]")
    assert 'name="paso" value="0"' in cerrado and 'value="otra"' in cerrado


# La hoja sigue con sus pasos y ya pinta cualquier % (#22): su envío pasa por la validación de las
# reglas y deja de convertir a entero por su cuenta. Muro PB (A) al 40 % y Losa PB (B) al 50 %.


@pytest.fixture
def a_en_40_y_b_en_50(obra, residente, diez, archivos_en_memoria):
    a, b = diez[2], diez[3]
    chuy = el_maistro(obra)
    capturar_con_foto(archivos_en_memoria, residente, obra, [a], 40, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, residente, obra, [b], 50, maistro=chuy)
    return a, b


def test_la_hoja_pinta_el_40_sin_paso_marcado_y_el_50_con_el_suyo(
    client, residente, a_en_40_y_b_en_50
):
    a, b = a_en_40_y_b_en_50
    client.force_login(residente)

    html = client.get(_url_del_lote(a)).content.decode()

    renglon_a, renglon_b = elemento(html, f"#partida-{a.pk}"), elemento(html, f"#partida-{b.pk}")
    assert texto(elemento(renglon_a, "[data-paso]")) == "40 %"
    assert 'aria-pressed="true"' not in renglon_a
    assert texto(elemento(renglon_b, "[data-paso]")) == "50 %"
    assert re.findall(r'value="\d+:(\d+)"[^>]*aria-pressed="true"', renglon_b) == ["50"]


def test_un_envio_a_mano_al_60_lleva_las_dos_marcadas_al_60(
    client, obra, residente, a_en_40_y_b_en_50, archivos_en_memoria
):
    a, b = a_en_40_y_b_en_50
    client.force_login(residente)

    respuesta = client.post(
        _url_del_lote(a),
        {
            "partida": [a.pk, b.pk],
            "paso": "60",
            "foto": [foto_de_avance(archivos_en_memoria, obra)],
            "maistro": el_maistro(obra).pk,
            "mandar": "1",
        },
        follow=True,
    )

    assert _mensajes(respuesta) == ["Avance registrado: 2 partidas al 60 %."]
    assert set(capturas.pasos([a, b]).values()) == {60}


@pytest.mark.parametrize("paso", ["101", "-1", "abc"])
def test_un_envio_con_lo_que_no_es_un_porcentaje_dice_su_porque_y_no_registra(
    client, obra, residente, a_en_40_y_b_en_50, archivos_en_memoria, paso
):
    a, _ = a_en_40_y_b_en_50
    client.force_login(residente)

    respuesta = client.post(
        _url_del_lote(a),
        {
            "partida": [a.pk],
            "paso": paso,
            "motivo": "Por si baja",
            "foto": [foto_de_avance(archivos_en_memoria, obra)],
            "maistro": el_maistro(obra).pk,
            "mandar": "1",
        },
    )

    assert texto(elemento(respuesta.content.decode(), "[data-rechazo]")) == (
        "El avance es un % entero de 0 a 100."
    )
    assert _paso_de(a) == 40


def test_sin_marcar_ninguna_o_sin_elegir_paso_sigue_pidiendo_marcar_y_elegir(
    client, obra, residente, a_en_40_y_b_en_50, archivos_en_memoria
):
    a, _ = a_en_40_y_b_en_50
    client.force_login(residente)
    url = _url_del_lote(a)
    datos = {
        "foto": [foto_de_avance(archivos_en_memoria, obra)],
        "maistro": el_maistro(obra).pk,
        "mandar": "1",
    }

    sin_marcar = client.post(url, {**datos, "paso": "60"})
    sin_paso = client.post(url, {**datos, "partida": [a.pk]})

    marca_y_elige = "Marca al menos una partida y elige el paso."
    assert texto(elemento(sin_marcar.content.decode(), "[data-rechazo]")) == marca_y_elige
    assert texto(elemento(sin_paso.content.decode(), "[data-rechazo]")) == marca_y_elige
    assert _paso_de(a) == 40


# Un solo formato para el % de una captura (#22): la partida, su historial y la partida en todos
# los lotes pintan cualquier entero.


def test_la_partida_al_40_muestra_40_en_su_cifra_y_en_su_historial(
    client, obra, residente, diez, archivos_en_memoria
):
    losa = _losa_en(40, obra, residente, diez, archivos_en_memoria)
    client.force_login(residente)

    html = client.get(reverse("avance:partida", args=[losa.pk])).content.decode()

    assert texto(elemento(html, "[data-paso-de-hoy]")) == "40 % paso de hoy"
    (captura,) = elementos(elemento(html, "[data-historial]"), "[data-paso-de-la-captura]")
    assert texto(captura) == "40 %"


def test_la_partida_en_todos_los_lotes_pinta_el_40_y_el_75_en_su_renglon(
    client, archivos_en_memoria
):
    g = arboleda()
    chuy = el_maistro(g.obra)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 40, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 75, maistro=chuy)
    client.force_login(g.residente)

    html = client.get(reverse("avance:posicion", args=[g.muros(1).pk])).content.decode()

    del_1 = elemento(html, f"[data-lote={g.muros(1).lote_id}]")
    del_2 = elemento(html, f"[data-lote={g.muros(2).lote_id}]")
    assert texto(elemento(del_1, "[data-paso]")) == "40 %"
    assert texto(elemento(del_2, "[data-paso]")) == "75 %"
