"""El selector de fotos de la salida nueva en Chromium (fixture `navegador`, spec #1): cada foto
sube directo al bucket (static/js/subir-foto.js y fotos-de-avance.js), no suben más de las que
caben en una salida (`data-tope-de-fotos`, de `salidas.FOTOS`) y, si se eligen de más, la pantalla
lo dice y lo sigue diciendo cuando terminan de subir las que sí caben (historia 4). Sin
JavaScript, lo que se ve: `test_pantallas_de_salidas_con_fotos.py`.

El bucket es el doble en memoria (`archivos_en_memoria`): el navegador lo alcanza por
`pagina.route`, y la CSP de la prueba admite su origen, como admite el de R2 en producción."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import salidas
from almacen.tests.test_salidas import obra_con_almacen
from archivos.memoria import ORIGEN

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Distinto de las 5 de siempre: la pantalla toma el tope de la salida, no uno propio.
TOPE = 2
# Lo que el doble del bucket devuelve al pedirle una foto para verla: un GIF de 1 × 1.
GIF = bytes.fromhex(
    "47494638396101000100800000ffffff00000021f90401000000002c00000000010001000002024401003b"
)
_CORS = {"Access-Control-Allow-Origin": "*"}


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def bucket_a_la_vista(settings):
    """La CSP admite el origen del doble del bucket, para subir (`connect-src`) y ver
    (`img-src`)."""
    csp = dict(settings.SECURE_CSP)
    for directiva in ("connect-src", "img-src"):
        csp[directiva] = [*csp[directiva], ORIGEN]
    settings.SECURE_CSP = csp


def _con_el_bucket_en_memoria(pagina, archivos_en_memoria) -> None:
    """El PUT del navegador va al doble con su firma, como iría a R2; ver una foto da un GIF."""

    def bucket(ruta):
        peticion = ruta.request
        if peticion.method == "PUT":
            cabeceras = {"Content-Type": peticion.headers.get("content-type", "")}
            archivos_en_memoria.subir(peticion.url, peticion.post_data_buffer or b"", cabeceras)
            ruta.fulfill(status=200, headers=_CORS)
        else:
            ruta.fulfill(status=200, headers=_CORS, content_type="image/gif", body=GIF)

    pagina.route(f"{ORIGEN}/**", bucket)


def _fotos(cuantas: int) -> list[dict]:
    """Lo que el almacenista elige de la galería: `cuantas` fotos distintas."""
    return [
        {"name": f"salida-{i}.jpg", "mimeType": "image/jpeg", "buffer": f"foto {i}".encode()}
        for i in range(cuantas)
    ]


def test_tres_fotos_con_lugar_para_dos_suben_dos_y_la_pantalla_dice_que_no_caben(
    navegador, g, archivos_en_memoria, bucket_a_la_vista, monkeypatch
):
    monkeypatch.setattr(salidas, "FOTOS", TOPE)
    cemento = g.entra("MAT-CEM", "10")
    pagina = navegador(g.almacenista)
    _con_el_bucket_en_memoria(pagina, archivos_en_memoria)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    pagina.goto(f"{url}?insumo={cemento.pk}&p={g.muros(1).pk}")
    selector = pagina.locator("[data-selector-de-fotos]")

    selector.locator("[data-fotos]").set_input_files(files=_fotos(3))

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
