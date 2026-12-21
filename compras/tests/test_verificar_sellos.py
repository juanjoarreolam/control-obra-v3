"""`manage.py verificar_sellos` (`compras.sellos_guardados`, ADR 0038): de los comprobantes ya
guardados, los que no pasan la verificación del sello, con su motivo, y aparte los que no tienen su
XML en el bucket. Solo lee: no cambia nada en la base ni en el bucket.

Los tres se suben firmados de verdad (`sello_de_verdad`); luego la prueba altera el XML de uno en
el bucket y borra el de otro.
"""

import io

import pytest
from django.core.management import call_command
from django.utils import timezone

from cfdi.tests.firmados import CSD, firmar
from compras import empresas, facturas
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura
from compras.tests.cfdis import EMISOR, RECEPTOR, xml
from obras.tests.utiles import crear_administrador, crear_obra
from tests.proveedores_validados import proveedor_validado

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sello_de_verdad")]


def _uuid(n: int) -> str:
    return f"5F3C9A1E-7B2D-4C8E-9A41-{n:012d}"


def _firmado(n: int) -> bytes:
    """El ingreso inventado con el folio A`n` y su propio UUID, firmado."""
    return firmar(
        xml("ingreso", uuid=_uuid(n).lower(), cambios={'Folio="1532"': f'Folio="{n}"'}), CSD
    )


@pytest.fixture
def guardados(archivos_en_memoria):
    """A1 bien; A2, ligada a un pedido, con su XML alterado en el bucket; A3, sin su XML."""
    admin = crear_administrador()
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    rosales = proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)
    resultados = facturas.subir(admin, [(f"A{n}.xml", _firmado(n)) for n in (1, 2, 3)])
    assert [r.que_paso for r in resultados] == [facturas.QuePaso.NUEVA] * 3
    a2, a3 = (Comprobante.objects.get(uuid=_uuid(n)) for n in (2, 3))
    pedido = Pedido.objects.create(
        obra=crear_obra("Torre Norte"),
        proveedor=rosales,
        empresa=demo,
        estado=EstadoDePedido.EMITIDO,
        numero=5,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    Comprobante.objects.filter(pk=a2.pk).update(
        situacion=SituacionDeLaFactura.LIGADA, pedido=pedido
    )
    archivos_en_memoria.objetos[a2.xml] = _firmado(2).replace(b'Moneda="MXN"', b'Moneda="USD"')
    del archivos_en_memoria.objetos[a3.xml]
    return archivos_en_memoria


def _salida() -> list[str]:
    salida = io.StringIO()
    call_command("verificar_sellos", stdout=salida)
    return salida.getvalue().splitlines()


def test_lista_los_que_no_pasan_y_aparte_los_que_no_tienen_xml(guardados):
    antes = dict(guardados.objetos), list(Comprobante.objects.values().order_by("pk"))

    assert _salida() == [
        "Se revisaron 3 comprobantes.",
        "No pasan el sello (1):",
        f"- {_uuid(2)} · factura A2 · MARIA ROSALES GOMEZ · Ligada · pedido COD-5 de Torre Norte"
        " · El sello del emisor no coincide con el contenido: el XML se alteró después de "
        "timbrarse.",
        "Sin su XML en el bucket (1):",
        f"- {_uuid(3)} · factura A3 · MARIA ROSALES GOMEZ · Por ligar · sin pedido",
        "Lo de arriba se resuelve sacándolo de la app o desligándolo.",
    ]
    # Solo lee.
    assert (dict(guardados.objetos), list(Comprobante.objects.values().order_by("pk"))) == antes


def test_si_todos_pasan_lo_dice(archivos_en_memoria):
    admin = crear_administrador()
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)
    facturas.subir(admin, [("A1.xml", _firmado(1))])

    assert _salida() == [
        "Se revisó 1 comprobante.",
        "Todos pasan el sello y tienen su XML.",
    ]
