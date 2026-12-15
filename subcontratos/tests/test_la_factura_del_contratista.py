"""La factura de un contratista llega a la app con la misma regla que la de un proveedor
(ADR 0033): estar en el catálogo de contratistas, con su RFC y un subcontrato, no le abre la
puerta; ser proveedor validado con un pedido emitido de esa empresa, sí."""

from decimal import Decimal as D
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

import cfdi
from compras import empresas, proveedores, token_del_script
from compras.models import Comprobante, EstadoDePedido, Pedido
from cuentas.models import Contratista
from obras.tests.utiles import crear_administrador, crear_obra
from subcontratos.models import ContratoConContratista

pytestmark = pytest.mark.django_db

ALFA = "CAL150311QX2"  # Constructora Alfa
HERRERIA = "HPE900101AB7"  # Herrería Pérez
REGLA = "Su emisor no es un proveedor validado al que esa empresa le emitió algún pedido."


# El ingreso inventado del lector, de María Rosales Gómez a Constructora Obra Demo.
_INGRESO = (Path(cfdi.__file__).parent / "tests" / "xml" / "ingreso.xml").read_bytes()


def _xml(emisor: str, receptor: str) -> bytes:
    """Ese ingreso, de `emisor` a `receptor`."""
    return _INGRESO.replace(b'Rfc="ROGM750312K45"', f'Rfc="{emisor}"'.encode()).replace(
        b'Rfc="COD150311QX2"', f'Rfc="{receptor}"'.encode()
    )


def test_la_factura_de_un_contratista_que_no_es_proveedor_queda_por_reintentar(
    archivos_en_memoria,
):
    admin = crear_administrador()
    alfa = empresas.dar_de_alta(admin, "Constructora Alfa", clave="ALFA", rfc=ALFA)
    torre = crear_obra("Torre Norte")
    herreria = Contratista.objects.create(nombre="Herrería Pérez", rfc=HERRERIA)
    ContratoConContratista.objects.create(
        obra=torre,
        numero=1,
        tipo="subcontrato",
        contratista=herreria,
        empresa=alfa,
        iva=D("16"),
        creado_por=admin,
    )
    token = token_del_script.generar(admin)
    script = Client(enforce_csrf_checks=True)
    factura = SimpleUploadedFile("H1.xml", _xml(HERRERIA, ALFA), content_type="text/xml")

    def subir():
        factura.seek(0)
        respuesta = script.post(
            reverse("compras:entrada_del_script"),
            {"xml": [factura]},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert respuesta.status_code == 200
        return [(r["que_paso"], r["motivo"]) for r in respuesta.json()["resultados"]]

    assert subir() == [("por_reintentar", REGLA)]
    assert not Comprobante.objects.exists()
    # Control: dado de alta también como proveedor, validado y con un pedido emitido de Alfa,
    # la misma factura entra.
    proveedor = proveedores.dar_de_alta(admin, "Herrería Pérez", rfc=HERRERIA)
    proveedores.validar(admin, proveedor)
    Pedido.objects.create(
        obra=torre,
        proveedor=proveedor,
        empresa=alfa,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    assert subir() == [("nueva", "")]
    assert Comprobante.objects.get().rfc_emisor == HERRERIA
