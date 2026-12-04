"""El aviso a control de obra al publicar una versión (spec #808, G6; decisiones T28-D1 y T28-D3):
cuántas partidas de control dejó pendientes y cuántos conceptos sin partida, con liga a «Por
revisar»; la versión base pide elegir las partidas.

Caso base: Arboleda sintético publicado como «Vivienda», con «Cimentación» y «Muros» elegidas en el
Edificio 1 y replicadas; control de obra, residente, compras y dirección con rol en Bosques
Arboleda; el administrador que publica, sin rol. Sin conceptos sin partida ni partidas pendientes
antes de la versión 2. Los `on_commit` de la publicación corren, como en producción, al terminar
de publicar (el análisis de las estadísticas lo apaga el `conftest.py` raíz)."""

import logging
import re

import pytest
from django.urls import reverse

from obras import avisos
from obras.models import Aviso
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_obra,
    crear_usuario,
    enlaces_de_la_bandeja,
)
from presupuesto import partidas, publicacion, versiones, vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    FIRME,
    administrador_que_publica,
    arboleda,
    archivo_sintetico,
    con_totales,
    concepto_sintetico,
    de_otro_archivo,
    muro_en_la_cimentacion_que_sube,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
    subir_arriba_de_los_lotes,
)
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

# Los renglones del sintético: «Muros» y «Cimentación» de cada edificio, y el muro de «Muros» del
# Edificio 1 (su concepto).
MUROS = {1: 21, 2: 11, 3: 31}
CIMENTACION = {1: 23, 2: 13, 3: 33}
MURO_DEL_1 = 22


@pytest.fixture
def g():
    """Arboleda sintético (`presupuesto.tests.utiles.arboleda`) publicado como «Vivienda»."""
    return arboleda(nombre="Vivienda")


@pytest.fixture
def publicar(django_capture_on_commit_callbacks):
    """Publica en la obra y corre los `on_commit` de la publicación, como al terminar la
    petición."""

    def publicar(obra, contenido=None, **opciones):
        with django_capture_on_commit_callbacks(execute=True):
            return publicar_sintetico(obra, contenido, **opciones)

    return publicar


def version(*, arriba: tuple[int, ...] = (), sueltos: int = 0, sin: tuple[int, ...] = ()) -> bytes:
    """El sintético tras cambios en Opus: `arriba` sube esos agrupadores, con su concepto, arriba
    de los lotes (`subir_arriba_de_los_lotes`: su partida queda fuera de los lotes); `sueltos`
    agrega esos conceptos de Firme directo en «Presupuesto», sin partida, y `sin` quita esos
    agrupadores con su concepto."""
    quitados = set(sin) | {r + 1 for r in sin}
    renglones = [
        r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] not in quitados
    ]
    for agrupador in arriba:
        subir_arriba_de_los_lotes(renglones, agrupador)
    renglones += [concepto_sintetico(40 + i, 2, 0, 1, FIRME, "10") for i in range(sueltos)]
    renglones = con_totales(renglones)
    raiz = next(r for r in renglones if r["RenglonPadreId"] is None)
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": raiz["Total"]}
    return archivo_sintetico(renglones=renglones, proyecto=proyecto)


_PARTIDA = re.compile(r'data-partida="(\d+)"')


def textos(usuario) -> list[str]:
    return [recibido.aviso.texto for recibido in avisos.bandeja(usuario)]


def sin_leer(usuario) -> list[str]:
    return [r.aviso.texto for r in avisos.bandeja(usuario) if r.leido_en is None]


def por_revisar(presupuesto) -> str:
    return reverse("presupuesto:partidas", args=[presupuesto.pk]) + "#pendientes"


def pendientes(presupuesto) -> set[int]:
    """Los ID de Opus de las partidas vigentes pendientes para control de obra."""
    vigentes = vigente.partidas(presupuesto)
    return {p.renglon.opus_id for p in vigentes if p.pk in vigente.pendientes(vigentes)}


# Al publicar una versión que deja partidas pendientes o conceptos sin partida, control de obra
# recibe un aviso con las cuentas.

# La versión 2 del caso base de las cuentas: «Muros» del Edificio 2 y «Cimentación» del Edificio 3
# quedan fuera de los lotes, pendientes, y un concepto queda sin partida.
DOS_Y_UNO = {"arriba": (MUROS[2], CIMENTACION[3]), "sueltos": 1}


def test_la_version_que_deja_partidas_pendientes_y_conceptos_sin_partida_avisa_con_las_cuentas(
    g, publicar
):
    publicar(g.obra, version(**DOS_Y_UNO))

    assert pendientes(g.presupuesto) == {MUROS[2], CIMENTACION[3]}
    assert textos(g.control) == [
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida."
    ]
    (recibido,) = avisos.bandeja(g.control)
    assert recibido.aviso.enlace == por_revisar(g.presupuesto)


@pytest.mark.parametrize(
    "cambios, texto",
    [
        ({"arriba": (MUROS[2],)}, "La versión 2 de Vivienda dejó 1 partida de control pendiente."),
        ({"sueltos": 3}, "La versión 2 de Vivienda dejó 3 conceptos sin partida."),
    ],
    ids=["solo-partidas", "solo-conceptos"],
)
def test_con_una_sola_cosa_el_aviso_dice_solo_esa(g, publicar, cambios, texto):
    publicar(g.obra, version(**cambios))

    assert textos(g.control) == [texto]


def test_cuenta_la_de_la_rama_modelo_que_solo_resuelve_otra_version(g, publicar):
    publicar(g.obra, version(arriba=(CIMENTACION[1],)))

    assert pendientes(g.presupuesto) == {CIMENTACION[1]}
    assert textos(g.control) == ["La versión 2 de Vivienda dejó 1 partida de control pendiente."]


def test_cuenta_lo_que_siguen_dejando_las_versiones_anteriores(g, publicar):
    publicar(g.obra, version(**DOS_Y_UNO))

    publicar(g.obra, version(arriba=(MUROS[2], CIMENTACION[3], CIMENTACION[2]), sueltos=1))

    assert textos(g.control) == [
        "La versión 3 de Vivienda dejó 3 partidas de control pendientes y 1 concepto sin partida."
    ]


def test_las_cifras_del_aviso_son_las_de_por_revisar(client, g, publicar):
    publicar(g.obra, version(**DOS_Y_UNO))
    client.force_login(g.control)

    seccion = elemento(client.get(por_revisar(g.presupuesto)).text, "[data-pendientes]")

    nombradas = {partida_de_opus(opus).pk for opus in (MUROS[2], CIMENTACION[3])}
    assert set(map(int, _PARTIDA.findall(seccion))) == nombradas
    assert "1 concepto sin partida: sus insumos no se pueden requisitar." in elemento(
        seccion, "[data-resumen]"
    )
    assert textos(g.control) == [
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida."
    ]


def test_no_cuenta_las_retiradas(client, g, publicar):
    publicar(g.obra, version(sin=(MUROS[3],)))

    assert textos(g.control) == []
    # Control: la versión sí retiró la partida, y «Por revisar» la lista.
    client.force_login(g.control)
    seccion = elemento(client.get(por_revisar(g.presupuesto)).text, "[data-pendientes]")
    assert "1 partida retirada" in elemento(seccion, "[data-cuantas-retiradas]")


def test_una_pareja_cuenta_sus_dos_partidas(client, g, publicar):
    publicar(g.obra, muros_dentro_de_la_cimentacion())

    assert textos(g.control) == ["La versión 2 de Vivienda dejó 2 partidas de control pendientes."]
    client.force_login(g.control)
    anidadas = elemento(client.get(por_revisar(g.presupuesto)).text, "[data-anidadas]")
    (renglon,) = elementos(anidadas, "[data-partida]")
    assert "Muros" in renglon
    assert "Cimentación" in elemento(renglon, '[data-etiqueta="Dentro de"]')


def test_la_de_una_pareja_que_ademas_tiene_causa_cuenta_una_vez(client, publicar):
    """El cruce del ticket: la versión 2 sube la «Cimentación» del Edificio 1 arriba de los lotes y
    mete en ella «Muros» del Edificio 1, así que las dos quedan además entre las de la rama modelo
    fuera de los lotes. «Muros» es aquí la partida de su muro, el concepto 22: el agrupador, dentro
    de la que subió, quedaría en el nivel de lotificación y sería un lote más
    (`muro_en_la_cimentacion_que_sube`)."""
    g = arboleda(con_partidas=False, nombre="Vivienda")
    elegidos = [renglon_de_opus(g.presupuesto, i) for i in (MURO_DEL_1, CIMENTACION[1])]
    partidas.elegir(g.control, g.presupuesto, elegidos)

    publicar(g.obra, muro_en_la_cimentacion_que_sube())

    assert pendientes(g.presupuesto) == {MURO_DEL_1, CIMENTACION[1]}
    assert textos(g.control) == ["La versión 2 de Vivienda dejó 2 partidas de control pendientes."]
    # Sumar las secciones de «Por revisar» daría 3: las dos son de la rama modelo y quedaron fuera
    # de los lotes, y el muro quedó dentro de la «Cimentación».
    client.force_login(g.control)
    seccion = elemento(client.get(por_revisar(g.presupuesto)).text, "[data-pendientes]")
    assert "2 partidas de control de la rama modelo quedaron fuera de los lotes" in elemento(
        seccion, "[data-cuantas-de-la-rama-sin-lote]"
    )
    assert "1 partida de control quedó dentro de otra" in elemento(
        seccion, "[data-cuantas-anidadas]"
    )


# La versión base pide elegir las partidas.


def test_la_version_base_pide_elegir_sus_partidas(g, publicar):
    base = publicar(g.obra, de_otro_archivo("Urbanización"), nombre="Urbanización")

    assert textos(g.control) == ["Se publicó Urbanización: elige sus partidas de control."]
    assert enlaces_de_la_bandeja(g.control) == [por_revisar(base.presupuesto)]


# Le llega a quien elige partidas, no a quien publicó ni a los demás.


def test_le_llega_a_control_de_obra_y_no_a_los_demas_ni_a_quien_publico(g, publicar):
    publicar(g.obra, version(**DOS_Y_UNO))

    assert len(textos(g.control)) == 1
    for usuario in (g.residente, g.compras, g.direccion, administrador_que_publica()):
        assert textos(usuario) == []


def test_a_quien_publica_y_elige_partidas_no_le_llega(g, publicar):
    publica = crear_administrador("publica-y-elige")
    asignar(publica, "control-de-obra", g.obra)

    publicar(g.obra, version(**DOS_Y_UNO), quien=publica)

    assert textos(publica) == []
    assert len(textos(g.control)) == 1


def test_a_control_de_obra_de_otra_obra_no_le_llega(g, publicar):
    de_otra = crear_usuario("control-de-otra")
    asignar(de_otra, "control-de-obra", crear_obra("Real de Minas"))

    publicar(g.obra, version(**DOS_Y_UNO))

    assert textos(de_otra) == []
    assert len(textos(g.control)) == 1


def test_la_liga_solo_a_quien_abre_partidas_de_control(client, g, publicar):
    elige = con_rol(
        crear_administrador("da-roles"), crear_usuario("elige"), g.obra, "presupuestos.editar"
    )

    publicar(g.obra, version(**DOS_Y_UNO))

    texto = (
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida."
    )
    assert textos(elige) == textos(g.control) == [texto]
    assert enlaces_de_la_bandeja(elige) == [""]
    liga = por_revisar(g.presupuesto)
    assert enlaces_de_la_bandeja(g.control) == [liga]
    client.force_login(g.control)
    assert client.get(liga).status_code == 200
    client.force_login(elige)
    assert client.get(liga).status_code == 403


def test_inicio_de_control_de_obra_sigue_sin_pendientes_y_con_un_aviso_sin_leer(
    client, g, publicar
):
    publicar(g.obra, version(**DOS_Y_UNO))
    client.force_login(g.control)

    inicio = client.get(reverse("inicio")).text

    assert "No tienes nada pendiente." in elemento(inicio, "[data-sin-pendientes]")
    assert avisos.sin_leer(g.control) == 1


# La versión siguiente del mismo presupuesto lo reemplaza o lo retira.


def test_la_version_siguiente_reemplaza_el_que_no_se_leyo(g, publicar):
    publicar(g.obra, version(**DOS_Y_UNO))

    publicar(g.obra, version(arriba=(MUROS[2],)))

    assert (
        sin_leer(g.control)
        == textos(g.control)
        == ["La versión 3 de Vivienda dejó 1 partida de control pendiente."]
    )


def test_el_leido_se_queda_y_llega_el_de_la_version_siguiente(g, publicar):
    publicar(g.obra, version(**DOS_Y_UNO))
    avisos.marcar_leidos(g.control)

    publicar(g.obra, version(arriba=(MUROS[2],)))

    assert textos(g.control) == [
        "La versión 3 de Vivienda dejó 1 partida de control pendiente.",
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida.",
    ]
    assert sin_leer(g.control) == ["La versión 3 de Vivienda dejó 1 partida de control pendiente."]


def test_la_version_que_ya_no_deja_nada_retira_el_que_no_se_leyo(g, publicar):
    otro = crear_usuario("otro-control")
    asignar(otro, "control-de-obra", g.obra)
    publicar(g.obra, version(**DOS_Y_UNO))
    avisos.marcar_leidos(otro)

    publicar(g.obra, version())

    assert pendientes(g.presupuesto) == set()
    assert textos(g.control) == []
    # Control: lo leído se queda.
    assert textos(otro) == [
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida."
    ]
    assert sin_leer(otro) == []


def test_quien_publica_y_elige_partidas_pierde_el_que_no_leyo(g, publicar):
    publica = crear_administrador("publica-y-elige")
    asignar(publica, "control-de-obra", g.obra)
    publicar(g.obra, version(**DOS_Y_UNO))
    assert len(sin_leer(publica)) == 1  # Control: el de la versión 2 sí le llegó.

    publicar(g.obra, version(arriba=(MUROS[2],)), quien=publica)

    assert textos(publica) == []
    assert sin_leer(g.control) == ["La versión 3 de Vivienda dejó 1 partida de control pendiente."]


def test_el_de_otro_presupuesto_de_la_obra_no_se_toca(g, publicar):
    publicar(g.obra, de_otro_archivo("Urbanización"), nombre="Urbanización")

    publicar(g.obra, version(**DOS_Y_UNO))

    assert sin_leer(g.control) == [
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida.",
        "Se publicó Urbanización: elige sus partidas de control.",
    ]


def test_resolver_en_partidas_de_control_no_lo_retira(g, publicar):
    publicar(g.obra, version(**DOS_Y_UNO))

    for opus in (MUROS[2], CIMENTACION[3]):
        partidas.quitar(g.control, partida_de_opus(opus))

    assert pendientes(g.presupuesto) == set()  # Control: sí se resolvieron.
    assert sin_leer(g.control) == [
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida."
    ]


# Si calcular el aviso falla, la publicación queda.


def test_si_calcular_el_aviso_falla_la_version_queda_publicada(
    client, g, publicar, caplog, monkeypatch
):
    def falla(presupuesto, la_rama=None):
        raise RuntimeError("falla forzada")

    monkeypatch.setattr(vigente, "estado_de_las_partidas", falla)

    with caplog.at_level(logging.WARNING, logger="presupuesto.publicacion"):
        nueva = publicar(g.obra, version(**DOS_Y_UNO))

    assert versiones.vigente_de(g.presupuesto) == nueva
    assert nueva.numero == 2
    assert Aviso.objects.count() == 0
    (anotado,) = [r for r in caplog.records if r.name == "presupuesto.publicacion"]
    assert "No se avisó a control de obra" in anotado.getMessage()
    assert "falla forzada" in anotado.exc_text or "falla forzada" in str(anotado.exc_info[1])
    monkeypatch.undo()
    client.force_login(g.control)
    assert (
        client.get(reverse("presupuesto:presupuesto", args=[g.presupuesto.pk])).status_code == 200
    )


def test_si_calcular_el_aviso_falla_el_de_la_version_anterior_sigue_sin_leer(
    g, publicar, caplog, monkeypatch
):
    """Nadie recibe el aviso a medias: la falla llega después de retirar el aviso sin leer de la
    versión anterior, y el retiro se deshace con ella."""
    publicar(g.obra, version(**DOS_Y_UNO))
    de_la_2 = (
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida."
    )
    assert sin_leer(g.control) == [de_la_2]

    def falla(presupuesto, la_rama=None):
        raise RuntimeError("falla forzada")

    monkeypatch.setattr(vigente, "estado_de_las_partidas", falla)
    with caplog.at_level(logging.WARNING, logger="presupuesto.publicacion"):
        nueva = publicar(g.obra, version(arriba=(MUROS[2],)))

    assert nueva.numero == 3
    assert versiones.vigente_de(g.presupuesto) == nueva
    assert sin_leer(g.control) == textos(g.control) == [de_la_2]
    # Control: el aviso de la versión 3 sí se intentó, y falló.
    (anotado,) = [r for r in caplog.records if r.name == "presupuesto.publicacion"]
    assert "No se avisó a control de obra de la versión 3" in anotado.getMessage()


# El aviso corre después de poner al día las estadísticas de Postgres.


def test_el_aviso_se_calcula_despues_de_actualizar_las_estadisticas(g, publicar, monkeypatch):
    """Sus cuentas leen todas las partidas de la versión nueva: sin las estadísticas al día, esa
    consulta es la lenta (spec #544)."""
    orden = []
    avisar = publicacion._avisar_a_control_de_obra

    def avisar_anotado(version, quien):
        orden.append("aviso")
        avisar(version, quien)

    monkeypatch.setattr(
        publicacion, "_actualizar_las_estadisticas", lambda: orden.append("estadísticas")
    )
    monkeypatch.setattr(publicacion, "_avisar_a_control_de_obra", avisar_anotado)

    publicar(g.obra, version(**DOS_Y_UNO))

    assert orden == ["estadísticas", "aviso"]
    # Control: el aviso anotado es el de verdad, y llegó.
    assert textos(g.control) == [
        "La versión 2 de Vivienda dejó 2 partidas de control pendientes y 1 concepto sin partida."
    ]
