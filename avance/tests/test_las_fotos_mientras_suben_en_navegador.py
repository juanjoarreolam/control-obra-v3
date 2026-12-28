"""Mientras sube una foto del avance no se elige otra ni se registra, en Chromium
(static/js/fotos-de-avance.js y subir-foto.js): el selector y el botón vuelven al terminar, al
fallar y al minuto sin avanzar, y una respuesta que llega después de darse por perdida no hace
nada. De varias, si una se da por perdida, las que faltaban ya no se intentan. La remisión, en
`compras`; un adjunto, en `cobro`.

Y antes de registrar, cada miniatura lleva su «Quitar»: la que se quita no viaja y deja su lugar
libre. El aviso de que faltan las fotos (rejilla-de-avance.js) se va al quedar lista la primera, sin
llevarse lo demás que el envío pidió. Las que regresan de un envío con errores, en `almacen`
(`test_fotos_de_la_salida_en_navegador.py`).

El minuto se prueba con el reloj de la página en la mano de la prueba, sin esperar de verdad
(`tests.bucket_en_el_navegador`). Datos: la hoja de treinta (`treinta`)."""

import pytest
from playwright.sync_api import expect

from avance.models import CapturaDeAvance
from avance.tests.rejilla_en_navegador import abrir, escribir, mandar, paso, registrar, treinta
from avance.tests.utiles import ya_en
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.bucket_en_el_navegador import (
    LA_FOTO_PERDIDA,
    LA_FOTO_SIN_CONEXION,
    Controles,
    adelantar,
    admitir_el_bucket,
    avanzar,
    con_el_bucket_en_memoria,
    con_el_reloj_en_la_mano,
    detener_el_permiso,
    esperar,
    fotos,
)
from tests.navegador import se_alcanza_con_el_dedo

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def h():
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    return treinta(obra, control)


@pytest.fixture
def pagina(navegador, settings, h, archivos_en_memoria, subidas):
    """La hoja con 18 M2 escritos en A y las subidas retenidas."""
    admitir_el_bucket(settings)
    pagina = abrir(navegador, h.residente, h)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    escribir(pagina, h.a, "18")
    pagina.select_option("#maistro", str(h.maistro.pk))
    return pagina


def _controles(pagina) -> Controles:
    return Controles(
        selector=pagina.locator("[data-fotos]"),
        boton=registrar(pagina),
        estado=pagina.locator("[data-estado-fotos]"),
    )


@pytest.fixture
def controles(pagina):
    return _controles(pagina)


def _listas(pagina):
    return pagina.locator("[data-vistas] input[name=foto]")


def test_dos_fotos_una_tras_otra_llegan_las_dos(pagina, controles, h, subidas, archivos_en_memoria):
    controles.ya_se_puede()  # control: antes de elegir la foto

    controles.elegir(fotos(1, "primera"))
    subidas.esperar(pagina)
    controles.se_espera()
    subidas.soltar_una()
    controles.dice("1 de 5 fotos listas.")
    controles.ya_se_puede()

    controles.elegir(fotos(1, "segunda"))
    subidas.esperar(pagina)
    controles.se_espera()
    subidas.soltar_una()
    controles.dice("2 de 5 fotos listas.")
    controles.ya_se_puede()

    mandar(pagina)
    captura = CapturaDeAvance.objects.filter(partida=h.a).latest("id")
    assert [foto.clave for foto in captura.fotos.order_by("pk")] == list(
        archivos_en_memoria.objetos
    )
    assert list(archivos_en_memoria.objetos.values()) == [b"primera 0", b"segunda 0"]


def test_con_varias_elegidas_se_espera_hasta_la_ultima(pagina, controles, subidas):
    controles.elegir(fotos(2))
    subidas.esperar(pagina)
    subidas.soltar_una()
    subidas.esperar(pagina)  # la segunda

    expect(_listas(pagina)).to_have_count(1)
    controles.se_espera()

    subidas.soltar_una()
    controles.dice("2 de 5 fotos listas.")
    controles.ya_se_puede()


def test_con_cinco_subidas_no_se_acepta_otra(pagina, controles, subidas, archivos_en_memoria):
    subidas.soltar()
    controles.elegir(fotos(5))
    controles.dice("5 de 5 fotos listas.")

    controles.elegir(fotos(1, "sexta"))

    controles.dice("Una captura lleva a lo más 5 fotos.")
    expect(_listas(pagina)).to_have_count(5)
    assert len(archivos_en_memoria.objetos) == 5
    controles.ya_se_puede()


def test_si_falla_la_peticion_del_permiso_lo_dice_en_espanol_y_se_puede_volver_a_elegir(
    pagina, controles, subidas
):
    permisos = detener_el_permiso(pagina)
    controles.elegir(fotos(1))
    esperar(pagina, permisos)
    controles.se_espera()

    permisos.pop().abort()

    controles.dice(LA_FOTO_SIN_CONEXION)
    controles.ya_se_puede()
    expect(_listas(pagina)).to_have_count(0)

    # Control: con la señal de vuelta, la misma foto sube.
    controles.elegir(fotos(1))
    esperar(pagina, permisos)
    permisos.pop().continue_()
    subidas.esperar(pagina)
    subidas.soltar_una()
    controles.dice("1 de 5 fotos listas.")


def test_si_el_permiso_contesta_otra_cosa_que_json_el_mensaje_sale_en_espanol(pagina, controles):
    permisos = detener_el_permiso(pagina)
    controles.elegir(fotos(1))
    esperar(pagina, permisos)

    permisos.pop().fulfill(status=502, content_type="text/html", body="<h1>Bad Gateway</h1>")

    controles.dice("No se pudo preparar la subida. Vuelve a intentarlo.")
    controles.ya_se_puede()


def test_si_la_sesion_termino_dice_que_hay_que_entrar(pagina, controles):
    pagina.context.clear_cookies(name="sessionid")

    controles.elegir(fotos(1))

    controles.dice("Tu sesión terminó. Entra otra vez para subir la foto.")
    controles.ya_se_puede()


def test_si_falla_la_subida_al_bucket_los_dos_vuelven(pagina, controles, subidas):
    controles.elegir(fotos(1))
    subidas.esperar(pagina)
    subidas.rutas.pop()[1].abort()

    controles.dice("No hay conexión con el almacenamiento. Vuelve a intentarlo.")
    controles.ya_se_puede()

    controles.elegir(fotos(1))
    subidas.esperar(pagina)
    subidas.rutas.pop()[1].fulfill(status=403, headers={"Access-Control-Allow-Origin": "*"})

    controles.dice("El almacenamiento rechazó el archivo. Vuelve a intentarlo.")
    controles.ya_se_puede()
    expect(_listas(pagina)).to_have_count(0)


def test_al_minuto_sin_avanzar_se_da_por_perdida_y_lo_escrito_sigue_ahi(
    pagina, controles, h, subidas
):
    con_el_reloj_en_la_mano(pagina)
    controles.elegir(fotos(1))
    subidas.esperar(pagina)

    adelantar(pagina, 45)
    controles.se_espera()  # control: todavía no pasa el minuto
    adelantar(pagina, 15)

    controles.dice(LA_FOTO_PERDIDA)
    controles.ya_se_puede()
    expect(_listas(pagina)).to_have_count(0)

    # Lo escrito sigue ahí: con otra foto, se registra.
    subidas.soltar()
    controles.elegir(fotos(1))
    controles.dice("1 de 5 fotos listas.")
    mandar(pagina)
    assert paso(h.a) == 45  # 18 de 40 M2


def test_la_que_avanza_cada_20_segundos_y_tarda_3_minutos_termina_bien(pagina, controles, subidas):
    con_el_reloj_en_la_mano(pagina)
    controles.elegir(fotos(1))
    subidas.esperar(pagina)

    for _ in range(9):
        adelantar(pagina, 20)
        avanzar(pagina)
    controles.se_espera()
    subidas.soltar_una()

    controles.dice("1 de 5 fotos listas.")
    controles.ya_se_puede()
    # Y ya terminada, el minuto no la da por perdida.
    adelantar(pagina, 61)
    controles.dice("1 de 5 fotos listas.")


def test_el_permiso_que_llega_tarde_no_mete_la_foto_ni_toca_el_boton(
    pagina, controles, subidas, archivos_en_memoria
):
    con_el_reloj_en_la_mano(pagina)
    permisos = detener_el_permiso(pagina)
    controles.elegir(fotos(1, "perdida"))
    esperar(pagina, permisos)
    adelantar(pagina, 60)
    controles.dice(LA_FOTO_PERDIDA)
    controles.elegir(fotos(1, "nueva"))
    esperar(pagina, permisos, 2)

    with pagina.expect_response(lambda respuesta: respuesta.request.method == "POST"):
        permisos.pop(0).continue_()
    pagina.wait_for_timeout(200)

    assert not subidas.rutas  # la perdida ya no sube
    controles.se_espera()  # la nueva sigue subiendo
    permisos.pop().continue_()
    subidas.esperar(pagina)
    subidas.soltar_una()
    controles.dice("1 de 5 fotos listas.")
    assert list(archivos_en_memoria.objetos.values()) == [b"nueva 0"]


def test_la_subida_que_termina_tarde_no_mete_la_foto_ni_toca_el_boton(pagina, controles, subidas):
    con_el_reloj_en_la_mano(pagina)
    controles.elegir(fotos(1, "perdida"))
    subidas.esperar(pagina)
    adelantar(pagina, 60)
    controles.dice(LA_FOTO_PERDIDA)
    controles.elegir(fotos(1, "nueva"))
    subidas.esperar(pagina, 2)

    subidas.soltar_una()  # la perdida
    pagina.wait_for_timeout(200)

    controles.se_espera()
    expect(_listas(pagina)).to_have_count(0)
    subidas.soltar_una()
    controles.dice("1 de 5 fotos listas.")


def test_tres_fotos_sin_senal_vuelven_al_minuto_y_no_al_minuto_tres(pagina, controles, h, subidas):
    con_el_reloj_en_la_mano(pagina)
    permisos = detener_el_permiso(pagina)
    controles.elegir(fotos(3))
    esperar(pagina, permisos)
    adelantar(pagina, 45)
    controles.se_espera()  # control: todavía no pasa el minuto

    adelantar(pagina, 15)

    controles.dice(f"{LA_FOTO_PERDIDA} 0 de 5 fotos listas.")
    controles.ya_se_puede()
    assert len(permisos) == 1  # ni la segunda ni la tercera se pidieron

    # Lo escrito sigue ahí: con otra foto, se registra.
    subidas.soltar()
    controles.elegir(fotos(1, "nueva"))
    esperar(pagina, permisos, 2)
    permisos.pop().continue_()
    controles.dice("1 de 5 fotos listas.")
    mandar(pagina)
    assert paso(h.a) == 45  # 18 de 40 M2


def test_de_tres_la_perdida_deja_la_que_ya_subio_y_no_pide_la_que_falta(
    pagina, controles, subidas, archivos_en_memoria
):
    con_el_reloj_en_la_mano(pagina)
    permisos = detener_el_permiso(pagina)
    controles.elegir(fotos(3))
    esperar(pagina, permisos)
    permisos[0].continue_()
    subidas.esperar(pagina)
    subidas.soltar_una()
    esperar(pagina, permisos, 2)
    permisos[1].continue_()
    subidas.esperar(pagina)  # la segunda

    adelantar(pagina, 60)

    controles.dice(f"{LA_FOTO_PERDIDA} 1 de 5 fotos listas.")
    controles.ya_se_puede()
    expect(_listas(pagina)).to_have_count(1)
    assert list(archivos_en_memoria.objetos.values()) == [b"foto 0"]
    assert len(permisos) == 2  # la tercera no se pidió


def test_si_elige_tres_y_se_pierde_la_unica_que_cabia_dice_cuantas_quedaron(
    pagina, controles, subidas
):
    controles.elegir(fotos(4))
    for _ in range(4):
        subidas.esperar(pagina)
        subidas.soltar_una()
    controles.dice("4 de 5 fotos listas.")
    con_el_reloj_en_la_mano(pagina)

    controles.elegir(fotos(3, "de más"))
    subidas.esperar(pagina)
    adelantar(pagina, 60)

    controles.dice(f"Una captura lleva a lo más 5 fotos. {LA_FOTO_PERDIDA} 4 de 5 fotos listas.")
    controles.ya_se_puede()
    expect(_listas(pagina)).to_have_count(4)

    # Control: si elige una sola y se pierde, sin la cuenta.
    controles.elegir(fotos(1, "sola"))
    subidas.esperar(pagina, 2)
    adelantar(pagina, 60)
    controles.dice(LA_FOTO_PERDIDA)
    controles.ya_se_puede()


def test_de_tres_la_que_el_bucket_rechaza_no_detiene_la_que_falta(
    pagina, controles, subidas, archivos_en_memoria
):
    controles.elegir(fotos(3))
    subidas.esperar(pagina)
    subidas.soltar_una()
    subidas.esperar(pagina)
    subidas.rutas.pop()[1].fulfill(status=403, headers={"Access-Control-Allow-Origin": "*"})
    subidas.esperar(pagina)  # la tercera
    controles.se_espera()
    subidas.soltar_una()

    controles.dice(
        "El almacenamiento rechazó el archivo. Vuelve a intentarlo. 2 de 5 fotos listas."
    )
    controles.ya_se_puede()
    assert list(archivos_en_memoria.objetos.values()) == [b"foto 0", b"foto 2"]


def test_el_boton_deshabilitado_por_otro_motivo_sigue_asi_al_terminar(pagina, controles, subidas):
    controles.boton.evaluate("boton => { boton.disabled = true; }")
    controles.elegir(fotos(1))
    subidas.esperar(pagina)
    subidas.soltar_una()

    controles.dice("1 de 5 fotos listas.")
    expect(controles.selector).to_be_enabled()
    expect(controles.boton).to_be_disabled()


# ───── Quitar una antes de registrar ─────


@pytest.fixture
def en_blanco(navegador, settings, h, archivos_en_memoria):
    """La hoja sin nada escrito, con el dedo por puntero, C en 75 % y las fotos a la vista, con sus
    controles."""
    ya_en(h, h.c, 75, ("30", "40", "M2"))
    admitir_el_bucket(settings)
    pagina = abrir(navegador, h.residente, h, dedo=True)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria)
    pagina.locator("[data-plegable=fotos] summary").click()
    return pagina, _controles(pagina)


def _quitar(pagina, foto: int):
    return pagina.get_by_role("button", name=f"Quitar foto {foto}", exact=True)


def _error(pagina):
    return pagina.locator("[data-error-envio]")


def test_la_foto_que_se_quita_no_viaja_y_las_demas_si(en_blanco, h, archivos_en_memoria):
    pagina, controles = en_blanco
    escribir(pagina, h.a, "18")
    pagina.select_option("#maistro", str(h.maistro.pk))
    controles.elegir(fotos(3))
    controles.dice("3 de 5 fotos listas.")
    assert se_alcanza_con_el_dedo(_quitar(pagina, 1))

    _quitar(pagina, 2).click()

    controles.dice("2 de 5 fotos listas.")
    vistas = pagina.locator("[data-vistas] img")
    assert [vista.get_attribute("alt") for vista in vistas.all()] == ["Foto 1", "Foto 2"]
    expect(_quitar(pagina, 2)).to_be_focused()  # el de la que tomó su lugar

    mandar(pagina)
    captura = CapturaDeAvance.objects.filter(partida=h.a).latest("id")
    primera, _, tercera = archivos_en_memoria.objetos
    assert [foto.clave for foto in captura.fotos.order_by("pk")] == [primera, tercera]


def test_la_que_se_quita_deja_su_lugar_a_otra(en_blanco):
    pagina, controles = en_blanco
    controles.elegir(fotos(5))
    controles.dice("5 de 5 fotos listas.")

    _quitar(pagina, 5).click()
    expect(_quitar(pagina, 4)).to_be_focused()  # era la última: el de la anterior
    controles.elegir(fotos(1, "nueva"))

    controles.dice("5 de 5 fotos listas.")


def test_al_quitar_la_unica_el_foco_vuelve_a_la_entrada(en_blanco):
    pagina, controles = en_blanco
    controles.elegir(fotos(1))
    controles.dice("1 de 5 fotos listas.")

    _quitar(pagina, 1).click()

    controles.dice("0 de 5 fotos listas.")
    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(0)
    expect(controles.selector).to_be_focused()


def test_el_aviso_de_que_faltan_las_fotos_se_va_con_la_primera(en_blanco, h):
    pagina, controles = en_blanco
    escribir(pagina, h.a, "18")
    pagina.select_option("#maistro", str(h.maistro.pk))
    registrar(pagina).click()
    expect(_error(pagina)).to_have_text("Lo que sube pide de 1 a 5 fotos.")

    controles.elegir(fotos(1))
    controles.dice("1 de 5 fotos listas.")

    expect(_error(pagina)).to_be_hidden()


def test_con_la_primera_foto_lo_demas_que_falta_se_sigue_diciendo(en_blanco, h):
    pagina, controles = en_blanco
    escribir(pagina, h.a, "18")
    escribir(pagina, h.c, "20")  # baja de 75 % a 50 %
    pagina.select_option("#maistro", str(h.maistro.pk))
    registrar(pagina).click()
    expect(_error(pagina)).to_have_text(
        "Lo que baja pide motivo y lo que sube pide de 1 a 5 fotos."
    )

    controles.elegir(fotos(1))
    controles.dice("1 de 5 fotos listas.")

    expect(_error(pagina)).to_be_visible()
    expect(_error(pagina)).to_have_text("Lo que baja pide motivo.")


def test_la_primera_foto_no_se_lleva_un_aviso_de_otra_cosa(en_blanco, h):
    pagina, controles = en_blanco
    escribir(pagina, h.a, "18")
    registrar(pagina).click()
    expect(_error(pagina)).to_have_text("Elige el maistro mayor que hizo el trabajo.")

    controles.elegir(fotos(1))
    controles.dice("1 de 5 fotos listas.")

    expect(_error(pagina)).to_be_visible()
