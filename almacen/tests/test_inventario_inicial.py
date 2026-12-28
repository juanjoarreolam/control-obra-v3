"""Inventario inicial: el conteo físico con el que una obra en curso fija sus existencias una sola
vez. El faltante contra lo registrado es consumo previo al conteo (a la obra, sin partida); el
sobrante entra al precio de las compras previas o, si no las hay, al costo de Opus. Se autoriza
como el conteo físico (`hacer_inventario_inicial` lo termina y lo autoriza Dirección). Desde
entonces toda salida se registra: un faltante ya pide un ajuste autorizado.

El precio de las compras previas lo da `compras` (arriba): aquí se sustituye con
`precios_previos`.
"""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from almacen import conteos, libro
from almacen.models import EstadoDeAjuste, EstadoDeConteo
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_libro import _insumo
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def precios_previos():
    """Doble del precio de las compras previas por insumo ({pk del insumo: precio})."""
    precios = {}
    anterior = conteos.registrar_precios_previos(lambda obra: precios)
    yield precios
    conteos.registrar_precios_previos(anterior)


def _contar(conteo, cantidades: dict):
    for insumo, cantidad in cantidades.items():
        renglon = conteo.renglones.get(insumo=insumo)
        conteos.contar(renglon.conteo.creado_por, renglon, D(cantidad))


def test_50_registrados_y_30_contados_son_20_de_consumo_previo_sin_partida(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100")

    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(conteo, {cemento: "30"})
    hacer_inventario_inicial(almacenista, conteo)

    assert libro.existencias(arboleda) == {cemento.pk: D("30")}
    consumo = conteo.ajustes.get()
    assert (consumo.en_mas, consumo.cantidad_en_opus) == (False, D("20"))
    (salida,) = libro.del_origen(consumo)
    assert (salida.cantidad, salida.partida, salida.costo_unitario) == (D("20"), None, D("4100"))


def test_al_autorizarse_fija_la_fecha_del_conteo(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "50")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(conteo, {cemento: "30"})

    hacer_inventario_inicial(almacenista, conteo)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.AUTORIZADO
    assert conteo.resuelto_en is not None and conteo.resuelto_por == direccion_de(arboleda)
    assert {a.estado for a in conteo.ajustes.all()} == {EstadoDeAjuste.AUTORIZADO}
    assert conteos.inventario_inicial(arboleda) == conteo


def test_el_sobrante_entra_al_precio_de_las_compras_previas(arboleda, almacenista, precios_previos):
    arena = _insumo(arboleda, "MAT-ARE", unidad="m3")
    precios_previos[arena.pk] = D("350.123456789012")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.agregar(conteo.creado_por, conteo, arena)
    _contar(conteo, {arena: "8"})

    hacer_inventario_inicial(almacenista, conteo)

    (entrada,) = libro.del_origen(conteo.ajustes.get())
    assert (entrada.cantidad, entrada.costo_unitario, entrada.partida) == (
        D("8"),
        D("350.1234567890"),
        None,
    )


def test_un_insumo_contado_sin_compras_previas_entra_al_costo_de_opus(
    arboleda, almacenista, precios_previos
):
    # Ni lo recibido (otro costo promedio) ni las compras previas de otro insumo cuentan.
    cemento = _con_existencia(arboleda, almacenista, "10", "5000")
    precios_previos[_insumo(arboleda, "MAT-ARE").pk] = D("350")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(conteo, {cemento: "12"})

    hacer_inventario_inicial(almacenista, conteo)

    (entrada,) = libro.del_origen(conteo.ajustes.get())
    assert (entrada.cantidad, entrada.costo_unitario) == (D("2"), cemento.costo)
    assert libro.existencia(cemento) == D("12")


def test_lista_todos_los_insumos_con_existencia_y_se_le_agregan_otros(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "50", clave="MAT-CEM")
    varilla = _con_existencia(arboleda, almacenista, "2", clave="MAT-VAR")
    arena = _insumo(arboleda, "MAT-ARE")

    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.agregar(conteo.creado_por, conteo, arena)

    assert conteo.inicial
    assert set(conteo.renglones.values_list("insumo", flat=True)) == {
        cemento.pk,
        varilla.pk,
        arena.pk,
    }


def test_no_se_cierra_con_renglones_vacios(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "50", clave="MAT-CEM")
    _con_existencia(arboleda, almacenista, "2", clave="MAT-VAR")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(conteo, {cemento: "30"})

    with pytest.raises(conteos.ConteoRechazado, match=r"Falta contar: Insumo MAT-VAR \(0 si"):
        conteos.terminar(almacenista, conteo)

    assert conteo.estado == EstadoDeConteo.CAPTURANDO
    assert libro.existencia(cemento) == D("50")


def test_una_sola_vez_por_obra(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "50")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(conteo, {cemento: "30"})
    hacer_inventario_inicial(almacenista, conteo)

    with pytest.raises(conteos.ConteoRechazado, match="ya tiene su inventario inicial"):
        conteos.crear_inventario_inicial(almacenista, arboleda)


def test_descartado_mientras_se_captura_se_puede_volver_a_abrir(arboleda, almacenista):
    _con_existencia(arboleda, almacenista, "50")
    conteos.descartar(conteos.crear_inventario_inicial(almacenista, arboleda))

    assert conteos.inventario_inicial(arboleda) is None
    assert conteos.crear_inventario_inicial(almacenista, arboleda).inicial


def test_no_se_abre_con_otro_conteo_fisico_abierto(arboleda, almacenista):
    _con_existencia(arboleda, almacenista, "50")
    conteos.crear(almacenista, arboleda, todos=True)

    with pytest.raises(conteos.ConteoRechazado, match="conteo físico abierto"):
        conteos.crear_inventario_inicial(almacenista, arboleda)


def test_desde_entonces_un_faltante_ya_no_es_consumo_previo_sino_un_ajuste_por_autorizar(
    arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "50")
    inicial = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(inicial, {cemento: "30"})
    hacer_inventario_inicial(almacenista, inicial)

    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "28"})
    conteos.terminar(almacenista, conteo)

    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert conteo.ajustes.get().estado == EstadoDeAjuste.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("30")


def test_se_nombra_como_inventario_inicial(arboleda, almacenista):
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)

    assert str(conteo).startswith("inventario inicial del ")


def test_queda_en_el_historial_con_su_importe_neto(arboleda, almacenista, precios_previos):
    from cuentas.models import Cambio

    cemento = _con_existencia(arboleda, almacenista, "50", "100")
    arena = _insumo(arboleda, "MAT-ARE", unidad="m3")
    precios_previos[arena.pk] = D("300")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.agregar(conteo.creado_por, conteo, arena)
    _contar(conteo, {cemento: "30", arena: "4"})

    hacer_inventario_inicial(almacenista, conteo)

    cambio = Cambio.objects.get(quien=direccion_de(arboleda), detalle__conteo=conteo.pk)
    assert cambio.descripcion == f"Autorizó el {conteo} de {arboleda} (2 diferencias)."
    assert cambio.detalle["importe"] == "-800.00"  # -20 × 100 + 4 × 300


def test_un_inventario_cerrado_antes_de_la_medianoche_lleva_la_fecha_local(
    arboleda, almacenista, time_machine
):
    cemento = _con_existencia(arboleda, almacenista, "50", "100")
    # 23:30 del 15 de octubre en la Ciudad de México: en UTC ya es el 16.
    time_machine.move_to(datetime(2026, 10, 16, 5, 30, tzinfo=UTC), tick=False)

    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(conteo, {cemento: "30"})
    hacer_inventario_inicial(almacenista, conteo)

    assert str(conteo) == "inventario inicial del 15/10/2026"
    with pytest.raises(conteos.ConteoRechazado, match=r"inventario inicial, del 15/10/2026:"):
        conteos.crear_inventario_inicial(almacenista, arboleda)
