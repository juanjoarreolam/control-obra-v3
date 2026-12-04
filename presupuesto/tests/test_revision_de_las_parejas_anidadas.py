"""La revisión antes de publicar anuncia en «queda dentro de otra» solo la pareja (la de adentro y
la que la contiene) que la vigente no tiene (spec #808, ticket #813): la que ya estaba una dentro
de otra ya la lista «Por revisar», y no se vuelve a anunciar en cada versión. Se compara la pareja
exacta: la misma de adentro con otra contenedora, o la misma contenedora con otra de adentro, es
una pareja nueva.

Los datos: el sintético (`_muros_y_cimentacion`: «Muros» y «Cimentación» elegidas en el Edificio 1,
la rama modelo, con réplicas en el 2 y en el 3), cuya versión 2 mete «Muros» del Edificio 1 (21)
dentro de su «Cimentación» (23), y el prototipo (`prototipo_de_cuatro_niveles`: tres edificios con
«Muro PB» a «Muro N3», 1000·n + 10 a + 40), cuya versión 2 mete «Muro N3» del Edificio 1 (1040)
dentro de su «Muro N2» (1030)."""

import pytest

from presupuesto.publicacion import revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_replica_fuera_de_los_lotes import _pendientes, _revisar_y_publicar
from presupuesto.tests.test_revision_de_la_rama_modelo import (
    _anunciadas,
    _en_una_obra,
    _muros_y_cimentacion,
    _pendientes_de,
)
from presupuesto.tests.utiles import (
    administrador_que_publica,
    archivo_sintetico,
    con_edificios,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

ANIDADAS = "[data-anidadas]"

# El renglón de cada edificio del sintético: «Muros» es el siguiente y «Cimentación», el tercero.
_EDIFICIOS = {1: 20, 2: 10, 3: 30}


def _muros_dentro_de_su_cimentacion(*edificios: int) -> bytes:
    """El sintético tras meter en Opus «Muros» de esos edificios (con su concepto) dentro de su
    «Cimentación», después del Firme, como `muros_dentro_de_la_cimentacion` con el Edificio 1."""
    agrupadores = {_EDIFICIOS[n] + 1: _EDIFICIOS[n] + 3 for n in edificios}
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid in agrupadores:
            renglon.update(RenglonPadreId=agrupadores[rid], Indice=2, Nivel=4)
        if rid - 1 in agrupadores:
            renglon.update(Nivel=5)
    return archivo_sintetico(renglones=renglones)


def _con_los_muros_del_1_dentro(obra, control):
    """El sintético tras la versión 2, que mete «Muros» del Edificio 1 dentro de su «Cimentación»:
    las dos quedaron pendientes."""
    presupuesto = _muros_y_cimentacion(obra, control)
    publicar_sintetico(obra, muros_dentro_de_la_cimentacion())
    return presupuesto


def _con_el_muro_n3_dentro_del_n2(obra, control):
    """El prototipo tras la versión 2, que mete «Muro N3» del Edificio 1 dentro de su «Muro N2»."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    publicar_sintetico(obra, con_edificios(3, movidos={1040: 1030}))
    return presupuesto


def _renglones(seccion: str) -> list[str]:
    """Lo que dice cada renglón de la sección, en orden."""
    return [texto(r) for r in elementos(seccion, "[data-partida]")]


def test_la_pareja_que_la_vigente_ya_tiene_no_se_vuelve_a_anunciar(client):
    presupuesto = _en_una_obra(_con_los_muros_del_1_dentro)
    muros = partida_de_opus(21)

    revision = _revisar_y_publicar(client, presupuesto, muros_dentro_de_la_cimentacion())

    assert "data-anidadas" not in revision
    assert "dentro de otra" not in revision
    # Control: la revisión sí es la del archivo, y dice sus cambios.
    assert texto(elemento(revision, "[data-cambios]")).startswith("0 renglones nuevos")
    # Ninguna otra sección la nombra: ya está pendiente.
    assert f'data-partida="{muros.pk}"' not in revision
    # Publicada, «Por revisar» la sigue listando.
    html = _pendientes(client, presupuesto)
    assert texto(elemento(html, "[data-cuantas-anidadas]")).startswith(
        "1 partida de control quedó dentro de otra"
    )
    (fila,) = elementos(elemento(html, ANIDADAS), "[data-partida]")
    assert f'data-partida="{muros.pk}"' in fila
    assert texto(fila).startswith("Muros ")
    assert texto(fila).endswith(" Cimentación")


def test_la_pareja_que_ya_tiene_sigue_contando_entre_lo_que_nombra_una_seccion():
    """Como valor: no se anuncia (`anidadas_nuevas`), pero la sigue nombrando la sección de una
    dentro de otra (`anidadas`), así que no cae en otra sección (`sin_otra_seccion`)."""
    presupuesto = _en_una_obra(_con_los_muros_del_1_dentro)
    muros, cimentacion = partida_de_opus(21), partida_de_opus(23)
    archivo = subir(
        administrador_que_publica(),
        presupuesto.obra,
        "version.json.gz",
        muros_dentro_de_la_cimentacion(),
    )

    revision = revisar(archivo, presupuesto)

    assert revision.anidadas_nuevas == []
    assert [(a.partida, a.contenedora) for a in revision.anidadas] == [(muros, cimentacion)]
    assert {p.partida for p in revision.pendientes} >= {muros, cimentacion}
    assert not {muros, cimentacion} & {p.partida for p in revision.sin_otra_seccion}


def test_control_la_pareja_que_la_vigente_no_tiene_si_se_anuncia(client):
    presupuesto = _en_una_obra(_muros_y_cimentacion)

    revision = _revisar_y_publicar(client, presupuesto, muros_dentro_de_la_cimentacion())

    anidadas = elemento(revision, ANIDADAS)
    assert "1 partida de control queda dentro de otra" in anidadas
    assert _renglones(anidadas) == [
        "«Muros · Entrega de Edificio 1» dentro de «Cimentación · Entrega de Edificio 1»"
    ]


def test_la_pareja_nueva_se_anuncia_aunque_el_archivo_conserve_una_vieja(client):
    presupuesto = _en_una_obra(_con_los_muros_del_1_dentro)
    del_1, del_2 = partida_de_opus(21), partida_de_opus(11)
    antes = _pendientes_de(client, presupuesto)
    assert antes == {del_1.pk}

    revision = _revisar_y_publicar(client, presupuesto, _muros_dentro_de_su_cimentacion(1, 2))

    anidadas = elemento(revision, ANIDADAS)
    assert "1 partida de control queda dentro de otra" in anidadas
    assert _renglones(anidadas) == [
        "«Muros · Entrega de Edificio 2» dentro de «Cimentación · Entrega de Edificio 2»"
    ]
    assert f'data-partida="{del_1.pk}"' not in revision
    # Lo anunciado es lo que «Por revisar» lista de nuevo tras publicar.
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) - antes == {del_2.pk}
    html = _pendientes(client, presupuesto)
    assert texto(elemento(html, "[data-cuantas-anidadas]")).startswith(
        "2 partidas de control quedaron dentro de otra"
    )
    # En el orden del árbol: el Edificio 1 va antes que el 2.
    filas = elementos(elemento(html, ANIDADAS), "[data-partida]")
    assert [texto(f).split(" ")[0] for f in filas] == ["Muros", "Muros"]
    assert [f'data-partida="{p.pk}"' in f for p, f in zip((del_1, del_2), filas, strict=True)] == [
        True,
        True,
    ]


@pytest.mark.parametrize(
    ("movidos", "dice"),
    [
        (
            {1040: 1020},
            "«Muro N3 · Entrega de Edificio 1» dentro de «Muro N1 · Entrega de Edificio 1»",
        ),
        (
            {1040: 1030, 1020: 1030},
            "«Muro N1 · Entrega de Edificio 1» dentro de «Muro N2 · Entrega de Edificio 1»",
        ),
    ],
    ids=["otra contenedora", "otra de adentro"],
)
def test_la_pareja_se_compara_exacta(client, movidos, dice):
    """La misma de adentro con otra contenedora (comparar solo la de adentro la escondería), o la
    misma contenedora con otra de adentro (comparar solo la contenedora la escondería)."""
    presupuesto = _en_una_obra(_con_el_muro_n3_dentro_del_n2)

    revision = _revisar_y_publicar(client, presupuesto, con_edificios(3, movidos=movidos))

    anidadas = elemento(revision, ANIDADAS)
    assert "1 partida de control queda dentro de otra" in anidadas
    assert _renglones(anidadas) == [dice]
