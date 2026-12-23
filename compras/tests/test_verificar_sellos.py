"""`manage.py verificar_sellos` (`compras.sellos_guardados`, ADR 0037): de los comprobantes ya
guardados, los que no pasan la verificación del sello, con su motivo, y aparte los que no tienen su
XML en el bucket, con las que algún pago nombra marcadas: esas no se sacan de la app. Solo lee: no
cambia nada en la base ni en el bucket.

Los tres se suben firmados de verdad (`sello_de_verdad`); luego la prueba altera el XML de uno en
el bucket y borra el de otro.
"""

import datetime
import io

import pytest
from django.core.management import call_command
from django.utils import timezone

from cfdi.tests.firmados import CSD, firmar
from compras import empresas, facturas, sacar_comprobantes, sellos_guardados
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura
from compras.tests.cfdis import EMISOR, RECEPTOR, xml
from obras.tests.utiles import crear_administrador, crear_obra
from tests.pagos_por_factura import transferencia
from tests.proveedores_validados import proveedor_validado

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sello_de_verdad")]


CON_PAGOS_NO_SE_SACAN = (
    "Las que dicen «con pagos que la nombran» no salen de la app, ni desligadas; mientras sigan "
    "guardadas, el XML legítimo con su mismo UUID sale repetido al subirlo."
)


def _uuid(n: int) -> str:
    return f"5F3C9A1E-7B2D-4C8E-9A41-{n:012d}"


EL_31_DE_OCTUBRE = "2026-10-31T23:47:05"  # la fecha del ingreso inventado


def _firmado(n: int, fecha: str = EL_31_DE_OCTUBRE) -> bytes:
    """El ingreso inventado con el folio A`n`, su propio UUID y esa fecha de emisión, firmado."""
    cambios = {'Folio="1532"': f'Folio="{n}"', f'Fecha="{EL_31_DE_OCTUBRE}"': f'Fecha="{fecha}"'}
    return firmar(xml("ingreso", uuid=_uuid(n).lower(), cambios=cambios), CSD)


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


def test_marca_las_que_algun_pago_nombra_y_dice_que_esas_no_se_sacan(guardados):
    """A2, alterada y ligada, tiene un pago que la nombra; A3, sin su XML, no. A1, que pasa, tiene
    otro y no se lista."""
    a1, a2 = (Comprobante.objects.get(uuid=_uuid(n)) for n in (1, 2))
    admin = a1.subido_por
    pago = {"fecha": datetime.date(2026, 11, 9)}
    transferencia(admin, (a1, "100.00"), **pago)
    transferencia(admin, (a2, "250.00"), (a2, "300.00"), **pago)

    assert _salida() == [
        "Se revisaron 3 comprobantes.",
        "No pasan el sello (1):",
        f"- {_uuid(2)} · factura A2 · MARIA ROSALES GOMEZ · Ligada · pedido COD-5 de Torre Norte"
        " · con pagos que la nombran · El sello del emisor no coincide con el contenido: el XML se "
        "alteró después de timbrarse.",
        "Sin su XML en el bucket (1):",
        f"- {_uuid(3)} · factura A3 · MARIA ROSALES GOMEZ · Por ligar · sin pedido",
        "Lo de arriba se resuelve sacándolo de la app o desligándolo.",
        CON_PAGOS_NO_SE_SACAN,
    ]
    # Es lo que contesta sacarla, también desligada; la A3, sin pagos, sí sale.
    Comprobante.objects.filter(pk=a2.pk).update(
        situacion=SituacionDeLaFactura.POR_LIGAR, pedido=None
    )
    with pytest.raises(sacar_comprobantes.SacarRechazado, match="tiene pagos registrados"):
        sacar_comprobantes.sacar(admin, a2, "Su sello no pasa")
    sacar_comprobantes.sacar(admin, Comprobante.objects.get(uuid=_uuid(3)), "Sin su XML")


def test_si_solo_tiene_pagos_la_que_no_se_lista_no_dice_nada_de_ellas(guardados):
    """A1, que pasa el sello y no se lista, es la única que un pago nombra."""
    a1 = Comprobante.objects.get(uuid=_uuid(1))
    transferencia(a1.subido_por, (a1, "100.00"), fecha=datetime.date(2026, 11, 9))

    salida = _salida()

    assert salida[-1] == "Lo de arriba se resuelve sacándolo de la app o desligándolo."
    assert [r for r in salida if "con pagos que la nombran" in r] == []
    # Control: sí lista a las otras dos.
    assert [n for n in (1, 2, 3) if any(_uuid(n) in r for r in salida)] == [2, 3]


def test_marca_tambien_la_que_no_tiene_su_xml(guardados):
    sin_xml = Comprobante.objects.get(uuid=_uuid(3))
    transferencia(sin_xml.subido_por, (sin_xml, "100.00"), fecha=datetime.date(2026, 11, 9))

    salida = _salida()

    a3 = f"- {_uuid(3)} · factura A3 · MARIA ROSALES GOMEZ · Por ligar · sin pedido"
    assert f"{a3} · con pagos que la nombran" in salida
    assert salida[-1] == CON_PAGOS_NO_SE_SACAN
    # Control: la A2, sin pagos, va sin la marca.
    assert [r for r in salida if "con pagos que la nombran" in r and _uuid(2) in r] == []


def test_los_lista_del_mas_antiguo_al_mas_reciente(archivos_en_memoria):
    """Subidos en otro orden que el de sus fechas de emisión. A1 y A3 son del mismo momento: van
    como se subieron."""
    admin = crear_administrador()
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)
    emitidos = {
        1: "2026-10-20T10:00:00",
        2: "2026-10-05T10:00:00",
        3: "2026-10-20T10:00:00",
        4: "2026-10-25T10:00:00",
        5: "2026-10-10T10:00:00",
    }
    resultados = facturas.subir(
        admin, [(f"A{n}.xml", _firmado(n, fecha)) for n, fecha in emitidos.items()]
    )
    assert [r.que_paso for r in resultados] == [facturas.QuePaso.NUEVA] * 5
    guardado = {n: Comprobante.objects.get(uuid=_uuid(n)).xml for n in emitidos}
    for n in (1, 2, 3):  # alterados en el bucket
        archivos_en_memoria.objetos[guardado[n]] = _firmado(n, emitidos[n]).replace(
            b'Moneda="MXN"', b'Moneda="USD"'
        )
    for n in (4, 5):  # sin su XML
        del archivos_en_memoria.objetos[guardado[n]]

    revision = sellos_guardados.revisar()

    assert [c.folio_mostrado for c, _ in revision.no_pasan] == ["A2", "A1", "A3"]
    assert [c.folio_mostrado for c in revision.sin_xml] == ["A5", "A4"]
    assert revision.revisados == 5


def test_si_todos_pasan_lo_dice(archivos_en_memoria):
    admin = crear_administrador()
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)
    facturas.subir(admin, [("A1.xml", _firmado(1))])

    assert _salida() == [
        "Se revisó 1 comprobante.",
        "Todos pasan el sello y tienen su XML.",
    ]
