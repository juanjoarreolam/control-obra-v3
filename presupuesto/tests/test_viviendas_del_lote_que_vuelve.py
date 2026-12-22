"""Las viviendas del lote que una versión trae de vuelta con sus mismos ID (spec #808, ticket
#809): sin excepciones recibe las del prototipo de hoy; con ellas conserva las suyas y la
publicación lo nombra."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente, viviendas
from presupuesto.models import Lote, ViviendaDelLote
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    NIVELES_DE_CUATRO,
    administrador_que_publica,
    con_edificios,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

NORTE_Y_SUR = {nivel: ["Norte", "Sur"] for nivel in NIVELES_DE_CUATRO}
SOLO_NORTE = {nivel: ["Norte"] for nivel in NIVELES_DE_CUATRO}
SIN_REPLICAR = "No se replicaron las viviendas del prototipo"


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def control(arboleda):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", arboleda)
    return usuario


def _lote(presupuesto, n: int) -> Lote:
    """El lote del Edificio `n`, vigente o retirado."""
    return Lote.objects.get(renglon__presupuesto=presupuesto, renglon__opus_id=1000 * n)


def _la_de(lote, etiqueta, orientacion):
    (vivienda,) = [
        v
        for nivel in viviendas.del_lote(lote).niveles
        for v in nivel.viviendas
        if (v.etiqueta, v.orientacion) == (etiqueta, orientacion)
    ]
    return vivienda


def _quitar(lote, etiqueta, orientacion):
    viviendas.quitar(_la_de(lote, etiqueta, orientacion))


def _caso_base(arboleda, control, *, edificios=3, retira=(3,), quitar_sur_de_n3=()):
    """El prototipo de cuatro niveles de `edificios` edificios con Norte y Sur en cada nivel (8
    por lote); control de obra quita la Sur de N3 de los de `quitar_sur_de_n3`. La versión 2
    retira los de `retira` (y, con tres edificios, trae el 4 nuevo); después control de obra
    guarda solo Norte en cada nivel. Devuelve el presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=edificios)
    viviendas.guardar_prototipo(control, presupuesto, NORTE_Y_SUR)
    for n in quitar_sur_de_n3:
        _quitar(_lote(presupuesto, n), "N3", "Sur")
    publicar_sintetico(arboleda, con_edificios(max(edificios, 4), sin=retira))
    viviendas.guardar_prototipo(control, presupuesto, SOLO_NORTE)
    return presupuesto


def _publicar_en_pantalla(client, obra, contenido: bytes) -> list[str]:
    """Publica `contenido` desde la revisión, como el administrador; los mensajes que lee."""
    administrador = administrador_que_publica()
    archivo = subir(administrador, obra, "version.json.gz", contenido)
    client.force_login(administrador)
    publicada = client.post(reverse("presupuesto:revisar", args=[archivo.pk]), {}, follow=True)
    leidos = mensajes(publicada.text)
    assert leidos[0].startswith("Versión 3 de "), leidos
    return leidos


def _viviendas_de(client, control, presupuesto) -> str:
    client.force_login(control)
    return client.get(reverse("presupuesto:viviendas", args=[presupuesto.pk])).text


def _de_la_obra(html: str) -> str:
    return texto(elemento(html, "[data-cuantas-viviendas]"))


def _fila(html: str, lote) -> str:
    return texto(elemento(html, f"[data-viviendas-del-lote={lote.pk}]"))


def _por_nivel(lote) -> list[tuple[str, str]]:
    return [(v.etiqueta, v.orientacion) for v in vigente.viviendas([lote])[lote.pk]]


def _guardadas(lote) -> list[tuple[str, str]]:
    """Las de su ficha como quedaron guardadas, cuenten o no (un lote retirado conserva las
    suyas)."""
    return sorted(ViviendaDelLote.objects.filter(lote=lote).values_list("etiqueta", "orientacion"))


def _sin_replicar(leidos: list[str]) -> list[str]:
    return [m for m in leidos if m.startswith(SIN_REPLICAR)]


# El lote que vuelve sin excepciones recibe las viviendas del prototipo de hoy.


def test_el_que_vuelve_sin_excepciones_recibe_las_4_del_prototipo_de_hoy(client, arboleda, control):
    presupuesto = _caso_base(arboleda, control)

    _publicar_en_pantalla(client, arboleda, con_edificios(4))
    pantalla = _viviendas_de(client, control, presupuesto)

    assert _de_la_obra(pantalla) == "16 viviendas en 4 lotes vigentes"
    assert texto(elemento(pantalla, "[data-viviendas-por-lote]")) == (
        "4 viviendas por lote en el prototipo."
    )
    assert _fila(pantalla, _lote(presupuesto, 3)) == "Entrega de Edificio 3 4"


def test_la_ficha_del_que_vuelve_tiene_norte_en_cada_nivel_y_ninguna_sur(client, arboleda, control):
    presupuesto = _caso_base(arboleda, control)

    _publicar_en_pantalla(client, arboleda, con_edificios(4))
    tres = _lote(presupuesto, 3)
    client.force_login(control)
    ficha = client.get(reverse("presupuesto:lote", args=[tres.pk])).text

    assert _por_nivel(tres) == [("PB", "Norte"), ("N1", "Norte"), ("N2", "Norte"), ("N3", "Norte")]
    assert texto(elemento(ficha, "[data-cuantas-viviendas]")) == "4 viviendas"


def test_si_el_prototipo_se_captura_con_el_3_retirado_al_volver_tiene_4(client, arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=3)
    publicar_sintetico(arboleda, con_edificios(4, sin=(3,)))
    viviendas.guardar_prototipo(control, presupuesto, SOLO_NORTE)  # por primera vez

    _publicar_en_pantalla(client, arboleda, con_edificios(4))
    pantalla = _viviendas_de(client, control, presupuesto)

    assert _por_nivel(_lote(presupuesto, 3)) == [
        ("PB", "Norte"),
        ("N1", "Norte"),
        ("N2", "Norte"),
        ("N3", "Norte"),
    ]
    assert _de_la_obra(pantalla) == "16 viviendas en 4 lotes vigentes"


def test_los_edificios_1_2_y_4_siguen_con_4_cada_uno(client, arboleda, control):
    presupuesto = _caso_base(arboleda, control)

    _publicar_en_pantalla(client, arboleda, con_edificios(4))
    pantalla = _viviendas_de(client, control, presupuesto)

    assert [_fila(pantalla, _lote(presupuesto, n)) for n in (1, 2, 4)] == [
        "Entrega de Edificio 1 4",
        "Entrega de Edificio 2 4",
        "Entrega de Edificio 4 4",
    ]


def test_una_version_que_no_trae_de_vuelta_el_3_lo_deja_retirado_con_sus_8(
    client, arboleda, control
):
    presupuesto = _caso_base(arboleda, control)

    _publicar_en_pantalla(client, arboleda, con_edificios(4, sin=(3,)))
    pantalla = _viviendas_de(client, control, presupuesto)
    tres = _lote(presupuesto, 3)

    assert tres not in vigente.lotes(presupuesto)
    assert len(_guardadas(tres)) == 8
    assert vigente.cuantas_viviendas([tres]) == 0
    assert _de_la_obra(pantalla) == "12 viviendas en 3 lotes vigentes"


def test_el_3_dentro_del_2_fuera_del_nivel_de_lotificacion_sigue_retirado_con_sus_8(
    client, arboleda, control
):
    presupuesto = _caso_base(arboleda, control)

    _publicar_en_pantalla(client, arboleda, con_edificios(4, movidos={3000: 2000}))
    pantalla = _viviendas_de(client, control, presupuesto)
    tres = _lote(presupuesto, 3)

    assert tres not in vigente.lotes(presupuesto)
    assert _guardadas(tres) == sorted(
        (nivel, o) for nivel in NIVELES_DE_CUATRO for o in ("Norte", "Sur")
    )
    assert _de_la_obra(pantalla) == "12 viviendas en 3 lotes vigentes"


# El lote que vuelve con excepciones conserva las suyas, sigue «con excepción» y la publicación lo
# nombra.


def test_el_que_vuelve_con_excepcion_conserva_sus_7(client, arboleda, control):
    presupuesto = _caso_base(arboleda, control, quitar_sur_de_n3=(3,))

    _publicar_en_pantalla(client, arboleda, con_edificios(4))
    pantalla = _viviendas_de(client, control, presupuesto)
    tres = _lote(presupuesto, 3)
    ficha = client.get(reverse("presupuesto:lote", args=[tres.pk])).text

    assert _por_nivel(tres) == [
        ("PB", "Norte"),
        ("PB", "Sur"),
        ("N1", "Norte"),
        ("N1", "Sur"),
        ("N2", "Norte"),
        ("N2", "Sur"),
        ("N3", "Norte"),
    ]
    assert _fila(pantalla, tres) == "Entrega de Edificio 3 con excepción 7"
    assert _de_la_obra(pantalla) == "19 viviendas en 4 lotes vigentes"
    assert texto(elemento(ficha, "[data-volver-al-prototipo]")) == (
        "Volver a las viviendas del prototipo"
    )


def test_la_publicacion_nombra_el_lote_que_volvio_con_excepciones(client, arboleda, control):
    _caso_base(arboleda, control, quitar_sur_de_n3=(3,))

    leidos = _publicar_en_pantalla(client, arboleda, con_edificios(4))

    assert _sin_replicar(leidos) == [
        "No se replicaron las viviendas del prototipo en 1 lote con excepciones: Entrega de "
        "Edificio 3. Control de obra los ajusta en su ficha o los vuelve al prototipo."
    ]


def test_con_dos_que_vuelven_con_excepciones_los_nombra_a_los_dos(client, arboleda, control):
    _caso_base(arboleda, control, edificios=5, retira=(3, 5), quitar_sur_de_n3=(3, 5))

    leidos = _publicar_en_pantalla(client, arboleda, con_edificios(5))

    assert _sin_replicar(leidos) == [
        "No se replicaron las viviendas del prototipo en 2 lotes con excepciones: Entrega de "
        "Edificio 3, Entrega de Edificio 5. Control de obra los ajusta en su ficha o los vuelve "
        "al prototipo."
    ]


def test_con_uno_que_vuelve_con_excepcion_y_otro_sin_ella_cada_uno_queda_con_lo_suyo(
    client, arboleda, control
):
    """El cruce: la misma versión trae de vuelta el Edificio 3, con excepción, y el 5, sin ella. El
    3 conserva sus 7 y la publicación lo nombra solo a él; el 5 recibe las 4 del prototipo de hoy
    en lugar de sus 8."""
    presupuesto = _caso_base(arboleda, control, edificios=5, retira=(3, 5), quitar_sur_de_n3=(3,))
    tres, cinco = _lote(presupuesto, 3), _lote(presupuesto, 5)
    assert len(_guardadas(cinco)) == 8  # Control: retirado, el 5 conserva las de antes.

    leidos = _publicar_en_pantalla(client, arboleda, con_edificios(5))
    pantalla = _viviendas_de(client, control, presupuesto)

    assert _sin_replicar(leidos) == [
        "No se replicaron las viviendas del prototipo en 1 lote con excepciones: Entrega de "
        "Edificio 3. Control de obra los ajusta en su ficha o los vuelve al prototipo."
    ]
    assert _fila(pantalla, tres) == "Entrega de Edificio 3 con excepción 7"
    assert _por_nivel(cinco) == [("PB", "Norte"), ("N1", "Norte"), ("N2", "Norte"), ("N3", "Norte")]
    assert _fila(pantalla, cinco) == "Entrega de Edificio 5 4"
    assert _de_la_obra(pantalla) == "23 viviendas en 5 lotes vigentes"


def test_un_vigente_con_excepcion_que_no_se_retiro_no_se_nombra(client, arboleda, control):
    presupuesto = _caso_base(arboleda, control, quitar_sur_de_n3=(3,))
    uno = _lote(presupuesto, 1)
    _quitar(uno, "PB", "Norte")

    leidos = _publicar_en_pantalla(client, arboleda, con_edificios(4))
    pantalla = _viviendas_de(client, control, presupuesto)

    assert _sin_replicar(leidos) == [
        "No se replicaron las viviendas del prototipo en 1 lote con excepciones: Entrega de "
        "Edificio 3. Control de obra los ajusta en su ficha o los vuelve al prototipo."
    ]
    assert _fila(pantalla, uno) == "Entrega de Edificio 1 con excepción 3"
    assert _de_la_obra(pantalla) == "18 viviendas en 4 lotes vigentes"


def test_sin_la_excepcion_del_3_la_publicacion_no_lo_nombra(client, arboleda, control):
    _caso_base(arboleda, control)

    leidos = _publicar_en_pantalla(client, arboleda, con_edificios(4))

    assert leidos[0].startswith("Versión 3 de ")
    assert _sin_replicar(leidos) == []


def test_el_que_volvio_con_excepcion_vuelve_al_prototipo_desde_su_ficha(client, arboleda, control):
    presupuesto = _caso_base(arboleda, control, quitar_sur_de_n3=(3,))
    _publicar_en_pantalla(client, arboleda, con_edificios(4))
    tres = _lote(presupuesto, 3)
    client.force_login(control)

    client.post(reverse("presupuesto:lote", args=[tres.pk]), {"volver_al_prototipo": "1"})
    pantalla = _viviendas_de(client, control, presupuesto)

    assert _fila(pantalla, tres) == "Entrega de Edificio 3 4"
    assert _de_la_obra(pantalla) == "16 viviendas en 4 lotes vigentes"


# En un prototipo horizontal, el lote que vuelve conserva la orientación de su ficha.


def test_en_un_prototipo_horizontal_el_que_vuelve_conserva_su_orientacion(
    client, arboleda, control
):
    presupuesto = publicar_sintetico(arboleda, con_edificios(3), nivel_de_lotificacion=2)
    presupuesto = presupuesto.presupuesto
    tres = _lote(presupuesto, 3)
    viviendas.orientar_el_lote(tres, "Oriente")
    publicar_sintetico(arboleda, con_edificios(3, sin=(3,)))

    _publicar_en_pantalla(client, arboleda, con_edificios(3))
    pantalla = _viviendas_de(client, control, presupuesto)
    ficha = client.get(reverse("presupuesto:lote", args=[tres.pk])).text

    assert viviendas.prototipo(presupuesto).sin_niveles
    assert 'value="Oriente"' in elemento(ficha, "#orientacion_del_lote")
    assert _de_la_obra(pantalla) == "3 viviendas en 3 lotes vigentes"


def test_en_un_prototipo_horizontal_el_que_vuelve_con_su_marca_de_excepcion_no_se_nombra(
    client, arboleda, control
):
    """El Edificio 3 se retira con su excepción y, mientras tanto, control de obra quita los cuatro
    muros de la rama modelo: el prototipo se queda sin niveles. El 3 vuelve con su marca, pero en
    un prototipo horizontal no hay réplica, «Por lote» no lo dice «con excepción» y su ficha no
    ofrece volver al prototipo: el mensaje de publicar no lo nombra."""
    presupuesto = _caso_base(arboleda, control, quitar_sur_de_n3=(3,))
    for muro in (1010, 1020, 1030, 1040):
        partidas.quitar(control, partida_de_opus(muro))
    tres = _lote(presupuesto, 3)
    assert viviendas.prototipo(presupuesto).sin_niveles
    assert tres.viviendas_con_excepcion  # Control: conserva la marca de cuando era vertical.

    leidos = _publicar_en_pantalla(client, arboleda, con_edificios(4))
    pantalla = _viviendas_de(client, control, presupuesto)

    assert _sin_replicar(leidos) == []
    # Control: sí volvió, como un lote horizontal sin orientación capturada.
    assert _fila(pantalla, tres) == "Entrega de Edificio 3 Sin capturar 1"
