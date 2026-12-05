"""El PDF del pedido dice a dónde entregar y a quién llamar (spec #28, ticket #30), en el acomodo
de cuatro cajas: «Facturar a» | «Proveedor» arriba y, debajo, «Entregar en» (la obra y su
domicilio) | «Contacto» (quien creó el pedido y su teléfono), siempre los actuales. Solo firma
«Autorizó», en la mitad derecha; sin «Autorizó», no hay sección de firmas.

Los datos son los de #29: Bosques Arboleda emite con Robledo; Cumbres también, y no tiene
domicilio. La firma de Arboleda es la de Daniel Reyes Luna, «Gerente de obra». Karla Ibarra Soto
(compras, «618 123 4567») crea los pedidos y Daniel Reyes Luna (dirección, «618 999 0000»)
autoriza los que rebasan el umbral de 500: 2 bultos a 195 son 452.40 con IVA; 3, 678.60."""

import io
from decimal import Decimal as D

import pytest
from django.urls import reverse
from pypdf import PdfReader

from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.imagenes_de_la_empresa import con_firma
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from obras.tests.utiles import crear_administrador, nombrar
from tests.imagenes import png, tamanos_de_imagenes

pytestmark = pytest.mark.django_db

KARLA = "Karla Ibarra Soto"
DANIEL = "Daniel Reyes Luna"
GERENTE = "Gerente de obra"
DOMICILIO_DE_ARBOLEDA = "Calle Pino 45, Fracc. Bosques Arboleda\nVictoria de Durango, Dgo."
FIRMA_DE_ARBOLEDA = (478, 165)  # la de 1040 × 360, reducida a su caja


@pytest.fixture
def admin():
    return crear_administrador()


def _con_karla_y_daniel(g):
    nombrar(g.compras, "Karla", "Ibarra Soto")
    g.compras.telefono = "618 123 4567"
    g.compras.save()
    nombrar(g.direccion, "Daniel", "Reyes Luna")
    g.direccion.telefono = "618 999 0000"
    g.direccion.save()
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    return g


@pytest.fixture
def g():
    g = _con_karla_y_daniel(arboleda())
    g.obra.domicilio = DOMICILIO_DE_ARBOLEDA
    g.obra.save()
    return g


@pytest.fixture
def c():
    """Cumbres, sin domicilio, con sus propios usuarios."""
    return _con_karla_y_daniel(arboleda(obra="Cumbres", sufijo="-cumbres"))


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def de_arboleda(admin, g, archivos_en_memoria):
    """La firma de Arboleda: Daniel Reyes Luna, «Gerente de obra»."""
    return con_firma(
        archivos_en_memoria, admin, g.obra, png(1040, 360), cargo=GERENTE, nombre=DANIEL
    )


def _pedido(g, empresa, bultos: str):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(bultos), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        empresa,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _bajo_el_umbral(g, empresa):
    return _pedido(g, empresa, "2")  # 452.40


def _autorizado(g, empresa):
    pedido = _pedido(g, empresa, "3")  # 678.60
    pedidos.autorizar(g.direccion, pedido)
    pedido.refresh_from_db()
    return pedido


# Lo que dice el PDF, con dónde lo dice.


def _trozos(pdf: bytes) -> list[tuple[float, float, str]]:
    """Cada trozo de texto de la primera hoja con su posición en la hoja: (x, y, texto)."""
    trozos = []

    def visitar(texto, cm, tm, _fuente, _tamano):
        if texto.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            trozos.append((x, y, " ".join(texto.split())))

    PdfReader(io.BytesIO(pdf)).pages[0].extract_text(visitor_text=visitar)
    return trozos


def _caja(pdf: bytes, etiqueta: str) -> list[str]:
    """Los renglones de la caja que encabeza `etiqueta`, de arriba abajo: lo que queda en su
    columna, desde la etiqueta hasta la tabla de renglones del pedido."""
    trozos = _trozos(pdf)
    ((x0, y0),) = [(x, y) for x, y, t in trozos if t == etiqueta]
    (tabla,) = [y for _, y, t in trozos if t == "Descripción"]
    return [
        t
        for x, y, t in sorted(trozos, key=lambda trozo: -trozo[1])
        if x0 - 2 <= x < x0 + 240 and tabla < y <= y0
    ]


def _a_la_derecha(pdf: bytes, texto: str) -> bool:
    """Si `texto` cae en la mitad derecha de la hoja."""
    (x,) = [x for x, _, t in _trozos(pdf) if t == texto]
    ancho = float(PdfReader(io.BytesIO(pdf)).pages[0].mediabox.width)
    return x > ancho / 2


def _texto(pdf: bytes) -> str:
    return "\n".join(pagina.extract_text() for pagina in PdfReader(io.BytesIO(pdf)).pages)


def _imagenes(pdf: bytes) -> list[tuple[int, int]]:
    return sorted(t for hoja in tamanos_de_imagenes(pdf) for t in hoja)


# «Entregar en».


def test_el_pedido_de_arboleda_se_entrega_en_la_obra_con_su_domicilio(g, robledo):
    pdf = pedidos.pdf(_bajo_el_umbral(g, robledo))

    assert _caja(pdf, "ENTREGAR EN") == [
        "ENTREGAR EN",
        "Bosques Arboleda",
        "Calle Pino 45, Fracc. Bosques Arboleda",
        "Victoria de Durango, Dgo.",
    ]


def test_el_pedido_de_cumbres_sin_domicilio_se_entrega_solo_con_el_nombre(c, robledo):
    pdf = pedidos.pdf(_bajo_el_umbral(c, robledo))

    assert _caja(pdf, "ENTREGAR EN") == ["ENTREGAR EN", "Cumbres"]


def test_la_obra_ya_no_va_en_el_encabezado(g, robledo):
    texto = _texto(pedidos.pdf(_bajo_el_umbral(g, robledo)))

    assert "Obra: Bosques Arboleda" not in texto
    assert "Obra:" not in texto
    assert "Fecha:" in texto  # control: la banda sigue con su fecha


def test_un_domicilio_con_ampersand_y_picos_se_imprime_tal_cual(g, robledo):
    g.obra.domicilio = "Calle 5 & 6 <norte>"
    g.obra.save()

    pdf = pedidos.pdf(_bajo_el_umbral(g, robledo))

    assert _caja(pdf, "ENTREGAR EN") == ["ENTREGAR EN", "Bosques Arboleda", "Calle 5 & 6 <norte>"]


# «Contacto».


def test_el_contacto_es_quien_creo_el_pedido_con_su_telefono(g, robledo):
    pdf = pedidos.pdf(_bajo_el_umbral(g, robledo))

    assert _caja(pdf, "CONTACTO") == ["CONTACTO", KARLA, "Tel. 618 123 4567"]


def test_sin_telefono_el_contacto_lleva_solo_el_nombre(g, robledo):
    g.compras.telefono = ""
    g.compras.save()

    pdf = pedidos.pdf(_bajo_el_umbral(g, robledo))

    assert "Tel." not in _texto(pdf)
    assert _caja(pdf, "CONTACTO") == ["CONTACTO", KARLA]  # control: el nombre sí


def test_el_contacto_del_autorizado_es_quien_lo_creo_no_quien_lo_autorizo(g, robledo):
    pdf = pedidos.pdf(_autorizado(g, robledo))

    assert _caja(pdf, "CONTACTO") == ["CONTACTO", KARLA, "Tel. 618 123 4567"]
    assert "618 999 0000" not in _texto(pdf)


# Siempre los datos actuales.


def test_el_telefono_y_el_domicilio_son_los_de_hoy_tambien_en_un_pedido_ya_emitido(
    client, g, robledo
):
    ca_1 = _bajo_el_umbral(g, robledo)
    assert ca_1.folio == "CA-1"

    g.compras.telefono = "618 765 4321"
    g.compras.save()
    g.obra.domicilio = "Av. Encino 12, Durango"
    g.obra.save()

    client.force_login(g.compras)
    pdf = client.get(reverse("compras:pdf_del_pedido", args=[ca_1.pk])).content
    assert _caja(pdf, "CONTACTO") == ["CONTACTO", KARLA, "Tel. 618 765 4321"]
    assert _caja(pdf, "ENTREGAR EN") == [
        "ENTREGAR EN",
        "Bosques Arboleda",
        "Av. Encino 12, Durango",
    ]
    texto = _texto(pdf)
    assert "618 123 4567" not in texto
    assert "Calle Pino 45" not in texto


# Sin «Elaboró»: solo firma «Autorizó», en la mitad derecha.


@pytest.mark.parametrize(
    "caso", ["bajo-el-umbral", "sobre-el-umbral", "con-firma", "sin-firma", "cancelado"]
)
def test_ningun_pdf_de_pedido_dice_elaboro(g, c, robledo, de_arboleda, caso):
    if caso == "bajo-el-umbral":
        pedido = _bajo_el_umbral(g, robledo)
    elif caso == "sobre-el-umbral":
        pedido = _autorizado(c, robledo)
    elif caso == "con-firma":
        pedido = _autorizado(g, robledo)
    elif caso == "sin-firma":
        pedido = _bajo_el_umbral(c, robledo)
    else:
        pedido = _autorizado(g, robledo)
        pedidos.cancelar(g.compras, pedido, "Ya no se necesita")

    texto = _texto(pedidos.pdf(pedido))

    assert "Elaboró" not in texto
    assert "CONTACTO" in texto  # control: el PDF sí salió con sus cajas


def test_bajo_el_umbral_en_una_obra_sin_firma_no_salen_firmas(c, robledo):
    texto = _texto(pedidos.pdf(_bajo_el_umbral(c, robledo)))

    assert "Autorizó" not in texto
    assert "Elaboró" not in texto
    assert "CONTACTO" in texto


def test_el_autorizado_por_daniel_en_una_obra_sin_firma_dice_quien_lo_autorizo(c, robledo):
    pdf = pedidos.pdf(_autorizado(c, robledo))

    texto = _texto(pdf)
    assert "Autorizó" in texto and DANIEL in texto
    assert _a_la_derecha(pdf, "Autorizó") and _a_la_derecha(pdf, DANIEL)
    assert _imagenes(pdf) == []


def test_bajo_el_umbral_en_arboleda_con_firma_autoriza_con_la_firma_de_la_obra(
    g, robledo, de_arboleda
):
    pdf = pedidos.pdf(_bajo_el_umbral(g, robledo))

    assert _imagenes(pdf) == [FIRMA_DE_ARBOLEDA]
    texto = _texto(pdf)
    assert "Autorizó" in texto and DANIEL in texto and GERENTE in texto
    for firmado in ("Autorizó", DANIEL, GERENTE):
        assert _a_la_derecha(pdf, firmado), firmado


def test_el_cancelado_de_arboleda_sale_sin_la_firma_ni_autorizo(g, robledo, de_arboleda):
    pedido = _bajo_el_umbral(g, robledo)
    assert _imagenes(pedidos.pdf(pedido)) == [FIRMA_DE_ARBOLEDA]

    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")

    pdf = pedidos.pdf(pedido)
    assert _imagenes(pdf) == []
    texto = _texto(pdf)
    assert "Autorizó" not in texto  # nadie lo autorizó en la app
    assert "PEDIDO CANCELADO" in texto  # control: el aviso sí sale


# La solicitud de cotización no cambia.


def test_la_solicitud_de_cotizacion_de_arboleda_no_lleva_las_cajas_nuevas(client, g, robledo):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk]),
        {
            "empresa": robledo.pk,
            "lugar_de_entrega": "Calle Pino 12, Durango",
            "fecha_limite": "2026-11-26",
            "contacto": "Karla Ibarra · compras@robledo.mx",
            f"incluir-i{cemento.pk}": "on",
            f"cantidad-i{cemento.pk}": "10",
        },
    )

    assert respuesta["Content-Type"] == "application/pdf"
    texto = _texto(respuesta.content)
    assert "ENTREGAR EN" not in texto
    assert "Tel. 618 123 4567" not in texto
    assert "Lugar de entrega" in texto and "Calle Pino 12, Durango" in texto
    assert "Contacto" in texto and "Karla Ibarra · compras@robledo.mx" in texto
