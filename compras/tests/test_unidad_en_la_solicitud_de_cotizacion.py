"""El selector de unidad en cada insumo de la Solicitud de cotización (#663): arranca en la unidad
en que se requisitó (la del comparativo), ofrece las que le aplican y «Otra unidad…», y el PDF sale
con la cantidad escrita y el nombre de la unidad elegida. Descargar no guarda nada. Lo que hace el
navegador (convertir al cambiar de unidad, la ventana) está en
`test_unidad_en_la_solicitud_de_cotizacion_en_navegador.py`.

En Arboleda el cemento MAT-CEM está en TON con «1 PZA = 0.00672 TON» (`cemento_en_ton_con_pza`),
la arena MAT-ARE en m3 sin unidades de compra y los guantes de carnaza son un artículo de la bolsa:
12 par."""

import html
import re
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import UnidadPorOmision
from compras import bolsa, empresas, proveedores, requisiciones
from compras.models import Cotizacion, Pedido, RenglonDeRequisicion
from compras.tests.pdf_de_la_solicitud import cantidad_y_unidad, lineas_del_pdf
from compras.tests.utiles import arboleda, cemento_en_ton_con_pza, pza_deja_de_aplicar
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from tests.elementos import elegida, elemento, elementos, opciones, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def pza(g):
    return cemento_en_ton_con_pza(g)


@pytest.fixture
def cemento(g, pza):
    return g.insumo("MAT-CEM")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


@pytest.fixture
def guantes(g):
    return bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(),
        "Constructora Robledo SA de CV",
        clave="CA",
        rfc="CAA010101AB1",
        domicilio="Av. Universidad 100, Durango",
    )


def _requisitar(g, insumo, cantidad, unidad=None):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(1)], insumo, D(cantidad), unidad=unidad, motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    return requisicion


def _url(g):
    return reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])


def _pantalla(client, g, usuario=None) -> str:
    client.force_login(usuario or g.compras)
    return client.get(_url(g)).text


def _renglon(pantalla: str, item) -> str:
    clave = f"a{item.pk}" if hasattr(item, "folio") else f"i{item.pk}"
    return elemento(pantalla, f"[data-renglon={clave}]")


def _selector(pantalla: str, insumo) -> str:
    return elemento(_renglon(pantalla, insumo), f"[data-selector-de-unidad={insumo.pk}]")


def _cantidad(renglon: str) -> str:
    return re.search(r'<input type="number" name="cantidad-[^"]*"[^>]*value="([^"]*)"', renglon)[1]


def _descargar(client, g, empresa, **campos):
    client.force_login(g.compras)
    datos = {
        "empresa": empresa.pk,
        "lugar_de_entrega": "Calle Pino 12, Durango",
        "fecha_limite": "2026-11-26",
        "contacto": "Compras · compras@robledo.mx",
        **campos,
    }
    return client.post(_url(g), datos)


def _del_pdf(respuesta, descripcion: str) -> tuple[str, str]:
    """La cantidad y la unidad del renglón del PDF de `descripcion`."""
    assert respuesta["Content-Type"] == "application/pdf"
    return cantidad_y_unidad(lineas_del_pdf(respuesta.content), descripcion)


def _anotadas() -> list[tuple]:
    """Cada unidad por omisión anotada, con cuándo: anotar de nuevo, aun la misma, la cambia."""
    return list(
        UnidadPorOmision.objects.order_by("pk").values_list(
            "insumo", "tipo", "unidad", "anotada_en"
        )
    )


def _href(enlace: str) -> str:
    return html.unescape(re.search(r'href="([^"]+)"', enlace).group(1))


# ───── Cada insumo trae el selector y arranca en la unidad en que se requisitó ─────


def test_el_cemento_requisitado_en_ton_arranca_en_la_de_opus_y_ofrece_pza_y_otra_unidad(
    client, g, cemento, pza
):
    _requisitar(g, cemento, "2")

    pantalla = _pantalla(client, g)

    selector = _selector(pantalla, cemento)
    assert opciones(selector) == [("", "TON (de Opus)"), (str(pza.pk), "1 PZA = 0.00672 TON")]
    assert elegida(selector) == ""
    assert _cantidad(_renglon(pantalla, cemento)) == "2"
    assert "Otra unidad…" in elemento(selector, "[data-otra-unidad]")
    # Lo escrito se convierte a 4 decimales.
    assert 'data-decimales="4"' in selector
    assert "data-ya-no-aplica" not in selector


def test_el_cemento_requisitado_en_pza_arranca_en_pza(client, g, cemento, pza):
    _requisitar(g, cemento, "50", pza)

    pantalla = _pantalla(client, g)

    assert elegida(_selector(pantalla, cemento)) == str(pza.pk)
    assert _cantidad(_renglon(pantalla, cemento)) == "50"


def test_la_arena_sin_unidades_de_compra_solo_ofrece_la_de_opus_y_otra_unidad(client, g, arena):
    _requisitar(g, arena, "2")

    pantalla = _pantalla(client, g)

    selector = _selector(pantalla, arena)
    assert opciones(selector) == [("", "m3 (de Opus)")]
    assert elegida(selector) == ""
    assert _cantidad(_renglon(pantalla, arena)) == "2"
    assert "Otra unidad…" in elemento(selector, "[data-otra-unidad]")


def test_el_articulo_de_la_bolsa_va_en_su_unidad_sin_selector(client, g, cemento, guantes):
    _requisitar(g, cemento, "2")

    pantalla = _pantalla(client, g)

    de_los_guantes = _renglon(pantalla, guantes)
    assert "<select" not in de_los_guantes
    assert "data-otra-unidad" not in de_los_guantes
    assert _cantidad(de_los_guantes) == "12"
    assert f'for="id_cantidad-a{guantes.pk}">par</label>' in de_los_guantes
    # Control: en la misma pantalla, el cemento sí trae selector.
    assert "<select" in _selector(pantalla, cemento)


def test_tres_requisiciones_del_cemento_van_en_un_renglon_en_la_unidad_mas_usada(
    client, g, cemento, pza
):
    _requisitar(g, cemento, "2")
    _requisitar(g, cemento, "50", pza)
    _requisitar(g, cemento, "30", pza)

    pantalla = _pantalla(client, g)

    assert len(elementos(pantalla, f"[data-renglon=i{cemento.pk}]")) == 1
    del_cemento = _renglon(pantalla, cemento)
    assert elegida(_selector(pantalla, cemento)) == str(pza.pk)
    # 80 + 2 ÷ 0.00672 = 377.619…
    assert "por pedir 377.619 PZA" in texto(del_cemento)


@pytest.mark.parametrize(
    ("primera", "segunda", "en_pza", "por_pedir"),
    [
        (("2", False), ("50", True), False, "por pedir 2.336 TON"),
        (("50", True), ("2", False), True, "por pedir 347.619 PZA"),
    ],
    ids=["primero-ton", "primero-pza"],
)
def test_en_un_empate_arranca_en_la_unidad_de_la_primera_requisicion(
    client, g, cemento, pza, primera, segunda, en_pza, por_pedir
):
    for cantidad, con_pza in (primera, segunda):
        _requisitar(g, cemento, cantidad, pza if con_pza else None)

    pantalla = _pantalla(client, g)

    assert elegida(_selector(pantalla, cemento)) == (str(pza.pk) if en_pza else "")
    assert por_pedir in texto(_renglon(pantalla, cemento))


def test_quien_solo_ve_los_pedidos_ve_lo_por_cotizar_sin_formulario_ni_selector(client, g, cemento):
    _requisitar(g, cemento, "2")
    ve = con_rol(crear_administrador("admin-ve"), crear_usuario("ve"), g.obra, "pedidos.ver")

    contenido = elemento(_pantalla(client, g, ve), "#contenido")

    assert "Por cotizar" in contenido and "Cemento gris" in contenido
    assert 'method="post"' not in contenido
    assert "<select" not in contenido and "data-otra-unidad" not in contenido
    # Control: compras, en la misma obra, sí trae el selector.
    assert "<select" in _selector(_pantalla(client, g), cemento)


def test_el_selector_lleva_el_rotulo_de_las_otras_capturas_de_cantidad(client, g, cemento):
    """«Unidad», como en la compra previa, el envío de un traspaso o «Editar cantidades» de la
    requisición: la solicitud no estrena uno."""
    _requisitar(g, cemento, "2")

    selector = _selector(_pantalla(client, g), cemento)

    assert re.findall(r"<label[^>]*>(.*?)</label>", selector) == ["Unidad"]


# ───── El PDF sale con la cantidad escrita y la unidad elegida ─────


def test_el_pdf_sale_en_la_unidad_elegida_con_lo_escrito_y_sin_la_equivalencia(
    client, g, cemento, pza, robledo
):
    _requisitar(g, cemento, "2")
    cemento_en = {f"incluir-i{cemento.pk}": "on", f"unidad-i{cemento.pk}": str(pza.pk)}

    respuesta = _descargar(client, g, robledo, **cemento_en, **{f"cantidad-i{cemento.pk}": "298"})

    assert _del_pdf(respuesta, "Cemento gris") == ("298", "PZA")
    pdf = " ".join(lineas_del_pdf(respuesta.content))
    assert "0.00672" not in pdf and "TON" not in pdf


def test_sin_tocar_el_selector_el_pdf_sale_en_la_unidad_del_comparativo(
    client, g, cemento, robledo
):
    _requisitar(g, cemento, "2")

    respuesta = _descargar(
        client,
        g,
        robledo,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": "",
            f"cantidad-i{cemento.pk}": "2",
        },
    )

    assert _del_pdf(respuesta, "Cemento gris") == ("2", "TON")


def test_requisitado_en_pza_y_con_la_de_opus_elegida_el_pdf_dice_ton(
    client, g, cemento, pza, robledo
):
    """El comparativo está en PZA: el nombre de la de Opus sale del insumo, no del comparativo."""
    _requisitar(g, cemento, "50", pza)

    respuesta = _descargar(
        client,
        g,
        robledo,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": "",
            f"cantidad-i{cemento.pk}": "0.336",
        },
    )

    assert _del_pdf(respuesta, "Cemento gris") == ("0.336", "TON")
    assert "PZA" not in lineas_del_pdf(respuesta.content)


def test_requisitado_en_la_unidad_de_opus_anterior_el_pdf_sale_en_la_nueva(
    client, g, cemento, pza, robledo
):
    """Lo capturado en la unidad de Opus anterior, sin unidad de compra, se lee en la nueva (ADR
    0019). El cemento se requisitó en 2 TON y después pasó a KG: el renglón sigue diciendo «por
    pedir 2 TON», el selector arranca en «KG (de Opus)», sin rótulo de «ya no aplica», y sin
    tocarlo el PDF dice 2 KG."""
    _requisitar(g, cemento, "2")
    pza_deja_de_aplicar(g, pza)

    pantalla = _pantalla(client, g)
    respuesta = _descargar(
        client,
        g,
        robledo,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": "",
            f"cantidad-i{cemento.pk}": "2",
        },
    )

    selector = _selector(pantalla, cemento)
    assert "por pedir 2 TON" in texto(_renglon(pantalla, cemento))
    assert elegida(selector) == ""
    assert opciones(selector)[0] == ("", "KG (de Opus)")
    assert "ya no aplica" not in selector
    assert _del_pdf(respuesta, "Cemento gris") == ("2", "KG")


def test_sin_javascript_sale_lo_escrito_sin_convertir(client, g, cemento, pza, robledo):
    """Elige PZA y deja el 2 que proponía en TON: no se convierte."""
    _requisitar(g, cemento, "2")

    respuesta = _descargar(
        client,
        g,
        robledo,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": str(pza.pk),
            f"cantidad-i{cemento.pk}": "2",
        },
    )

    assert _del_pdf(respuesta, "Cemento gris") == ("2", "PZA")


def test_la_cantidad_no_tiene_maximo(client, g, cemento, robledo):
    _requisitar(g, cemento, "2")

    respuesta = _descargar(
        client,
        g,
        robledo,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": "",
            f"cantidad-i{cemento.pk}": "500",
        },
    )

    assert _del_pdf(respuesta, "Cemento gris") == ("500", "TON")


def test_cada_renglon_del_pdf_lleva_su_cantidad_y_su_unidad(
    client, g, cemento, pza, arena, guantes, robledo
):
    _requisitar(g, cemento, "2")
    _requisitar(g, arena, "2")

    respuesta = _descargar(
        client,
        g,
        robledo,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": str(pza.pk),
            f"cantidad-i{cemento.pk}": "298",
            f"incluir-i{arena.pk}": "on",
            f"unidad-i{arena.pk}": "",
            f"cantidad-i{arena.pk}": "2",
            f"incluir-a{guantes.pk}": "on",
            f"cantidad-a{guantes.pk}": "12",
        },
    )

    assert _del_pdf(respuesta, "Cemento gris") == ("298", "PZA")
    assert _del_pdf(respuesta, "Arena") == ("2", "m3")
    assert _del_pdf(respuesta, "Guantes de carnaza") == ("12", "par")


def test_una_unidad_que_no_es_del_insumo_no_da_pdf_y_el_error_sale_en_su_renglon(
    client, g, cemento, pza, arena, robledo
):
    _requisitar(g, cemento, "2")
    _requisitar(g, arena, "2")
    viaje = unidades.definir(g.compras, arena, "viaje", D("7"))
    datos = {f"incluir-i{cemento.pk}": "on", f"cantidad-i{cemento.pk}": "2"}

    respuesta = _descargar(client, g, robledo, **datos, **{f"unidad-i{cemento.pk}": str(viaje.pk)})

    assert respuesta["Content-Type"].startswith("text/html")
    del_cemento = _renglon(respuesta.text, cemento)
    assert "errorlist" in elemento(del_cemento, f"[data-selector-de-unidad={cemento.pk}]")
    assert "errorlist" not in _renglon(respuesta.text, arena)
    # Control: con PZA, que sí es suya, sí hay PDF.
    con_pza = _descargar(client, g, robledo, **datos, **{f"unidad-i{cemento.pk}": str(pza.pk)})
    assert _del_pdf(con_pza, "Cemento gris") == ("2", "PZA")


def test_la_unidad_de_un_renglon_sin_marcar_no_impide_el_pdf(client, g, cemento, arena, robledo):
    """Como su cantidad, la unidad de un renglón sin marcar no sale al PDF, así que no se valida.
    El cemento sin marcar lleva «viaje», que es de la arena; la arena, marcada, va en «viaje»."""
    _requisitar(g, cemento, "2")
    _requisitar(g, arena, "2")
    viaje = unidades.definir(g.compras, arena, "viaje", D("7"))
    datos = {
        f"unidad-i{cemento.pk}": str(viaje.pk),
        f"cantidad-i{cemento.pk}": "2",
        f"incluir-i{arena.pk}": "on",
        f"unidad-i{arena.pk}": str(viaje.pk),
        f"cantidad-i{arena.pk}": "1",
    }

    respuesta = _descargar(client, g, robledo, **datos)

    assert _del_pdf(respuesta, "Arena") == ("1", "viaje")
    assert "Cemento gris" not in lineas_del_pdf(respuesta.content)
    # Control: marcado, el mismo cemento en «viaje» sí impide el PDF.
    marcado = _descargar(client, g, robledo, **datos, **{f"incluir-i{cemento.pk}": "on"})
    assert marcado["Content-Type"].startswith("text/html")
    assert "errorlist" in _selector(marcado.text, cemento)


# ───── «Otra unidad…» sin JavaScript, y descargar no guarda nada ─────


def test_sin_javascript_otra_unidad_lleva_a_las_unidades_del_insumo_y_regresa_a_la_solicitud(
    client, g, cemento, arena
):
    _requisitar(g, cemento, "2")
    _requisitar(g, arena, "2")

    enlace = elemento(_selector(_pantalla(client, g), arena), "[data-otra-unidad]")
    assert urlsplit(_href(enlace)).path == reverse("compras:unidades", args=[arena.pk])
    respuesta = client.post(_href(enlace), {"nombre": "viaje", "factor": "7"})

    assert respuesta.url == _url(g)
    de_vuelta = _pantalla(client, g)
    (viaje,) = unidades.de(arena)
    assert (str(viaje.pk), "1 viaje = 7 m3") in opciones(_selector(de_vuelta, arena))
    # Control: el cemento es de otra clave, y su «Otra unidad…» lleva a su propia página.
    assert "viaje" not in _selector(de_vuelta, cemento)
    del_cemento = _href(elemento(_selector(de_vuelta, cemento), "[data-otra-unidad]"))
    assert urlsplit(del_cemento).path == reverse("compras:unidades", args=[cemento.pk])
    assert parse_qs(urlsplit(del_cemento).query) == {"siguiente": [_url(g)]}


def test_descargar_en_otra_unidad_no_guarda_nada(client, g, cemento, pza, robledo):
    requisicion = _requisitar(g, cemento, "2")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    modelos = (Cambio, Cotizacion, Pedido, UnidadPorOmision)
    antes = {modelo: modelo.objects.count() for modelo in modelos}
    # La requisición ya anotó la de Opus: descargar tampoco la cambia ni la vuelve a anotar.
    anotadas = _anotadas()
    assert anotadas

    respuesta = _descargar(
        client,
        g,
        robledo,
        proveedor=cemex.pk,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": str(pza.pk),
            f"cantidad-i{cemento.pk}": "298",
        },
    )

    assert _del_pdf(respuesta, "Cemento gris") == ("298", "PZA")
    assert {modelo: modelo.objects.count() for modelo in modelos} == antes
    assert _anotadas() == anotadas
    (renglon,) = RenglonDeRequisicion.objects.filter(requisicion=requisicion)
    assert (renglon.unidad_de_compra, renglon.unidad, renglon.cantidad) == (None, "TON", D("2"))
    cotizacion = client.get(reverse("compras:nueva_cotizacion", args=[g.obra.pk])).text
    del_cemento = elemento(cotizacion, f"[data-renglon=i{cemento.pk}]")
    assert elegida(elemento(del_cemento, f"[data-selector-de-unidad={cemento.pk}]")) == ""


# ───── La unidad que ya no aplica ─────


@pytest.fixture
def costal(g, cemento, pza):
    """El cemento se requisitó en 50 PZA y después pasó a KG: PZA ya no aplica y le aplica «1
    COSTAL = 50 KG»."""
    _requisitar(g, cemento, "50", pza)
    return pza_deja_de_aplicar(g, pza)


def test_la_que_ya_no_aplica_arranca_rotulada_y_ofrece_las_que_aplican(
    client, g, cemento, pza, costal
):
    pantalla = _pantalla(client, g)

    selector = _selector(pantalla, cemento)
    assert opciones(selector) == [
        ("", "KG (de Opus)"),
        (str(costal.pk), "1 COSTAL = 50 KG"),
        (str(pza.pk), "PZA (ya no aplica)"),
    ]
    assert elegida(selector) == str(pza.pk)
    assert f'data-ya-no-aplica="{pza.pk}"' in selector
    assert _cantidad(_renglon(pantalla, cemento)) == "50"


def test_en_la_que_ya_no_aplica_se_descarga_con_su_nombre_guardado(
    client, g, cemento, pza, costal, robledo
):
    unidades.renombrar(pza.del_catalogo, "PIEZA")

    respuesta = _descargar(
        client,
        g,
        robledo,
        **{
            f"incluir-i{cemento.pk}": "on",
            f"unidad-i{cemento.pk}": str(pza.pk),
            f"cantidad-i{cemento.pk}": "50",
        },
    )

    assert _del_pdf(respuesta, "Cemento gris") == ("50", "PZA")


def test_con_la_cantidad_vacia_no_hay_pdf_y_con_ella_sale_en_la_elegida(
    client, g, cemento, pza, costal, robledo
):
    datos = {f"incluir-i{cemento.pk}": "on", f"unidad-i{cemento.pk}": str(costal.pk)}

    vacia = _descargar(client, g, robledo, **datos, **{f"cantidad-i{cemento.pk}": ""})

    assert vacia["Content-Type"].startswith("text/html")
    assert "Escribe cuánto se cotiza." in _renglon(vacia.text, cemento)
    con_siete = _descargar(client, g, robledo, **datos, **{f"cantidad-i{cemento.pk}": "7"})
    assert _del_pdf(con_siete, "Cemento gris") == ("7", "COSTAL")
