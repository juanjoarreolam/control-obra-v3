"""El envío a varias partidas lee una vez para todas (spec #781, ticket D8): si admiten cargos,
su explosión, lo cargado y el saldo se leen una vez, y la unidad se anota una vez; por campo
quedan la salida y su movimiento. Sigue todo o nada y con su «fuera de explosión».

Caso base: Bosques Arboleda (`obra_con_almacen`), el cemento gris con 100 bulto de existencia. La
explosión de cemento es de 4 bulto en cada Muros y 61.20204 en cada Cimentación. El caso de la
última partida que se lleva lo que queda en bolsa (3 bolsa a Cimentación y 6 a Muros del Edificio
1, con 6 o 7 bulto) lo vigila `test_salidas.py`, con el mismo envío.
"""

from decimal import Decimal as D

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import libro, salidas, unidades
from almacen.models import Movimiento
from almacen.tests.test_salidas import _varilla, directo_al_frente, obra_con_almacen
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import Insumo
from presupuesto.tests.utiles import (
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    modificado_en_opus,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db

RECIBE = "Juan Pérez"
_INSERTS_POR_CAMPO = ('INSERT INTO "almacen_salida"', 'INSERT INTO "almacen_movimiento"')


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def almacenista(g):
    return g.almacenista


def _cemento(g, almacenista, existencia: str = "100"):
    return g.entra("MAT-CEM", existencia)


def _seis(g) -> list:
    return [g.cimentacion(e) for e in (1, 2, 3)] + [g.muros(e) for e in (1, 2, 3)]


def _consultas(g, almacenista, cemento, cantidades: dict) -> list[str]:
    """Las consultas del envío, sin los INSERT de cada salida y de su movimiento. La caché de
    tipos de contenido arranca vacía en cada envío y la obra va dada, como la mandan las pantallas
    (sin ella, solo el primero la lee), para que los dos paguen lo mismo."""
    ContentType.objects.clear_cache()
    with CaptureQueriesContext(connection) as capturadas:
        salidas.registrar_envio(almacenista, cemento, cantidades, recibe=RECIBE, obra=g.obra)
    return [
        q["sql"] for q in capturadas.captured_queries if not q["sql"].startswith(_INSERTS_POR_CAMPO)
    ]


@pytest.mark.parametrize("rebasa", ["ninguno", "el-de-dos", "el-de-seis"])
def test_las_consultas_del_envio_no_crecen_con_sus_campos(g, almacenista, rebasa):
    """1 bulto a Muros de los Edificios 1 y 2, y 1 bulto a las seis partidas: las mismas
    consultas. Con Muros del Edificio 1 en 5 (rebasa su explosión de 4) en uno de los dos, igual."""
    cemento = _cemento(g, almacenista)
    de_dos = {g.muros(1): D("5" if rebasa == "el-de-dos" else "1"), g.muros(2): D("1")}
    de_seis = dict.fromkeys(_seis(g), D("1"))
    if rebasa == "el-de-seis":
        de_seis[g.muros(1)] = D("5")

    con_dos = _consultas(g, almacenista, cemento, de_dos)
    con_seis = _consultas(g, almacenista, cemento, de_seis)

    assert len(con_seis) == len(con_dos)
    # Control: los dos envíos sí se registraron, cada uno con una salida por campo.
    assert salidas.de_la_obra(g.obra).count() == 8


def _envio(g, almacenista, cemento, cantidades: dict, **opciones) -> dict:
    """{partida: salida} del envío de `cantidades` ({partida: "cantidad"})."""
    registradas = salidas.registrar_envio(
        almacenista,
        cemento,
        {p: D(c) for p, c in cantidades.items()},
        recibe=RECIBE,
        **opciones,
    )
    return {s.partida: s for s in registradas}


def test_en_una_unidad_las_consultas_del_envio_tampoco_crecen_con_sus_campos(g, almacenista):
    """En bolsa, cada campo se mide con el tope del resto de convertir, una cuenta que no consulta
    nada: el envío consulta lo mismo con dos partidas que con seis."""
    cemento = _cemento(g, almacenista)
    bolsa = unidades.definir(almacenista, cemento, "bolsa", D("0.6666666667"))

    def consultas(partidas) -> int:
        ContentType.objects.clear_cache()
        with CaptureQueriesContext(connection) as capturadas:
            salidas.registrar_envio(
                almacenista, cemento, dict.fromkeys(partidas, D("1")), recibe=RECIBE, unidad=bolsa
            )
        return len(
            [q for q in capturadas.captured_queries if not q["sql"].startswith(_INSERTS_POR_CAMPO)]
        )

    assert consultas([g.muros(1), g.muros(2)]) == consultas(_seis(g))


# «Fuera de explosión», con lo cargado antes del envío y con lo que de verdad sale


@pytest.mark.parametrize(("a_muros_1", "fuera"), [("4", False), ("4.0001", True)])
def test_rebasar_la_explosion_de_una_partida_del_envio_la_marca_solo_a_ella(
    g, almacenista, a_muros_1, fuera
):
    """Muros del Edificio 1 explota 4 bulto. Control: Muros del Edificio 2 en 1, en el mismo
    envío, sin marca."""
    cemento = _cemento(g, almacenista)

    envio = _envio(g, almacenista, cemento, {g.muros(1): a_muros_1, g.muros(2): "1"})

    assert envio[g.muros(1)].fuera_de_explosion is fuera
    assert envio[g.muros(2)].fuera_de_explosion is False


@pytest.mark.parametrize(("a_muros_2", "fuera"), [("1", False), ("1.0001", True)])
def test_fuera_de_explosion_cuenta_lo_cargado_antes_del_envio(g, almacenista, a_muros_2, fuera):
    """Con 3 bulto ya cargados a Muros del Edificio 2 por una salida anterior, le quedan 1 de sus
    4. Muros del Edificio 1, sin nada cargado, va primero en el envío y no lleva marca."""
    cemento = _cemento(g, almacenista)
    salidas.registrar(almacenista, cemento, g.muros(2), D("3"), recibe=RECIBE)

    envio = _envio(g, almacenista, cemento, {g.muros(1): "1", g.muros(2): a_muros_2})

    assert envio[g.muros(2)].fuera_de_explosion is fuera
    assert envio[g.muros(1)].fuera_de_explosion is False


@pytest.mark.parametrize(
    ("a_cimentacion", "a_muros"),
    [("61.20204", "4.0001"), ("61.20209", "4.0000500001")],
    ids=["justa-y-0.0001-de-mas", "0.00005-y-0.0000500001-de-mas"],
)
def test_cada_partida_del_envio_se_mide_contra_su_explosion(g, almacenista, a_cimentacion, a_muros):
    """Cimentación explota 61.20204 bulto y Muros, 4: solo se marca la que se pasa por más de
    0.00005 bulto."""
    cemento = _cemento(g, almacenista)

    envio = _envio(g, almacenista, cemento, {g.cimentacion(1): a_cimentacion, g.muros(1): a_muros})

    assert envio[g.cimentacion(1)].fuera_de_explosion is False
    assert envio[g.muros(1)].fuera_de_explosion is True


def test_en_el_envio_lo_que_llego_directo_al_frente_en_piezas_tampoco_cuenta_su_resto(
    g, almacenista
):
    """48 PZA de «1 bulto = 24 PZA» (2.0000000016 bulto) directo al frente de Muros de los Edificios
    1 y 2, que explotan 4 bulto: el envío completa los del 1 con 2 y, control, rebasa los del 2 con
    2.0001."""
    cemento = _cemento(g, almacenista)
    pza = unidades.definir(almacenista, cemento, "PZA", D("0.0416666667"))
    for edificio in (1, 2):
        directo_al_frente(g, cemento, g.muros(edificio), "48", pza)

    envio = _envio(g, almacenista, cemento, {g.muros(1): "2", g.muros(2): "2.0001"})

    assert envio[g.muros(1)].fuera_de_explosion is False
    assert envio[g.muros(2)].fuera_de_explosion is True


# Todo o nada


def test_si_una_partida_ya_no_admite_cargos_no_se_registra_ninguna(g, almacenista):
    cemento = _cemento(g, almacenista)
    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        _envio(g, almacenista, cemento, {g.muros(1): "1", muros_del_3: "1", g.muros(2): "1"})

    assert str(rechazo.value) == (
        f"«{muros_del_3}» ya no está en el presupuesto vigente: no admite cargos nuevos."
    )
    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(cemento) == D("100")
    # Control: sin ella, el envío pasa.
    assert set(_envio(g, almacenista, cemento, {g.muros(1): "1", g.muros(2): "1"})) == {
        g.muros(1),
        g.muros(2),
    }


def test_si_entre_todas_rebasan_la_existencia_no_se_registra_ninguna(g, almacenista):
    cemento = _cemento(g, almacenista)

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        _envio(g, almacenista, cemento, {g.muros(1): "60", g.muros(2): "41"})

    assert str(rechazo.value) == (
        "Entre todas las partidas salen 101 bulto y hay 100 bulto en el almacén: no se "
        "registró ninguna."
    )
    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(cemento) == D("100")


def test_si_entre_todas_cubren_la_existencia_se_registran_y_el_almacen_queda_en_cero(
    g, almacenista
):
    cemento = _cemento(g, almacenista)

    envio = _envio(g, almacenista, cemento, {g.muros(1): "60", g.muros(2): "40"})

    assert {p: s.cantidad_en_opus for p, s in envio.items()} == {
        g.muros(1): D("60"),
        g.muros(2): D("40"),
    }
    ultimo = Movimiento.objects.filter(insumo=cemento).latest("pk")
    assert ultimo.saldo == D("0")


def test_la_ultima_partida_se_lleva_lo_que_queda_si_difiere_en_menos_del_tope(g, almacenista):
    """Con 20 bulto, 29 bolsa a Cimentación y 1 a Muros del Edificio 1: 30 bolsa son
    20.000000001 bulto. La última se lleva los 0.6666666657 que quedan: su resto, 1E-9 bulto, es
    menor que el tope del resto de convertir, como el de las 30 bolsa juntas."""
    cemento = _cemento(g, almacenista, "20")
    bolsa = unidades.definir(almacenista, cemento, "bolsa", D("0.6666666667"))

    envio = _envio(g, almacenista, cemento, {g.cimentacion(1): "29", g.muros(1): "1"}, unidad=bolsa)

    assert envio[g.cimentacion(1)].cantidad_en_opus == D("19.3333333343")
    assert envio[g.muros(1)].cantidad_en_opus == D("0.6666666657")
    assert Movimiento.objects.filter(insumo=cemento).latest("pk").saldo == D("0")


# El tope del resto de convertir (#848): la suma y cada partida, también la última, con la misma
# regla. «Varilla» en TON con «1 mg = 0.000000001 TON», el factor mal tecleado.


def test_con_un_factor_minimo_un_envio_que_rebasa_no_registra_ninguna(g, almacenista):
    """Con 5 TON, dos partidas de 4,500,000,000 mg son 9 TON: se rechaza todo el envío y la
    existencia sigue en 5 TON. Control: dos de 2,500,000,000 mg se registran y la dejan en 0."""
    varilla, mg = _varilla(g, "5")

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        _envio(
            g, almacenista, varilla, {g.muros(1): "4500000000", g.muros(2): "4500000000"}, unidad=mg
        )
    assert str(rechazo.value) == (
        "Entre todas las partidas salen 9 TON y hay 5 TON en el almacén: no se registró ninguna."
    )
    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(varilla) == D("5")
    envio = _envio(
        g, almacenista, varilla, {g.muros(1): "2500000000", g.muros(2): "2500000000"}, unidad=mg
    )

    assert [s.cantidad_en_opus for s in envio.values()] == [D("2.5"), D("2.5")]
    assert Movimiento.objects.filter(insumo=varilla).latest("pk").saldo == D("0")


def test_con_un_factor_minimo_el_rechazo_del_envio_no_dice_que_sale_la_existencia(g, almacenista):
    """Con 5 TON, dos partidas de 2,500,000,000.00005 mg son 5,000,000,000.0001 mg: 1E-13 TON de
    más, que HALF_UP a diez decimales dan los 5 TON justos (y cada partida, 2.5), pero difieren de
    la existencia en 0.0001 mg y rebasan. El rechazo dice lo que salen hacia arriba a diez
    decimales, no «salen 5 TON y hay 5 TON». Control: dos de 2,500,000,000.00002 mg, que difieren
    en 0.00004 mg, se llevan los 5 TON."""
    varilla, mg = _varilla(g, "5")
    de_mas = {g.muros(1): "2500000000.00005", g.muros(2): "2500000000.00005"}

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        _envio(g, almacenista, varilla, de_mas, unidad=mg)
    assert str(rechazo.value) == (
        "Entre todas las partidas salen 5.0000000001 TON y hay 5 TON en el almacén: no se "
        "registró ninguna."
    )
    assert not salidas.de_la_obra(g.obra).exists()
    justas = {g.muros(1): "2500000000.00002", g.muros(2): "2500000000.00002"}
    envio = _envio(g, almacenista, varilla, justas, unidad=mg)

    assert [s.cantidad_en_opus for s in envio.values()] == [D("2.5"), D("2.5")]
    assert Movimiento.objects.filter(insumo=varilla).latest("pk").saldo == D("0")


def test_sin_existencia_un_envio_de_menos_del_tope_se_rechaza_entre_todas(g, almacenista):
    """Cemento con 15 bulto y «1 kilo = 0.02 bulto»: 0.00002 kilo a dos partidas son 0.0000008
    bulto y se registran. Ya sin existencia, el mismo envío no llega a 0.00005 kilo, pero no hay
    existencia que cubrir: lo rechaza la suma de todas, con su mensaje, y no se registra ninguna."""
    cemento = _cemento(g, almacenista, "15")
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.02"))
    a_dos = {g.muros(1): "0.00002", g.muros(2): "0.00002"}
    con_existencia = _envio(g, almacenista, cemento, a_dos, unidad=kilo)
    salidas.registrar(almacenista, cemento, g.muros(3), D("14.9999992"), recibe=RECIBE)
    assert libro.existencia(cemento) == 0

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        _envio(g, almacenista, cemento, a_dos, unidad=kilo)

    assert str(rechazo.value) == (
        "Entre todas las partidas salen 0.0000008 bulto y hay 0 bulto en el almacén: no se "
        "registró ninguna."
    )
    assert [s.cantidad_en_opus for s in con_existencia.values()] == [D("0.0000004")] * 2
    assert salidas.de_la_obra(g.obra).count() == 3


@pytest.fixture
def treinta():
    """La losa plana en 30 edificios (30 conceptos en sus lotes), su almacenista y el piso
    cerámico en M2 con «1 PZA = 0.1666666667 M2» y 0.0004833333 M2 de existencia."""
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=30)
    control, almacenista = crear_usuario("control"), crear_usuario("almacenista")
    asignar(control, "control-de-obra", obra)
    asignar(almacenista, "almacenista", obra)
    renglones = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(n, LOSA_PLANA))
        for n in range(1, 31)
    ]
    conceptos = partidas.elegir(control, presupuesto, renglones).creadas
    piso = Insumo.objects.create(
        obra=obra,
        clave="MAT-PIS",
        descripcion="Piso cerámico",
        unidad="M2",
        tipo=1,
        naturaleza="Material",
        costo=D("300"),
    )
    libro.registrar_entrada(
        piso, Cantidad(D("0.0004833333")), costo_unitario=D("300"), origen=obra, quien=almacenista
    )
    pza = unidades.definir(almacenista, piso, "PZA", D("0.1666666667"))
    return almacenista, conceptos, piso, pza


@pytest.mark.parametrize(
    ("cuantas", "la_ultima", "queda"),
    [(29, "0.0000166657", "0"), (6, "0.0000166667", "0.0003833331")],
    ids=["29-partidas", "6-partidas"],
)
def test_un_envio_a_muchas_partidas_cuya_suma_cabe_pasa_completo(
    treinta, cuantas, la_ultima, queda
):
    """29 partidas de 0.0001 PZA son 0.0029 PZA, 0.0004833333 M2: caben. Cada una saca
    0.0000166667 M2; tras 28 quedan 0.0000166657, y la última, que difiere de ellos en 6E-9 PZA,
    se los lleva. Con 6 partidas también pasa y quedan 0.0003833331 M2."""
    almacenista, conceptos, piso, pza = treinta

    envio = salidas.registrar_envio(
        almacenista,
        piso,
        dict.fromkeys(conceptos[:cuantas], D("0.0001")),
        recibe=RECIBE,
        unidad=pza,
    )

    assert len(envio) == cuantas
    assert envio[-1].cantidad_en_opus == D(la_ultima)
    assert Movimiento.objects.filter(insumo=piso).latest("pk").saldo == D(queda)


def test_un_envio_a_muchas_partidas_cuya_suma_rebasa_no_registra_ninguna(treinta):
    """30 partidas de 0.0001 PZA son 0.003 PZA, 0.0005 M2: difieren de la existencia en 0.0001 PZA
    y rebasan. No se registra ninguna."""
    almacenista, conceptos, piso, pza = treinta

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        salidas.registrar_envio(
            almacenista, piso, dict.fromkeys(conceptos, D("0.0001")), recibe=RECIBE, unidad=pza
        )

    assert str(rechazo.value) == (
        "Entre todas las partidas salen 0.000500001 M2 y hay 0.0004833333 M2 en el almacén: no se "
        "registró ninguna."
    )
    assert not salidas.de_la_obra(piso.obra).exists()
    assert libro.existencia(piso) == D("0.0004833333")
