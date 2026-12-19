"""Subir facturas (`compras.facturas.subir`): cada XML nuevo queda guardado con todo lo que trae y
con su XML original en el bucket, en la empresa de su RFC receptor; uno repetido no cambia nada.

Los XML son los inventados del lector (`compras/tests/cfdis.py`); sus cifras están en el
comentario de cada archivo.
"""

import datetime
import io
import zipfile
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from compras import empresas, facturas
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    ConceptoDelComprobante,
    DocumentoPagado,
    ImpuestoDelConcepto,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.cfdis import EMISOR, RECEPTOR, en_zip, facturas_distintas, xml
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_usuario
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

CENTRO = ZoneInfo("America/Mexico_City")
INGRESO = xml("ingreso")
OTRO = "GOPJ800101AB3"  # un emisor que no es proveedor registrado


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def demo(admin):
    """La empresa a la que van los XML de prueba."""
    return empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)


@pytest.fixture
def rosales(admin, demo):
    """La emisora de los XML de prueba: proveedor validado, con un pedido emitido de la Obra
    Demo."""
    return proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)


def test_un_ingreso_queda_como_factura_nueva_por_ligar_con_todo_lo_que_trae(
    admin, demo, rosales, archivos_en_memoria
):
    antes = timezone.now()

    (resultado,) = facturas.subir(admin, [("A1532.xml", INGRESO)])

    assert (resultado.archivo, resultado.que_paso) == ("A1532.xml", facturas.QuePaso.NUEVA)
    factura = resultado.comprobante
    factura.refresh_from_db()
    assert factura.uuid == "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    assert factura.tipo == TipoDeComprobante.FACTURA
    assert factura.empresa == demo
    assert (factura.rfc_emisor, factura.nombre_emisor) == (EMISOR, "MARIA ROSALES GOMEZ")
    assert (factura.serie, factura.folio) == ("A", "1532")
    # La emisión, con la hora que escribió el emisor; el timbrado, en la del centro del país.
    assert timezone.localtime(factura.fecha_emision).replace(tzinfo=None) == datetime.datetime(
        2026, 10, 31, 23, 47, 5
    )
    assert factura.fecha_timbrado == datetime.datetime(2026, 11, 1, 0, 12, 44, tzinfo=CENTRO)
    assert (factura.metodo_pago, factura.forma_pago) == ("PPD", "99")
    assert (factura.moneda, factura.tipo_cambio) == ("MXN", None)
    assert (factura.subtotal, factura.descuento) == (D("9076.00"), D("431.00"))
    assert (factura.trasladados, factura.retenidos) == (D("1310.24"), D("108.06"))
    # Con la retención, el importe con IVA no es el total.
    assert (factura.importe_con_iva, factura.total) == (D("9955.24"), D("9847.18"))
    assert factura.sello == "q7Lw3A=="
    assert factura.situacion == SituacionDeLaFactura.POR_LIGAR
    assert factura.pedido is None
    assert factura.subido_por == admin
    assert antes <= factura.subido_en <= timezone.now()
    assert archivos_en_memoria.objetos[factura.xml] == INGRESO


def test_la_factura_guarda_sus_conceptos_con_sus_traslados_y_retenciones(
    admin, demo, rosales, archivos_en_memoria
):
    (resultado,) = facturas.subir(admin, [("A1532.xml", INGRESO)])

    conceptos = [
        (
            c.clave_prod_serv,
            c.no_identificacion,
            c.cantidad,
            c.clave_unidad,
            c.unidad,
            c.descripcion,
            c.valor_unitario,
            c.importe,
            c.descuento,
            c.objeto_imp,
            [
                (i.es_retencion, i.base, i.impuesto, i.tipo_factor, i.tasa_o_cuota, i.importe)
                for i in c.impuestos.all()
            ],
        )
        for c in resultado.comprobante.conceptos.all()
    ]
    assert conceptos == [
        (
            "30111601",
            "CEM-50",
            D("40"),
            "H87",
            "Bulto",
            "Cemento gris CPC 30 R, bulto de 50 kg",
            D("215.50"),
            D("8620.00"),
            D("431.00"),
            "02",
            [
                (False, D("8189.00"), "002", "Tasa", D("0.16"), D("1310.24")),
                (True, D("8189.00"), "001", "Tasa", D("0.0125"), D("102.36")),
            ],
        ),
        (
            "50202301",
            "",
            D("12"),
            "H87",
            "Garrafón",
            "Agua purificada, garrafón de 20 L",
            D("38.00"),
            D("456.00"),
            D("0"),
            "02",
            [
                (False, D("456.00"), "002", "Tasa", D("0"), D("0")),
                (True, D("456.00"), "001", "Tasa", D("0.0125"), D("5.70")),
            ],
        ),
    ]


def test_cada_factura_cae_en_la_empresa_de_su_rfc_receptor(
    admin, demo, rosales, archivos_en_memoria
):
    robledo = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")
    proveedor_validado(robledo, EMISOR, quien=admin)
    a_robledo = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", receptor="caa010101ab1")

    resultados = facturas.subir(admin, [("demo.xml", INGRESO), ("robledo.xml", a_robledo)])

    assert [(r.archivo, r.que_paso, r.comprobante.empresa) for r in resultados] == [
        ("demo.xml", facturas.QuePaso.NUEVA, demo),
        ("robledo.xml", facturas.QuePaso.NUEVA, robledo),
    ]
    assert list(Comprobante.objects.filter(empresa=robledo).values_list("uuid", flat=True)) == [
        "A7D2E4B9-1C3F-4E6A-8B5D-2F9C0E1A4B73"
    ]
    # Cada una con su propio XML en el bucket.
    assert [archivos_en_memoria.objetos[r.comprobante.xml] for r in resultados] == [
        INGRESO,
        a_robledo,
    ]


def test_un_egreso_y_un_complemento_de_pago_se_guardan_con_sus_relacionados_y_lo_que_pagan(
    admin, demo, rosales, archivos_en_memoria
):
    egreso, pago = (
        r.comprobante
        for r in facturas.subir(admin, [("NC88.xml", xml("egreso")), ("P41.xml", xml("pago"))])
    )

    assert (egreso.tipo, pago.tipo) == (
        TipoDeComprobante.EGRESO,
        TipoDeComprobante.COMPLEMENTO_DE_PAGO,
    )
    # Ninguno de los dos va a la bandeja: solo una factura se liga.
    assert (egreso.situacion, pago.situacion) == ("", "")
    assert (egreso.importe_con_iva, egreso.total) == (D("580.00"), D("580.00"))
    assert [(r.tipo_relacion, r.uuid) for r in egreso.relacionados.all()] == [
        ("01", "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"),
        ("01", "A7D2E4B9-1C3F-4E6A-8B5D-2F9C0E1A4B73"),
        ("03", "C1B8F0D2-6E4A-4B9C-A3D7-5E2F8A0B6C94"),
        ("07", "E9A4C7F1-2D5B-4F8E-B6A0-3C1D9E7F2A58"),
    ]
    assert [
        (d.uuid_factura, d.parcialidad, d.importe_pagado, d.saldo_insoluto)
        for d in pago.documentos_pagados.all()
    ] == [
        ("5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18", 1, D("5000.00"), D("4847.18")),
        ("B3E8D1A6-9C2F-4A5B-8E7D-6F0A2C9B1E47", 2, D("2000.00"), D("1200.00")),
        ("5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18", 2, D("4847.18"), D("0")),
    ]
    # El egreso no paga nada ni el pago relaciona nada (control de que cada uno lleva lo suyo).
    assert not egreso.documentos_pagados.exists()
    assert not pago.relacionados.exists()
    assert pago.conceptos.get().descripcion == "Pago"


def test_la_factura_de_un_emisor_que_no_es_proveedor_no_se_guarda_ni_llega_al_bucket(
    admin, demo, rosales, archivos_en_memoria
):
    del_otro = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", emisor=OTRO)
    # El RFC del proveedor se reconoce aunque el XML lo traiga en minúsculas (control).
    de_rosales = xml("ingreso", emisor="rogm750312k45")

    rechazada, validada = facturas.subir(admin, [("G77.xml", del_otro), ("A1532.xml", de_rosales)])

    assert (rechazada.archivo, rechazada.que_paso, rechazada.comprobante) == (
        "G77.xml",
        facturas.QuePaso.RECHAZADA,
        None,
    )
    assert rechazada.motivo == facturas.NO_CUMPLE_LA_REGLA
    assert OTRO not in rechazada.motivo
    assert (validada.que_paso, validada.motivo) == (facturas.QuePaso.NUEVA, "")
    assert list(Comprobante.objects.values_list("rfc_emisor", flat=True)) == [EMISOR]
    assert not ConceptoDelComprobante.objects.exclude(comprobante=validada.comprobante).exists()
    assert list(archivos_en_memoria.objetos.values()) == [de_rosales]


def _filas():
    """Cuántas filas hay de cada cosa que guarda una subida."""
    return {
        modelo.__name__: modelo.objects.count()
        for modelo in (
            Comprobante,
            ConceptoDelComprobante,
            ImpuestoDelConcepto,
            CfdiRelacionado,
            DocumentoPagado,
        )
    }


def test_volver_a_subir_el_mismo_xml_dice_repetida_y_no_crea_ni_cambia_nada(
    admin, demo, rosales, archivos_en_memoria
):
    (primero,) = facturas.subir(admin, [("A1532.xml", INGRESO), ("NC88.xml", xml("egreso"))])[:1]
    antes = _filas()
    en_el_bucket = dict(archivos_en_memoria.objetos)
    otro = crear_usuario("otro-admin", es_administrador=True)

    segundo, egreso = facturas.subir(
        otro, [("copia de A1532.xml", INGRESO), ("NC88.xml", xml("egreso"))]
    )

    assert primero.que_paso == facturas.QuePaso.NUEVA
    assert (segundo.archivo, segundo.que_paso) == ("copia de A1532.xml", facturas.QuePaso.REPETIDA)
    assert egreso.que_paso == facturas.QuePaso.REPETIDA
    assert segundo.comprobante == primero.comprobante  # dice cuál ya estaba
    assert _filas() == antes
    assert antes["Comprobante"] == 2 and antes["CfdiRelacionado"] == 4  # control: sí había filas
    assert archivos_en_memoria.objetos == en_el_bucket
    factura = Comprobante.objects.get(uuid="5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18")
    assert (factura.subido_por, factura.xml) == (admin, primero.comprobante.xml)


def test_cada_subida_deja_un_renglon_en_el_historial_con_cuantos_archivos_tuvo_cada_resultado(
    admin, demo, rosales, archivos_en_memoria
):
    facturas.subir(admin, [("A1532.xml", INGRESO)])
    antes = Cambio.objects.count()

    facturas.subir(
        admin,
        [
            ("A1532.xml", INGRESO),
            ("NC88.xml", xml("egreso")),
            ("P41.xml", xml("pago")),
            ("otra vez NC88.xml", xml("egreso")),
            ("A1498.xml", xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47")),
            ("G77.xml", xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", emisor=OTRO)),
        ],
    )
    facturas.subir(admin, [("remision.pdf", b"%PDF-1.7")])

    assert Cambio.objects.count() == antes + 2
    lote, una = Cambio.objects.all()[:2][::-1]
    assert lote.quien == admin
    # Cifras distintas en cada lugar, para que no pase con dos cuentas cambiadas de lugar.
    assert lote.descripcion == (
        "Subió 6 archivos de facturas: 3 nuevas, 2 repetidas y 1 rechazada."
    )
    assert una.descripcion == "Subió 1 archivo de facturas: 0 nuevas, 0 repetidas y 1 rechazada."


def test_un_archivo_que_no_se_lee_no_tira_la_subida(admin, demo, rosales, archivos_en_memoria):
    ajeno = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", receptor="XAXX010101000")

    resultados = facturas.subir(
        admin,
        [
            ("remision.pdf", b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj"),
            ("A1532.xml", INGRESO),
            ("de otro.xml", ajeno),
        ],
    )

    assert [(r.archivo, r.que_paso) for r in resultados] == [
        ("remision.pdf", facturas.QuePaso.RECHAZADA),
        ("A1532.xml", facturas.QuePaso.NUEVA),
        ("de otro.xml", facturas.QuePaso.RECHAZADA),
    ]
    assert "no es un XML" in resultados[0].motivo
    assert "no es una empresa del grupo" in resultados[2].motivo
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    ]
    assert len(archivos_en_memoria.objetos) == 1


@pytest.mark.parametrize("tipo", ["T", "N"])  # traslado y nómina: CFDI 4.0, pero no de compras
def test_un_cfdi_que_no_es_factura_egreso_ni_pago_se_rechaza_sin_guardarse_ni_consultarse(
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria, tipo
):
    otro_tipo = xml(
        "ingreso",
        uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73",
        cambios={'TipoDeComprobante="I"': f'TipoDeComprobante="{tipo}"'},
    )

    rechazado, factura = facturas.subir(admin, [("T9.xml", otro_tipo), ("A1532.xml", INGRESO)])

    assert (rechazado.archivo, rechazado.que_paso, rechazado.motivo) == (
        "T9.xml",
        facturas.QuePaso.RECHAZADA,
        f"No es una factura, un egreso ni un complemento de pago: es de tipo {tipo}.",
    )
    assert rechazado.comprobante is None
    # Control: la factura del mismo lote sí se guarda, va al bucket y se consulta.
    assert factura.que_paso == facturas.QuePaso.NUEVA
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    ]
    assert list(archivos_en_memoria.objetos.values()) == [INGRESO]
    assert [e for e in sat_en_memoria.expresiones if "A7D2E4B9" in e.upper()] == []
    assert len(sat_en_memoria.expresiones) == 1


def _con(contenido: bytes, antes: bytes, despues: bytes) -> bytes:
    assert antes in contenido, antes
    return contenido.replace(antes, despues)


def test_lo_que_no_suma_su_total_o_trae_una_fecha_fuera_de_2022_a_2099_no_tira_el_lote(
    admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    sin_subtotal = _con(
        xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73"),
        b'SubTotal="9076.00"',
        b'SubTotal="0"',
    )
    de_2100 = _con(
        xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47"),
        b' Fecha="2026-10-31T23:47:05"',
        b' Fecha="2100-01-01T00:00:00"',
    )

    resultados = facturas.subir(
        admin, [("suma.xml", sin_subtotal), ("fecha.xml", de_2100), ("A1532.xml", INGRESO)]
    )

    rechazada, nueva = facturas.QuePaso.RECHAZADA, facturas.QuePaso.NUEVA
    assert [r.que_paso for r in resultados] == [rechazada, rechazada, nueva]
    assert "no suman su total" in resultados[0].motivo
    assert "del 2022-01-01 al 2099-12-31" in resultados[1].motivo
    # Ni en la base, ni en el bucket, ni en el SAT; la otra del lote, sí (control).
    assert [c.uuid for c in Comprobante.objects.all()] == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"]
    assert list(archivos_en_memoria.objetos.values()) == [INGRESO]
    assert len(sat_en_memoria.expresiones) == 1


def test_un_dato_que_no_cabe_en_su_campo_rechaza_el_archivo_sin_guardar_nada(
    admin, demo, rosales, archivos_en_memoria
):
    otra = "a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73"
    serie_larga = _con(xml("ingreso", uuid=otra), b'Serie="A"', b'Serie="%s"' % (b"S" * 26))
    unidad_larga = _con(
        xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47"),
        b'Unidad="Bulto"',
        b'Unidad="%s"' % (b"U" * 21),
    )
    # Sus importes sí suman el total, de 19 dígitos; el subtotal, de 18, cabe.
    total_enorme = _con(
        _con(
            xml("ingreso", uuid="c1b8f0d2-6e4a-4b9c-a3d7-5e2f8a0b6c94"),
            b'SubTotal="9076.00"',
            b'SubTotal="999999999999999999.00"',
        ),
        b'Total="9847.18"',
        b'Total="1000000000000000770.18"',
    )
    # Con la serie justo en su largo, sí cabe (control).
    serie_justa = _con(INGRESO, b'Serie="A"', b'Serie="%s"' % (b"S" * 25))

    resultados = facturas.subir(
        admin,
        [
            ("serie.xml", serie_larga),
            ("unidad.xml", unidad_larga),
            ("total.xml", total_enorme),
            ("justa.xml", serie_justa),
        ],
    )

    assert [(r.archivo, r.que_paso, r.motivo) for r in resultados] == [
        (
            "serie.xml",
            facturas.QuePaso.RECHAZADA,
            "No cabe en la app: serie del comprobante. Asegúrese de que este valor tenga como "
            "máximo 25 caracteres (tiene 26).",
        ),
        (
            "unidad.xml",
            facturas.QuePaso.RECHAZADA,
            "No cabe en la app: unidad del concepto del comprobante. Asegúrese de que este valor "
            "tenga como máximo 20 caracteres (tiene 21).",
        ),
        (
            "total.xml",
            facturas.QuePaso.RECHAZADA,
            "No cabe en la app: total del comprobante. Asegúrese de que no haya más de 18 dígitos "
            "antes del punto decimal.",
        ),
        ("justa.xml", facturas.QuePaso.NUEVA, ""),
    ]
    assert resultados[3].comprobante.serie == "S" * 25
    assert _filas() == {
        "Comprobante": 1,
        "ConceptoDelComprobante": 2,
        "ImpuestoDelConcepto": 4,
        "CfdiRelacionado": 0,
        "DocumentoPagado": 0,
    }
    # Ni su XML queda en el bucket: solo el de la que entró.
    assert list(archivos_en_memoria.objetos.values()) == [serie_justa]


# Un ZIP de XML se sube tal cual, sin descomprimirlo.


def _cfdi_33(uuid: str) -> bytes:
    espacio = b'xmlns:cfdi="http://www.sat.gob.mx/cfd/%s"'
    return _con(
        _con(xml("ingreso", uuid=uuid), espacio % b"4", espacio % b"3"),
        b'Version="4.0"',
        b'Version="3.3"',
    )


def test_de_un_zip_cada_xml_tiene_el_mismo_resultado_que_si_se_subiera_suelto(
    admin, demo, rosales, archivos_en_memoria
):
    facturas.subir(admin, [("A1532.xml", INGRESO)])
    del_otro = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", emisor=OTRO)
    paquete = en_zip(
        ("octubre/", b""),  # una carpeta no es un archivo: no da renglón
        ("octubre/NC88.xml", xml("egreso")),
        ("octubre/copia de A1532.XML", INGRESO),
        ("G77.xml", del_otro),
        ("A1498.xml", _cfdi_33("b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47")),
    )

    resultados = facturas.subir(admin, [("octubre.zip", paquete), ("P41.xml", xml("pago"))])

    # Lo mismo que dice cada uno suelto (las pruebas de arriba), con el ZIP en su nombre.
    assert [(r.archivo, r.que_paso, r.motivo) for r in resultados] == [
        ("octubre.zip/octubre/NC88.xml", facturas.QuePaso.NUEVA, ""),
        ("octubre.zip/octubre/copia de A1532.XML", facturas.QuePaso.REPETIDA, ""),
        ("octubre.zip/G77.xml", facturas.QuePaso.RECHAZADA, facturas.NO_CUMPLE_LA_REGLA),
        (
            "octubre.zip/A1498.xml",
            facturas.QuePaso.RECHAZADA,
            "Es un CFDI 3.3: solo se leen los CFDI 4.0.",
        ),
        ("P41.xml", facturas.QuePaso.NUEVA, ""),
    ]
    egreso, repetida = (r.comprobante for r in resultados[:2])
    assert repetida.uuid == "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    assert egreso.relacionados.count() == 4
    # En el bucket queda el XML de cada comprobante guardado, no el ZIP.
    assert archivos_en_memoria.objetos[egreso.xml] == xml("egreso")
    assert del_otro not in archivos_en_memoria.objetos.values()
    assert len(archivos_en_memoria.objetos) == 3  # el de antes, el egreso del ZIP y el pago
    assert Cambio.objects.first().descripcion == (
        "Subió 5 archivos de facturas: 2 nuevas, 1 repetida y 2 rechazadas."
    )


def test_de_un_zip_lo_que_no_es_xml_y_un_zip_de_adentro_se_rechazan_sin_abrirse(
    admin, demo, rosales, archivos_en_memoria
):
    # Los dos traen por dentro una factura válida: si se abrieran, se guardaría.
    remision = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73")
    adentro = en_zip(("A1498.xml", xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47")))
    paquete = en_zip(("remision.pdf", remision), ("adentro.ZIP", adentro), ("A1532.xml", INGRESO))

    resultados = facturas.subir(admin, [("octubre.zip", paquete)])

    assert [(r.archivo, r.que_paso, r.motivo) for r in resultados] == [
        (
            "octubre.zip/remision.pdf",
            facturas.QuePaso.RECHAZADA,
            "De un ZIP solo se leen los .xml: este no se abrió.",
        ),
        (
            "octubre.zip/adentro.ZIP",
            facturas.QuePaso.RECHAZADA,
            "Es un ZIP dentro del ZIP: no se abrió.",
        ),
        # El XML del mismo ZIP sí se lee (control).
        ("octubre.zip/A1532.xml", facturas.QuePaso.NUEVA, ""),
    ]
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    ]
    assert list(archivos_en_memoria.objetos.values()) == [INGRESO]


def test_un_zip_danado_se_rechaza_sin_tirar_el_resto_de_la_subida(
    admin, demo, rosales, archivos_en_memoria
):
    paquete = en_zip(("A1498.xml", xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47")))
    # Una entrada cuyo contenido ya no cuadra con lo que el ZIP dice de ella.
    alterado = bytearray(en_zip(("A1532.xml", INGRESO), ("leeme.txt", b"hola")))
    alterado[alterado.index(b"A1532.xml") + 20] ^= 0xFF

    resultados = facturas.subir(
        admin,
        [
            ("cortado.zip", paquete[: len(paquete) // 2]),
            ("alterado.zip", bytes(alterado)),
            ("A1532.xml", INGRESO),
        ],
    )

    assert [(r.archivo, r.que_paso, r.motivo) for r in resultados] == [
        ("cortado.zip", facturas.QuePaso.RECHAZADA, "No es un ZIP o está dañado: no se abrió."),
        (
            "alterado.zip/A1532.xml",
            facturas.QuePaso.RECHAZADA,
            "Esta entrada del ZIP está dañada: no se leyó.",
        ),
        (
            "alterado.zip/leeme.txt",
            facturas.QuePaso.RECHAZADA,
            "De un ZIP solo se leen los .xml: este no se abrió.",
        ),
        # El XML suelto de la misma subida sí entra (control).
        ("A1532.xml", facturas.QuePaso.NUEVA, ""),
    ]
    assert list(archivos_en_memoria.objetos.values()) == [INGRESO]


def test_un_xml_de_mas_de_2_mb_suelto_o_en_un_zip_se_rechaza_sin_leerse_completo(
    admin, demo, rosales, archivos_en_memoria
):
    # Un XML válido con espacios al final: pesa 3 MB.
    pesado = INGRESO + b" " * (3 * 2**20 - len(INGRESO))
    suelto = io.BytesIO(pesado)
    justo = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73")
    justo += b" " * (2 * 2**20 - len(justo))  # 2 MB justos
    # En el ZIP, el de 3 MB con un CRC que no cuadra: solo quien lo lee completo lo descubre, y
    # diría que está dañado.
    paquete = io.BytesIO()
    with zipfile.ZipFile(paquete, "w", zipfile.ZIP_DEFLATED) as zip_:
        zip_.writestr("pesado.xml", pesado)
        zip_.filelist[-1].CRC ^= 1
        zip_.writestr("justo.xml", justo)

    resultados = facturas.subir(
        admin, [("pesado.xml", suelto), ("octubre.zip", paquete.getvalue())]
    )

    pesa = "El archivo pesa más de 2 MB: no parece un XML del SAT."
    assert [(r.archivo, r.que_paso, r.motivo) for r in resultados] == [
        ("pesado.xml", facturas.QuePaso.RECHAZADA, pesa),
        ("octubre.zip/pesado.xml", facturas.QuePaso.RECHAZADA, pesa),
        # Con 2 MB justos sí se lee (control).
        ("octubre.zip/justo.xml", facturas.QuePaso.NUEVA, ""),
    ]
    assert suelto.tell() < len(pesado)  # no lo leyó completo
    assert list(archivos_en_memoria.objetos.values()) == [justo]


def _con_relleno(xml_: bytes, pesa: int) -> bytes:
    """Un ZIP con `xml_` y un relleno de ceros: descomprimido pesa `pesa` bytes."""
    paquete = io.BytesIO()
    with zipfile.ZipFile(paquete, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zip_:
        zip_.writestr("factura.xml", xml_)
        with zip_.open("relleno.txt", "w") as relleno:
            falta = pesa - len(xml_)
            while falta:
                trozo = min(falta, 2**20)
                relleno.write(bytes(trozo))
                falta -= trozo
    return paquete.getvalue()


# El tope de un ZIP descomprimido: 20 comprobantes de los 2 MB más grandes que lee el lector.
CUARENTA_MEGAS = 41_943_040  # 20 por 2 097 152 bytes


def test_un_zip_que_descomprimido_rebasa_el_tope_se_rechaza_sin_abrirse(
    admin, demo, rosales, archivos_en_memoria
):
    a1498 = xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47")
    no_se_abrio = "Descomprimido pesa más de 40 MB: no se abrió."

    resultados = facturas.subir(
        admin,
        [
            ("pesado.zip", _con_relleno(INGRESO, CUARENTA_MEGAS + 1)),
            ("sesenta.zip", _con_relleno(INGRESO, 60 * 2**20)),
            ("justo.zip", _con_relleno(a1498, CUARENTA_MEGAS)),
        ],
    )

    assert [(r.archivo, r.que_paso, r.motivo) for r in resultados] == [
        # Su XML no se leyó: si no, se habría guardado.
        ("pesado.zip", facturas.QuePaso.RECHAZADA, no_se_abrio),
        # Con el tope de antes, de 100 MB, se habría abierto.
        ("sesenta.zip", facturas.QuePaso.RECHAZADA, no_se_abrio),
        # Con 40 MB justos sí se abre (control).
        ("justo.zip/factura.xml", facturas.QuePaso.NUEVA, ""),
        (
            "justo.zip/relleno.txt",
            facturas.QuePaso.RECHAZADA,
            "De un ZIP solo se leen los .xml: este no se abrió.",
        ),
    ]
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "B3E8D1A6-9C2F-4A5B-8E7D-6F0A2C9B1E47"
    ]


def test_21_comprobantes_sueltos_y_en_zip_rechazan_la_subida_entera_y_20_si_se_guardan(
    admin, demo, rosales, archivos_en_memoria
):
    antes = Cambio.objects.count()
    # Lo que de un ZIP no se abre no cuenta: no es un comprobante.
    lote = en_zip(*facturas_distintas(10, 21), ("leeme.txt", b"hola"), ("viejo.zip", b"PK"))

    with pytest.raises(facturas.SubidaRechazada) as rechazo:
        facturas.subir(admin, [*facturas_distintas(0, 10), ("lote.zip", lote)])

    assert str(rechazo.value) == (
        "Una subida lleva a lo más 20 comprobantes y esta trae 21: no se guardó ninguno."
    )
    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos
    assert Cambio.objects.count() == antes
    # Con uno suelto menos, son 20 y se guardan los 20 (control).
    resultados = facturas.subir(admin, [*facturas_distintas(1, 10), ("lote.zip", lote)])
    assert [r.que_paso for r in resultados].count(facturas.QuePaso.NUEVA) == 20
    assert Comprobante.objects.count() == len(archivos_en_memoria.objetos) == 20
    assert Cambio.objects.count() == antes + 1
