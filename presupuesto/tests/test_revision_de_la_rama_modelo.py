"""La revisión antes de publicar parte las partidas que salen de la rama modelo entre las que
quedarán pendientes para control de obra y las que no, con la regla de «Por revisar» (#552): queda
pendiente la que tiene réplicas y la que el archivo deja fuera de los lotes; no, la que no tiene
réplicas y pasa a otro lote (queda como una elegida en su lote nuevo). En su propia sección,
anuncia las que quedarán pendientes sin que el archivo las mueva (#608) y, en otra, las que el
archivo pasa a un lote que ya tiene otra de su posición: entre todas sus secciones, las mismas que
«Por revisar» lista después.

El escenario: Muros y Cimentación elegidas en el Edificio 1, la rama modelo, con réplicas en el 2
y en el 3, como en `test_replica_fuera_de_los_lotes`, de donde salen sus ayudantes. Las de #608
usan los prototipos de cuatro niveles (`con_edificios`)."""

import re

import pytest
from django.contrib.auth import get_user_model

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, publicacion
from presupuesto.publicacion import subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_replica_fuera_de_los_lotes import _pendientes, _revisar_y_publicar
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    administrador_que_publica,
    archivo_sintetico,
    arriba_de_los_lotes,
    con_cimentacion_y_losas,
    con_edificios,
    concepto_de_la_cimentacion,
    edificio_3_dentro_del_1,
    el_1_se_fue,
    el_1_volvio,
    losa,
    muros_del_2_en_el_1,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    rama_modelo_rehecha,
    renglon_de_opus,
)
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

QUEDARA = (
    "Su agrupador pasa a otro lote. No impide publicar: quedará pendiente para control de obra y "
    "ya no se replicará en los lotes nuevos. Lo que ya se le cargó conserva su lote."
)
QUEDARAN = (
    "Sus agrupadores pasan a otro lote. No impide publicar: quedarán pendientes para control de "
    "obra y ya no se replicarán en los lotes nuevos. Lo que ya se les cargó conserva su lote."
)
SIN_REPLICAS = (
    "No tiene réplicas en los demás lotes: al publicar queda como una partida elegida en su lote "
    "nuevo y ya no se replicará en los lotes nuevos, sin quedar pendiente para control de obra. "
    "Lo que ya se le cargó conserva su lote."
)
SIN_REPLICAS_LAS_DOS = (
    "No tienen réplicas en los demás lotes: al publicar quedan como partidas elegidas en su lote "
    "nuevo y ya no se replicarán en los lotes nuevos, sin quedar pendientes para control de obra. "
    "Lo que ya se les cargó conserva su lote."
)


def _porque(parte: str) -> str:
    """El párrafo que explica una parte de la sección, como se lee."""
    [parrafo] = re.findall(r"<p[^>]*>.*?</p>", parte, re.S)
    return texto(parrafo)


@pytest.fixture
def presupuesto():
    return _en_una_obra(_muros_y_cimentacion)


def _muros_y_cimentacion(obra, control):
    """El sintético con lotes, con «Muros» (21) y «Cimentación» (23) elegidas en el Edificio 1, la
    rama modelo, con sus réplicas en el 2 y en el 3."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    return presupuesto


def _las_dos_al_edificio_2() -> bytes:
    """El sintético tras mover en Opus «Muros» (21) y «Cimentación» (23) del Edificio 1 al 2."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in (21, 23):
            renglon.update(RenglonPadreId=10, Indice=renglon["Indice"] + 2)
    return archivo_sintetico(renglones=renglones)


def _sin_replicas_de_la_cimentacion():
    _sin_replicas(13, 33)


def _sin_replicas(*opus_ids: int):
    control = get_user_model().objects.get(username="control")
    for opus_id in opus_ids:
        partidas.quitar(control, partida_de_opus(opus_id))


def test_la_que_pasa_a_otro_lote_sin_replicas_no_promete_pendiente(client, presupuesto):
    _sin_replicas_de_la_cimentacion()
    muros, cimentacion = partida_de_opus(21), partida_de_opus(23)

    revision = _revisar_y_publicar(client, presupuesto, _las_dos_al_edificio_2())

    seccion = elemento(revision, "[data-fuera-de-la-rama-modelo]")
    assert "2 partidas de control salen de la rama modelo" in seccion
    quedaran = elemento(seccion, "[data-quedaran-pendientes]")
    assert "Muros · Entrega de Edificio 1" in quedaran
    assert "Cimentación" not in quedaran
    assert _porque(quedaran) == QUEDARA
    sin_pendiente = elemento(seccion, "[data-sin-pendiente]")
    assert "Cimentación · Entrega de Edificio 1" in sin_pendiente
    assert "Muros" not in sin_pendiente
    assert _porque(sin_pendiente) == SIN_REPLICAS
    # No tendrá otra partida de su posición: su posición no queda sin partida en la rama (#730).
    assert "data-sin-partida-en-la-rama" not in revision
    # Después de publicar, «Por revisar» cumple lo dicho: Muros sí, Cimentación no.
    html = _pendientes(client, presupuesto)
    salieron = elemento(html, "[data-fuera-de-la-rama-modelo]")
    assert f'data-partida="{muros.pk}"' in salieron
    assert "Muros" in salieron
    # La Cimentación no es pendiente en ninguna lista de partidas (la pantalla sí nombra el
    # agrupador «Cimentación» entre los conceptos sin partida de otros lotes).
    assert "Cimentación" not in salieron
    assert f'data-partida="{cimentacion.pk}"' not in html


def test_con_replicas_las_dos_quedaran_pendientes_en_plural(client, presupuesto):
    revision = _revisar_y_publicar(client, presupuesto, _las_dos_al_edificio_2())

    seccion = elemento(revision, "[data-fuera-de-la-rama-modelo]")
    assert "2 partidas de control salen de la rama modelo" in seccion
    quedaran = elemento(seccion, "[data-quedaran-pendientes]")
    assert "Muros · Entrega de Edificio 1" in quedaran
    assert "Cimentación · Entrega de Edificio 1" in quedaran
    assert _porque(quedaran) == QUEDARAN
    assert "data-sin-pendiente" not in revision
    # «Por revisar» lista las dos.
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    assert "Muros" in salieron and "Cimentación" in salieron


def test_sin_replicas_las_dos_no_prometen_pendiente_en_plural(client, presupuesto):
    _sin_replicas(11, 13, 31, 33)
    muros, cimentacion = partida_de_opus(21), partida_de_opus(23)

    revision = _revisar_y_publicar(client, presupuesto, _las_dos_al_edificio_2())

    seccion = elemento(revision, "[data-fuera-de-la-rama-modelo]")
    assert "2 partidas de control salen de la rama modelo" in seccion
    sin_pendiente = elemento(seccion, "[data-sin-pendiente]")
    assert "Muros · Entrega de Edificio 1" in sin_pendiente
    assert "Cimentación · Entrega de Edificio 1" in sin_pendiente
    assert _porque(sin_pendiente) == SIN_REPLICAS_LAS_DOS
    assert "data-quedaran-pendientes" not in revision
    # Después de publicar, ninguna de las dos es pendiente; la pantalla sí trae pendientes.
    html = _pendientes(client, presupuesto)
    assert f'data-partida="{muros.pk}"' not in html
    assert f'data-partida="{cimentacion.pk}"' not in html
    assert "Cimentación" in html


def test_una_sola_que_sale_va_en_singular(client, presupuesto):
    revision = _revisar_y_publicar(client, presupuesto, muros_del_edificio_1_al_2())

    seccion = elemento(revision, "[data-fuera-de-la-rama-modelo]")
    assert "1 partida de control sale de la rama modelo" in seccion
    quedaran = elemento(seccion, "[data-quedaran-pendientes]")
    assert "Muros · Entrega de Edificio 1" in quedaran
    assert _porque(quedaran) == QUEDARA
    assert "data-sin-pendiente" not in revision
    # Ninguna otra parte de pendientes la nombra (#709).
    for otra in (
        "data-fuera-de-los-lotes",
        "data-anidadas",
        "data-pendientes-sin-moverlas",
        "data-pendientes-al-pasar-de-lote",
        "data-pendientes-al-llegar-con-su-lote",
    ):
        assert otra not in revision, otra
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {partida_de_opus(21).pk}


def test_la_que_queda_fuera_de_los_lotes_sin_replicas_si_queda_pendiente(client, presupuesto):
    """Una regla «sin réplicas no queda pendiente» fallaría aquí."""
    _sin_replicas_de_la_cimentacion()
    cimentacion = partida_de_opus(23)

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(23))

    # Sin lote, entre las que quedan fuera de los lotes y no entre las que salen de la rama modelo
    # (#730); sin réplicas, con las demás.
    seccion = elemento(revision, "[data-fuera-de-los-lotes]")
    assert "1 partida de control queda fuera de los lotes" in seccion
    demas = elemento(seccion, "[data-demas-sin-lote]")
    assert "Cimentación · Entrega de Edificio 1" in demas
    assert "quedará pendiente para control de obra" in demas
    assert "data-fuera-de-la-rama-modelo" not in revision
    fuera = elemento(_pendientes(client, presupuesto), "[data-fuera-de-los-lotes]")
    assert f'data-partida="{cimentacion.pk}"' in fuera


def test_la_que_queda_fuera_de_los_lotes_con_replicas_queda_pendiente(client, presupuesto):
    cimentacion = partida_de_opus(23)

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(23))

    # Con réplicas, en la parte de la rama modelo de las que quedan fuera de los lotes (#730).
    seccion = elemento(revision, "[data-fuera-de-los-lotes]")
    assert "1 partida de control queda fuera de los lotes" in seccion
    assert "Cimentación · Entrega de Edificio 1" in elemento(seccion, "[data-de-la-rama-sin-lote]")
    assert "data-fuera-de-la-rama-modelo" not in revision
    # «Por revisar» la lista entre las de la rama modelo que quedaron fuera de los lotes (#729).
    html = _pendientes(client, presupuesto)
    assert f'data-partida="{cimentacion.pk}"' in elemento(html, "[data-de-la-rama-sin-lote]")
    assert "data-fuera-de-la-rama-modelo" not in html


@pytest.fixture
def en_el_sucesor():
    """El prototipo de cuatro edificios con la rama modelo en el Edificio 3, que sucedió al 1
    (`rama_modelo_rehecha`): sus partidas no son la clave de su posición, la llevan como modelo."""
    control = crear_usuario("control")
    obra = crear_obra()
    asignar(control, "control-de-obra", obra)
    return rama_modelo_rehecha(obra, control)


def _muro_n1_del_3_al_4() -> bytes:
    """«Muro N1» del Edificio 3 (renglón 3020) pasa al Edificio 4, que trae el suyo (4020)."""
    return con_edificios(4, rehechos=(1,), movidos={3020: 4000})


def test_la_del_sucesor_que_pasa_a_un_lote_con_otra_de_su_posicion_queda_pendiente(
    client, en_el_sucesor
):
    """No es la clave de su posición: «tiene réplicas» no se le pregunta a su pk. Queda de más
    en su lote nuevo, con la que ya estaba (`RamaModelo.de_mas`)."""
    del_3, del_4 = partida_de_opus(3020), partida_de_opus(4020)

    revision = _revisar_y_publicar(client, en_el_sucesor, _muro_n1_del_3_al_4())

    seccion = elemento(revision, "[data-fuera-de-la-rama-modelo]")
    assert "1 partida de control sale de la rama modelo" in seccion
    quedaran = elemento(seccion, "[data-quedaran-pendientes]")
    assert "Muro N1 · Entrega de Edificio 3" in quedaran
    assert "quedará pendiente para control de obra" in quedaran
    assert "data-sin-pendiente" not in revision
    # Después de publicar, «Por revisar» cumple lo dicho: las dos comparten lote (#708).
    comparten = elemento(_pendientes(client, en_el_sucesor), "[data-comparten-lote]")
    assert f'data-partida="{del_3.pk}"' in comparten
    assert f'data-partida="{del_4.pk}"' in comparten


def test_la_del_sucesor_que_pasa_a_un_lote_sin_otra_de_su_posicion_no_queda_pendiente(
    client, en_el_sucesor
):
    """El control de la anterior: una regla «la del sucesor siempre queda pendiente» falla aquí."""
    control = get_user_model().objects.get(username="control")
    del_3 = partida_de_opus(3020)
    partidas.quitar(control, partida_de_opus(4020))

    revision = _revisar_y_publicar(client, en_el_sucesor, _muro_n1_del_3_al_4())

    seccion = elemento(revision, "[data-fuera-de-la-rama-modelo]")
    # Su posición tiene partidas en otros lotes: no dice «No tiene réplicas» (#730).
    assert "Muro N1 · Entrega de Edificio 3" in elemento(seccion, "[data-sin-partida-en-la-rama]")
    assert "data-sin-pendiente" not in revision
    assert "data-quedaran-pendientes" not in revision
    assert "data-pendientes-sin-moverlas" not in revision
    html = _pendientes(client, en_el_sucesor)
    assert f'data-partida="{del_3.pk}"' not in html
    # Control: «Por revisar» sí salió, con la posición que se quedó sin partida en la rama modelo.
    assert "Muro N1" in html


# Las que quedarán pendientes sin que el archivo las mueva (#608): la regla de «Por revisar»,
# aplicada al árbol del archivo, deja pendiente también la otra partida de su posición en el lote
# que recibe.

SIN_MOVERLA = (
    "El archivo deja en su lote otra partida de su misma posición. No impide publicar: quedará "
    "pendiente para control de obra, que quita una de las dos en Partidas de control; mientras "
    "tanto su avance no se captura ni se programa. Lo que ya se le cargó conserva su lote."
)
SIN_MOVERLAS = (
    "El archivo deja en su lote otra partida de su misma posición. No impide publicar: quedarán "
    "pendientes para control de obra, que quita una de las dos en Partidas de control; mientras "
    "tanto su avance no se captura ni se programa. Lo que ya se les cargó conserva su lote."
)
# Y las que el archivo sí mueve, a un lote que ya tiene otra de su posición (H3 de la revisión).
AL_PASARLA = (
    "El archivo la pasa a un lote donde ya hay otra partida de su misma posición. No impide "
    "publicar: quedará pendiente para control de obra, que quita una de las dos en Partidas de "
    "control; mientras tanto su avance no se captura ni se programa. Lo que ya se le cargó "
    "conserva su lote."
)
AL_PASARLAS = (
    "El archivo las pasa a un lote donde ya hay otra partida de su misma posición. No impide "
    "publicar: quedarán pendientes para control de obra, que quita una de las dos en Partidas de "
    "control; mientras tanto su avance no se captura ni se programa. Lo que ya se les cargó "
    "conserva su lote."
)


def _partidas_en(html: str, *marcas: str) -> set[int]:
    """Los pk de las partidas (`data-partida`) de las secciones con esas marcas que trae la página;
    ninguno de las que no trae."""
    return {
        int(pk)
        for marca in marcas
        for seccion in elementos(html, marca)
        for pk in re.findall(r'data-partida="(\d+)"', seccion)
    }


def _anunciadas(revision: str) -> set[int]:
    """Las partidas que la revisión anuncia como pendientes: las que salen de la rama modelo y
    quedarán pendientes, las dos partes (las que el archivo pasa a otro lote y las que vuelven
    fuera del lote de la rama modelo, #814), las que quedan fuera de los lotes, las de una dentro
    de otra (la de adentro, como las marca «Por revisar»), las que quedarán pendientes sin que el
    archivo las mueva, las que quedarán pendientes al pasar a un lote que ya tiene otra de su
    posición y las que quedarán pendientes al llegar con su lote a otro (#709)."""
    return _partidas_en(
        revision,
        "[data-quedaran-pendientes]",
        "[data-vuelven-fuera-de-la-rama]",
        "[data-fuera-de-los-lotes]",
        "[data-anidadas]",
        "[data-pendientes-sin-moverlas]",
        "[data-pendientes-al-pasar-de-lote]",
        "[data-pendientes-al-llegar-con-su-lote]",
    )


# Las secciones de la revisión que dicen por qué quedará pendiente cada partida (la de las que
# salen de la rama modelo, entera), salvo la de una dentro de otra, que como hoy puede nombrar una
# que también sale en otra (#709).
POR_CAUSA = (
    "[data-fuera-de-la-rama-modelo]",
    "[data-fuera-de-los-lotes]",
    "[data-pendientes-sin-moverlas]",
    "[data-pendientes-al-pasar-de-lote]",
    "[data-pendientes-al-llegar-con-su-lote]",
)


def _nombradas(revision: str) -> list[int]:
    """Los pk de las partidas que nombran las secciones por causa (`POR_CAUSA`), con repetidas;
    también los negativos de las réplicas que nacerán en los lotes nuevos (#710), que aún no
    tienen número."""
    return [
        int(pk)
        for marca in POR_CAUSA
        for seccion in elementos(revision, marca)
        for pk in re.findall(r'data-partida="(-?\d+)"', seccion)
    ]


def _cada_una_en_una_sola(revision: str) -> None:
    """Ninguna partida sale en dos secciones por causa."""
    nombradas = _nombradas(revision)
    assert len(nombradas) == len(set(nombradas)), nombradas


def _pendientes_de(client, presupuesto) -> set[int]:
    """Las partidas vigentes que «Por revisar» lista como pendientes: las que salieron de la rama
    modelo, las de ella que quedaron fuera de los lotes (#729), las demás que quedaron fuera, las
    que comparten lote con otra de su posición, las que llegaron con su lote a otro y las que
    quedaron dentro de otra."""
    return _partidas_en(
        _pendientes(client, presupuesto),
        "[data-fuera-de-la-rama-modelo]",
        "[data-de-la-rama-sin-lote]",
        "[data-fuera-de-los-lotes]",
        "[data-comparten-lote]",
        "[data-llegaron-con-su-lote]",
        "[data-anidadas]",
    )


def _en_una_obra(escenario):
    """Lo que devuelve `escenario(obra, control)` en una obra nueva con control de obra
    («control»): su presupuesto o, si la prueba necesita algo más del escenario (el archivo de la
    versión que se revisa, una partida), el presupuesto con eso."""
    control = crear_usuario("control")
    obra = crear_obra()
    asignar(control, "control-de-obra", obra)
    return escenario(obra, control)


def _del_sucesor_a_un_lote_con_la_suya(obra, control):
    """«Muro N1» del Edificio 3, el sucesor de la rama modelo, pasa al 4, que ya tiene el suyo
    (4020): los datos de `test_la_del_sucesor_que_pasa_a_un_lote_con_otra_de_su_posicion…`."""
    return rama_modelo_rehecha(obra, control), _muro_n1_del_3_al_4()


def _una_replica_a_la_rama_modelo(obra, control):
    """«Muro N1» del Edificio 2 (2020) pasa al 1, la rama modelo, donde está la clave (1020)."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    return presupuesto, con_edificios(3, movidos={2020: 1000})


def _la_clave_vuelve_a_la_rama_modelo(obra, control):
    """El Edificio 1, retirado, vuelve sin su «Muro N1» (1020, la clave), que entra al 2, la rama
    modelo, que ya tiene el suyo (2020)."""
    return el_1_se_fue(obra, control), con_edificios(3, movidos={1020: 2000})


def _una_replica_al_lote_de_otra(obra, control):
    """«Muro N1» del Edificio 2 (2020) pasa al 3, que ya tiene el suyo (3020): ninguna de las dos
    es de la rama modelo, y ningún dato dice cuál llegó, así que quedan pendientes las dos."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    return presupuesto, con_edificios(3, movidos={2020: 3000})


@pytest.mark.parametrize(
    ("escenario", "pendiente", "dice"),
    [
        (_del_sucesor_a_un_lote_con_la_suya, 4020, "Muro N1 · Entrega de Edificio 4"),
        (_una_replica_a_la_rama_modelo, 1020, "Muro N1 · Entrega de Edificio 1"),
    ],
    ids=[
        "la del sucesor a un lote con la suya",
        "una réplica al lote de la rama modelo",
    ],
)
def test_la_revision_anuncia_la_que_quedara_pendiente_sin_que_el_archivo_la_mueva(
    client, escenario, pendiente, dice
):
    presupuesto, contenido = _en_una_obra(escenario)
    assert _pendientes_de(client, presupuesto) == set()

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, "[data-pendientes-sin-moverlas]")
    assert "1 partida de control quedará pendiente sin que el archivo la mueva" in seccion
    assert _porque(seccion) == SIN_MOVERLA
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{partida_de_opus(pendiente).pk}"' in renglon
    assert texto(renglon) == dice
    # El archivo no la mueve: no sale también entre las que pasan a otro lote.
    assert "data-pendientes-al-pasar-de-lote" not in revision
    # Lo que anunció entre todas sus secciones es lo que «Por revisar» lista: ni una más ni una
    # menos.
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto)


@pytest.mark.parametrize(
    ("escenario", "pendiente", "dice"),
    [
        (
            _la_clave_vuelve_a_la_rama_modelo,
            1020,
            "Muro N1 · de Entrega de Edificio 1 a Entrega de Edificio 2",
        ),
        (
            _una_replica_al_lote_de_otra,
            2020,
            "Muro N1 · de Entrega de Edificio 2 a Entrega de Edificio 3",
        ),
    ],
    ids=["la clave de un lote retirado a la rama modelo", "una réplica al lote de otra"],
)
def test_la_revision_anuncia_la_que_quedara_pendiente_al_pasar_a_un_lote_con_otra_de_su_posicion(
    client, escenario, pendiente, dice
):
    """El archivo sí la mueve: la revisión la nombra con sus dos lotes, el de hoy y el de
    después."""
    presupuesto, contenido = _en_una_obra(escenario)
    assert _pendientes_de(client, presupuesto) == set()
    pasa = partida_de_opus(pendiente).pk

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, "[data-pendientes-al-pasar-de-lote]")
    assert (
        "1 partida de control quedará pendiente al pasar a un lote que ya tiene otra de su posición"
    ) in seccion
    assert _porque(seccion) == AL_PASARLA
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{pasa}"' in renglon
    assert texto(renglon) == dice
    # No sale también entre las que el archivo no mueve.
    sin_moverlas = "".join(elementos(revision, "[data-pendientes-sin-moverlas]"))
    assert f'data-partida="{pasa}"' not in sin_moverlas
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto)


def test_la_que_recibe_en_su_lote_a_otra_de_su_posicion_sale_sola_entre_las_que_no_se_mueven(
    client,
):
    """La otra pendiente de `_una_replica_al_lote_de_otra`: la del Edificio 3 (3020), que el
    archivo deja en su lote, sale entre las que quedarán pendientes sin moverlas con su lote, y
    sola: la del 2, que pasa, va aparte."""
    presupuesto, contenido = _en_una_obra(_una_replica_al_lote_de_otra)
    se_queda, pasa = partida_de_opus(3020).pk, partida_de_opus(2020).pk

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, "[data-pendientes-sin-moverlas]")
    assert "1 partida de control quedará pendiente sin que el archivo la mueva" in seccion
    assert _porque(seccion) == SIN_MOVERLA
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{se_queda}"' in renglon
    assert texto(renglon) == "Muro N1 · Entrega de Edificio 3"
    # La del 2, en la misma revisión, entre las que pasan a un lote con otra de su posición, no
    # entre las que llegan con su lote a otro (#709).
    al_pasar = elemento(revision, "[data-pendientes-al-pasar-de-lote]")
    assert (
        "1 partida de control quedará pendiente al pasar a un lote que ya tiene otra de su posición"
    ) in al_pasar
    (renglon,) = elementos(al_pasar, "[data-partida]")
    assert f'data-partida="{pasa}"' in renglon
    assert texto(renglon) == "Muro N1 · de Entrega de Edificio 2 a Entrega de Edificio 3"
    assert "data-pendientes-al-llegar-con-su-lote" not in revision
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {se_queda, pasa}


def test_la_replica_que_entra_a_la_rama_modelo_deja_pendiente_la_clave_y_la_revision_la_nombra(
    client,
):
    """Antes, la revisión no decía nada de partidas: el archivo no saca a ninguna de la rama
    modelo ni de los lotes."""
    presupuesto, contenido = _en_una_obra(_una_replica_a_la_rama_modelo)
    clave = partida_de_opus(1020)

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, "[data-pendientes-sin-moverlas]")
    assert f'data-partida="{clave.pk}"' in seccion
    assert "data-fuera-de-la-rama-modelo" not in revision
    assert "data-fuera-de-los-lotes" not in revision
    # Comparte el lote de la rama modelo con la réplica que entró (#708).
    comparten = elemento(_pendientes(client, presupuesto), "[data-comparten-lote]")
    assert f'data-partida="{clave.pk}"' in comparten
    # Control: la réplica que entró manda en su posición y no queda pendiente.
    assert f'data-partida="{partida_de_opus(2020).pk}"' not in comparten


def test_dos_que_quedaran_pendientes_sin_que_el_archivo_las_mueva_van_en_plural(client):
    """«Muro N1» y «Muro N2» del Edificio 2 pasan al 1, la rama modelo: quedan las dos claves."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    contenido = con_edificios(3, movidos={2020: 1000, 2030: 1000})

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, "[data-pendientes-sin-moverlas]")
    assert "2 partidas de control quedarán pendientes sin que el archivo las mueva" in seccion
    assert _porque(seccion) == SIN_MOVERLAS
    assert [texto(r) for r in elementos(seccion, "[data-partida]")] == [
        "Muro N1 · Entrega de Edificio 1",
        "Muro N2 · Entrega de Edificio 1",
    ]
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto)


def test_las_de_un_lote_que_entra_en_otro_quedaran_pendientes_al_pasar_a_el(client, presupuesto):
    """El Edificio 3 entra en el 1, la rama modelo: sus réplicas de «Cimentación» (33) y «Muros»
    (31) pasan con él a un lote que ya tiene las de su posición, las claves (23 y 21), que no quedan
    pendientes. La revisión las nombra con sus dos lotes, no solo con el de después, como si el
    archivo no las moviera y fueran las de la rama modelo."""
    pasan = {partida_de_opus(i).pk for i in (31, 33)}

    revision = _revisar_y_publicar(client, presupuesto, edificio_3_dentro_del_1())

    seccion = elemento(revision, "[data-pendientes-al-pasar-de-lote]")
    assert (
        "2 partidas de control quedarán pendientes al pasar a un lote que ya tiene otra de su "
        "posición"
    ) in seccion
    assert _porque(seccion) == AL_PASARLAS
    assert [texto(r) for r in elementos(seccion, "[data-partida]")] == [
        "Cimentación · de Entrega de Edificio 3 a Entrega de Edificio 1",
        "Muros · de Entrega de Edificio 3 a Entrega de Edificio 1",
    ]
    assert "data-pendientes-sin-moverlas" not in revision
    # Llegan con su lote, pero a uno donde están las de su posición (#709).
    assert "data-pendientes-al-llegar-con-su-lote" not in revision
    _cada_una_en_una_sola(revision)
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == pasan


@pytest.mark.parametrize(
    ("contenido", "su_seccion", "anunciada"),
    [
        (lambda: arriba_de_los_lotes(13), "[data-fuera-de-los-lotes]", 13),
        (muros_dentro_de_la_cimentacion, "[data-anidadas]", 21),
    ],
    ids=["una réplica fuera de los lotes", "una dentro de otra"],
)
def test_la_que_nombra_otra_seccion_no_sale_en_la_de_sin_moverla(
    client, presupuesto, contenido, su_seccion, anunciada
):
    """«Cimentación» del Edificio 2 (13) sube arriba de los lotes, o «Muros» del 1 (21) entra en su
    «Cimentación» (23): la regla las deja pendientes y ya las nombra su sección."""
    revision = _revisar_y_publicar(client, presupuesto, contenido())

    assert f'data-partida="{partida_de_opus(anunciada).pk}"' in elemento(revision, su_seccion)
    assert "data-pendientes-sin-moverlas" not in revision
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto)


def _ya_fuera_de_los_lotes(obra, control, cimentacion: int):
    """Una «Cimentación» ya quedó fuera de los lotes con la versión 2. La 3 la deja así y pasa
    «Muros» del Edificio 2 (11) al 1, la rama modelo, donde está la clave (21)."""
    presupuesto = _muros_y_cimentacion(obra, control)
    publicar_sintetico(obra, arriba_de_los_lotes(cimentacion))
    return presupuesto, muros_del_2_en_el_1(arriba=(cimentacion,))


def _la_replica_ya_fuera_de_los_lotes(obra, control):
    """La del Edificio 2 (13), una réplica."""
    return _ya_fuera_de_los_lotes(obra, control, 13)


def _la_clave_ya_fuera_de_los_lotes(obra, control):
    """La del Edificio 1 (23), la de la rama modelo."""
    return _ya_fuera_de_los_lotes(obra, control, 23)


def _la_clave_ya_en_otro_lote(obra, control, *, pasa_a: int = 3000):
    """«Muro N1» del Edificio 1 (1020, la clave) ya pasó al 3, al que se le quitó el suyo: quedó
    pendiente, sola en su lote. La versión la deja así (o la pasa al edificio `pasa_a`) y pasa
    «Muro N2» del 2 (2030) al 1, la rama modelo, donde está la clave (1030)."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=4)
    partidas.quitar(control, partida_de_opus(3020))
    publicar_sintetico(obra, con_edificios(4, movidos={1020: 3000}))
    return presupuesto, con_edificios(4, movidos={1020: pasa_a, 2030: 1000})


def _la_clave_ya_en_otro_lote_pasa_al_2(obra, control):
    """La clave ya pendiente en el 3 pasa al 2, que tiene el suyo (2020): sigue pendiente."""
    return _la_clave_ya_en_otro_lote(obra, control, pasa_a=2000)


@pytest.mark.parametrize(
    ("escenario", "ya", "nueva", "dice"),
    [
        (_la_replica_ya_fuera_de_los_lotes, 13, 21, "Muros · Entrega de Edificio 1"),
        (_la_clave_ya_fuera_de_los_lotes, 23, 21, "Muros · Entrega de Edificio 1"),
        (_la_clave_ya_en_otro_lote, 1020, 1030, "Muro N2 · Entrega de Edificio 1"),
        (_la_clave_ya_en_otro_lote_pasa_al_2, 1020, 1030, "Muro N2 · Entrega de Edificio 1"),
    ],
    ids=[
        "la réplica ya fuera de los lotes",
        "la clave ya fuera de los lotes",
        "la clave ya en otro lote",
        "la clave ya en otro lote pasa a otro",
    ],
)
def test_la_revision_no_vuelve_a_anunciar_la_que_ya_estaba_pendiente(
    client, escenario, ya, nueva, dice
):
    """La versión deja pendiente una partida que ya lo estaba con otra versión, como estaba o en
    otro lote, y deja pendiente otra sin moverla: la sección nombra solo la nueva, y ninguna dice
    que la de antes pasa de lote. «Por revisar» ya listaba la de antes, y el porqué de la sección
    («deja en su lote otra partida de su misma posición») no es el suyo."""
    presupuesto, contenido = _en_una_obra(escenario)
    ya, nueva = partida_de_opus(ya).pk, partida_de_opus(nueva).pk
    assert _pendientes_de(client, presupuesto) == {ya}

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    seccion = elemento(revision, "[data-pendientes-sin-moverlas]")
    (renglon,) = elementos(seccion, "[data-partida]")
    assert f'data-partida="{nueva}"' in renglon
    assert texto(renglon) == dice
    # La de antes sigue pendiente, y la revisión no la anuncia en ninguna sección.
    assert _pendientes_de(client, presupuesto) == {ya, nueva}
    assert _anunciadas(revision) == {nueva}


def test_la_regla_lee_la_rama_modelo_como_queda_tras_la_sucesion(client):
    """El Edificio 1 volvió con sus claves como réplicas y la versión retira el 2, el sucesor: la
    rama pasa al 1, donde están las claves, que mandan y no quedan pendientes. Con la rama de hoy
    (el 2, retirado) la regla las daría por salidas de ella."""
    presupuesto = _en_una_obra(el_1_volvio)

    revision = _revisar_y_publicar(client, presupuesto, con_edificios(3, sin=(2,)))

    assert "pasa a «Entrega de Edificio 1»" in elemento(revision, "[data-sucesion]")
    assert "data-pendientes-sin-moverlas" not in revision
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == set()


def test_las_que_llegan_con_su_lote_no_dejan_pendiente_a_la_que_ya_estaba(client, en_el_sucesor):
    """El Edificio 3, el sucesor, entra con sus cuatro muros al 4: el archivo retira su lote y lo
    sigue trayendo. Las que llegan quedan pendientes; las del 4, que ya estaban, no, aunque
    compartan lote con otra de su posición: la regla reconoce a las que llegaron por el lote
    retirado del archivo, no por los de la versión vigente."""
    llegan = {partida_de_opus(i).pk for i in (3010, 3020, 3030, 3040)}

    revision = _revisar_y_publicar(
        client, en_el_sucesor, con_edificios(4, rehechos=(1,), movidos={3000: 4000})
    )

    quedaran = elemento(revision, "[data-quedaran-pendientes]")
    assert _partidas_en(quedaran, "[data-quedaran-pendientes]") == llegan
    assert "data-pendientes-sin-moverlas" not in revision
    assert _anunciadas(revision) == _pendientes_de(client, en_el_sucesor) == llegan


def test_la_que_llega_al_lote_que_el_archivo_retira_se_reconoce_en_su_arbol(client, en_el_sucesor):
    """El archivo mete el Edificio 2, sin partidas, en el 4, y pasa al 2 «Muro N1» del 3, la rama
    modelo (3020): en el árbol del archivo, y no en el de la versión vigente, llega con el lote
    retirado. Queda pendiente ella, no la del 4 (4020), que ya estaba."""
    _sin_replicas(2020, 2030, 2040)
    llega = partida_de_opus(3020)

    revision = _revisar_y_publicar(
        client, en_el_sucesor, con_edificios(4, rehechos=(1,), movidos={2000: 4000, 3020: 2000})
    )

    assert f'data-partida="{llega.pk}"' in elemento(revision, "[data-quedaran-pendientes]")
    assert "data-pendientes-sin-moverlas" not in revision
    assert _anunciadas(revision) == _pendientes_de(client, en_el_sucesor) == {llega.pk}


def test_la_que_pasa_a_otro_lote_sin_replicas_y_queda_dentro_de_otra_quedara_pendiente(
    client, presupuesto
):
    """«Muros» del Edificio 1 (21), sin réplicas, entra en la «Cimentación» del 2 (13): sin réplicas
    quedaría como una elegida en su lote nuevo, pero queda dentro de otra. La regla lo sabe por el
    lugar que tendrá cada partida en el árbol del archivo."""
    _sin_replicas(11, 31)
    muros = partida_de_opus(21)

    revision = _revisar_y_publicar(client, presupuesto, muros_dentro_de_la_cimentacion(en=13))

    assert f'data-partida="{muros.pk}"' in elemento(revision, "[data-quedaran-pendientes]")
    assert "data-sin-pendiente" not in revision
    assert f'data-partida="{muros.pk}"' in elemento(revision, "[data-anidadas]")
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {muros.pk}


def test_la_que_pasa_a_un_lote_nuevo_sin_replicas_no_promete_pendiente(client):
    """«Muro N1» del Edificio 1 (1020), sin réplicas, pasa al 4, que la versión crea: queda como una
    elegida en su lote nuevo. La regla le da el lote que tendrá, aunque todavía no exista."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    _sin_replicas(2020, 3020)
    clave = partida_de_opus(1020)

    revision = _revisar_y_publicar(client, presupuesto, con_edificios(4, movidos={1020: 4000}))

    assert f'data-partida="{clave.pk}"' in elemento(revision, "[data-sin-pendiente]")
    assert "data-quedaran-pendientes" not in revision
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == set()
    # Control: «Por revisar» salió, con la posición que se quedó sin partida en la rama modelo.
    assert "Muro N1" in _pendientes(client, presupuesto)


def test_dos_de_una_posicion_en_dos_lotes_nuevos_no_comparten_lote(client):
    """«Muro N1» del Edificio 1 (1020, la clave) pasa al 2, y las del 2 y el 3 (2020 y 3020) a los
    Edificios 4 y 5, que la versión crea: cada una queda sola en su lote nuevo. Solo queda
    pendiente la clave, que sale de la rama modelo con réplicas."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    clave = partida_de_opus(1020)
    contenido = con_edificios(5, movidos={1020: 2000, 2020: 4000, 3020: 5000})

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    assert f'data-partida="{clave.pk}"' in elemento(revision, "[data-quedaran-pendientes]")
    assert "data-pendientes-sin-moverlas" not in revision
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == {clave.pk}


def _contraligas_juntas_y_la_losa(obra, control):
    """La cimentación y las losas de dos edificios: las contraligas del Edificio 1 juntas en
    «Contraligas» y la «LOSA N1», con sus réplicas en el 2. Devuelve el presupuesto y la réplica
    de «Contraligas» del 2."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    contraligas = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in CONTRALIGAS
    ]
    _, del_2 = partidas.juntar(control, presupuesto, contraligas, "Contraligas").creadas
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, losa(1, 1))])
    return presupuesto, del_2


def test_el_concepto_que_sale_de_su_partida_no_la_deja_dentro_de_otra(client):
    """La versión pasa la CT-2 del Edificio 2 a la «LOSA N1» del 1: sale de «Contraligas» del 2 (se
    desliga), que no queda dentro de la losa aunque su concepto de antes sí."""
    presupuesto, del_2 = _en_una_obra(_contraligas_juntas_y_la_losa)
    contenido = con_cimentacion_y_losas(
        movidos={concepto_de_la_cimentacion(2, CT2_25X35): losa(1, 1)}
    )

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    assert f'data-partida="{del_2.pk}"' in elemento(revision, "[data-conceptos-que-salen]")
    assert "data-pendientes-sin-moverlas" not in revision
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == set()


def test_una_version_que_no_deja_pendientes_no_muestra_la_seccion_y_si_sus_cuentas(client):
    """La versión agrega el Edificio 4 (siete renglones: el edificio y tres muros con su m2) y
    retira «Muro N3» de los tres (seis renglones). Nada queda pendiente."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    contenido = con_edificios(4, niveles=("PB", "N1", "N2"))

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    assert "data-pendientes-sin-moverlas" not in revision
    cambios = texto(elemento(revision, "[data-cambios]"))
    assert cambios.startswith("7 renglones nuevos")
    assert "y 6 retirados respecto de la versión vigente" in cambios
    assert _anunciadas(revision) == _pendientes_de(client, presupuesto) == set()


def test_publicar_no_calcula_lo_que_la_revision_avisa_de_las_partidas():
    """Publicar revisa el archivo para saber si lo puede publicar. Lo que la revisión avisa de las
    partidas no lo impide, y publicar no lo calcula: lee todas las partidas vigentes solo para
    publicar (quién sucede a la rama modelo, el lote de cada una y la réplica en los lotes
    nuevos), no también las veces que las lee la revisión."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    contenido = con_edificios(3, movidos={2020: 1000})
    archivo = subir(administrador_que_publica(), presupuesto.obra, "version.json.gz", contenido)

    with anotar_consultas() as al_revisar:
        revision = publicacion.revisar(archivo)
    with anotar_consultas() as al_publicar:
        publicacion.publicar(administrador_que_publica(), archivo)

    assert contar(al_publicar) == Conteo(arboles=1, lecturas=2)
    # Control: la revisión sí avisa, y lee las partidas más veces.
    assert [str(p) for p in revision.pendientes_sin_moverlas] == ["Muro N1 · Entrega de Edificio 1"]
    assert contar(al_revisar).lecturas > 2
