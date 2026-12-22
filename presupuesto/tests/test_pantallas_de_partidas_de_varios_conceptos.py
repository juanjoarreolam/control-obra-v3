"""Pantalla de partidas de control con partidas de varios conceptos (ADR 0020, spec #375): juntar
desde la rama y ver cada una como un renglón debajo de su agrupador, con sus conceptos.

Los datos son la cimentación y las losas de `con_cimentacion_y_losas`: las cuatro contraligas de
«CIMENTACION EDIFICIO», de importes distintos y con la losa plana entre la primera y las otras
tres, y «LOSA N1» y «LOSA N2», con los mismos textos de concepto."""

import re

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    ANCLAJE,
    CIMBRA_DE_LOSA,
    CONTRALIGAS,
    CT0_25X35,
    CT0_25X40,
    CT2_25X35,
    CT3_25X40,
    EXCAVACION,
    FIERRO,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    TRABES,
    cimentacion,
    con_cimentacion_y_losas,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    losa,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)
from tests.elementos import elemento, elementos, mensajes_con_su_nivel

pytestmark = pytest.mark.django_db

CONTRALIGAS_DE = "CIMENTACION EDIFICIO › Contraligas"


def _url(presupuesto, **parametros):
    url = reverse("presupuesto:partidas", args=[presupuesto.pk])
    return url + ("?" + "&".join(f"{k}={v}" for k, v in parametros.items()) if parametros else "")


def _control_de(presupuesto):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", presupuesto.obra)
    return usuario


def _pk(presupuesto, opus_id) -> int:
    return renglon_de_opus(presupuesto, opus_id).pk


def _contraligas(presupuesto, edificio=1) -> list[int]:
    """Los pk de los renglones de las cuatro contraligas de ese edificio."""
    return [_pk(presupuesto, concepto_de_la_cimentacion(edificio, c)) for c in CONTRALIGAS]


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def _elegido(html, nombre: str) -> str | None:
    """El valor elegido en el select `nombre`."""
    select = re.search(rf'<select name="{nombre}"[^>]*>(.*?)</select>', html, re.S)
    if select is None:
        return None
    elegida = re.search(r'<option value="([^"]*)" selected>', select.group(1))
    return elegida and elegida.group(1)


def _conceptos_de_la_partida(renglon) -> list[str]:
    """Los pk de los conceptos que lista el renglón de una partida de varios conceptos."""
    lista = elemento(renglon, "[data-conceptos-de-la-partida]")
    return [
        re.search(r'data-concepto-de-la-partida="(\d+)"', li).group(1)
        for li in elementos(lista, "[data-concepto-de-la-partida]")
    ]


def test_control_de_obra_junta_las_contraligas_y_las_ve_en_un_renglon_debajo_de_su_agrupador(
    client,
):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=3)
    client.force_login(_control_de(presupuesto))
    agrupador = _pk(presupuesto, cimentacion(1))
    contraligas = _contraligas(presupuesto)

    pantalla = client.get(_url(presupuesto)).text
    # El botón de juntar va con los conceptos de su agrupador.
    assert f'name="juntar" value="{agrupador}"' in elemento(
        elemento(pantalla, f"[data-agrupador={agrupador}]"), "[data-conceptos]"
    )
    respuesta = client.post(
        _url(presupuesto),
        {
            "renglon": contraligas,
            "juntar": agrupador,
            f"nombre-juntar-{agrupador}": "Contraligas",
            f"etiqueta-juntar-{agrupador}": "PB",
        },
        follow=True,
    )

    assert _mensajes(respuesta) == [
        f"Partida de control «{CONTRALIGAS_DE}» creada con 4 conceptos y 2 réplicas en los "
        "demás lotes.",
        "3 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en"
        " cada uno.",
    ]
    juntada = PartidaDeControl.objects.get(agrupador_id=agrupador)
    assert [str(p) for p in vigente.partidas(presupuesto)] == [
        f"{CONTRALIGAS_DE} · Entrega de Edificio {n}" for n in (1, 2, 3)
    ]
    # Su renglón, debajo de «CIMENTACION EDIFICIO»: su nombre corto, su etiqueta y sus cuatro
    # conceptos, sin la losa plana que va entre ellos.
    debajo = elemento(respuesta.text, f"[data-agrupador={agrupador}]")
    renglon = elemento(debajo, f"[data-partida-de-varios-conceptos={juntada.pk}]")
    assert f'name="nombre-partida-{juntada.pk}" value="Contraligas"' in renglon
    assert _elegido(renglon, f"etiqueta-partida-{juntada.pk}") == "PB"
    assert _conceptos_de_la_partida(renglon) == [str(pk) for pk in contraligas]
    assert "Losa plana de cimentación" not in elemento(renglon, "[data-conceptos-de-la-partida]")


def _juntar_en(client, presupuesto, agrupador, conceptos, nombre_corto):
    """Pulsa «Juntar» en la ventana de `agrupador` con esas casillas `renglon` marcadas."""
    datos = {"renglon": conceptos, "juntar": agrupador, f"nombre-juntar-{agrupador}": nombre_corto}
    return client.post(_url(presupuesto), datos, follow=True)


def test_juntar_sin_nombre_corto_muestra_el_error(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    client.force_login(_control_de(presupuesto))
    agrupador = _pk(presupuesto, cimentacion(1))

    sin_nombre = _juntar_en(client, presupuesto, agrupador, _contraligas(presupuesto), "  ")

    assert _mensajes(sin_nombre) == [
        "Falta el nombre corto de la partida: Opus no le da nombre a una de varios conceptos."
    ]
    assert vigente.partidas(presupuesto) == []
    assert "data-partida-de-varios-conceptos" not in sin_nombre.text
    # Control positivo: las mismas contraligas con su nombre corto sí se juntan.
    _juntar_en(client, presupuesto, agrupador, _contraligas(presupuesto), "Contraligas")
    assert [str(p) for p in vigente.partidas(presupuesto)] == [
        f"{CONTRALIGAS_DE} · Entrega de Edificio {n}" for n in (1, 2)
    ]


def test_juntar_toma_solo_los_conceptos_marcados_de_su_agrupador(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    client.force_login(_control_de(presupuesto))
    agrupador = _pk(presupuesto, cimentacion(1))
    dos_contraligas = _contraligas(presupuesto)[:2]
    # La malla de «LOSA N1», marcada para elegirla, no es de la cimentación.
    malla_n1 = _pk(presupuesto, concepto_de_la_losa(1, 1, MALLA_DE_LOSA))

    respuesta = _juntar_en(
        client, presupuesto, agrupador, [*dos_contraligas, malla_n1], "Contraligas"
    )

    assert _mensajes(respuesta) == [
        f"Partida de control «{CONTRALIGAS_DE}» creada con 2 conceptos y 1 réplica en los "
        "demás lotes."
    ]
    modelo, _ = vigente.partidas(presupuesto)
    renglon = elemento(respuesta.text, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    assert _conceptos_de_la_partida(renglon) == [str(pk) for pk in dos_contraligas]
    # La malla no se juntó ni se eligió.
    assert [str(p) for p in vigente.partidas(presupuesto)] == [
        f"{CONTRALIGAS_DE} · Entrega de Edificio {n}" for n in (1, 2)
    ]


def test_juntar_y_cambiar_sus_conceptos_avisan_el_que_en_otro_lote_ya_es_partida(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    # La excavación deja la rama modelo en el Edificio 1; la CT-2 del 2 se elige a mano ahí.
    for edificio, cual in ((1, EXCAVACION), (2, CT2_25X35)):
        opus_id = concepto_de_la_cimentacion(edificio, cual)
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, opus_id)])
    client.force_login(control)
    agrupador = _pk(presupuesto, cimentacion(1))
    nombre = "CIMENTACION EDIFICIO › CT"
    sin_la_ct2 = (
        "«CIMENTACION EDIFICIO › Contraliga perimetral CT-2, 25x35» en «Entrega de Edificio 2» ya"
        f" es partida de control: la réplica de «{nombre}» queda sin él."
    )

    # Las CT-0 y la CT-2; después, también la CT-3.
    juntadas = _juntar_en(client, presupuesto, agrupador, _contraligas(presupuesto)[:3], "CT")
    modelo = PartidaDeControl.objects.get(agrupador_id=agrupador, modelo=None)
    cambiadas = client.post(
        _url(presupuesto),
        {
            "cambiar_conceptos": modelo.pk,
            f"conceptos-partida-{modelo.pk}": _contraligas(presupuesto),
        },
        follow=True,
    )

    assert _mensajes(juntadas) == [
        f"Partida de control «{nombre}» creada con 3 conceptos y 1 réplica en los demás lotes.",
        sin_la_ct2,
    ]
    assert _mensajes(cambiadas) == [
        f"«{nombre}» queda con 4 conceptos y 1 réplica en los demás lotes.",
        sin_la_ct2,
    ]


def test_al_juntar_los_avisos_salen_en_orden_y_el_de_las_viviendas_al_final(client):
    # El Edificio 3 no trae ninguna de las CT; la CT-2 del 2 se elige a mano ahí.
    sin_conceptos = [concepto_de_la_cimentacion(3, c) for c in CONTRALIGAS]
    presupuesto = prototipo_de_cimentacion_y_losas(
        crear_obra(), edificios=3, sin_conceptos=sin_conceptos
    )
    control = _control_de(presupuesto)
    for edificio, cual in ((1, EXCAVACION), (2, CT2_25X35)):
        renglon = renglon_de_opus(presupuesto, concepto_de_la_cimentacion(edificio, cual))
        partidas.elegir(control, presupuesto, [renglon])
    client.force_login(control)
    agrupador = _pk(presupuesto, cimentacion(1))
    datos = {
        "renglon": _contraligas(presupuesto)[:3],
        "juntar": agrupador,
        f"nombre-juntar-{agrupador}": "CT",
        f"etiqueta-juntar-{agrupador}": "PB",
    }

    respuesta = client.post(_url(presupuesto), datos, follow=True)

    nombre = "CIMENTACION EDIFICIO › CT"
    assert mensajes_con_su_nivel(respuesta.text) == [
        (
            f"Partida de control «{nombre}» creada con 3 conceptos y 1 réplica en los demás lotes.",
            "success",
        ),
        (
            f"No casó: «{nombre}» en «Entrega de Edificio 3». Lo que haga falta se elige a mano en"
            " ese lote.",
            "warning",
        ),
        (
            "«CIMENTACION EDIFICIO › Contraliga perimetral CT-2, 25x35» en «Entrega de Edificio 2»"
            f" ya es partida de control: la réplica de «{nombre}» queda sin él.",
            "warning",
        ),
        (
            "3 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay"
            " en cada uno.",
            "warning",
        ),
    ]


def test_cambiar_sus_conceptos_avisa_el_lote_donde_no_casa_y_cuenta_la_replica_que_vuelve(client):
    # El Edificio 3 no trae la CT-2, y el 4 solo trae esa.
    sin_conceptos = [
        concepto_de_la_cimentacion(3, CT2_25X35),
        *(concepto_de_la_cimentacion(4, c) for c in (CT0_25X40, CT0_25X35, CT3_25X40)),
    ]
    presupuesto = prototipo_de_cimentacion_y_losas(
        crear_obra(), edificios=4, sin_conceptos=sin_conceptos
    )
    client.force_login(_control_de(presupuesto))
    agrupador = _pk(presupuesto, cimentacion(1))
    ct0_25x40, ct0_25x35, ct2, ct3 = _contraligas(presupuesto)
    _juntar_en(client, presupuesto, agrupador, [ct0_25x40, ct0_25x35, ct2], "CT")
    modelo = PartidaDeControl.objects.get(agrupador_id=agrupador, modelo=None)

    def cambiar(*conceptos):
        datos = {"cambiar_conceptos": modelo.pk, f"conceptos-partida-{modelo.pk}": conceptos}
        return _mensajes(client.post(_url(presupuesto), datos, follow=True))

    nombre = "CIMENTACION EDIFICIO › CT"
    no_casa_en_el_4 = (
        f"No casó: «{nombre}» en «Entrega de Edificio 4». Lo que haga falta se elige a mano en ese"
        " lote."
    )
    # Pierde su réplica del Edificio 4; después ya no tiene réplica que quitar, y se avisa igual.
    assert cambiar(ct0_25x40, ct3) == [
        f"«{nombre}» queda con 2 conceptos y 2 réplicas en los demás lotes.",
        no_casa_en_el_4,
    ]
    assert cambiar(ct0_25x35, ct3) == [
        f"«{nombre}» queda con 2 conceptos y 2 réplicas en los demás lotes.",
        no_casa_en_el_4,
    ]
    # Con la CT-2 vuelve, sin aviso de lo que no casó, y el mensaje la cuenta.
    assert cambiar(ct0_25x40, ct0_25x35, ct2) == [
        f"«{nombre}» queda con 3 conceptos y 3 réplicas en los demás lotes."
    ]


def test_cambiar_sus_conceptos_avisa_tambien_junto_al_lote_que_pierde_su_replica_el_que_no_tenia(
    client,
):
    # El Edificio 3 solo trae la CT-0 de 25x40, y el 4 solo la CT-2.
    sin_conceptos = [
        *(concepto_de_la_cimentacion(3, c) for c in (CT0_25X35, CT2_25X35, CT3_25X40)),
        *(concepto_de_la_cimentacion(4, c) for c in (CT0_25X40, CT0_25X35, CT3_25X40)),
    ]
    presupuesto = prototipo_de_cimentacion_y_losas(
        crear_obra(), edificios=4, sin_conceptos=sin_conceptos
    )
    client.force_login(_control_de(presupuesto))
    agrupador = _pk(presupuesto, cimentacion(1))
    ct0_25x40, ct0_25x35, _, ct3 = _contraligas(presupuesto)
    # Las dos CT-0: réplicas en los Edificios 2 y 3; en el 4 no casa ninguna.
    _juntar_en(client, presupuesto, agrupador, [ct0_25x40, ct0_25x35], "CT")
    modelo = PartidaDeControl.objects.get(agrupador_id=agrupador, modelo=None)

    # La CT-0 de 25x35 y la CT-3 no casan en el 3 ni en el 4; en el 2 sí.
    respuesta = client.post(
        _url(presupuesto),
        {"cambiar_conceptos": modelo.pk, f"conceptos-partida-{modelo.pk}": [ct0_25x35, ct3]},
        follow=True,
    )

    nombre = "CIMENTACION EDIFICIO › CT"
    assert _mensajes(respuesta) == [
        f"«{nombre}» queda con 2 conceptos y 1 réplica en los demás lotes.",
        f"No casaron: «{nombre}» en «Entrega de Edificio 3»; «{nombre}» en «Entrega de Edificio 4»."
        " Lo que haga falta se elige a mano en esos lotes.",
    ]


@pytest.mark.parametrize("falta_en_el_3", [False, True], ids=["solo el retirado", "y uno vigente"])
def test_cambiar_sus_conceptos_no_manda_a_elegir_en_un_lote_retirado(client, falta_en_el_3):
    # En el Edificio 3, si `falta_en_el_3`, de las contraligas solo está la CT-0 de 25x40.
    faltan = [concepto_de_la_cimentacion(3, c) for c in CONTRALIGAS[1:]] if falta_en_el_3 else []
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=4, sin_conceptos=faltan)
    client.force_login(_control_de(presupuesto))
    agrupador = _pk(presupuesto, cimentacion(1))
    ct0_25x40, ct0_25x35, _, ct3 = _contraligas(presupuesto)
    _juntar_en(client, presupuesto, agrupador, [ct0_25x40, ct0_25x35], "CT")
    publicar_sintetico(obra, con_cimentacion_y_losas(4, sin_edificios=(4,), sin_conceptos=faltan))
    modelo = PartidaDeControl.objects.get(agrupador_id=agrupador, modelo=None)
    del_retirado = PartidaDeControl.objects.filter(agrupador__opus_id=cimentacion(4))
    assert del_retirado.exists()  # control: el Edificio 4 tenía su réplica

    respuesta = client.post(
        _url(presupuesto),
        {"cambiar_conceptos": modelo.pk, f"conceptos-partida-{modelo.pk}": [ct0_25x35, ct3]},
        follow=True,
    )

    nombre = "CIMENTACION EDIFICIO › CT"
    replicas = "1 réplica" if falta_en_el_3 else "2 réplicas"
    assert _mensajes(respuesta) == [
        f"«{nombre}» queda con 2 conceptos y {replicas} en los demás lotes.",
        *(
            [
                f"No casó: «{nombre}» en «Entrega de Edificio 3». Lo que haga falta se elige a mano"
                " en ese lote."
            ]
            if falta_en_el_3
            else []
        ),
    ]
    assert not del_retirado.exists()


def test_con_mas_de_cinco_conceptos_que_ya_son_de_otra_partida_el_aviso_los_cuenta(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=3)
    control = _control_de(presupuesto)
    excavacion = concepto_de_la_cimentacion(1, EXCAVACION)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, excavacion)])
    # En los Edificios 2 y 3, la CT-0 de 25x35, la CT-2 y la CT-3 se juntan a mano.
    for edificio in (2, 3):
        tres = [concepto_de_la_cimentacion(edificio, c) for c in CONTRALIGAS[1:]]
        partidas.juntar(
            control, presupuesto, [renglon_de_opus(presupuesto, c) for c in tres], "Tres"
        )
    client.force_login(control)
    agrupador = _pk(presupuesto, cimentacion(1))

    respuesta = _juntar_en(client, presupuesto, agrupador, _contraligas(presupuesto), "Contraligas")

    assert _mensajes(respuesta) == [
        f"Partida de control «{CONTRALIGAS_DE}» creada con 4 conceptos y 2 réplicas en los demás"
        " lotes.",
        "6 conceptos ya son de otra partida en su lote, en 2 lotes: sus réplicas quedan sin ellos.",
    ]


def test_la_ventana_de_juntar_propone_el_nivel_de_cada_losa(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    client.force_login(_control_de(presupuesto))

    pantalla = client.get(_url(presupuesto)).text

    # El mismo texto de concepto en las dos losas: el nivel sale del nombre de su agrupador.
    propuestas = {
        nivel: _elegido(
            elemento(pantalla, f"[data-agrupador={_pk(presupuesto, losa(1, nivel))}]"),
            f"etiqueta-juntar-{_pk(presupuesto, losa(1, nivel))}",
        )
        for nivel in (1, 2)
    }
    assert propuestas == {1: "N1", 2: "N2"}


def test_sin_lotes_al_juntar_se_confirma_el_area_y_no_se_pide_etapa(client):
    presupuesto = publicar_sintetico(crear_obra(), con_cimentacion_y_losas(1)).presupuesto
    ficha_del_lote.nueva_etapa(presupuesto.obra, "Etapa norte")
    client.force_login(_control_de(presupuesto))
    agrupador = _pk(presupuesto, cimentacion(1))

    pantalla = client.get(_url(presupuesto)).text
    ventana = elemento(elemento(pantalla, f"[data-agrupador={agrupador}]"), "[data-juntar]")
    respuesta = client.post(
        _url(presupuesto),
        {
            "renglon": _contraligas(presupuesto),
            "juntar": agrupador,
            f"nombre-juntar-{agrupador}": "Contraligas",
            f"etiqueta-juntar-{agrupador}": "Torre 1",
        },
        follow=True,
    )

    # Propone el nombre de su lugar; de la etapa, ni el campo ni el catálogo.
    assert f'name="etiqueta-juntar-{agrupador}" value="Entrega de Edificio 1"' in ventana
    assert 'name="etapa-' not in ventana
    assert "Etapa norte" not in ventana
    assert _mensajes(respuesta) == [
        f"Partida de control «{CONTRALIGAS_DE}» creada con 4 conceptos."
    ]
    (juntada,) = vigente.partidas(presupuesto)
    assert juntada.etiqueta == "Torre 1"
    renglon = elemento(respuesta.text, f"[data-partida-de-varios-conceptos={juntada.pk}]")
    assert f'name="etiqueta-partida-{juntada.pk}" value="Torre 1"' in renglon
    assert 'name="etapa-' not in renglon
    assert "Etapa norte" not in renglon


def test_enter_en_un_campo_de_la_rama_no_quita_ni_elige_nada(client):
    """Enter en un campo de texto (el nombre corto al juntar) pulsa el primer botón de envío del
    formulario, que sería «Quitar» de la primera partida: el primero está deshabilitado, y así
    Enter no manda nada."""
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    _juntar_las_contraligas(presupuesto, control)
    client.force_login(control)

    formulario = elemento(client.get(_url(presupuesto)).text, "[data-formulario-de-la-rama]")

    envios = [
        boton
        for boton in re.findall(r"<button\b[^>]*>", formulario)
        if 'type="button"' not in boton
    ]
    assert len(envios) > 2  # quitar, juntar y guardar
    assert re.search(r"\bdisabled\b", envios[0])
    assert not any(re.search(r"\bdisabled\b", boton) for boton in envios[1:])


def _casillas(html) -> list[str]:
    return re.findall(r'name="renglon" value="(\d+)"', html)


def _texto(html) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _juntar_las_contraligas(presupuesto, quien) -> tuple[PartidaDeControl, PartidaDeControl]:
    """Las contraligas del Edificio 1 en una partida, replicada en el Edificio 2: (la de la rama
    modelo, su réplica)."""
    contraligas = [concepto_de_la_cimentacion(1, c) for c in CONTRALIGAS]
    eleccion = partidas.juntar(
        quien, presupuesto, [renglon_de_opus(presupuesto, c) for c in contraligas], "Contraligas"
    )
    return tuple(eleccion.creadas)


def test_cada_contraliga_dice_en_que_partida_esta_y_en_la_replica_todo_solo_se_ve(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    modelo, replica = _juntar_las_contraligas(presupuesto, control)
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text
    en_el_2 = client.get(_url(presupuesto, lote=replica.lote_id)).text

    for html, edificio, partida in ((pantalla, 1, modelo), (en_el_2, 2, replica)):
        agrupador = elemento(html, f"[data-agrupador={_pk(presupuesto, cimentacion(edificio))}]")
        conceptos = elemento(agrupador, "[data-conceptos]")
        # Cada contraliga dice en cuál está y no se elige sola; la losa plana, entre ellas, sí.
        for pk in _contraligas(presupuesto, edificio):
            opcion = elemento(conceptos, f"[data-opcion={pk}]")
            assert _casillas(opcion) == []
            assert _texto(elemento(opcion, "[data-en-partida]")) == f"en «{CONTRALIGAS_DE}»"
        losa_plana = _pk(presupuesto, concepto_de_la_cimentacion(edificio, LOSA_PLANA))
        assert _casillas(elemento(conceptos, f"[data-opcion={losa_plana}]")) == [str(losa_plana)]
        renglon = elemento(agrupador, f"[data-partida-de-varios-conceptos={partida.pk}]")
        assert _conceptos_de_la_partida(renglon) == [
            str(pk) for pk in _contraligas(presupuesto, edificio)
        ]
    # En la rama modelo se cambia su nombre corto y su etiqueta, y se quita.
    de_la_modelo = elemento(pantalla, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    assert f'name="nombre-partida-{modelo.pk}" value="Contraligas"' in de_la_modelo
    assert f'name="etiqueta-partida-{modelo.pk}"' in de_la_modelo
    assert f'name="quitar" value="{modelo.pk}"' in de_la_modelo
    # En la réplica todo solo se ve.
    de_la_replica = elemento(en_el_2, f"[data-partida-de-varios-conceptos={replica.pk}]")
    assert _texto(elemento(de_la_replica, "[data-nombre-corto]")) == "Contraligas"
    assert _texto(elemento(de_la_replica, "[data-ubicacion]")) == (
        "Todo el edificio · se cambia en la rama modelo"
    )
    assert not re.search(r"<input|<select|<button", de_la_replica)


def test_el_resumen_de_los_conceptos_de_un_agrupador_cuenta_los_que_estan_en_una_juntada(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    _juntar_las_contraligas(presupuesto, control)
    losa_plana = renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, LOSA_PLANA))
    partidas.elegir(control, presupuesto, [losa_plana])
    del_fierro = [renglon_de_opus(presupuesto, concepto_de_la_losa(1, 2, c)) for c in FIERRO]
    partidas.elegir(control, presupuesto, del_fierro)
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text

    def resumen(agrupador) -> str:
        de_el = elemento(pantalla, f"[data-agrupador={_pk(presupuesto, agrupador)}]")
        return _texto(elemento(de_el, "[data-cuantos]"))

    # Las cuatro contraligas juntas y la losa plana, en dos partidas; la excavación, en ninguna.
    assert resumen(cimentacion(1)) == "6 conceptos · 5 en 2 partidas"
    # Si cada uno es partida por sí mismo, se cuentan como partidas.
    assert resumen(losa(1, 2)) == "4 conceptos · 3 ya son partidas"
    # Control: la «LOSA N1», sin ninguno, no dice que haya.
    assert resumen(losa(1, 1)) == "4 conceptos"


def test_quien_solo_ve_presupuestos_ve_la_partida_sin_casillas_ni_botones(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    modelo, _ = _juntar_las_contraligas(presupuesto, control)
    residente = crear_usuario("residente")
    asignar(residente, "residente", presupuesto.obra)
    agrupador = _pk(presupuesto, cimentacion(1))
    excavacion, losa_plana = (
        _pk(presupuesto, concepto_de_la_cimentacion(1, c)) for c in (EXCAVACION, LOSA_PLANA)
    )

    client.force_login(control)
    de_control = elemento(client.get(_url(presupuesto)).text, f"[data-agrupador={agrupador}]")
    client.force_login(residente)
    del_residente = elemento(client.get(_url(presupuesto)).text, f"[data-agrupador={agrupador}]")
    respuesta = client.post(
        _url(presupuesto),
        {
            "renglon": [excavacion, losa_plana],
            "juntar": agrupador,
            f"nombre-juntar-{agrupador}": "Excavación y losa",
        },
    )
    cambia = client.post(
        _url(presupuesto),
        {
            "cambiar_conceptos": modelo.pk,
            f"conceptos-partida-{modelo.pk}": [excavacion, losa_plana],
        },
    )

    # Control de obra marca la excavación y la losa plana, las junta, quita la partida y le
    # cambia sus conceptos.
    assert _casillas(de_control) == [str(excavacion), str(losa_plana)]
    assert f'name="juntar" value="{agrupador}"' in de_control
    de_la_partida = elemento(de_control, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    assert 'name="quitar"' in de_la_partida
    assert f'name="cambiar_conceptos" value="{modelo.pk}"' in de_la_partida
    # Quien solo ve presupuestos ve la partida con sus conceptos, sin nada que cambiar.
    renglon = elemento(del_residente, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    assert _texto(elemento(renglon, "[data-nombre-corto]")) == "Contraligas"
    assert _texto(elemento(renglon, "[data-ubicacion]")) == "Todo el edificio"
    assert _conceptos_de_la_partida(renglon) == [str(pk) for pk in _contraligas(presupuesto)]
    assert len(elementos(del_residente, "[data-en-partida]")) == 4
    assert not re.search(r"<input|<select|<button", del_residente)
    assert (respuesta.status_code, cambia.status_code) == (403, 403)
    assert [str(p) for p in vigente.partidas(presupuesto)] == [
        f"{CONTRALIGAS_DE} · Entrega de Edificio {n}" for n in (1, 2)
    ]
    assert _conceptos_de_la_partida(
        elemento(
            client.get(_url(presupuesto)).text, f"[data-partida-de-varios-conceptos={modelo.pk}]"
        )
    ) == [str(pk) for pk in _contraligas(presupuesto)]


def _fierro_con_la_cimbra(presupuesto, quien) -> tuple[PartidaDeControl, PartidaDeControl]:
    """«LOSA N1 › Fierro» del Edificio 1 juntado con la cimbra por error (malla, cimbra y
    anclaje, sin las trabes), replicado en el Edificio 2: (la de la rama modelo, su réplica)."""
    conceptos = [concepto_de_la_losa(1, 1, c) for c in (MALLA_DE_LOSA, CIMBRA_DE_LOSA, ANCLAJE)]
    eleccion = partidas.juntar(
        quien, presupuesto, [renglon_de_opus(presupuesto, c) for c in conceptos], "Fierro"
    )
    return tuple(eleccion.creadas)


def _de_la_losa(presupuesto, edificio, *cuales) -> list[str]:
    return [str(_pk(presupuesto, concepto_de_la_losa(edificio, 1, c))) for c in cuales]


def _casillas_de_la_partida(renglon, partida, *, marcadas: bool) -> list[str]:
    """Los conceptos (sus pk) de las casillas de la partida en su renglón, marcadas o no."""
    casillas = re.findall(
        rf'<input type="checkbox" name="conceptos-partida-{partida.pk}"[^>]*>', renglon
    )
    return [
        re.search(r'value="(\d+)"', casilla).group(1)
        for casilla in casillas
        if bool(re.search(r"\bchecked\b", casilla)) == marcadas
    ]


def test_en_la_rama_modelo_se_le_marcan_o_desmarcan_conceptos_y_en_la_replica_solo_se_ven(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    modelo, replica = _fierro_con_la_cimbra(presupuesto, control)
    client.force_login(control)

    pantalla = client.get(_url(presupuesto)).text
    renglon = elemento(pantalla, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    # Sus conceptos, marcados; las trabes, que no están en ninguna, para marcarlas.
    assert _casillas_de_la_partida(renglon, modelo, marcadas=True) == _de_la_losa(
        presupuesto, 1, MALLA_DE_LOSA, CIMBRA_DE_LOSA, ANCLAJE
    )
    assert _casillas_de_la_partida(renglon, modelo, marcadas=False) == _de_la_losa(
        presupuesto, 1, TRABES
    )
    respuesta = client.post(
        _url(presupuesto),
        {
            "cambiar_conceptos": modelo.pk,
            f"conceptos-partida-{modelo.pk}": _de_la_losa(
                presupuesto, 1, MALLA_DE_LOSA, ANCLAJE, TRABES
            ),
        },
        follow=True,
    )

    assert _mensajes(respuesta) == [
        "«LOSA N1 › Fierro» queda con 3 conceptos y 1 réplica en los demás lotes."
    ]
    renglon = elemento(respuesta.text, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    assert _conceptos_de_la_partida(renglon) == _de_la_losa(
        presupuesto, 1, MALLA_DE_LOSA, ANCLAJE, TRABES
    )
    assert _casillas_de_la_partida(renglon, modelo, marcadas=False) == _de_la_losa(
        presupuesto, 1, CIMBRA_DE_LOSA
    )
    # En la réplica, el cambio llegó y solo se ve.
    en_el_2 = client.get(_url(presupuesto, lote=replica.lote_id)).text
    de_la_replica = elemento(en_el_2, f"[data-partida-de-varios-conceptos={replica.pk}]")
    assert _conceptos_de_la_partida(de_la_replica) == _de_la_losa(
        presupuesto, 2, MALLA_DE_LOSA, ANCLAJE, TRABES
    )
    assert not re.search(r"<input|<select|<button", de_la_replica)


def test_cambiar_sus_conceptos_con_avance_en_la_replica_muestra_que_tiene_y_no_cambia_nada(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    modelo, replica = _fierro_con_la_cimbra(presupuesto, control)
    client.force_login(control)
    sin_la_cimbra = {
        "cambiar_conceptos": modelo.pk,
        f"conceptos-partida-{modelo.pk}": _de_la_losa(presupuesto, 1, MALLA_DE_LOSA, ANCLAJE),
    }

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(replica.pk)
        respuesta = client.post(_url(presupuesto), sin_la_cimbra, follow=True)

    assert _mensajes(respuesta) == [
        "No se pueden cambiar los conceptos de «LOSA N1 › Fierro · Entrega de Edificio 1»:"
        " «LOSA N1 › Fierro · Entrega de Edificio 2» tiene avance."
    ]
    renglon = elemento(respuesta.text, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    con_la_cimbra = _de_la_losa(presupuesto, 1, MALLA_DE_LOSA, CIMBRA_DE_LOSA, ANCLAJE)
    assert _conceptos_de_la_partida(renglon) == con_la_cimbra
    # Control: sin el avance, el mismo cambio sí se guarda.
    respuesta = client.post(_url(presupuesto), sin_la_cimbra, follow=True)
    renglon = elemento(respuesta.text, f"[data-partida-de-varios-conceptos={modelo.pk}]")
    assert _conceptos_de_la_partida(renglon) == _de_la_losa(presupuesto, 1, MALLA_DE_LOSA, ANCLAJE)


def test_la_pantalla_no_muestra_importes_de_los_conceptos_ni_de_la_partida(client):
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=2)
    control = _control_de(presupuesto)
    _juntar_las_contraligas(presupuesto, control)
    rol = Rol.objects.get(clave="residente")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    sin_costos = crear_usuario("residente")
    asignar(sin_costos, "residente", presupuesto.obra)
    # Las cuatro contraligas, su suma y la losa plana.
    montos = ("157133.00", "4976.00", "2832.00", "11818.00", "176759.00", "244023.00")
    client.force_login(control)
    con_montos = client.get(
        reverse("presupuesto:renglon", args=[presupuesto.pk, _pk(presupuesto, cimentacion(1))])
    )

    pantallas = [client.get(_url(presupuesto))]
    client.force_login(sin_costos)
    pantallas.append(client.get(_url(presupuesto)))

    # Control positivo: el visor del agrupador sí los muestra a control de obra.
    assert [m for m in montos[:4] if muestra_monto(con_montos, m)] == list(montos[:4])
    for pantalla in pantallas:
        assert "Contraliga perimetral CT-3, 25x40" in elemento(
            pantalla.text, "[data-partida-de-varios-conceptos]"
        )
        assert [m for m in montos if muestra_monto(pantalla, m)] == []


_CT0_DEL_2 = [concepto_de_la_cimentacion(2, c) for c in (CT0_25X40, CT0_25X35)]
_CT3_DEL_2 = concepto_de_la_cimentacion(2, CT3_25X40)


@pytest.mark.parametrize(
    "las_ct0_del_2",
    [
        {"sin_conceptos": [*_CT0_DEL_2, _CT3_DEL_2]},
        {"sin_conceptos": [_CT3_DEL_2], "movidos": dict.fromkeys(_CT0_DEL_2, losa(2, 2))},
    ],
    ids=["las retira", "las pasa a otro agrupador"],
)
def test_cada_retirada_dice_en_su_renglon_que_ya_no_esta_en_la_vigente_por_su_clase(
    client, las_ct0_del_2
):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    control = _control_de(presupuesto)

    def elegir(opus_id):
        return partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, opus_id)])

    # «LOSA N1», en la rama modelo, con su réplica en el Edificio 3; la CT-3 y las dos CT-0 del
    # Edificio 2, a mano ahí.
    elegir(losa(1, 1))
    de_agrupador = PartidaDeControl.objects.get(renglon__opus_id=losa(3, 1))
    (de_concepto,) = elegir(_CT3_DEL_2).creadas
    (de_varios,) = partidas.juntar(
        control, presupuesto, [renglon_de_opus(presupuesto, c) for c in _CT0_DEL_2], "Contraligas"
    ).creadas
    # Una versión con un edificio menos, sin esa CT-3 y sin esas CT-0 en la cimentación: la
    # cimentación del Edificio 2 sigue, así que solo a la de «LOSA N1» le falta su agrupador.
    publicar_sintetico(obra, con_cimentacion_y_losas(2, **las_ct0_del_2))
    client.force_login(control)

    pendientes = elemento(client.get(_url(presupuesto)).text, "[data-pendientes]")

    assert (
        _texto(elemento(pendientes, "[data-cuantas-retiradas]"))
        == "3 partidas retiradas: ya no están en la versión vigente."
    )
    filas = elementos(elemento(pendientes, "[data-retiradas]"), "[data-partida]")
    assert {
        int(re.search(r'data-partida="(\d+)"', fila).group(1)): _texto(
            elemento(fila, "[data-por-que]")
        )
        for fila in filas
    } == {
        de_agrupador.pk: "su agrupador ya no está",
        de_concepto.pk: "su concepto ya no está",
        de_varios.pk: "ya no le queda ninguno de sus conceptos",
    }
