"""El estatus de las facturas en el SAT (#459): se consulta al subirlas y al revisarlo a mano, con
su tiempo límite; una cancelada sale del cuadre y ya no se liga, y una que no se pudo consultar
cuenta como vigente.

El SAT es el doble en memoria (`sat_en_memoria`, en `conftest.py`): responde «Vigente» a todo,
salvo lo que la prueba le pide. El pedido y sus cifras son los de `test_cuadre`.
"""

from decimal import Decimal as D

import pytest
from django.utils import timezone

from cfdi.estatus import Estatus
from cfdi.memoria import CANCELADO
from compras import cuadre, facturas
from compras.models import CfdiRelacionado, Comprobante
from compras.tests import test_cuadre as base
from compras.tests.cfdis import (
    egreso_por,
    factura_por,
    facturas_distintas,
    uuid_de_la_factura,
    uuid_del_egreso,
    xml,
)

pytestmark = pytest.mark.django_db

g, admin, contabilidad, demo, rosales = (
    base.g,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
)

UUID_DEL_INGRESO = "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
UUID_DEL_EGRESO = "0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40"

# Una respuesta con cada campo distinto de los de las demás.
EN_PROCESO = Estatus(
    codigo_estatus="S - Comprobante obtenido satisfactoriamente.",
    estado="Vigente",
    es_cancelable="Cancelable con aceptación",
    estatus_cancelacion="En proceso",
    validacion_efos="201",
)


def _consultados(sat_en_memoria) -> list[str]:
    """Los UUID que recibió el SAT, en orden."""
    return [e.split("&")[0].removeprefix("?id=") for e in sat_en_memoria.expresiones]


def _sat(comprobante) -> tuple:
    comprobante.refresh_from_db()
    return (
        comprobante.codigo_estatus,
        comprobante.estado,
        comprobante.es_cancelable,
        comprobante.estatus_cancelacion,
        comprobante.validacion_efos,
    )


def test_al_subir_consulta_cada_comprobante_nuevo_y_guarda_la_respuesta_y_cuando(
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    sat_en_memoria.responder(UUID_DEL_INGRESO, EN_PROCESO)
    antes = timezone.now()

    ingreso, egreso = facturas.subir(
        admin, [("A1532.xml", xml("ingreso")), ("NC88.xml", xml("egreso"))]
    )

    assert _sat(ingreso.comprobante) == (
        "S - Comprobante obtenido satisfactoriamente.",
        "Vigente",
        "Cancelable con aceptación",
        "En proceso",
        "201",
    )
    assert _sat(egreso.comprobante)[1] == "Vigente"
    for nuevo in (ingreso.comprobante, egreso.comprobante):
        assert antes <= nuevo.consultado_en <= timezone.now()
    assert sat_en_memoria.expresiones[0] == (
        f"?id={UUID_DEL_INGRESO}&re=ROGM750312K45&rr=COD150311QX2&tt=9847.18&fe=q7Lw3A=="
    )

    # Uno repetido no se vuelve a consultar.
    (repetido,) = facturas.subir(admin, [("A1532.xml", xml("ingreso"))])

    assert repetido.que_paso == facturas.QuePaso.REPETIDA
    assert len(sat_en_memoria.expresiones) == 2


def test_una_repetida_que_nunca_se_consulto_se_consulta_al_volver_a_llegar(
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    facturas.subir(admin, [("A1532.xml", xml("ingreso"))])  # consultada: vigente
    sat_en_memoria.sin_respuesta.add(UUID_DEL_EGRESO)
    (subido,) = facturas.subir(admin, [("NC88.xml", xml("egreso"))])
    egreso = Comprobante.objects.get(pk=subido.comprobante.pk)
    assert egreso.sin_consultar
    sat_en_memoria.sin_respuesta.clear()
    sat_en_memoria.responder(UUID_DEL_EGRESO, EN_PROCESO)
    consultas, antes = len(sat_en_memoria.expresiones), timezone.now()

    resultados = facturas.subir(
        admin, [("A1532.xml", xml("ingreso")), ("copia de NC88.xml", xml("egreso"))]
    )

    assert [r.que_paso for r in resultados] == [facturas.QuePaso.REPETIDA] * 2
    assert _sat(egreso) == (
        "S - Comprobante obtenido satisfactoriamente.",
        "Vigente",
        "Cancelable con aceptación",
        "En proceso",
        "201",
    )
    assert antes <= egreso.consultado_en <= timezone.now()
    # Control: la repetida ya consultada no se vuelve a consultar; solo el egreso.
    (consulta,) = sat_en_memoria.expresiones[consultas:]
    assert consulta.startswith(f"?id={UUID_DEL_EGRESO}&")


def test_al_subir_tambien_consulta_la_de_un_emisor_sin_registrar(
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    sat_en_memoria.responder("A7D2E4B9-1C3F-4E6A-8B5D-2F9C0E1A4B73", CANCELADO)

    oculta, registrada = facturas.subir(
        admin,
        [
            (
                "G77.xml",
                xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", emisor="GOPJ800101AB3"),
            ),
            ("A1532.xml", xml("ingreso")),
        ],
    )

    assert oculta.que_paso == facturas.QuePaso.SIN_MOSTRAR
    oculta.comprobante.refresh_from_db()
    assert (oculta.comprobante.estado, oculta.comprobante.sin_consultar) == ("Cancelado", False)
    # Control: la del proveedor registrado, también.
    assert _sat(registrada.comprobante)[1] == "Vigente"
    assert len(sat_en_memoria.expresiones) == 2


def test_si_el_sat_no_responde_queda_sin_consultar_y_cuenta_en_el_cuadre_como_vigente(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    sat_en_memoria.caido = True

    (factura,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))

    factura.refresh_from_db()
    assert (factura.sin_consultar, factura.estatus) == (True, "Sin consultar")
    assert cuadre.de(pedido).facturado == D("1740.00")


def test_con_un_limite_corto_las_que_no_alcanzaron_quedan_sin_consultar_y_la_subida_termina(
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria, monkeypatch
):
    monkeypatch.setattr(facturas, "SEGUNDOS_PARA_CONSULTAR", 5)
    sat_en_memoria.tarda = 2  # la primera acaba a los 2 s; la segunda, a los 4

    resultados = facturas.subir(admin, facturas_distintas(1, 4))

    assert [r.que_paso for r in resultados] == [facturas.QuePaso.NUEVA] * 3
    # A la tercera solo le queda 1 s: se agota.
    assert [Comprobante.objects.get(pk=r.comprobante.pk).sin_consultar for r in resultados] == [
        False,
        False,
        True,
    ]


# Una cancelada.


def test_una_factura_cancelada_sigue_en_el_pedido_pero_sale_de_las_sumas_del_cuadre(
    g, admin, demo, rosales, contabilidad, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    vigente, cancelada = base._ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1500.00", "240.00"),  # 1,740.00
        factura_por(2, "800.00", "128.00", retenido="53.00"),  # 928.00; total 875.00
    )
    base._pagar(contabilidad, pedido, "1800.00")
    sat_en_memoria.responder(cancelada.uuid, CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)

    del_pedido = cuadre.de(pedido)

    assert del_pedido.facturas == [vigente, cancelada]
    assert [f.cancelado for f in del_pedido.facturas] == [False, True]
    assert (del_pedido.facturado, del_pedido.total_de_las_facturas) == (
        D("1740.00"),
        D("1740.00"),
    )
    assert [(d.tipo, d.monto) for d in del_pedido.diferencias] == [
        (cuadre.TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO, D("1740.00")),
        (cuadre.TipoDeDiferencia.PAGADO_SOBRE_FACTURADO, D("60.00")),
    ]
    # Lo ya facturado de los pedidos que se proponen tampoco la cuenta.
    assert cuadre.facturado([pedido]) == {pedido.pk: D("1740.00")}


def test_un_pedido_con_solo_una_cancelada_queda_sin_factura(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (factura,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))
    sat_en_memoria.responder(factura.uuid, CANCELADO)

    facturas.revisar_estatus_del_pedido(pedido)

    del_pedido = cuadre.de(pedido)
    assert (del_pedido.sin_factura, del_pedido.diferencias) == (True, [])


def test_una_factura_cancelada_ya_no_se_liga_y_una_vigente_si(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    sat_en_memoria.responder("9C0E2B7A-1D4F-4E6A-8B3C-000000000002", CANCELADO)
    vigente, cancelada = (
        r.comprobante
        for r in facturas.subir(
            admin,
            [
                ("A1.xml", factura_por(1, "100.00", "16.00")),
                ("A2.xml", factura_por(2, "100.00", "16.00")),
            ],
        )
    )

    with pytest.raises(facturas.FacturaRechazada, match="A2 está cancelada en el SAT"):
        facturas.ligar(g.compras, cancelada, pedido)

    cancelada.refresh_from_db()
    assert (cancelada.situacion, cancelada.pedido) == ("por_ligar", None)
    facturas.ligar(g.compras, vigente, pedido)
    assert cuadre.ligadas(pedido) == [vigente]


def test_un_egreso_cancelado_deja_de_restar_y_sigue_a_la_vista(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (factura,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))  # 1,740.00
    facturas.subir(
        admin, [("NC88.xml", egreso_por(88, "200.00", "32.00", (("01", factura.uuid),)))]
    )

    assert cuadre.de(pedido).facturado == D("1508.00")  # control: resta 232.00

    sat_en_memoria.responder(uuid_del_egreso(88), CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)

    del_pedido = cuadre.de(pedido)
    assert (del_pedido.facturado, del_pedido.egresos_que_restan) == (D("1740.00"), [])
    assert [(e.folio, e.cancelado) for e in del_pedido.egresos] == [("88", True)]


def test_un_egreso_que_solo_relaciona_facturas_canceladas_no_resta(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    cancelada, otra_cancelada, vigente = base._ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1000.00", "160.00"),  # 1,160.00
        factura_por(2, "300.00", "48.00"),  # 348.00
        factura_por(3, "1500.00", "240.00"),  # 1,740.00
    )
    facturas.subir(
        admin,
        [
            # De las dos canceladas: no hay de qué restar.
            (
                "NC88.xml",
                egreso_por(
                    88, "100.00", "16.00", (("01", cancelada.uuid), ("03", otra_cancelada.uuid))
                ),
            ),
            # De una cancelada y de la vigente: resta (control).
            (
                "NC89.xml",
                egreso_por(89, "50.00", "8.00", (("01", cancelada.uuid), ("01", vigente.uuid))),
            ),
        ],
    )
    for factura in (cancelada, otra_cancelada):
        sat_en_memoria.responder(factura.uuid, CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)

    del_pedido = cuadre.de(pedido)
    assert [e.folio for e in del_pedido.egresos] == ["88", "89"]  # los dos a la vista
    assert [e.folio for e in del_pedido.egresos_que_restan] == ["89"]
    assert del_pedido.facturado == D("1682.00")  # 1,740.00 - 58.00
    assert cuadre.facturado([pedido]) == {pedido.pk: D("1682.00")}

    # Solo con las canceladas, lo ya facturado queda en cero, no en negativo.
    facturas.desligar(g.compras, vigente)
    assert cuadre.facturado([pedido]) == {pedido.pk: D("0.00")}


def test_una_sustituta_cancelada_ya_no_sustituye_y_la_sustituida_vuelve_a_contar(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (vieja,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))  # 1,740.00
    (sustituta,) = facturas.subir(
        admin,
        [("A2.xml", factura_por(2, "1400.00", "224.00", relaciona=(("04", vieja.uuid),)))],
    )
    assert cuadre.de(pedido).facturado == D("1624.00")  # control: se ligó sola y la sustituye

    sat_en_memoria.responder(sustituta.comprobante.uuid, CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)

    del_pedido = cuadre.de(pedido)
    assert [(f.folio, f.sustituida, f.cancelado) for f in del_pedido.facturas] == [
        ("1", False, False),
        ("2", False, True),
    ]
    assert del_pedido.facturado == D("1740.00")


def test_la_cadena_de_una_factura_va_en_los_dos_sentidos_por_fecha_y_no_pasa_por_una_sin_subir(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """A1 sustituye a la A9, que no se ha subido; A2 a A1 y A3 a A2. A7 también sustituye a la A9,
    pero no es de la cadena de A1: la A9 no la continúa. La A3, cancelada en el SAT, se sube
    primero; la A2 queda «no es de pedido»."""
    sat_en_memoria.responder(uuid_de_la_factura(3), CANCELADO)
    a3, a2, a1, a7 = (
        r.comprobante
        for r in facturas.subir(
            admin,
            [
                (f"A{folio}.xml", factura_por(folio, "100.00", "16.00", fecha=fecha, relaciona=r))
                for folio, fecha, r in (
                    (3, "2026-10-24T10:00:00", (("04", uuid_de_la_factura(2)),)),
                    (2, "2026-10-22T10:00:00", (("04", uuid_de_la_factura(1)),)),
                    (1, "2026-10-20T10:00:00", (("04", uuid_de_la_factura(9)),)),
                    (7, "2026-10-21T10:00:00", (("04", uuid_de_la_factura(9)),)),
                )
            ],
        )
    )
    facturas.marcar(g.compras, a2)

    assert [f.folio for f in cuadre.cadena(a2)] == ["1", "3"]
    assert [f.folio for f in cuadre.cadena(a1)] == ["2", "3"]
    assert [f.folio for f in cuadre.cadena(a3)] == ["1", "2"]
    assert cuadre.cadena(a7) == []


def test_la_cadena_de_una_factura_solo_sigue_las_sustituciones_y_no_otra_relacion(
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """A2 sustituye a A1 («04») y aplica el anticipo A6 («07»); A8 es la nota de débito («02») de
    A2. A6 y A8 se relacionan con la cadena, pero no por una sustitución: no son de ella."""
    a1, a6, a2, a8 = (
        r.comprobante
        for r in facturas.subir(
            admin,
            [
                (f"A{folio}.xml", factura_por(folio, "100.00", "16.00", fecha=fecha, relaciona=r))
                for folio, fecha, r in (
                    (1, "2026-10-20T10:00:00", ()),
                    (6, "2026-10-21T10:00:00", ()),
                    (
                        2,
                        "2026-10-22T10:00:00",
                        (("04", uuid_de_la_factura(1)), ("07", uuid_de_la_factura(6))),
                    ),
                    (8, "2026-10-23T10:00:00", (("02", uuid_de_la_factura(2)),)),
                )
            ],
        )
    )

    assert [f.folio for f in cuadre.cadena(a1)] == ["2"]
    assert [f.folio for f in cuadre.cadena(a2)] == ["1"]
    assert cuadre.cadena(a6) == []
    assert cuadre.cadena(a8) == []
    # Control: las relaciones que no son sustitución sí se guardaron.
    assert sorted(
        (r.comprobante.folio, r.tipo_relacion, r.uuid)
        for r in CfdiRelacionado.objects.exclude(tipo_relacion="04")
    ) == [("2", "07", a6.uuid), ("8", "02", a2.uuid)]


def test_una_factura_cancelada_no_se_liga_sola_aunque_sustituya_a_una_ligada(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (vieja,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))
    sat_en_memoria.responder(uuid_de_la_factura(2), CANCELADO)

    cancelada, vigente = facturas.subir(
        admin,
        [
            ("A2.xml", factura_por(2, "1400.00", "224.00", relaciona=(("04", vieja.uuid),))),
            ("A3.xml", factura_por(3, "1300.00", "208.00", relaciona=(("04", vieja.uuid),))),
        ],
    )

    assert cancelada.motivo == ""
    assert Comprobante.objects.get(pk=cancelada.comprobante.pk).situacion == "por_ligar"
    # Control: la vigente sí se liga sola, y es la única que sustituye a la vieja.
    assert vigente.motivo == f"Se ligó sola al {pedido}: sustituye a A1."
    del_pedido = cuadre.de(pedido)
    assert [(f.folio, f.sustituida) for f in del_pedido.facturas] == [("1", True), ("3", False)]


# Revisar el estatus a mano.


def test_revisar_el_estatus_de_una_factura_lo_consulta_al_momento_y_si_no_responde_deja_el_que_tenia(  # noqa: E501
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    (subida,) = facturas.subir(admin, [("A1532.xml", xml("ingreso"))])  # vigente
    factura = Comprobante.objects.get(pk=subida.comprobante.pk)
    sat_en_memoria.responder(UUID_DEL_INGRESO, CANCELADO)

    assert facturas.revisar_estatus([factura]) == facturas.Revision(1, 1)

    factura.refresh_from_db()
    assert (factura.estado, factura.cancelado) == ("Cancelado", True)
    # El total, como lo guarda la base (9847.180000), va sin ceros de más.
    assert sat_en_memoria.expresiones[-1] == (
        f"?id={UUID_DEL_INGRESO}&re=ROGM750312K45&rr=COD150311QX2&tt=9847.18&fe=q7Lw3A=="
    )
    consultada = factura.consultado_en

    sat_en_memoria.caido = True

    assert facturas.revisar_estatus([factura]) == facturas.Revision(1, 0)

    factura.refresh_from_db()
    assert (factura.estado, factura.consultado_en) == ("Cancelado", consultada)


@pytest.mark.parametrize("con_el_89", [False, True])
def test_revisar_el_estatus_de_un_pedido_consulta_lo_que_lee_su_cuadre_y_nada_mas(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria, con_el_89
):
    """El pedido con A1532 y A1 ligadas y NC88, que relaciona A1532; otro pedido con A2; A3 por
    ligar, sin relaciones. Con el 89, que acredita A1 y A2, de dos pedidos: no sale en ningún
    bloque, pero relaciona una ligada."""
    pedido = base._pedido(g, rosales, demo)
    otro = base._pedido(g, rosales, demo, cemento="5")
    base._ligar(g, admin, pedido, xml("ingreso"), factura_por(1, "1500.00", "240.00"))
    base._ligar(g, admin, otro, factura_por(2, "800.00", "0"))
    facturas.subir(
        admin,
        [
            ("NC88.xml", xml("egreso")),  # relaciona al ingreso
            ("A3.xml", factura_por(3, "100.00", "16.00")),  # por ligar
        ],
    )
    del_pedido = [UUID_DEL_INGRESO, uuid_de_la_factura(1), UUID_DEL_EGRESO]
    if con_el_89:
        de_dos = (("01", uuid_de_la_factura(1)), ("01", uuid_de_la_factura(2)))
        facturas.subir(admin, [("NC89.xml", egreso_por(89, "50.00", "8.00", de_dos))])
        del_pedido.append(uuid_del_egreso(89))
    sat_en_memoria.expresiones.clear()

    revision = facturas.revisar_estatus_del_pedido(pedido)

    assert revision == facturas.Revision(len(del_pedido), len(del_pedido))
    consultados = _consultados(sat_en_memoria)
    assert sorted(consultados) == sorted(del_pedido)  # cada uno una vez; ni A2 ni A3


def test_revisar_el_estatus_de_un_pedido_consulta_una_vez_la_sustituta_ligada(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """Como CIMA-5 en la siembra de la guía: la vieja y su sustituta, que se ligó sola. La
    sustituta es ligada y sustituta a la vez: se consulta una vez."""
    pedido = base._pedido(g, rosales, demo)
    (vieja,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))
    (sustituta,) = facturas.subir(
        admin,
        [("A2.xml", factura_por(2, "1400.00", "224.00", relaciona=(("04", vieja.uuid),)))],
    )
    assert sustituta.motivo.startswith("Se ligó sola")  # control
    sat_en_memoria.expresiones.clear()

    assert facturas.revisar_estatus_del_pedido(pedido) == facturas.Revision(2, 2)
    assert _consultados(sat_en_memoria) == [
        vieja.uuid,
        sustituta.comprobante.uuid,
    ]


def test_revisar_el_estatus_de_un_pedido_consulta_una_vez_el_egreso_que_relaciona_dos_ligadas(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    una, otra = base._ligar(
        g, admin, pedido, factura_por(1, "1500.00", "240.00"), factura_por(2, "800.00", "0")
    )
    de_las_dos = (("01", una.uuid), ("01", otra.uuid))
    facturas.subir(admin, [("NC88.xml", egreso_por(88, "100.00", "16.00", de_las_dos))])
    sat_en_memoria.expresiones.clear()

    assert facturas.revisar_estatus_del_pedido(pedido) == facturas.Revision(3, 3)
    assert _consultados(sat_en_memoria) == [
        una.uuid,
        otra.uuid,
        uuid_del_egreso(88),
    ]


def test_revisar_el_estatus_de_un_pedido_consulta_por_fecha_de_emision_y_no_como_se_subieron(
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """A1, del 28 oct, se sube antes que A2, del 26; y el egreso 92, del 8 nov, antes que el 88,
    del 4 nov: el orden en que se guardaron no es el de sus fechas."""
    pedido = base._pedido(g, rosales, demo)
    a1, a2 = base._ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1500.00", "240.00", fecha="2026-10-28T10:00:00"),
        factura_por(2, "800.00", "128.00", fecha="2026-10-26T10:00:00"),
    )
    facturas.subir(
        admin,
        [
            (
                "NC92.xml",
                egreso_por(92, "100.00", "16.00", (("01", a1.uuid),), fecha="2026-11-08T10:15:00"),
            ),
            ("NC88.xml", egreso_por(88, "50.00", "8.00", (("01", a2.uuid),))),  # del 4 nov
        ],
    )
    sat_en_memoria.expresiones.clear()

    assert facturas.revisar_estatus_del_pedido(pedido) == facturas.Revision(4, 4)
    assert _consultados(sat_en_memoria) == [
        a2.uuid,
        a1.uuid,
        uuid_del_egreso(88),
        uuid_del_egreso(92),
    ]


def test_revisar_el_estatus_de_un_pedido_vuelve_a_consultar_los_egresos_que_la_app_ya_tiene_por_cancelados(  # noqa: E501
    g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """El 88 acredita A1 y el 90 lo sustituye. La primera revisión los deja cancelados en la app;
    la segunda los vuelve a consultar: el de su bloque y el que va después en su cadena."""
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    el_88, el_90 = base._subir(admin, base._el_88(a1), base._el_90())
    for cancelado in (el_88, el_90):
        sat_en_memoria.responder(cancelado.uuid, CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)
    assert [Comprobante.objects.get(pk=e.pk).cancelado for e in (el_88, el_90)] == [True, True]
    sat_en_memoria.expresiones.clear()

    assert facturas.revisar_estatus_del_pedido(pedido) == facturas.Revision(3, 3)
    assert _consultados(sat_en_memoria) == [a1.uuid, el_88.uuid, el_90.uuid]
