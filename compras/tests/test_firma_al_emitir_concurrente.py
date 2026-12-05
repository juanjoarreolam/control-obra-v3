"""Una emisión y un cambio de firma de la misma empresa no se cruzan (#653): la emisión toma la
firma bajo el candado de la empresa que ya toma para el folio (ADR 0010), y guardar o quitar la
firma toma el mismo (`empresas.bloquear`). La que llega segunda espera a la primera: el pedido
sale con la firma de antes o con la de después, nunca con una a medio guardar. Dos cambios de
firma tampoco se cruzan: guardar el cargo sin imagen nueva no revive la que se está quitando.

Cada operación se detiene en cuanto tiene el candado (justo después de `empresas.bloquear`), y la
otra debe esperarlo."""

from decimal import Decimal as D

import pytest

from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.imagenes_de_la_empresa import con_firma, subir
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from obras.tests.utiles import crear_administrador
from tests import hilos
from tests.imagenes import png

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def robledo(admin, archivos_en_memoria):
    empresa = empresas.dar_de_alta(admin, "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1")
    return con_firma(
        archivos_en_memoria,
        admin,
        empresa,
        png(1040, 360),
        cargo="Director general",
        nombre="Rodrigo Salas",
    )


@pytest.fixture
def por_autorizar(g, robledo):
    """3 bultos a 195 (678.60 con IVA) en una obra con umbral de 500."""
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _firma_del(pedido) -> tuple[str, str, str]:
    pedido.refresh_from_db()
    return pedido.firma, pedido.cargo_de_la_firma, pedido.nombre_de_la_firma


def test_la_firma_que_se_guarda_mientras_se_emite_espera_y_el_pedido_sale_con_la_de_antes(
    g, admin, robledo, por_autorizar, archivos_en_memoria, monkeypatch
):
    antes = (robledo.firma, "Director general", "Rodrigo Salas")
    ficha = subir(archivos_en_memoria, empresas.prefijo_de_la_firma(robledo), png(500, 250))
    detenida = hilos.detener(monkeypatch, empresas, "bloquear")

    autorizar, guardar = hilos.la_segunda_espera(
        detenida,
        lambda: pedidos.autorizar(g.direccion, por_autorizar),
        lambda: empresas.guardar_firma(
            admin, robledo, cargo="Directora general", nombre="Lucía Garza", ficha=ficha
        ),
    )

    autorizar.resultado()
    guardar.resultado()
    assert _firma_del(por_autorizar) == antes
    robledo.refresh_from_db()
    assert (robledo.cargo_de_la_firma, robledo.nombre_de_la_firma) == (
        "Directora general",
        "Lucía Garza",
    )
    assert robledo.firma != antes[0]


def test_el_pedido_que_se_emite_mientras_se_quita_la_firma_espera_y_sale_sin_ella(
    g, admin, robledo, por_autorizar, monkeypatch
):
    detenida = hilos.detener(monkeypatch, empresas, "bloquear")

    quitar, autorizar = hilos.la_segunda_espera(
        detenida,
        lambda: empresas.quitar_firma(admin, robledo),
        lambda: pedidos.autorizar(g.direccion, por_autorizar),
    )

    quitar.resultado()
    autorizar.resultado()
    assert _firma_del(por_autorizar) == ("", "", "")


def test_el_cargo_que_se_guarda_mientras_se_quita_la_firma_espera_y_no_la_revive(
    admin, robledo, monkeypatch
):
    # Guardar sin imagen nueva conserva la que la empresa tiene: si la leyera sin esperar a que
    # la quiten, la volvería a poner.
    detenida = hilos.detener(monkeypatch, empresas, "bloquear")

    quitar, guardar = hilos.la_segunda_espera(
        detenida,
        lambda: empresas.quitar_firma(admin, robledo),
        lambda: empresas.guardar_firma(
            admin, robledo, cargo="Director de obra", nombre="Rodrigo Salas"
        ),
    )

    quitar.resultado()
    with pytest.raises(empresas.EmpresaRechazada, match="Sube la imagen de la firma"):
        guardar.resultado()
    robledo.refresh_from_db()
    assert (robledo.firma, robledo.cargo_de_la_firma, robledo.nombre_de_la_firma) == ("", "", "")
