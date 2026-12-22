"""Mientras sube una foto del avance no se elige otra ni se registra, en Chromium
(static/js/fotos-de-avance.js y subir-foto.js): el selector y el botón vuelven al terminar, al
fallar y al minuto sin avanzar, y una respuesta que llega después de darse por perdida no hace
nada. La remisión, en `compras`; un adjunto, en `cobro`.

El minuto se prueba con el reloj de la página en la mano de la prueba, sin esperar de verdad
(`tests.bucket_en_el_navegador`). Datos: la hoja de treinta (`treinta`)."""

import pytest
from playwright.sync_api import expect

from avance.models import CapturaDeAvance
from avance.tests.rejilla_en_navegador import abrir, escribir, mandar, paso, registrar, treinta
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.bucket_en_el_navegador import (
    Retenidas,
    adelantar,
    admitir_el_bucket,
    avanzar,
    con_el_bucket_en_memoria,
    con_el_reloj_en_la_mano,
    detener_el_permiso,
    esperar,
    fotos,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

SIN_CONEXION = "La foto no subió. Revisa tu conexión y vuelve a elegirla."
PERDIDA = "La foto no subió: pasó un minuto sin avanzar. Vuelve a elegirla."


@pytest.fixture
def h():
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    return treinta(obra, control)


@pytest.fixture
def subidas():
    return Retenidas()


@pytest.fixture
def pagina(navegador, settings, h, archivos_en_memoria, subidas):
    """La hoja con 18 M2 escritos en A y las subidas retenidas."""
    admitir_el_bucket(settings)
    pagina = abrir(navegador, h.residente, h)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    escribir(pagina, h.a, "18")
    pagina.select_option("#maistro", str(h.maistro.pk))
    yield pagina
    subidas.soltar()


def _selector(pagina):
    return pagina.locator("[data-fotos]")


def _elegir(pagina, cuantas: int = 1, nombre: str = "foto") -> None:
    _selector(pagina).set_input_files(files=fotos(cuantas, nombre))


def _estado(pagina):
    return pagina.locator("[data-estado-fotos]")


def _listas(pagina):
    return pagina.locator("[data-vistas] input[name=foto]")


def _se_espera(pagina) -> None:
    expect(_selector(pagina)).to_be_disabled()
    expect(registrar(pagina)).to_be_disabled()


def _ya_se_puede(pagina) -> None:
    expect(_selector(pagina)).to_be_enabled()
    expect(registrar(pagina)).to_be_enabled()


def test_dos_fotos_una_tras_otra_llegan_las_dos(pagina, h, subidas, archivos_en_memoria):
    _ya_se_puede(pagina)  # control: antes de elegir la foto

    _elegir(pagina, nombre="primera")
    subidas.esperar(pagina)
    _se_espera(pagina)
    subidas.soltar_una()
    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")
    _ya_se_puede(pagina)

    _elegir(pagina, nombre="segunda")
    subidas.esperar(pagina)
    _se_espera(pagina)
    subidas.soltar_una()
    expect(_estado(pagina)).to_have_text("2 de 5 fotos listas.")
    _ya_se_puede(pagina)

    mandar(pagina)
    captura = CapturaDeAvance.objects.filter(partida=h.a).latest("id")
    assert [foto.clave for foto in captura.fotos.order_by("pk")] == list(
        archivos_en_memoria.objetos
    )
    assert list(archivos_en_memoria.objetos.values()) == [b"primera 0", b"segunda 0"]


def test_con_varias_elegidas_se_espera_hasta_la_ultima(pagina, subidas):
    _elegir(pagina, 2)
    subidas.esperar(pagina)
    subidas.soltar_una()
    subidas.esperar(pagina)  # la segunda

    expect(_listas(pagina)).to_have_count(1)
    _se_espera(pagina)

    subidas.soltar_una()
    expect(_estado(pagina)).to_have_text("2 de 5 fotos listas.")
    _ya_se_puede(pagina)


def test_con_cinco_subidas_no_se_acepta_otra(pagina, subidas, archivos_en_memoria):
    subidas.soltar()
    _elegir(pagina, 5)
    expect(_estado(pagina)).to_have_text("5 de 5 fotos listas.")

    _elegir(pagina, nombre="sexta")

    expect(_estado(pagina)).to_have_text("Una captura lleva a lo más 5 fotos.")
    expect(_listas(pagina)).to_have_count(5)
    assert len(archivos_en_memoria.objetos) == 5
    _ya_se_puede(pagina)


def test_si_falla_la_peticion_del_permiso_lo_dice_en_espanol_y_se_puede_volver_a_elegir(
    pagina, subidas
):
    permisos = detener_el_permiso(pagina)
    _elegir(pagina)
    esperar(pagina, permisos)
    _se_espera(pagina)

    permisos.pop().abort()

    expect(_estado(pagina)).to_have_text(SIN_CONEXION)
    _ya_se_puede(pagina)
    expect(_listas(pagina)).to_have_count(0)

    # Control: con la señal de vuelta, la misma foto sube.
    _elegir(pagina)
    esperar(pagina, permisos)
    permisos.pop().continue_()
    subidas.esperar(pagina)
    subidas.soltar_una()
    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")


def test_si_el_permiso_contesta_otra_cosa_que_json_el_mensaje_sale_en_espanol(pagina):
    permisos = detener_el_permiso(pagina)
    _elegir(pagina)
    esperar(pagina, permisos)

    permisos.pop().fulfill(status=502, content_type="text/html", body="<h1>Bad Gateway</h1>")

    expect(_estado(pagina)).to_have_text("No se pudo preparar la subida. Vuelve a intentarlo.")
    _ya_se_puede(pagina)


def test_si_falla_la_subida_al_bucket_los_dos_vuelven(pagina, subidas):
    _elegir(pagina)
    subidas.esperar(pagina)
    subidas.rutas.pop()[1].abort()

    expect(_estado(pagina)).to_have_text(
        "No hay conexión con el almacenamiento. Vuelve a intentarlo."
    )
    _ya_se_puede(pagina)

    _elegir(pagina)
    subidas.esperar(pagina)
    subidas.rutas.pop()[1].fulfill(status=403, headers={"Access-Control-Allow-Origin": "*"})

    expect(_estado(pagina)).to_have_text(
        "El almacenamiento rechazó el archivo. Vuelve a intentarlo."
    )
    _ya_se_puede(pagina)
    expect(_listas(pagina)).to_have_count(0)


def test_al_minuto_sin_avanzar_se_da_por_perdida_y_lo_escrito_sigue_ahi(pagina, h, subidas):
    con_el_reloj_en_la_mano(pagina)
    _elegir(pagina)
    subidas.esperar(pagina)

    adelantar(pagina, 45)
    _se_espera(pagina)  # control: todavía no pasa el minuto
    adelantar(pagina, 15)

    expect(_estado(pagina)).to_have_text(PERDIDA)
    _ya_se_puede(pagina)
    expect(_listas(pagina)).to_have_count(0)

    # Lo escrito sigue ahí: con otra foto, se registra.
    subidas.soltar()
    _elegir(pagina)
    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")
    mandar(pagina)
    assert paso(h.a) == 45  # 18 de 40 M2


def test_la_que_avanza_cada_20_segundos_y_tarda_3_minutos_termina_bien(pagina, subidas):
    con_el_reloj_en_la_mano(pagina)
    _elegir(pagina)
    subidas.esperar(pagina)

    for _ in range(9):
        adelantar(pagina, 20)
        avanzar(pagina)
    _se_espera(pagina)
    subidas.soltar_una()

    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")
    _ya_se_puede(pagina)
    # Y ya terminada, el minuto no la da por perdida.
    adelantar(pagina, 61)
    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")


def test_el_permiso_que_llega_tarde_no_mete_la_foto_ni_toca_el_boton(
    pagina, subidas, archivos_en_memoria
):
    con_el_reloj_en_la_mano(pagina)
    permisos = detener_el_permiso(pagina)
    _elegir(pagina, nombre="perdida")
    esperar(pagina, permisos)
    adelantar(pagina, 60)
    expect(_estado(pagina)).to_have_text(PERDIDA)
    _elegir(pagina, nombre="nueva")
    esperar(pagina, permisos, 2)

    with pagina.expect_response(lambda respuesta: respuesta.request.method == "POST"):
        permisos.pop(0).continue_()
    pagina.wait_for_timeout(200)

    assert not subidas.rutas  # la perdida ya no sube
    _se_espera(pagina)  # la nueva sigue subiendo
    permisos.pop().continue_()
    subidas.esperar(pagina)
    subidas.soltar_una()
    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")
    assert list(archivos_en_memoria.objetos.values()) == [b"nueva 0"]


def test_la_subida_que_termina_tarde_no_mete_la_foto_ni_toca_el_boton(pagina, subidas):
    con_el_reloj_en_la_mano(pagina)
    _elegir(pagina, nombre="perdida")
    subidas.esperar(pagina)
    adelantar(pagina, 60)
    expect(_estado(pagina)).to_have_text(PERDIDA)
    _elegir(pagina, nombre="nueva")
    subidas.esperar(pagina, 2)

    subidas.soltar_una()  # la perdida
    pagina.wait_for_timeout(200)

    _se_espera(pagina)
    expect(_listas(pagina)).to_have_count(0)
    subidas.soltar_una()
    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")


def test_de_varias_la_perdida_no_detiene_las_que_faltan(pagina, subidas, archivos_en_memoria):
    con_el_reloj_en_la_mano(pagina)
    _elegir(pagina, 3)
    subidas.esperar(pagina)

    adelantar(pagina, 60)

    subidas.esperar(pagina, 2)  # la perdida y la segunda
    _se_espera(pagina)
    subidas.rutas.pop(0)
    subidas.soltar_una()
    subidas.esperar(pagina)  # la tercera
    _se_espera(pagina)
    subidas.soltar_una()
    expect(_estado(pagina)).to_have_text(PERDIDA)
    _ya_se_puede(pagina)
    expect(_listas(pagina)).to_have_count(2)
    assert list(archivos_en_memoria.objetos.values()) == [b"foto 1", b"foto 2"]


def test_el_boton_deshabilitado_por_otro_motivo_sigue_asi_al_terminar(pagina, subidas):
    registrar(pagina).evaluate("boton => { boton.disabled = true; }")
    _elegir(pagina)
    subidas.esperar(pagina)
    subidas.soltar_una()

    expect(_estado(pagina)).to_have_text("1 de 5 fotos listas.")
    expect(_selector(pagina)).to_be_enabled()
    expect(registrar(pagina)).to_be_disabled()
