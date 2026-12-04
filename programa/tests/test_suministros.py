"""Programa de suministros (#216): la necesidad de cada insumo en una semana es la explosión de
cada partida de control en su lote por el incremento de paso programado, junto a la existencia,
lo pedido sin recibir y el saldo por requisitar.

En la obra sintética (`compras.tests.utiles.arboleda`) la explosión de «Muros» en cada lote es
MAT-CEM 4 bulto, MAT-ARE 0.8 m3 y EQ-REV 2 hora (requisitables), más mano de obra y herramienta
en porcentaje (no se requisitan). Hoy es el martes 20/10/2026 (`conftest`): la semana 0 es la en
curso y de la 1 a la 4, las editables."""

from decimal import Decimal as D

import pytest

from almacen import libro, unidades
from avance.tests.utiles import el_maistro, muro_partido
from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto.tests.utiles import (
    modificado_en_opus,
    muros_dentro_de_la_cimentacion,
    publicar_sintetico,
)
from programa import semanas, suministros
from programa.models import ActividadProgramada
from programa.tests.utiles import programar, semana
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _semana(g, n: int):
    return semanas.visibles(g.obra)[n]


def _necesidad(g, n: int) -> dict[str, D]:
    """{clave del insumo: necesidad} en la semana `n`."""
    return {s.insumo.clave: s.cantidad for s in suministros.de_la_semana(g.obra, _semana(g, n))}


def test_la_necesidad_es_la_explosion_por_el_incremento_de_paso_sobre_la_semana_anterior(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    programar(g.residente, g.obra, muros, 2, 100)

    # De 0 a 50 % y de 50 a 100 %: la mitad de la explosión cada semana.
    mitad = {"MAT-CEM": D("2"), "MAT-ARE": D("0.4"), "EQ-REV": D("1")}
    assert _necesidad(g, 1) == mitad
    assert _necesidad(g, 2) == mitad
    assert _necesidad(g, 3) == {}


def test_sin_semana_anterior_programada_el_paso_anterior_es_el_avance_validado(
    g, archivos_en_memoria
):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )
    programar(g.residente, g.obra, muros, 2, 75)

    assert _necesidad(g, 2)["MAT-CEM"] == D("2")  # de 25 a 75 %


def test_la_semana_anterior_programada_puede_ser_una_congelada(g):
    muros = g.muros(1)
    _congelada(g, muros, 0, 25)
    programar(g.residente, g.obra, muros, 1, 75)

    assert _necesidad(g, 0)["MAT-CEM"] == D("1")  # de 0 (sin avance) a 25 %
    assert _necesidad(g, 1)["MAT-CEM"] == D("2")  # de 25 a 75 %


def test_una_semana_que_queda_por_debajo_de_la_anterior_no_pide_nada(g):
    # Las reglas solo impiden bajar dentro de las editables: la en curso puede quedar arriba.
    muros = g.muros(1)
    _congelada(g, muros, 0, 100)
    programar(g.residente, g.obra, muros, 1, 50)

    assert _necesidad(g, 1) == {}


MUROS_DE_25_A_100 = {"MAT-CEM": D("3"), "MAT-ARE": D("0.6"), "EQ-REV": D("1.5")}


def test_el_paso_anterior_es_el_avance_cuando_rebasa_la_semana_anterior_programada(
    g, archivos_en_memoria
):
    muros = g.muros(1)
    _congelada(g, muros, 0, 25)
    programar(g.residente, g.obra, muros, 1, 100)
    _capturar(g, archivos_en_memoria, muros, 75)

    # De 75 % (el avance) a 100 %, no de 25 % (la semana anterior programada).
    assert _necesidad(g, 1) == {"MAT-CEM": D("1"), "MAT-ARE": D("0.2"), "EQ-REV": D("0.5")}


def test_sin_avance_capturado_el_paso_anterior_es_la_semana_anterior_programada(g):
    muros = g.muros(1)
    _congelada(g, muros, 0, 25)
    programar(g.residente, g.obra, muros, 1, 100)

    assert _necesidad(g, 1) == MUROS_DE_25_A_100


@pytest.mark.parametrize(("avance", "cemento"), [(25, D("3")), (50, D("2"))])
def test_el_paso_anterior_es_el_mayor_de_los_dos_en_el_borde(
    g, archivos_en_memoria, avance, cemento
):
    muros = g.muros(1)
    _congelada(g, muros, 0, 25)
    programar(g.residente, g.obra, muros, 1, 100)
    _capturar(g, archivos_en_memoria, muros, avance)

    assert _necesidad(g, 1)["MAT-CEM"] == cemento


def test_el_muro_terminado_no_pide_nada_y_el_que_no_se_capturo_sigue_pidiendo(
    g, archivos_en_memoria
):
    terminado, otro = g.muros(1), g.muros(2)
    for partida in (terminado, otro):
        programar(g.residente, g.obra, partida, 1, 50)
        programar(g.residente, g.obra, partida, 2, 100)
    _capturar(g, archivos_en_memoria, terminado, 100)

    for n in (1, 2):
        pedidas = suministros.de_la_semana(g.obra, _semana(g, n))
        assert {c.partida for s in pedidas for c in s.cargos} == {otro}
        assert [(c.partida, c.cantidad) for c in _de(g, n, "MAT-CEM").cargos] == [(otro, D("2"))]


def test_en_dos_lotes_cada_partida_parte_de_su_propio_avance(g, archivos_en_memoria):
    uno, dos = g.muros(1), g.muros(2)
    for partida in (uno, dos):
        _congelada(g, partida, 0, 25)
        programar(g.residente, g.obra, partida, 1, 100)
    _capturar(g, archivos_en_memoria, uno, 75)

    cemento = _de(g, 1, "MAT-CEM")

    assert cemento.cantidad == D("4")
    assert [(c.partida, c.lote, c.cantidad) for c in cemento.cargos] == [
        (uno, uno.lote, D("1")),
        (dos, dos.lote, D("3")),
    ]


def test_el_avance_dado_manda_sobre_el_de_hoy_y_tambien_rebasa_la_semana_anterior(
    g, archivos_en_memoria
):
    """El que usa la revisión de una propuesta: el avance que se guardó al generarla."""
    uno = g.muros(1)
    _congelada(g, uno, 0, 25)
    programar(g.residente, g.obra, uno, 1, 100)
    _capturar(g, archivos_en_memoria, uno, 75)
    par = (uno.pk, uno.lote_id)

    def cemento(avance):
        pedidas = suministros.necesidades(g.obra, _semana(g, 1), avance=avance)
        return next(n.cantidad for n in pedidas if n.insumo.clave == "MAT-CEM")

    assert cemento({par: 0}) == D("3")  # de 25 %: el capturado hoy no cuenta
    assert cemento({par: 50}) == D("2")
    assert cemento({}) == D("1")  # sin darlo, el de hoy


def test_dos_lotes_suman_y_el_desglose_dice_cuanto_pide_cada_partida_en_su_lote(g):
    uno, dos = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, uno, 1, 50)
    programar(g.residente, g.obra, dos, 1, 50)

    cemento = _de(g, 1, "MAT-CEM")

    assert cemento.cantidad == D("4")
    assert [(c.partida, c.lote, c.cantidad) for c in cemento.cargos] == [
        (uno, uno.lote, D("2")),
        (dos, dos.lote, D("2")),
    ]


def test_los_insumos_no_requisitables_no_aparecen(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)

    claves = {s.insumo.clave for s in suministros.de_la_semana(g.obra, _semana(g, 1))}

    assert claves == {"MAT-CEM", "MAT-ARE", "EQ-REV"}  # sin mano de obra ni herramienta en (%)


def test_una_actividad_de_una_partida_pendiente_no_aporta(g):
    muros, otros_muros = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, muros, 1, 100)
    programar(g.residente, g.obra, otros_muros, 1, 50)
    assert _de(g, 1, "MAT-CEM").cantidad == D("6")

    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # Muros 1 queda pendiente

    cemento = _de(g, 1, "MAT-CEM")
    assert [c.partida for c in cemento.cargos] == [otros_muros]
    assert cemento.cantidad == D("2")


def test_una_actividad_de_una_partida_retirada_no_aporta(g):
    programar(g.residente, g.obra, g.muros(3), 1, 100)

    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»

    assert _necesidad(g, 1) == {}


def test_junto_a_la_necesidad_van_la_existencia_lo_pedido_sin_recibir_y_el_saldo(g):
    uno, dos = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, uno, 1, 100)
    programar(g.residente, g.obra, dos, 1, 100)
    cemento = g.insumo("MAT-CEM")
    libro.registrar_entrada(
        cemento, unidades.Cantidad(D("3")), costo_unitario=D("1"), origen=g.obra, quien=g.compras
    )
    _pedir(g, cemento, uno, D("4"))  # requisitado y pedido: descuenta del saldo de Muros 1
    requisicion = requisiciones.crear(g.residente, g.obra)  # en otra partida: no descuenta
    requisiciones.agregar(requisicion, [g.cimentacion(1)], cemento, D("5"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)

    fila = _de(g, 1, "MAT-CEM")

    assert (fila.cantidad, fila.existencia, fila.sin_recibir) == (D("8"), D("3"), D("4"))
    assert fila.por_requisitar == D("4")  # (4 - 4) en Muros 1 + 4 en Muros 2
    arena = _de(g, 1, "MAT-ARE")
    assert (arena.existencia, arena.sin_recibir, arena.por_requisitar) == (0, 0, D("1.6"))


def test_nada_se_guarda_cada_vez_se_parte_de_las_actividades(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    assert _de(g, 1, "MAT-CEM").cantidad == D("2")

    programar(g.residente, g.obra, muros, 1, 100)

    assert _de(g, 1, "MAT-CEM").cantidad == D("4")


def test_el_fierro_y_el_colado_de_un_muro_partido_piden_la_malla_y_el_concreto_en_su_semana():
    # «MURO N1» partido (ADR 0018): la malla (100 pza) es del fierro y el concreto (100 m3), del
    # colado; la cimbra es mano de obra y no se requisita.
    obra = crear_obra()
    control, residente = crear_usuario("control"), crear_usuario("residente")
    asignar(control, "control-de-obra", obra)
    asignar(residente, "residente", obra)
    muro = muro_partido(obra, control)
    fierro_2 = muro.en(muro.fierro, 2)
    programar(residente, obra, muro.en(muro.fierro, 1), 1, 100)
    programar(residente, obra, muro.en(muro.molde, 1), 1, 100)
    programar(residente, obra, muro.en(muro.colado, 1), 2, 100)
    programar(residente, obra, fierro_2, 2, 50)

    def necesidad(n):
        de_la_semana = suministros.de_la_semana(obra, semanas.visibles(obra)[n])
        return {s.insumo.clave: s.cantidad for s in de_la_semana}

    assert necesidad(1) == {"MAT-MALLA": D("100")}
    assert necesidad(2) == {"MAT-CONC": D("100"), "MAT-MALLA": D("50")}
    (malla,) = [
        s
        for s in suministros.de_la_semana(obra, semanas.visibles(obra)[2])
        if s.insumo.clave == "MAT-MALLA"
    ]
    assert [(c.partida, c.lote, c.cantidad) for c in malla.cargos] == [
        (fierro_2, fierro_2.lote, D("50"))
    ]
    assert necesidad(3) == {}


def _de(g, n: int, clave: str) -> suministros.Suministro:
    return next(
        s for s in suministros.de_la_semana(g.obra, _semana(g, n)) if s.insumo.clave == clave
    )


def _capturar(g, archivos_en_memoria, partida, paso: int) -> None:
    """El residente captura la partida en su lote al `paso`, hoy."""
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [partida], paso, maistro=el_maistro(g.obra)
    )


def _congelada(g, partida, n: int, paso: int) -> None:
    """Una actividad de una semana que ya no se edita (la capturaron cuando era editable)."""
    ActividadProgramada.objects.create(
        obra=g.obra,
        presupuesto=g.presupuesto,
        partida=partida,
        lote=partida.lote,
        semana=semana(n),
        paso=paso,
        capturada_por=g.residente,
    )


def _pedir(g, insumo, partida, cantidad: D) -> None:
    """Requisita `cantidad` del insumo para la partida y se la pide a un proveedor."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [partida], insumo, cantidad, motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    empresa = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(insumo, D("200"))])
    pedidos.crear(g.compras, g.obra, proveedor, empresa, pedidos.propuesta(g.obra, proveedor))


def test_por_partida_junta_los_cargos_por_posicion_en_el_orden_del_arbol_y_de_los_lotes(g):
    """Solo presentación: los cargos de la necesidad no cambian de orden (la requisición propuesta
    reparte por ellos). Aquí llegan al revés del árbol: Muros 2, Cimentación 2, Muros 1,
    Cimentación 1."""
    cemento = g.insumo("MAT-CEM")
    cargos = tuple(
        suministros.Cargo(p, p.lote, D(cantidad))
        for p, cantidad in (
            (g.muros(2), "4"),
            (g.cimentacion(2), "30"),
            (g.muros(1), "2"),
            (g.cimentacion(1), "60"),
        )
    )
    necesidad = suministros.Necesidad(cemento, D("96"), cargos)

    (partidas,) = suministros.por_partida(g.obra, [necesidad])

    assert [(p.partida.renglon.descripcion, p.cantidad, p.lotes) for p in partidas] == [
        ("Cimentación", D("90"), 2),
        ("Muros", D("6"), 2),
    ]
    assert [[c.lote for c in p.cargos] for p in partidas] == [
        [g.cimentacion(1).lote, g.cimentacion(2).lote],
        [g.muros(1).lote, g.muros(2).lote],
    ]
    assert necesidad.cargos == cargos
