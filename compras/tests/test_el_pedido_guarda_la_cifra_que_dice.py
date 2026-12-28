"""El pedido guarda la cifra que dice: al pasar lo por pedir a la unidad de la cotización se queda
con el número más corto que dice lo mismo, si la diferencia es solo el resto de convertir
(`almacen.unidades.Cantidad.lo_mas_corto_en`). Así, lo que sigue (el pedido nuevo, Recibir, lo
directo al frente) compara contra la cifra que se ve.

El piso cerámico va en M2 con «1 M2 = 6 PZA» (10 M2 son 59.999999988 PZA) y la varilla en TON con
«1 TON = 148.8 PZA» (5 TON son 744.0000008333 PZA)."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from almacen import unidades
from almacen.unidades import al_reves
from compras import cotizaciones, pedidos, recepciones
from compras.cotizaciones import Precio
from compras.forms_pedidos import SIN_MOTIVO_DEL_EXCEDENTE
from compras.models import EstadoDePedido, EstadoDeRenglon, Pedido, RenglonDeRequisicion
from compras.tests import test_directo_al_frente_por_insumo as directo
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests import test_recibir_por_insumo as por_insumo
from compras.tests.utiles import (
    cantidad_en_el_pedido_nuevo,
    clave_en_el_pedido_nuevo,
    requisitar,
)
from obras import avisos
from presupuesto.models import Insumo

pytestmark = pytest.mark.django_db

g, robledo, cemex, almacenista = nuevo.g, nuevo.robledo, nuevo.cemex, por_insumo.almacenista

PISO, VARILLA = "Piso cerámico", "Varilla corrugada"


def _por_pedir(g, proveedor, descripcion, unidad, lotes, *, factor, nombre="PZA"):
    """El insumo `descripcion` en `unidad`, con `lotes` (la cantidad de Muros de cada edificio)
    requisitados y cotizados por `proveedor` a $2 en `nombre`, de `factor`. Da sus renglones de
    requisición."""
    insumo = Insumo.objects.create(
        obra=g.obra,
        clave="MAT-NUEVO",
        descripcion=descripcion,
        unidad=unidad,
        tipo=g.insumo("MAT-CEM").tipo,
        naturaleza=g.insumo("MAT-CEM").naturaleza,
        costo=D("300"),
    )
    de_compra = unidades.definir(g.compras, insumo, nombre, factor)
    requisitar(g, *((g.muros(i), insumo.clave, c) for i, c in enumerate(lotes, start=1)))
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(insumo, D("2"), de_compra)])
    return list(RenglonDeRequisicion.objects.filter(insumo=insumo).order_by("pk"))


def _piso(g, proveedor, *lotes, por_m2="6"):
    return _por_pedir(g, proveedor, PISO, "M2", lotes or ["10"], factor=al_reves(D(por_m2)))


def _varilla(g, proveedor):
    return _por_pedir(g, proveedor, VARILLA, "TON", ["5"], factor=al_reves(D("148.8")))


def _propuestas(g, proveedor) -> list[D]:
    return [r.cantidad for r in pedidos.propuesta(g.obra, proveedor)]


def _pedir(client, g, proveedor, empresa, **cambios):
    """Compras manda el pedido nuevo como abre la pantalla, con `cambios` encima."""
    client.force_login(g.compras)
    url = nuevo._url(g, proveedor)
    return client.post(url, nuevo._envio(client, url, empresa, **cambios))


def _pedido_sin_tocar(client, g, proveedor, empresa) -> Pedido:
    respuesta = _pedir(client, g, proveedor, empresa)
    assert respuesta.status_code == 302, respuesta.text
    pedido = Pedido.objects.get()
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def _avisos_de_mas(g) -> list[str]:
    return [r.aviso.texto for r in avisos.bandeja(g.compras) if "más de lo pedido" in r.aviso.texto]


# Lo que propone el pedido.


@pytest.mark.parametrize(("por_m2", "piezas"), [("6", "60"), ("24", "240")])
def test_10_m2_de_piso_se_proponen_en_piezas_cerradas(g, cemex, por_m2, piezas):
    _piso(g, cemex, por_m2=por_m2)

    assert _propuestas(g, cemex) == [D(piezas)]


def test_5_ton_de_varilla_se_proponen_en_744_piezas(g, cemex):
    _varilla(g, cemex)

    assert _propuestas(g, cemex) == [D("744")]


def test_200_bulto_en_rollo_de_7_son_una_fraccion_de_verdad_y_se_quedan_igual(g, cemex):
    _por_pedir(g, cemex, "Malla", "bulto", ["200"], factor=D("7"), nombre="rollo")

    assert _propuestas(g, cemex) == [D("28.5714285714")]


def test_lo_que_queda_por_pedir_tras_un_pedido_en_parte_tambien_es_la_cifra_que_dice(
    g, cemex, robledo
):
    """Pedidas 59 de 60, faltan 0.1666666647 M2, que serían 0.999999988 PZA: el resto se juzga
    frente a todo el renglón de requisición, como al apartar."""
    _piso(g, cemex)
    (renglon,) = pedidos.propuesta(g.obra, cemex)
    pedidos.crear(g.compras, g.obra, cemex, robledo, [replace(renglon, cantidad=D("59"))])

    assert _propuestas(g, cemex) == [D("1")]


# El pedido nuevo sin tocar la cantidad propuesta, y lo que se recibe de él.


@pytest.mark.parametrize(
    ("llegan", "estado"), [("744", EstadoDePedido.CERRADO), ("743", EstadoDePedido.EMITIDO)]
)
def test_al_llegar_las_744_piezas_que_dice_el_pedido_queda_recibido_completo(
    client, g, cemex, robledo, almacenista, archivos_en_memoria, llegan, estado
):
    (origen,) = _varilla(g, cemex)
    pedido = _pedido_sin_tocar(client, g, cemex, robledo)
    assert pedido.renglones.get().cantidad == D("744")
    origen.refresh_from_db()
    assert (origen.estado, origen.por_pedir) == (EstadoDeRenglon.PEDIDO, D("0"))

    client.force_login(almacenista)
    directo._recibir(client, pedido, archivos_en_memoria, {VARILLA: llegan})

    pedido.refresh_from_db()
    assert pedido.estado == estado


@pytest.mark.parametrize(("llegan", "avisa"), [("60", False), ("61", True)])
def test_recibir_las_60_piezas_que_dice_el_pedido_no_avisa_que_llego_de_mas(
    client, g, cemex, robledo, almacenista, archivos_en_memoria, llegan, avisa
):
    _piso(g, cemex)
    pedido = _pedido_sin_tocar(client, g, cemex, robledo)

    client.force_login(almacenista)
    confirma = [PISO] if avisa else []  # sin confirmar, solo entra lo que no pasa de lo que falta
    directo._recibir(client, pedido, archivos_en_memoria, {PISO: llegan}, confirma=confirma)

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    assert bool(_avisos_de_mas(g)) is avisa


@pytest.mark.parametrize(("llegan", "se_registra"), [("60", True), ("59", False)])
def test_60_piezas_de_dos_lotes_llegan_directo_al_frente(
    client, g, cemex, robledo, almacenista, archivos_en_memoria, llegan, se_registra
):
    """Dos lotes de 5 M2: 30 PZA cada uno, y llega justo lo que falta. Control: 59, no."""
    _piso(g, cemex, "5", "5")
    pedido = _pedido_sin_tocar(client, g, cemex, robledo)

    client.force_login(almacenista)
    respuesta = directo._enviar(client, pedido, archivos_en_memoria, {PISO: llegan}, directo=[PISO])

    assert (respuesta.status_code == 302) is se_registra
    recibidas = [
        r.cantidad for recepcion in pedido.recepciones.all() for r in recepcion.renglones.all()
    ]
    assert recibidas == ([D("30"), D("30")] if se_registra else [])


# Escribir la cifra redonda en el pedido nuevo.


def test_escribir_60_en_el_campo_y_en_el_total_no_rebasa_ni_pide_motivo(client, g, cemex, robledo):
    (origen,) = _piso(g, cemex)
    total = f"total-{clave_en_el_pedido_nuevo(origen.insumo)}"

    respuesta = _pedir(
        client, g, cemex, robledo, **{cantidad_en_el_pedido_nuevo(origen): "60", total: "60"}
    )

    assert respuesta.status_code == 302
    renglon = Pedido.objects.get().renglones.get()
    assert (renglon.cantidad, renglon.excedente) == (D("60"), D("0"))


def test_escribir_61_si_rebasa_en_el_campo_y_en_el_total_si_pide_motivo(client, g, cemex, robledo):
    (origen,) = _piso(g, cemex)
    campo = cantidad_en_el_pedido_nuevo(origen)
    clave = clave_en_el_pedido_nuevo(origen.insumo)

    en_el_campo = _pedir(client, g, cemex, robledo, **{campo: "61"})
    en_el_total = _pedir(client, g, cemex, robledo, **{f"total-{clave}": "61"})

    [error] = en_el_campo.context["form"].errors[campo]
    assert error.startswith("Rebasa lo por pedir: 60 PZA")
    assert en_el_total.context["form"].errors == {f"motivo-{clave}": [SIN_MOTIVO_DEL_EXCEDENTE]}
    assert not Pedido.objects.exists()


# Un pedido de antes, con la cifra cruda, que se cierra con faltante.


@pytest.mark.parametrize(
    ("llegan", "estado", "vuelven"),
    [("744", EstadoDeRenglon.PEDIDO, []), ("740", EstadoDeRenglon.POR_PEDIR, [D("4")])],
)
def test_al_cerrar_con_faltante_un_pedido_viejo_el_resto_de_convertir_no_vuelve_a_por_pedir(
    client, g, cemex, robledo, almacenista, archivos_en_memoria, llegan, estado, vuelven
):
    (origen,) = _varilla(g, cemex)
    (renglon,) = pedidos.propuesta(g.obra, cemex)
    viejo = pedidos.crear(
        g.compras, g.obra, cemex, robledo, [replace(renglon, cantidad=D("744.0000008333"))]
    )
    client.force_login(almacenista)
    directo._recibir(client, viejo, archivos_en_memoria, {VARILLA: llegan})
    viejo.refresh_from_db()
    assert viejo.estado == EstadoDePedido.EMITIDO

    recepciones.cerrar_con_faltante(g.compras, viejo)

    origen.refresh_from_db()
    assert origen.estado == estado
    assert (origen.por_pedir == 0) is (not vuelven)
    assert _propuestas(g, cemex) == vuelven
