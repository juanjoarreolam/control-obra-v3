"""La vista previa y el PDF de borrador de la estimación al cliente (#205): los ve y lo descarga
quien tiene «ver estimaciones al cliente»; nadie más ve sus montos (ADR 0004) y la imagen de
firma no sale en ninguna de las dos (ADR 0007). El borrador avisa si el PDF rebasaría 20 MB."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from archivos import turno
from cobro import borradores, emision, pdf
from cobro.models import Firmante, FotoDeLaEstimacion, Papel, PlanoDeConjunto
from cobro.tests.imagenes import foto, paginas, plano_png, png
from cobro.tests.utiles import a_mano, emitir, firmantes_y_planos
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_usuario

pytestmark = pytest.mark.django_db

PRECIO = D("987654.32")  # el P.A. del concepto: un monto que no aparece por casualidad
SECCIONES = ["Carátula", "Estimación", "Generador", "Croquis", "Reporte fotográfico"]


def _con(clave, obra):
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)
    return usuario


@pytest.fixture
def banqueta(control, del_valle):
    return a_mano(del_valle, control, precio=PRECIO)


@pytest.fixture
def firma(archivos_en_memoria, del_valle):
    clave = archivos.guardar("firmas/", png(123, 45, transparente=True), "image/png")
    Firmante.objects.create(
        contrato=del_valle,
        papel=Papel.REALIZO,
        nombre="Ana Torres Ruiz",
        cargo="Representante legal",
        firma=clave,
    )
    return clave


@pytest.fixture
def borrador(archivos_en_memoria, control, del_valle, banqueta, firma):
    elegido = borradores.crear(control, del_valle)
    borradores.a_mano(elegido, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    banqueta.planos.add(_plano(del_valle, control, plano_png()))
    FotoDeLaEstimacion.objects.create(
        estimacion=elegido,
        concepto=banqueta,
        clave=archivos.guardar("fotos/", foto(), "image/jpeg"),
    )
    return elegido


def _plano(contrato, control, datos):
    return PlanoDeConjunto.objects.create(
        contrato=contrato,
        nombre="Conjunto etapa 1",
        archivo=archivos.guardar("planos/", datos, "image/png"),
        subido_por=control,
        subido_en=datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC),
    )


def _urls(borrador):
    return [
        reverse("cobro:estimacion", args=[borrador.pk]),
        reverse("cobro:pdf", args=[borrador.pk]),
    ]


@pytest.mark.parametrize("clave", ["control-de-obra", "contabilidad", "direccion"])
def test_quien_ve_estimaciones_al_cliente_descarga_el_pdf_de_borrador(
    client, obra, borrador, clave
):
    client.force_login(_con(clave, obra))

    respuesta = client.get(reverse("cobro:pdf", args=[borrador.pk]))

    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == "application/pdf"
    assert "borrador" in respuesta["Content-Disposition"]
    hojas = paginas(respuesta.content)
    assert all("BORRADOR" in h for h in hojas)
    assert any("$987,654.32" in h for h in hojas)


@pytest.mark.parametrize("clave", ["residente", "almacenista", "compras"])
def test_quien_no_ve_estimaciones_al_cliente_no_ve_la_vista_previa_ni_descarga(
    client, obra, borrador, clave
):
    client.force_login(_con(clave, obra))

    for url in _urls(borrador):
        respuesta = client.get(url)
        assert respuesta.status_code == 403, url
        assert not muestra_monto(respuesta, PRECIO), url


def test_la_vista_previa_lleva_el_encabezado_y_las_cinco_secciones_sin_la_firma(
    client, control, borrador, firma
):
    client.force_login(control)

    respuesta = client.get(reverse("cobro:estimacion", args=[borrador.pk]))

    html = respuesta.text
    assert muestra_monto(respuesta, PRECIO)
    posiciones = [html.index(f">{s}</h2>") for s in SECCIONES]
    assert posiciones == sorted(posiciones)
    assert "Constructora del Valle de Ayala" in html
    assert "Viviendas contractuales" in html
    assert "Ana Torres Ruiz" in html and "Representante legal" in html
    assert firma not in html
    assert reverse("cobro:pdf", args=[borrador.pk]) in html
    assert "?firma=descarga" in html  # la foto y el plano sí se ven


def test_el_pdf_de_una_emitida_no_se_regenera_sirve_el_guardado(
    client, control, del_valle, borrador, archivos_en_memoria
):
    emitida = emitir(borrador)
    client.force_login(control)

    respuesta = client.get(reverse("cobro:pdf", args=[borrador.pk]))

    assert respuesta.content == archivos_en_memoria.objetos[emitida.pdf]
    assert all("BORRADOR" not in h for h in paginas(respuesta.content))


def test_si_el_bucket_no_responde_el_pdf_lo_dice_en_la_vista_previa(
    client, control, borrador, archivos_en_memoria
):
    client.force_login(control)
    archivos_en_memoria.caido = True

    respuesta = client.get(reverse("cobro:pdf", args=[borrador.pk]), follow=True)

    assert respuesta.redirect_chain[-1][0] == reverse("cobro:estimacion", args=[borrador.pk])
    assert "intenta de nuevo" in respuesta.text


def test_el_borrador_avisa_si_el_pdf_pasaria_de_20_mb(client, control, del_valle, borrador):
    client.force_login(control)
    url = reverse("cobro:borrador", args=[borrador.pk])
    assert "20 MB" not in client.get(url).text

    (concepto,) = del_valle.conceptos.all()
    concepto.planos.add(
        PlanoDeConjunto.objects.create(
            contrato=del_valle,
            nombre="Conjunto a 1200 dpi",
            archivo=archivos.guardar("planos/", b"\x89PNG" + bytes(pdf.PESO_MAXIMO), "image/png"),
            subido_por=control,
            subido_en=datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC),
        )
    )

    assert "pasaría de 20 MB" in client.get(url).text


def test_armar_el_pdf_va_de_uno_en_uno_con_lo_demas_pesado(client, control, borrador, monkeypatch):
    """Al verlo y al emitir (`archivos.turno`). Se pide antes de emitir, que toma candados: nadie
    los tiene mientras espera su turno."""
    firmantes_y_planos(borrador)
    client.force_login(control)
    monkeypatch.setattr(turno, "ESPERA", 0.05)
    ver = reverse("cobro:pdf", args=[borrador.pk])
    emitirla = reverse("cobro:emitir", args=[borrador.pk])
    esperas = []
    esperar = emision.emitir

    def anota(*args):
        esperas.append(turno._turno.locked())
        return esperar(*args)

    with turno.de_uno_en_uno():
        ocupados = (client.get(ver).status_code, client.post(emitirla).status_code)

    assert ocupados == (503, 503)
    borrador.refresh_from_db()
    assert borrador.es_borrador
    monkeypatch.setattr(emision, "emitir", anota)
    assert client.get(ver).status_code == 200
    assert client.post(emitirla).status_code == 302
    borrador.refresh_from_db()
    assert borrador.es_emitida
    assert esperas == [True]  # ya con el turno al entrar a emitir
