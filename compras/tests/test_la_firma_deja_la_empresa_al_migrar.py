"""La migración que pasa la firma de autorización de la empresa a la obra (spec #28, ticket #29):
la empresa pierde sus campos de firma y ninguna obra recibe una (el administrador sube una por
obra); los pedidos ya emitidos conservan la firma con que se emitieron.

Robledo tenía su firma («Gerente general») y CA-1, de Bosques Arboleda, se emitió con ella. Los
datos se hacen directo en la base, como estaban antes de la migración."""

import contextlib

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from compras import empresas, firmas_de_autorizacion, proveedores
from compras.models import EstadoDePedido, FirmaDeAutorizacion, Pedido
from obras.tests.utiles import crear_administrador, crear_obra

ANTES = ("compras", "0027_ayudas_del_motivo_y_del_costo_de_opus")
DE_LA_FIRMA = {"firma", "cargo_de_la_firma", "nombre_de_la_firma"}
IMAGEN = "empresas/empresa-1/firma/2026/11/firma-de-robledo.png"


@contextlib.contextmanager
def _como_antes():
    """La base en `ANTES` (con la firma en la empresa), y sus modelos de entonces; al salir,
    migrada otra vez hasta la última de `compras`, aunque la prueba falle."""
    ejecutor = MigrationExecutor(connection)
    (ultima,) = [nodo for nodo in ejecutor.loader.graph.leaf_nodes() if nodo[0] == ANTES[0]]
    ejecutor.migrate([ANTES])
    try:
        yield MigrationExecutor(connection).loader.project_state([ANTES]).apps
    finally:
        MigrationExecutor(connection).migrate([ultima])


def _columnas(tabla: str) -> set[str]:
    with connection.cursor() as cursor:
        return {c.name for c in connection.introspection.get_table_description(cursor, tabla)}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_empresa_pierde_su_firma_ninguna_obra_recibe_una_y_ca_1_conserva_la_suya():
    admin = crear_administrador()
    arboleda = crear_obra("Bosques Arboleda")
    cumbres = crear_obra("Cumbres")
    robledo = empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    ca_1 = Pedido.objects.create(
        obra=arboleda,
        proveedor=proveedores.obtener_o_dar_de_alta(admin, "Cemex"),
        empresa=robledo,
        numero=1,
        estado=EstadoDePedido.EMITIDO,
        creado_por=admin,
        firma=IMAGEN,
        cargo_de_la_firma="Gerente general",
    )

    with _como_antes() as entonces:
        assert _columnas("compras_empresa") >= DE_LA_FIRMA  # control: antes, sí la tenía
        entonces.get_model("compras", "Empresa").objects.filter(pk=robledo.pk).update(
            firma=IMAGEN, cargo_de_la_firma="Gerente general"
        )

    assert not DE_LA_FIRMA & _columnas("compras_empresa")
    assert {"rfc", "logo"} <= _columnas("compras_empresa")  # control: lo demás se queda
    ca_1.refresh_from_db()
    assert (ca_1.firma, ca_1.cargo_de_la_firma, ca_1.nombre_de_la_firma) == (
        IMAGEN,
        "Gerente general",
        "",
    )
    assert not FirmaDeAutorizacion.objects.exists()
    assert firmas_de_autorizacion.de_las_obras() == [(arboleda, None), (cumbres, None)]
