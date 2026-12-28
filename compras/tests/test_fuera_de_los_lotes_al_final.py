"""Lo que va a una partida fuera de los lotes se surte al final de su presupuesto (ticket #733,
ADR 0027): después de todos sus lotes, también de los retirados. Así se pide, se recibe y se
lista, y en una devolución se le resta primero. Lo de un presupuesto sin lotes conserva su lugar.

Caso: Arboleda tras la versión que sube «Cimentación» del Edificio 1 arriba de los lotes
(`cimentacion_fuera_de_los_lotes`). R-1, enviada después, pide cemento 3 bultos en la
Cimentación de fuera, 2 en Muros E1 y 1 en Cimentación E2, capturados al revés del árbol. Cemex
cotiza el cemento a $195 el bulto. El orden del reparto del cemento es Muros E1 2, Cimentación
E2 1, fuera 3.
"""

from decimal import Decimal as D

import pytest

from compras import (
    cotizaciones,
    empresas,
    pedidos,
    proveedores,
    recepciones,
    reparto,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.insumo_del_pedido import insumos_del_pedido
from compras.models import Pedido, RenglonDeRequisicion
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests import test_recepcion_y_devolucion_por_insumo as devolver
from compras.tests import test_recibir_por_insumo as recibir
from compras.tests import test_requisicion_enviada_por_insumo as por_insumo
from compras.tests.utiles import arboleda, clave_en_el_pedido_nuevo, requisitar
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    cimentacion_fuera_de_los_lotes,
    de_otro_archivo,
    muros_del_3_en_el_edificio_4,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    """Arboleda con la Cimentación del Edificio 1 ya fuera de los lotes (`g.fuera`)."""
    g = arboleda()
    g.fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    return g


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


def _cotizar(g, cemex):
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])


@pytest.fixture
def r1(g, cemex):
    """R-1, enviada: cemento 1 bulto en Cimentación E2, 2 en Muros E1 y 3 en la de fuera, en ese
    orden; Cemex cotiza el cemento."""
    requisicion = por_insumo._r1_con_la_de_fuera(g, g.fuera)
    _cotizar(g, cemex)
    return requisicion


def _nombres(g, *otras) -> dict[int, str]:
    """{pk de la partida: cómo se nombra en los casos}."""
    nombres = {
        g.fuera.pk: "fuera",
        g.muros(1).pk: "Muros E1",
        g.cimentacion(2).pk: "Cimentación E2",
    }
    nombres.update(otras)
    return nombres


def _por_partida(g, cantidades: dict, *otras) -> dict[str, D]:
    """{renglón de requisición: cantidad} leído por el nombre de su partida en los casos."""
    nombres = _nombres(g, *otras)
    return {nombres[r.partida_id]: cantidad for r, cantidad in cantidades.items()}


def _por_pedir(g, *otras) -> dict[str, D]:
    """Lo que queda por pedir del cemento en cada partida."""
    renglones = RenglonDeRequisicion.objects.filter(insumo=g.insumo("MAT-CEM"))
    return _por_partida(g, {r: r.por_pedir for r in renglones}, *otras)


def _pedir(client, g, cemex, robledo, total: str) -> Pedido:
    """Compras escribe `total` en el total del cemento del pedido nuevo a Cemex y lo crea."""
    client.force_login(g.compras)
    url = nuevo._url(g, cemex)
    cemento = clave_en_el_pedido_nuevo(g.insumo("MAT-CEM"))
    respuesta = client.post(url, nuevo._envio(client, url, robledo, **{f"total-{cemento}": total}))
    assert respuesta.status_code == 302, respuesta.text
    return Pedido.objects.get()


def _en_el_pedido(g, pedido, *otras) -> dict[str, D]:
    return _por_partida(
        g, {r.renglon_de_requisicion: r.cantidad for r in pedido.renglones.all()}, *otras
    )


# Al pedir menos de lo requisitado, lo de fuera de los lotes se pide al final de su presupuesto.


def test_el_orden_del_reparto_pone_lo_de_fuera_de_los_lotes_al_final(g, cemex, r1):
    """El orden y el reparto, directos: los renglones del insumo del pedido y 4 repartidos."""
    [cemento] = insumos_del_pedido(pedidos.propuesta(g.obra, cemex))
    nombre = _nombres(g)

    repartido = reparto.en_orden(D("4"), [(r, r.cantidad) for r in cemento.renglones])

    assert [nombre[r.origen.partida_id] for r in cemento.renglones] == [
        "Muros E1",
        "Cimentación E2",
        "fuera",
    ]
    assert [(nombre[r.origen.partida_id], toca) for r, toca in repartido] == [
        ("Muros E1", D("2")),
        ("Cimentación E2", D("1")),
        ("fuera", D("1")),
    ]


@pytest.mark.parametrize(
    ("total", "pedido", "por_pedir"),
    [
        (
            "4",
            {"Muros E1": D("2"), "Cimentación E2": D("1"), "fuera": D("1")},
            {"Muros E1": D("0"), "Cimentación E2": D("0"), "fuera": D("2")},
        ),
        (
            "3",
            {"Muros E1": D("2"), "Cimentación E2": D("1")},
            {"Muros E1": D("0"), "Cimentación E2": D("0"), "fuera": D("3")},
        ),
        (
            "6",
            {"Muros E1": D("2"), "Cimentación E2": D("1"), "fuera": D("3")},
            {"Muros E1": D("0"), "Cimentación E2": D("0"), "fuera": D("0")},
        ),
    ],
)
def test_el_pedido_nuevo_pide_al_final_lo_de_fuera_de_los_lotes(
    client, g, cemex, robledo, r1, total, pedido, por_pedir
):
    creado = _pedir(client, g, cemex, robledo, total)

    assert _en_el_pedido(g, creado) == pedido
    assert _por_pedir(g) == por_pedir


# Lo recibido se acredita con lo de fuera de los lotes al final, y lo devuelto se le resta primero.


@pytest.fixture
def pedido(g, cemex, robledo, r1):
    """El pedido a Cemex de los 6 bultos."""
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _recibido(g, pedido) -> dict[str, D]:
    """Lo recibido de cada renglón del cemento del pedido, menos lo devuelto (0 si nada)."""
    llegado = recepciones.recibido(pedido)
    return _por_partida(
        g, {r.renglon_de_requisicion: llegado.get(r.pk, D(0)) for r in pedido.renglones.all()}
    )


def _acreditado(g, recepcion) -> dict[str, D]:
    """Lo acreditado en la recepción a cada partida (solo las que llevan algo)."""
    return _por_partida(
        g,
        {
            r.renglon.renglon_de_requisicion: r.cantidad
            for r in recepcion.renglones.select_related("renglon__renglon_de_requisicion")
            if r.cantidad
        },
    )


@pytest.mark.parametrize(
    ("llegan", "confirma", "acreditado"),
    [
        ("4", [], {"Muros E1": D("2"), "Cimentación E2": D("1"), "fuera": D("1")}),
        # Más de lo que falta: se confirma.
        ("8", ["Cemento gris"], {"Muros E1": D("2"), "Cimentación E2": D("1"), "fuera": D("5")}),
    ],
)
def test_lo_recibido_se_acredita_con_lo_de_fuera_de_los_lotes_al_final(
    client, g, almacenista, pedido, archivos_en_memoria, llegan, confirma, acreditado
):
    client.force_login(almacenista)

    recepcion = recibir._recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": llegan}, confirma=confirma
    )

    assert _acreditado(g, recepcion) == acreditado


def test_lo_devuelto_se_le_resta_primero_a_lo_de_fuera_de_los_lotes(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    recepcion = recibir._recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "6"})
    assert _por_pedir(g) == {"Muros E1": D("0"), "Cimentación E2": D("0"), "fuera": D("0")}

    assert devolver._devolver(client, recepcion, {"Cemento gris": "2"}).status_code == 302

    assert _recibido(g, pedido) == {"Muros E1": D("2"), "Cimentación E2": D("1"), "fuera": D("1")}
    assert _por_pedir(g) == {"Muros E1": D("0"), "Cimentación E2": D("0"), "fuera": D("2")}

    assert devolver._devolver(client, recepcion, {"Cemento gris": "2"}).status_code == 302

    assert _recibido(g, pedido) == {"Muros E1": D("2"), "Cimentación E2": D("0"), "fuera": D("0")}
    assert _por_pedir(g) == {"Muros E1": D("0"), "Cimentación E2": D("1"), "fuera": D("3")}


def test_la_requisicion_mas_antigua_sigue_primero(client, g, cemex, robledo):
    """Control: R-1 pide solo los 3 de la de fuera y R-2, después, 2 en Muros E1."""
    requisitar(g, (g.fuera, "MAT-CEM", "3"))
    requisitar(g, (g.muros(1), "MAT-CEM", "2"))
    _cotizar(g, cemex)

    creado = _pedir(client, g, cemex, robledo, "4")

    origen = {r.pk: r.renglon_de_requisicion for r in creado.renglones.all()}
    en_el_pedido = {
        (origen[r.pk].requisicion.folio, origen[r.pk].partida_id): r.cantidad
        for r in creado.renglones.all()
    }
    assert en_el_pedido == {("R-1", g.fuera.pk): D("3"), ("R-2", g.muros(1).pk): D("1")}


# La requisición por insumo lista «Fuera de los lotes» al final de su presupuesto.


def _tabla_de_lotes(client, g, requisicion) -> list[tuple[str, str]]:
    client.force_login(g.compras)
    html = por_insumo._pantalla(client, requisicion, insumo=g.insumo("MAT-CEM").pk)
    return por_insumo._nombres_y_cantidades(html)


def test_la_tabla_de_lotes_lista_fuera_de_los_lotes_al_final(client, g, r1):
    client.force_login(g.compras)
    html = por_insumo._pantalla(client, r1, insumo=g.insumo("MAT-CEM").pk)

    assert por_insumo._nombres_y_cantidades(html) == [
        ("Todos los lotes 3", "6 bulto"),
        ("Entrega de Edificio 1", "2 bulto"),
        ("Entrega de Edificio 2", "1 bulto"),
        ("Fuera de los lotes", "3 bulto"),
    ]
    assert "Arboleda sintético" not in texto(elemento(html, "[data-lotes]"))


def test_fuera_de_los_lotes_va_despues_del_lote_retirado(client, g):
    """Enviada tras la versión: cemento 3 en la de fuera, 2 en Muros E3 y 1 en Muros E1. Después,
    una versión retira el lote del Edificio 3 y regresa la Cimentación del 1 a su lote: lo enviado
    sin lote sigue «Fuera de los lotes», al final, aunque su partida ya tenga lote."""
    requisicion = por_insumo._cemento_en(g, g.fuera, g.muros(3), g.muros(1))
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())
    g.fuera.refresh_from_db()
    assert g.fuera.lote_id is not None

    assert _tabla_de_lotes(client, g, requisicion) == [
        ("Todos los lotes 3", "6 bulto"),
        ("Entrega de Edificio 1", "1 bulto"),
        ("Entrega de Edificio 3 · retirado", "2 bulto"),
        ("Fuera de los lotes", "3 bulto"),
    ]


def _calle_de_la_urbanizacion(g):
    """La «Urbanización sintética» en la misma obra, con su partida del renglón 20."""
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo()).presupuesto
    control = crear_usuario("control-de-la-urbanizacion")
    asignar(control, "control-de-obra", g.obra)
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 20)], {})
    (calle,) = vigente.partidas(urbanizacion)
    return calle


def test_fuera_de_los_lotes_va_al_final_de_su_presupuesto_antes_del_siguiente(
    client, g, cemex, robledo
):
    calle = _calle_de_la_urbanizacion(g)
    requisicion = por_insumo._r1_con_la_de_fuera(g, g.fuera, otra=calle)
    _cotizar(g, cemex)

    tabla = _tabla_de_lotes(client, g, requisicion)
    creado = _pedir(client, g, cemex, robledo, "4")

    assert tabla == [
        ("Todos los lotes 3", "6 bulto"),
        ("Entrega de Edificio 1", "2 bulto"),
        ("Fuera de los lotes", "3 bulto"),
        ("Urbanización sintética", "1 bulto"),
    ]
    assert _en_el_pedido(g, creado, (calle.pk, "urbanización")) == {
        "Muros E1": D("2"),
        "fuera": D("2"),
    }
    assert _por_pedir(g, (calle.pk, "urbanización")) == {
        "Muros E1": D("0"),
        "fuera": D("1"),
        "urbanización": D("1"),
    }


# Sin nada fuera de los lotes, el orden es el de hoy. El caso base de la spec #667 lo vigilan
# test_reparto_en_orden.py (pide 7: E1 4, E2 3, E3 0), test_total_del_insumo.py (lo mismo por el
# pedido nuevo) y test_recepcion_y_devolucion_por_insumo.py (devuelve 7: E3 5, E2 2, E1 0).


def test_en_una_obra_sin_lotes_el_orden_es_el_del_arbol(client, robledo):
    """La urbanización: las partidas son los edificios. Cemento 2 en el Edificio 1, 3 en el 2 y 1
    en el 3; compras pide 4."""
    g = arboleda(nivel_de_lotificacion=None)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    edificio = {1: partida_de_opus(20), 2: partida_de_opus(10), 3: partida_de_opus(30)}
    requisicion = requisiciones.crear(g.residente, g.obra)
    for n, cantidad in ((3, "1"), (2, "3"), (1, "2")):
        requisiciones.agregar(
            requisicion, [edificio[n]], g.insumo("MAT-CEM"), D(cantidad), motivo="Prueba"
        )
    requisiciones.enviar(g.residente, requisicion)
    _cotizar(g, cemex)

    tabla = _tabla_de_lotes(client, g, requisicion)
    creado = _pedir(client, g, cemex, robledo, "4")

    assert tabla == [("Todos los lotes 1", "6 bulto"), ("Arboleda sintético", "6 bulto")]
    pedido_de = {r.renglon_de_requisicion.partida_id: r.cantidad for r in creado.renglones.all()}
    assert pedido_de == {edificio[1].pk: D("2"), edificio[2].pk: D("2")}
    assert {r.partida_id: r.por_pedir for r in requisicion.renglones.all()} == {
        edificio[1].pk: D("0"),
        edificio[2].pk: D("1"),
        edificio[3].pk: D("1"),
    }
