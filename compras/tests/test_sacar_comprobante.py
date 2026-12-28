"""Sacar de la app un comprobante que no debió entrar (`compras.sacar_comprobantes`): el
administrador lo saca con un motivo, queda en el historial de cambios y su XML sale del bucket.
La factura ligada no se saca; una sin ligar, un egreso o un complemento de pago, solo si sacarlo no
cambia lo facturado ni lo pagado de ningún pedido.

María Rosales Gómez (el emisor de los XML de `compras.tests.cfdis`) le factura a la Constructora
Obra Demo (COD), que le emitió el pedido COD-7 en Torre Norte. A1 ($2,088.00) llega por ligar; A3
($5,800.00) se liga al COD-7; el egreso E1 ($1,740.00) acredita a A3 y resta del COD-7. Los casos de
lo pagado usan los datos comunes de la spec #172 (`tests.pagos_por_factura`): el PE-10 de
$20,000.00, con F-101 ($6,000.00) y F-102 ($4,000.00).
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import cuadre, empresas, facturas, pedidos, por_pagar, sacar_comprobantes
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    ComprobanteSacado,
    EstadoDePedido,
    Pedido,
    SituacionDeLaFactura,
)
from compras.tests.cfdis import (
    EMISOR,
    OTRO_EMISOR,
    RECEPTOR,
    egreso_por,
    factura_por,
    uuid_de_la_factura,
    uuid_del_egreso,
    xml,
)
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests import hilos
from tests.elementos import elemento, elementos, mensajes
from tests.pagos_por_factura import DatosComunes, en_el_sat, saldos_de, transferencia
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

MOTIVO = "El proveedor dice que no la timbró"
A1 = uuid_de_la_factura(1)


@pytest.fixture
def obra():
    return crear_obra("Torre Norte")


@pytest.fixture
def admin(obra):
    return crear_administrador()


@pytest.fixture
def compras(admin, obra):
    """Liga facturas en Torre Norte."""
    usuario = crear_usuario("compras")
    asignar(usuario, "compras", obra)
    return usuario


@pytest.fixture
def demo(admin):
    return empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)


@pytest.fixture
def rosales(admin, demo, obra):
    return proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin, obra=obra)


@pytest.fixture
def cod7(admin, obra, demo, rosales):
    return Pedido.objects.create(
        obra=obra,
        proveedor=rosales,
        empresa=demo,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        numero=7,
        creado_por=admin,
    )


@pytest.fixture
def subir(admin, rosales, archivos_en_memoria):
    """Sube a mano, como el administrador, y devuelve los comprobantes nuevos."""

    def subir_(*contenidos: bytes) -> list[Comprobante]:
        resultados = facturas.subir(admin, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])
        assert [r.que_paso for r in resultados] == [facturas.QuePaso.NUEVA] * len(contenidos)
        return [r.comprobante for r in resultados]

    return subir_


@pytest.fixture
def cod8(admin, obra, demo, rosales):
    return Pedido.objects.create(
        obra=obra,
        proveedor=rosales,
        empresa=demo,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        numero=8,
        creado_por=admin,
    )


def _a1():
    return factura_por(1, "1800.00", "288.00")  # $2,088.00


def _a3_ligada(subir, compras, cod7) -> Comprobante:
    (a3,) = subir(factura_por(3, "5000.00", "800.00"))  # $5,800.00
    facturas.ligar(compras, a3, cod7)
    return a3


def _e1(*relaciona, moneda="MXN") -> bytes:
    """El egreso E1 de $1,740.00 que acredita a las facturas de `relaciona` (sus UUID)."""
    return egreso_por(1, "1500.00", "240.00", tuple(("01", u) for u in relaciona), moneda=moneda)


def _facturado(*pedidos) -> dict[int, D]:
    return cuadre.facturado([p.pk for p in pedidos])


def _sacadas() -> list[str]:
    return list(
        Cambio.objects.filter(descripcion__startswith="Sacó de la app").values_list(
            "descripcion", flat=True
        )
    )


# Lo que se saca.


def test_a1_por_ligar_sale_con_su_renglon_su_xml_y_su_historial(
    admin, subir, archivos_en_memoria, django_capture_on_commit_callbacks
):
    a1, a2 = subir(_a1(), factura_por(2, "1000.00", "160.00"))
    assert a1.folio_mostrado == "A1" and a1.importe_con_iva == D("2088.00")
    assert {a1.xml, a2.xml} <= set(archivos_en_memoria.objetos)

    with django_capture_on_commit_callbacks(execute=True):
        sacado = sacar_comprobantes.sacar(admin, a1, MOTIVO)

    assert not Comprobante.objects.filter(pk=a1.pk).exists()
    assert (sacado.uuid, sacado.motivo, sacado.sacado_por) == (A1, MOTIVO, admin)
    assert list(ComprobanteSacado.objects.values_list("uuid", flat=True)) == [A1]
    assert a1.xml not in archivos_en_memoria.objetos
    cambio = Cambio.objects.get(descripcion__startswith="Sacó de la app")
    assert cambio.descripcion == (
        f"Sacó de la app la factura A1 de María Rosales Gómez (UUID {A1}): "
        "El proveedor dice que no la timbró."
    )
    assert (cambio.quien, cambio.detalle) == (admin, {"uuid": A1, "motivo": MOTIVO})
    # Control: la otra se queda, con su XML.
    assert Comprobante.objects.filter(pk=a2.pk).exists()
    assert a2.xml in archivos_en_memoria.objetos


@pytest.mark.parametrize("motivo", ["", "    "])
def test_sin_motivo_no_sale_y_nada_cambia(admin, subir, motivo):
    (a1,) = subir(_a1())

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, a1, motivo)

    assert str(rechazo.value) == "Escribe el motivo."
    assert Comprobante.objects.filter(pk=a1.pk).exists()
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])


def test_el_motivo_lleva_a_lo_mas_300_caracteres(admin, subir):
    a1, a2 = subir(_a1(), factura_por(2, "1000.00", "160.00"))

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, a1, "x" * 301)

    assert "a lo más 300 caracteres" in str(rechazo.value)
    assert Comprobante.objects.filter(pk=a1.pk).exists()
    # Control: con 300 sí sale, y el motivo se guarda sin los espacios de los lados.
    sacar_comprobantes.sacar(admin, a2, f"  {'y' * 300}  ")
    assert ComprobanteSacado.objects.get().motivo == "y" * 300


def test_una_no_es_de_pedido_sale(admin, compras, subir):
    (a1,) = subir(_a1())
    facturas.marcar(compras, a1)

    sacar_comprobantes.sacar(admin, a1, MOTIVO)

    assert not Comprobante.objects.filter(pk=a1.pk).exists()
    assert ComprobanteSacado.objects.filter(uuid=A1).exists()


def test_a3_ligada_al_cod_7_no_sale(admin, compras, subir, cod7):
    a3 = _a3_ligada(subir, compras, cod7)

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, a3, MOTIVO)

    assert str(rechazo.value) == (
        "La factura A3 está ligada al pedido COD-7: deslígala antes, en «Pedidos por facturar»."
    )
    a3.refresh_from_db()
    assert (a3.situacion, a3.pedido) == (SituacionDeLaFactura.LIGADA, cod7)
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])


def test_a3_desligada_con_un_pago_que_la_nombra_no_sale(admin, compras, subir, cod7):
    a3 = _a3_ligada(subir, compras, cod7)
    pago = transferencia(admin, (a3, "700.00"), fecha=datetime.date(2026, 12, 9))
    facturas.desligar(compras, a3, cod7)

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, a3, MOTIVO)

    assert str(rechazo.value) == (
        "La factura A3 tiene pagos registrados que la nombran: no sale de la app."
    )
    assert Comprobante.objects.filter(pk=a3.pk).exists()
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])
    # Control: sin ese pago, la misma sí sale.
    pago.delete()
    sacar_comprobantes.sacar(admin, a3, MOTIVO)
    assert not Comprobante.objects.filter(pk=a3.pk).exists()


def test_e1_que_resta_del_cod_7_no_sale(admin, compras, subir, cod7):
    a3 = _a3_ligada(subir, compras, cod7)
    (e1,) = subir(_e1(a3.uuid))
    assert _facturado(cod7) == {cod7.pk: D("4060.00")}  # 5,800.00 - 1,740.00

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, e1, MOTIVO)

    assert str(rechazo.value) == (
        "Sacarlo cambiaría lo facturado del pedido COD-7: desliga antes la factura que acredita."
    )
    assert Comprobante.objects.filter(pk=e1.pk).exists()
    assert _facturado(cod7) == {cod7.pk: D("4060.00")}
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])


def test_e1_no_encontrado_en_el_sat_sale(admin, compras, subir, cod7):
    a3 = _a3_ligada(subir, compras, cod7)
    (e1,) = subir(_e1(a3.uuid))
    Comprobante.objects.filter(pk=e1.pk).update(
        estado="No Encontrado", consultado_en=timezone.now()
    )

    sacar_comprobantes.sacar(admin, e1, MOTIVO)

    assert not Comprobante.objects.filter(pk=e1.pk).exists()
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}


def test_e1_que_acredita_una_factura_por_ligar_sale(admin, compras, subir, cod7):
    a3 = _a3_ligada(subir, compras, cod7)
    (a1,) = subir(_a1())
    (e1,) = subir(_e1(a1.uuid))

    sacar_comprobantes.sacar(admin, e1, MOTIVO)

    assert not Comprobante.objects.filter(pk=e1.pk).exists()
    assert ComprobanteSacado.objects.filter(uuid=uuid_del_egreso(1)).exists()
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}  # control: A3 sigue igual
    assert Cambio.objects.get(descripcion__startswith="Sacó de la app").descripcion.startswith(
        "Sacó de la app el egreso "
    )
    a3.refresh_from_db()
    assert a3.situacion == SituacionDeLaFactura.LIGADA


def test_e2_en_dolares_que_sustituye_a_e1_no_sale_porque_e1_volveria_a_restar(
    admin, compras, subir, cod7
):
    a3 = _a3_ligada(subir, compras, cod7)
    e2_en_dolares = egreso_por(2, "100.00", "16.00", (("04", uuid_del_egreso(1)),), moneda="USD")
    e1, e2 = subir(_e1(a3.uuid), e2_en_dolares)
    # E2 no resta (en dólares) y E1 tampoco: E2 lo sustituye.
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, e2, MOTIVO)

    assert "cambiaría lo facturado del pedido COD-7" in str(rechazo.value)
    assert Comprobante.objects.filter(pk__in=[e1.pk, e2.pk]).count() == 2
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}


def test_e3_en_dolares_que_sustituye_a_e2_que_hereda_de_e1_no_sale(admin, compras, subir, cod7):
    """E2 solo relaciona a E1: hereda lo que acredita E1. E3, en dólares, sustituye a E2: no
    resta, y E1 y E2 tampoco. Sin E3, E2 volvería a restar."""
    a3 = _a3_ligada(subir, compras, cod7)
    e2 = egreso_por(2, "1000.00", "160.00", (("04", uuid_del_egreso(1)),))  # $1,160.00
    e3 = egreso_por(3, "100.00", "16.00", (("04", uuid_del_egreso(2)),), moneda="USD")
    *_, e3 = subir(_e1(a3.uuid), e2, e3)
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, e3, MOTIVO)

    assert "cambiaría lo facturado del pedido COD-7" in str(rechazo.value)
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}
    assert Comprobante.objects.filter(pk=e3.pk).exists()


def test_el_de_en_medio_de_una_cadena_que_no_mueve_lo_facturado_sale(admin, compras, subir, cod7):
    """E3 sustituye a E2, que sustituye a E1: resta solo E3. Sin E2, E3 ya no acredita nada y E1
    vuelve a restar lo mismo: lo facturado no cambia, y sale."""
    a3 = _a3_ligada(subir, compras, cod7)
    e2 = egreso_por(2, "1500.00", "240.00", (("04", uuid_del_egreso(1)),))
    e3 = egreso_por(3, "1500.00", "240.00", (("04", uuid_del_egreso(2)),))
    _, de_en_medio, _ = subir(_e1(a3.uuid), e2, e3)
    assert _facturado(cod7) == {cod7.pk: D("4060.00")}

    sacar_comprobantes.sacar(admin, de_en_medio, MOTIVO)

    assert not Comprobante.objects.filter(pk=de_en_medio.pk).exists()
    assert _facturado(cod7) == {cod7.pk: D("4060.00")}


def test_e1_no_sale_si_sin_el_quien_lo_sustituye_restaria_de_otro_pedido(
    admin, compras, subir, cod7, cod8
):
    """E1 acredita a A3, del COD-7; E2, a A4, del COD-8. E3 sustituye a los dos y no relaciona
    nada más: hereda lo que acreditan, que es de dos pedidos, y no resta de ninguno. Sin E1
    heredaría solo de E2 y restaría del COD-8, al que E1 no relaciona: se llega subiendo por su
    cadena (quien lo sustituye) y bajando otra vez (a quién más sustituye ese)."""
    a3 = _a3_ligada(subir, compras, cod7)
    (a4,) = subir(factura_por(4, "3000.00", "480.00"))  # $3,480.00
    facturas.ligar(compras, a4, cod8)
    e2 = egreso_por(2, "1000.00", "160.00", (("01", a4.uuid),))  # $1,160.00
    e3 = egreso_por(  # $580.00
        3, "500.00", "80.00", (("04", uuid_del_egreso(1)), ("04", uuid_del_egreso(2)))
    )
    e1, *_ = subir(_e1(a3.uuid), e2, e3)
    como_estaba = {cod7.pk: D("5800.00"), cod8.pk: D("3480.00")}
    assert _facturado(cod7, cod8) == como_estaba

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, e1, MOTIVO)

    assert "cambiaría lo facturado del pedido COD-8" in str(rechazo.value)
    assert Comprobante.objects.filter(pk=e1.pk).exists()
    assert _facturado(cod7, cod8) == como_estaba
    assert not ComprobanteSacado.objects.exists()


def test_un_complemento_de_pago_sale(admin, subir, archivos_en_memoria):
    (pago,) = subir(xml("pago"))

    sacar_comprobantes.sacar(admin, pago, MOTIVO)

    assert not Comprobante.objects.filter(pk=pago.pk).exists()
    assert ComprobanteSacado.objects.filter(uuid=pago.uuid).exists()
    assert _sacadas() == [
        f"Sacó de la app el complemento de pago {pago.folio_mostrado} de María Rosales Gómez "
        f"(UUID {pago.uuid}): El proveedor dice que no la timbró."
    ]


def test_sacar_una_sustituta_s_por_ligar_deja_contando_a_a1(admin, compras, subir, cod7):
    (a1,) = subir(_a1())
    facturas.ligar(compras, a1, cod7)
    # Vale $2,320.00, más que A1: no se liga sola, diga lo que diga el SAT.
    s = factura_por(9, "2000.00", "320.00", relaciona=(("04", A1),))
    (sustituta,) = subir(s)
    sustituta.refresh_from_db()
    assert sustituta.situacion == SituacionDeLaFactura.POR_LIGAR

    sacar_comprobantes.sacar(admin, sustituta, MOTIVO)

    assert not Comprobante.objects.filter(pk=sustituta.pk).exists()
    a1.refresh_from_db()
    assert (a1.situacion, a1.pedido) == (SituacionDeLaFactura.LIGADA, cod7)
    assert _facturado(cod7) == {cod7.pk: D("2088.00")}


def test_la_por_ligar_no_sale_si_sin_ella_un_egreso_empezaria_a_restar(admin, compras, subir, cod7):
    """E1 acredita a A3, del COD-7, y relaciona con 04 a A2, por ligar: con A2 en la app acredita
    a las dos y no resta. Sin A2 acreditaría solo a A3 y restaría del COD-7."""
    a3 = _a3_ligada(subir, compras, cod7)
    (a2,) = subir(factura_por(2, "1000.00", "160.00"))
    subir(egreso_por(1, "1500.00", "240.00", (("01", a3.uuid), ("04", a2.uuid))))
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, a2, MOTIVO)

    assert str(rechazo.value) == (
        "Sacarla cambiaría lo facturado del pedido COD-7: desliga antes la factura de ese pedido "
        "que un egreso relaciona junto con ella."
    )
    assert Comprobante.objects.filter(pk=a2.pk).exists()
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])
    # Control: con A3 desligada ya no mueve lo facturado de ningún pedido, y sale.
    facturas.desligar(compras, a3, cod7)
    sacar_comprobantes.sacar(admin, a2, MOTIVO)
    assert not Comprobante.objects.filter(pk=a2.pk).exists()


def test_la_por_ligar_no_sale_si_sin_ella_el_egreso_que_sustituye_a_su_egreso_restaria(
    admin, compras, subir, cod8
):
    """E1 relaciona con 04 solo a A2, por ligar, y E3 acredita solo a A4, del COD-8. E2 sustituye
    a los dos y no relaciona nada más: hereda a A2 y a A4, que no son de un mismo pedido, y no
    resta. Sin A2, E1 no acreditaría nada y E2 heredaría solo a A4: restaría del COD-8, al que E1
    no relaciona; se llega por su cadena (quien lo sustituye, y a quién más sustituye ese)."""
    (a4,) = subir(factura_por(4, "3000.00", "480.00"))  # $3,480.00
    facturas.ligar(compras, a4, cod8)
    (a2,) = subir(factura_por(2, "1000.00", "160.00"))
    e3 = egreso_por(3, "1000.00", "160.00", (("01", a4.uuid),))  # $1,160.00
    e2 = egreso_por(  # $580.00
        2, "500.00", "80.00", (("04", uuid_del_egreso(1)), ("04", uuid_del_egreso(3)))
    )
    e1 = egreso_por(1, "1500.00", "240.00", (("04", a2.uuid),))  # $1,740.00
    subir(e1, e3, e2)
    assert _facturado(cod8) == {cod8.pk: D("3480.00")}

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, a2, MOTIVO)

    assert str(rechazo.value) == (
        "Sacarla cambiaría lo facturado del pedido COD-8: desliga antes la factura de ese pedido "
        "que un egreso relaciona junto con ella."
    )
    assert Comprobante.objects.filter(pk=a2.pk).exists()
    assert _facturado(cod8) == {cod8.pk: D("3480.00")}
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])
    # Control: con A4 desligada ya no mueve lo facturado de ningún pedido, y sale.
    facturas.desligar(compras, a4, cod8)
    sacar_comprobantes.sacar(admin, a2, MOTIVO)
    assert not Comprobante.objects.filter(pk=a2.pk).exists()


def test_la_por_ligar_de_otro_emisor_no_sale_si_sin_ella_un_egreso_dejaria_de_restar(
    admin, compras, subir, cod7
):
    """E1 acredita a A3, del COD-7, y a F2, que está en la app con otro emisor: lo de otro emisor
    no se toma en cuenta, y E1 resta del COD-7. Sin F2 acreditaría una factura sin subir y
    dejaría de restar."""
    a3 = _a3_ligada(subir, compras, cod7)
    (f2,) = subir(factura_por(2, "1000.00", "160.00"))
    Comprobante.objects.filter(pk=f2.pk).update(rfc_emisor=OTRO_EMISOR)
    subir(_e1(a3.uuid, f2.uuid))
    assert _facturado(cod7) == {cod7.pk: D("4060.00")}  # 5,800.00 - 1,740.00

    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(admin, f2, MOTIVO)

    assert "Sacarla cambiaría lo facturado del pedido COD-7" in str(rechazo.value)
    assert Comprobante.objects.filter(pk=f2.pk).exists()
    assert _facturado(cod7) == {cod7.pk: D("4060.00")}
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])


def test_la_por_ligar_que_un_egreso_acredita_junto_con_una_ligada_sale_si_nada_cambia(
    admin, compras, subir, cod7
):
    """E1 acredita a A3, del COD-7, y a A1, por ligar: no resta, y sin A1 tampoco (acreditaría
    una factura sin subir)."""
    a3 = _a3_ligada(subir, compras, cod7)
    (a1,) = subir(_a1())
    subir(_e1(a3.uuid, a1.uuid))
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}

    sacar_comprobantes.sacar(admin, a1, MOTIVO)

    assert not Comprobante.objects.filter(pk=a1.pk).exists()
    assert _facturado(cod7) == {cod7.pk: D("5800.00")}


# La que sustituye a una desligada con pagos: mientras esté en la app, esa no cuenta y sus pagos se
# quedan en su último pedido.


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _pagada_y_desligada(c, factura: str, monto: str) -> None:
    """Del PE-10: se paga `monto` de `factura` y Tomás la desliga."""
    transferencia(c.rosa, (c[factura], monto), fecha=datetime.date(2026, 12, 9))
    facturas.desligar(c.tomas, c[factura], c["PE-10"])


def _no_sale(c, factura: Comprobante) -> str:
    """El motivo con que se rechaza sacar `factura`, que sigue en la app sin registro de sacada."""
    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        sacar_comprobantes.sacar(c.admin, factura, MOTIVO)
    assert Comprobante.objects.filter(pk=factura.pk).exists()
    assert (ComprobanteSacado.objects.count(), _sacadas()) == (0, [])
    return str(rechazo.value)


@pytest.mark.parametrize("marcada", [False, True], ids=["por-ligar", "no-es-de-pedido"])
def test_f103_no_sale_si_sin_ella_pe10_volveria_a_deber_los_4000_de_f102(c, marcada):
    """F-103, por ligar, sustituye a F-102, desligada del PE-10 con $4,000.00 pagados: el PE-10 debe
    $16,000.00. Sin F-103, F-102 volvería a contar y se llevaría su pago: el PE-10 debería
    $20,000.00."""
    _pagada_y_desligada(c, "F-102", "4000.00")
    if marcada:
        facturas.marcar(c.tomas, c["F-102"])
    f103 = c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"])
    como_estaba = {"F-101": D("2000.00"), "por facturar": D("14000.00"), "a favor": D("0.00")}
    assert saldos_de(c["PE-10"]) == como_estaba

    assert _no_sale(c, f103) == (
        "Sacarla cambiaría lo pagado del pedido PE-10: la factura F-102, a la que sustituye, "
        "volvería a contar y se llevaría sus pagos."
    )
    assert saldos_de(c["PE-10"]) == como_estaba


def test_f103_no_sale_si_sin_ella_pe10_cancelado_perderia_lo_que_tiene_a_favor(c):
    _pagada_y_desligada(c, "F-102", "4000.00")
    f103 = c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"])
    pedidos.cancelar(c.g_torre.compras, c["PE-10"], "Ya no se ocupa")
    assert saldos_de(c["PE-10"]) == {"a favor": D("4000.00")}

    assert "cambiaría lo pagado del pedido PE-10" in _no_sale(c, f103)
    assert saldos_de(c["PE-10"]) == {"a favor": D("4000.00")}


def test_el_rechazo_nombra_solo_a_las_que_volverian_a_contar_con_pagos(c):
    """F-103 sustituye a F-101, a F-102 y a F-104. A F-104, también pagada y desligada del PE-10, la
    sustituye además F-105: sin F-103 seguiría sin contar."""
    f104 = c.otra_factura("104", "1500.00", dia=4, ligada_a="PE-10")
    f103 = c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"])
    for otra in (c["F-101"], f104):
        CfdiRelacionado.objects.create(
            comprobante=f103, tipo_relacion=cuadre.SUSTITUCION, uuid=otra.uuid
        )
    for factura, monto in (("F-101", "2500.00"), ("F-102", "4000.00"), ("F-104", "1500.00")):
        _pagada_y_desligada(c, factura, monto)
    c.otra_factura("105", "9500.00", dia=7, sustituye=f104)
    assert por_pagar.de(c["PE-10"]).pagado == D("8000.00")

    assert _no_sale(c, f103) == (
        "Sacarla cambiaría lo pagado del pedido PE-10: las facturas F-101 y F-102, a las que "
        "sustituye, volverían a contar y se llevarían sus pagos."
    )
    assert por_pagar.de(c["PE-10"]).pagado == D("8000.00")


def _sin_pagos(c) -> None:
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])


def _con_f102_ligada(c) -> None:
    """Ligada, cuenta mientras F-103 siga por ligar."""
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=datetime.date(2026, 12, 9))


def _con_otra_que_tambien_la_sustituye(c) -> None:
    _pagada_y_desligada(c, "F-102", "4000.00")
    c.otra_factura("105", "9500.00", dia=7, sustituye=c["F-102"])


def _con_f103_cancelada(c) -> None:
    """Cancelada en el SAT, ya no sustituye: F-102 cuenta y su pago ya se fue con ella."""
    _pagada_y_desligada(c, "F-102", "4000.00")
    en_el_sat(c["F-103"])


@pytest.mark.parametrize(
    ("armar", "debe"),
    [
        (_sin_pagos, "20000.00"),
        (_con_f102_ligada, "15940.00"),
        (_con_otra_que_tambien_la_sustituye, "16000.00"),
        (_con_f103_cancelada, "20000.00"),
    ],
)
def test_f103_que_sustituye_a_f102_sale_si_pe10_sigue_debiendo_lo_mismo(c, armar, debe):
    f103 = c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"])
    assert f103.situacion == SituacionDeLaFactura.POR_LIGAR
    armar(c)
    assert por_pagar.de(c["PE-10"]).por_pagar == D(debe)

    sacar_comprobantes.sacar(c.admin, f103, MOTIVO)

    assert not Comprobante.objects.filter(pk=f103.pk).exists()
    assert por_pagar.de(c["PE-10"]).por_pagar == D(debe)


def test_el_que_ya_salio_dice_ya_salio(admin, subir):
    (a1,) = subir(_a1())
    sacar_comprobantes.sacar(admin, a1, MOTIVO)

    with pytest.raises(sacar_comprobantes.YaSalio) as ya_salio:
        sacar_comprobantes.sacar(admin, a1, "Otra vez")

    assert str(ya_salio.value) == "Ese comprobante ya salió de la app."
    assert len(_sacadas()) == 1
    assert ComprobanteSacado.objects.get().motivo == MOTIVO


# Que no vuelva solo.


def test_el_script_lo_rechaza_con_el_dia_en_que_se_saco_y_su_motivo(admin, subir):
    (a1,) = subir(_a1())
    sacar_comprobantes.sacar(admin, a1, MOTIVO)
    # A las 23:40 del 18 de diciembre en la hora de la app: el día es el 18, no el 19 en UTC.
    a_las_23_40 = timezone.make_aware(datetime.datetime(2026, 12, 18, 23, 40))
    ComprobanteSacado.objects.update(sacado_en=a_las_23_40)

    (resultado,) = facturas.subir(admin, [("A1.xml", _a1())], por_el_script=True)

    assert (resultado.que_paso, resultado.motivo) == (
        facturas.QuePaso.RECHAZADA,
        "Lo sacó el administrador el 18/12/2026: El proveedor dice que no la timbró.",
    )
    assert not Comprobante.objects.filter(uuid=A1).exists()
    assert ComprobanteSacado.objects.filter(uuid=A1).exists()


def test_subido_a_mano_vuelve_a_entrar_por_ligar_y_lo_dice_el_historial(admin, compras, subir):
    (a1,) = subir(_a1())
    facturas.marcar(compras, a1)  # la marca no vuelve con ella
    sacar_comprobantes.sacar(admin, a1, MOTIVO)

    (otra_vez,) = subir(_a1())

    assert (otra_vez.uuid, otra_vez.situacion) == (A1, SituacionDeLaFactura.POR_LIGAR)
    assert not ComprobanteSacado.objects.exists()
    volvio = Cambio.objects.filter(descripcion__startswith="Volvió a entrar")
    assert list(volvio.values_list("descripcion", flat=True)) == [
        f"Volvió a entrar el comprobante A1 de María Rosales Gómez (UUID {A1}) que se había sacado."
    ]
    # Ya no está sacado: el script lo encuentra repetido.
    (del_script,) = facturas.subir(admin, [("A1.xml", _a1())], por_el_script=True)
    assert del_script.que_paso == facturas.QuePaso.REPETIDA


def test_subido_a_mano_sin_cumplir_la_regla_sigue_sacado(admin, rosales, subir):
    (a1,) = subir(_a1())
    sacar_comprobantes.sacar(admin, a1, MOTIVO)
    rosales.validado_en = None
    rosales.save(update_fields=["validado_en"])

    (resultado,) = facturas.subir(admin, [("A1.xml", _a1())])

    assert resultado.que_paso == facturas.QuePaso.RECHAZADA
    assert ComprobanteSacado.objects.filter(uuid=A1).exists()
    assert not Cambio.objects.filter(descripcion__startswith="Volvió a entrar").exists()


# Ligar y sacar a la vez.


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_sacar_mientras_se_liga_la_encuentra_ligada(monkeypatch, admin, compras, subir, cod7):
    (a1,) = subir(_a1())
    ya_ligada = hilos.detener(monkeypatch, facturas.historial, "registrar")

    liga, saca = hilos.la_segunda_espera(
        ya_ligada,
        lambda: facturas.ligar(compras, a1, cod7),
        lambda: sacar_comprobantes.sacar(admin, a1, MOTIVO),
    )

    liga.resultado()
    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        saca.resultado()
    assert "está ligada al pedido COD-7" in str(rechazo.value)
    a1.refresh_from_db()
    assert (a1.situacion, a1.pedido) == (SituacionDeLaFactura.LIGADA, cod7)
    assert not ComprobanteSacado.objects.exists()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_ligar_mientras_se_saca_ya_no_la_encuentra(monkeypatch, admin, compras, subir, cod7):
    (a1,) = subir(_a1())
    ya_sacada = hilos.detener(monkeypatch, sacar_comprobantes.historial, "registrar")

    saca, liga = hilos.la_segunda_espera(
        ya_sacada,
        lambda: sacar_comprobantes.sacar(admin, a1, MOTIVO),
        lambda: facturas.ligar(compras, a1, cod7),
    )

    saca.resultado()
    with pytest.raises(Comprobante.DoesNotExist):  # la pantalla dice que ya no está
        liga.resultado()
    assert not Comprobante.objects.filter(uuid=A1).exists()
    assert ComprobanteSacado.objects.filter(uuid=A1).exists()
    assert not Cambio.objects.filter(descripcion__startswith="Ligó").exists()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_sacar_un_egreso_espera_al_pedido_de_la_factura_que_acredita(
    monkeypatch, admin, compras, subir, cod7
):
    """Sacar E1 toma primero el pedido de A3, la ligada que acredita (ADR 0010): espera a quien
    la está desligando y, ya desligada, E1 no mueve lo facturado de ningún pedido y sale."""
    a3 = _a3_ligada(subir, compras, cod7)
    (e1,) = subir(_e1(a3.uuid))
    ya_desligada = hilos.detener(monkeypatch, facturas.historial, "registrar")

    desliga, saca = hilos.la_segunda_espera(
        ya_desligada,
        lambda: facturas.desligar(compras, a3, cod7),
        lambda: sacar_comprobantes.sacar(admin, e1, MOTIVO),
    )

    desliga.resultado()
    saca.resultado()
    assert not Comprobante.objects.filter(pk=e1.pk).exists()
    a3.refresh_from_db()
    assert a3.situacion == SituacionDeLaFactura.POR_LIGAR
    assert _facturado(cod7) == {}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_sacar_la_sustituta_espera_al_pedido_de_la_que_sustituye(monkeypatch, c):
    """Sacar F-103 toma primero el PE-10, el de F-102, a la que sustituye (ADR 0010): espera a quien
    la está desligando y, ya desligada con sus pagos en el PE-10, F-103 no sale."""
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=datetime.date(2026, 12, 9))
    f103 = c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"])
    ya_desligada = hilos.detener(monkeypatch, facturas.historial, "registrar")

    desliga, saca = hilos.la_segunda_espera(
        ya_desligada,
        lambda: facturas.desligar(c.tomas, c["F-102"], c["PE-10"]),
        lambda: sacar_comprobantes.sacar(c.admin, f103, MOTIVO),
    )

    desliga.resultado()
    with pytest.raises(sacar_comprobantes.SacarRechazado) as rechazo:
        saca.resultado()
    assert "cambiaría lo pagado del pedido PE-10" in str(rechazo.value)
    assert Comprobante.objects.filter(pk=f103.pk).exists()
    assert por_pagar.de(c["PE-10"]).por_pagar == D("16000.00")


# La pantalla.


def _bandeja(client, usuario, demo, pestana, factura=None) -> str:
    client.force_login(usuario)
    elegida = f"&factura={factura.pk}" if factura else ""
    url = f"{reverse('compras:facturas')}?empresa={demo.pk}&pestana={pestana}{elegida}"
    return client.get(url).content.decode()


def test_el_administrador_llega_desde_el_detalle_y_desde_cada_egreso_o_pago(
    client, admin, demo, subir
):
    a1, e1, pago = subir(_a1(), _e1(A1), xml("pago"))

    detalle = elemento(_bandeja(client, admin, demo, "por_ligar", a1), "[data-detalle]")
    renglones = elementos(_bandeja(client, admin, demo, "egresos_y_pagos"), "[data-egreso-o-pago]")

    assert reverse("compras:sacar_comprobante", args=[a1.pk]) in elemento(detalle, "[data-sacar]")
    assert [elemento(r, "[data-sacar]") for r in renglones] == [
        f'<a href="{reverse("compras:sacar_comprobante", args=[c.pk])}" data-sacar>'
        "Sacar de la app</a>"
        for c in sorted([e1, pago], key=lambda c: (c.fecha_emision, c.pk))
    ]


def test_el_detalle_de_la_ligada_no_ofrece_sacarla(client, admin, compras, demo, subir, cod7):
    a3 = _a3_ligada(subir, compras, cod7)
    (a1,) = subir(_a1())

    de_la_ligada = elemento(_bandeja(client, admin, demo, "ligadas", a3), "[data-detalle]")
    de_la_por_ligar = elemento(_bandeja(client, admin, demo, "por_ligar", a1), "[data-detalle]")

    assert "A3" in de_la_ligada and "data-sacar" not in de_la_ligada
    assert "A1" in de_la_por_ligar and "data-sacar" in de_la_por_ligar  # control


def test_el_detalle_de_la_que_algun_pago_nombra_no_ofrece_sacarla(client, c):
    _pagada_y_desligada(c, "F-102", "4000.00")
    f103 = c.otra_factura("103", "9000.00", dia=6)

    de_f102, de_f103 = (
        elemento(_bandeja(client, c.admin, c.encinal, "por_ligar", factura), "[data-detalle]")
        for factura in (c["F-102"], f103)
    )

    assert "Con pagos de $4,000.00" in elemento(de_f102, "[data-con-pagos]")
    assert "data-sacar" not in de_f102
    assert reverse("compras:sacar_comprobante", args=[f103.pk]) in elemento(de_f103, "[data-sacar]")


def test_la_pantalla_muestra_sus_datos_y_el_motivo(client, admin, subir):
    (a1,) = subir(_a1())
    client.force_login(admin)

    html = client.get(reverse("compras:sacar_comprobante", args=[a1.pk])).content.decode()

    datos = elemento(html, "[data-comprobante]")
    assert "A1" in datos and A1 in datos and "María Rosales Gómez" in datos
    assert 'name="motivo"' in elemento(datos, "[data-sacar]")
    assert "Sacar de la app</button>" in elemento(datos, "[data-sacar]")


def test_por_la_pantalla_sale_y_vuelve_a_la_bandeja(client, admin, demo, subir):
    (a1,) = subir(_a1())
    client.force_login(admin)

    respuesta = client.post(
        reverse("compras:sacar_comprobante", args=[a1.pk]), {"motivo": MOTIVO}, follow=True
    )

    assert mensajes(respuesta.content.decode()) == ["Sacaste de la app la factura A1."]
    assert respuesta.redirect_chain[-1][0].startswith(
        f"{reverse('compras:facturas')}?empresa={demo.pk}&pestana=por_ligar"
    )
    assert not Comprobante.objects.filter(pk=a1.pk).exists()


def test_por_la_pantalla_sin_motivo_dice_por_que_y_no_cambia_nada(client, admin, subir):
    (a1,) = subir(_a1())
    client.force_login(admin)

    respuesta = client.post(reverse("compras:sacar_comprobante", args=[a1.pk]), {"motivo": "  "})

    assert respuesta.status_code == 200
    assert "Escribe el motivo." in elemento(respuesta.content.decode(), "[data-rechazo]")
    assert Comprobante.objects.filter(pk=a1.pk).exists()


def test_un_usuario_de_compras_no_ve_el_enlace_y_le_dan_403(client, admin, compras, demo, subir):
    a1, e1 = subir(_a1(), _e1(A1))

    por_ligar = _bandeja(client, compras, demo, "por_ligar", a1)
    egresos = _bandeja(client, compras, demo, "egresos_y_pagos")
    url = reverse("compras:sacar_comprobante", args=[a1.pk])
    al_abrir = client.get(url)
    al_enviar = client.post(url, {"motivo": MOTIVO})

    # Control: ve la factura y el egreso en su bandeja.
    assert "A1" in elemento(por_ligar, "[data-detalle]")
    assert len(elementos(egresos, "[data-egreso-o-pago]")) == 1
    assert "data-sacar" not in por_ligar and "data-sacar" not in egresos
    assert (al_abrir.status_code, al_enviar.status_code) == (403, 403)
    assert Comprobante.objects.filter(pk__in=[a1.pk, e1.pk]).count() == 2
    assert not ComprobanteSacado.objects.exists()


def test_el_doble_clic_dice_ya_salio_y_no_deja_otro_renglon(client, admin, subir):
    (a1,) = subir(_a1())
    client.force_login(admin)
    url = reverse("compras:sacar_comprobante", args=[a1.pk])

    primero = client.post(url, {"motivo": MOTIVO}, follow=True)
    segundo = client.post(url, {"motivo": MOTIVO}, follow=True)

    assert mensajes(primero.content.decode()) == ["Sacaste de la app la factura A1."]

    assert mensajes(segundo.content.decode()) == ["Ese comprobante ya salió de la app."]
    assert len(_sacadas()) == 1
    assert ComprobanteSacado.objects.count() == 1
