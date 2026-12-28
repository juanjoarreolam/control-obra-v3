"""El selector de fotos de la salida nueva en Chromium (fixture `navegador`, spec #1): cada foto
sube directo al bucket (static/js/subir-foto.js y fotos-de-avance.js), no suben más de las que
caben en una salida (`data-tope-de-fotos`, de `salidas.FOTOS`) y, si se eligen de más, la pantalla
lo dice y lo sigue diciendo cuando terminan de subir las que sí caben (historia 4). Las que regresan
de un envío con errores también se quitan, y si al volver con «Atrás» el navegador ya no las
conservó, la pantalla lo dice. Sin JavaScript, lo que se ve:
`test_pantallas_de_salidas_con_fotos.py`.

El bucket es el doble en memoria (`archivos_en_memoria`): el navegador lo alcanza por
`pagina.route`, y la CSP de la prueba admite su origen, como admite el de R2 en producción
(`tests.bucket_en_el_navegador`)."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import salidas
from almacen.tests.test_salidas import obra_con_almacen
from tests.bucket_en_el_navegador import (
    LA_FOTO_PERDIDA,
    Controles,
    adelantar,
    admitir_el_bucket,
    con_el_bucket_en_memoria,
    con_el_reloj_en_la_mano,
    fotos,
)
from tests.navegador import CELULAR, ancho_de_la_pagina, en_un_renglon

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Distinto de las 5 de siempre: la pantalla toma el tope de la salida, no uno propio.
TOPE = 2


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def bucket_a_la_vista(settings):
    admitir_el_bucket(settings)


def test_tres_fotos_con_lugar_para_dos_suben_dos_y_la_pantalla_dice_que_no_caben(
    navegador, g, archivos_en_memoria, bucket_a_la_vista, monkeypatch
):
    monkeypatch.setattr(salidas, "FOTOS", TOPE)
    cemento = g.entra("MAT-CEM", "10")
    pagina = navegador(g.almacenista)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    pagina.goto(f"{url}?insumo={cemento.pk}&p={g.muros(1).pk}")
    selector = pagina.locator("[data-selector-de-fotos]")

    selector.locator("[data-fotos]").set_input_files(files=fotos(3, "salida"))

    expect(selector.locator("[data-estado-fotos]")).to_have_text(
        "Una salida lleva a lo más 2 fotos. 2 de 2 fotos listas."
    )
    expect(selector.locator("[data-vistas] input[name=foto]")).to_have_count(2)
    assert len(archivos_en_memoria.objetos) == 2

    # Control: las dos que cupieron viajan con la salida.
    pagina.locator("[data-captura] input[name=cantidad]").fill("3")
    pagina.locator("[data-captura] input[name=otro]").fill("Don Chuy")
    pagina.get_by_role("button", name="Registrar salida").click()
    pagina.wait_for_url(lambda direccion: "/salidas/nueva/" not in direccion)
    (salida,) = salidas.de_la_obra(g.obra)
    assert [foto.clave for foto in salida.fotos.all()] == list(archivos_en_memoria.objetos)


def test_de_tres_la_perdida_no_deja_intentar_la_que_falta_y_dice_cuantas_quedaron(
    navegador, g, archivos_en_memoria, bucket_a_la_vista, subidas
):
    cemento = g.entra("MAT-CEM", "10")
    pagina = navegador(g.almacenista)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    pagina.goto(f"{url}?insumo={cemento.pk}&p={g.muros(1).pk}")
    selector = pagina.locator("[data-selector-de-fotos]")
    controles = Controles(
        selector=selector.locator("[data-fotos]"),
        boton=pagina.get_by_role("button", name="Registrar salida"),
        estado=selector.locator("[data-estado-fotos]"),
    )
    con_el_reloj_en_la_mano(pagina)
    controles.elegir(fotos(3, "salida"))
    subidas.esperar(pagina)
    subidas.soltar_una()
    subidas.esperar(pagina)  # la segunda
    controles.se_espera()

    adelantar(pagina, 60)

    controles.dice(f"{LA_FOTO_PERDIDA} 1 de 5 fotos listas.")
    controles.ya_se_puede()
    expect(selector.locator("[data-vistas] input[name=foto]")).to_have_count(1)
    assert len(subidas.rutas) == 1  # la perdida; la tercera no se intentó


@pytest.fixture
def captura(navegador, g, archivos_en_memoria, bucket_a_la_vista):
    """La salida de 10 bultos de cemento a un muro, abierta, con la cantidad y quién recibe."""
    cemento = g.entra("MAT-CEM", "10")
    pagina = navegador(g.almacenista)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    pagina.goto(f"{url}?insumo={cemento.pk}&p={g.muros(1).pk}")
    pagina.locator("[data-captura] input[name=cantidad]").fill("3")
    pagina.locator("[data-captura] input[name=otro]").fill("Don Chuy")
    return pagina


def _agregar(pagina, cuantas: int) -> None:
    pagina.locator("[data-fotos]").set_input_files(files=fotos(cuantas, "salida"))
    expect(pagina.locator("[data-estado-fotos]")).to_have_text(f"{cuantas} de 5 fotos listas.")


def _registrar(pagina) -> None:
    pagina.get_by_role("button", name="Registrar salida").click()
    pagina.wait_for_url(lambda direccion: "/salidas/nueva/" not in direccion)


def test_la_foto_que_regresa_con_un_error_tambien_se_quita(captura, g, archivos_en_memoria):
    pagina = captura
    _agregar(pagina, 2)
    pagina.locator("[data-captura] input[name=cantidad]").fill("11")  # hay 10
    with pagina.expect_navigation():
        pagina.get_by_role("button", name="Registrar salida").click()
    assert not salidas.de_la_obra(g.obra).exists()
    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(2)

    pagina.get_by_role("button", name="Quitar foto 1", exact=True).click()

    expect(pagina.locator("[data-estado-fotos]")).to_have_text("1 de 5 fotos listas.")
    pagina.locator("[data-captura] input[name=cantidad]").fill("3")
    _registrar(pagina)
    (salida,) = salidas.de_la_obra(g.obra)
    _, segunda = archivos_en_memoria.objetos
    assert [foto.clave for foto in salida.fotos.all()] == [segunda]


def test_en_el_celular_las_fotos_van_en_rejilla_y_no_una_por_renglon(captura):
    pagina = captura
    pagina.set_viewport_size({"width": CELULAR, "height": 844})
    _agregar(pagina, 3)
    miniaturas = pagina.locator("[data-vistas] img")

    expect(miniaturas).to_have_count(3)
    assert en_un_renglon(miniaturas)
    # Del ancho de su columna (5.5rem o poco más), cada una con su «Quitar», y sin ensanchar nada.
    anchos = {round(foto.bounding_box()["width"]) for foto in miniaturas.all()}
    assert len(anchos) == 1 and 88 <= anchos.pop() < 120
    expect(pagina.locator("[data-vistas] [data-quitar-foto]")).to_have_count(3)
    assert ancho_de_la_pagina(pagina) <= CELULAR


NO_SE_CONSERVARON = "Las fotos que agregaste no se conservaron: agrégalas otra vez."


def _ir_y_volver_con_atras(pagina, g) -> None:
    """Playwright corre sin la caché de «Atrás»: la página se carga otra vez, como en un teléfono
    que ya la descartó."""
    pagina.goto(reverse("almacen:salidas", args=[g.obra.pk]))
    pagina.go_back()
    expect(pagina.get_by_role("button", name="Registrar salida")).to_be_visible()


def test_al_volver_con_atras_dice_que_las_fotos_no_se_conservaron(captura, g):
    pagina = captura
    estado = pagina.locator("[data-estado-fotos]")
    _agregar(pagina, 1)

    _ir_y_volver_con_atras(pagina, g)

    # Control: lo escrito sí regresó.
    expect(pagina.locator("[data-captura] input[name=cantidad]")).to_have_value("3")
    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(0)
    expect(estado).to_have_text(NO_SE_CONSERVARON)
    # Al agregarla otra vez, la cuenta de siempre; y al abrirla de nuevo, nada que avisar.
    _agregar(pagina, 1)
    pagina.reload()
    expect(estado).to_contain_text("Tómalas con la cámara")
    _ir_y_volver_con_atras(pagina, g)
    expect(estado).to_contain_text("Tómalas con la cámara")


def test_al_volver_con_atras_de_una_salida_registrada_no_pide_repetirla(captura, g):
    pagina = captura
    estado = pagina.locator("[data-estado-fotos]")
    _agregar(pagina, 2)
    _registrar(pagina)
    assert salidas.de_la_obra(g.obra).count() == 1

    pagina.go_back()

    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(0)
    expect(estado).to_have_text(
        "Ya enviaste esta captura con sus fotos: revisa si quedó antes de repetirla."
    )


def test_al_volver_con_atras_sin_haber_agregado_fotos_no_dice_nada(captura, g):
    _ir_y_volver_con_atras(captura, g)

    expect(captura.locator("[data-estado-fotos]")).to_contain_text("Tómalas con la cámara")
