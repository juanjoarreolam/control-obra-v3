"""El selector de fotos de la salida nueva en Chromium (fixture `navegador`, spec #1): cada foto
sube directo al bucket (static/js/subir-foto.js y fotos-de-avance.js), no suben más de las que
caben en una salida (`data-tope-de-fotos`, de `salidas.FOTOS`) y, si se eligen de más, la pantalla
lo dice y lo sigue diciendo cuando terminan de subir las que sí caben (historia 4). Sin
JavaScript, lo que se ve: `test_pantallas_de_salidas_con_fotos.py`.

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
