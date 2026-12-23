"""El selector de unidad con «Otra unidad…» (`almacen/_selector_de_unidad.html`) en la solicitud
de ajuste, el conteo físico y el inventario inicial: ofrece la de Opus y las unidades que le
aplican al insumo, arranca en la última con que se capturó ese tipo de documento en la obra (el
inventario inicial cuenta como conteo; un renglón ya contado, en su unidad guardada) y convierte
lo escrito al cambiar de unidad, también para quien no da de alta unidades. «Otra unidad…» solo lo
ve quien las da de alta. Con JavaScript, la ventana: las pruebas en navegador
(`test_otra_unidad_en_ajustes_y_conteos_en_navegador.py`).

En Arboleda, el cemento MAT-CEM va en ton y la arena MAT-ARE en m3; Fresnos tiene el mismo
cemento."""

from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from almacen import ajustes, conteos, unidades
from almacen.models import MotivoDeAjuste, TipoDeDocumento
from almacen.tests.test_libro import _insumo
from almacen.tests.test_otra_unidad_en_el_almacen import (
    _arranca_en,
    _atributo,
    _href,
    _opciones,
    _renglon,
    _selector,
)
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

MERMA = MotivoDeAjuste.MERMA


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def solicita(arboleda):
    """Solicita ajustes y captura conteos físicos en Arboleda, pero no da de alta unidades."""
    return con_rol(
        crear_administrador(), crear_usuario("solicita"), arboleda, Accion.SOLICITAR_AJUSTES
    )


def _convertido(client, selector: str, *, de, a, cantidad: str) -> str:
    """Lo que static/js/capturas.js le pide al almacén al cambiar el selector de `de` a `a` (el
    pk; vacía, la de Opus) con `cantidad` escrita: la ruta y los decimales del selector."""
    consulta = {
        "de": de.pk if de else "",
        "a": a.pk if a else "",
        "decimales": _atributo(selector, "data-decimales"),
        "cantidad": cantidad,
    }
    respuesta = client.get(_atributo(selector, "data-convertir"), consulta)
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()["cantidad"]


def _de_fresnos(clave="MAT-CEM", unidad="ton"):
    """El insumo de Fresnos con la clave, y su almacenista."""
    fresnos = crear_obra("Fresnos")
    almacenista = crear_usuario("almacenista-de-fresnos")
    asignar(almacenista, "almacenista", fresnos)
    return _insumo(fresnos, clave, unidad), almacenista


def _ajuste(insumo) -> str:
    return reverse("almacen:solicitar_ajuste", args=[insumo.pk])


def test_el_ajuste_ofrece_las_que_aplican_y_arranca_en_la_ultima_usada_en_ajustes(
    client, arboleda, almacenista
):
    cemento = _insumo(arboleda, "MAT-CEM", "ton")
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.001"))
    cemento_fresnos, de_fresnos = _de_fresnos()
    saco = unidades.definir(de_fresnos, cemento_fresnos, "saco", D("0.05"))
    client.force_login(almacenista)
    # Sin ningún ajuste, en la de Opus aunque tenga unidades de compra.
    assert _arranca_en(client.get(_ajuste(cemento)).text, cemento) == "ton (de Opus)"

    ajustes.solicitar(almacenista, cemento, D("4"), en_mas=True, motivo=MERMA, unidad=kilo)
    # Después se da de alta el costal (la más reciente) y Fresnos, que comparte la clave, ajusta
    # su cemento en saco: ninguno de los dos cambia con cuál arranca el ajuste aquí.
    unidades.definir(almacenista, cemento, "costal", D("0.04"))
    ajustes.solicitar(de_fresnos, cemento_fresnos, D("2"), en_mas=True, motivo=MERMA, unidad=saco)

    selector = _selector(client.get(_ajuste(cemento)).text, cemento)
    assert _opciones(selector) == [
        "ton (de Opus)",
        "1 costal = 0.04 ton",
        "1 kilo = 0.001 ton",
        "1 saco = 0.05 ton",
    ]
    assert _arranca_en(selector, cemento) == "1 kilo = 0.001 ton"
    enlace = elemento(selector, "[data-otra-unidad]")
    assert "Otra unidad…" in enlace
    respuesta = client.post(_href(enlace), {"nombre": "bulto", "factor": "0.05"})
    assert respuesta.status_code == 302
    assert respuesta.url == _ajuste(cemento)


def test_quien_solo_solicita_ajustes_no_ve_otra_unidad_pero_convierte_lo_escrito(
    client, arboleda, almacenista, solicita
):
    cemento = _insumo(arboleda, "MAT-CEM", "ton")
    pza = unidades.definir(almacenista, cemento, "PZA", D("0.00672"))

    client.force_login(solicita)
    pagina = client.get(_ajuste(cemento)).text
    client.force_login(almacenista)
    del_que_da_de_alta = client.get(_ajuste(cemento)).text

    # Los dos ven el mismo selector; «Otra unidad…» y su ventana, solo quien da de alta.
    selector = _selector(pagina, cemento)
    assert _opciones(selector) == ["ton (de Opus)", "1 PZA = 0.00672 ton"]
    assert "data-otra-unidad" not in pagina and "data-ventana-de-unidad" not in pagina
    assert "Otra unidad…" in elemento(_selector(del_que_da_de_alta, cemento), "[data-otra-unidad]")
    assert "data-ventana-de-unidad" in del_que_da_de_alta
    # Cambiar de unidad sí convierte, a los 4 decimales de la cantidad: 1.5 ton son
    # 223.2142857… PZA.
    client.force_login(solicita)
    assert _convertido(client, selector, de=None, a=pza, cantidad="1.5") == "223.2143"


@pytest.mark.parametrize("inicial", [False, True], ids=["conteo físico", "inventario inicial"])
def test_cada_renglon_del_conteo_arranca_en_su_unidad_o_en_la_ultima_usada_en_conteos(
    client, arboleda, almacenista, inicial
):
    cemento, arena = _insumo(arboleda, "MAT-CEM", "ton"), _insumo(arboleda, "MAT-ARE", "m3")
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.001"))
    lata = unidades.definir(almacenista, arena, "lata", D("0.019"))
    # Un conteo anterior contó la arena en lata y se descartó.
    anterior = conteos.crear(almacenista, arboleda)
    conteos.contar(
        anterior.creado_por,
        conteos.agregar(anterior.creado_por, anterior, arena),
        D("3"),
        unidad=lata,
    )
    conteos.descartar(anterior)
    # Después se da de alta la cubeta (la más reciente), la arena se ajusta en cubeta (otro tipo
    # de documento) y Fresnos, que comparte la clave, cuenta su arena en cubeta: nada de eso
    # cambia con cuál arranca la arena aquí.
    cubeta = unidades.definir(almacenista, arena, "cubeta", D("0.02"))
    ajustes.solicitar(almacenista, arena, D("5"), en_mas=True, motivo=MERMA, unidad=cubeta)
    arena_fresnos, de_fresnos = _de_fresnos("MAT-ARE", "m3")
    en_fresnos = conteos.crear(de_fresnos, arena_fresnos.obra)
    conteos.contar(
        en_fresnos.creado_por,
        conteos.agregar(en_fresnos.creado_por, en_fresnos, arena_fresnos),
        D("2"),
        unidad=cubeta,
    )

    conteo = (conteos.crear_inventario_inicial if inicial else conteos.crear)(almacenista, arboleda)
    del_cemento, de_la_arena = (
        conteos.agregar(conteo.creado_por, conteo, cemento),
        conteos.agregar(conteo.creado_por, conteo, arena),
    )
    conteos.contar(del_cemento.conteo.creado_por, del_cemento, D("250"), unidad=kilo)
    # El saco, dado de alta después de contar el cemento en kilo, y con el que otro conteo lo
    # capturó después: la última de conteos ya no es la del renglón contado.
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))
    unidades.anotar(cemento, TipoDeDocumento.CONTEO, saco)
    client.force_login(almacenista)
    pagina = client.get(conteos.enlace(conteo)).text

    # Cada renglón es su propia captura: su cantidad y su selector.
    assert f'name="c-{del_cemento.pk}"' in _renglon(pagina, cemento)
    assert f'name="c-{de_la_arena.pk}"' in _renglon(pagina, arena)
    del_cemento_html, de_la_arena_html = _selector(pagina, cemento), _selector(pagina, arena)
    assert _opciones(del_cemento_html) == [
        "ton (de Opus)",
        "1 kilo = 0.001 ton",
        "1 saco = 0.05 ton",
    ]
    assert _opciones(de_la_arena_html) == [
        "m3 (de Opus)",
        "1 cubeta = 0.02 m3",
        "1 lata = 0.019 m3",
    ]
    # El cemento ya contado, en su unidad; la arena sin contar, en la última usada en conteos.
    assert _arranca_en(del_cemento_html, cemento) == "1 kilo = 0.001 ton"
    assert _arranca_en(de_la_arena_html, arena) == "1 lata = 0.019 m3"
    for selector in (del_cemento_html, de_la_arena_html):
        enlace = elemento(selector, "[data-otra-unidad]")
        assert "Otra unidad…" in enlace
        assert parse_qs(urlsplit(_href(enlace)).query)["siguiente"] == [conteos.enlace(conteo)]


def test_quien_solo_captura_el_conteo_fisico_no_ve_otra_unidad_pero_convierte_lo_escrito(
    client, arboleda, almacenista, solicita
):
    cemento, arena = _insumo(arboleda, "MAT-CEM", "ton"), _insumo(arboleda, "MAT-ARE", "m3")
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.001"))
    pza = unidades.definir(almacenista, arena, "PZA", D("0.00672"))
    conteo = conteos.crear(solicita, arboleda)
    for insumo in (cemento, arena):
        conteos.agregar(conteo.creado_por, conteo, insumo)

    client.force_login(solicita)
    pagina = client.get(conteos.enlace(conteo)).text
    client.force_login(almacenista)
    del_que_da_de_alta = client.get(conteos.enlace(conteo)).text

    # Los dos capturan el conteo con el selector en cada renglón; «Otra unidad…» y su ventana,
    # solo quien da de alta unidades.
    assert _opciones(_selector(pagina, cemento)) == ["ton (de Opus)", "1 kilo = 0.001 ton"]
    assert _opciones(_selector(pagina, arena)) == ["m3 (de Opus)", "1 PZA = 0.00672 m3"]
    assert "data-otra-unidad" not in pagina and "data-ventana-de-unidad" not in pagina
    for insumo in (cemento, arena):
        assert "Otra unidad…" in elemento(
            _selector(del_que_da_de_alta, insumo), "[data-otra-unidad]"
        )
    assert "data-ventana-de-unidad" in del_que_da_de_alta
    # Cambiar de unidad convierte, a los 10 decimales de lo contado: 1.5 m3 son
    # 223.2142857142|857… PZA; 250 kilo, 0.25 ton.
    client.force_login(solicita)
    de_la_arena = _convertido(client, _selector(pagina, arena), de=None, a=pza, cantidad="1.5")
    del_cemento = _convertido(client, _selector(pagina, cemento), de=kilo, a=None, cantidad="250")
    assert (de_la_arena, del_cemento) == ("223.2142857143", "0.25")


def test_el_conteo_rechaza_una_unidad_que_no_es_del_insumo_y_guarda_los_demas(
    client, arboleda, almacenista
):
    cemento, arena = _insumo(arboleda, "MAT-CEM", "ton"), _insumo(arboleda, "MAT-ARE", "m3")
    unidades.definir(almacenista, cemento, "kilo", D("0.001"))
    lata = unidades.definir(almacenista, arena, "lata", D("0.019"))
    conteo = conteos.crear(almacenista, arboleda)
    del_cemento, de_la_arena = (
        conteos.agregar(conteo.creado_por, conteo, cemento),
        conteos.agregar(conteo.creado_por, conteo, arena),
    )
    client.force_login(almacenista)

    # La lata es de la arena: el cemento no se cuenta en ella, ni se lee como su unidad de Opus.
    respuesta = client.post(
        conteos.enlace(conteo),
        {
            f"c-{del_cemento.pk}": "250",
            f"u-{del_cemento.pk}": str(lata.pk),
            f"c-{de_la_arena.pk}": "3",
            f"u-{de_la_arena.pk}": str(lata.pk),
        },
        follow=True,
    )

    mensajes = [" ".join(m.split()) for m in elementos(respuesta.text, "[data-mensaje]")]
    assert any("Insumo MAT-CEM: esa unidad no es del insumo." in m for m in mensajes)
    del_cemento.refresh_from_db()
    assert del_cemento.contado is None
    # Control: la arena, en su lata, sí se guardó.
    de_la_arena.refresh_from_db()
    assert (de_la_arena.contado, de_la_arena.unidad_de_compra) == (D("3"), lata)
