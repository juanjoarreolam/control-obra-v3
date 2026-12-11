"""El candado del pedido (ADR 0010): quien opera un pedido lo bloquea con `pedidos.bloquear`,
que bloquea solo su fila y relee su estado. Mientras una operación sobre el pedido sigue en su
transacción, el pedido está bloqueado y la obra no.

Si una fila está bloqueada se pregunta desde otra conexión con FOR SHARE NOWAIT: choca con FOR
UPDATE y FOR NO KEY UPDATE, pero no con el FOR KEY SHARE que toma cualquier inserción que
apunta a la fila (un aviso o un cambio de la obra). Como el UPDATE con que la operación guarda
el pedido también lo bloquea, el candado de `bloquear` se busca antes de ese UPDATE: con la
operación detenida en otro hilo, ya leído el estado del pedido y sin haberlo escrito.
"""

from decimal import Decimal as D

import pytest
from django.db import OperationalError, connection, transaction

import archivos
from almacen import libro
from compras import (
    comprometido,
    cotizaciones,
    empresas,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.insumo_del_pedido import insumos_del_pedido
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from obras.models import Obra
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

FOTO = b"\xff\xd8\xff remision 4471"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


def _pedido_de_cemento(g, proveedor, empresa, *, umbral="100000") -> Pedido:
    """Requisita y pide 3 bultos de cemento a 195 (678.60 con IVA); con umbral de 500 queda por
    autorizar."""
    g.obra.umbral_de_autorizacion = D(umbral)
    g.obra.save()
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _foto(archivos_en_memoria, pedido) -> str:
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    return subida.ficha


def _bloqueada(modelo, pk) -> bool:
    """¿Otra transacción tiene bloqueada esa fila para escribirla? Se pregunta desde otro hilo,
    con su propia conexión."""

    def preguntar() -> bool:
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT 1 FROM {modelo._meta.db_table} WHERE id = %s FOR SHARE NOWAIT", [pk]
                )
        except OperationalError:
            return True
        return False

    return hilos.en_otro_hilo(preguntar).resultado(espera=10)


def test_bloquear_relee_el_pedido_y_bloquea_solo_su_fila(g, cemex, robledo):
    pedido = _pedido_de_cemento(g, cemex, robledo)
    viejo = Pedido.objects.get(pk=pedido.pk)
    pedidos.cancelar(g.compras, pedido, "Otro proveedor")

    with transaction.atomic():
        pedidos.bloquear(viejo)

        assert viejo.estado == EstadoDePedido.CANCELADO
        assert _bloqueada(Pedido, pedido.pk)
        assert not _bloqueada(Obra, g.obra.pk)


# Dónde se detiene cada operación: ya leído el estado del pedido y antes de escribirlo.


def _tras_revisar_el_permiso(monkeypatch) -> hilos.Detenida:
    """Autorizar y rechazar: en cuanto preguntan si quien opera puede autorizar
    (`cuentas.permisos.puede`, que `pedidos` llama por su nombre)."""
    return hilos.detener(monkeypatch, pedidos, "puede")


def _tras_regresar_lo_pedido(monkeypatch) -> hilos.Detenida:
    """Cancelar y cerrar con faltante: en cuanto lo pedido vuelve a su origen."""
    return hilos.detener(monkeypatch, comprometido, "regresar")


def _al_entrar_al_almacen(monkeypatch) -> hilos.Detenida:
    """Recibir: en cuanto abre la unidad de trabajo del almacén."""
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _tras_juntar_sus_insumos(monkeypatch) -> hilos.Detenida:
    """Corregir el SKU: en cuanto junta los insumos del pedido (`insumos_para_contar`, que
    `pedidos` llama por su nombre). No escribe el pedido, solo sus renglones."""
    return hilos.detener(monkeypatch, pedidos, "insumos_para_contar")


def _autorizar(g, cemex, robledo, archivos_en_memoria, almacenista):
    pedido = _pedido_de_cemento(g, cemex, robledo, umbral="500")
    return pedido, lambda: pedidos.autorizar(g.direccion, pedido), _tras_revisar_el_permiso


def _rechazar(g, cemex, robledo, archivos_en_memoria, almacenista):
    pedido = _pedido_de_cemento(g, cemex, robledo, umbral="500")
    return (
        pedido,
        lambda: pedidos.rechazar(g.direccion, pedido, "Muy caro"),
        _tras_revisar_el_permiso,
    )


def _cancelar(g, cemex, robledo, archivos_en_memoria, almacenista):
    pedido = _pedido_de_cemento(g, cemex, robledo)
    return (
        pedido,
        lambda: pedidos.cancelar(g.compras, pedido, "Otro proveedor"),
        _tras_regresar_lo_pedido,
    )


def _recibir(g, cemex, robledo, archivos_en_memoria, almacenista):
    pedido = _pedido_de_cemento(g, cemex, robledo)
    ficha = _foto(archivos_en_memoria, pedido)
    return (
        pedido,
        lambda: recepciones.recibir(
            almacenista, pedido, {pedido.renglones.get(): D("1")}, ficha_de_la_foto=ficha
        ),
        _al_entrar_al_almacen,
    )


def _cerrar_con_faltante(g, cemex, robledo, archivos_en_memoria, almacenista):
    pedido = _pedido_de_cemento(g, cemex, robledo)
    recepciones.recibir(
        almacenista,
        pedido,
        {pedido.renglones.get(): D("1")},
        ficha_de_la_foto=_foto(archivos_en_memoria, pedido),
    )
    return (
        pedido,
        lambda: recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó"),
        _tras_regresar_lo_pedido,
    )


def _corregir_sku(g, cemex, robledo, archivos_en_memoria, almacenista):
    pedido = _pedido_de_cemento(g, cemex, robledo)
    (cemento,) = insumos_del_pedido(pedido.renglones.all())
    return (
        pedido,
        lambda: pedidos.corregir_sku(g.compras, pedido, cemento.clave, "CEM-50"),
        _tras_juntar_sus_insumos,
    )


OPERACIONES = [_autorizar, _rechazar, _cancelar, _recibir, _cerrar_con_faltante, _corregir_sku]


@pytest.mark.parametrize("operacion", OPERACIONES)
def test_quien_opera_el_pedido_lo_bloquea_antes_de_escribirlo_y_la_obra_no(
    monkeypatch, g, cemex, robledo, archivos_en_memoria, almacenista, operacion
):
    """La operación se detiene sin haber escrito el pedido: si su fila está bloqueada, la
    bloqueó `pedidos.bloquear` y no el UPDATE con que la operación la guarda."""
    pedido, operar, detener = operacion(g, cemex, robledo, archivos_en_memoria, almacenista)
    sin_escribir_el_pedido = detener(monkeypatch)

    hilo = hilos.en_otro_hilo(operar)
    sin_escribir_el_pedido.esperar()
    assert _bloqueada(Pedido, pedido.pk)
    assert not _bloqueada(Obra, g.obra.pk)
    sin_escribir_el_pedido.soltar()
    hilo.resultado()


@pytest.mark.parametrize("operacion", OPERACIONES)
def test_la_obra_sigue_sin_bloquear_al_terminar_de_operar_el_pedido(
    g, cemex, robledo, archivos_en_memoria, almacenista, operacion
):
    """Tampoco la bloquea lo que la operación hace después de bloquear el pedido (emitirlo,
    regresar lo pedido, la unidad de trabajo del almacén, los avisos)."""
    _, operar, _ = operacion(g, cemex, robledo, archivos_en_memoria, almacenista)

    with transaction.atomic():
        operar()

        assert not _bloqueada(Obra, g.obra.pk)
