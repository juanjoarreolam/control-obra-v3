"""La revisión antes de publicar ve las réplicas que la publicación creará en los lotes nuevos
(#710). Un archivo que trae un edificio nuevo y le pasa, con su mismo ID, la réplica de otro
edificio deja en el lote nuevo dos partidas de la misma posición: la que llega y la réplica de la
rama modelo que nace en el renglón de esa posición. Las dos quedan pendientes, y la revisión las
anuncia como «Por revisar» las lista después de publicar: la que llega, al pasar a un lote que ya
tiene otra de su posición; la que nacerá, sin que el archivo la mueva. Publicar crea las mismas
réplicas que antes, y revisar no guarda nada.

La réplica que nacerá no tiene número al revisar: lo anunciado se compara con «Por revisar» por
nombre y lote, con repetidas.

El escenario: el prototipo de cuatro niveles (`prototipo_de_cuatro_niveles`): tres edificios con
«Muro PB» a «Muro N3», la rama modelo en el 1 y sus réplicas en el 2 y el 3, 12 partidas. Los
archivos se arman con `con_edificios`."""

import re
from collections import Counter

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from presupuesto import partidas, publicacion, vigente
from presupuesto.models import Lote, PartidaDeControl
from presupuesto.publicacion import subir
from presupuesto.tests.test_replica_fuera_de_los_lotes import _pendientes, _revisar_y_publicar
from presupuesto.tests.test_revision_de_la_rama_modelo import (
    AL_PASARLA,
    AL_PASARLAS,
    SIN_MOVERLA,
    SIN_MOVERLAS,
    _anunciadas,
    _cada_una_en_una_sola,
    _en_una_obra,
    _pendientes_de,
    _porque,
)
from presupuesto.tests.utiles import (
    CIMBRA_DE_LOSA,
    CONTRALIGAS,
    administrador_que_publica,
    cimentacion,
    con_cimentacion_y_losas,
    con_edificios,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    edificio_1_rehecho,
    losa,
    partida_de_opus,
    prototipo_con_menos_replicas_en_el_2,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    renglon_de_opus,
)
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

SIN_MOVERLAS_UNA = "1 partida de control quedará pendiente sin que el archivo la mueva"
AL_PASARLA_UNA = (
    "1 partida de control quedará pendiente al pasar a un lote que ya tiene otra de su posición"
)
# Las partes de la revisión que nombran a las que quedarán pendientes en un lote, con su lote de
# después: la réplica que nacerá sale en una de ellas.
EN_SU_LOTE = (
    "[data-pendientes-sin-moverlas]",
    "[data-pendientes-al-pasar-de-lote]",
    "[data-pendientes-al-llegar-con-su-lote]",
)


def _muro_n1_del_2_al_4() -> bytes:
    """El Edificio 4, nuevo, con sus cuatro muros, y «Muro N1» del Edificio 2 (2020), que pasa al
    final de él."""
    return con_edificios(4, movidos={2020: 4000})


def _revisar(client, presupuesto, contenido) -> tuple[str, str]:
    """Sube el archivo y lo revisa como el administrador, sin publicarlo: el HTML de la revisión y
    su dirección, para publicarlo después (`_publicar`)."""
    administrador = administrador_que_publica()
    archivo = subir(administrador, presupuesto.obra, "version.json.gz", contenido)
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(administrador)
    return client.get(url).text, url


def _publicar(client, url: str) -> None:
    client.force_login(administrador_que_publica())
    assert client.post(url, {}, follow=True).status_code == 200


def _nombre_y_lote(renglon: str) -> tuple[str, str]:
    """(nombre, lote de después) de un renglón de la revisión: «Muro N1 · de Entrega de Edificio 2
    a Entrega de Edificio 4» o, si el archivo no la mueve, «Muro N1 · Entrega de Edificio 4»."""
    nombre, lote = texto(renglon).split(" · ", 1)
    if pasa := re.fullmatch(r"de .+ a (.+)", lote):
        lote = pasa[1]
    return nombre, lote


def _anunciadas_por_nombre(revision: str) -> Counter:
    """Las que la revisión anuncia que quedarán pendientes en un lote (`EN_SU_LOTE`), por
    (nombre, lote de después), con repetidas."""
    return Counter(
        _nombre_y_lote(renglon)
        for marca in EN_SU_LOTE
        for seccion in elementos(revision, marca)
        for renglon in elementos(seccion, "[data-partida]")
    )


def _nombre_y_ubicacion(renglon: str) -> tuple[str, str]:
    """(nombre, ubicación) de un renglón de «Por revisar»: «Muro N1», «Entrega de
    Edificio 4 · N1»."""
    nombre = re.search(r"<td>(.*?)</td>", renglon, re.S)[1]
    return texto(nombre), texto(elemento(renglon, "[data-ubicacion]"))


def _en_su_lote_por_nombre(client, presupuesto) -> Counter:
    """Las que «Por revisar» lista entre las que comparten lote con otra de su posición y las que
    llegaron con su lote a otro, por (nombre, lote), con repetidas."""
    html = _pendientes(client, presupuesto)
    return Counter(
        (nombre, ubicacion.split(" · ")[0])
        for marca in ("[data-comparten-lote]", "[data-llegaron-con-su-lote]")
        for seccion in elementos(html, marca)
        for nombre, ubicacion in map(_nombre_y_ubicacion, elementos(seccion, "[data-partida]"))
    )


def _textos(revision: str, marca: str) -> list[str]:
    return [texto(r) for r in elementos(elemento(revision, marca), "[data-partida]")]


def _del_lote(presupuesto, nombre: str) -> list[int]:
    """Los ID de Opus de las partidas vigentes de ese lote, en el orden del árbol."""
    return [p.renglon.opus_id for p in vigente.partidas(presupuesto) if p.lote.nombre == nombre]


def test_la_revision_anuncia_las_dos_de_una_posicion_que_quedaran_en_el_lote_nuevo(client):
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    llega = partida_de_opus(2020)
    assert _pendientes_de(client, presupuesto) == set()

    revision = _revisar_y_publicar(client, presupuesto, _muro_n1_del_2_al_4())

    al_pasar = elemento(revision, "[data-pendientes-al-pasar-de-lote]")
    assert AL_PASARLA_UNA in al_pasar
    assert _porque(al_pasar) == AL_PASARLA
    assert _textos(revision, "[data-pendientes-al-pasar-de-lote]") == [
        "Muro N1 · de Entrega de Edificio 2 a Entrega de Edificio 4"
    ]
    sin_moverla = elemento(revision, "[data-pendientes-sin-moverlas]")
    assert SIN_MOVERLAS_UNA in sin_moverla
    assert _porque(sin_moverla) == SIN_MOVERLA
    assert _textos(revision, "[data-pendientes-sin-moverlas]") == [
        "Muro N1 · Entrega de Edificio 4"
    ]
    assert "data-pendientes-al-llegar-con-su-lote" not in revision
    _cada_una_en_una_sola(revision)
    # Tras publicar, «Por revisar» lista las dos entre las que comparten lote: la que llegó y la
    # réplica que nació en el «Muro N1» del 4.
    comparten = elemento(_pendientes(client, presupuesto), "[data-comparten-lote]")
    assert [_nombre_y_ubicacion(r) for r in elementos(comparten, "[data-partida]")] == [
        ("Muro N1", "Entrega de Edificio 4 · N1"),
        ("Muro N1", "Entrega de Edificio 4 · N1"),
    ]
    nacio = partida_de_opus(4020)
    assert _pendientes_de(client, presupuesto) == {llega.pk, nacio.pk}
    # Son las que anunció la revisión, por nombre y lote: la que nacerá no tenía número.
    assert (
        _anunciadas_por_nombre(revision)
        == _en_su_lote_por_nombre(client, presupuesto)
        == Counter({("Muro N1", "Entrega de Edificio 4"): 2})
    )
    assert _anunciadas(revision) == {llega.pk}


def test_las_demas_replicas_del_lote_nuevo_no_se_anuncian_ni_quedan_pendientes(client):
    """El control del caso anterior: «Muro PB», «Muro N2» y «Muro N3» del Edificio 4, que la
    publicación también replica, quedan solas en su posición en el lote nuevo."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)

    revision = _revisar_y_publicar(client, presupuesto, _muro_n1_del_2_al_4())

    for marca in EN_SU_LOTE:
        for seccion in elementos(revision, marca):
            for nivel in ("PB", "N2", "N3"):
                assert f"Muro {nivel}" not in seccion
    otras = {partida_de_opus(i).pk for i in (4010, 4030, 4040)}
    assert len(otras) == 3  # la publicación sí las creó
    assert not otras & _pendientes_de(client, presupuesto)
    # Control: la de «Muro N1» sí se anuncia.
    assert "Muro N1" in elemento(revision, "[data-pendientes-sin-moverlas]")


def test_revisar_no_guarda_nada(client):
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)

    revision, _ = _revisar(client, presupuesto, _muro_n1_del_2_al_4())

    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 12
    lotes = [lote.nombre for lote in Lote.objects.filter(renglon__presupuesto=presupuesto)]
    assert "Entrega de Edificio 4" not in lotes
    # Control: el presupuesto tiene sus tres lotes, y la revisión sí calculó la que nacerá.
    assert sorted(lotes) == [f"Entrega de Edificio {n}" for n in (1, 2, 3)]
    assert _textos(revision, "[data-pendientes-sin-moverlas]") == [
        "Muro N1 · Entrega de Edificio 4"
    ]


def test_publicar_crea_las_cuatro_replicas_del_lote_nuevo_y_deja_en_el_la_que_llega(client):
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)

    _revisar_y_publicar(client, presupuesto, _muro_n1_del_2_al_4())

    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 16
    assert _del_lote(presupuesto, "Entrega de Edificio 4") == [4010, 4020, 4030, 4040, 2020]
    # Las cuatro nuevas son réplicas de las de la rama modelo; la que llegó sigue siendo la del 2.
    claves = [partida_de_opus(i).pk for i in (1010, 1020, 1030, 1040)]
    assert [partida_de_opus(i).modelo_id for i in (4010, 4020, 4030, 4040)] == claves
    assert partida_de_opus(2020).modelo_id == claves[1]


def test_publicar_el_archivo_lee_el_arbol_y_las_partidas_como_antes():
    """Las mismas lecturas que antes de que la revisión viera las réplicas: la publicación las
    calcula con lo suyo, no con lo de la revisión."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    archivo = subir(
        administrador_que_publica(), presupuesto.obra, "version.json.gz", _muro_n1_del_2_al_4()
    )

    with anotar_consultas() as al_publicar:
        publicacion.publicar(administrador_que_publica(), archivo)

    assert contar(al_publicar) == Conteo(arboles=1, lecturas=2)


@pytest.mark.parametrize(
    ("contenido", "al_pasar", "nacen", "llegan", "nacidas"),
    [
        (
            lambda: con_edificios(4, movidos={2020: 4000, 2030: 4000}),
            [
                "Muro N1 · de Entrega de Edificio 2 a Entrega de Edificio 4",
                "Muro N2 · de Entrega de Edificio 2 a Entrega de Edificio 4",
            ],
            ["Muro N1 · Entrega de Edificio 4", "Muro N2 · Entrega de Edificio 4"],
            (2020, 2030),
            (4020, 4030),
        ),
        (
            lambda: con_edificios(5, movidos={2020: 4000, 3020: 5000}),
            [
                "Muro N1 · de Entrega de Edificio 2 a Entrega de Edificio 4",
                "Muro N1 · de Entrega de Edificio 3 a Entrega de Edificio 5",
            ],
            ["Muro N1 · Entrega de Edificio 4", "Muro N1 · Entrega de Edificio 5"],
            (2020, 3020),
            (4020, 5020),
        ),
    ],
    ids=["dos posiciones en un lote nuevo", "dos lotes nuevos"],
)
def test_las_que_quedaran_en_su_lote_nuevo_con_otra_de_su_posicion_van_en_plural(
    client, contenido, al_pasar, nacen, llegan, nacidas
):
    """Plural: el archivo le pasa al Edificio 4 «Muro N1» y «Muro N2» del 2, o trae los Edificios 4
    y 5 y les pasa «Muro N1» del 2 y del 3."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    llegan = {partida_de_opus(i).pk for i in llegan}

    revision = _revisar_y_publicar(client, presupuesto, contenido())

    seccion = elemento(revision, "[data-pendientes-al-pasar-de-lote]")
    assert (
        "2 partidas de control quedarán pendientes al pasar a un lote que ya tiene otra de su "
        "posición"
    ) in seccion
    assert _porque(seccion) == AL_PASARLAS
    assert _textos(revision, "[data-pendientes-al-pasar-de-lote]") == al_pasar
    seccion = elemento(revision, "[data-pendientes-sin-moverlas]")
    assert "2 partidas de control quedarán pendientes sin que el archivo las mueva" in seccion
    assert _porque(seccion) == SIN_MOVERLAS
    assert _textos(revision, "[data-pendientes-sin-moverlas]") == nacen
    _cada_una_en_una_sola(revision)
    nacidas = {partida_de_opus(i).pk for i in nacidas}
    assert _pendientes_de(client, presupuesto) == llegan | nacidas
    assert _anunciadas_por_nombre(revision) == _en_su_lote_por_nombre(client, presupuesto)
    assert _anunciadas(revision) == llegan


def test_las_que_naceran_en_dos_lotes_nuevos_van_en_el_orden_del_arbol(client):
    """El archivo trae los Edificios 4 y 5 y le pasa al 4 «Muro N1» y «Muro N2» del 2, y al 5 los
    del 3: nacen cuatro réplicas. La revisión las nombra lote por lote, en el lugar de su renglón,
    como «Por revisar» las lista después, y no en el orden en que se calculan (posición por
    posición)."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    contenido = con_edificios(5, movidos={2020: 4000, 2030: 4000, 3020: 5000, 3030: 5000})

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    assert _textos(revision, "[data-pendientes-sin-moverlas]") == [
        "Muro N1 · Entrega de Edificio 4",
        "Muro N2 · Entrega de Edificio 4",
        "Muro N1 · Entrega de Edificio 5",
        "Muro N2 · Entrega de Edificio 5",
    ]
    _cada_una_en_una_sola(revision)
    # «Por revisar», tras publicar, lista las que nacieron en ese orden, entre las que comparten
    # lote.
    nacidas = {partida_de_opus(i).pk: i for i in (4020, 4030, 5020, 5030)}
    comparten = elemento(_pendientes(client, presupuesto), "[data-comparten-lote]")
    en_pendientes = [
        nacidas[int(pk)]
        for pk in re.findall(r'data-partida="(\d+)"', comparten)
        if int(pk) in nacidas
    ]
    assert en_pendientes == [4020, 4030, 5020, 5030]
    assert _anunciadas_por_nombre(revision) == _en_su_lote_por_nombre(client, presupuesto)


def _revision_sin_secciones_por_su_lote(revision: str) -> None:
    """La revisión no trae ninguna de las partes de las que quedarán pendientes en un lote, y sí
    sus cuentas: la página salió."""
    for marca in EN_SU_LOTE:
        assert marca[1:-1] not in revision
    assert "renglones nuevos" in texto(elemento(revision, "[data-cambios]"))


def test_sin_su_propio_renglon_en_el_lote_nuevo_no_nace_otra_de_esa_posicion(client):
    """El archivo trae el Edificio 4 sin su «Muro N1» y le pasa el del 2: la réplica de «Muro N1»
    no casa con un renglón libre del 4 (el único «Muro N1» es el que llega), así que no nace."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    contenido = con_edificios(4, movidos={2020: 4000}, formas={4: ("PB", "N2", "N3")})

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    _revision_sin_secciones_por_su_lote(revision)
    assert _del_lote(presupuesto, "Entrega de Edificio 4") == [4010, 4030, 4040, 2020]
    assert _pendientes_de(client, presupuesto) == set()
    assert _anunciadas(revision) == set()


def test_la_que_sale_de_la_rama_modelo_no_se_replica_en_los_lotes_nuevos(client):
    """«Muro N1» del Edificio 1, la de la rama modelo, pasa al 2, y los del 2 y el 3 pasan a los
    Edificios 4 y 5, nuevos: la que salió de la rama modelo ya no se replica, así que en el 4 y el
    5 no nace ninguna réplica de esa posición. Solo queda pendiente ella, como hoy."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    clave = partida_de_opus(1020)
    contenido = con_edificios(5, movidos={1020: 2000, 2020: 4000, 3020: 5000})

    revision = _revisar_y_publicar(client, presupuesto, contenido)

    quedaran = elemento(revision, "[data-quedaran-pendientes]")
    assert [texto(r) for r in elementos(quedaran, "[data-partida]")] == [
        "Muro N1 · Entrega de Edificio 1"
    ]
    _revision_sin_secciones_por_su_lote(revision)
    assert _pendientes_de(client, presupuesto) == {clave.pk}
    salieron = elemento(_pendientes(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    assert f'data-partida="{clave.pk}"' in salieron
    # Control: los lotes nuevos sí reciben las réplicas de las que siguen en la rama modelo.
    assert _del_lote(presupuesto, "Entrega de Edificio 4") == [4010, 4030, 4040, 2020]
    assert _del_lote(presupuesto, "Entrega de Edificio 5") == [5010, 5030, 5040, 3020]


def _sucesion_con_el_1_rehecho(obra, control):
    """`prototipo_con_menos_replicas_en_el_2`: cuatro edificios, sin la réplica de «Muro PB» en
    el 2. El archivo rehace el Edificio 1 con otros ID (`edificio_1_rehecho`): el 1 viejo se
    retira y lo sucede el 3; el rehecho es un lote nuevo que también se llama «Entrega de Edificio
    1»."""
    return prototipo_con_menos_replicas_en_el_2(obra, control)


def test_la_replica_que_nacera_sale_de_la_partida_que_mandara_tras_la_sucesion(client):
    """El archivo rehace el Edificio 1 y le pasa «Muro N1» del 2. La réplica que nacerá en el 1
    rehecho es la de «Muro N1» del 3, el que manda tras la sucesión: con la rama modelo guardada,
    la del 1 viejo, que se retira, no nacería ninguna."""
    presupuesto = _en_una_obra(_sucesion_con_el_1_rehecho)
    llega = partida_de_opus(2020)

    revision = _revisar_y_publicar(
        client, presupuesto, con_edificios(4, rehechos=(1,), movidos={2020: 51000})
    )

    assert (
        "La rama modelo «Entrega de Edificio 1» sale de esta versión; pasa a «Entrega de "
        "Edificio 3»."
    ) in texto(elemento(revision, "[data-sucesion]"))
    al_pasar = elemento(revision, "[data-pendientes-al-pasar-de-lote]")
    assert AL_PASARLA_UNA in al_pasar
    assert _textos(revision, "[data-pendientes-al-pasar-de-lote]") == [
        "Muro N1 · de Entrega de Edificio 2 a Entrega de Edificio 1"
    ]
    assert SIN_MOVERLAS_UNA in elemento(revision, "[data-pendientes-sin-moverlas]")
    assert _textos(revision, "[data-pendientes-sin-moverlas]") == [
        "Muro N1 · Entrega de Edificio 1"
    ]
    comparten = elemento(_pendientes(client, presupuesto), "[data-comparten-lote]")
    assert [_nombre_y_ubicacion(r) for r in elementos(comparten, "[data-partida]")] == [
        ("Muro N1", "Entrega de Edificio 1 · N1"),
        ("Muro N1", "Entrega de Edificio 1 · N1"),
    ]
    assert _pendientes_de(client, presupuesto) == {llega.pk, partida_de_opus(51020).pk}
    assert _anunciadas_por_nombre(revision) == _en_su_lote_por_nombre(client, presupuesto)


def test_el_lote_rehecho_recibe_sus_cuatro_replicas_del_sucesor(client):
    """El control del caso anterior: el mismo archivo sin pasar «Muro N1» del 2. Ninguna queda
    pendiente, y el Edificio 1 rehecho recibe las cuatro réplicas del 3, que sucede a la rama
    modelo, en sus propios muros."""
    presupuesto = _en_una_obra(_sucesion_con_el_1_rehecho)

    revision = _revisar_y_publicar(client, presupuesto, edificio_1_rehecho())

    assert "pasa a «Entrega de Edificio 3»" in elemento(revision, "[data-sucesion]")
    _revision_sin_secciones_por_su_lote(revision)
    muros = (10, 20, 30, 40)
    assert _del_lote(presupuesto, "Entrega de Edificio 1") == [51000 + m for m in muros]
    del_3 = [partida_de_opus(3000 + m) for m in muros]
    rehechas = [partida_de_opus(51000 + m) for m in muros]
    assert [p.modelo_id for p in rehechas] == [p.modelo_id for p in del_3]
    assert [p.etiqueta for p in rehechas] == ["PB", "N1", "N2", "N3"]
    assert _pendientes_de(client, presupuesto) == set()


def test_publicar_replica_con_la_rama_modelo_de_la_base_y_no_con_la_que_vio_la_revision(client):
    """Control de obra le quitó «Muro N3» a la rama modelo, con sus réplicas, y lo vuelve a elegir
    en el Edificio 1 después de que el administrador revisó y antes de que publique: el Edificio
    4 recibe también la réplica de «Muro N3», en su propio «Muro N3». Lo que la revisión calculó
    no se guarda ni se reusa al publicar."""
    presupuesto = _en_una_obra(prototipo_de_cuatro_niveles)
    control = get_user_model().objects.get(username="control")
    partidas.quitar(control, partida_de_opus(1040))
    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 9

    revision, url = _revisar(client, presupuesto, _muro_n1_del_2_al_4())
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 1040)])
    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 12
    _publicar(client, url)

    assert PartidaDeControl.objects.filter(presupuesto=presupuesto).count() == 16
    assert _del_lote(presupuesto, "Entrega de Edificio 4") == [4010, 4020, 4030, 4040, 2020]
    # Control: la revisión vio la rama modelo sin «Muro N3».
    assert _textos(revision, "[data-pendientes-sin-moverlas]") == [
        "Muro N1 · Entrega de Edificio 4"
    ]


def _la_cimbra_de_losa_elegida(obra, control):
    """La cimentación y las losas de dos edificios (`prototipo_de_cimentacion_y_losas`), con la
    «Cimbra de losa» de la «LOSA N1» del Edificio 1 elegida como partida de un concepto, y su
    réplica en el 2."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    cimbra = renglon_de_opus(presupuesto, concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA))
    partidas.elegir(control, presupuesto, [cimbra])
    return presupuesto


def _las_contraligas_juntas(obra, control):
    """La cimentación y las losas de dos edificios, con las cuatro contraligas del Edificio 1
    juntas en «Contraligas», una partida de varios conceptos, y su réplica en el 2."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    contraligas = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in CONTRALIGAS
    ]
    partidas.juntar(control, presupuesto, contraligas, "Contraligas")
    return presupuesto


@pytest.mark.parametrize(
    ("escenario", "contenido", "llega", "nombre"),
    [
        (
            _la_cimbra_de_losa_elegida,
            lambda: con_cimentacion_y_losas(
                3, movidos={concepto_de_la_losa(2, 1, CIMBRA_DE_LOSA): losa(3, 1)}
            ),
            lambda: partida_de_opus(concepto_de_la_losa(2, 1, CIMBRA_DE_LOSA)),
            "LOSA N1 › Cimbra de losa",
        ),
        (
            _las_contraligas_juntas,
            lambda: con_cimentacion_y_losas(3, movidos={cimentacion(2): 3000}),
            lambda: PartidaDeControl.objects.get(agrupador__opus_id=cimentacion(2)),
            "CIMENTACION EDIFICIO › Contraligas",
        ),
    ],
    ids=["un concepto", "varios conceptos"],
)
def test_la_replica_que_nacera_se_nombra_como_la_nombrara_pendientes(
    client, escenario, contenido, llega, nombre
):
    """La réplica que nacerá no tiene renglón en la base: se nombra con el del archivo, con su
    agrupador, como la nombrará «Por revisar» cuando exista. El Edificio 3, nuevo, recibe la «Cimbra
    de losa» del 2 en su «LOSA N1», o la «CIMENTACION EDIFICIO» del 2 con sus «Contraligas»."""
    presupuesto = _en_una_obra(escenario)
    llega = llega()

    revision = _revisar_y_publicar(client, presupuesto, contenido())

    assert _textos(revision, "[data-pendientes-al-pasar-de-lote]") == [
        f"{nombre} · de Entrega de Edificio 2 a Entrega de Edificio 3"
    ]
    assert _textos(revision, "[data-pendientes-sin-moverlas]") == [
        f"{nombre} · Entrega de Edificio 3"
    ]
    assert (
        _anunciadas_por_nombre(revision)
        == _en_su_lote_por_nombre(client, presupuesto)
        == Counter({(nombre, "Entrega de Edificio 3"): 2})
    )
    assert _anunciadas(revision) == {llega.pk}
    assert len(_pendientes_de(client, presupuesto) - {llega.pk}) == 1
