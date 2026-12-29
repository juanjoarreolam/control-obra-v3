"""Conectar al almacén de otra una obra que ya compra: lo que cuenta es lo que pasó por el almacén,
no lo que se pidió (spec #210). Una recepción a la vez que la conexión termina en un almacén con
obras, con el arnés de hilos."""

import datetime
from decimal import Decimal as D

import pytest

import archivos
from almacen import almacenes, libro
from almacen.models import Almacen, Movimiento
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from compras import devoluciones, empresas, previas, recepciones
from compras.models import CompraPrevia, EstadoDePedido, Requisicion
from compras.tests.utiles import arboleda, pedido_de_cemento
from cuentas import historial
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests import hilos

FOTO = b"\xff\xd8\xff remision 210"
YA_TIENE = "Cumbres Etapa 2 ya tiene movimientos de almacén: no puede cambiar de almacén."

a_la_vez = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def ines():
    return crear_administrador("ines")


@pytest.fixture
def almacen_de_etapa_1():
    """Etapa 1 con 100 bultos de cemento, en su almacén."""
    etapa_1 = crear_obra("Cumbres Etapa 1")
    libro.registrar_entrada(
        _insumo(etapa_1, unidad="bulto", descripcion="Cemento gris"),
        Cantidad(D("100")),
        costo_unitario=D("200"),
        origen=etapa_1,
        quien=crear_usuario("tomas"),
    )
    return almacenes.de(etapa_1)


@pytest.fixture
def g(almacen_de_etapa_1):
    return arboleda(obra="Cumbres Etapa 2")


@pytest.fixture
def pedido(g, ines):
    """20 bultos de cemento pedidos para Etapa 2 (4,524.00 con IVA, bajo el umbral), sin recibir."""
    robledo = empresas.dar_de_alta(ines, "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1")
    pedido = pedido_de_cemento(g, robledo, "20")
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


@pytest.fixture
def recibir(g, pedido, archivos_en_memoria):
    """Tomás recibe los 20 bultos, con la foto de la remisión."""
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    renglones = {renglon: D("20") for renglon in pedido.renglones.all()}
    return lambda: recepciones.recibir(
        almacenista, pedido, renglones, ficha_de_la_foto=subida.ficha
    )


@pytest.mark.django_db
def test_con_presupuesto_requisicion_pedido_sin_recibir_y_compras_previas_si_se_conecta(
    almacen_de_etapa_1, g, pedido, ines
):
    previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": 10,
            "unidad": "bulto",
            "precio": 210.5,
            "fecha": datetime.date(2026, 8, 14),
        },
    )
    assert Requisicion.objects.filter(obra=g.obra).exists()
    assert CompraPrevia.objects.filter(obra=g.obra).exists()

    assert almacenes.conectar(ines, g.obra, almacen_de_etapa_1) is True

    assert almacenes.de(g.obra) == almacen_de_etapa_1
    assert libro.existencia(g.insumo("MAT-CEM")) == D("100")


@pytest.mark.django_db
def test_una_recepcion_ya_devuelta_completa_no_deja_conectarla(
    almacen_de_etapa_1, g, recibir, ines
):
    recepcion = recibir()
    (recibido,) = recepcion.renglones.all()
    devoluciones.devolver(g.compras, recepcion, {recibido: D("20")}, motivo="Llegó mojado")
    assert libro.existencia(g.insumo("MAT-CEM")) == D("0")

    with pytest.raises(almacenes.AlmacenRechazado) as rechazo:
        almacenes.conectar(ines, g.obra, almacen_de_etapa_1)

    assert str(rechazo.value) == YA_TIENE
    assert almacenes.de(g.obra) != almacen_de_etapa_1


@a_la_vez
def test_la_recepcion_que_espera_a_conectar_deja_los_20_en_cumbres(
    almacen_de_etapa_1, g, recibir, ines, monkeypatch
):
    detenida = hilos.detener(monkeypatch, historial, "registrar")

    conecta, recibe = hilos.la_segunda_espera(
        detenida, lambda: almacenes.conectar(ines, g.obra, almacen_de_etapa_1), recibir
    )

    assert conecta.resultado() is True
    recibe.resultado()
    assert almacenes.de(g.obra) == almacen_de_etapa_1
    assert libro.existencia(g.insumo("MAT-CEM")) == D("120")
    _ningun_material_sin_obras()


@a_la_vez
def test_la_recepcion_que_entra_primero_impide_conectar(
    almacen_de_etapa_1, g, recibir, ines, monkeypatch
):
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    recibe, conecta = hilos.la_segunda_espera(
        detenida, recibir, lambda: almacenes.conectar(ines, g.obra, almacen_de_etapa_1)
    )

    recibe.resultado()
    with pytest.raises(almacenes.AlmacenRechazado) as rechazo:
        conecta.resultado()
    assert str(rechazo.value) == YA_TIENE
    assert almacenes.de(g.obra) != almacen_de_etapa_1
    assert libro.existencia(g.insumo("MAT-CEM")) == D("20")
    _ningun_material_sin_obras()


def _ningun_material_sin_obras():
    assert not Almacen.objects.filter(ligas=None).exists()
    assert not Movimiento.objects.filter(existencia__almacen__ligas=None).exists()
