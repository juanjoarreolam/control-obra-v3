"""La revisión antes de publicar pone cada partida que quedará pendiente en la sección de su causa
(spec #707, ticket #709), con la causa que dice la regla de «Por revisar» (`vigente.Causa`, #708):
la retirada que el archivo trae de vuelta arriba de los lotes, entre las que quedan fuera de los
lotes, y la que llega con su lote a un lote sin otra de su posición, en su propia parte. La clave
retirada que el archivo trae de vuelta fuera del lote de la rama modelo, en una parte de las que
salen de ella (spec #808, ticket #814): «sin moverlas» y «al pasar» quedan para las que comparten
lote. Lo anunciado entre todas las secciones es lo que «Por revisar» lista después, y ninguna
partida sale en dos; el reparto se prueba también como dato, sobre la revisión.

Los datos: el sintético (`_muros_y_cimentacion`: «Muros» 21 y «Cimentación» 23 elegidas en el
Edificio 1, la rama modelo, con réplicas en el 2, 11 y 13, y en el 3, 31 y 33) y el prototipo
(`prototipo_de_cuatro_niveles`: tres edificios con «Muro PB» a «Muro N3», 1000·n + 10 a + 40,
elegidos en el Edificio 1, la rama modelo, con réplicas en el 2 y en el 3)."""

import pytest

from presupuesto import partidas, publicacion, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.publicacion import subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_replica_fuera_de_los_lotes import _pendientes, _revisar_y_publicar
from presupuesto.tests.test_revision_de_la_rama_modelo import (
    POR_CAUSA,
    _anunciadas,
    _cada_una_en_una_sola,
    _en_una_obra,
    _muros_y_cimentacion,
    _nombradas,
    _pendientes_de,
    _porque,
    _sin_replicas,
    _una_replica_a_la_rama_modelo,
)
from presupuesto.tests.utiles import (
    administrador_que_publica,
    archivo_sintetico,
    arriba_de_los_lotes,
    con_edificios,
    el_1_se_fue,
    el_1_volvio,
    modificado_en_opus,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

# Las secciones de la revisión que nombran partidas y, en dos de ellas, sus partes.
SALEN = "[data-fuera-de-la-rama-modelo]"
QUEDARAN = "[data-quedaran-pendientes]"
FUERA = "[data-fuera-de-los-lotes]"
DE_LA_RAMA_SIN_LOTE = "[data-de-la-rama-sin-lote]"
DEMAS_SIN_LOTE = "[data-demas-sin-lote]"
ANIDADAS = "[data-anidadas]"
SIN_MOVERLAS = "[data-pendientes-sin-moverlas]"
AL_PASAR = "[data-pendientes-al-pasar-de-lote]"
AL_LLEGAR = "[data-pendientes-al-llegar-con-su-lote]"

QUEDA_FUERA = (
    "Su agrupador sube arriba del nivel de lotificación. No impide publicar: quedará pendiente "
    "para control de obra y su avance no se capturará mientras siga así. Lo que ya se le cargó "
    "conserva su lote."
)
AL_LLEGARLA = (
    "El archivo mete su lote dentro de otro lote, donde no hay otra partida de su misma "
    "posición, y su posición tiene partidas en otros lotes. No impide publicar: quedará "
    "pendiente para control de obra, que decide si la quita en Partidas de control; mientras "
    "tanto su avance no se captura ni se programa. Lo que ya se le cargó conserva su lote."
)
AL_LLEGARLAS = (
    "El archivo mete su lote dentro de otro lote, donde no hay otra partida de su misma "
    "posición, y su posición tiene partidas en otros lotes. No impide publicar: quedarán "
    "pendientes para control de obra, que decide si las quita en Partidas de control; mientras "
    "tanto su avance no se captura ni se programa. Lo que ya se les cargó conserva su lote."
)
AL_PASAR_A = "al pasar a un lote que ya tiene otra de su posición"
# La parte de las que salen de la rama modelo con la clave retirada que el archivo trae de vuelta
# fuera del lote de la rama modelo (#814), y su párrafo con ese lote.
VUELVEN = "[data-vuelven-fuera-de-la-rama]"
LA_TRAE_DE_VUELTA = (
    "Una versión anterior la retiró y el archivo la trae de vuelta fuera del lote de la rama "
    "modelo, {}. No impide publicar: quedará pendiente para control de obra y ya no se replicará "
    "en los lotes nuevos, hasta que otra versión de Opus regrese su agrupador a la rama modelo; "
    "quitarla, en las partidas de su lote, quita también su posición de todos los lotes si es la "
    "que manda en ella. Mientras tanto su avance no se captura ni se programa. Lo que ya se le "
    "cargó conserva su lote."
)
LAS_TRAE_DE_VUELTA = (
    "Una versión anterior las retiró y el archivo las trae de vuelta fuera del lote de la rama "
    "modelo, {}. No impide publicar: quedarán pendientes para control de obra y ya no se "
    "replicarán en los lotes nuevos, hasta que otra versión de Opus regrese sus agrupadores a la "
    "rama modelo; quitar una, en las partidas de su lote, quita también su posición de todos los "
    "lotes si es la que manda en ella. Mientras tanto su avance no se captura ni se programa. Lo "
    "que ya se les cargó conserva su lote."
)


def _renglones(seccion: str) -> list[str]:
    """Lo que dice cada renglón de la sección, en orden."""
    return [texto(r) for r in elementos(seccion, "[data-partida]")]


def _sin_los_muros_del_1() -> bytes:
    """El sintético tras quitar en Opus «Muros» del Edificio 1 (renglón 21 y su concepto 22), la
    de la rama modelo: se retira."""
    renglones = opus_sintetico.renglones()
    (muros,) = [r for r in renglones if r["RenglonDePresupuestoId"] == 21]
    proyecto = opus_sintetico.tablas().proyecto
    return archivo_sintetico(
        renglones=[r for r in renglones if r["RenglonDePresupuestoId"] not in (21, 22)],
        proyecto={**proyecto, "ImporteTotal": proyecto["ImporteTotal"] - muros["Total"]},
    )


def _sin_la_cimentacion_del_2() -> bytes:
    """El sintético tras quitar en Opus «Cimentación» del Edificio 2 (renglón 13 y su concepto 14),
    una réplica: se retira."""
    renglones = opus_sintetico.renglones()
    (cimentacion,) = [r for r in renglones if r["RenglonDePresupuestoId"] == 13]
    proyecto = opus_sintetico.tablas().proyecto
    return archivo_sintetico(
        renglones=[r for r in renglones if r["RenglonDePresupuestoId"] not in (13, 14)],
        proyecto={**proyecto, "ImporteTotal": proyecto["ImporteTotal"] - cimentacion["Total"]},
    )


def _la_cimentacion_del_2_arriba_de_los_lotes(obra, control):
    """El sintético tras la versión que sube «Cimentación» del Edificio 2 (13) arriba de los lotes:
    queda vigente, sin lote y pendiente."""
    presupuesto = _muros_y_cimentacion(obra, control)
    publicar_sintetico(obra, arriba_de_los_lotes(13))
    return presupuesto


def _retirada(contenido):
    """El sintético tras publicar `contenido`, que retira una partida."""

    def escenario(obra, control):
        presupuesto = _muros_y_cimentacion(obra, control)
        publicar_sintetico(obra, contenido())
        return presupuesto

    return escenario


# --- La retirada que vuelve arriba de los lotes ------------------------------------------------


@pytest.mark.parametrize(
    "escenario",
    [_retirada(modificado_en_opus), _muros_y_cimentacion],
    ids=["la retirada que vuelve", "control: la vigente"],
)
def test_la_que_vuelve_arriba_de_los_lotes_queda_fuera_de_los_lotes(client, escenario):
    """«Muros» del Edificio 3 (31): una versión la retira y la siguiente la trae de vuelta, con su
    mismo ID, arriba de los lotes; la revisión la nombra con su último lote. Igual que si siguiera
    vigente."""
    presupuesto = _en_una_obra(escenario)
    muros = partida_de_opus(31)

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(31))

    seccion = elemento(revision, FUERA)
    assert "1 partida de control queda fuera de los lotes" in seccion
    assert _porque(seccion) == QUEDA_FUERA
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{muros.pk}"' in renglon
    assert texto(renglon) == "Muros · Entrega de Edificio 3"
    assert AL_PASAR_A not in revision
    _cada_una_en_una_sola(revision)
    # «Por revisar» la lista en «quedó fuera de los lotes», con «Quitar».
    html = _pendientes(client, presupuesto)
    (fila,) = elementos(elemento(html, "[data-fuera-de-los-lotes]"), "[data-partida]")
    assert f'data-partida="{muros.pk}"' in fila
    assert "Quitar" in texto(fila)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {muros.pk}


def test_la_retirada_que_vuelve_a_su_lote_no_sale_en_ninguna_seccion(client):
    presupuesto = _en_una_obra(_retirada(modificado_en_opus))
    muros = partida_de_opus(31)

    revision = _revisar_y_publicar(client, presupuesto, archivo_sintetico())

    assert f'data-partida="{muros.pk}"' not in revision
    html = _pendientes(client, presupuesto)
    assert f'data-partida="{muros.pk}"' not in html
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == set()
    # Control: la revisión sí dice que vuelve, y volvió vigente a su lote.
    assert texto(elemento(revision, "[data-cambios]")).startswith("2 renglones nuevos")
    muros = PartidaDeControl.objects.select_related("lote").get(pk=muros.pk)
    assert muros.lote.nombre == "Entrega de Edificio 3"
    assert muros in vigente.partidas(presupuesto)


def test_la_clave_retirada_que_vuelve_arriba_de_los_lotes_queda_fuera_de_los_lotes(client):
    """«Muros» del Edificio 1 (21), la de la rama modelo: la sección de las que salen de la rama
    modelo no la nombra (una clave retirada ya no manda en su posición), y «Por revisar» la lista
    entre las de la rama modelo que quedaron fuera de los lotes (#729): de vuelta, manda. La
    revisión la pone en la parte de la rama modelo (#730, que fija su párrafo en
    `test_revision_de_la_rama_sin_lote`)."""
    presupuesto = _en_una_obra(_retirada(_sin_los_muros_del_1))
    clave = partida_de_opus(21)

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(21))

    seccion = elemento(revision, FUERA)
    assert "1 partida de control queda fuera de los lotes" in seccion
    de_la_rama = elemento(seccion, "[data-de-la-rama-sin-lote]")
    assert _renglones(de_la_rama) == ["Muros · Entrega de Edificio 1"]
    assert f'data-partida="{clave.pk}"' in de_la_rama
    assert "data-demas-sin-lote" not in revision
    assert AL_PASAR_A not in revision
    _cada_una_en_una_sola(revision)
    html = _pendientes(client, presupuesto)
    assert f'data-partida="{clave.pk}"' in elemento(html, "[data-de-la-rama-sin-lote]")
    assert "data-fuera-de-la-rama-modelo" not in html
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {clave.pk}


def test_la_retirada_sin_lote_que_vuelve_sin_lote_queda_fuera_de_los_lotes(client):
    """«Cimentación» del Edificio 2 (13) sube arriba de los lotes, la versión siguiente la retira
    sin lote y la que se revisa la trae de vuelta, con su mismo ID, arriba de los lotes. No tiene
    lote de hoy ni comparte lote con nadie: la revisión la nombra en la parte de las demás que
    quedan fuera de los lotes, «Fuera de los lotes» en lugar de su lote, como «Por revisar» la ubica
    (#742), y no entre las que quedarán pendientes sin que el archivo las mueva."""

    presupuesto = _en_una_obra(_la_retirada_sin_lote)
    cimentacion = partida_de_opus(13)
    assert cimentacion.lote_id is None
    assert cimentacion not in vigente.partidas(presupuesto)

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13))

    seccion = elemento(revision, FUERA)
    assert "1 partida de control queda fuera de los lotes" in seccion
    demas = elemento(seccion, "[data-demas-sin-lote]")
    assert _porque(demas) == QUEDA_FUERA
    (renglon,) = elementos(demas, "[data-partida]")
    assert f'data-partida="{cimentacion.pk}"' in renglon
    assert texto(renglon) == "Cimentación · Fuera de los lotes"
    assert "data-de-la-rama-sin-lote" not in revision
    assert SIN_MOVERLAS.strip("[]") not in revision
    assert AL_PASAR_A not in revision
    _cada_una_en_una_sola(revision)
    # «Por revisar» la lista en «quedó fuera de los lotes»: «Cimentación», con «Fuera de los lotes»
    # en su ubicación y «Quitar».
    html = _pendientes(client, presupuesto)
    (fila,) = elementos(elemento(html, "[data-fuera-de-los-lotes]"), "[data-partida]")
    assert f'data-partida="{cimentacion.pk}"' in fila
    assert texto(elemento(fila, "[data-ubicacion]")) == "Fuera de los lotes"
    assert texto(fila) == "Cimentación Fuera de los lotes Quitar"
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {cimentacion.pk}


def _la_retirada_sin_lote(obra, control):
    """El sintético tras subir «Cimentación» del Edificio 2 (13) arriba de los lotes y retirarla
    sin lote en la versión siguiente."""
    presupuesto = _la_cimentacion_del_2_arriba_de_los_lotes(obra, control)
    publicar_sintetico(obra, _sin_la_cimentacion_del_2())
    return presupuesto


def test_la_retirada_sin_lote_que_vuelve_junto_a_una_vigente_que_sube_cada_una_con_lo_suyo(client):
    """La misma versión que trae de vuelta «Cimentación» del Edificio 2 (13), retirada sin lote,
    sube arriba de los lotes «Muros» del Edificio 3 (31), vigente en su lote: una sin lote de hoy
    y la otra con él, cada una en su renglón (#742)."""
    presupuesto = _en_una_obra(_la_retirada_sin_lote)
    cimentacion, muros = partida_de_opus(13), partida_de_opus(31)

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13, 31))

    seccion = elemento(revision, FUERA)
    assert "2 partidas de control quedan fuera de los lotes" in seccion
    demas = elemento(seccion, "[data-demas-sin-lote]")
    renglones = elementos(demas, "[data-partida]")
    assert [texto(r) for r in renglones] == [
        "Cimentación · Fuera de los lotes",
        "Muros · Entrega de Edificio 3",
    ]
    for renglon, partida in zip(renglones, (cimentacion, muros), strict=True):
        assert f'data-partida="{partida.pk}"' in renglon
    _cada_una_en_una_sola(revision)
    assert (
        _anunciadas(revision) == _pendientes_de(client, presupuesto) == {cimentacion.pk, muros.pk}
    )


def test_la_vigente_que_ya_estaba_fuera_de_los_lotes_no_se_vuelve_a_anunciar(client):
    """Control de la anterior: «Cimentación» del Edificio 2 ya está vigente y fuera de los lotes, y
    el archivo la deja así. «Por revisar» ya la lista: la revisión no la nombra en ninguna
    sección."""
    presupuesto = _en_una_obra(_la_cimentacion_del_2_arriba_de_los_lotes)
    cimentacion = partida_de_opus(13)
    assert _pendientes_de(client, presupuesto) == {cimentacion.pk}

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13))

    assert f'data-partida="{cimentacion.pk}"' not in revision
    assert _anunciadas(revision) == set()
    # Control: la revisión sí es la del archivo, y «Por revisar» la sigue listando tras publicarlo.
    assert elemento(revision, "[data-cambios]")
    assert _pendientes_de(client, presupuesto) == {cimentacion.pk}


# --- Sin lotes, nada queda fuera de los lotes --------------------------------------------------


def _muros_y_cimentacion_sin_lotes(obra, control):
    """El sintético publicado sin lotes, como urbanización, con «Muros» (21) y «Cimentación» (23)
    del Edificio 1 elegidas."""
    presupuesto = publicar_sintetico(obra).presupuesto
    assert presupuesto.nivel_de_lotificacion is None
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    return presupuesto


@pytest.mark.parametrize(
    "escenario, muros, cimentacion",
    [
        (_muros_y_cimentacion_sin_lotes, "Muros", "Cimentación"),
        (
            _muros_y_cimentacion,
            "Muros · Entrega de Edificio 1",
            "Cimentación · Entrega de Edificio 1",
        ),
    ],
    ids=["sin lotes", "control: con lotes"],
)
def test_la_que_queda_dentro_de_otra_no_queda_tambien_fuera_de_los_lotes(
    client, escenario, muros, cimentacion
):
    """El archivo mete «Muros» (21) dentro de la «Cimentación» (23) del Edificio 1. En un
    presupuesto sin lotes ninguna partida tiene lote, y no por eso queda fuera de ellos: la
    revisión solo dice que una queda dentro de otra, como con lotes (#742)."""
    presupuesto = _en_una_obra(escenario)
    de_adentro = partida_de_opus(21)

    revision = _revisar_y_publicar(client, presupuesto, muros_dentro_de_la_cimentacion())

    anidadas = elemento(revision, ANIDADAS)
    assert "1 partida de control queda dentro de otra" in anidadas
    (renglon,) = elementos(anidadas, "[data-partida]")
    assert f'data-partida="{de_adentro.pk}"' in renglon
    assert texto(renglon) == f"«{muros}» dentro de «{cimentacion}»"
    assert "queda fuera de los lotes" not in revision
    assert "quedan fuera de los lotes" not in revision
    # Ninguna sale en dos secciones: fuera de la de una dentro de otra, ninguna sección la nombra.
    for marca in POR_CAUSA:
        assert marca.strip("[]") not in revision, marca
    # «Por revisar» las lista en «quedó dentro de otra».
    html = _pendientes(client, presupuesto)
    assert texto(elemento(html, "[data-cuantas-anidadas]")).startswith(
        "1 partida de control quedó dentro de otra"
    )
    (fila,) = elementos(elemento(html, "[data-anidadas]"), "[data-partida]")
    assert f'data-partida="{de_adentro.pk}"' in fila
    assert texto(fila).startswith("Muros ")
    assert texto(fila).endswith(" Cimentación")
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {de_adentro.pk}


# --- Llegó con su lote a otro ------------------------------------------------------------------


def _el_3_dentro_del_2(*quitadas: int):
    """El prototipo sin las réplicas `quitadas` del Edificio 2 (control de obra las quitó): el
    presupuesto y el archivo que mete el Edificio 3 dentro del 2, al final de él."""

    def escenario(obra, control):
        presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
        _sin_replicas(*quitadas)
        return presupuesto, con_edificios(3, movidos={3000: 2000})

    return escenario


def test_la_que_llega_con_su_lote_a_uno_sin_otra_de_su_posicion_sale_en_su_parte(client):
    presupuesto, contenido = _en_una_obra(_el_3_dentro_del_2(2020))
    del_3 = {i: partida_de_opus(i).pk for i in (3010, 3020, 3030, 3040)}

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    llega = elemento(revision, AL_LLEGAR)
    assert "1 partida de control quedará pendiente al llegar con su lote a otro" in llega
    assert _porque(llega) == AL_LLEGARLA
    (renglon,) = elementos(llega, "[data-partida]")
    assert f'data-partida="{del_3[3020]}"' in renglon
    assert texto(renglon) == "Muro N1 · de Entrega de Edificio 3 a Entrega de Edificio 2"
    pasan = elemento(revision, AL_PASAR)
    assert f"3 partidas de control quedarán pendientes {AL_PASAR_A}" in pasan
    assert _renglones(pasan) == [
        "Muro PB · de Entrega de Edificio 3 a Entrega de Edificio 2",
        "Muro N2 · de Entrega de Edificio 3 a Entrega de Edificio 2",
        "Muro N3 · de Entrega de Edificio 3 a Entrega de Edificio 2",
    ]
    assert f'data-partida="{del_3[3020]}"' not in pasan
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == set(del_3.values())


def test_la_que_ya_llego_con_su_lote_no_se_vuelve_a_anunciar(client):
    """El Edificio 3 ya está dentro del 2, sin la réplica de «Muro N1» del 2: las cuatro del 3 ya
    están pendientes («Muro N1», porque llegó con su lote a otro). La revisión del mismo archivo no
    vuelve a anunciar ninguna (`ya_pendientes`), y siguen pendientes."""

    def escenario(obra, control):
        presupuesto, contenido = _el_3_dentro_del_2(2020)(obra, control)
        publicar_sintetico(obra, contenido)
        return presupuesto, contenido

    presupuesto, contenido = _en_una_obra(escenario)
    del_3 = {partida_de_opus(i).pk for i in (3010, 3020, 3030, 3040)}
    assert _pendientes_de(client, presupuesto) == del_3
    assert f'data-partida="{partida_de_opus(3020).pk}"' in elemento(
        _pendientes(client, presupuesto), "[data-llegaron-con-su-lote]"
    )

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    for marca in (*POR_CAUSA, ANIDADAS):
        assert marca.strip("[]") not in revision, marca
    assert _anunciadas(revision) == set()
    # Control: la revisión sí es la del archivo, y las cuatro siguen pendientes tras publicarlo.
    assert elemento(revision, "[data-cambios]")
    assert _pendientes_de(client, presupuesto) == del_3


def test_las_que_llegan_con_su_lote_a_uno_sin_otra_de_su_posicion_van_en_plural(client):
    presupuesto, contenido = _en_una_obra(_el_3_dentro_del_2(2020, 2030))

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    llegan = elemento(revision, AL_LLEGAR)
    assert "2 partidas de control quedarán pendientes al llegar con su lote a otro" in llegan
    assert _porque(llegan) == AL_LLEGARLAS
    assert _renglones(llegan) == [
        "Muro N1 · de Entrega de Edificio 3 a Entrega de Edificio 2",
        "Muro N2 · de Entrega de Edificio 3 a Entrega de Edificio 2",
    ]
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto)


# --- Lo que la revisión ya decía bien ----------------------------------------------------------


def test_la_replica_vigente_que_sube_arriba_de_los_lotes_sigue_fuera_de_los_lotes(client):
    presupuesto = _en_una_obra(_muros_y_cimentacion)
    cimentacion = partida_de_opus(13)

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13))

    seccion = elemento(revision, FUERA)
    assert "1 partida de control queda fuera de los lotes" in seccion
    assert _renglones(seccion) == ["Cimentación · Entrega de Edificio 2"]
    assert f'data-partida="{cimentacion.pk}"' in seccion
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {cimentacion.pk}


def test_una_version_que_solo_agrega_un_edificio_no_muestra_ninguna_seccion(client):
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)

    revision = _revisar_y_publicar(client, presupuesto, con_edificios(4))

    for marca in (*POR_CAUSA, ANIDADAS):
        assert marca.strip("[]") not in revision, marca
    # Control: la revisión sí dice lo que trae el archivo.
    assert texto(elemento(revision, "[data-cambios]")).startswith("9 renglones nuevos")
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == set()


# --- La clave retirada que vuelve fuera del lote de la rama modelo (#814) ----------------------


def _el_1_vuelve(*quitadas: int):
    """El límite aceptado (enmienda del 2026-11-04 al ADR 0011; `test_lote_que_vuelve`): en el
    prototipo, control de obra quita «Muro N3» del Edificio 2 (2040) y «Muro PB» del 3 (3010), y
    las `quitadas`; una versión retira el Edificio 1, la rama modelo, y lo sucede el 2 (empata con
    el 3 y es el primero del árbol). El presupuesto y el archivo que trae de vuelta el Edificio 1
    con sus mismos ID."""

    def escenario(obra, control):
        presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
        _sin_replicas(2040, 3010, *quitadas)
        publicar_sintetico(obra, con_edificios(3, sin=(1,)))
        return presupuesto, con_edificios(3)

    return escenario


def test_la_clave_retirada_que_vuelve_a_su_lote_sale_de_la_rama_modelo(client):
    """En el Edificio 2, la rama modelo, no hay «Muro N3»: el del Edificio 1 (1040), que vuelve,
    manda en su posición y queda pendiente. La revisión lo anuncia entre las que salen de la rama
    modelo, con el porqué que leerá control de obra en «Por revisar», y no entre las que quedarán
    pendientes sin que el archivo las mueva: en su lote no hay otra de su posición."""
    presupuesto, contenido = _en_una_obra(_el_1_vuelve())
    vuelve = partida_de_opus(1040)

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, SALEN)
    assert "1 partida de control sale de la rama modelo" in seccion
    parte = elemento(seccion, VUELVEN)
    assert _porque(parte) == LA_TRAE_DE_VUELTA.format("Entrega de Edificio 2")
    (renglon,) = elementos(parte, "[data-partida]")
    assert f'data-partida="{vuelve.pk}"' in renglon
    assert texto(renglon) == "Muro N3 · Entrega de Edificio 1"
    assert "sin que el archivo la mueva" not in revision
    assert "El archivo deja en su lote otra partida de su misma posición" not in revision
    _cada_una_en_una_sola(revision)
    # «Por revisar» la lista entre las que salieron de la rama modelo: la misma, y ninguna más.
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    (fila,) = elementos(salieron, "[data-partida]")
    assert f'data-partida="{vuelve.pk}"' in fila
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {vuelve.pk}


def test_las_claves_retiradas_que_vuelven_a_su_lote_van_en_plural(client):
    """Control de obra también quitó «Muro N2» del Edificio 2 (2030) y «Muro N1» del 3 (3020): el 2
    y el 3 empatan a dos réplicas y lo sucede el 2, que no tiene «Muro N2» ni «Muro N3». Las dos
    del Edificio 1 mandan al volver."""
    presupuesto, contenido = _en_una_obra(_el_1_vuelve(2030, 3020))
    vuelven = {partida_de_opus(i).pk for i in (1030, 1040)}

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, SALEN)
    assert "2 partidas de control salen de la rama modelo" in seccion
    parte = elemento(seccion, VUELVEN)
    assert _porque(parte) == LAS_TRAE_DE_VUELTA.format("Entrega de Edificio 2")
    assert _renglones(parte) == [
        "Muro N2 · Entrega de Edificio 1",
        "Muro N3 · Entrega de Edificio 1",
    ]
    assert "sin que el archivo las mueva" not in revision
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == vuelven


def test_la_clave_retirada_que_vuelve_a_otro_lote_sale_de_la_rama_modelo(client):
    """«Muros» del Edificio 1 (21), la de la rama modelo: una versión la retira y la siguiente la
    trae de vuelta, con su mismo ID, al Edificio 2, después de su «Muros» (11). La rama modelo se
    queda en el 1, sin «Muros»: la clave manda en su posición. La revisión la anuncia entre las que
    salen de la rama modelo, como «Por revisar» la lista después, y no entre las que pasan a un
    lote que ya tiene otra de su posición."""
    presupuesto = _en_una_obra(_retirada(_sin_los_muros_del_1))
    clave, del_2 = partida_de_opus(21), partida_de_opus(11)

    revision = _revisar_y_publicar(client, presupuesto, muros_del_edificio_1_al_2())

    seccion = elemento(revision, SALEN)
    assert "1 partida de control sale de la rama modelo" in seccion
    parte = elemento(seccion, VUELVEN)
    assert _porque(parte) == LA_TRAE_DE_VUELTA.format("Entrega de Edificio 1")
    (renglon,) = elementos(parte, "[data-partida]")
    assert f'data-partida="{clave.pk}"' in renglon
    assert texto(renglon) == "Muros · de Entrega de Edificio 1 a Entrega de Edificio 2"
    assert AL_PASAR_A not in revision
    _cada_una_en_una_sola(revision)
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    (fila,) = elementos(salieron, "[data-partida]")
    assert f'data-partida="{clave.pk}"' in fila
    assert "Entrega de Edificio 2 · Todo el edificio" in texto(fila)
    # Control: la réplica del Edificio 2 no se anuncia ni queda pendiente.
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {clave.pk}
    assert del_2.pk not in _nombradas(revision)


def _la_clave_vuelve_al_lote_de_otra(obra, control):
    """`el_1_se_fue` (el Edificio 1, la rama modelo, se retira; el 2 y el 3 empatan a cuatro
    réplicas y lo sucede el 2, el primero del árbol) y el archivo que trae de vuelta el 1 sin su
    «Muro N1» (1020), que pasa al final del 3, que tiene el suyo (3020)."""
    return el_1_se_fue(obra, control), con_edificios(3, movidos={1020: 3000})


def test_la_clave_que_vuelve_al_lote_de_otra_de_su_posicion_sale_de_la_rama_modelo(client):
    """El cruce: la rama modelo, en el 2, tiene su «Muro N1», que manda. La clave que vuelve al 3
    no manda, pero salió de la rama modelo: «Por revisar» la lista entre las que salieron de ella,
    y la revisión también, no entre las que pasan a un lote que ya tiene otra de su posición. Las
    demás del Edificio 1 vuelven como réplicas y no se anuncian."""
    presupuesto, contenido = _en_una_obra(_la_clave_vuelve_al_lote_de_otra)
    vuelve = partida_de_opus(1020)
    replicas = {partida_de_opus(i).pk for i in (1010, 1030, 1040)}

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, SALEN)
    assert "1 partida de control sale de la rama modelo" in seccion
    parte = elemento(seccion, VUELVEN)
    assert _porque(parte) == LA_TRAE_DE_VUELTA.format("Entrega de Edificio 2")
    (renglon,) = elementos(parte, "[data-partida]")
    assert f'data-partida="{vuelve.pk}"' in renglon
    assert texto(renglon) == "Muro N1 · de Entrega de Edificio 1 a Entrega de Edificio 3"
    assert AL_PASAR_A not in revision
    _cada_una_en_una_sola(revision)
    assert not replicas & set(_nombradas(revision))
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    (fila,) = elementos(salieron, "[data-partida]")
    assert f'data-partida="{vuelve.pk}"' in fila
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {vuelve.pk}


def _el_1_vuelve_y_el_2_se_va(obra, control):
    """En el prototipo, control de obra quita «Muro N3» del Edificio 3 (3040); una versión retira
    el Edificio 1, la rama modelo, y lo sucede el 2, el de más réplicas. El presupuesto y el
    archivo que, a la vez, retira el Edificio 2 y trae de vuelta el 1 solo con su «Muro N3» (1040):
    a la rama modelo la sucede el 3, con tres réplicas y sin «Muro N3»."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    _sin_replicas(3040)
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    return presupuesto, con_edificios(3, sin=(2,), formas={1: ("N3",)})


def test_la_parte_nombra_el_lote_de_la_rama_modelo_tras_la_sucesion(client):
    """El archivo retira el lote de la rama modelo de hoy, el Edificio 2, y a la vez trae de vuelta
    la clave «Muro N3» del 1 (1040). A la rama modelo la sucede el 3, donde no hay «Muro N3»: la
    clave manda en su posición y queda pendiente. El párrafo nombra el lote de la rama modelo que
    habrá al publicar, el 3, no el que el archivo retira."""
    presupuesto, contenido = _en_una_obra(_el_1_vuelve_y_el_2_se_va)
    vuelve = partida_de_opus(1040)
    assert vigente.rama_modelo(presupuesto).lote.nombre == "Entrega de Edificio 2"

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    assert "pasa a «Entrega de Edificio 3»" in texto(elemento(revision, "[data-sucesion]"))
    seccion = elemento(revision, SALEN)
    assert "1 partida de control sale de la rama modelo" in seccion
    parte = elemento(seccion, VUELVEN)
    assert _porque(parte) == LA_TRAE_DE_VUELTA.format("Entrega de Edificio 3")
    (renglon,) = elementos(parte, "[data-partida]")
    assert f'data-partida="{vuelve.pk}"' in renglon
    assert texto(renglon) == "Muro N3 · Entrega de Edificio 1"
    _cada_una_en_una_sola(revision)
    # Publicada, la rama modelo es el Edificio 3 y «Por revisar» lista la clave entre las que
    # salieron de ella: la misma, y ninguna más.
    assert vigente.rama_modelo(presupuesto).lote.nombre == "Entrega de Edificio 3"
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    (fila,) = elementos(salieron, "[data-partida]")
    assert f'data-partida="{vuelve.pk}"' in fila
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {vuelve.pk}


def _del_sucesor_al_lote_que_volvio(obra, control):
    """El Edificio 1 volvió con sus claves como réplicas (la rama modelo se quedó en el 2), y
    «Muro N1» del 2 (2020) pasa al 1, donde está la clave (1020)."""
    return el_1_volvio(obra, control), con_edificios(3, movidos={2020: 1000})


def test_la_clave_que_volvio_como_replica_y_vuelve_a_mandar_sale_de_la_rama_modelo(client):
    """La versión saca de la rama modelo «Muro N1» del 2, el que mandaba, y lo pasa al 1: la rama
    modelo se queda sin partida de esa posición y manda la clave que volvió (1020), que queda
    pendiente porque salió de la rama modelo, como la lista «Por revisar». La revisión la anuncia
    en la parte de las que vuelven fuera del lote de la rama modelo, no entre las que quedarán
    pendientes sin que el archivo las mueva, que son de las que comparten lote y no mandan (antes
    de #814 salía ahí). La del 2 sale en la misma sección, sin quedar pendiente."""
    presupuesto, contenido = _en_una_obra(_del_sucesor_al_lote_que_volvio)
    clave, del_2 = partida_de_opus(1020), partida_de_opus(2020)

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, SALEN)
    assert "2 partidas de control salen de la rama modelo" in seccion
    parte = elemento(seccion, VUELVEN)
    assert _porque(parte) == LA_TRAE_DE_VUELTA.format("Entrega de Edificio 2")
    (renglon,) = elementos(parte, "[data-partida]")
    assert f'data-partida="{clave.pk}"' in renglon
    assert texto(renglon) == "Muro N1 · Entrega de Edificio 1"
    assert f'data-partida="{del_2.pk}"' in elemento(seccion, "[data-sin-partida-en-la-rama]")
    assert "sin que el archivo la mueva" not in revision
    _cada_una_en_una_sola(revision)
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    (fila,) = elementos(salieron, "[data-partida]")
    assert f'data-partida="{clave.pk}"' in fila
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {clave.pk}


def _el_1_volvio_con_su_clave(obra, control):
    """`_el_1_vuelve()` ya publicado: «Muro N3» del Edificio 1 (1040) ya está pendiente. El
    presupuesto y el mismo archivo, que se revisa otra vez."""
    presupuesto, contenido = _el_1_vuelve()(obra, control)
    publicar_sintetico(obra, contenido)
    return presupuesto, contenido


def test_la_clave_que_ya_volvio_no_se_vuelve_a_anunciar(client):
    """«Por revisar» ya la lista entre las que salieron de la rama modelo: la revisión del mismo
    archivo no la vuelve a anunciar, ni en esa sección ni en otra."""
    presupuesto, contenido = _en_una_obra(_el_1_volvio_con_su_clave)
    vuelve = partida_de_opus(1040)
    assert _pendientes_de(client, presupuesto) == {vuelve.pk}

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    assert "sale de la rama modelo" not in revision
    for marca in (*POR_CAUSA, ANIDADAS):
        assert marca.strip("[]") not in revision, marca
    assert _anunciadas(revision) == set()
    # Control: la revisión sí dice sus cambios, y «Por revisar» la sigue listando entre las que
    # salieron de la rama modelo.
    assert texto(elemento(revision, "[data-cambios]")).startswith("0 renglones nuevos")
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    assert f'data-partida="{vuelve.pk}"' in salieron


def _muros_del_1_ya_en_el_2(obra, control):
    """El sintético tras la versión 2, que pasa «Muros» del Edificio 1 (21), la de la rama modelo,
    al Edificio 2: queda pendiente. El presupuesto y el mismo archivo, que la deja ahí."""
    presupuesto = _muros_y_cimentacion(obra, control)
    publicar_sintetico(obra, muros_del_edificio_1_al_2())
    return presupuesto, muros_del_edificio_1_al_2()


def test_la_de_la_rama_modelo_que_ya_paso_a_otro_lote_no_se_vuelve_a_anunciar(client):
    presupuesto, contenido = _en_una_obra(_muros_del_1_ya_en_el_2)
    muros = partida_de_opus(21)
    assert _pendientes_de(client, presupuesto) == {muros.pk}

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    assert "Muros · Entrega de Edificio 2" not in revision
    assert f'data-partida="{muros.pk}"' not in revision
    assert _anunciadas(revision) == set()
    # Control: la revisión sí es la del archivo, y «Por revisar» la sigue listando entre las que
    # salieron de la rama modelo.
    assert elemento(revision, "[data-cambios]")
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    assert f'data-partida="{muros.pk}"' in salieron


# --- El reparto, como dato ---------------------------------------------------------------------

SALIO = vigente.Causa.SALIO_DE_LA_RAMA_MODELO


def _secciones(revision: publicacion.Revision) -> dict[int, str]:
    """{pk: la marca de la sección, o de la parte, que la anuncia} de cada partida que la revisión
    anuncia como pendiente, leída de lo mismo que pinta cada una (`revisar.html`). Las dos de una
    pareja nueva, en la de una dentro de otra, si no las nombra otra. Falla si una partida sale en
    dos secciones por causa."""
    por_causa = {
        QUEDARAN: revision.quedaran_pendientes,
        VUELVEN: [p.partida for p in revision.vuelven_fuera_de_la_rama],
        DE_LA_RAMA_SIN_LOTE: [p.partida for p in revision.de_la_rama_sin_lote],
        DEMAS_SIN_LOTE: [p.partida for p in revision.demas_sin_lote],
        SIN_MOVERLAS: revision.pendientes_sin_moverlas,
        AL_PASAR: [p.partida for p in revision.pendientes_al_pasar_de_lote],
        AL_LLEGAR: [p.partida for p in revision.pendientes_al_llegar_con_su_lote],
    }
    secciones: dict[int, str] = {}
    for marca, nombradas in por_causa.items():
        for partida in nombradas:
            assert partida.pk not in secciones, (str(partida), secciones[partida.pk], marca)
            secciones[partida.pk] = marca
    for anidada in revision.anidadas_nuevas:
        for partida in (anidada.partida, anidada.contenedora):
            secciones.setdefault(partida.pk, ANIDADAS)
    return secciones


def _reparto(revision: publicacion.Revision) -> list[tuple[str, vigente.Causa | None, str | None]]:
    """Cada partida que quedará pendiente, en el orden del árbol y como la nombra la revisión, con
    su causa (la que le dará «Por revisar») y la sección que la anuncia (`_secciones`); None si
    ninguna, porque ya estaba pendiente."""
    secciones = _secciones(revision)
    return [(str(p), p.causa, secciones.get(p.partida.pk)) for p in revision.pendientes]


def _y_el_archivo(escenario, contenido):
    """`escenario`, que devuelve solo el presupuesto, con el archivo que se revisa
    (`contenido()`)."""

    def con_el_archivo(obra, control):
        return escenario(obra, control), contenido()

    return con_el_archivo


@pytest.mark.parametrize(
    ("escenario", "reparto"),
    [
        pytest.param(
            _el_1_vuelve(),
            [("Muro N3 · Entrega de Edificio 1", SALIO, VUELVEN)],
            id="límite aceptado",
        ),
        pytest.param(
            _el_1_vuelve(2030, 3020),
            [
                ("Muro N2 · Entrega de Edificio 1", SALIO, VUELVEN),
                ("Muro N3 · Entrega de Edificio 1", SALIO, VUELVEN),
            ],
            id="límite aceptado, en plural",
        ),
        pytest.param(
            _y_el_archivo(_retirada(_sin_los_muros_del_1), muros_del_edificio_1_al_2),
            [("Muros · de Entrega de Edificio 1 a Entrega de Edificio 2", SALIO, VUELVEN)],
            id="la clave retirada que vuelve a otro lote",
        ),
        pytest.param(
            _la_clave_vuelve_al_lote_de_otra,
            [("Muro N1 · de Entrega de Edificio 1 a Entrega de Edificio 3", SALIO, VUELVEN)],
            id="la clave que vuelve al lote de otra de su posición",
        ),
        pytest.param(
            _del_sucesor_al_lote_que_volvio,
            [("Muro N1 · Entrega de Edificio 1", SALIO, VUELVEN)],
            id="la clave que volvió como réplica y vuelve a mandar",
        ),
        pytest.param(
            _el_1_vuelve_y_el_2_se_va,
            [("Muro N3 · Entrega de Edificio 1", SALIO, VUELVEN)],
            id="la clave que vuelve con el archivo que retira el lote de la rama modelo",
        ),
        pytest.param(
            _el_1_volvio_con_su_clave,
            [("Muro N3 · Entrega de Edificio 1", SALIO, None)],
            id="la clave que ya volvió",
        ),
        pytest.param(
            _muros_del_1_ya_en_el_2,
            [("Muros · Entrega de Edificio 2", SALIO, None)],
            id="la de la rama modelo que ya pasó a otro lote",
        ),
        pytest.param(
            _y_el_archivo(_muros_y_cimentacion, muros_del_edificio_1_al_2),
            [("Muros · de Entrega de Edificio 1 a Entrega de Edificio 2", SALIO, QUEDARAN)],
            id="la de la rama modelo que el archivo pasa a otro lote",
        ),
        pytest.param(
            _una_replica_a_la_rama_modelo,
            [("Muro N1 · Entrega de Edificio 1", vigente.Causa.COMPARTE_LOTE, SIN_MOVERLAS)],
            id="sin que el archivo la mueva",
        ),
        pytest.param(
            _el_3_dentro_del_2(2020),
            [
                (
                    "Muro PB · de Entrega de Edificio 3 a Entrega de Edificio 2",
                    vigente.Causa.COMPARTE_LOTE,
                    AL_PASAR,
                ),
                (
                    "Muro N1 · de Entrega de Edificio 3 a Entrega de Edificio 2",
                    vigente.Causa.LLEGO_CON_SU_LOTE,
                    AL_LLEGAR,
                ),
                (
                    "Muro N2 · de Entrega de Edificio 3 a Entrega de Edificio 2",
                    vigente.Causa.COMPARTE_LOTE,
                    AL_PASAR,
                ),
                (
                    "Muro N3 · de Entrega de Edificio 3 a Entrega de Edificio 2",
                    vigente.Causa.COMPARTE_LOTE,
                    AL_PASAR,
                ),
            ],
            id="al pasar y al llegar con su lote",
        ),
        pytest.param(
            _y_el_archivo(_muros_y_cimentacion, lambda: arriba_de_los_lotes(23)),
            [
                (
                    "Cimentación · de Entrega de Edificio 1 a Fuera de los lotes",
                    vigente.Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE,
                    DE_LA_RAMA_SIN_LOTE,
                )
            ],
            id="la de la rama modelo que queda fuera de los lotes",
        ),
        pytest.param(
            _y_el_archivo(_la_retirada_sin_lote, lambda: arriba_de_los_lotes(13)),
            [("Cimentación", vigente.Causa.FUERA_DE_LOS_LOTES, DEMAS_SIN_LOTE)],
            id="la retirada sin lote que vuelve sin lote",
        ),
    ],
)
def test_la_revision_reparte_cada_pendiente_en_la_seccion_de_su_causa(client, escenario, reparto):
    """El reparto como dato, sobre la revisión (`publicacion.Revision`): cada partida que quedará
    pendiente, su causa y la sección que la anuncia. Una causa sin sección deja a la suya sin
    anunciar (None), y la prueba sale roja; solo la que ya está pendiente no se anuncia. Lo
    anunciado entre todas las secciones es lo que «Por revisar» lista de más tras publicar."""
    presupuesto, contenido = _en_una_obra(escenario)
    ya = _pendientes_de(client, presupuesto)
    administrador = administrador_que_publica()
    archivo = subir(administrador, presupuesto.obra, "version.json.gz", contenido)

    revision = publicacion.revisar(archivo, presupuesto)

    assert _reparto(revision) == reparto
    publicacion.publicar(administrador, archivo)
    assert set(_secciones(revision)) == _pendientes_de(client, presupuesto) - ya
