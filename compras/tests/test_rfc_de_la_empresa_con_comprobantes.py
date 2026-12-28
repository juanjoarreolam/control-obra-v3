"""El RFC de una empresa con comprobantes (N5 de la spec #845): el comprobante no guarda el RFC
receptor con que llegó, y «Revisar estatus» pregunta al SAT con el que la empresa tenga ese día.
Mientras tenga alguno, del tipo y en la situación que sea, su RFC no se cambia; lo demás sí se
edita, y la que no tiene comprobantes lo corrige como siempre.

Los XML son los de `compras.tests.cfdis`, de María Rosales a `RECEPTOR` (COD150311QX2).
"""

from typing import NamedTuple

import pytest
from django.urls import reverse

from cfdi.memoria import CANCELADO
from compras import empresas
from compras.models import Comprobante, Empresa, TipoDeComprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, factura_por, uuid_de_la_factura, xml
from compras.tests.test_ligar_facturas import _subir
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, texto
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

NUEVO = "COD150311QX3"
CON_DOS = (
    "La empresa «Constructora del Arboleda» tiene 2 comprobantes: su RFC no se cambia. "
    "Da de alta otra empresa para el RFC nuevo."
)
CON_UNO = (
    "La empresa «Constructora del Arboleda» tiene 1 comprobante: su RFC no se cambia. "
    "Da de alta otra empresa para el RFC nuevo."
)


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def rosales(admin, constructora):
    """La emisora de los XML: proveedor validado, con un pedido emitido de la Constructora del
    Arboleda."""
    return proveedor_validado(constructora, EMISOR, "María Rosales Gómez", quien=admin)


@pytest.fixture
def constructora(admin):
    """La empresa «Constructora del Arboleda», la receptora de los XML."""
    return empresas.dar_de_alta(
        admin,
        "Constructora del Arboleda",
        clave="CDG",
        rfc=RECEPTOR,
        domicilio="Av. 20 de Noviembre 100, Durango",
        uso_del_cfdi="G03",
    )


def _datos(empresa, **cambios) -> dict:
    """Los datos de `empresa` como los manda su pantalla, con `cambios`."""
    return {
        "nombre": empresa.nombre,
        "clave": empresa.clave,
        "rfc": empresa.rfc,
        "domicilio": empresa.domicilio,
        "uso_del_cfdi": empresa.uso_del_cfdi,
        **cambios,
    }


def _cambiar(admin, empresa, **cambios):
    datos = _datos(empresa, **cambios)
    empresas.cambiar(admin, empresa, datos.pop("nombre"), **datos)


class Guardada(NamedTuple):
    nombre: str
    clave: str
    rfc: str
    domicilio: str
    uso_del_cfdi: str


def _guardada(empresa) -> Guardada:
    empresa = Empresa.objects.get(pk=empresa.pk)
    return Guardada(
        empresa.nombre, empresa.clave, empresa.rfc, empresa.domicilio, empresa.uso_del_cfdi
    )


# La operación.


def test_con_dos_comprobantes_su_rfc_no_se_cambia(
    admin, rosales, constructora, archivos_en_memoria
):
    _subir(admin, factura_por(1532, "8490.67", "1358.51"), factura_por(1540, "2000.00", "320.00"))

    with pytest.raises(empresas.EmpresaRechazada) as error:
        _cambiar(admin, constructora, rfc=NUEVO)

    assert str(error.value) == CON_DOS
    assert error.value.campo == "rfc"
    assert _guardada(constructora).rfc == RECEPTOR


@pytest.mark.parametrize(
    "unico",
    ["factura", "factura cancelada", "complemento de pago"],
)
def test_con_un_solo_comprobante_del_tipo_y_la_situacion_que_sea_tampoco(
    admin, rosales, constructora, unico, archivos_en_memoria, sat_en_memoria
):
    if unico == "factura cancelada":
        sat_en_memoria.responder(uuid_de_la_factura(1532), CANCELADO)
    _subir(
        admin,
        xml("pago") if unico == "complemento de pago" else factura_por(1532, "8490.67", "1358.51"),
    )
    (comprobante,) = Comprobante.objects.filter(empresa=constructora)
    assert (comprobante.tipo, comprobante.estado) == {
        "factura": (TipoDeComprobante.FACTURA, "Vigente"),
        "factura cancelada": (TipoDeComprobante.FACTURA, "Cancelado"),
        "complemento de pago": (TipoDeComprobante.COMPLEMENTO_DE_PAGO, "Vigente"),
    }[unico]

    with pytest.raises(empresas.EmpresaRechazada) as error:
        _cambiar(admin, constructora, rfc=NUEVO)

    assert str(error.value) == CON_UNO
    assert error.value.campo == "rfc"
    assert _guardada(constructora).rfc == RECEPTOR


DOMICILIO = "Blvd. Felipe Pescador 300, Durango"


@pytest.mark.parametrize(
    "cambios, queda",
    [
        (
            {"domicilio": DOMICILIO},
            ("Constructora del Arboleda", "CDG", RECEPTOR, DOMICILIO, "G03"),
        ),
        (
            {"rfc": " cod150311qx2 ", "domicilio": DOMICILIO},
            ("Constructora del Arboleda", "CDG", RECEPTOR, DOMICILIO, "G03"),
        ),
        (
            {"nombre": "Constructora del Arboleda SA de CV"},
            (
                "Constructora del Arboleda SA de CV",
                "CDG",
                RECEPTOR,
                "Av. 20 de Noviembre 100, Durango",
                "G03",
            ),
        ),
        (
            {"clave": "GUA"},
            (
                "Constructora del Arboleda",
                "GUA",
                RECEPTOR,
                "Av. 20 de Noviembre 100, Durango",
                "G03",
            ),
        ),
        (
            {"uso_del_cfdi": "I01"},
            (
                "Constructora del Arboleda",
                "CDG",
                RECEPTOR,
                "Av. 20 de Noviembre 100, Durango",
                "I01",
            ),
        ),
    ],
    ids=["domicilio", "el mismo rfc con espacios y minusculas", "razon social", "clave", "uso"],
)
def test_con_comprobantes_lo_demas_de_la_empresa_si_se_edita(
    admin, rosales, constructora, cambios, queda, archivos_en_memoria
):
    _subir(admin, factura_por(1532, "8490.67", "1358.51"), factura_por(1540, "2000.00", "320.00"))

    _cambiar(admin, constructora, **cambios)

    assert _guardada(constructora) == queda


def test_sin_comprobantes_su_rfc_se_corrige_aunque_otra_empresa_los_tenga(
    admin, rosales, constructora, archivos_en_memoria
):
    cima = empresas.dar_de_alta(admin, "Inmobiliaria Zafiro", clave="CIMA", rfc="IZA180101AB1")
    proveedor_validado(cima, EMISOR, quien=admin)
    _subir(admin, xml("ingreso", receptor=cima.rfc))
    assert Comprobante.objects.filter(empresa=cima).count() == 1
    assert not Comprobante.objects.filter(empresa=constructora).exists()

    _cambiar(admin, constructora, rfc=NUEVO)

    assert _guardada(constructora).rfc == NUEVO
    # Control: la de los comprobantes, no.
    with pytest.raises(
        empresas.EmpresaRechazada, match="«Inmobiliaria Zafiro» tiene 1 comprobante:"
    ):
        _cambiar(admin, cima, rfc="IZA180101AB2")


# La pantalla de la empresa.


def _enviar(client, empresa, **cambios):
    return client.post(reverse("compras:empresa", args=[empresa.pk]), _datos(empresa, **cambios))


def test_en_su_pantalla_el_rechazo_va_bajo_el_rfc_y_lo_demas_se_guarda(
    client, admin, rosales, constructora, archivos_en_memoria
):
    _subir(admin, factura_por(1532, "8490.67", "1358.51"), factura_por(1540, "2000.00", "320.00"))
    client.force_login(admin)

    rechazo = _enviar(client, constructora, rfc=NUEVO, domicilio=DOMICILIO)

    assert rechazo.status_code == 200
    assert texto(elemento(rechazo.text, "#id_rfc_error")) == CON_DOS
    guardada = _guardada(constructora)
    assert (guardada.rfc, guardada.domicilio) == (RECEPTOR, "Av. 20 de Noviembre 100, Durango")

    # Control: el mismo envío con su RFC, escrito como sea, sí se guarda.
    guardado = _enviar(client, constructora, rfc=" cod150311qx2 ", domicilio=DOMICILIO)

    assert guardado.status_code == 302
    guardada = _guardada(constructora)
    assert (guardada.rfc, guardada.domicilio) == (RECEPTOR, DOMICILIO)
