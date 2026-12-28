"""La rama modelo nunca queda retirada (enmienda del 2026-11-03 al ADR 0011, #394): si una versión
retira su lote, la sucede el lote vigente con más réplicas, y en cada posición la partida de ese
lote pasa a ser la que se edita y se replica. La posición conserva su identidad.

El escenario es `rama_modelo_rehecha`: el Edificio 1 (la rama modelo) rehecho en Opus con otros
ID, el Edificio 2 con una réplica menos («Muro PB») y los Edificios 3 y 4 empatados: «el de más
réplicas» da el 3, «el primero del árbol» daría el 2 y «el último de los empatados», el 4."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import ConceptoDeLaPartida, PartidaDeControl
from presupuesto.publicacion import revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT0_25X35,
    CT0_25X40,
    CT3_25X40,
    EXCAVACION,
    archivo_sintetico,
    con_cimentacion_y_losas,
    con_control_de_obra,
    con_edificios,
    concepto_de_la_cimentacion,
    de_cada_posicion,
    edificio_1_rehecho,
    edificio_3_dentro_del_1,
    edificio_4_en_lugar_del_3,
    etiqueta_y_nombre_corto,
    losa,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_con_menos_replicas_en_el_2,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    publicacion_sintetica,
    publicar_sintetico,
    rama_modelo_rehecha,
    renglon_de_opus,
    usos_dobles,
)
from tests.elementos import elemento, elementos, mensajes

pytestmark = pytest.mark.django_db


@pytest.fixture
def control():
    return crear_usuario("control")


def _conceptos(partida: PartidaDeControl) -> list[int]:
    """Los ID de Opus de los conceptos de una partida de varios conceptos."""
    return list(
        ConceptoDeLaPartida.objects.filter(partida=partida).values_list(
            "renglon__opus_id", flat=True
        )
    )


def test_la_rama_modelo_la_sucede_el_lote_con_mas_replicas_no_el_primero_del_arbol(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000


def test_una_segunda_sucesion_cuenta_las_replicas_por_posicion(control):
    """Después de la primera, las réplicas llevan la clave como modelo, no la partida del
    sucesor: contarlas por `modelo` igual a su pk daría cero en todos los lotes. Al retirar el
    Edificio 3, el 1 rehecho y el 4 empatan con cuatro; el 2 tiene tres."""
    obra = crear_obra()
    presupuesto = rama_modelo_rehecha(obra, control)
    claves = {p.nombre: p.clave for p in vigente.posiciones(presupuesto)}

    publicar_sintetico(obra, con_edificios(4, rehechos=(1,), sin=(3,)))

    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 51000
    assert {p.nombre: p.clave for p in vigente.posiciones(presupuesto)} == claves
    # Y lo que se edita es la del lote nuevo: la del 2 sigue siendo réplica.
    partidas.etiquetar(control, presupuesto, {partida_de_opus(51020): "N5"})
    assert etiqueta_y_nombre_corto(2020, 4020) == [("N5", ""), ("N5", "")]
    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en la rama modelo"):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(2020): "N6"})


def test_cada_posicion_conserva_su_clave_y_el_lote_nuevo_recibe_sus_replicas_del_sucesor(control):
    obra = crear_obra()
    presupuesto = prototipo_con_menos_replicas_en_el_2(obra, control)
    claves = {p.nombre: p.clave for p in vigente.posiciones(presupuesto)}
    partidas.nombrar(control, presupuesto, {claves["Muro PB"]: "De planta baja"})

    publicada = publicacion_sintetica(obra, edificio_1_rehecho())

    # El lote nuevo recibe «Muro PB» aunque el Edificio 2 no la tenga: la réplica parte del sucesor.
    assert de_cada_posicion(presupuesto) == {
        "De planta baja": [51010, 3010, 4010],
        "Muro N1": [51020, 2020, 3020, 4020],
        "Muro N2": [51030, 2030, 3030, 4030],
        "Muro N3": [51040, 2040, 3040, 4040],
    }
    # La clave sigue siendo la partida retirada, no la del sucesor.
    assert {p.nombre: p.clave for p in vigente.posiciones(presupuesto)} == {
        "De planta baja": claves["Muro PB"],
        "Muro N1": claves["Muro N1"],
        "Muro N2": claves["Muro N2"],
        "Muro N3": claves["Muro N3"],
    }
    assert set(claves.values()) == {p.pk for p in vigente.partidas_retiradas(presupuesto)}
    # La posición de una sola partida también la junta, desde la del sucesor o la de una réplica.
    for opus_id in (3020, 51020):
        posicion = vigente.posicion(partida_de_opus(opus_id))
        assert posicion.clave == claves["Muro N1"]
        assert [p.renglon.opus_id for p in posicion.partidas] == [51020, 2020, 3020, 4020]
    assert [(p.renglon.opus_id, p.etiqueta, p.modelo_id) for p in publicada.replica.creadas] == [
        (51010, "PB", claves["Muro PB"]),
        (51020, "N1", claves["Muro N1"]),
        (51030, "N2", claves["Muro N2"]),
        (51040, "N3", claves["Muro N3"]),
    ]
    assert publicada.replica.sin_casar == []


def test_la_etiqueta_y_el_nombre_corto_se_cambian_en_el_sucesor_y_van_a_sus_replicas(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    cambiadas = partidas.etiquetar(control, presupuesto, {partida_de_opus(3020): "N5"})
    nombradas = partidas.nombrar(control, presupuesto, {partida_de_opus(3020): "Muro uno"})

    assert etiqueta_y_nombre_corto(51020, 2020, 3020, 4020) == [("N5", "Muro uno")] * 4
    assert len(cambiadas) == len(nombradas) == 4
    # Otra posición no cambia, ni la clave retirada, que conserva lo que tenía.
    assert etiqueta_y_nombre_corto(3030, 1020) == [("N2", ""), ("N1", "")]


@pytest.mark.parametrize("renglon", [2020, 51020, 1020], ids=["replica", "lote nuevo", "clave"])
def test_lo_demas_de_la_posicion_se_cambia_en_la_rama_modelo(control, renglon):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    with pytest.raises(partidas.EtiquetaRechazada, match="se cambia en la rama modelo"):
        partidas.etiquetar(control, presupuesto, {partida_de_opus(renglon): "N5"})
    with pytest.raises(partidas.NombreRechazado, match="se cambia en la rama modelo"):
        partidas.nombrar(control, presupuesto, {partida_de_opus(renglon): "Muro uno"})

    assert etiqueta_y_nombre_corto(3020) == [("N1", "")]


def test_quitar_en_el_sucesor_quita_su_posicion_menos_la_clave_retirada(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    quitadas = partidas.quitar(control, partida_de_opus(3020))

    assert sorted(p.renglon.opus_id for p in quitadas) == [2020, 3020, 4020, 51020]
    assert partida_de_opus(1020) in vigente.partidas_retiradas(presupuesto)
    # Control: las demás posiciones siguen, y sus partidas y su clave.
    assert de_cada_posicion(presupuesto)["Muro N2"] == [51030, 2030, 3030, 4030]


def test_quitar_una_replica_del_sucesor_quita_solo_esa(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    quitadas = partidas.quitar(control, partida_de_opus(2020))

    assert [p.renglon.opus_id for p in quitadas] == [2020]
    assert de_cada_posicion(presupuesto)["Muro N1"] == [51020, 3020, 4020]


def test_quitar_en_el_sucesor_se_rechaza_si_una_de_las_que_se_quitan_tiene_algo_cargado(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    with usos_dobles("partidas", "requisiciones") as cargadas:
        cargadas["requisiciones"].add(partida_de_opus(2020).pk)
        with pytest.raises(partidas.QuitarRechazado, match="tiene requisiciones"):
            partidas.quitar(control, partida_de_opus(3020))

    assert de_cada_posicion(presupuesto)["Muro N1"] == [51020, 2020, 3020, 4020]


def test_lo_que_la_clave_tiene_cargado_de_antes_no_impide_quitar_en_el_sucesor(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    with usos_dobles("partidas", "requisiciones", "avance") as cargadas:
        cargadas["requisiciones"].add(partida_de_opus(1020).pk)
        cargadas["avance"].add(partida_de_opus(1020).pk)
        partidas.quitar(control, partida_de_opus(3020))

    assert "Muro N1" not in de_cada_posicion(presupuesto)


def test_quitar_en_el_sucesor_se_rechaza_si_su_posicion_esta_ligada(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    with usos_dobles("posiciones", "a un concepto del contrato") as ligadas:
        ligadas["a un concepto del contrato"].add(partida_de_opus(1020).pk)
        with pytest.raises(
            partidas.QuitarRechazado, match="su posición está ligada a un concepto del contrato"
        ):
            partidas.quitar(control, partida_de_opus(3020))
        # Control: la réplica sola sí se quita (la liga es de la posición, que sigue), y otra
        # posición del sucesor también.
        partidas.quitar(control, partida_de_opus(2020))
        partidas.quitar(control, partida_de_opus(3030))

    assert de_cada_posicion(presupuesto)["Muro N1"] == [51020, 3020, 4020]
    assert "Muro N2" not in de_cada_posicion(presupuesto)


def test_los_niveles_del_prototipo_salen_de_las_partidas_del_sucesor(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)

    assert vigente.etiquetas(presupuesto) == ["PB", "N1", "N2", "N3"]
    partidas.etiquetar(control, presupuesto, {partida_de_opus(3020): "N5"})
    assert vigente.etiquetas(presupuesto) == ["PB", "N5", "N2", "N3"]
    # Control: no quedan pendientes de la rama modelo; solo las claves retiradas.
    pendientes = partidas.pendientes(presupuesto)
    assert pendientes.fuera_de_la_rama_modelo == []
    assert pendientes.comparten_lote == pendientes.llegaron_con_su_lote == []
    assert sorted(p.renglon.opus_id for p in pendientes.retiradas) == [1010, 1020, 1030, 1040]


def test_en_la_pantalla_la_partida_del_sucesor_sale_con_sus_campos_y_las_demas_como_replicas(
    client,
):
    presupuesto, lotes = con_control_de_obra(client, rama_modelo_rehecha)
    del_3, del_2 = partida_de_opus(3020), partida_de_opus(2020)

    rama = elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-rama]")
    otra = elemento(client.get(pantalla_de_partidas(presupuesto, lotes[2000])).text, "[data-rama]")

    assert 'id="la-rama">Rama modelo: Entrega de Edificio 3</h2>' in rama
    renglon = elemento(rama, f"[data-opcion={renglon_de_opus(presupuesto, 3020).pk}]")
    assert f'name="nombre-partida-{del_3.pk}"' in renglon
    assert f'name="etiqueta-partida-{del_3.pk}"' in renglon
    assert f'name="quitar" value="{del_3.pk}"' in renglon
    assert "se cambia en la rama modelo" not in renglon
    assert 'id="la-rama">Entrega de Edificio 2</h2>' in otra
    renglon = elemento(otra, f"[data-opcion={renglon_de_opus(presupuesto, 2020).pk}]")
    assert f'name="nombre-partida-{del_2.pk}"' not in renglon
    assert f'name="etiqueta-partida-{del_2.pk}"' not in renglon
    assert "se cambia en la rama modelo" in renglon


def test_en_la_pantalla_guardar_en_el_sucesor_cuenta_las_replicas_de_su_posicion(client):
    presupuesto, _ = con_control_de_obra(client, rama_modelo_rehecha)
    del_3 = partida_de_opus(3020)

    respuesta = client.post(
        pantalla_de_partidas(presupuesto),
        {f"etiqueta-partida-{del_3.pk}": "N5", f"nombre-partida-{del_3.pk}": "Muro uno"},
        follow=True,
    )

    assert mensajes(respuesta.text) == [
        "1 etiqueta de ubicación cambiada y 3 réplicas en los demás lotes.",
        "1 nombre corto cambiado y 3 réplicas en los demás lotes.",
    ]
    assert etiqueta_y_nombre_corto(51020, 2020, 3020, 4020) == [("N5", "Muro uno")] * 4


def test_en_la_pantalla_quitar_en_el_sucesor_cuenta_los_lotes_de_su_posicion(client):
    presupuesto, _ = con_control_de_obra(client, rama_modelo_rehecha)

    respuesta = client.post(
        pantalla_de_partidas(presupuesto), {"quitar": partida_de_opus(3020).pk}, follow=True
    )

    assert mensajes(respuesta.text) == ["Muro N1 quitada en 4 lotes."]
    assert "Muro N1" not in de_cada_posicion(presupuesto)


def test_lo_que_se_elige_en_el_sucesor_se_replica_en_los_demas_lotes(control):
    presupuesto = rama_modelo_rehecha(crear_obra(), control)
    partidas.quitar(control, partida_de_opus(3020))

    eleccion = partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 3020)])

    assert sorted(p.renglon.opus_id for p in eleccion.creadas) == [2020, 3020, 4020, 51020]
    # Es una posición nueva: su clave es la partida elegida.
    assert {p.modelo_id for p in eleccion.creadas} == {None, partida_de_opus(3020).pk}
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000


def test_una_partida_de_varios_conceptos_se_cambia_en_el_sucesor(client):
    obra = crear_obra()
    usuario = crear_usuario("de-la-obra")
    asignar(usuario, "control-de-obra", obra)
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    partidas.juntar(
        usuario,
        presupuesto,
        [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, c)) for c in CONTRALIGAS],
        "Contraligas",
    )
    del_1, del_2, del_3 = PartidaDeControl.objects.order_by("pk")

    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(1,)))

    # El Edificio 2 y el 3 empatan: gana el primero del árbol.
    client.force_login(usuario)
    rama = elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-rama]")
    assert 'id="la-rama">Rama modelo: Entrega de Edificio 2</h2>' in rama
    renglon = elemento(rama, f"[data-partida-de-varios-conceptos={del_2.pk}]")
    assert f'name="cambiar_conceptos" value="{del_2.pk}"' in renglon
    assert f'name="nombre-partida-{del_2.pk}"' in renglon

    otra = client.get(pantalla_de_partidas(presupuesto, vigente.lotes(presupuesto)[1])).text
    renglon = elemento(otra, f"[data-partida-de-varios-conceptos={del_3.pk}]")
    assert "cambiar_conceptos" not in renglon
    assert "se cambia en la rama modelo" in renglon

    conceptos = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(2, c))
        for c in (CT0_25X40, CT3_25X40)
    ]
    cambio = partidas.cambiar_conceptos(usuario, del_2, conceptos)

    assert [p.pk for p in cambio.cambiadas] == [del_2.pk, del_3.pk]
    assert sorted(_conceptos(del_3)) == [
        concepto_de_la_cimentacion(3, CT0_25X40),
        concepto_de_la_cimentacion(3, CT3_25X40),
    ]
    # La clave retirada conserva sus conceptos.
    assert len(_conceptos(del_1)) == len(CONTRALIGAS)
    # Una réplica no se cambia, ni la clave retirada.
    for otra_partida in (del_3, del_1):
        with pytest.raises(partidas.EleccionRechazada, match="se cambian en la rama modelo"):
            partidas.cambiar_conceptos(usuario, otra_partida, conceptos)


def test_cambiar_los_conceptos_en_el_sucesor_se_rechaza_si_su_posicion_esta_ligada(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    partidas.juntar(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, c)) for c in CONTRALIGAS],
        "Contraligas",
    )
    del_1, del_2, _ = PartidaDeControl.objects.order_by("pk")
    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(1,)))
    conceptos = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(2, c))
        for c in (CT0_25X40, CT3_25X40)
    ]

    with usos_dobles("posiciones", "a un concepto del contrato") as ligadas:
        ligadas["a un concepto del contrato"].add(del_1.pk)
        with pytest.raises(partidas.EleccionRechazada, match="su posición está ligada"):
            partidas.cambiar_conceptos(control, del_2, conceptos)
        # Control: sin la liga, se cambia.
        ligadas["a un concepto del contrato"].clear()
        partidas.cambiar_conceptos(control, del_2, conceptos)

    assert len(_conceptos(del_2)) == len(conceptos)


def test_la_replica_nueva_al_cambiar_los_conceptos_en_el_sucesor_lleva_la_clave_de_su_posicion(
    control,
):
    obra = crear_obra()
    # El Edificio 3 no trae las CT-0: no tiene réplica de las dos juntas.
    faltan = [concepto_de_la_cimentacion(3, c) for c in (CT0_25X40, CT0_25X35)]
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3, sin_conceptos=faltan)
    del_1, del_2 = partidas.juntar(
        control,
        presupuesto,
        [
            renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, c))
            for c in (CT0_25X40, CT0_25X35)
        ],
        "Contraligas",
    ).creadas
    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(1,), sin_conceptos=faltan))

    cambio = partidas.cambiar_conceptos(
        control,
        del_2,
        [
            renglon_de_opus(presupuesto, concepto_de_la_cimentacion(2, c))
            for c in (CT0_25X40, CT3_25X40)
        ],
    )

    (_, nueva) = cambio.cambiadas
    assert nueva.lote.nombre == "Entrega de Edificio 3"
    assert _conceptos(nueva) == [concepto_de_la_cimentacion(3, CT3_25X40)]
    # La clave es la partida retirada con que nació la posición, no la que se cambió.
    assert nueva.modelo == del_1
    assert [[p.pk for p in posicion.partidas] for posicion in vigente.posiciones(presupuesto)] == [
        [del_2.pk, nueva.pk]
    ]


def test_juntar_en_el_sucesor_sustituye_las_partidas_de_su_posicion_menos_la_clave(control):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    excavacion, ct0 = EXCAVACION, CT0_25X40
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, c)) for c in (excavacion, ct0)],
    )
    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(1,)))
    conceptos = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(2, c)) for c in (excavacion, ct0)
    ]

    with usos_dobles("posiciones", "a un concepto del contrato") as ligadas:
        ligadas["a un concepto del contrato"].add(
            partida_de_opus(concepto_de_la_cimentacion(1, ct0)).pk
        )
        with pytest.raises(partidas.EleccionRechazada, match="su posición está ligada"):
            partidas.juntar(control, presupuesto, conceptos, "Excavar y colar")

    eleccion = partidas.juntar(control, presupuesto, conceptos, "Excavar y colar")

    assert len(eleccion.creadas) == 2  # la del Edificio 2 y su réplica en el 3
    assert not PartidaDeControl.objects.filter(
        renglon__opus_id__in=[
            concepto_de_la_cimentacion(n, c) for n in (2, 3) for c in (excavacion, ct0)
        ]
    ).exists()
    # Las claves retiradas siguen: conservan lo ya cargado.
    assert partida_de_opus(concepto_de_la_cimentacion(1, ct0)).lote.renglon.opus_id == 1000


_SALE_Y_PASA_AL_3 = (
    "La rama modelo «Entrega de Edificio 1» sale de esta versión; pasa a «Entrega de Edificio 3»."
)


def test_la_revision_avisa_que_la_rama_modelo_sale_y_quien_la_sucede_y_se_ve_al_publicar(client):
    obra = crear_obra()
    prototipo_con_menos_replicas_en_el_2(obra, crear_usuario("control-de-la-obra"))
    administrador = crear_administrador()
    archivo = subir(administrador, obra, "rehecho.json.gz", edificio_1_rehecho())
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(administrador)

    revision = client.get(url)
    publicada = client.post(url, {}, follow=True)

    assert _SALE_Y_PASA_AL_3 in elemento(revision.text, "[data-sucesion]")
    assert _SALE_Y_PASA_AL_3 in mensajes(publicada.text)
    assert obra.presupuestos.get().versiones.count() == 2  # no bloquea


def test_si_ningun_lote_tiene_replicas_la_rama_modelo_sera_el_proximo_lote_en_que_se_elija(
    client, control
):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 31)])
    partidas.quitar(control, partida_de_opus(21))
    partidas.quitar(control, partida_de_opus(11))
    administrador = crear_administrador()
    archivo = subir(administrador, obra, "sin-el-3.json.gz", edificio_4_en_lugar_del_3())
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(administrador)
    aviso = (
        "La rama modelo «Entrega de Edificio 3» sale de esta versión; ningún lote tiene sus "
        "réplicas: será el próximo lote en que se elija."
    )

    revision = client.get(url)
    publicada = client.post(url, {}, follow=True)

    assert aviso in elemento(revision.text, "[data-sucesion]")
    assert aviso in mensajes(publicada.text)
    assert vigente.rama_modelo(presupuesto).lote is None
    # El próximo lote en que se elija es la rama modelo, y lo elegido se replica desde ahí.
    eleccion = partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 11)])
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 10
    assert sorted(p.renglon.opus_id for p in eleccion.creadas) == [11, 21, 51]


def test_una_version_que_no_retira_la_rama_modelo_no_avisa_ni_la_cambia(client, control):
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=4)
    rama = vigente.rama_modelo(presupuesto).lote
    administrador = crear_administrador()
    # Se retira el Edificio 2, que no es la rama modelo.
    archivo = subir(administrador, obra, "sin-el-2.json.gz", con_edificios(4, sin=(2,)))
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(administrador)

    revision = client.get(url)
    publicada = client.post(url, {}, follow=True)

    assert elementos(revision.text, "[data-sucesion]") == []
    assert "Versión 2" in elemento(revision.text, "#la-version")
    avisos = mensajes(publicada.text)
    assert [m for m in avisos if m.startswith("Versión 2 de") and "publicada" in m]
    assert not [m for m in avisos if "rama modelo" in m]
    assert vigente.rama_modelo(presupuesto).lote == rama
    assert rama.renglon.opus_id == 1000


def test_un_lote_nuevo_nunca_sucede_a_la_rama_modelo_aunque_le_lleguen_mas_replicas(control):
    """El Edificio 3 pasa a ser el 4, un lote nuevo, sin tocar sus partidas: el 4 llega con dos
    réplicas y el Edificio 2, que no cambia, tiene una."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    partidas.quitar(control, partida_de_opus(13))
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if rid == 20 or 21 <= rid <= 24:  # El Edificio 1 se rehace, con otros ID.
            renglon = {**renglon, "RenglonDePresupuestoId": rid + 40}
            if rid != 20:
                renglon["RenglonPadreId"] += 40
        if rid == 30:
            renglon = {
                **renglon,
                "RenglonDePresupuestoId": 50,
                "Descripcion": "Entrega de Edificio 4",
            }
        if rid in (31, 33):
            renglon = {**renglon, "RenglonPadreId": 50}
        renglones.append(renglon)

    publicar_sintetico(obra, archivo_sintetico(renglones=renglones))

    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 10


def test_las_partidas_que_llegan_con_el_lote_no_cuentan_como_replicas_y_quedan_pendientes(control):
    """El Edificio 3 (la rama modelo) entra al 1, que se queda con tres partidas: la réplica de
    «Muros» y las dos que llegan con el lote. El 2 tiene sus dos réplicas: lo sucede el 2."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (31, 33)])
    partidas.quitar(control, partida_de_opus(23))
    archivo = subir(crear_administrador(), obra, "dentro.json.gz", edificio_3_dentro_del_1())

    revision = revisar(archivo, presupuesto)
    publicar_sintetico(obra, edificio_3_dentro_del_1())

    assert revision.sucesion.pasa_a.renglon.opus_id == 10
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 10
    assert sorted(p.renglon.opus_id for p in revision.fuera_de_la_rama_modelo) == [31, 33]
    pendientes = partidas.pendientes(presupuesto).fuera_de_la_rama_modelo
    assert sorted(p.renglon.opus_id for p in pendientes) == [31, 33]


def test_la_sucesion_cuenta_solo_las_posiciones_que_se_editan_en_la_rama_que_se_va(control):
    """Una versión le retira «Muro N3» a la rama modelo (el Edificio 1): esa posición se edita en el
    2. Otra retira el 1. El 2 tiene esa y dos más, y el 3, las tres que se editan en la rama:
    contando por la partida retirada, que sigue en ese lote, empatarían y ganaría el 2."""
    obra = crear_obra()
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    for opus_id in (2030, 3040):
        partidas.quitar(control, partida_de_opus(opus_id))
    publicar_sintetico(obra, con_edificios(3, formas={1: ("PB", "N1", "N2")}))
    la_rama = vigente.rama_modelo(presupuesto)
    assert la_rama.lote.renglon.opus_id == 1000
    assert la_rama.en_otro_lote == [partida_de_opus(2040)]
    sin_el_1 = con_edificios(3, sin=(1,))
    archivo = subir(crear_administrador(), obra, "sin-el-1.json.gz", sin_el_1)

    revision = revisar(archivo, presupuesto)
    publicar_sintetico(obra, sin_el_1)

    assert revision.sucesion.pasa_a.renglon.opus_id == 3000
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000


def test_lo_que_la_version_saca_de_su_agrupador_no_cuenta_antes_ni_despues_de_publicar(control):
    """El Edificio 1 (la rama modelo) se retira y el 2 pierde sus contraligas, que pasan a «LOSA
    N2»: su partida de varios conceptos queda retirada. Con ella, el 2 empataría con el 3."""
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    partidas.juntar(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, c)) for c in CONTRALIGAS],
        "Contraligas",
    )
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, losa(1, 1))])
    contenido = con_cimentacion_y_losas(
        3,
        sin_edificios=(1,),
        movidos={concepto_de_la_cimentacion(2, c): losa(2, 2) for c in CONTRALIGAS},
    )
    archivo = subir(crear_administrador(), obra, "sin-el-1.json.gz", contenido)

    revision = revisar(archivo, presupuesto)
    publicar_sintetico(obra, contenido)

    assert revision.sucesion.pasa_a.renglon.opus_id == 3000
    assert vigente.rama_modelo(presupuesto).lote.renglon.opus_id == 3000


def test_la_revision_avisa_las_que_salen_de_la_rama_modelo_tambien_en_el_sucesor(control):
    """«Muro N1» del Edificio 3 (el sucesor) pasa al Edificio 4: lleva la clave como modelo, y
    aun así la revisión dice que sale de la rama modelo. Control: otra partida no sale."""
    obra = crear_obra()
    presupuesto = rama_modelo_rehecha(obra, control)
    movido = con_edificios(4, rehechos=(1,), movidos={3020: 4000})
    archivo = subir(crear_administrador(), obra, "movido.json.gz", movido)

    revision = revisar(archivo, presupuesto)

    assert revision.sucesion is None
    assert [p.renglon.opus_id for p in revision.fuera_de_la_rama_modelo] == [3020]
