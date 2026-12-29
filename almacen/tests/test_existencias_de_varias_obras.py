"""Existencias en un almacén que surte a varias obras (#213): desde cualquiera se ve lo mismo, con
el permiso de la obra desde la que se entra, y cada unidad se elige por pantalla.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; «Los Fresnos», solo a la suya. El
cemento (MAT-CEM) va en bulto, la arena (MAT-ARE) en m3 y el tabique (MAT-TAB) solo está en Etapa 1.
La liga se mueve a mano (`almacen_comun.compartir`). Las recepciones y devoluciones de verdad:
`compras/tests/test_almacen_de_varias_obras.py`."""

import html
import re
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import almacenes, conteos, libro, unidades
from almacen.models import TipoDeDocumento
from almacen.tests.almacen_comun import compartir, surtir_cumbres
from almacen.tests.inventario_inicial import direccion_de
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

CEMENTO, ARENA, TABIQUE = "MAT-CEM", "MAT-ARE", "MAT-TAB"


@pytest.fixture
def c():
    """Los datos comunes de los casos, ya con lo recibido, y `compras`, que ve el almacén y los
    costos en todas las obras."""
    una, otra = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    fresnos = obra_con_almacen("Los Fresnos")
    surtir_cumbres(una, otra)
    tabique = _insumo(una.obra, TABIQUE, unidad="pza", descripcion="Tabique rojo recocido")
    fresnos.entra(CEMENTO, "15", costo="190")
    una.entra(TABIQUE, "500", costo="4")
    compras = crear_usuario("compras")
    asignar(compras, "compras")
    return SimpleNamespace(una=una, otra=otra, fresnos=fresnos, tabique=tabique, compras=compras)


def _url(de) -> str:
    return reverse("almacen:existencias", args=[de.obra.pk])


def _celdas(pagina: str, insumo) -> dict[str, str]:
    """Lo que dice el renglón del insumo: su existencia y, con costos, el promedio y el importe."""
    renglon = elemento(pagina, f"[data-existencia={insumo.pk}]")
    celdas = {"Existencia": texto(elemento(renglon, "[data-cantidades]"))}
    for rotulo in ("Costo promedio", "Importe"):
        for celda in elementos(renglon, f"[data-etiqueta={rotulo}]"):
            celdas[rotulo] = texto(celda)
    return celdas


def _claves(pagina: str) -> list[str]:
    return [texto(elemento(r, "[data-clave]")) for r in elementos(pagina, "[data-existencia]")]


# ───── La misma existencia al mismo costo ─────


def test_las_dos_obras_ven_120_bultos_a_205_y_los_fresnos_sigue_con_sus_15(client, c):
    client.force_login(c.compras)

    comunes = {
        "Existencia": "120 bulto",
        "Costo promedio": "$205.00 / bulto",
        "Importe": "$24,600.00",
    }
    assert _celdas(client.get(_url(c.una)).text, c.una.insumo(CEMENTO)) == comunes
    assert _celdas(client.get(_url(c.otra)).text, c.otra.insumo(CEMENTO)) == comunes
    de_fresnos = client.get(_url(c.fresnos)).text
    assert _claves(de_fresnos) == [CEMENTO]
    assert _celdas(de_fresnos, c.fresnos.insumo(CEMENTO)) == {
        "Existencia": "15 bulto",
        "Costo promedio": "$190.00 / bulto",
        "Importe": "$2,850.00",
    }


def test_el_tabique_de_etapa_1_sale_tambien_en_etapa_2_y_no_en_los_fresnos(client, c):
    c.una.entra(ARENA, "3", costo="300")
    client.force_login(c.compras)

    for de in (c.una, c.otra):
        pagina = client.get(_url(de)).text
        # Un renglón por clave, por descripción: Arena, Cemento gris y Tabique.
        assert _claves(pagina) == [ARENA, CEMENTO, TABIQUE]
        assert _celdas(pagina, c.tabique) == {
            "Existencia": "500 pza",
            "Costo promedio": "$4.00 / pza",
            "Importe": "$2,000.00",
        }
    assert _claves(client.get(_url(c.fresnos)).text) == [CEMENTO]


def test_buscar_en_etapa_2_halla_el_tabique_de_etapa_1(client, c):
    client.force_login(c.otra.almacenista)

    assert _claves(client.get(_url(c.otra), {"q": "recocido"}).text) == [TABIQUE]
    assert _claves(client.get(_url(c.otra), {"q": "mat-cem"}).text) == [CEMENTO]


# ───── De qué almacén se trata ─────


def test_la_pantalla_dice_de_que_almacen_se_trata_solo_si_surte_a_varias(client, c):
    client.force_login(c.compras)

    for de in (c.una, c.otra):
        pagina = client.get(_url(de)).text
        assert (
            texto(elemento(pagina, "[data-almacen]"))
            == "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
        )
    pagina = client.get(_url(c.fresnos)).text
    assert "surte a" not in pagina
    assert texto(elemento(pagina, "[data-almacen]")) == "Almacén de Los Fresnos"


@pytest.mark.parametrize(
    ("paso", "dice"),
    [
        ("en captura", "El inventario inicial se está capturando."),
        ("por autorizar", "El inventario inicial espera autorización."),
        ("hecho", "Inventario inicial del "),
    ],
)
def test_la_liga_al_inventario_inicial_lo_abre_desde_la_obra_que_se_mira(client, c, paso, dice):
    """Lo abrió Etapa 1, y Compras ve las dos: sin decir cuál, la de Etapa 2 lo sacaría de ella."""
    inventario = conteos.crear_inventario_inicial(c.una.almacenista, c.una.obra)
    if paso != "en captura":
        for renglon in inventario.renglones.all():
            conteos.contar(c.una.almacenista, renglon, D("90"))
        conteos.terminar(c.una.almacenista, inventario)
    if paso == "hecho":
        conteos.autorizar(direccion_de(c.una.obra), inventario)
    client.force_login(c.compras)
    su_url = reverse("almacen:conteo", args=[inventario.pk])

    def liga(de) -> str:
        pagina = elemento(client.get(_url(de)).text, "#contenido")
        ((url, rotulo),) = re.findall(rf'<a href="({su_url}[^"]*)">(.*?)</a>', pagina)
        assert rotulo.startswith(dice)
        return url

    assert liga(c.otra) == f"{su_url}?obra={c.otra.obra.pk}"
    assert client.get(liga(c.otra)).context["obra"] == c.otra.obra
    # Control: desde la que lo abrió, la liga sola.
    assert liga(c.una) == su_url
    assert client.get(liga(c.una)).context["obra"] == c.una.obra


def test_con_tres_obras_las_nombra_a_las_tres(client, c):
    compartir(c.una.obra, crear_obra("Bodega de paso"))
    client.force_login(c.otra.almacenista)

    assert (
        texto(elemento(client.get(_url(c.otra)).text, "[data-almacen]"))
        == "Almacén Cumbres: surte a Bodega de paso, Cumbres Etapa 1 y Cumbres Etapa 2"
    )


# ───── El permiso de la obra desde la que se entra ─────


def test_quien_ve_el_almacen_solo_en_etapa_1_abre_la_suya_y_la_de_etapa_2_no(client, c):
    consulta = crear_usuario("consulta")
    con_rol(crear_administrador(), consulta, c.una.obra, Accion.VER_ALMACEN)
    client.force_login(consulta)

    respuesta = client.get(_url(c.una))
    assert respuesta.status_code == 200
    assert _celdas(respuesta.text, c.una.insumo(CEMENTO)) == {"Existencia": "120 bulto"}
    assert client.get(_url(c.otra)).status_code == 403


def test_los_costos_se_ven_solo_desde_la_obra_donde_se_ven(client, c):
    admin, consulta = crear_administrador(), crear_usuario("consulta")
    con_rol(admin, consulta, c.una.obra, Accion.VER_ALMACEN, Accion.VER_COSTOS)
    con_rol(admin, consulta, c.otra.obra, Accion.VER_ALMACEN)
    client.force_login(consulta)

    desde_1 = _celdas(client.get(_url(c.una)).text, c.una.insumo(CEMENTO))
    assert desde_1["Costo promedio"] == "$205.00 / bulto"
    pagina = client.get(_url(c.otra)).text
    # Ni en el cemento, que es suyo, ni en el tabique, que es de la obra donde sí los ve.
    assert _celdas(pagina, c.otra.insumo(CEMENTO)) == {"Existencia": "120 bulto"}
    assert _celdas(pagina, c.tabique) == {"Existencia": "500 pza"}
    assert "$" not in elemento(pagina, "#contenido")


# ───── La unidad es de cada pantalla ─────


def test_ver_en_ton_desde_etapa_2_lee_6_ton_y_etapa_1_sigue_como_estaba(client, c):
    de_1, de_2 = c.una.insumo(CEMENTO), c.otra.insumo(CEMENTO)
    ton = unidades.definir(c.una.almacenista, de_1, "ton", D("20"))
    client.force_login(c.compras)
    antes = _celdas(client.get(_url(c.una)).text, de_1)

    en_ton = _celdas(client.get(_url(c.otra), {f"u-{de_2.pk}": ton.pk}).text, de_2)

    assert en_ton["Existencia"] == "120 bulto · 6 ton"
    assert en_ton["Costo promedio"] == "$205.00 / bulto $4,100.00 / ton"
    assert _celdas(client.get(_url(c.una)).text, de_1) == antes
    assert antes["Existencia"] == "120 bulto"


def test_la_unidad_en_que_arranca_es_la_de_la_obra_que_mira(client, c):
    """Etapa 1 recibió el tabique en millar y el cemento en ton: arranca en ellas. Etapa 2 no los ha
    movido en ninguna: arranca en la de Opus, y puede verlos en ellas."""
    de_1 = c.una.insumo(CEMENTO)
    ton = unidades.definir(c.una.almacenista, de_1, "ton", D("20"))
    millar = unidades.definir(c.una.almacenista, c.tabique, "millar", D("1000"))
    unidades.anotar(de_1, TipoDeDocumento.RECEPCION, ton)
    unidades.anotar(c.tabique, TipoDeDocumento.RECEPCION, millar)

    client.force_login(c.una.almacenista)
    pagina = client.get(_url(c.una)).text
    assert _celdas(pagina, de_1)["Existencia"] == "120 bulto · 6 ton"
    assert _celdas(pagina, c.tabique)["Existencia"] == "500 pza · 0.5 millar"

    client.force_login(c.otra.almacenista)
    pagina = client.get(_url(c.otra)).text
    assert _celdas(pagina, c.otra.insumo(CEMENTO))["Existencia"] == "120 bulto"
    assert _celdas(pagina, c.tabique)["Existencia"] == "500 pza"
    pagina = client.get(_url(c.otra), {f"u-{c.tabique.pk}": millar.pk}).text
    assert _celdas(pagina, c.tabique)["Existencia"] == "500 pza · 0.5 millar"


# ───── Las unidades de un insumo de otra obra del almacén ─────


def _de_unidades(ruta: str, insumo) -> str:
    return reverse(f"almacen:{ruta}", args=[insumo.pk])


def test_etapa_2_da_de_alta_y_convierte_una_unidad_del_tabique_que_solo_tiene_etapa_1(client, c):
    alta = {"nombre": "millar", "factor": "1000"}
    # Control: quien solo tiene rol en Los Fresnos no la toca.
    client.force_login(c.fresnos.almacenista)
    assert client.post(_de_unidades("alta_de_unidad", c.tabique), alta).status_code == 403
    assert client.get(_de_unidades("convertir_unidad", c.tabique), {"a": ""}).status_code == 403

    client.force_login(c.otra.almacenista)
    renglon = elemento(client.get(_url(c.otra)).text, f"[data-existencia={c.tabique.pk}]")
    enlace = html.unescape(
        re.search(r'href="([^"]*)"', elemento(renglon, "[data-otra-unidad]")).group(1)
    )
    assert client.get(enlace).status_code == 200
    respuesta = client.post(_de_unidades("alta_de_unidad", c.tabique), alta)

    assert respuesta.status_code == 201
    (millar,) = unidades.de(c.tabique)
    # Quedó dada de alta desde la obra donde puede, no desde la del insumo.
    assert (millar.dada_de_alta_por, millar.obra) == (c.otra.almacenista, c.otra.obra)
    assert millar.cambios.get().obra == c.otra.obra
    convertida = client.get(
        _de_unidades("convertir_unidad", c.tabique),
        {"cantidad": "250", "de": "", "a": millar.pk, "decimales": "4"},
    )
    assert convertida.json()["cantidad"] == "0.25"


def test_quien_da_de_alta_en_la_obra_del_insumo_la_deja_desde_ella(client, c):
    """Aunque también pueda en otra del almacén que va antes por nombre."""
    antes = crear_obra("Bodega de paso")
    compartir(c.una.obra, antes)
    asignar(c.una.almacenista, "almacenista", antes)
    client.force_login(c.una.almacenista)

    alta = {"nombre": "millar", "factor": "1000"}
    assert client.post(_de_unidades("alta_de_unidad", c.tabique), alta).status_code == 201

    assert unidades.de(c.tabique)[0].obra == c.una.obra


def test_quien_solo_ve_el_almacen_en_etapa_2_no_da_de_alta_ni_convierte(client, c):
    consulta = crear_usuario("consulta")
    con_rol(crear_administrador(), consulta, c.otra.obra, Accion.VER_ALMACEN)
    client.force_login(consulta)

    pagina = client.get(_url(c.otra)).text

    assert _celdas(pagina, c.tabique) == {"Existencia": "500 pza"}
    assert elementos(pagina, "[data-otra-unidad]") == []
    assert client.get(_de_unidades("convertir_unidad", c.tabique), {"a": ""}).status_code == 403


# ───── Las consultas ─────


def _consultas(client, url) -> tuple[int, str]:
    ContentType.objects.clear_cache()
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200
    return len(consultas.captured_queries), respuesta.text


def test_las_consultas_no_crecen_con_los_insumos_de_la_otra_obra(client, c):
    client.force_login(c.otra.almacenista)
    client.get(_url(c.otra))
    con_2, pagina = _consultas(client, _url(c.otra))
    assert len(_claves(pagina)) == 2

    for n in range(6):
        insumo = _insumo(c.una.obra, f"MAT-X{n}", unidad="pza")
        unidades.definir(c.una.almacenista, insumo, "caja", D("12"))
        libro.registrar_entrada(
            insumo,
            Cantidad(D("5")),
            costo_unitario=D("7"),
            origen=c.una.obra,
            quien=c.una.almacenista,
        )
    con_8, pagina = _consultas(client, _url(c.otra))

    assert len(_claves(pagina)) == 8
    assert con_8 == con_2


def test_obras_del_de_son_las_que_surte_su_almacen_tambien_ella(c):
    assert set(almacenes.obras_del_de(c.otra.obra)) == {c.una.obra, c.otra.obra}
    assert list(almacenes.obras_del_de(c.fresnos.obra)) == [c.fresnos.obra]
