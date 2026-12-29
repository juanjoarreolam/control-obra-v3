"""La existencia y el costo son de una clave en un almacén (ADR 0038): la misma clave en dos
almacenes son dos existencias, y dos obras que surte el mismo almacén comparten una. Aquí la
liga se mueve a mano (`almacen_comun.compartir`); conectarlas, en `test_catalogo_de_almacenes`."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import ajustes, almacenes, conteos, libro, salidas, traspasos
from almacen.models import Existencia, MotivoDeAjuste
from almacen.tests.almacen_comun import compartir
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import Almacen as ObraConAlmacen
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

CEMENTO, ARENA = "MAT-CEM", "MAT-ARE"


@pytest.fixture
def cabo():
    return crear_usuario("cabo")


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


@pytest.fixture
def etapas() -> tuple[ObraConAlmacen, ObraConAlmacen]:
    """Etapa 1 y Etapa 2, cada una con su presupuesto, surtidas por el mismo almacén."""
    una, otra = obra_con_almacen("Etapa 1"), obra_con_almacen("Etapa 2")
    compartir(una.obra, otra.obra)
    return una, otra


def _entra(insumo, quien, cantidad: str, costo: str):
    return libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D(costo), origen=insumo.obra, quien=quien
    )


# ───── Cada una con su almacén ─────


def test_la_misma_clave_en_dos_almacenes_son_dos_existencias(almacenista):
    arce, fresnos = crear_obra("Torre Arce"), crear_obra("Los Fresnos")
    de_arce, de_fresnos = _insumo(arce, unidad="bulto"), _insumo(fresnos, unidad="bulto")
    _entra(de_arce, almacenista, "100", "200")
    _entra(de_arce, almacenista, "20", "230")
    libro.registrar_salida(de_arce, Cantidad(D("50")), origen=arce, quien=almacenista)
    _entra(de_fresnos, almacenista, "15", "190")
    assert (libro.existencia(de_arce), libro.costo_promedio(de_arce)) == (D("70"), D("205"))

    libro.registrar_salida(de_arce, Cantidad(D("5")), origen=arce, quien=almacenista)

    assert libro.existencias(arce) == {de_arce.pk: D("65")}
    assert libro.existencias(fresnos) == {de_fresnos.pk: D("15")}
    assert libro.costos_promedio(fresnos) == {de_fresnos.pk: D("190")}
    with pytest.raises(libro.MovimientoRechazado, match="hay 15 bulto"):
        libro.registrar_salida(de_fresnos, Cantidad(D("16")), origen=fresnos, quien=almacenista)
    assert libro.existencia(de_fresnos) == D("15")


# ───── Un almacén para dos obras ─────


def test_dos_obras_del_mismo_almacen_comparten_existencia_y_costo(etapas, almacenista):
    una, otra = etapas
    cemento_1, cemento_2 = una.entra(CEMENTO, "10", costo="200"), otra.insumo(CEMENTO)
    otra.entra(CEMENTO, "5", costo="230")
    ajena = crear_obra("Los Fresnos")
    _entra(_insumo(ajena, unidad="bulto"), almacenista, "99", "1")

    assert libro.existencia(cemento_1) == libro.existencia(cemento_2) == D("15")
    assert libro.costo_promedio(cemento_1) == libro.costo_promedio(cemento_2) == D("210")
    assert libro.costos_promedio_de([cemento_1, cemento_2.pk]) == {
        cemento_1.pk: D("210"),
        cemento_2.pk: D("210"),
    }
    assert Existencia.objects.filter(clave=CEMENTO).count() == 2  # la común y la de Los Fresnos


def test_cada_obra_ve_un_renglon_por_clave_con_su_insumo(etapas):
    una, otra = etapas
    una.entra(CEMENTO, "10", costo="200")
    otra.entra(CEMENTO, "5", costo="230")
    una.entra(ARENA, "3", costo="300")

    assert libro.existencias(una.obra) == {
        una.insumo(CEMENTO).pk: D("15"),
        una.insumo(ARENA).pk: D("3"),
    }
    assert libro.existencias(otra.obra) == {
        otra.insumo(CEMENTO).pk: D("15"),
        otra.insumo(ARENA).pk: D("3"),
    }
    assert libro.costos_promedio(otra.obra) == {
        otra.insumo(CEMENTO).pk: D("210"),
        otra.insumo(ARENA).pk: D("300"),
    }


def test_la_clave_que_la_obra_no_tiene_la_representa_el_insumo_del_ultimo_movimiento(almacenista):
    etapa_1, etapa_2, etapa_3 = (crear_obra(f"Etapa {n}") for n in (1, 2, 3))
    compartir(etapa_1, etapa_2, etapa_3)
    tabique_1, tabique_2 = _insumo(etapa_1, "MAT-TAB"), _insumo(etapa_2, "MAT-TAB")
    _entra(tabique_2, almacenista, "7", "5")

    # Etapa 1 lo tiene en su catálogo aunque no lo haya movido; Etapa 3 no lo tiene.
    assert libro.existencias(etapa_1) == {tabique_1.pk: D("7")}
    assert libro.existencias(etapa_3) == {tabique_2.pk: D("7")}
    _entra(tabique_1, almacenista, "1", "5")
    assert libro.existencias(etapa_3) == {tabique_1.pk: D("8")}
    assert libro.costos_promedio(etapa_3) == {tabique_1.pk: D("5")}


def test_la_clave_que_nadie_ha_movido_la_representa_el_insumo_mas_viejo(almacenista):
    """De las dos que tienen el tabique, la que lo tuvo primero no es la primera obra."""
    etapa_1, etapa_2, etapa_3 = (crear_obra(f"Etapa {n}") for n in (1, 2, 3))
    cumbres = compartir(etapa_1, etapa_2, etapa_3)
    tabique_2, tabique_1 = _insumo(etapa_2, "MAT-TAB"), _insumo(etapa_1, "MAT-TAB")

    assert list(almacenes.insumos(etapa_3)) == [tabique_2]
    assert almacenes.representantes(cumbres, ["MAT-TAB"]) == {"MAT-TAB": tabique_2}
    assert list(almacenes.insumos(etapa_1)) == [tabique_1]  # quien lo tiene ve el suyo
    _entra(tabique_1, almacenista, "1", "5")
    assert list(almacenes.insumos(etapa_3)) == [tabique_1]
    assert almacenes.representantes(cumbres, ["MAT-TAB"]) == {"MAT-TAB": tabique_1}


def test_una_obra_saca_lo_que_recibio_la_otra_y_nunca_mas_de_lo_que_hay(etapas, cabo):
    una, otra = etapas
    una.entra(CEMENTO, "10", costo="200")
    cemento_2 = otra.insumo(CEMENTO)

    with pytest.raises(libro.MovimientoRechazado, match="hay 10 bulto"):
        salidas.registrar(otra.almacenista, cemento_2, otra.muros(1), D("11"), recibe=cabo)
    salida = salidas.registrar(otra.almacenista, cemento_2, otra.muros(1), D("4"), recibe=cabo)

    assert libro.existencia(una.insumo(CEMENTO)) == D("6")
    assert libro.cargado([otra.muros(1)]) == {(otra.muros(1).pk, cemento_2.pk): D("4")}
    salidas.devolver(otra.almacenista, salida, D("1"))
    assert libro.existencia(una.insumo(CEMENTO)) == D("7")


HOY = datetime.date(2026, 10, 20)


def _consumido(obra) -> D:
    return sum(libro.consumo(obra, al=HOY).values(), D(0))


def _cierra(cuadre, *obras) -> bool:
    """El cuadre del almacén contra el consumo de todas sus obras."""
    consumido = sum((_consumido(obra) for obra in obras), D(0))
    return cuadre.comprado + cuadre.traspasos + cuadre.ajustes - cuadre.en_almacen == consumido


@pytest.fixture
def hoy(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)


def test_el_consumo_es_de_cada_obra_y_el_cuadre_de_su_almacen(hoy, etapas, cabo):
    una, otra = etapas
    una.entra(CEMENTO, "10", costo="200")
    otra.entra(CEMENTO, "5", costo="230")  # 15 a 210
    a_muros = salidas.registrar(
        una.almacenista, una.insumo(CEMENTO), una.muros(1), D("4"), recibe=cabo
    )
    salidas.registrar(
        otra.almacenista, otra.insumo(CEMENTO), otra.cimentacion(2), D("3"), recibe=cabo
    )
    salidas.devolver(una.almacenista, a_muros, D("1"))
    merma = ajustes.solicitar(
        una.almacenista, una.insumo(CEMENTO), D("2"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(direccion_de(una.obra), merma)

    assert libro.consumo(una.obra) == {(una.muros(1).pk, una.muros(1).lote_id): D("630")}
    assert libro.consumo(otra.obra) == {(otra.cimentacion(2).pk, otra.cimentacion(2).lote_id): 630}
    assert libro.consumo_por_dia(otra.obra, al=HOY) == libro.ConsumoPorDia({HOY: D("630")}, D(0))
    cuadre = libro.cuadre(una.obra, HOY)
    assert cuadre == libro.cuadre(otra.obra, HOY)
    assert cuadre == libro.Cuadre(
        comprado=D("3150"), traspasos=D(0), ajustes=D("-420"), en_almacen=D("1470")
    )
    assert _cierra(cuadre, una.obra, otra.obra)


@pytest.mark.parametrize("comparte", [False, True], ids=["sola", "comparte"])
def test_el_faltante_del_inventario_inicial_es_consumo_de_la_obra_que_recibio(hoy, comparte):
    una, otra = obra_con_almacen("Etapa 1"), obra_con_almacen("Etapa 2")
    if comparte:
        compartir(una.obra, otra.obra)
    una.entra(CEMENTO, "10", costo="200")
    conteo = conteos.crear_inventario_inicial(una.almacenista, una.obra)
    conteos.contar(una.almacenista, conteo.renglones.get(), D("8"))
    hacer_inventario_inicial(una.almacenista, conteo)

    cuadre = libro.cuadre(una.obra, HOY)

    assert _consumido(una.obra) == D("400")
    assert cuadre.ajustes == 0
    assert _consumido(otra.obra) == 0
    assert _cierra(cuadre, una.obra, otra.obra)


def test_el_movimiento_dice_de_que_obra_es_salvo_el_que_es_del_almacen(etapas, cabo):
    una, otra = etapas
    alameda = obra_con_almacen("Alameda")
    cemento = una.insumo(CEMENTO)
    quien = otra.almacenista

    def obras_de(origen) -> list:
        return [m.obra for m in libro.del_origen(origen).order_by("pk")]

    entrada = _entra(cemento, quien, "10", "200")
    directa = libro.registrar_entrega_directa(
        otra.insumo(CEMENTO),
        Cantidad(D("2")),
        costo_unitario=D("210"),
        partida=otra.muros(1),
        lote=otra.muros(1).lote,
        origen=otra.obra,
        quien=quien,
    )
    salida = salidas.registrar(quien, otra.insumo(CEMENTO), otra.muros(1), D("3"), recibe=cabo)
    devolucion = salidas.devolver(quien, salida, D("1"))
    ajuste = ajustes.solicitar(quien, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA)
    ajustes.autorizar(direccion_de(una.obra), ajuste)
    traspaso = traspasos.enviar(
        una.almacenista, una.obra, alameda.obra, [traspasos.PorEnviar(cemento, D("2"))]
    )
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(alameda.almacenista, traspaso, {renglon: D("2")})

    assert entrada.obra == una.obra
    assert [m.obra for m in directa] == [otra.obra, otra.obra]
    assert obras_de(salida) == obras_de(devolucion) == [otra.obra]
    assert obras_de(ajuste) == [None]
    assert obras_de(traspaso) == [None, None]


# ───── La unidad de trabajo ─────


def test_la_unidad_cubre_el_insumo_de_la_otra_obra_solo_si_entro_con_ella(etapas, almacenista):
    una, otra = etapas
    una.entra(CEMENTO, "10")
    cemento_1, cemento_2 = una.insumo(CEMENTO), otra.insumo(CEMENTO)

    with libro.unidad_de_trabajo([cemento_1], altas_en=[otra.obra]) as trabajo:
        assert trabajo.existencia(cemento_2) == D("10")
        with pytest.raises(RuntimeError, match="MAT-ARE"):
            trabajo.existencia(otra.insumo(ARENA))
        with libro.unidad_de_trabajo([cemento_2], altas_en=[otra.obra]):  # ya las cubre
            pass
    with libro.unidad_de_trabajo([cemento_1]) as trabajo:
        with pytest.raises(RuntimeError, match="MAT-CEM"):
            trabajo.existencia(cemento_2)
        with (
            pytest.raises(RuntimeError, match="Etapa 2"),
            libro.unidad_de_trabajo([cemento_1], altas_en=[otra.obra]),
        ):
            pass


def test_las_consultas_no_crecen_con_las_claves(etapas, almacenista, django_assert_num_queries):
    una, otra = etapas
    for cuantas in (1, 6):
        insumos = [_insumo(una.obra, f"MAT-{cuantas}-{n}") for n in range(cuantas)]
        for insumo in insumos:
            _entra(insumo, almacenista, "1", "10")
        with django_assert_num_queries(1):
            assert len(libro.existencias(otra.obra)) >= cuantas
        with django_assert_num_queries(1):
            libro.costos_promedio(otra.obra)
        with django_assert_num_queries(1):
            assert len(libro.costos_promedio_de(insumos)) == cuantas
        with django_assert_num_queries(1):
            libro.existencia(insumos[0])
        # El savepoint (abrir y cerrar) y todos los candados, en una.
        with django_assert_num_queries(3), libro.unidad_de_trabajo(insumos):
            pass


@pytest.mark.parametrize("ya_movidos", [True, False], ids=["ya-movidos", "nunca-movidos"])
def test_capturar_el_conteo_no_hace_mas_consultas_por_renglon_que_antes(almacenista, ya_movidos):
    """13 por renglón, las de cuando se bloqueaba el insumo (a095172): cada uno abre su unidad de
    trabajo, así que lo que cueste abrirla se paga por renglón."""
    obra = crear_obra()
    conteo = conteos.crear(almacenista, obra)

    def consultas(cuantos: int) -> int:
        renglones = []
        for n in range(cuantos):
            insumo = _insumo(obra, f"MAT-{cuantos}-{n}")
            if ya_movidos:
                _entra(insumo, almacenista, "5", "10")
            renglones.append(conteos.agregar(almacenista, conteo, insumo))
        with CaptureQueriesContext(connection) as hechas:
            captura = conteos.capturar(
                almacenista, conteo, {renglon: (D("3"), None) for renglon in renglones}
            )
        assert captura.errores == []
        return len(hechas)

    consultas(1)  # deja en memoria lo que solo se lee la primera vez
    assert consultas(6) - consultas(2) == 13 * 4


def test_una_clave_que_nunca_se_ha_movido_no_sale_en_existencias_ni_en_costos(etapas, almacenista):
    una, otra = etapas
    una.entra(CEMENTO, "10", costo="200")
    with libro.unidad_de_trabajo([una.insumo(ARENA)]):  # le crea su existencia, sin moverla
        pass

    assert Existencia.objects.filter(clave=ARENA).exists()
    assert libro.existencias(otra.obra) == {otra.insumo(CEMENTO).pk: D("10")}
    assert libro.costos_promedio(otra.obra) == {otra.insumo(CEMENTO).pk: D("200")}
