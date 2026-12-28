"""Los PDF del pedido y de la solicitud de cotización en el acomodo B (#653): una banda con el
logo (o la razón social) y el folio, «Facturar a» junto a «Proveedor» y, en el pedido, la firma
de «Autorizó» centrada sobre su raya. Las cajas «Entregar en» y «Contacto» del pedido (spec #28)
se prueban en `test_pdf_del_pedido_entregar_en_y_contacto.py`. El acomodo se revisa a la vista
contra el prototipo; aquí se afirma lo que el PDF dice y qué imágenes trae.

Karla Ibarra arma los pedidos y Daniel Reyes (dirección) autoriza los que rebasan el umbral de
500: 3 bultos a 195 son 678.60 con IVA; 2 bultos, 452.40."""

import datetime
import io
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from PIL import Image as Foto
from PIL import ImageDraw
from pypdf import PdfReader

from compras import (
    empresas,
    firmas_de_autorizacion,
    pedidos,
    proveedores,
    requisiciones,
)
from compras.models import FirmaDeAutorizacion, Pedido
from compras.tests.logos_y_firmas import con_firma, con_logo
from compras.tests.utiles import (
    arboleda,
    autorizado,
    bajo_el_umbral,
    imagenes_del_pdf,
    pedido_de_cemento,
    texto_del_pdf,
)
from obras.tests.utiles import crear_administrador, crear_obra, nombrar
from tests.elementos import elemento
from tests.imagenes import jpeg, png, tamanos_de_imagenes

pytestmark = pytest.mark.django_db

ROBLEDO = "Constructora Robledo SA de CV"
DOMICILIO = "Av. Universidad 100, Durango"
# Casi a medianoche en Durango: en UTC ya es el día siguiente.
ANTES_DE_MEDIANOCHE = datetime.datetime(
    2026, 11, 19, 23, 40, tzinfo=ZoneInfo("America/Mexico_City")
)


@pytest.fixture
def g():
    g = arboleda()
    nombrar(g.compras, "Karla", "Ibarra Soto")
    nombrar(g.direccion, "Daniel", "Reyes Luna")
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    return g


def _para_dos_bajo_el_umbral(g) -> None:
    """Dos pedidos bajo el umbral a Cemex en la misma obra suman 904.80, y se miden juntos contra
    el umbral (ADR 0036): con 1,000 los dos se emiten al crearse."""
    g.obra.umbral_de_autorizacion = D("1000")
    g.obra.save()


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, ROBLEDO, clave="CA", rfc="CAA010101AB1", domicilio=DOMICILIO)


@pytest.fixture
def cemex(g):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    proveedores.cambiar(g.compras, cemex, "Cemex", correo="ventas@cemex.example")
    return cemex


def _renglones(pdf: bytes) -> list[str]:
    """Los renglones de texto de todas las hojas, sin espacios de más."""
    return [" ".join(r.split()) for r in texto_del_pdf(pdf).splitlines() if r.strip()]


# El pedido.


def test_el_pedido_dice_su_subtotal_su_iva_y_su_total_en_pesos(g, robledo, cemex):
    # El mismo total que «Lo por pagar» en Pendientes: los dos con `cuentas.pesos`.
    pedido = autorizado(g, robledo, cemex)

    renglones = _renglones(pedidos.pdf(pedido))

    # Cada rótulo y su cifra salen en renglones seguidos.
    pie = renglones[renglones.index("Subtotal") :]
    assert pie[:6] == ["Subtotal", "$585.00", "IVA", "$93.60", "Total", "$678.60"]


def test_el_pedido_lleva_su_folio_en_la_banda_y_facturar_a_junto_al_proveedor(
    g, robledo, cemex, time_machine
):
    time_machine.move_to(ANTES_DE_MEDIANOCHE, tick=False)
    pedido = bajo_el_umbral(g, robledo, cemex)

    pdf = pedidos.pdf(pedido)

    renglones = _renglones(pdf)
    assert PdfReader(io.BytesIO(pdf)).metadata.title == "Pedido CA-1"
    for esperado in (
        "PEDIDO",
        "CA-1",
        "Fecha: 19/11/2026",
        "FACTURAR A",
        "RFC CAA010101AB1",
        DOMICILIO,
        "PROVEEDOR",
        "Cemex",
        "ventas@cemex.example",
    ):
        assert esperado in renglones, esperado
    # Sin logo, la razón social va en la banda y otra vez en «Facturar a».
    assert renglones.count(ROBLEDO) == 2


def test_bajo_el_umbral_y_sin_firma_no_salen_firmas(g, robledo, cemex):
    texto = texto_del_pdf(pedidos.pdf(bajo_el_umbral(g, robledo, cemex)))

    assert "Elaboró" not in texto and "Autorizó" not in texto
    assert "Daniel Reyes Luna" not in texto
    assert "Karla Ibarra Soto" in texto  # control: quien lo creó va en «Contacto»


def test_el_que_autoriza_direccion_dice_quien_lo_autorizo_bajo_su_raya(g, robledo, cemex):
    texto = texto_del_pdf(pedidos.pdf(autorizado(g, robledo, cemex)))

    assert "Autorizó" in texto and "Daniel Reyes Luna" in texto
    assert "Elaboró" not in texto


# La solicitud de cotización.


def _por_cotizar(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    return g.insumo("MAT-CEM")


def _solicitud(client, g, empresa, **campos) -> bytes:
    cemento = _por_cotizar(g)
    client.force_login(g.compras)
    respuesta = client.post(
        reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk]),
        {
            "empresa": empresa.pk,
            "lugar_de_entrega": "Calle Pino 12, Durango",
            "fecha_limite": "2026-11-26",
            "contacto": "Karla Ibarra · compras@robledo.mx",
            f"incluir-i{cemento.pk}": "on",
            f"cantidad-i{cemento.pk}": "10",
            **campos,
        },
    )
    assert respuesta["Content-Type"] == "application/pdf"
    return respuesta.content


def test_la_solicitud_lleva_su_banda_facturar_a_y_al_proveedor_con_la_fecha_limite(
    client, g, robledo, cemex
):
    pdf = _solicitud(client, g, robledo, proveedor=cemex.pk)

    renglones = _renglones(pdf)
    for esperado in (
        "Solicitud de cotización",
        "FACTURAR A",
        "RFC CAA010101AB1",
        DOMICILIO,
        "PROVEEDOR",
        "Cemex",
        "Cotizar a más tardar el 26/11/2026",
        "Precio unitario sin IVA",
    ):
        assert esperado in renglones, esperado
    assert renglones.count(ROBLEDO) == 2
    texto = texto_del_pdf(pdf)
    assert "Le pedimos" not in texto
    assert "A quien corresponda" not in texto
    assert "Elaboró" not in texto and "Autorizó" not in texto


def test_la_solicitud_para_varios_proveedores_va_a_quien_corresponda(client, g, robledo):
    renglones = _renglones(_solicitud(client, g, robledo))

    assert "A quien corresponda" in renglones
    assert "Cotizar a más tardar el 26/11/2026" in renglones


# El logo: el PDF imprime la copia reducida a su caja de 6.5 × 2.2 cm a 300 dpi (768 × 260 px).


@pytest.fixture
def norte(admin):
    return empresas.dar_de_alta(admin, "Edificaciones del Norte SA", clave="EN", rfc="EDN020202CD2")


def _con_transparencia(pdf: bytes) -> list[bool]:
    """Por imagen de la primera hoja, si trae su máscara de transparencia."""
    objetos = PdfReader(io.BytesIO(pdf)).pages[0]["/Resources"]["/XObject"]
    return [
        "/SMask" in objetos[nombre].get_object()
        for nombre in objetos
        if objetos[nombre].get_object().get("/Subtype") == "/Image"
    ]


def test_el_pedido_lleva_el_logo_de_su_empresa_en_lugar_de_la_razon_social(
    g, admin, robledo, norte, cemex, archivos_en_memoria
):
    _para_dos_bajo_el_umbral(g)
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    con_logo(archivos_en_memoria, admin, norte, png(300, 120))  # cabe: no se agranda
    de_robledo = pedidos.pdf(bajo_el_umbral(g, robledo, cemex))
    de_norte = pedidos.pdf(bajo_el_umbral(g, norte, cemex))

    assert tamanos_de_imagenes(de_robledo) == [[(768, 192)]]
    assert tamanos_de_imagenes(de_norte) == [[(300, 120)]]
    # La razón social ya no va en la banda: solo en «Facturar a».
    assert _renglones(de_robledo).count(ROBLEDO) == 1


def test_el_logo_es_siempre_el_actual_tambien_en_un_pedido_ya_emitido(
    g, admin, robledo, cemex, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    pedido = bajo_el_umbral(g, robledo, cemex)
    assert tamanos_de_imagenes(pedidos.pdf(pedido)) == [[(768, 192)]]

    con_logo(archivos_en_memoria, admin, robledo, png(900, 900))

    assert tamanos_de_imagenes(pedidos.pdf(pedido)) == [[(260, 260)]]


def test_el_logo_conserva_su_transparencia(g, admin, robledo, norte, cemex, archivos_en_memoria):
    _para_dos_bajo_el_umbral(g)
    con_logo(archivos_en_memoria, admin, robledo, png(1200, 300, transparente=True))
    con_logo(archivos_en_memoria, admin, norte, png(1200, 300))

    assert _con_transparencia(pedidos.pdf(bajo_el_umbral(g, robledo, cemex))) == [True]
    assert _con_transparencia(pedidos.pdf(bajo_el_umbral(g, norte, cemex))) == [False]


def _jpeg_cmyk(ancho: int, alto: int) -> bytes:
    """Un JPEG en CMYK, como los que salen de un programa de imprenta."""
    salida = io.BytesIO()
    Foto.new("CMYK", (ancho, alto), (0, 60, 80, 10)).save(salida, "JPEG", quality=85)
    return salida.getvalue()


@pytest.mark.parametrize(
    "datos",
    [pytest.param(jpeg(2000, 1000), id="rgb"), pytest.param(_jpeg_cmyk(2000, 1000), id="cmyk")],
)
def test_un_logo_en_jpeg_sale_reducido(g, admin, robledo, cemex, archivos_en_memoria, datos):
    con_logo(archivos_en_memoria, admin, robledo, datos, tipo="image/jpeg")

    assert tamanos_de_imagenes(pedidos.pdf(bajo_el_umbral(g, robledo, cemex))) == [[(520, 260)]]


def test_un_jpeg_que_la_camara_guardo_de_lado_sale_derecho(
    g, admin, robledo, norte, cemex, archivos_en_memoria
):
    _para_dos_bajo_el_umbral(g)
    # 400 × 200 de lado se ve de 200 × 400: así cabe en la caja, a 130 × 260.
    con_logo(archivos_en_memoria, admin, robledo, jpeg(400, 200, de_lado=True), tipo="image/jpeg")
    con_logo(archivos_en_memoria, admin, norte, jpeg(400, 200), tipo="image/jpeg")

    assert tamanos_de_imagenes(pedidos.pdf(bajo_el_umbral(g, robledo, cemex))) == [[(130, 260)]]
    # Control: el que se guardó derecho no se gira.
    assert tamanos_de_imagenes(pedidos.pdf(bajo_el_umbral(g, norte, cemex))) == [[(400, 200)]]


# La foto JPEG que trae una segunda imagen dentro (la de profundidad del modo retrato de algunos
# celulares; Pillow la llama «MPO»): el PDF imprime la primera, la que se ve.


def test_un_logo_en_jpeg_con_una_segunda_imagen_imprime_la_primera(
    g, admin, robledo, norte, cemex, archivos_en_memoria
):
    _para_dos_bajo_el_umbral(g)
    con_logo(
        archivos_en_memoria, admin, robledo, jpeg(2000, 1000, segunda=(500, 250)), "image/jpeg"
    )
    con_logo(archivos_en_memoria, admin, norte, jpeg(2000, 1000), "image/jpeg")

    assert tamanos_de_imagenes(pedidos.pdf(bajo_el_umbral(g, robledo, cemex))) == [[(520, 260)]]
    # Control: el mismo JPEG sin la segunda imagen sale igual.
    assert tamanos_de_imagenes(pedidos.pdf(bajo_el_umbral(g, norte, cemex))) == [[(520, 260)]]


def test_un_jpeg_con_una_segunda_imagen_que_el_celular_guardo_de_lado_sale_derecho(
    g, admin, robledo, norte, cemex, archivos_en_memoria
):
    _para_dos_bajo_el_umbral(g)
    con_logo(
        archivos_en_memoria,
        admin,
        robledo,
        jpeg(400, 200, de_lado=True, segunda=(100, 50)),
        "image/jpeg",
    )
    con_logo(archivos_en_memoria, admin, norte, jpeg(400, 200, segunda=(100, 50)), "image/jpeg")

    assert tamanos_de_imagenes(pedidos.pdf(bajo_el_umbral(g, robledo, cemex))) == [[(130, 260)]]
    # Control: el mismo sin orientación no se gira.
    assert tamanos_de_imagenes(pedidos.pdf(bajo_el_umbral(g, norte, cemex))) == [[(400, 200)]]


def test_una_firma_en_jpeg_con_una_segunda_imagen_sale_en_el_pedido_que_se_emite_despues(
    g, admin, robledo, cemex, archivos_en_memoria
):
    con_firma(
        archivos_en_memoria,
        admin,
        g.obra,
        jpeg(1040, 360, segunda=(260, 90)),
        cargo="Director general",
        tipo="image/jpeg",
    )

    pdf = pedidos.pdf(bajo_el_umbral(g, robledo, cemex))

    assert imagenes_del_pdf(pdf) == [(478, 165)]
    assert "Director general" in texto_del_pdf(pdf)


def _rayas_en_paleta() -> bytes:
    """Un PNG en paleta (como los que dejan los optimizadores de imágenes) de 1600 × 400, con
    rayas verticales negras y blancas de 1 px."""
    rayas = Foto.new("L", (1600, 400), 255)
    dibujo = ImageDraw.Draw(rayas)
    for x in range(0, 1600, 2):
        dibujo.line((x, 0, x, 399), fill=0)
    salida = io.BytesIO()
    rayas.convert("P").save(salida, "PNG")
    return salida.getvalue()


def test_un_logo_en_paleta_se_reduce_suave_sin_dientes(
    g, admin, robledo, cemex, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, _rayas_en_paleta())

    pdf = pedidos.pdf(bajo_el_umbral(g, robledo, cemex))

    (logo,) = PdfReader(io.BytesIO(pdf)).pages[0].images
    assert logo.image.size == (768, 192)
    # Reducidas a menos de la mitad, las rayas se mezclan en grises; tomando un pixel sí y otro
    # no, quedarían solo negro y blanco.
    tonos = {tono for _, tono in logo.image.convert("L").getcolors()}
    assert tonos - {0, 255}


def test_quitado_el_logo_vuelve_la_razon_social(g, admin, robledo, cemex, archivos_en_memoria):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    pedido = bajo_el_umbral(g, robledo, cemex)

    empresas.quitar_logo(admin, robledo)

    pdf = pedidos.pdf(pedido)
    assert tamanos_de_imagenes(pdf) == [[]]
    assert _renglones(pdf).count(ROBLEDO) == 2


def test_la_solicitud_lleva_el_logo_de_la_empresa(
    client, g, admin, robledo, cemex, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))

    pdf = _solicitud(client, g, robledo, proveedor=cemex.pk)

    assert tamanos_de_imagenes(pdf) == [[(768, 192)]]
    assert _renglones(pdf).count(ROBLEDO) == 1


# Sin el logo que le toca, no hay PDF.


def test_si_el_almacenamiento_no_responde_el_pedido_no_sale_y_la_descarga_avisa(
    client, g, admin, robledo, cemex, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    pedido = bajo_el_umbral(g, robledo, cemex)
    client.force_login(g.compras)
    url = reverse("compras:pdf_del_pedido", args=[pedido.pk])
    assert client.get(url)["Content-Type"] == "application/pdf"

    archivos_en_memoria.caido = True

    with pytest.raises(pedidos.PedidoRechazado, match="intenta de nuevo"):
        pedidos.pdf(pedido)
    respuesta = client.get(url, follow=True)
    assert respuesta.redirect_chain == [(reverse("compras:pedido", args=[pedido.pk]), 302)]
    assert "intenta de nuevo" in elemento(respuesta.text, "[data-mensajes]")


def test_si_el_logo_ya_no_se_puede_leer_el_pedido_no_sale_hasta_que_se_sube_de_nuevo(
    g, admin, robledo, cemex, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    pedido = bajo_el_umbral(g, robledo, cemex)

    archivos_en_memoria.objetos[robledo.logo] = b"\x89PNG ya no es una imagen"

    with pytest.raises(pedidos.PedidoRechazado, match="el logo de la empresa no se puede leer"):
        pedidos.pdf(pedido)
    con_logo(archivos_en_memoria, admin, robledo, png(900, 900))
    assert tamanos_de_imagenes(pedidos.pdf(pedido)) == [[(260, 260)]]


def test_si_el_almacenamiento_no_responde_la_solicitud_no_sale_y_lo_dice(
    client, g, admin, robledo, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    cemento = _por_cotizar(g)
    client.force_login(g.compras)
    archivos_en_memoria.caido = True

    respuesta = client.post(
        reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk]),
        {
            "empresa": robledo.pk,
            "lugar_de_entrega": "Calle Pino 12, Durango",
            "fecha_limite": "2026-11-26",
            "contacto": "Karla Ibarra",
            f"incluir-i{cemento.pk}": "on",
            f"cantidad-i{cemento.pk}": "10",
        },
    )

    assert respuesta["Content-Type"].startswith("text/html")
    assert "intenta de nuevo" in elemento(respuesta.text, "[data-errores-de-la-solicitud]")


# La firma de autorización de la obra: la toma el pedido al emitirse, reducida a su caja de 4.5 ×
# 1.4 cm a 300 dpi (531 × 165 px). La de Arboleda (1040 × 360) sale de 478 × 165; la de Cumbres
# (600 × 300), solo con el cargo, de 331 × 165; la que Arboleda sube después (700 × 200), de
# 531 × 152; el logo de Robledo, de 768 × 192. Daniel Reyes Luna firma por Arboleda y es también
# quien autoriza en la app.

GERENTE = "Gerente de obra"
DANIEL = "Daniel Reyes Luna"
SALAS = "Ing. Rodrigo Salas Montemayor"


@pytest.fixture
def firmadas(admin, g, robledo, archivos_en_memoria):
    """El logo de Robledo y la firma de Arboleda: Daniel Reyes Luna, «Gerente de obra»."""
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    con_firma(
        archivos_en_memoria,
        admin,
        g.obra,
        png(1040, 360, transparente=True),
        cargo=GERENTE,
        nombre=DANIEL,
    )


@pytest.fixture
def cumbres(admin, archivos_en_memoria):
    """La obra Cumbres, con umbral de 500 y la firma de «Superintendente», sin nombre."""
    c = arboleda(obra="Cumbres", sufijo="-cumbres")
    c.obra.umbral_de_autorizacion = D("500")
    c.obra.save()
    con_firma(archivos_en_memoria, admin, c.obra, png(600, 300), cargo="Superintendente")
    return c


def test_ca_1_de_arboleda_sale_firmado_con_la_firma_de_su_obra(g, robledo, cemex, firmadas):
    ca_1 = bajo_el_umbral(g, robledo, cemex)

    pdf = pedidos.pdf(ca_1)

    assert ca_1.folio == "CA-1"
    assert imagenes_del_pdf(pdf) == [(478, 165), (768, 192)]
    texto = texto_del_pdf(pdf)
    assert "Autorizó" in texto and DANIEL in texto and GERENTE in texto


def test_ca_2_de_cumbres_sale_con_la_firma_de_cumbres_solo_con_el_cargo(
    g, robledo, cemex, firmadas, cumbres
):
    bajo_el_umbral(g, robledo, cemex)  # CA-1, de Arboleda
    ca_2 = bajo_el_umbral(cumbres, robledo, cemex)

    pdf = pedidos.pdf(ca_2)

    assert ca_2.folio == "CA-2"
    assert imagenes_del_pdf(pdf) == [(331, 165), (768, 192)]
    texto = texto_del_pdf(pdf)
    assert "Autorizó" in texto and "Superintendente" in texto
    assert GERENTE not in texto and DANIEL not in texto  # ni la firma de Arboleda, ni un nombre


def test_el_que_autoriza_direccion_sale_con_la_firma_de_su_obra(g, admin, robledo, cemex, firmadas):
    firmas_de_autorizacion.guardar(admin, g.obra, cargo="Director de obra", nombre=SALAS)

    pdf = pedidos.pdf(autorizado(g, robledo, cemex))

    assert imagenes_del_pdf(pdf) == [(478, 165), (768, 192)]
    texto = texto_del_pdf(pdf)
    assert "Autorizó" in texto and SALAS in texto and "Director de obra" in texto
    # Con firma, bajo la raya va quien firma por la obra, no quien lo autorizó en la app.
    assert DANIEL not in texto


def test_la_firma_se_toma_al_autorizarlo_no_al_crearlo(
    g, admin, robledo, cemex, firmadas, archivos_en_memoria
):
    pedido = pedido_de_cemento(g, robledo, "3", cemex)  # por autorizar: aún sin firma
    con_firma(
        archivos_en_memoria,
        admin,
        g.obra,
        png(700, 200),
        cargo="Directora de obra",
        nombre="Arq. Lucía Garza",
    )

    pedidos.autorizar(g.direccion, pedido)

    pdf = pedidos.pdf(pedido)
    assert imagenes_del_pdf(pdf) == [(531, 152), (768, 192)]
    texto = texto_del_pdf(pdf)
    assert "Arq. Lucía Garza" in texto and GERENTE not in texto


def test_cambiar_la_firma_no_toca_los_pedidos_ya_emitidos(
    g, admin, robledo, cemex, firmadas, archivos_en_memoria
):
    _para_dos_bajo_el_umbral(g)
    antes = bajo_el_umbral(g, robledo, cemex)

    con_firma(
        archivos_en_memoria,
        admin,
        g.obra,
        png(700, 200),
        cargo="Directora de obra",
        nombre="Arq. Lucía Garza",
    )
    despues = bajo_el_umbral(g, robledo, cemex)

    pdf = pedidos.pdf(antes)
    assert imagenes_del_pdf(pdf) == [(478, 165), (768, 192)]
    assert GERENTE in texto_del_pdf(pdf) and "Arq. Lucía Garza" not in texto_del_pdf(pdf)
    pdf = pedidos.pdf(despues)
    assert imagenes_del_pdf(pdf) == [(531, 152), (768, 192)]
    assert "Arq. Lucía Garza" in texto_del_pdf(pdf) and GERENTE not in texto_del_pdf(pdf)


@pytest.mark.parametrize(
    "cambio",
    [
        pytest.param({"cargo_de_la_firma": ""}, id="firma-sin-cargo"),
        pytest.param({"firma": ""}, id="cargo-sin-firma"),
        pytest.param({"firma": "", "cargo_de_la_firma": ""}, id="nombre-sin-firma"),
    ],
)
def test_la_base_no_guarda_una_firma_a_medias_ni_en_la_obra_ni_en_el_pedido(
    g, robledo, cemex, firmadas, cambio
):
    # Aunque algo se saltara `compras.firmas_de_autorizacion`: la firma impresa siempre dice
    # quién firma.
    pedido = bajo_el_umbral(g, robledo, cemex)  # emitido con la firma de Arboleda
    de_la_obra = FirmaDeAutorizacion.objects.get(obra=g.obra)

    for modelo, pk in ((FirmaDeAutorizacion, de_la_obra.pk), (Pedido, pedido.pk)):
        with pytest.raises(IntegrityError), transaction.atomic():
            modelo.objects.filter(pk=pk).update(**cambio)
        # Control: sin firma, ni cargo ni nombre, sí se guarda.
        modelo.objects.filter(pk=pk).update(firma="", cargo_de_la_firma="", nombre_de_la_firma="")


def test_la_base_no_guarda_dos_firmas_para_la_misma_obra(g, firmadas):
    with pytest.raises(IntegrityError), transaction.atomic():
        FirmaDeAutorizacion.objects.create(obra=g.obra)
    # Control: para otra obra, sí.
    FirmaDeAutorizacion.objects.create(obra=crear_obra("Cumbres"))


def test_cambiar_solo_el_cargo_tampoco_toca_los_ya_emitidos(g, admin, robledo, cemex, firmadas):
    _para_dos_bajo_el_umbral(g)
    antes = bajo_el_umbral(g, robledo, cemex)

    firmas_de_autorizacion.guardar(admin, g.obra, cargo="Director de obra", nombre=DANIEL)

    assert GERENTE in texto_del_pdf(pedidos.pdf(antes))
    assert "Director de obra" in texto_del_pdf(pedidos.pdf(bajo_el_umbral(g, robledo, cemex)))


def test_quitada_la_firma_los_pedidos_nuevos_salen_sin_ella(g, admin, robledo, cemex, firmadas):
    _para_dos_bajo_el_umbral(g)
    antes = bajo_el_umbral(g, robledo, cemex)

    firmas_de_autorizacion.quitar(admin, g.obra)
    despues = bajo_el_umbral(g, robledo, cemex)

    assert imagenes_del_pdf(pedidos.pdf(antes)) == [(478, 165), (768, 192)]
    pdf = pedidos.pdf(despues)
    assert imagenes_del_pdf(pdf) == [(768, 192)]
    assert "Autorizó" not in texto_del_pdf(pdf)  # salió bajo el umbral: nadie lo autorizó en la app


def test_un_pedido_emitido_sin_firma_sigue_sin_ella(g, admin, robledo, cemex, archivos_en_memoria):
    _para_dos_bajo_el_umbral(g)
    sin_firma = bajo_el_umbral(g, robledo, cemex)

    con_firma(archivos_en_memoria, admin, g.obra, png(1040, 360), cargo=GERENTE)

    pdf = pedidos.pdf(sin_firma)
    assert imagenes_del_pdf(pdf) == []
    assert "Autorizó" not in texto_del_pdf(pdf)
    assert imagenes_del_pdf(pedidos.pdf(bajo_el_umbral(g, robledo, cemex))) == [(478, 165)]


def test_el_cancelado_sale_sin_la_imagen_de_la_firma(g, robledo, cemex, firmadas):
    pedido = bajo_el_umbral(g, robledo, cemex)
    assert imagenes_del_pdf(pedidos.pdf(pedido)) == [(478, 165), (768, 192)]

    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")

    pdf = pedidos.pdf(pedido)
    assert imagenes_del_pdf(pdf) == [(768, 192)]
    texto = texto_del_pdf(pdf)
    assert "PEDIDO CANCELADO" in texto
    assert GERENTE not in texto and DANIEL not in texto
    assert "Autorizó" not in texto  # salió bajo el umbral: nadie lo autorizó en la app


def test_el_cancelado_que_autorizo_direccion_dice_quien_lo_autorizo(g, robledo, cemex, firmadas):
    pedido = autorizado(g, robledo, cemex)

    pedidos.cancelar(g.compras, pedido, "Ya no se necesita")

    pdf = pedidos.pdf(pedido)
    assert imagenes_del_pdf(pdf) == [(768, 192)]
    texto = texto_del_pdf(pdf)
    assert "Autorizó" in texto and DANIEL in texto  # quien lo autorizó en la app
    assert GERENTE not in texto  # no la firma de la obra


def test_la_solicitud_no_lleva_firma_aunque_la_obra_la_tenga(client, g, robledo, cemex, firmadas):
    pdf = _solicitud(client, g, robledo, proveedor=cemex.pk)

    assert imagenes_del_pdf(pdf) == [(768, 192)]  # sí lleva el logo
    texto = texto_del_pdf(pdf)
    assert GERENTE not in texto and DANIEL not in texto
    assert "Autorizó" not in texto


def test_si_la_firma_del_pedido_ya_no_se_puede_leer_no_sale_y_el_aviso_no_manda_a_subirla(
    g, admin, robledo, cemex, firmadas, archivos_en_memoria
):
    _para_dos_bajo_el_umbral(g)
    ca_1 = bajo_el_umbral(g, robledo, cemex)
    archivos_en_memoria.objetos[ca_1.firma] = b"\x89PNG ya no es una firma"

    # Subir otra firma a la obra no la arregla: el pedido conserva la suya.
    con_firma(archivos_en_memoria, admin, g.obra, png(700, 200), cargo=GERENTE)

    with pytest.raises(pedidos.PedidoRechazado) as rechazo:
        pedidos.pdf(ca_1)
    aviso = str(rechazo.value)
    assert aviso.endswith("la firma de autorización con que se emitió el pedido no se puede leer.")
    assert "subir" not in aviso
    # Control: el que se emite con la firma nueva sí sale.
    assert imagenes_del_pdf(pedidos.pdf(bajo_el_umbral(g, robledo, cemex))) == [
        (531, 152),
        (768, 192),
    ]
