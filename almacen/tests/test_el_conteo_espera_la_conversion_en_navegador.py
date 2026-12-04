"""El conteo físico y el inventario inicial no se guardan, envían ni cierran mientras convierten
la unidad de un renglón, en Chromium (fixture `navegador`): junto al selector se lee «Convirtiendo
las cantidades…» y el formulario de la captura no se envía (static/js/capturas.js), ni con
«Guardar», «Enviar a autorizar» o «Cerrar el inventario inicial», ni con Enter en «Contado», ni
con «Agregar insumo» (fuera del formulario, con form=) o «Quitar». La espera es del formulario:
dura mientras algún renglón espera su conversión. Al llegar se envía al primer clic.

La varilla MAT-CEM va en TON, con «1 PZA = 0.00672 TON» y 1.008 TON registradas: 150 PZA son
1.008 TON, sin diferencia. La arena MAT-ARE va en m3, con «1 cubeta = 0.02 m3» y 0.2 m3
registrados: 10 cubeta son 0.2 m3."""

from decimal import Decimal as D

import pytest
from playwright.sync_api import expect

from almacen import conteos, libro, unidades
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.conversion_detenida import detener, esperar, marcar, no_se_recargo, soltar

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CONVIRTIENDO = "Convirtiendo las cantidades…"


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


def _con_existencia(obra, quien, clave, unidad, cantidad):
    insumo = _insumo(obra, clave, unidad)
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D("4000"), origen=obra, quien=quien
    )
    return insumo


@pytest.fixture
def varilla(arboleda, almacenista):
    return _con_existencia(arboleda, almacenista, "MAT-CEM", "TON", "1.008")


@pytest.fixture
def pza(almacenista, varilla):
    return unidades.definir(almacenista, varilla, "PZA", D("0.00672"))


def _abrir(navegador, almacenista, conteo):
    pagina = navegador(almacenista)
    pagina.goto(conteos.enlace(conteo))
    marcar(pagina)
    return pagina


def _renglon(pagina, insumo):
    selector = pagina.locator(f"[data-selector-de-unidad='{insumo.pk}']")
    return pagina.locator("tr[data-captura]").filter(has=selector)


def _contado(pagina, insumo):
    return _renglon(pagina, insumo).locator("input[data-cantidad]")


def _selector(pagina, insumo):
    return _renglon(pagina, insumo).locator("select")


def _aviso(pagina, insumo):
    """«Convirtiendo las cantidades…», junto al selector del renglón."""
    return pagina.locator(f"[data-selector-de-unidad='{insumo.pk}'] [data-convirtiendo-la-unidad]")


def _de_pza_a_ton(pagina, varilla, pza) -> list:
    """150 en la varilla en PZA y, con la conversión detenida, a TON."""
    _selector(pagina, varilla).select_option(str(pza.pk))
    _contado(pagina, varilla).fill("150")
    detenidas = detener(pagina)
    _selector(pagina, varilla).select_option("")
    esperar(pagina, detenidas, 1)
    return detenidas


def _mensaje(pagina):
    return pagina.locator("[data-mensaje]")


def _contado_en_la_base(conteo, insumo):
    renglon = conteo.renglones.get(insumo=insumo)
    return (renglon.contado, renglon.unidad_de_compra)


def test_mientras_convierte_enviar_a_autorizar_no_envia_y_al_llegar_se_cierra_sin_diferencias(
    navegador, arboleda, almacenista, varilla, pza
):
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    pagina = _abrir(navegador, almacenista, conteo)
    detenidas = _de_pza_a_ton(pagina, varilla, pza)

    pagina.get_by_role("button", name="Enviar a autorizar").click()

    expect(_aviso(pagina, varilla)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert _contado_en_la_base(conteo, varilla) == (None, None)
    soltar(pagina, detenidas[0])
    expect(_aviso(pagina, varilla)).to_be_hidden()
    expect(_contado(pagina, varilla)).to_have_value("1.008")
    assert no_se_recargo(pagina)  # no se envía solo

    pagina.get_by_role("button", name="Enviar a autorizar").click()

    expect(_mensaje(pagina)).to_have_text("El conteo no tuvo diferencias: se cerró sin ajustes.")
    assert not conteo.ajustes.exists()


def test_mientras_convierte_ni_enter_ni_guardar_ni_agregar_ni_quitar_envian(
    navegador, arboleda, almacenista, varilla, pza
):
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    pagina = _abrir(navegador, almacenista, conteo)
    detenidas = _de_pza_a_ton(pagina, varilla, pza)

    _contado(pagina, varilla).press("Enter")
    assert no_se_recargo(pagina)
    pagina.get_by_role("button", name="Guardar").click()
    assert no_se_recargo(pagina)
    pagina.get_by_role("button", name="Agregar insumo").click()
    assert no_se_recargo(pagina)
    _renglon(pagina, varilla).get_by_role("button", name="Quitar").click()

    expect(_aviso(pagina, varilla)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert _contado_en_la_base(conteo, varilla) == (None, None)
    assert conteo.renglones.filter(insumo=varilla).exists()

    # Control: ya convertido, Enter sí guarda.
    soltar(pagina, detenidas[0])
    expect(_contado(pagina, varilla)).to_have_value("1.008")
    _contado(pagina, varilla).press("Enter")
    expect(_mensaje(pagina)).to_have_text("Se guardó lo contado.")
    assert _contado_en_la_base(conteo, varilla) == (D("1.008"), None)


def test_con_dos_renglones_convirtiendo_espera_a_los_dos(
    navegador, arboleda, almacenista, varilla, pza
):
    arena = _con_existencia(arboleda, almacenista, "MAT-ARE", "m3", "0.2")
    cubeta = unidades.definir(almacenista, arena, "cubeta", D("0.02"))
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    pagina = _abrir(navegador, almacenista, conteo)
    detenidas = _de_pza_a_ton(pagina, varilla, pza)
    _selector(pagina, arena).select_option(str(cubeta.pk))
    _contado(pagina, arena).fill("10")
    _selector(pagina, arena).select_option("")
    esperar(pagina, detenidas, 2)

    soltar(pagina, detenidas[0])  # la de la varilla

    expect(_aviso(pagina, varilla)).to_be_hidden()
    expect(_contado(pagina, varilla)).to_have_value("1.008")
    expect(_aviso(pagina, arena)).to_have_text(CONVIRTIENDO)
    pagina.get_by_role("button", name="Guardar").click()
    assert no_se_recargo(pagina)
    assert _contado_en_la_base(conteo, varilla) == (None, None)

    soltar(pagina, detenidas[1])  # la de la arena

    expect(_aviso(pagina, arena)).to_be_hidden()
    expect(_contado(pagina, arena)).to_have_value("0.2")
    pagina.get_by_role("button", name="Guardar").click()
    expect(_mensaje(pagina)).to_have_text("Se guardó lo contado.")
    assert _contado_en_la_base(conteo, varilla) == (D("1.008"), None)
    assert _contado_en_la_base(conteo, arena) == (D("0.2"), None)


def test_mientras_convierte_el_inventario_inicial_no_se_cierra_y_al_llegar_no_hay_sobrante(
    navegador, arboleda, almacenista, varilla, pza
):
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    pagina = _abrir(navegador, almacenista, conteo)
    detenidas = _de_pza_a_ton(pagina, varilla, pza)

    pagina.get_by_role("button", name="Cerrar el inventario inicial").click()

    expect(_aviso(pagina, varilla)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    conteo.refresh_from_db()
    assert conteo.estado == "capturando"
    soltar(pagina, detenidas[0])
    expect(_contado(pagina, varilla)).to_have_value("1.008")

    pagina.get_by_role("button", name="Cerrar el inventario inicial").click()

    expect(_mensaje(pagina)).to_have_text(
        "Se cerró el inventario inicial: las existencias quedan como se contaron."
    )
    assert _contado_en_la_base(conteo, varilla) == (D("1.008"), None)
    assert not conteo.ajustes.exists()  # sin sobrante
    assert libro.existencia(varilla) == D("1.008")
