"""Cuántos archivos trae un ZIP de facturas: hasta 1000; con uno más se rechaza sin abrirse, y lo
demás de la subida sigue (`compras.facturas.subir`)."""

import pytest

from compras import empresas, facturas
from compras.models import Comprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, en_zip, xml
from obras.tests.utiles import crear_administrador
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

INGRESO = xml("ingreso")
OTRO_UUID = "b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def rosales(admin):
    """La emisora de los XML de prueba, validada y con un pedido de la empresa que los recibe."""
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    return proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)


def _zip_de(archivos: int, factura: bytes) -> bytes:
    """Un ZIP con `factura` y, hasta completar `archivos`, textos que no se leen."""
    return en_zip(("factura.xml", factura), *((f"{n}.txt", b"") for n in range(archivos - 1)))


def test_un_zip_de_1001_archivos_se_rechaza_sin_abrirse_y_el_de_1000_si_se_lee(
    admin, rosales, archivos_en_memoria
):
    resultados = facturas.subir(
        admin,
        [
            ("de mas.zip", _zip_de(1001, INGRESO)),
            ("justo.zip", _zip_de(1000, xml("ingreso", uuid=OTRO_UUID))),
        ],
    )

    de_mas, factura, *textos = resultados
    assert (de_mas.archivo, de_mas.que_paso, de_mas.motivo) == (
        "de mas.zip",
        facturas.QuePaso.RECHAZADA,
        "Trae más de 1000 archivos: no se abrió.",
    )
    assert (factura.archivo, factura.que_paso) == (
        "justo.zip/factura.xml",
        facturas.QuePaso.NUEVA,
    )
    assert len(textos) == 999
    assert {t.que_paso for t in textos} == {facturas.QuePaso.RECHAZADA}
    # Del rechazado no se leyó su factura: solo quedó la del otro.
    assert [c.uuid for c in Comprobante.objects.all()] == [OTRO_UUID.upper()]
