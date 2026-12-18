"""La pantalla vieja «Ligar facturas al pedido» se va (ticket #161, spec #150): su dirección
redirige a la pestaña «Pedidos por facturar» con el pedido elegido y la selección que traía; a quien
no abre la bandeja le contesta como la bandeja. El atajo del cuadre del pedido y el enlace de
«Ligadas» llevan a la pestaña, y el menú marca General › Facturas. Ninguna pantalla dice las
leyendas que se quitaron, la hoja de estilos y DESIGN.md ya no tienen la tabla de líneas vieja y
ninguna plantilla de compras quedó sin quien la pinte.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal,
PE-412 en Torre Arce con sus ligadas BV-1990 y BV-1991, y las por ligar BV-2001 a BV-2014."""

import re
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.urls import reverse

from compras.tests.ligar_en_facturas import Encinal, encinal
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

_RAIZ = Path(settings.BASE_DIR)


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _vieja(e: Encinal, folio: str = "PE-412") -> str:
    return reverse("compras:ligar_facturas", args=[e[folio].pk])


def _en_la_pestana(direccion: str) -> tuple[str, dict[str, list[str]], str]:
    partes = urlsplit(direccion)
    return partes.path, parse_qs(partes.query), partes.fragment


def _href(html: str) -> str:
    return unescape(re.search(r'href="([^"]*)"', html)[1])


def _pestana(client, quien, e: Encinal, **mas) -> str:
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"),
        {
            "empresa": e.encinal.pk,
            "pestana": "pedidos_por_facturar",
            "pedido": e["PE-412"].pk,
            **mas,
        },
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _folio_elegido(html: str) -> str:
    elegido = elemento(html, "[data-pedido-elegido]")
    return texto(elemento(elemento(elegido, "[data-encabezado]"), "[data-dato=folio]"))


# La dirección vieja redirige a la pestaña con la selección.


@pytest.mark.parametrize("quien", ["tomas", "ines"])
def test_la_direccion_vieja_redirige_a_la_pestana_con_la_seleccion(client, e, quien):
    bv_2001 = e["BV-2001"].pk
    client.force_login(getattr(e, quien))

    respuesta = client.get(
        _vieja(e), {"marcada": bv_2001, "desplegada": bv_2001, "resaltada": bv_2001}
    )

    assert respuesta.status_code == 302
    camino, consulta, ancla = _en_la_pestana(respuesta.url)
    assert camino == reverse("compras:facturas")
    assert consulta == {
        "empresa": [str(e.encinal.pk)],
        "pestana": ["pedidos_por_facturar"],
        "pedido": [str(e["PE-412"].pk)],
        "marcada": [str(bv_2001)],
        "desplegada": [str(bv_2001)],
        "resaltada": [str(bv_2001)],
    }
    assert ancla == f"candidata-{bv_2001}"
    # Y la pestaña la pinta así: PE-412 elegido, con BV-2001 marcada, desplegada y resaltada.
    html = client.get(respuesta.url).content.decode()
    assert _folio_elegido(html).startswith("PE-412")
    renglon = elemento(elemento(html, "[data-facturas-por-ligar]"), f"[data-candidata={bv_2001}]")
    assert "checked" in elemento(renglon, "[data-casilla]")
    assert elementos(renglon, "[data-cuerpo]")
    assert "data-resaltada" in renglon


def test_sin_seleccion_redirige_al_pedido_elegido(client, e):
    client.force_login(e.tomas)

    respuesta = client.get(_vieja(e, "PE-1003"))

    assert respuesta.status_code == 302
    camino, consulta, ancla = _en_la_pestana(respuesta.url)
    assert (camino, ancla) == (reverse("compras:facturas"), "detalle")
    assert consulta == {
        "empresa": [str(e.encinal.pk)],
        "pestana": ["pedidos_por_facturar"],
        "pedido": [str(e["PE-1003"].pk)],
    }


def test_a_rosa_le_contesta_como_la_bandeja_y_sigue_viendo_el_cuadre_del_pedido(client, e):
    client.force_login(e.rosa)

    de_la_bandeja = client.get(reverse("compras:facturas"), {"empresa": e.encinal.pk})
    vieja = client.get(_vieja(e), {"marcada": e["BV-2001"].pk})

    assert de_la_bandeja.status_code == 403
    assert vieja.status_code == de_la_bandeja.status_code
    # Control: en la página de PE-412 que ella abre, la de sus pagos (no abre el pedido), su bloque
    # de cuadre sigue con sus facturas.
    pagina = client.get(reverse("compras:pagos_del_pedido", args=[e["PE-412"].pk]))
    assert pagina.status_code == 200
    facturas = [
        texto(f) for f in elementos(elemento(pagina.text, "[data-cuadre]"), "[data-factura]")
    ]
    assert len(facturas) == 2
    assert "BV-1990" in facturas[0] and "$684.40" in facturas[0]
    assert "BV-1991" in facturas[1] and "$719.20" in facturas[1]


def test_un_pedido_que_no_se_liga_sigue_dando_404(client, e):
    client.force_login(e.tomas)

    assert client.get(_vieja(e, "PE-417")).status_code == 404
    assert client.get(_vieja(e, "PE-412")).status_code == 302  # control


# El atajo y «Ligadas» llevan a la pestaña.


def test_el_atajo_del_cuadre_lleva_a_la_pestana_con_el_pe412_elegido(client, e):
    client.force_login(e.tomas)
    pagina = client.get(reverse("compras:pedido", args=[e["PE-412"].pk])).text

    atajo = elemento(elemento(pagina, "[data-cuadre]"), "[data-ligar-facturas]")

    assert texto(atajo) == "Ligar facturas (12 por ligar)"
    camino, consulta, _ = _en_la_pestana(_href(atajo))
    assert camino == reverse("compras:facturas")
    assert consulta == {
        "empresa": [str(e.encinal.pk)],
        "pestana": ["pedidos_por_facturar"],
        "pedido": [str(e["PE-412"].pk)],
    }
    assert _folio_elegido(client.get(_href(atajo)).content.decode()).startswith("PE-412")


def test_el_enlace_de_ligadas_lleva_a_la_pestana_con_el_pe412_elegido(client, e):
    client.force_login(e.tomas)
    html = client.get(
        reverse("compras:facturas"),
        {"empresa": e.encinal.pk, "pestana": "ligadas", "factura": e["BV-1990"].pk},
    ).content.decode()

    enlace = elemento(elemento(html, "[data-detalle]"), "[data-a-la-pantalla]")

    assert "Ligar facturas al pedido" not in texto(enlace)
    camino, consulta, _ = _en_la_pestana(_href(enlace))
    assert camino == reverse("compras:facturas")
    assert consulta == {
        "empresa": [str(e.encinal.pk)],
        "pestana": ["pedidos_por_facturar"],
        "pedido": [str(e["PE-412"].pk)],
    }
    assert _folio_elegido(client.get(_href(enlace)).content.decode()).startswith("PE-412")


# El menú resalta General › Facturas.


def test_en_la_pestana_con_el_pe412_el_menu_marca_facturas(client, e):
    menu = elemento(_pestana(client, e.tomas, e), "#menu")

    marcadas = [
        texto(a) for a in re.findall(r'<a\b[^>]*aria-current="page"[^>]*>.*?</a>', menu, re.S)
    ]
    # «Facturas» lleva su cuenta de las por ligar: «Facturas 13».
    assert [m.split()[0] for m in marcadas] == ["Facturas"]
    assert "Pedidos" not in marcadas


# Ninguna pantalla dice las leyendas que se quitaron.

_LEYENDAS = ("No se parecen a ninguna línea", "También encaja", "Con esta factura")
_RESUMEN_VIEJO = re.compile(r"\d+ conceptos?: [^<]*\biguales?\b")


def test_con_bv2001_a_bv2005_marcadas_la_pestana_no_dice_las_leyendas(client, e):
    marcadas = [e[f"BV-200{n}"].pk for n in range(1, 6)]

    html = _pestana(client, e.tomas, e, marcada=marcadas)

    for leyenda in _LEYENDAS:
        assert leyenda not in html, leyenda
    assert not _RESUMEN_VIEJO.search(html)
    # Control: el resumen por veredicto de la barra sí sale.
    resumen = texto(elemento(elemento(html, "[data-barra]"), "[data-resumen]"))
    assert re.match(r"\d+ conceptos: ", resumen), resumen


def test_por_ligar_no_dice_las_leyendas(client, e):
    client.force_login(e.tomas)

    html = client.get(
        reverse("compras:facturas"),
        {"empresa": e.encinal.pk, "pestana": "por_ligar", "factura": e["BV-2001"].pk},
    ).content.decode()

    for leyenda in _LEYENDAS:
        assert leyenda not in html, leyenda
    assert not _RESUMEN_VIEJO.search(html)
    # Control: el detalle trae su tabla de pedidos del proveedor.
    assert elementos(elemento(html, "[data-pedidos-a-proveedor]"), "[data-propuesto]")


# Ya no queda nada de la pantalla vieja.


def test_la_hoja_de_estilos_y_design_ya_no_tienen_la_tabla_de_lineas_vieja():
    hoja = (_RAIZ / "static" / "css" / "app.css").read_text(encoding="utf-8")
    diseno = (_RAIZ / "DESIGN.md").read_text(encoding="utf-8")

    assert ".ligar__lineas" not in hoja
    assert "Ligar facturas al pedido" not in diseno
    # Control: la barra de la pestaña sigue en las dos.
    assert ".barra-comparar" in hoja
    assert "**Barra de comparación**" in diseno


def test_la_plantilla_vieja_ya_no_esta():
    plantillas = _RAIZ / "compras" / "templates" / "compras"

    assert not (plantillas / "ligar_facturas.html").exists()
    assert (plantillas / "_pedido_elegido.html").exists()  # control


def _lo_que_nombra_plantillas() -> str:
    """Las plantillas y el código de las apps, sin sus pruebas ni sus migraciones: donde se incluye,
    se extiende o se pinta una plantilla."""
    apps = [d for d in _RAIZ.iterdir() if (d / "apps.py").exists() or d.name == "config"]
    archivos = [
        *(_RAIZ / "templates").rglob("*.html"),
        *(a for d in apps for a in d.rglob("*.html")),
        *(
            a
            for d in apps
            for a in d.rglob("*.py")
            if not {"tests", "migrations"} & set(a.relative_to(d).parts)
        ),
    ]
    return "\n".join(a.read_text(encoding="utf-8") for a in archivos)


def test_ninguna_plantilla_de_compras_se_quedo_sin_quien_la_pinte():
    """Al quitar la pantalla vieja no quedó ninguna plantilla de compras sin quien la incluya, la
    extienda o la pinte: cada una la nombra, entre comillas, otra plantilla o el código. Un
    comentario que la cita entre acentos graves no cuenta."""
    fuentes = _lo_que_nombra_plantillas()
    plantillas = sorted((_RAIZ / "compras" / "templates" / "compras").glob("*.html"))

    sin_quien = [
        p.name
        for p in plantillas
        if f'"compras/{p.name}"' not in fuentes and f"'compras/{p.name}'" not in fuentes
    ]

    assert sin_quien == []
    assert len(plantillas) > 50  # control: sí las leyó


# El glosario dice dónde se liga.


def test_el_glosario_dice_que_se_liga_desde_pedidos_por_facturar():
    glosario = (_RAIZ / "CONTEXT.md").read_text(encoding="utf-8")

    entrada = glosario.split("**Bandeja de facturas**:", 1)[1].split("\n_Avoid_", 1)[0]
    assert "«Pedidos por facturar»" in entrada
    assert "eligiendo el pedido" in entrada
    assert "desde la pantalla de ese pedido" not in entrada
