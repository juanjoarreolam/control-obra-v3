"""Pantalla de partidas: una partida que no se puede quitar, o a la que no se le pueden cambiar
los conceptos, muestra desactivado lo que no se puede hacer y dice por qué (spec #403, «Usos»). La
regla del servidor (`quitar`, `cambiar_conceptos`) no cambia: la pantalla solo la anticipa, con lo
que tienen cargado ella y las que van con ella y con lo ligado a su posición.

Los datos son la cimentación y las losas de `con_cimentacion_y_losas`, con dos edificios (un lote
cada uno; el Edificio 1 es la rama modelo), salvo donde la prueba arma otra historia de
versiones."""

import re

import pytest
from django.contrib.auth import get_user_model

from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    EXCAVACION,
    arriba_de_los_lotes,
    cimentacion,
    con_cimentacion_y_losas,
    con_control_de_obra,
    con_edificios,
    concepto_de_la_cimentacion,
    losa,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    rama_modelo_rehecha,
    renglon_de_opus,
    usos_dobles,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

CONTRATO = "un concepto del contrato"
LIGADA = "a un concepto del contrato"


def _contraligas(presupuesto, edificio: int) -> list:
    return [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(edificio, c)) for c in CONTRALIGAS
    ]


def _con_tres_clases_de_partida(obra, control):
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    partidas.juntar(control, presupuesto, _contraligas(presupuesto, 1), "Contraligas")
    partidas.elegir(
        control,
        presupuesto,
        [
            renglon_de_opus(presupuesto, losa(1, 2)),
            renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, EXCAVACION)),
        ],
    )
    return presupuesto


def _escenario(client):
    """Las contraligas del Edificio 1 juntadas (con su réplica en el Edificio 2), «LOSA N2» del
    Edificio 1 como partida de agrupador (con su réplica) y la excavación del Edificio 1 como
    partida de concepto. Devuelve (presupuesto, contraligas, su réplica, losa, su réplica,
    excavación)."""
    presupuesto, _ = con_control_de_obra(client, _con_tres_clases_de_partida)
    modelo, replica = PartidaDeControl.objects.filter(renglon__isnull=True).order_by("pk")
    return (
        presupuesto,
        modelo,
        replica,
        partida_de_opus(losa(1, 2)),
        partida_de_opus(losa(2, 2)),
        partida_de_opus(concepto_de_la_cimentacion(1, EXCAVACION)),
    )


def _control():
    """Control de obra, el de `con_control_de_obra`."""
    return get_user_model().objects.get(username="de-la-obra")


def _renglon_juntado(html, partida) -> str:
    return elemento(html, f"[data-partida-de-varios-conceptos={partida.pk}]")


def _renglon_de(html, partida) -> str:
    """La fila de la rama de una partida de agrupador o de concepto."""
    return elemento(html, f"[data-opcion={partida.renglon_id}]")


def _controles(html, patron: str) -> list[str]:
    return re.findall(rf"<(?:input|button)[^>]*{patron}[^>]*>", html)


def _desactivados(controles: list[str]) -> list[bool]:
    return [bool(re.search(r"\bdisabled\b", c)) for c in controles]


def test_la_de_varios_conceptos_con_usos_en_ella_y_en_su_replica_sale_desactivada_y_dice_que_tiene(
    client,
):
    presupuesto, modelo, replica, *_ = _escenario(client)

    with usos_dobles("partidas", "requisiciones", CONTRATO) as cargadas:
        cargadas["requisiciones"].add(replica.pk)
        cargadas[CONTRATO].add(modelo.pk)
        renglon = _renglon_juntado(client.get(pantalla_de_partidas(presupuesto)).text, modelo)

    casillas = _controles(renglon, f'name="conceptos-partida-{modelo.pk}"')
    # Las cuatro marcadas y las que se pueden agregar de su agrupador: todas se ven.
    assert len(casillas) > 4
    assert _desactivados(casillas) == [True] * len(casillas)
    assert "Agregarle otros conceptos" in elemento(renglon, "[data-para-agregar]")
    assert _desactivados(_controles(renglon, 'name="cambiar_conceptos"')) == [True]
    assert _desactivados(_controles(renglon, 'name="quitar"')) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == (
        "Tiene requisiciones y un concepto del contrato"
    )
    # Su nombre corto y su etiqueta siguen editables.
    assert _desactivados(_controles(renglon, f'name="nombre-partida-{modelo.pk}"')) == [False]
    assert _desactivados(
        re.findall(rf"<(?:input|select)[^>]*name=\"etiqueta-partida-{modelo.pk}\"[^>]*>", renglon)
    ) == [False]


def test_sin_usos_la_de_varios_conceptos_tiene_todo_activo_y_no_dice_que_tiene(client):
    presupuesto, modelo, replica, *_ = _escenario(client)

    with usos_dobles("partidas", "requisiciones", CONTRATO) as cargadas:
        cargadas["requisiciones"].add(replica.pk)
        client.get(pantalla_de_partidas(presupuesto))
        cargadas["requisiciones"].clear()
        renglon = _renglon_juntado(client.get(pantalla_de_partidas(presupuesto)).text, modelo)

    casillas = _controles(renglon, f'name="conceptos-partida-{modelo.pk}"')
    assert len(casillas) > 4
    assert _desactivados(casillas) == [False] * len(casillas)
    assert _desactivados(_controles(renglon, 'name="cambiar_conceptos"')) == [False]
    assert _desactivados(_controles(renglon, 'name="quitar"')) == [False]
    assert "data-usos" not in renglon


def test_la_de_agrupador_con_avance_en_su_replica_sale_con_quitar_desactivado_y_la_de_concepto_no(
    client,
):
    presupuesto, _, _, de_la_losa, su_replica, excavacion = _escenario(client)

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(su_replica.pk)
        pantalla = client.get(pantalla_de_partidas(presupuesto)).text

    renglon = _renglon_de(pantalla, de_la_losa)
    assert _desactivados(_controles(renglon, 'name="quitar"')) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == "Tiene avance"
    assert _desactivados(_controles(renglon, f'name="nombre-partida-{de_la_losa.pk}"')) == [False]
    # Control positivo: otra partida sin usos conserva «Quitar» activo.
    sin_usos = _renglon_de(pantalla, excavacion)
    assert _desactivados(_controles(sin_usos, 'name="quitar"')) == [False]
    assert "data-usos" not in sin_usos


def test_la_de_concepto_con_requisiciones_sale_con_quitar_desactivado(client):
    presupuesto, *_, excavacion = _escenario(client)

    with usos_dobles("partidas", "requisiciones") as cargadas:
        cargadas["requisiciones"].add(excavacion.pk)
        renglon = _renglon_de(client.get(pantalla_de_partidas(presupuesto)).text, excavacion)

    assert _desactivados(_controles(renglon, 'name="quitar"')) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == "Tiene requisiciones"


def test_la_pantalla_pregunta_los_usos_y_las_ligas_una_vez_y_solo_a_quien_edita(client):
    presupuesto, modelo, replica, *_ = _escenario(client)
    preguntas = []
    residente = crear_usuario("residente")
    asignar(residente, "residente", presupuesto.obra)

    with usos_dobles("partidas", "requisiciones"), usos_dobles("posiciones", LIGADA):
        partidas.registrar_usos_de_partidas(
            "requisiciones", lambda cosas: preguntas.append("usos") or [replica.pk]
        )
        partidas.registrar_ligas_de_posicion(LIGADA, lambda cosas: preguntas.append("ligas") or [])
        renglon = _renglon_juntado(client.get(pantalla_de_partidas(presupuesto)).text, modelo)
        de_control = list(preguntas)
        preguntas.clear()
        # Quien solo ve no tiene qué quitar ni cambiar: no se preguntan.
        client.force_login(residente)
        solo_ve = _renglon_juntado(client.get(pantalla_de_partidas(presupuesto)).text, modelo)

    assert de_control == ["usos", "ligas"]
    assert texto(elemento(renglon, "[data-usos]")) == "Tiene requisiciones"
    assert preguntas == []
    assert "Contraligas" in solo_ve
    assert "data-usos" not in solo_ve


def test_elegir_de_una_vez_los_conceptos_sin_partida_no_pregunta_los_usos(client):
    presupuesto, *_ = _escenario(client)
    preguntas = []
    antes = PartidaDeControl.objects.count()

    with usos_dobles("partidas", "requisiciones"):
        partidas.registrar_usos_de_partidas(
            "requisiciones", lambda cosas: preguntas.append("usos") or []
        )
        partidas.elegir_los_conceptos_sin_partida(_control(), presupuesto)

    assert preguntas == []
    # Control: sí eligió.
    assert PartidaDeControl.objects.count() > antes


def _sucesor_con_la_clave_retirada(obra, control):
    """Tres edificios con las contraligas juntadas en el 1; una versión retira el Edificio 1 y la
    rama modelo pasa al 2, cuya partida manda en la posición con la clave retirada."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    partidas.juntar(control, presupuesto, _contraligas(presupuesto, 1), "Contraligas")
    publicar_sintetico(obra, con_cimentacion_y_losas(3, sin_edificios=(1,)))
    return presupuesto


def test_lo_ligado_a_la_posicion_de_una_clave_retirada_desactiva_quitar_y_guardar_y_lo_dice(
    client,
):
    presupuesto, _ = con_control_de_obra(client, _sucesor_con_la_clave_retirada)
    retirada, del_2, _ = PartidaDeControl.objects.order_by("pk")

    with (
        usos_dobles("partidas", CONTRATO) as cargadas,
        usos_dobles("posiciones", LIGADA) as ligadas,
    ):
        # Cobro guarda la clave: la retirada es la que está ligada, y lo que tiene cargado de
        # antes no impide quitar las vigentes.
        cargadas[CONTRATO].add(retirada.pk)
        ligadas[LIGADA].add(retirada.pk)
        renglon = _renglon_juntado(client.get(pantalla_de_partidas(presupuesto)).text, del_2)
        with pytest.raises(partidas.QuitarRechazado) as rechazo:
            partidas.quitar(_control(), del_2)
        ligadas[LIGADA].clear()
        sin_liga = _renglon_juntado(client.get(pantalla_de_partidas(presupuesto)).text, del_2)

    assert _desactivados(_controles(renglon, 'name="quitar"')) == [True]
    assert _desactivados(_controles(renglon, 'name="cambiar_conceptos"')) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == (
        "Su posición está ligada a un concepto del contrato"
    )
    # La pantalla dice lo mismo que el rechazo del servidor.
    assert str(rechazo.value).endswith(": su posición está ligada a un concepto del contrato.")
    # Control: sin la liga, lo que la clave retirada tiene cargado no desactiva nada.
    assert _desactivados(_controles(sin_liga, 'name="quitar"')) == [False]
    assert _desactivados(_controles(sin_liga, 'name="cambiar_conceptos"')) == [False]
    assert "data-usos" not in sin_liga


def _el_1_volvio(obra, control):
    """Tres edificios con sus cuatro muros elegidos en el 1; una versión lo retira (lo sucede el
    2) y otra lo trae de vuelta: sus partidas, claves de su posición, quedan como réplicas."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    publicar_sintetico(obra, con_edificios(3))
    return presupuesto


def test_el_avance_de_la_clave_del_lote_que_vuelve_desactiva_quitar_en_la_que_manda(client):
    presupuesto, _ = con_control_de_obra(client, _el_1_volvio)
    la_que_volvio, manda, otra = (partida_de_opus(i) for i in (1020, 2020, 2030))

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(la_que_volvio.pk)
        pantalla = client.get(pantalla_de_partidas(presupuesto)).text

    renglon = _renglon_de(pantalla, manda)
    assert _desactivados(_controles(renglon, 'name="quitar"')) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == "Tiene avance"
    # Control: la de otra posición del mismo lote sigue con «Quitar» activo.
    assert _desactivados(_controles(_renglon_de(pantalla, otra), 'name="quitar"')) == [False]


def _dos_de_una_posicion_en_el_edificio_1(obra, control):
    """«Muro N1» del sucesor (3020) sale solo al Edificio 1 rehecho, que ya tiene la suya
    (51020): las dos quedan de más, y la del 51020 manda en la posición."""
    presupuesto = rama_modelo_rehecha(obra, control)
    publicar_sintetico(obra, con_edificios(4, rehechos=(1,), movidos={3020: 51000}))
    return presupuesto


def test_la_que_quedo_de_mas_y_manda_se_quita_sola_aunque_otra_de_su_posicion_tenga_avance(
    client,
):
    presupuesto, lotes = con_control_de_obra(client, _dos_de_una_posicion_en_el_edificio_1)
    de_mas, la_otra, del_4 = (partida_de_opus(i) for i in (51020, 3020, 4020))
    url = pantalla_de_partidas(presupuesto, lotes[51000])

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(del_4.pk)
        libre = _renglon_de(client.get(url).text, de_mas)
        cargadas["avance"].add(de_mas.pk)
        con_avance = client.get(url).text

    # Quitarla quita solo esa (`quitar`): lo que tienen las demás de su posición no lo impide.
    assert _desactivados(_controles(libre, 'name="quitar"')) == [False]
    assert "data-usos" not in libre
    # Control: con avance en ella, sí; y la otra de su lote, sin nada, no.
    assert _desactivados(_controles(_renglon_de(con_avance, de_mas), 'name="quitar"')) == [True]
    assert _desactivados(_controles(_renglon_de(con_avance, la_otra), 'name="quitar"')) == [False]


def _dos_de_varios_conceptos_en_el_edificio_3(obra, control):
    """Las contraligas juntadas en el Edificio 1 de tres; una versión lo retira (lo sucede el 2) y
    otra pasa la cimentación del 2 al Edificio 3, que ya tiene la suya: las dos quedan de más."""
    presupuesto = _sucesor_con_la_clave_retirada(obra, control)
    publicar_sintetico(
        obra, con_cimentacion_y_losas(3, sin_edificios=(1,), movidos={cimentacion(2): 3000})
    )
    return presupuesto


def test_a_la_de_varios_conceptos_de_mas_no_se_le_cambian_los_conceptos_pero_si_se_quita(client):
    presupuesto, lotes = con_control_de_obra(client, _dos_de_varios_conceptos_en_el_edificio_3)
    _, del_2, del_3 = PartidaDeControl.objects.order_by("pk")

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(del_2.pk)
        renglon = _renglon_juntado(
            client.get(pantalla_de_partidas(presupuesto, lotes[3000])).text, del_3
        )
        # La regla del servidor: cambiar sus conceptos cambia las de su posición; quitarla, no.
        with pytest.raises(partidas.EleccionRechazada):
            partidas.cambiar_conceptos(_control(), del_3, _contraligas(presupuesto, 3)[:2])
        assert partidas.quitar(_control(), del_3) == [del_3]

    casillas = _controles(renglon, f'name="conceptos-partida-{del_3.pk}"')
    assert len(casillas) >= 4
    assert _desactivados(casillas) == [True] * len(casillas)
    assert _desactivados(_controles(renglon, 'name="cambiar_conceptos"')) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == "Tiene avance"
    assert _desactivados(_controles(renglon, 'name="quitar"')) == [False]


def _dos_cimentaciones_fuera_de_los_lotes(obra, control):
    """Muros y Cimentación elegidas en el Edificio 1, con réplicas en el 2 y el 3; una versión
    sube la Cimentación del 2 (13) y la del 3 (33) arriba de los lotes."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    publicar_sintetico(obra, arriba_de_los_lotes(13, 33))
    return presupuesto


def test_la_que_quedo_fuera_de_los_lotes_con_avance_sale_con_quitar_desactivado_y_la_otra_no(
    client,
):
    presupuesto, _ = con_control_de_obra(client, _dos_cimentaciones_fuera_de_los_lotes)
    con_avance, sin_nada = partida_de_opus(13), partida_de_opus(33)

    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(con_avance.pk)
        pantalla = client.get(pantalla_de_partidas(presupuesto)).text

    fuera = elemento(pantalla, "[data-fuera-de-los-lotes]")
    renglon = elemento(fuera, f"[data-partida={con_avance.pk}]")
    assert _desactivados(_controles(renglon, 'name="quitar"')) == [True]
    assert texto(elemento(renglon, "[data-usos]")) == "Tiene avance"
    # Control: la otra, sin nada cargado, se puede quitar.
    libre = elemento(fuera, f"[data-partida={sin_nada.pk}]")
    assert _desactivados(_controles(libre, 'name="quitar"')) == [False]
    assert "data-usos" not in libre
