"""El ayudante común `tests.proveedores_validados.proveedor_validado` (ticket #113): arma un
proveedor validado con un pedido emitido de una empresa, y la regla del ADR 0033 lo deja pasar.

Empresas: «Constructora Alfa» (RFC CAL100101AB1) e «Inmobiliaria Beta» (RFC IBE100202CD2).
"""

import pytest

from compras import empresas, proveedores
from compras.models import EstadoDePedido, Pedido, Proveedor
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

ALFA, BETA, CEMENTOS = "CAL100101AB1", "IBE100202CD2", "CVA010101AB1"


@pytest.fixture
def alfa():
    return empresas.dar_de_alta(
        crear_administrador("ana"), "Constructora Alfa", clave="ALFA", rfc=ALFA
    )


@pytest.fixture
def beta(alfa):
    return empresas.dar_de_alta(
        crear_administrador("beto"), "Inmobiliaria Beta", clave="BETA", rfc=BETA
    )


def test_arma_un_proveedor_validado_con_un_pedido_emitido_de_la_empresa(alfa):
    cementos = proveedor_validado(alfa, CEMENTOS, "Cementos del Valle")

    assert proveedores.permite(ALFA, CEMENTOS) is True
    assert (cementos.nombre, cementos.rfc, cementos.validado) == (
        "Cementos del Valle",
        CEMENTOS,
        True,
    )
    (pedido,) = Pedido.objects.filter(proveedor=cementos)
    assert (pedido.empresa, pedido.numero) == (alfa, None)
    assert pedido.emitido_en is not None
    assert pedido.estado == EstadoDePedido.CANCELADO  # no cuenta en el cuadre ni en los folios


def test_dos_veces_para_el_mismo_par_no_duplica_ni_falla(alfa):
    primero = proveedor_validado(alfa, CEMENTOS, "Cementos del Valle")
    segundo = proveedor_validado(alfa, " cva010101ab1 ", "Cementos del Valle")

    assert segundo == primero
    assert Proveedor.objects.count() == 1
    assert Pedido.objects.count() == 1


def test_para_dos_empresas_deja_un_proveedor_y_dos_pares(alfa, beta):
    proveedor_validado(alfa, CEMENTOS)
    proveedor_validado(beta, CEMENTOS)

    assert Proveedor.objects.count() == 1
    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS), (BETA, CEMENTOS)]


def test_valida_al_que_ya_existe_sin_validar_en_lugar_de_dar_de_alta_otro(alfa):
    compras = crear_usuario("compras")
    cementos = proveedores.dar_de_alta(compras, "Cementos del Valle", rfc=CEMENTOS)
    assert proveedores.permite(ALFA, CEMENTOS) is False  # control: sin validar

    armado = proveedor_validado(alfa, CEMENTOS)

    assert armado == cementos
    assert armado.nombre == "Cementos del Valle"
    assert armado.validado
    assert proveedores.permite(ALFA, CEMENTOS) is True


def test_al_de_su_nombre_sin_rfc_le_pone_el_rfc(alfa):
    cementos = proveedores.dar_de_alta(crear_usuario("compras"), "Cementos del Valle")

    armado = proveedor_validado(alfa, CEMENTOS, "Cementos del Valle")

    assert armado == cementos
    assert (armado.rfc, Proveedor.objects.count()) == (CEMENTOS, 1)
    assert proveedores.permite(ALFA, CEMENTOS) is True


def test_si_la_empresa_ya_le_emitio_un_pedido_no_arma_otro(alfa):
    compras = crear_usuario("compras")
    cementos = proveedores.dar_de_alta(compras, "Cementos del Valle", rfc=CEMENTOS)
    torre = crear_obra("Torre Norte")
    Pedido.objects.create(
        obra=torre,
        proveedor=cementos,
        empresa=alfa,
        numero=1,
        estado=EstadoDePedido.EMITIDO,
        emitido_en="2026-12-01T10:00:00-06:00",
        creado_por=compras,
    )

    proveedor_validado(alfa, CEMENTOS)

    assert Pedido.objects.count() == 1
    assert proveedores.permite(ALFA, CEMENTOS) is True


def test_el_pedido_va_en_la_obra_que_se_pide(alfa):
    crear_obra("Torre Norte")
    pino = crear_obra("Casa Pino")

    proveedor_validado(alfa, CEMENTOS, obra=pino)

    assert Pedido.objects.get().obra == pino
