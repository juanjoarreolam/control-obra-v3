"""Lo comprometido del origen del pedido: apartar lo por pedir de los renglones de requisición
y de los artículos de la bolsa de un pedido recién creado, y regresarlo (rechazo, cancelación).

En el sintético el cemento gris (MAT-CEM) se pide en bultos; con «1 kilo = 0.02 bulto», 3
bultos son 150 kilos.
"""

from decimal import Decimal as D

import pytest

import archivos
from almacen import unidades
from compras import (
    bolsa,
    comparativo,
    comprometido,
    empresas,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.models import (
    ArticuloDeLaBolsa,
    EstadoDePedido,
    EstadoDeRenglon,
    EstadoDeRequisicion,
    Pedido,
    RenglonDeCotizacion,
    RenglonDePedido,
)
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 178"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def pedido(g):
    """Un pedido recién creado, todavía sin renglones."""
    return Pedido.objects.create(
        obra=g.obra,
        proveedor=proveedores.obtener_o_dar_de_alta(g.compras, "Cemex"),
        empresa=empresas.dar_de_alta(
            crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
        ),
        estado=EstadoDePedido.POR_AUTORIZAR,
        creado_por=g.compras,
    )


def _requisitar(g, clave, cantidad, unidad=None):
    """Una requisición enviada con un renglón de `cantidad` de `clave` en Muros del edificio 1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo(clave), D(cantidad), unidad=unidad, motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    return renglon


def _renglon(pedido, origen, cantidad, factor="1", unidad="bulto") -> RenglonDePedido:
    """Un renglón del pedido que pide `cantidad` (en una unidad con `factor` a la de Opus) de un
    renglón de requisición."""
    return RenglonDePedido.objects.create(
        pedido=pedido,
        renglon_de_requisicion=origen,
        descripcion=origen.insumo.descripcion,
        unidad=unidad,
        factor=D(factor),
        cantidad=D(cantidad),
        precio=D("195"),
    )


def _del_articulo(pedido, articulo, cantidad) -> RenglonDePedido:
    """Un renglón del pedido que pide `cantidad` (en su unidad) de un artículo de la bolsa."""
    return RenglonDePedido.objects.create(
        pedido=pedido,
        articulo=articulo,
        descripcion=articulo.descripcion,
        unidad=articulo.unidad,
        cantidad=D(cantidad),
        precio=D("30"),
    )


def test_apartar_parte_de_un_renglon_deja_el_resto_por_pedir(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "10")

    comprometido.apartar([_renglon(pedido, cemento, "4")])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("4"),
        D("6"),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_aparta_en_la_unidad_del_origen_lo_pedido_en_otra_unidad(g, pedido):
    """Se requisitaron 150 kilos (3 bultos) y se piden 2 bultos: se apartan 100 kilos."""
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = _requisitar(g, "MAT-CEM", "150", unidad=kilo)

    comprometido.apartar([_renglon(pedido, cemento, "2")])

    cemento.refresh_from_db()
    assert (cemento.cantidad_pedida, cemento.por_pedir, cemento.unidad) == (
        D("100"),
        D("50"),
        "kilo",
    )


def test_apartar_lo_que_falta_de_varias_requisiciones_las_deja_atendidas(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "3")
    arena = _requisitar(g, "MAT-ARE", "0.5")

    comprometido.apartar(
        [_renglon(pedido, arena, "0.5", unidad="m3"), _renglon(pedido, cemento, "3")]
    )

    for origen in (cemento, arena):
        origen.refresh_from_db()
        assert (origen.estado, origen.por_pedir) == (EstadoDeRenglon.PEDIDO, D(0))
        assert origen.requisicion.estado == EstadoDeRequisicion.ATENDIDA


def test_pedir_mas_de_lo_que_falta_se_rechaza_y_no_aparta_nada(g, pedido):
    arena = _requisitar(g, "MAT-ARE", "0.5")
    cemento = _requisitar(g, "MAT-CEM", "10")

    with pytest.raises(comprometido.ComprometidoRechazado, match="solo faltan por pedir 10 bulto"):
        comprometido.apartar(
            [_renglon(pedido, arena, "0.5", unidad="m3"), _renglon(pedido, cemento, "11")]
        )

    arena.refresh_from_db()
    assert (arena.estado, arena.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("0.5"))
    assert arena.requisicion.estado == EstadoDeRequisicion.ENVIADA


def test_lo_que_no_esta_por_pedir_no_se_aparta(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "1")
    requisiciones.cancelar_renglon(g.residente, cemento, "Ya no")

    with pytest.raises(comprometido.ComprometidoRechazado, match="no está por pedir"):
        comprometido.apartar([_renglon(pedido, cemento, "1")])


def test_un_pedido_con_renglones_de_requisicion_y_de_la_bolsa_se_aparta_en_una_llamada(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "3")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))

    comprometido.apartar(
        [
            _del_articulo(pedido, guantes, "12"),
            _renglon(pedido, cemento, "3"),
            _del_articulo(pedido, casco, "1"),
        ]
    )

    cemento.refresh_from_db()
    guantes.refresh_from_db()
    casco.refresh_from_db()
    assert (cemento.estado, cemento.requisicion.estado) == (
        EstadoDeRenglon.PEDIDO,
        EstadoDeRequisicion.ATENDIDA,
    )
    assert (guantes.estado, guantes.cantidad_pedida, guantes.por_pedir) == (
        EstadoDeRenglon.PEDIDO,
        D("12"),
        D(0),
    )
    assert (casco.estado, casco.cantidad_pedida, casco.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("1"),
        D("2"),
    )
    assert list(bolsa.por_pedir(g.obra)) == [casco]


def test_pedir_de_la_bolsa_mas_de_lo_que_falta_se_rechaza_y_no_aparta_nada(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "3")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))

    with pytest.raises(comprometido.ComprometidoRechazado, match="solo faltan por pedir 12 par"):
        comprometido.apartar([_renglon(pedido, cemento, "3"), _del_articulo(pedido, guantes, "13")])

    cemento.refresh_from_db()
    guantes.refresh_from_db()
    assert (cemento.estado, cemento.requisicion.estado) == (
        EstadoDeRenglon.POR_PEDIR,
        EstadoDeRequisicion.ENVIADA,
    )
    assert (guantes.estado, guantes.cantidad_pedida) == (EstadoDeRenglon.POR_PEDIR, D(0))


def test_un_articulo_que_no_esta_por_pedir_no_se_aparta(g, pedido):
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))
    bolsa.rechazar(g.compras, casco, "Hay cascos en el almacén")

    with pytest.raises(comprometido.ComprometidoRechazado, match="B-1 Casco no está por pedir"):
        comprometido.apartar([_del_articulo(pedido, casco, "1")])


def test_lo_comprometido_de_la_bolsa_es_el_subtotal_de_sus_articulos_en_pedidos_vigentes(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "3")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))
    comprometido.apartar([_renglon(pedido, cemento, "3"), _del_articulo(pedido, guantes, "12")])
    cancelado = Pedido.objects.create(
        obra=g.obra,
        proveedor=pedido.proveedor,
        empresa=pedido.empresa,
        estado=EstadoDePedido.CANCELADO,
        creado_por=g.compras,
    )
    _del_articulo(cancelado, casco, "1")

    # Solo los 12 pares a 30 del pedido vigente, sin IVA: ni el cemento ni el pedido cancelado.
    assert comprometido.de_la_bolsa(g.obra) == D("360.00")
    assert comprometido.de_la_bolsa_por_articulo(g.obra) == {guantes.pk: D("360.00")}


def test_lo_comprometido_por_articulo_suma_sus_renglones_y_lo_de_la_bolsa(g, pedido):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))
    comprometido.apartar(
        [
            _del_articulo(pedido, guantes, "4"),
            _del_articulo(pedido, guantes, "8"),
            _del_articulo(pedido, casco, "2"),
        ]
    )

    assert comprometido.de_la_bolsa_por_articulo(g.obra) == {
        guantes.pk: D("360.00"),
        casco.pk: D("60.00"),
    }
    assert comprometido.de_la_bolsa(g.obra) == D("420.00")


def _pedido_de(pedido, origen, cantidad, **renglon) -> RenglonDePedido:
    """Un renglón del pedido que ya apartó `cantidad` de `origen`."""
    renglon = _renglon(pedido, origen, cantidad, **renglon)
    comprometido.apartar([renglon])
    return renglon


def test_regresar_parte_de_un_renglon_lo_deja_otra_vez_por_pedir(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "10")
    renglon = _pedido_de(pedido, cemento, "10")

    comprometido.regresar([(renglon, D("4"))])

    renglon.refresh_from_db()
    cemento.refresh_from_db()
    assert (renglon.regresada, renglon.comprometida) == (D("4"), D("6"))
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("6"),
        D("4"),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_regresa_en_la_unidad_del_origen_lo_pedido_en_otra_unidad(g, pedido):
    """Se requisitaron 150 kilos y se pidieron 3 bultos; regresan 2 bultos: 100 kilos."""
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = _requisitar(g, "MAT-CEM", "150", unidad=kilo)
    renglon = _pedido_de(pedido, cemento, "3")

    comprometido.regresar([(renglon, D("2"))])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("50"),
        D("100"),
    )


def _bolsita(g):
    """1 bolsita = 0.3333333333 bulto: un factor que no convierte exacto."""
    return unidades.definir(g.compras, g.insumo("MAT-CEM"), "bolsita", D("0.3333333333"))


def test_un_resto_por_pedir_que_no_es_residuo_sigue_por_pedir(g, pedido):
    """Media millonésima de bulto ya no es «polvo»: el umbral es el del valor (1E-9)."""
    cemento = _requisitar(g, "MAT-CEM", "1")

    comprometido.apartar([_renglon(pedido, cemento, "0.9999995")])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("0.0000005"))


def test_lo_pedido_en_otra_unidad_que_cubre_lo_que_falta_salvo_un_residuo_lo_deja_pedido(g, pedido):
    """10 bolsitas son 0.1666666667 toneladas (20 bultos); de regreso serían 10.000000003
    bolsitas: el resto se mide en toneladas, donde se redondeó, y ahí es residuo."""
    cemento = _requisitar(g, "MAT-CEM", "10", unidad=_bolsita(g))

    comprometido.apartar([_renglon(pedido, cemento, "0.1666666667", "20", "tonelada")])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.PEDIDO,
        D("10"),
        D(0),
    )


def test_pedir_en_otra_unidad_mas_que_un_residuo_de_lo_que_falta_se_rechaza(g, pedido):
    """0.16666667 toneladas son 10.0000002 bolsitas: 3.3E-9 toneladas de más."""
    cemento = _requisitar(g, "MAT-CEM", "10", unidad=_bolsita(g))

    with pytest.raises(
        comprometido.ComprometidoRechazado, match="solo faltan por pedir 10 bolsita"
    ):
        comprometido.apartar([_renglon(pedido, cemento, "0.16666667", "20", "tonelada")])


def test_en_una_unidad_mas_grande_que_la_de_opus_el_residuo_no_se_afloja(g, pedido):
    """Como kilos y toneladas: 1 000 000 bultos son 1 000 toneladas de 1 000 bultos, y 0.9
    bultos de más no son residuo. El umbral es una milmillonésima de bulto por cada bulto
    convertido, medida en toneladas: 1E-6 toneladas."""
    cemento = _requisitar(g, "MAT-CEM", "1000000")

    with pytest.raises(
        comprometido.ComprometidoRechazado, match="solo faltan por pedir 1000000 bulto"
    ):
        comprometido.apartar([_renglon(pedido, cemento, "1000.0009", "1000", "tonelada")])


# La tabla de la spec #176, con los bultos del cemento en lugar de metros y toneladas.
ROLLO = ("0.6666666667", "rollo")
PIEZA = ("0.3333333333", "pieza")
CAJA = ("0.0833333333", "caja")
SACO = ("0.05", "saco")
MINUTO = ("0.0166666667", "minuto")
DE_48 = ("0.0208333333", "1/48")
DE_30_000 = ("0.0000333333", "1/30000")


@pytest.mark.parametrize(
    "falta, unidad, tecleado",
    [
        ("1000", ROLLO, "1500"),  # 1499.999999925 rollos: 7.5E-8 de más
        ("1000", PIEZA, "3000"),  # 3000.0000003 piezas: 3E-7 de menos
        ("1000", CAJA, "12000"),  # 12000.0000048 cajas: 4.8E-6 de menos
        ("10", ROLLO, "15"),
        ("1000", SACO, "20000"),  # exacto
        ("100000", ROLLO, "150000"),
        ("1000", MINUTO, "60000"),  # 59999.99988 minutos: 1.2E-4 de más
        ("1000", DE_48, "48000"),  # 48000.0000768: 7.68E-5 de menos
        ("1", DE_30_000, "30000"),  # 30000.003000003: 0.003 de menos
    ],
    ids=[
        "1 500 rollos",
        "3 000 piezas",
        "12 000 cajas",
        "15 rollos",
        "20 000 sacos",
        "grande",
        "60 000 minutos",
        "48 000 de 1/48",
        "30 000 de 1/30000",
    ],
)
def test_el_numero_redondo_en_otra_unidad_cubre_lo_que_falta(g, pedido, falta, unidad, tecleado):
    """Con un factor periódico, lo que falta en la unidad del pedido no es redondo; quien teclea
    el número redondo lo cubre: el resto es residuo frente a la cantidad del renglón."""
    factor, nombre = unidad
    cemento = _requisitar(g, "MAT-CEM", falta)

    comprometido.apartar([_renglon(pedido, cemento, tecleado, factor, nombre)])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.PEDIDO,
        D(falta),
        D(0),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.ATENDIDA
    assert comparativo.por_cotizar(g.obra) == []


def _otro_pedido(pedido) -> Pedido:
    """Otro pedido recién creado de la misma obra, proveedor y empresa."""
    return Pedido.objects.create(
        obra=pedido.obra,
        proveedor=pedido.proveedor,
        empresa=pedido.empresa,
        estado=EstadoDePedido.POR_AUTORIZAR,
        creado_por=pedido.creado_por,
    )


def test_lo_que_falta_pedido_en_otra_unidad_en_dos_pedidos_lo_deja_pedido(g, pedido):
    """1 499 rollos y después 1: el error de convertir se acumula sobre todo el renglón, así que
    el último rollo cubre lo que faltaba aunque de ese rollo sobren 7.5E-8."""
    cemento = _requisitar(g, "MAT-CEM", "1000")
    comprometido.apartar([_renglon(pedido, cemento, "1499", *ROLLO)])

    comprometido.apartar([_renglon(_otro_pedido(pedido), cemento, "1", *ROLLO)])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.PEDIDO,
        D("1000"),
        D(0),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.ATENDIDA


def test_pedir_en_otra_unidad_de_verdad_mas_de_lo_que_falta_se_rechaza(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "1000")

    with pytest.raises(
        comprometido.ComprometidoRechazado, match="solo faltan por pedir 1000 bulto"
    ):
        comprometido.apartar([_renglon(pedido, cemento, "1501", *ROLLO)])


def test_pedir_en_otra_unidad_menos_de_lo_que_falta_deja_el_resto_por_pedir(g, pedido):
    """1 400 rollos son 933.33333338 bultos."""
    cemento = _requisitar(g, "MAT-CEM", "1000")

    comprometido.apartar([_renglon(pedido, cemento, "1400", *ROLLO)])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("933.33333338"),
        D("66.66666662"),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_en_la_misma_unidad_del_origen_el_resto_no_crece_con_lo_que_falta(g, pedido):
    """Sin conversión no hay error de convertir: lo exacto cubre y cualquier resto real de más,
    aun de 1 000 bultos, se rechaza."""
    cemento = _requisitar(g, "MAT-CEM", "1000")

    with pytest.raises(
        comprometido.ComprometidoRechazado, match="solo faltan por pedir 1000 bulto"
    ):
        comprometido.apartar([_renglon(pedido, cemento, "1000.0000005")])

    comprometido.apartar([_renglon(pedido, cemento, "1000")])
    cemento.refresh_from_db()
    assert (cemento.estado, cemento.por_pedir) == (EstadoDeRenglon.PEDIDO, D(0))


def test_de_la_bolsa_el_residuo_no_crece_con_lo_que_falta(g, pedido):
    """El artículo se pide en su propia unidad, sin factor: el umbral es una milmillonésima."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("1000"))

    with pytest.raises(comprometido.ComprometidoRechazado, match="solo faltan por pedir 1000 par"):
        comprometido.apartar([_del_articulo(pedido, guantes, "1000.0000005")])

    comprometido.apartar([_del_articulo(pedido, guantes, "999.9999995")])
    guantes.refresh_from_db()
    assert (guantes.estado, guantes.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("0.0000005"))


def test_de_ida_y_vuelta_entre_unidades_regresar_todo_deja_el_origen_como_estaba(g, pedido):
    """Lo apartado en toneladas regresa en dos partes: el origen vuelve a sus 10 bolsitas por
    pedir, sin restos."""
    cemento = _requisitar(g, "MAT-CEM", "10", unidad=_bolsita(g))
    renglon = _pedido_de(pedido, cemento, "0.1666666667", factor="20", unidad="tonelada")

    comprometido.regresar([(renglon, D("0.1"))])
    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida) == (
        EstadoDeRenglon.POR_PEDIR,
        D("3.9999999994"),  # 0.1 toneladas son 6.0000000006 bolsitas
    )

    comprometido.regresar([(renglon, D("0.0666666667"))])
    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D(0),
        D("10"),
    )


@pytest.mark.parametrize(
    "falta, unidad, tecleado",
    [
        ("1000", ROLLO, "1500"),  # de regreso son 1000.00000005 bultos
        ("1000", PIEZA, "3000"),  # de regreso son 999.9999999 bultos: 1E-7 seguiría pedido
        ("1000", CAJA, "12000"),  # de regreso son 999.9999996 bultos: 4E-7 seguiría pedido
        ("100000", ROLLO, "150000"),
        ("1000", DE_48, "48000"),  # de regreso son 999.9999984 bultos: 1.6E-6 seguiría pedido
        ("1", DE_30_000, "30000"),  # de regreso son 0.999999 bultos: 1E-6 seguiría pedido
    ],
    ids=[
        "1 500 rollos",
        "3 000 piezas",
        "12 000 cajas",
        "grande",
        "48 000 de 1/48",
        "30 000 de 1/30000",
    ],
)
def test_regresar_el_numero_redondo_en_otra_unidad_deja_el_origen_como_estaba(
    g, pedido, falta, unidad, tecleado
):
    """Lo que sigue pedido se juzga frente a la cantidad del renglón: el resto de convertir de
    regreso con un factor periódico es residuo y queda en cero."""
    factor, nombre = unidad
    cemento = _requisitar(g, "MAT-CEM", falta)
    renglon = _pedido_de(pedido, cemento, tecleado, factor=factor, unidad=nombre)

    comprometido.regresar([(renglon, renglon.comprometida)])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D(0),
        D(falta),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.ENVIADA


def _cerrar_con_faltante(g, pedido, archivos_en_memoria):
    """Emite el pedido, recibe completos unos guantes de la bolsa que van en él y lo cierra con
    faltante: regresa todo lo demás."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    pares = _del_articulo(pedido, guantes, "12")
    comprometido.apartar([pares])
    pedidos.autorizar(g.direccion, pedido)
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepciones.recibir(g.compras, pedido, {pares: D("12")}, ficha_de_la_foto=subida.ficha)
    recepciones.cerrar_con_faltante(g.compras, pedido, "El proveedor ya no tiene")


@pytest.mark.parametrize("como", ["rechazar", "cancelar", "cerrar con faltante"])
def test_resolver_un_pedido_grande_en_otra_unidad_deja_el_origen_como_estaba(
    g, pedido, archivos_en_memoria, como
):
    """3 000 piezas para 1 000 bultos: lo regresado deja todo por pedir y nada pedido."""
    cemento = _requisitar(g, "MAT-CEM", "1000")
    _pedido_de(pedido, cemento, "3000", factor=PIEZA[0], unidad=PIEZA[1])

    if como == "rechazar":
        pedidos.rechazar(g.direccion, pedido, "Muy caro")
    elif como == "cancelar":
        pedidos.cancelar(g.compras, pedido, "Ya no")
    else:
        _cerrar_con_faltante(g, pedido, archivos_en_memoria)

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D(0),
        D("1000"),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.ENVIADA


@pytest.mark.parametrize(
    "unidad, partes",
    [(PIEZA, ["1000", "1000", "1000"]), (ROLLO, ["500", "500", "500"])],
    ids=["3 000 piezas", "1 500 rollos"],
)
def test_lo_devuelto_por_partes_de_un_renglon_grande_regresa_todo_a_por_pedir(
    g, pedido, unidad, partes
):
    """Como una devolución a proveedor en tres partes: cada una regresa por acumulados, ninguna
    truena y al final no queda un resto pedido fantasma."""
    factor, nombre = unidad
    cemento = _requisitar(g, "MAT-CEM", "1000")
    renglon = _pedido_de(pedido, cemento, sum(D(p) for p in partes), factor=factor, unidad=nombre)

    for parte in partes:
        comprometido.regresar([(renglon, D(parte))])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D(0),
        D("1000"),
    )


def test_regresar_la_ultima_pieza_por_acumulados_no_deja_un_resto_pedido(g, pedido):
    """De 3 000 piezas regresan 2 999 y después la última: por acumulados, esa vale 0.3333333333
    bultos y seguiría pedido 1E-7, residuo de convertir todo el renglón."""
    cemento = _requisitar(g, "MAT-CEM", "1000")
    renglon = _pedido_de(pedido, cemento, "3000", factor=PIEZA[0], unidad=PIEZA[1])

    comprometido.regresar([(renglon, D("2999"))])
    comprometido.regresar([(renglon, D("1"))])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D(0),
        D("1000"),
    )


def test_regresar_una_parte_real_de_lo_pedido_en_otra_unidad_deja_pedido_el_resto(g, pedido):
    """De 3 000 piezas regresa una: siguen pedidos 999.6666666667 bultos."""
    cemento = _requisitar(g, "MAT-CEM", "1000")
    renglon = _pedido_de(pedido, cemento, "3000", factor=PIEZA[0], unidad=PIEZA[1])

    comprometido.regresar([(renglon, D("1"))])

    cemento.refresh_from_db()
    assert (cemento.estado, cemento.cantidad_pedida, cemento.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("999.6666666667"),
        D("0.3333333333"),
    )
    assert cemento.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_de_la_bolsa_lo_que_sigue_pedido_no_se_juzga_frente_a_su_cantidad(g, pedido):
    """El artículo no convierte: media millonésima de 1 000 pares sigue pedida."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("1000"))
    pares = _del_articulo(pedido, guantes, "1000")
    comprometido.apartar([pares])

    comprometido.regresar([(pares, D("999.9999995"))])

    guantes.refresh_from_db()
    assert (guantes.estado, guantes.cantidad_pedida, guantes.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("0.0000005"),
        D("999.9999995"),
    )


def test_lo_regresado_por_partes_se_convierte_por_acumulados(g, pedido):
    """10 bolsitas son 166.66666665 kilos. 5 kilos son 0.3 bolsitas y 10 kilos 0.6000000001:
    los segundos 5 regresan 0.3000000001, no otras 0.3, y al final las partes regresan
    exactamente las 10."""
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = _requisitar(g, "MAT-CEM", "10", unidad=_bolsita(g))
    renglon = _pedido_de(pedido, cemento, "166.66666665", factor=kilo.factor, unidad="kilo")

    comprometido.regresar([(renglon, D("5"))])
    cemento.refresh_from_db()
    assert cemento.cantidad_pedida == D("9.7")

    comprometido.regresar([(renglon, D("5"))])
    cemento.refresh_from_db()
    assert cemento.cantidad_pedida == D("9.3999999999")  # convertidos sueltos: 9.4

    comprometido.regresar([(renglon, D("50")), (renglon, D("106.66666665"))])
    cemento.refresh_from_db()
    assert (cemento.cantidad_pedida, cemento.por_pedir) == (D(0), D("10"))


def test_un_lote_con_renglones_de_requisicion_y_de_la_bolsa_regresa_todo(g, pedido):
    cemento = _requisitar(g, "MAT-CEM", "3")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    renglones = [_renglon(pedido, cemento, "3"), _del_articulo(pedido, guantes, "12")]
    comprometido.apartar(renglones)

    comprometido.regresar([(r, r.comprometida) for r in renglones])

    cemento.refresh_from_db()
    guantes.refresh_from_db()
    assert (cemento.estado, cemento.por_pedir, cemento.requisicion.estado) == (
        EstadoDeRenglon.POR_PEDIR,
        D("3"),
        EstadoDeRequisicion.ENVIADA,
    )
    assert (guantes.estado, guantes.cantidad_pedida, guantes.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D(0),
        D("12"),
    )
    assert [r.comprometida for r in RenglonDePedido.objects.filter(pedido=pedido)] == [D(0), D(0)]


@pytest.mark.parametrize(
    "cantidades", [["11"], ["6", "5"], ["0"]], ids=["de más", "dos veces", "cero"]
)
def test_regresar_mas_de_lo_comprometido_es_un_invariante_roto(g, pedido, cantidades):
    """No es un rechazo para quien lo intentó (los llamadores regresan lo que sigue pedido):
    truena y no regresa nada. El mismo renglón dos veces en el lote suma."""
    cemento = _requisitar(g, "MAT-CEM", "10")
    renglon = _pedido_de(pedido, cemento, "10")

    with pytest.raises(ValueError, match="solo siguen pedidos"):
        comprometido.regresar([(renglon, D(c)) for c in cantidades])

    renglon.refresh_from_db()
    cemento.refresh_from_db()
    assert (renglon.regresada, cemento.cantidad_pedida) == (D(0), D("10"))


def test_regresar_a_un_origen_que_ya_no_esta_vivo_es_un_invariante_roto(g, pedido):
    """Un origen con algo pedido no se cancela ni se rechaza: si pasa, regresar truena."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    renglon = _del_articulo(pedido, guantes, "12")
    comprometido.apartar([renglon])
    ArticuloDeLaBolsa.objects.filter(pk=guantes.pk).update(estado=EstadoDeRenglon.CANCELADO)

    with pytest.raises(ValueError, match="ya no está vivo"):
        comprometido.regresar([(renglon, D("12"))])


# El adapter del origen del pedido


def test_un_renglon_de_requisicion_da_lo_suyo_en_su_unidad_y_su_item_es_el_insumo(g):
    """Se requisitaron 150 kilos de cemento (3 bultos, la unidad de Opus)."""
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = _requisitar(g, "MAT-CEM", "150", unidad=kilo)

    adapter = comprometido.origen_del_pedido(cemento)

    assert (adapter.fila, adapter.clave, adapter.obra_id, adapter.descripcion) == (
        cemento,
        f"r{cemento.pk}",
        g.obra.pk,
        "Cemento gris",
    )
    assert (adapter.unidad, adapter.factor, adapter.por_pedir) == ("kilo", D("0.02"), D("150"))
    assert (adapter.item, adapter.insumo_id, adapter.unidad_de_opus) == (
        g.insumo("MAT-CEM"),
        g.insumo("MAT-CEM").pk,
        "bulto",
    )
    assert not adapter.compromete_la_bolsa
    assert adapter.entra_al_almacen
    assert adapter.referencia == f"R-1 · {cemento.cargado_a} · faltan 150 kilo"
    assert adapter.factor_en_el_pedido(D("0.05")) == D("0.05")


def test_un_articulo_de_la_bolsa_da_lo_suyo_sin_factor_y_es_su_propio_item(g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))

    adapter = comprometido.origen_del_pedido(guantes)

    assert (adapter.fila, adapter.clave, adapter.obra_id, adapter.descripcion) == (
        guantes,
        f"a{guantes.pk}",
        g.obra.pk,
        "Guantes de carnaza",
    )
    assert (adapter.unidad, adapter.factor, adapter.por_pedir) == ("par", None, D("12"))
    assert (adapter.item, adapter.insumo_id, adapter.unidad_de_opus) == (guantes, None, "par")
    assert adapter.compromete_la_bolsa
    assert not adapter.entra_al_almacen
    assert adapter.referencia == "B-1 · bolsa de la obra"
    assert adapter.factor_en_el_pedido(D("1")) is None


def test_lo_por_pedir_de_un_origen_en_otra_unidad(g):
    """150 kilos por pedir son 3 bultos (factor 1) o 1.5 bultos de a dos (factor 2); en la bolsa
    no hay otra unidad."""
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = comprometido.origen_del_pedido(_requisitar(g, "MAT-CEM", "150", unidad=kilo))
    guantes = comprometido.origen_del_pedido(
        bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    )

    en_bultos, de_a_dos = unidades.OPUS, unidades.Unidad("bulto de a dos", D("2"))
    assert (cemento.por_pedir_en(en_bultos), cemento.por_pedir_en(de_a_dos)) == (D("3"), D("1.5"))

    assert guantes.por_pedir_en(None) == D("12")


# El item del comparativo


def test_el_item_de_un_insumo_va_en_la_unidad_de_opus_con_su_costo(g):
    """Lo que se cotiza de un renglón de requisición: el cemento, a 200 el bulto en Opus."""
    cemento = g.insumo("MAT-CEM")

    item = comprometido.item(cemento)

    assert (item.fila, item.unidad, item.factor, item.costo) == (cemento, "bulto", D("1"), D("200"))
    assert item.llave == {"insumo": cemento}
    assert not item.es_de_la_bolsa


def test_el_item_de_un_insumo_compara_costo_y_precios_en_la_unidad_del_comparativo(g):
    """El comparativo va en kilos (50 por bulto): el costo de Opus es 4 el kilo, y un precio de
    190 el bulto es 3.8 el kilo."""
    cemento = comprometido.item(g.insumo("MAT-CEM"))
    en_kilos = cemento.en("kilo", D("0.02"))
    cotizado = RenglonDeCotizacion(precio=D("190"), unidad="bulto", factor=D("1"))

    assert en_kilos == unidades.Unidad("kilo", D("0.02"))
    assert cemento.costo_en(en_kilos) == D("4")
    assert cemento.precio_en(cotizado, en_kilos) == D("3.8")


def test_el_item_de_un_articulo_de_la_bolsa_va_en_su_unidad_sin_costo_de_opus(g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))

    item = comprometido.item(comprometido.origen_del_pedido(guantes).item)

    assert (item.fila, item.unidad, item.factor, item.costo) == (guantes, "par", None, None)
    assert item.llave == {"articulo": guantes}
    assert item.es_de_la_bolsa
    cotizado = RenglonDeCotizacion(precio=D("30"), unidad="par", factor=None)
    assert (item.en("par", None), item.costo_en(None)) == (None, None)
    assert item.precio_en(cotizado, None) == D("30")
