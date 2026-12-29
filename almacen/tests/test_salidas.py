"""Salidas del almacén a la obra y devoluciones al almacén.

En el sintético con lotes (nivel 2) cada «Entrega de Edificio n» tiene «Muros» y «Cimentación»
como partidas de control. La explosión de Muros en cada lote, en unidad de Opus: MAT-CEM Cemento
gris 4 bulto, MAT-ARE Arena 0.8 m3, EQ-REV Revolvedora 2 hora.
"""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest

from almacen import libro, salidas, unidades
from almacen.tests.test_libro import _insumo, _ultimo
from almacen.unidades import Cantidad
from cuentas.models import Contratista
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    archivo_sintetico,
    concepto_de_la_cimentacion,
    modificado_en_opus,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.muro_partido import muro_partido

pytestmark = pytest.mark.django_db

EDIFICIOS = ("Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3")


@dataclass
class Almacen:
    """Una obra con partidas de control y un almacenista, para dar salidas."""

    obra: object
    presupuesto: object
    almacenista: object

    def muros(self, edificio: int) -> PartidaDeControl:
        return self._partida("Muros", edificio)

    def cimentacion(self, edificio: int) -> PartidaDeControl:
        return self._partida("Cimentación", edificio)

    def insumo(self, clave: str) -> Insumo:
        return Insumo.objects.get(obra=self.obra, clave=clave)

    def entra(self, clave: str, cantidad: str, costo: str = "200") -> Insumo:
        return entra(self.insumo(clave), cantidad, self.almacenista, costo)

    def _partida(self, nombre: str, edificio: int) -> PartidaDeControl:
        return next(
            p
            for p in vigente.partidas(self.presupuesto)
            if p.renglon.descripcion == nombre and p.lote.nombre == EDIFICIOS[edificio - 1]
        )


def entra(insumo: Insumo, cantidad: str, quien, costo: str = "200") -> Insumo:
    """Entra `cantidad` (unidad de Opus) del insumo, como si llegara de un pedido de su obra."""
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D(costo), origen=insumo.obra, quien=quien
    )
    return insumo


def obra_con_almacen(nombre: str = "Bosques Arboleda", contenido: bytes | None = None) -> Almacen:
    obra = crear_obra(nombre)
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=2).presupuesto
    control = crear_usuario(f"control-{obra.pk}")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    almacenista = crear_usuario(f"almacenista-{obra.pk}")
    asignar(almacenista, "almacenista", obra)
    return Almacen(obra, presupuesto, almacenista)


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cuadrilla():
    return crear_usuario("cabo")


def test_la_salida_baja_la_existencia_y_se_carga_a_la_partida_y_su_lote(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")

    salida = salidas.registrar(g.almacenista, cemento, g.muros(2), D("3"), recibe=cuadrilla)

    assert libro.existencia(cemento) == D("7")
    assert (salida.partida, salida.lote, salida.recibe) == (g.muros(2), g.muros(2).lote, cuadrilla)
    assert libro.cargado([g.muros(2)]) == {(g.muros(2).pk, cemento.pk): D("3")}


def test_una_salida_mayor_que_la_existencia_se_rechaza(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "2")

    with pytest.raises(libro.MovimientoRechazado, match="existencia"):
        salidas.registrar(g.almacenista, cemento, g.muros(1), D("2.5"), recibe=cuadrilla)

    assert libro.existencia(cemento) == D("2")
    assert not salidas.de_la_obra(g.obra).exists()


def test_recibe_un_usuario_un_contratista_o_alguien_por_su_nombre(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    yesos = Contratista.objects.create(nombre="Yesos del Norte")

    a_contratista = salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe=yesos)
    a_nombre = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("1"), recibe="  Don Chuy, cabo  "
    )

    assert (a_contratista.recibe, a_nombre.recibe) == (yesos, "Don Chuy, cabo")
    with pytest.raises(salidas.SalidaRechazada, match="quién recibe"):
        salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe="  ")
    assert libro.existencia(cemento) == D("8")


def test_se_captura_en_una_unidad_de_compra_y_baja_en_unidad_de_opus(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("150"), unidad=kilo, recibe=cuadrilla
    )

    assert (salida.cantidad, salida.unidad, salida.factor) == (D("150"), "kilo", D("0.02"))
    assert libro.existencia(cemento) == D("7")  # 150 kilos × 0.02 = 3 bultos
    with pytest.raises(libro.MovimientoRechazado, match="existencia"):
        salidas.registrar(
            g.almacenista, cemento, g.muros(1), D("351"), unidad=kilo, recibe=cuadrilla
        )


def test_lo_que_rebasa_la_explosion_de_la_partida_se_permite_y_se_marca(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "20")
    clavos = _insumo(g.obra, "MAT-CLA", "kg")
    libro.registrar_entrada(
        clavos, Cantidad(D("5")), costo_unitario=D("40"), origen=g.obra, quien=g.almacenista
    )

    dentro = salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=cuadrilla)
    justo = salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe=cuadrilla)
    rebasa = salidas.registrar(g.almacenista, cemento, g.muros(1), D("0.5"), recibe=cuadrilla)
    otro_lote = salidas.registrar(g.almacenista, cemento, g.muros(2), D("4"), recibe=cuadrilla)
    no_esta = salidas.registrar(g.almacenista, clavos, g.muros(1), D("1"), recibe=cuadrilla)

    # Muros lleva 4 bultos de cemento por lote; los clavos no están en su explosión.
    assert [s.fuera_de_explosion for s in (dentro, justo, rebasa, otro_lote, no_esta)] == [
        False,
        False,
        True,
        False,
        True,
    ]


def test_fuera_de_explosion_no_cuenta_lo_de_una_partida_anidada(g, cuadrilla):
    # Una versión mete «Muros» del Edificio 1 dentro de su «Cimentación», las dos partidas: el
    # cemento de Muros (4) cuenta en Muros y no en Cimentación (61.20204, como en el saldo).
    cemento = g.entra("MAT-CEM", "100")
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())

    justo = salidas.registrar(
        g.almacenista, cemento, g.cimentacion(1), D("61.20204"), recibe=cuadrilla
    )
    rebasa = salidas.registrar(
        g.almacenista, cemento, g.cimentacion(1), D("0.0001"), recibe=cuadrilla
    )
    muros = salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), recibe=cuadrilla)

    assert [s.fuera_de_explosion for s in (justo, rebasa, muros)] == [False, True, False]


def test_no_sale_a_una_partida_de_otra_obra_ni_una_cantidad_que_no_sea_positiva(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    alameda = obra_con_almacen("Alameda")

    with pytest.raises(salidas.SalidaRechazada, match="otra obra"):
        salidas.registrar(g.almacenista, cemento, alameda.muros(1), D("1"), recibe=cuadrilla)
    with pytest.raises(salidas.SalidaRechazada, match="mayor que cero"):
        salidas.registrar(g.almacenista, cemento, g.muros(1), D("0"), recibe=cuadrilla)
    assert libro.existencia(cemento) == D("10")


def test_no_sale_a_una_partida_que_ya_no_esta_en_el_presupuesto_vigente(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    muros_3 = g.muros(3)
    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»

    with pytest.raises(salidas.SalidaRechazada, match="vigente"):
        salidas.registrar(g.almacenista, cemento, muros_3, D("1"), recibe=cuadrilla)


def test_la_devolucion_regresa_a_la_existencia_y_resta_de_la_partida_y_el_lote_de_su_salida(
    g, cuadrilla
):
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    a_muros_2 = salidas.registrar(
        g.almacenista, cemento, g.muros(2), D("200"), unidad=kilo, recibe=cuadrilla
    )
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("1"), recibe=cuadrilla)

    devolucion = salidas.devolver(g.almacenista, a_muros_2, D("50"), nota="Sobró")

    assert devolucion.cantidad_en_opus == D("1")  # 50 kilos
    assert libro.existencia(cemento) == D("6")  # 10 - 4 - 1 + 1
    assert libro.cargado([g.muros(1), g.muros(2)]) == {
        (g.muros(1).pk, cemento.pk): D("1"),
        (g.muros(2).pk, cemento.pk): D("3"),
    }


def test_devolver_toda_una_salida_en_partes_deja_en_cero_lo_cargado(g, cuadrilla):
    """1 saco de 0.3333333333 bulto en dos mitades: cada una por su lado sería 0.1666666667 y
    juntas devolverían 1E-10 de más; por acumulados, la segunda vale 0.1666666666."""
    cemento = g.entra("MAT-CEM", "10")
    saco = unidades.definir(g.almacenista, cemento, "saco", D("0.3333333333"))
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("1"), unidad=saco, recibe=cuadrilla
    )

    devueltas = [salidas.devolver(g.almacenista, salida, D("0.5")) for _ in range(2)]

    assert [d.cantidad_en_opus for d in devueltas] == [D("0.1666666667"), D("0.1666666666")]
    assert [m.cantidad for d in devueltas for m in libro.del_origen(d)] == [
        D("0.1666666667"),
        D("0.1666666666"),
    ]
    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, cemento.pk): D("0")}
    assert libro.existencia(cemento) == D("10")


def test_la_devolucion_regresa_al_costo_de_su_salida(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "4", costo="200")
    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), recibe=cuadrilla)
    g.entra("MAT-CEM", "1", costo="260")

    salidas.devolver(g.almacenista, salida, D("1"))

    # Regresa 1 a 200 y había 1 a 260.
    assert libro.costo_promedio(cemento) == D("230")


def test_no_se_devuelve_mas_de_lo_que_salio(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe=cuadrilla)
    salidas.devolver(g.almacenista, salida, D("2"))

    with pytest.raises(salidas.SalidaRechazada, match="Quedan 1 bulto"):
        salidas.devolver(g.almacenista, salida, D("1.5"))
    with pytest.raises(salidas.SalidaRechazada, match="mayor que cero"):
        salidas.devolver(g.almacenista, salida, D("0"))
    assert libro.existencia(cemento) == D("9")


def test_la_entrega_directa_entra_y_sale_sin_mover_existencia_ni_costo_promedio(g):
    cemento = g.entra("MAT-CEM", "2", costo="200")
    remision = crear_usuario("hace-de-recepcion")

    entrada, salida = libro.registrar_entrega_directa(
        cemento,
        Cantidad(D("5")),
        costo_unitario=D("230"),
        partida=g.muros(3),
        lote=g.muros(3).lote,
        origen=remision,
        quien=g.almacenista,
    )

    assert libro.existencia(cemento) == D("2")
    assert libro.costo_promedio(cemento) == D("200")
    assert (entrada.costo_unitario, salida.costo_unitario) == (D("230"), D("230"))
    assert libro.cargado([g.muros(3)]) == {(g.muros(3).pk, cemento.pk): D("5")}
    assert list(libro.del_origen(remision)) == [entrada, salida]


def test_una_partida_con_salidas_ya_no_se_quita(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    salidas.registrar(g.almacenista, cemento, g.muros(2), D("1"), recibe=cuadrilla)
    control = crear_usuario("control-de-obra")
    asignar(control, "control-de-obra", g.obra)

    with pytest.raises(partidas.QuitarRechazado, match="almacén"):
        partidas.quitar(control, g.muros(2))
    assert partidas.usos(g.presupuesto)[g.muros(2)] == ["almacén"]
    assert lotificacion.usos(g.presupuesto)[g.muros(2).lote] == ["almacén"]


def test_lo_que_salio_conserva_su_lote_y_lo_nuevo_va_al_lote_vigente_de_la_partida(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10")
    muros = g.muros(1)
    antes = salidas.registrar(g.almacenista, cemento, muros, D("1"), recibe=cuadrilla)

    # «Muros» del Edificio 1 pasa al Edificio 2 en una versión nueva.
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())
    muros = PartidaDeControl.objects.get(pk=muros.pk)
    despues = salidas.registrar(g.almacenista, cemento, muros, D("1"), recibe=cuadrilla)

    antes.refresh_from_db()
    assert (antes.lote.nombre, despues.lote.nombre) == EDIFICIOS[:2]
    assert libro.cargado([muros]) == {(muros.pk, cemento.pk): D("2")}


def test_la_salida_y_su_devolucion_dejan_movimientos_con_el_lote_de_la_salida(g, cuadrilla):
    cemento = g.entra("MAT-CEM", "10", costo="200")
    muros, edificio_1 = g.muros(1), g.muros(1).lote
    salida = salidas.registrar(g.almacenista, cemento, muros, D("4"), recibe=cuadrilla)
    # «Muros» del Edificio 1 pasa al Edificio 2: la devolución va al lote de la salida.
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())
    salida.refresh_from_db()

    devolucion = salidas.devolver(g.almacenista, salida, D("1"))

    (de_la_salida,) = libro.del_origen(salida)
    (de_la_devolucion,) = libro.del_origen(devolucion)
    assert (de_la_salida.partida, de_la_salida.lote) == (muros, edificio_1)
    assert (de_la_devolucion.partida, de_la_devolucion.lote) == (muros, edificio_1)
    # 4 × 200 menos 1 × 200, en el lote de la salida (que ya no es el de hoy de la partida).
    assert libro.consumo(g.obra) == {(muros.pk, edificio_1.pk): D("600")}


def test_la_malla_que_sale_con_cargo_al_fierro_de_un_muro_queda_en_el_fierro_de_ese_lote(
    cuadrilla,
):
    # «MURO N1» partido (ADR 0018): el fierro trae 100 piezas de malla por edificio y el colado,
    # 100 m3 de concreto. La explosión de cada uno es solo la suya.
    obra = crear_obra("Muros partidos")
    control = crear_usuario("control-muros")
    asignar(control, "control-de-obra", obra)
    almacenista = crear_usuario("almacenista-muros")
    asignar(almacenista, "almacenista", obra)
    muro = muro_partido(obra, control)
    molde, fierro, colado = muro.los_tres
    fierro_1, fierro_2 = muro.en(fierro, 1), muro.en(fierro, 2)
    molde_1, colado_1, colado_2 = muro.en(molde, 1), muro.en(colado, 1), muro.en(colado, 2)
    malla = Insumo.objects.get(obra=obra, clave="MAT-MALLA")
    concreto = Insumo.objects.get(obra=obra, clave="MAT-CONC")
    libro.registrar_entrada(
        malla, Cantidad(D("300")), costo_unitario=D("1300"), origen=obra, quien=almacenista
    )

    def sale(partida, cantidad):
        return salidas.registrar(almacenista, malla, partida, D(cantidad), recibe=cuadrilla)

    al_fierro_1 = sale(fierro_1, "60")
    rebasa_el_fierro_1 = sale(fierro_1, "41")  # 101 de las 100 piezas de su explosión
    al_fierro_2 = sale(fierro_2, "30")
    al_colado_2 = sale(colado_2, "1")  # la explosión del colado no trae malla

    assert (al_fierro_1.partida.nombre, al_fierro_1.lote.nombre) == (
        "MURO N1 › Malla electrosoldada en muro",
        "Entrega de Edificio 1",
    )
    assert [
        s.fuera_de_explosion for s in (al_fierro_1, rebasa_el_fierro_1, al_fierro_2, al_colado_2)
    ] == [False, True, False, True]
    assert [salidas.explotado(p, malla) for p in (molde_1, fierro_1, colado_1)] == [
        None,
        D("100"),
        None,
    ]
    assert salidas.explotado(colado_1, concreto) == D("100")  # control: el colado trae lo suyo
    assert libro.consumo(obra) == {
        (fierro_1.pk, fierro_1.lote_id): D("131300"),  # 101 × 1 300
        (fierro_2.pk, fierro_2.lote_id): D("39000"),
        (colado_2.pk, colado_2.lote_id): D("1300"),
    }
    assert libro.cargado([molde_1, colado_1]) == {}


def test_fuera_de_explosion_se_mide_contra_la_explosion_sumada_de_una_partida_de_varios_conceptos(
    cuadrilla,
):
    # «Contraligas» junta las cuatro de la «CIMENTACION EDIFICIO» (ADR 0020). Su concreto viene
    # de las cuatro, con cantidades distintas: 35.3518 m3 en el Edificio 1, de los que la CT-0
    # 25x40 sola trae 31.4266, y 34.7854 en el Edificio 2, que no trae la CT-2. La losa plana,
    # que va entre la primera y las otras tres, trae 61.00575 m3 más y no es de la partida.
    obra = crear_obra("Contraligas")
    control = crear_usuario("control-contraligas")
    asignar(control, "control-de-obra", obra)
    almacenista = crear_usuario("almacenista-contraligas")
    asignar(almacenista, "almacenista", obra)
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra, edificios=2, sin_conceptos=[concepto_de_la_cimentacion(2, CT2_25X35)]
    )
    contraligas = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in CONTRALIGAS
    ]
    edificio_1, edificio_2 = partidas.juntar(
        control, presupuesto, contraligas, "Contraligas"
    ).creadas
    concreto = Insumo.objects.get(obra=obra, clave="MAT-CONCRETO")
    libro.registrar_entrada(
        concreto, Cantidad(D("100")), costo_unitario=D("2400"), origen=obra, quien=almacenista
    )

    def sale(partida, cantidad):
        return salidas.registrar(almacenista, concreto, partida, D(cantidad), recibe=cuadrilla)

    justo_1 = sale(edificio_1, "35.3518")
    rebasa_1 = sale(edificio_1, "0.0001")
    justo_2 = sale(edificio_2, "34.7854")
    rebasa_2 = sale(edificio_2, "0.0001")

    assert [s.fuera_de_explosion for s in (justo_1, rebasa_1, justo_2, rebasa_2)] == [
        False,
        True,
        False,
        True,
    ]
    assert [salidas.explotado(p, concreto) for p in (edificio_1, edificio_2)] == [
        D("35.3518"),
        D("34.7854"),
    ]
    assert libro.cargado([edificio_1, edificio_2]) == {
        (edificio_1.pk, concreto.pk): D("35.3519"),
        (edificio_2.pk, concreto.pk): D("34.7855"),
    }


# ───── La salida en otra unidad que cubre la existencia salvo el resto (#781, D5) ─────
# El piso cerámico en M2 con «1 PZA = 0.1666666667 M2» (6 piezas por M2) y 10 M2 entrados en M2:
# 60 PZA son 10.000000002 M2. El cemento gris (bulto) con «caja» (1 caja = 7 bulto) y «bolsa»
# (1 bolsa = 0.6666666667 bulto). Muros del Edificio 1 lleva 4 bulto de cemento en su explosión.


def _piso(g: Almacen, existencia: str = "10") -> tuple[Insumo, object]:
    """El piso cerámico con su unidad PZA y `existencia` M2, entrados en M2."""
    Insumo.objects.create(
        obra=g.obra,
        clave="MAT-PIS",
        descripcion="Piso cerámico",
        unidad="M2",
        tipo=1,
        naturaleza="Material",
        costo=D("300"),
    )
    piso = g.entra("MAT-PIS", existencia, costo="300")
    return piso, unidades.definir(g.almacenista, piso, "PZA", D("0.1666666667"))


def _cemento_en(g: Almacen, nombre: str, factor: str, existencia: str = "15"):
    """El cemento con `existencia` bulto y la unidad `nombre` de `factor` bulto."""
    cemento = g.entra("MAT-CEM", existencia)
    return cemento, unidades.definir(g.almacenista, cemento, nombre, D(factor))


def _varilla(g: Almacen, toneladas: str) -> tuple[Insumo, object]:
    """La varilla en TON con `toneladas` de existencia y «1 mg = 0.000000001 TON», el factor mal
    tecleado (#848)."""
    Insumo.objects.create(
        obra=g.obra,
        clave="MAT-VAR",
        descripcion="Varilla",
        unidad="TON",
        tipo=1,
        naturaleza="Material",
        costo=D("20000"),
    )
    varilla = g.entra("MAT-VAR", toneladas)
    return varilla, unidades.definir(g.almacenista, varilla, "mg", D("0.000000001"))


def _saldo(insumo) -> D:
    """Cómo dejó al insumo su último movimiento: «deja el almacén en cero» es 0 exacto aquí."""
    return _ultimo(insumo).saldo


def test_60_piezas_se_llevan_los_10_m2_y_dejan_el_almacen_en_cero(g, cuadrilla):
    piso, pza = _piso(g)

    salida = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("60"), unidad=pza, recibe=cuadrilla
    )

    assert (salida.cantidad, salida.unidad, salida.cantidad_en_opus) == (D("60"), "PZA", D("10"))
    assert [m.cantidad for m in libro.del_origen(salida)] == [D("10")]
    assert _saldo(piso) == D("0")


def test_con_la_existencia_en_cero_la_salida_en_otra_unidad_dice_el_rechazo_del_libro(g, cuadrilla):
    """0.000000001 PZA son 2E-10 M2: frente a una existencia de 0 son un residuo de convertir, pero
    no hay nada que llevarse. La salida responde lo que el libro («hay 0 M2»), no que la cantidad
    deba ser mayor que cero (revisión de #781, P8). Control: con 10 M2, salen los 2E-10 M2."""
    piso, pza = _piso(g)
    control = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("0.000000001"), unidad=pza, recibe=cuadrilla
    )
    assert control.cantidad_en_opus == D("0.0000000002")
    libro.registrar_salida(
        piso, Cantidad(libro.existencia(piso)), origen=g.obra, quien=g.almacenista
    )

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        salidas.registrar(
            g.almacenista, piso, g.muros(1), D("0.000000001"), unidad=pza, recibe=cuadrilla
        )

    assert str(rechazo.value) == "Piso cerámico: Sale más de la existencia: hay 0 M2."
    assert list(salidas.de_la_obra(g.obra)) == [control]


def test_la_segunda_de_dos_salidas_de_30_piezas_se_lleva_lo_que_queda(g, cuadrilla):
    piso, pza = _piso(g)

    dos = [
        salidas.registrar(g.almacenista, piso, g.muros(1), D("30"), unidad=pza, recibe=cuadrilla)
        for _ in range(2)
    ]

    assert [s.cantidad_en_opus for s in dos] == [D("5.000000001"), D("4.999999999")]
    assert _saldo(piso) == D("0")


def test_la_ultima_de_60_salidas_de_una_pieza_se_lleva_lo_que_queda(g, cuadrilla):
    """Tras 59 quedan 0.1666666647 M2: la última, de 0.1666666667, rebasa por 2E-9 M2 (1.2E-8
    PZA), menos que el tope del resto de convertir, y se lleva lo que queda."""
    piso, pza = _piso(g)

    sesenta = [
        salidas.registrar(g.almacenista, piso, g.muros(1), D("1"), unidad=pza, recibe=cuadrilla)
        for _ in range(60)
    ]

    assert {s.cantidad_en_opus for s in sesenta[:59]} == {D("0.1666666667")}
    assert sesenta[-1].cantidad_en_opus == D("0.1666666647")
    assert _saldo(piso) == D("0")


def test_el_max_en_caja_que_le_queda_corto_por_el_resto_se_lleva_los_15_bulto(g, cuadrilla):
    """«Máx» escribe 2.1428571428 caja: 14.9999999996 bulto, a 4E-10 de la existencia."""
    cemento, caja = _cemento_en(g, "caja", "7")

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("2.1428571428"), unidad=caja, recibe=cuadrilla
    )

    assert salida.cantidad_en_opus == D("15")
    assert _saldo(cemento) == D("0")


def test_dos_medias_bolsas_vacian_la_bolsa_que_entro(g, cuadrilla):
    cemento = g.insumo("MAT-CEM")
    bolsa = unidades.definir(g.almacenista, cemento, "bolsa", D("0.6666666667"))
    libro.registrar_entrada(
        cemento,
        Cantidad(D("1"), unidades.Unidad.de(bolsa)),
        costo_unitario=D("200"),
        origen=g.obra,
        quien=g.almacenista,
    )

    mitades = [
        salidas.registrar(
            g.almacenista, cemento, g.muros(1), D("0.5"), unidad=bolsa, recibe=cuadrilla
        )
        for _ in range(2)
    ]

    assert [s.cantidad_en_opus for s in mitades] == [D("0.3333333334"), D("0.3333333333")]
    assert _saldo(cemento) == D("0")


@pytest.mark.parametrize(
    ("existencia", "bolsas", "guarda", "fuera"),
    [
        ("4", "6", "4", False),
        ("4.00003", "6.00009", "4.00003", False),
        ("5", "6.0003", "4.0002000002", True),
    ],
    ids=["se-lleva-la-existencia", "lo-escrito-rebasa-y-lo-que-sale-no", "control-rebasa"],
)
def test_fuera_de_explosion_se_decide_con_lo_que_de_verdad_sale(
    g, cuadrilla, existencia, bolsas, guarda, fuera
):
    """6 bolsa son 4.0000000002 bulto; con 4 de existencia salen los 4 de la explosión de
    Muros. Con 4.00003, 6.00009 bolsa (4.0000600002) pasarían el tope del resto, pero salen los
    4.00003. Control: con 5, 6.0003 bolsa (4.0002000002) sí la rebasan."""
    cemento, bolsa = _cemento_en(g, "bolsa", "0.6666666667", existencia)

    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D(bolsas), unidad=bolsa, recibe=cuadrilla
    )

    assert (salida.cantidad_en_opus, salida.fuera_de_explosion) == (D(guarda), fuera)


def _con_piso_en_la_explosion() -> bytes:
    """El sintético con piso cerámico en M2, a 80, en lugar del cemento: Muros lleva 10 M2 (12.5 ×
    0.02 × 40), y los importes no cambian."""
    en_piso = {101: {601: "12.5", 702: "1.25"}}
    componentes = [
        c | {"Cantidad": D(en_piso[c["RecursoId"]][c["MatrizDeRecursosId"]])}
        if c["RecursoId"] in en_piso
        else c
        for c in opus_sintetico.componentes()
    ]
    recursos = recursos_con(
        "MAT-CEM",
        Clave="MAT-PIS",
        Descripcion="Piso cerámico",
        UnidadMedida="M2",
        CostoUnitario=D("80"),
    )
    return archivo_sintetico(recursos=recursos, componentes=componentes)


def _piso_de_la_explosion(existencia: str, factor: str = "0.1666666667"):
    """La obra con 10 M2 de piso en la explosión de Muros de cada edificio y `existencia` M2 en el
    almacén, el piso y su PZA de `factor` M2 (6 piezas por M2)."""
    g = obra_con_almacen(contenido=_con_piso_en_la_explosion())
    piso = g.entra("MAT-PIS", existencia)
    assert salidas.explotado(g.muros(1), piso) == D("10")
    return g, piso, unidades.definir(g.almacenista, piso, "PZA", D(factor))


@pytest.mark.parametrize(
    ("envios", "fuera"),
    [
        (["60"], [False]),
        (["61"], [True]),
        (["30", "30"], [False] * 2),
        (["30", "31"], [False, True]),
    ],
)
def test_sacar_justo_lo_de_la_explosion_en_piezas_no_queda_fuera_de_explosion(
    cuadrilla, envios, fuera
):
    """La explosión trae 10 M2 y hay 20: 60 PZA de «1 M2 = 6 PZA» son 10.000000002 M2, y lo que
    pasa es solo el resto de convertir, de una vez o en partes. Control: 61 PZA sí la rebasan."""
    g, piso, pza = _piso_de_la_explosion("20")

    hechas = [
        salidas.registrar(g.almacenista, piso, g.muros(1), D(c), unidad=pza, recibe=cuadrilla)
        for c in envios
    ]

    assert [s.fuera_de_explosion for s in hechas] == fuera


@pytest.mark.parametrize(
    ("factor", "en_piezas", "en_m2", "fuera"),
    [
        ("0.1666666667", "30", "5", False),
        ("0.1666666667", "54", "1", False),
        ("0.0416666667", "120", "5", False),
        ("0.1666666667", "30", "5.0001", True),
    ],
    ids=["30-y-5", "54-y-1", "de-24-por-m2", "control-rebasa"],
)
def test_sacar_justo_lo_de_la_explosion_en_piezas_y_en_m2_no_queda_fuera_de_explosion(
    cuadrilla, factor, en_piezas, en_m2, fuera
):
    """30 PZA (5.000000001 M2) y 5 M2 pasan de los 10 M2 solo por el resto de convertir las piezas,
    vayan primero (Edificio 1) o al último (Edificio 2). Control: con 5.0001 M2 sí los rebasan."""
    g, piso, pza = _piso_de_la_explosion("40", factor)

    def sale(partida, cantidad, unidad=None):
        return salidas.registrar(
            g.almacenista, piso, partida, D(cantidad), unidad=unidad, recibe=cuadrilla
        ).fuera_de_explosion

    assert [sale(g.muros(1), en_piezas, pza), sale(g.muros(1), en_m2)] == [False, fuera]
    assert [sale(g.muros(2), en_m2), sale(g.muros(2), en_piezas, pza)] == [False, fuera]


def test_el_envio_tampoco_cuenta_el_resto_de_lo_que_ya_salio_en_piezas(cuadrilla):
    """Ya salieron 30 PZA a cada edificio: el envío en M2 completa los 10 del 1 con 5 y, control,
    rebasa los del 2 con 5.0001."""
    g, piso, pza = _piso_de_la_explosion("40")
    for edificio in (1, 2):
        salidas.registrar(
            g.almacenista, piso, g.muros(edificio), D("30"), unidad=pza, recibe=cuadrilla
        )

    hechas = salidas.registrar_envio(
        g.almacenista, piso, {g.muros(1): D("5"), g.muros(2): D("5.0001")}, recibe=cuadrilla
    )

    assert [s.fuera_de_explosion for s in hechas] == [False, True]


@pytest.mark.parametrize(
    ("en_m2", "fuera"), [("9.999999", False), ("10.005", True)], ids=["justo", "rebasa"]
)
def test_lo_que_salio_en_una_unidad_chica_no_agranda_lo_que_se_perdona(cuadrilla, en_m2, fuera):
    """1 mm2 (0.000001 M2) ya salido no perdona los 0.005 M2 que después rebasan: el tope es fijo,
    0.00005 M2."""
    g, piso, _ = _piso_de_la_explosion("20")
    mm2 = unidades.definir(g.almacenista, piso, "mm2", D("0.000001"))
    salidas.registrar(g.almacenista, piso, g.muros(1), D("1"), unidad=mm2, recibe=cuadrilla)

    salida = salidas.registrar(g.almacenista, piso, g.muros(1), D(en_m2), recibe=cuadrilla)

    assert salida.fuera_de_explosion is fuera


# «Fuera de explosión» solo si se pasa por más de 0.00005 en la unidad de Opus


def directo_al_frente(g: Almacen, insumo, partida, cantidad: str, unidad) -> None:
    """Llega `cantidad` del insumo, en `unidad`, directo al frente de `partida`."""
    libro.registrar_entrega_directa(
        insumo,
        Cantidad.en(D(cantidad), unidad),
        costo_unitario=D("80"),
        partida=partida,
        lote=partida.lote,
        origen=g.obra,
        quien=g.almacenista,
    )


@pytest.mark.parametrize(
    ("salen", "cargado", "fuera"),
    [("2", "4.0000000016", False), ("2.0001", "4.0001000016", True)],
    ids=["justo", "control-rebasa"],
)
def test_lo_que_llego_directo_al_frente_en_piezas_no_marca_la_salida_que_completa_la_explosion(
    g, cuadrilla, salen, cargado, fuera
):
    """Muros explota 4 bulto: 48 PZA de «1 bulto = 24 PZA» directo al frente (2.0000000016 bulto) y
    luego 2 bulto son lo justo. Control: con 2.0001 bulto sí la rebasan."""
    cemento, pza = _cemento_en(g, "PZA", "0.0416666667")
    directo_al_frente(g, cemento, g.muros(1), "48", pza)

    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D(salen), recibe=cuadrilla)

    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, cemento.pk): D(cargado)}
    assert salida.fuera_de_explosion is fuera


@pytest.mark.parametrize(
    ("factor", "piezas"),
    [("0.1666666667", "30"), ("0.0416666667", "120")],
    ids=["de-6-por-m2", "de-24-por-m2"],
)
def test_5_m2_directos_al_frente_en_piezas_y_5_m2_que_salen_son_los_10_de_la_explosion(
    cuadrilla, factor, piezas
):
    """Control: en el Edificio 2, con 5.0001 M2 sí los rebasan."""
    g, piso, pza = _piso_de_la_explosion("40", factor)
    for edificio in (1, 2):
        directo_al_frente(g, piso, g.muros(edificio), piezas, pza)

    justo = salidas.registrar(g.almacenista, piso, g.muros(1), D("5"), recibe=cuadrilla)
    rebasa = salidas.registrar(g.almacenista, piso, g.muros(2), D("5.0001"), recibe=cuadrilla)

    assert (justo.fuera_de_explosion, rebasa.fuera_de_explosion) == (False, True)


@pytest.mark.parametrize(
    ("sale", "fuera"), [("10.00005", False), ("10.0000500001", True), ("10.0001", True)]
)
def test_se_marca_lo_que_pasa_de_la_explosion_por_mas_de_0_00005(cuadrilla, sale, fuera):
    g, piso, _ = _piso_de_la_explosion("20")

    salida = salidas.registrar(g.almacenista, piso, g.muros(1), D(sale), recibe=cuadrilla)

    assert (salida.cantidad_en_opus, salida.fuera_de_explosion) == (D(sale), fuera)


def test_lo_que_pasa_de_la_explosion_se_mide_en_lo_cargado_y_no_en_cada_salida(cuadrilla):
    """Con los 10 M2 ya cargados, 0.00004 M2 no se marcan; otros 0.00004 suman 0.00008 de más."""
    g, piso, _ = _piso_de_la_explosion("20")

    hechas = [
        salidas.registrar(g.almacenista, piso, g.muros(1), D(c), recibe=cuadrilla)
        for c in ("10", "0.00004", "0.00004")
    ]

    assert [s.fuera_de_explosion for s in hechas] == [False, False, True]


def test_lo_que_no_esta_en_la_explosion_se_marca_aunque_salgan_0_00004(g, cuadrilla):
    """Los clavos no están en la explosión de Muros: se marcan, en una salida y en un envío.
    Control: 0.00004 bulto de más de cemento, que sí está, no."""
    clavos = _insumo(g.obra, "MAT-CLA", "kg")
    libro.registrar_entrada(
        clavos, Cantidad(D("5")), costo_unitario=D("40"), origen=g.obra, quien=g.almacenista
    )
    cemento = g.entra("MAT-CEM", "10")

    una = salidas.registrar(g.almacenista, clavos, g.muros(1), D("0.00004"), recibe=cuadrilla)
    (del_envio,) = salidas.registrar_envio(
        g.almacenista, clavos, {g.muros(2): D("0.00004")}, recibe=cuadrilla
    )
    si_esta = salidas.registrar(g.almacenista, cemento, g.muros(1), D("4.00004"), recibe=cuadrilla)

    assert [s.fuera_de_explosion for s in (una, del_envio, si_esta)] == [True, True, False]


@pytest.mark.parametrize("piezas", ["61", "60.0003", "60.0001"])
def test_lo_que_de_verdad_rebasa_la_existencia_en_piezas_se_sigue_rechazando(g, cuadrilla, piezas):
    """Sin historia: 10 M2 son 59.999999988 PZA, y 60.0001 PZA difieren en 0.000100012 PZA, más que
    el tope del resto de convertir (0.00005 PZA): no es residuo y rebasa."""
    piso, pza = _piso(g)

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        salidas.registrar(g.almacenista, piso, g.muros(1), D(piezas), unidad=pza, recibe=cuadrilla)

    assert str(rechazo.value) == "Piso cerámico: Sale más de la existencia: hay 10 M2."
    assert not salidas.de_la_obra(g.obra).exists()
    assert _saldo(piso) == D("10")


@pytest.mark.parametrize("piezas", ["60.0003", "60.0001"])
def test_el_resto_no_se_mide_contra_todo_lo_que_ha_entrado(g, cuadrilla, piezas):
    """Con historia: entran 10,000.000001998 M2 y salen, en piezas, 59,940 PZA (9,990.000001998 M2):
    quedan 10 M2. Lo ya salido en piezas no agranda el tope del resto: 60.0003 y 60.0001 PZA se
    rechazan como sin historia, y 60 PZA se llevan los 10 M2."""
    piso, pza = _piso(g, existencia="10000.000001998")
    salidas.registrar(g.almacenista, piso, g.muros(2), D("59940"), unidad=pza, recibe=cuadrilla)
    assert _saldo(piso) == D("10")

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        salidas.registrar(g.almacenista, piso, g.muros(1), D(piezas), unidad=pza, recibe=cuadrilla)
    assert str(rechazo.value) == "Piso cerámico: Sale más de la existencia: hay 10 M2."
    assert _saldo(piso) == D("10")
    salida = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("60"), unidad=pza, recibe=cuadrilla
    )

    assert salida.cantidad_en_opus == D("10")
    assert _saldo(piso) == D("0")


def test_60_piezas_se_rechazan_con_9_99999_m2_y_la_cantidad_justa_se_los_lleva(g, cuadrilla):
    """9.99999 M2 son 59.999939988 PZA: 60 PZA difieren de ellos en 0.000060012 PZA, el tope del
    resto de convertir o más, y se rechazan con la existencia. Control: 59.99994 PZA, que difieren
    en 0.000000012 PZA, se llevan los 9.99999 M2."""
    piso, pza = _piso(g, existencia="9.99999")

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        salidas.registrar(g.almacenista, piso, g.muros(1), D("60"), unidad=pza, recibe=cuadrilla)
    assert str(rechazo.value) == "Piso cerámico: Sale más de la existencia: hay 9.99999 M2."
    assert not salidas.de_la_obra(g.obra).exists()
    salida = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("59.99994"), unidad=pza, recibe=cuadrilla
    )

    assert salida.cantidad_en_opus == D("9.99999")
    assert _saldo(piso) == D("0")


def test_en_caja_lo_que_rebasa_se_rechaza_y_lo_que_queda_corto_deja_su_resto(g, cuadrilla):
    """2.1429 caja difieren de los 15 bulto en 0.000043 caja, pero son 15.0003 bulto: 0.0003 bulto
    de más, y el tope también se mide en la de Opus: se rechaza. 2.1428 caja son 14.9996: quedan
    cortas por 0.000057 caja, salen tal cual y dejan 0.0004 bulto."""
    cemento, caja = _cemento_en(g, "caja", "7")

    with pytest.raises(libro.MovimientoRechazado, match="hay 15 bulto"):
        salidas.registrar(
            g.almacenista, cemento, g.muros(1), D("2.1429"), unidad=caja, recibe=cuadrilla
        )
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("2.1428"), unidad=caja, recibe=cuadrilla
    )

    assert salida.cantidad_en_opus == D("14.9996")
    assert _saldo(cemento) == D("0.0004")


def test_en_caja_el_tope_del_resto_se_mide_tambien_en_bulto(g, cuadrilla):
    """2.14287 caja son 15.00009 bulto: rebasan los 15 por 0.00009 bulto y se rechazan. 2.14286 caja
    son 15.00002 bulto: se llevan los 15 y dejan el almacén en cero."""
    cemento, caja = _cemento_en(g, "caja", "7")

    with pytest.raises(libro.MovimientoRechazado, match="hay 15 bulto"):
        salidas.registrar(
            g.almacenista, cemento, g.muros(1), D("2.14287"), unidad=caja, recibe=cuadrilla
        )
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("2.14286"), unidad=caja, recibe=cuadrilla
    )

    assert salida.cantidad_en_opus == D("15")
    assert _saldo(cemento) == D("0")


def test_con_un_factor_minimo_lo_que_rebasa_aunque_redondeado_de_la_existencia_se_rechaza(
    g, cuadrilla
):
    """Con 5 TON de varilla, 5,000,000,000.0001 mg son 5.0000000000001 TON: HALF_UP a diez
    decimales dan los 5 TON justos, pero difieren de la existencia en 0.0001 mg, el tope o más, y
    se rechazan. Control: 5,000,000,000.00004 mg se llevan los 5 TON."""
    varilla, mg = _varilla(g, "5")

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        salidas.registrar(
            g.almacenista, varilla, g.muros(1), D("5000000000.0001"), unidad=mg, recibe=cuadrilla
        )
    assert str(rechazo.value) == "Varilla: Sale más de la existencia: hay 5 TON."
    assert not salidas.de_la_obra(g.obra).exists()
    salida = salidas.registrar(
        g.almacenista, varilla, g.muros(1), D("5000000000.00004"), unidad=mg, recibe=cuadrilla
    )

    assert salida.cantidad_en_opus == D("5")
    assert _saldo(varilla) == D("0")


def test_en_la_unidad_de_opus_lo_que_rebasa_se_rechaza(g, cuadrilla):
    piso, _ = _piso(g)

    with pytest.raises(libro.MovimientoRechazado, match="hay 10 M2"):
        salidas.registrar(g.almacenista, piso, g.muros(1), D("10.0001"), recibe=cuadrilla)

    assert _saldo(piso) == D("10")


# El envío a varias partidas


def test_un_envio_de_20_piezas_a_tres_partidas_se_lleva_los_10_m2(g, cuadrilla):
    piso, pza = _piso(g)
    muros = [g.muros(1), g.muros(2), g.muros(3)]

    envio = salidas.registrar_envio(
        g.almacenista, piso, dict.fromkeys(muros, D("20")), recibe=cuadrilla, unidad=pza
    )

    assert [s.cantidad_en_opus for s in envio] == [
        D("3.333333334"),
        D("3.333333334"),
        D("3.333333332"),
    ]
    assert sum(libro.cargado(muros).values()) == D("10")
    assert _saldo(piso) == D("0")


def test_un_envio_en_caja_que_suma_la_existencia_salvo_el_resto_se_registra(g, cuadrilla):
    """0.7142857143 caja son 5.0000000001 bulto: las tres suman 15.0000000003."""
    cemento, caja = _cemento_en(g, "caja", "7")
    muros = [g.muros(1), g.muros(2), g.muros(3)]

    envio = salidas.registrar_envio(
        g.almacenista,
        cemento,
        dict.fromkeys(muros, D("0.7142857143")),
        recibe=cuadrilla,
        unidad=caja,
    )

    assert [s.cantidad_en_opus for s in envio] == [
        D("5.0000000001"),
        D("5.0000000001"),
        D("4.9999999998"),
    ]
    assert _saldo(cemento) == D("0")


def test_un_envio_que_de_verdad_rebasa_la_existencia_no_registra_ninguna(g, cuadrilla):
    piso, pza = _piso(g)
    muros = [g.muros(1), g.muros(2), g.muros(3)]

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        salidas.registrar_envio(
            g.almacenista, piso, dict.fromkeys(muros, D("21")), recibe=cuadrilla, unidad=pza
        )

    assert str(rechazo.value) == (
        "Entre todas las partidas salen 10.5000000021 M2 y hay 10 M2 en el almacén: no se "
        "registró ninguna."
    )
    assert not salidas.de_la_obra(g.obra).exists()


@pytest.mark.parametrize(
    ("saldo", "hay"),
    [("0.0000000001", "0"), ("0.000000001", "0.000000001")],
    ids=["resto-de-redondeo", "control-una-milmillonesima-si-es-existencia"],
)
def test_el_envio_lee_como_cero_la_existencia_que_es_un_resto_de_redondeo(g, cuadrilla, saldo, hay):
    """Entraron 3,000 bulto y salieron, desde el libro, 3,000 menos `saldo`: el rechazo del envío
    dice la existencia como la lee el almacén."""
    cemento = g.entra("MAT-CEM", "3000", costo="250")
    libro.registrar_salida(
        cemento, Cantidad(D("3000") - D(saldo)), origen=g.obra, quien=g.almacenista
    )
    assert _saldo(cemento) == D(saldo)

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        salidas.registrar_envio(
            g.almacenista, cemento, {g.muros(1): D("1"), g.muros(2): D("2")}, recibe=cuadrilla
        )

    assert str(rechazo.value) == (
        f"Entre todas las partidas salen 3 bulto y hay {hay} bulto en el almacén: no se "
        "registró ninguna."
    )
    assert not salidas.de_la_obra(g.obra).exists()


@pytest.mark.parametrize(
    ("existencia", "bolsas", "a_muros", "fuera"),
    [
        ("6", "6", "3.9999999999", False),
        ("6.00003", "6.00009", "4.0000299999", False),
        ("7", "6", "4.0000000002", False),
        ("7", "6.0003", "4.0002000002", True),
    ],
    ids=[
        "la-ultima-se-lleva-lo-que-queda",
        "lo-escrito-rebasa-y-lo-que-sale-no",
        "solo-el-resto-de-convertir",
        "control-rebasa",
    ],
)
def test_en_el_envio_fuera_de_explosion_se_decide_con_lo_que_de_verdad_sale(
    g, cuadrilla, existencia, bolsas, a_muros, fuera
):
    """3 bolsa a Cimentación y 6 a Muros del Edificio 1, en ese orden: 2.0000000001 y
    4.0000000002 bulto. Con 6 de existencia, Muros, la última, se lleva lo que queda, que no
    rebasa sus 4 de explosión; con 6.00003 y 6.00009 bolsa (4.0000600002), tampoco: se lleva
    4.0000299999. Con 7 salen los 4.0000000002, que la pasan solo por el resto de convertir.
    Control: con 7, 6.0003 bolsa (4.0002000002) sí la rebasan."""
    cemento, bolsa = _cemento_en(g, "bolsa", "0.6666666667", existencia)

    a_cimentacion, a_muros_1 = salidas.registrar_envio(
        g.almacenista,
        cemento,
        {g.cimentacion(1): D("3"), g.muros(1): D(bolsas)},
        recibe=cuadrilla,
        unidad=bolsa,
    )

    assert a_cimentacion.cantidad_en_opus == D("2.0000000001")
    assert (a_muros_1.cantidad_en_opus, a_muros_1.fuera_de_explosion) == (D(a_muros), fuera)


# La historia del insumo no cuenta: el tope del resto es fijo (#848)


@pytest.mark.parametrize("antes", ["en-piezas", "en-m2"])
def test_la_ultima_pieza_se_lleva_lo_que_queda_salga_antes_como_salga(g, cuadrilla, antes):
    """Salen 59 PZA en piezas, o sus 9.8333333353 M2 en M2: quedan 0.1666666647 M2 y la última
    pieza, 2E-9 M2 de más (1.2E-8 PZA), se lleva lo que queda con o sin historia en piezas."""
    piso, pza = _piso(g)
    if antes == "en-piezas":
        salidas.registrar(g.almacenista, piso, g.muros(2), D("59"), unidad=pza, recibe=cuadrilla)
    else:
        salidas.registrar(g.almacenista, piso, g.muros(2), D("9.8333333353"), recibe=cuadrilla)
    assert _saldo(piso) == D("0.1666666647")

    ultima = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("1"), unidad=pza, recibe=cuadrilla
    )

    assert ultima.cantidad_en_opus == D("0.1666666647")
    assert _saldo(piso) == D("0")


@pytest.mark.parametrize(
    ("existencia", "historia", "de_mas", "justa", "hay"),
    [("55", "2000", "750.0001", "750", "15"), ("40", None, "2000.0001", "2000", "40")],
    ids=["15-bulto-con-2000-kilo-salidos", "40-bulto-sin-historia"],
)
def test_en_kilo_lo_que_rebasa_por_0_0001_kilo_se_rechaza(
    g, cuadrilla, existencia, historia, de_mas, justa, hay
):
    """Con 2,000 kilo ya salidos en kilo quedan 15 bulto (750 kilo): 750.0001 kilo se rechazan. Sin
    historia, con 40 bulto (2,000 kilo), 2000.0001 kilo también. La cantidad justa se lleva toda la
    existencia y la deja en 0."""
    cemento, kilo = _cemento_en(g, "kilo", "0.02", existencia)
    if historia:
        salidas.registrar(
            g.almacenista, cemento, g.muros(2), D(historia), unidad=kilo, recibe=cuadrilla
        )
    assert _saldo(cemento) == D(hay)

    with pytest.raises(libro.MovimientoRechazado) as rechazo:
        salidas.registrar(
            g.almacenista, cemento, g.muros(1), D(de_mas), unidad=kilo, recibe=cuadrilla
        )
    assert str(rechazo.value) == f"Cemento gris: Sale más de la existencia: hay {hay} bulto."
    assert _saldo(cemento) == D(hay)
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D(justa), unidad=kilo, recibe=cuadrilla
    )

    assert salida.cantidad_en_opus == D(hay)
    assert _saldo(cemento) == D("0")


# Devolver toda una salida al almacén


def test_devolver_toda_una_salida_de_60_piezas_regresa_los_10_m2_que_salieron(g, cuadrilla):
    piso, pza = _piso(g)
    salida = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("60"), unidad=pza, recibe=cuadrilla
    )

    devolucion = salidas.devolver(g.almacenista, salida, D("60"))

    assert devolucion.cantidad_en_opus == D("10")
    assert libro.existencia(piso) == D("10")
    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, piso.pk): D("0")}


def test_devolver_una_salida_de_60_piezas_en_dos_partes_deja_en_cero_lo_cargado(g, cuadrilla):
    piso, pza = _piso(g)
    salida = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("60"), unidad=pza, recibe=cuadrilla
    )

    partes = [salidas.devolver(g.almacenista, salida, D("30")) for _ in range(2)]

    assert [d.cantidad_en_opus for d in partes] == [D("5.000000001"), D("4.999999999")]
    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, piso.pk): D("0")}


def test_devolver_una_pieza_de_la_salida_de_60_regresa_su_conversion(g, cuadrilla):
    piso, pza = _piso(g)
    salida = salidas.registrar(
        g.almacenista, piso, g.muros(1), D("60"), unidad=pza, recibe=cuadrilla
    )

    devolucion = salidas.devolver(g.almacenista, salida, D("1"))

    assert devolucion.cantidad_en_opus == D("0.1666666667")
    assert libro.existencia(piso) == D("0.1666666667")
