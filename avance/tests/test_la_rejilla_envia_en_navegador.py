"""Lo que manda la rejilla de captura (#26, spec #20) en Chromium: el panel «Registrar avance (N)»
cuenta en vivo lo que cambia y cuántas bajan; el motivo y las fotos van plegados y se abren solos
cuando faltan; el maistro se pide si cambia algo propio; viajan solo los renglones que cambian,
cada uno con el % que tenía al abrir la hoja; sin «Capturar avance», en un lote retirado o con el
saldo inicial abierto, el JavaScript no le agrega controles; y todo corre con la política de
seguridad de la app (static/js/rejilla-de-avance.js y fotos-de-avance.js).

Datos: la hoja de treinta (`avance.tests.rejilla_en_navegador.treinta`) con A, B, C y D del caso
del panel: `a` sube de 25 % a 45 % (18 de 40 M2); `b`, el agrupador, de 0 % a 40 %; `c` baja de
75 % a 50 % (20 de 40 M2); `d` se queda en 75 % (30.2 de 40 M2)."""

from decimal import Decimal as D
from urllib.parse import parse_qsl

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from avance import saldo_inicial
from avance.models import CapturaDeAvance
from avance.tests.rejilla import url
from avance.tests.rejilla_en_navegador import (
    abrir,
    aviso,
    con_foto_y_maistro,
    escribir,
    mandar,
    paso,
    registrar,
    renglon,
    resumen,
    treinta,
)
from avance.tests.utiles import (
    CIMBRA_1,
    alcance_falso,
    con_medidas,
    medir,
    ya_en,
)
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA_DE_LOSA,
    con_cimentacion_y_losas,
    concepto_de_la_losa,
    publicar_sintetico,
)
from tests.bucket_en_el_navegador import (
    Retenidas,
    admitir_el_bucket,
    con_el_bucket_en_memoria,
    fotos,
)
from tests.navegador import LAPTOP
from tests.navegador import abrir as abrir_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

MOTIVO = "Se demolió un tramo"


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def h(obra, control):
    return treinta(obra, control)


@pytest.fixture
def bucket(settings, archivos_en_memoria):
    admitir_el_bucket(settings)
    return archivos_en_memoria


@pytest.fixture
def cuatro(h):
    """A, B, C y D del caso del panel, en lo que llevaban."""
    ya_en(h, h.a, 25)
    ya_en(h, h.c, 75, ("30", "40", "M2"))
    ya_en(h, h.d, 75, ("30", "40", "M2"))
    return h


def _escribir_los_cuatro(pagina, h) -> None:
    escribir(pagina, h.a, "18")
    escribir(pagina, h.b, "40")
    escribir(pagina, h.c, "20")
    escribir(pagina, h.d, "30.2")


def _error(pagina) -> str:
    error = pagina.locator("[data-error-envio]")
    return error.text_content() if error.is_visible() else ""


def _plegable(pagina, cual: str):
    return pagina.locator(f"[data-plegable={cual}]")


def _abierto(pagina, cual: str) -> bool:
    return _plegable(pagina, cual).evaluate("e => e.open")


def _con_motivo(pagina) -> None:
    _plegable(pagina, "motivo").locator("summary").click()
    pagina.locator("#motivo").fill(MOTIVO)


# El panel cuenta en vivo


def test_el_panel_cuenta_las_que_cambian_y_las_que_bajan(navegador, cuatro):
    h = cuatro
    pagina = abrir(navegador, h.residente, h)

    _escribir_los_cuatro(pagina, h)

    assert registrar(pagina).text_content() == "Registrar avance (3)"
    assert resumen(pagina) == "3 cambian · 1 baja, pide motivo"


def test_borrar_la_que_baja_la_quita_del_resumen(navegador, cuatro):
    h = cuatro
    pagina = abrir(navegador, h.residente, h)
    _escribir_los_cuatro(pagina, h)

    escribir(pagina, h.c, "")

    assert registrar(pagina).text_content() == "Registrar avance (2)"
    assert resumen(pagina) == "2 cambian"


def test_con_cero_cambios_registrar_no_crea_nada_y_lo_dice(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    registrar(pagina).click()

    assert _error(pagina) == "No hay cambios que registrar: no se registró nada."
    assert not CapturaDeAvance.objects.exists()


def test_con_una_cifra_que_no_es_valida_no_se_registra_nada(navegador, h, bucket):
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, h.a, "18")
    escribir(pagina, h.b, "abc")
    con_foto_y_maistro(pagina, h, bucket)

    registrar(pagina).click()

    assert "El % no es válido" in aviso(pagina, h.b)
    assert "no es válida" in _error(pagina)
    assert not CapturaDeAvance.objects.exists()
    assert aviso(pagina, h.a) == ""  # control: la de A sí se lee


# El motivo y las fotos, plegados


def test_al_abrir_el_motivo_y_las_fotos_van_plegados(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    assert (_abierto(pagina, "motivo"), _abierto(pagina, "fotos")) == (False, False)


def test_si_baja_sin_motivo_el_motivo_se_abre_y_toma_el_foco(navegador, cuatro):
    h = cuatro
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, h.c, "20")
    pagina.select_option("#maistro", str(h.maistro.pk))

    registrar(pagina).click()

    assert _abierto(pagina, "motivo")
    assert pagina.evaluate("document.activeElement.id") == "motivo"
    assert _error(pagina) == "Lo que baja pide motivo."
    assert paso(h.c) == 75


def test_si_sube_sin_fotos_las_fotos_se_abren(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, h.a, "18")
    pagina.select_option("#maistro", str(h.maistro.pk))

    registrar(pagina).click()

    assert _abierto(pagina, "fotos")
    assert _error(pagina) == "Lo que sube pide de 1 a 5 fotos."
    assert not CapturaDeAvance.objects.exists()


def test_la_que_baja_con_motivo_y_sin_fotos_se_registra_y_las_fotos_siguen_plegadas(
    navegador, cuatro
):
    h = cuatro
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, h.c, "20")
    pagina.select_option("#maistro", str(h.maistro.pk))
    _con_motivo(pagina)

    plegadas = not _abierto(pagina, "fotos")
    mandar(pagina)

    assert plegadas
    assert paso(h.c) == 50
    assert CapturaDeAvance.objects.filter(partida=h.c).latest("id").motivo == MOTIVO


def test_mientras_suben_las_fotos_no_se_puede_registrar(navegador, h, bucket):
    retenidas = Retenidas()
    pagina = abrir(navegador, h.residente, h)
    con_el_bucket_en_memoria(pagina, bucket, retenidas)
    escribir(pagina, h.a, "18")

    pagina.locator("[data-fotos]").set_input_files(files=fotos(2))
    expect(registrar(pagina)).to_be_disabled()
    retenidas.soltar()

    expect(pagina.locator("[data-estado-fotos]")).to_have_text("2 de 5 fotos listas.")
    expect(registrar(pagina)).to_be_enabled()


def test_con_seis_fotos_suben_cinco(navegador, h, bucket):
    pagina = abrir(navegador, h.residente, h)
    con_el_bucket_en_memoria(pagina, bucket)

    pagina.locator("[data-fotos]").set_input_files(files=fotos(6))

    expect(pagina.locator("[data-estado-fotos]")).to_contain_text("5 de 5 fotos listas.")
    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(5)
    assert len(bucket.objetos) == 5


def test_lo_de_un_contratista_se_registra_sin_maistro_y_lo_propio_no(navegador, h, bucket):
    with alcance_falso() as falso:
        falso.dar(h.e)
        pagina = abrir(navegador, h.residente, h)
        con_el_bucket_en_memoria(pagina, bucket)
        pagina.locator("[data-fotos]").set_input_files(files=fotos(1))
        expect(pagina.locator("[data-estado-fotos]")).to_have_text("1 de 5 fotos listas.")
        escribir(pagina, h.e, "18")
        escribir(pagina, h.a, "18")

        registrar(pagina).click()
        sin_maistro = _error(pagina)
        escribir(pagina, h.a, "")
        mandar(pagina)

    assert sin_maistro == "Elige el maistro mayor que hizo el trabajo."
    assert paso(h.e) == 45
    assert not CapturaDeAvance.objects.filter(partida=h.a).exists()


# Solo viajan los que cambian


def _lo_que_viaja(peticion) -> dict:
    return dict(parse_qsl(peticion.post_data, keep_blank_values=True))


def test_viajan_solo_los_que_cambian_con_el_porcentaje_de_apertura(navegador, cuatro, bucket):
    h = cuatro
    pagina = abrir(navegador, h.residente, h)
    _escribir_los_cuatro(pagina, h)
    con_foto_y_maistro(pagina, h, bucket)
    _con_motivo(pagina)

    with pagina.expect_request(lambda p: p.method == "POST") as peticion:
        mandar(pagina)

    viaja = _lo_que_viaja(peticion.value)
    de_los_renglones = {
        k: v for k, v in viaja.items() if k.split("-")[0] in ("cantidad", "porcentaje", "tenia")
    }
    assert de_los_renglones == {
        f"cantidad-{h.a.pk}": "18",
        f"tenia-{h.a.pk}": "25",
        f"porcentaje-{h.b.pk}": "40",
        f"tenia-{h.b.pk}": "0",
        f"cantidad-{h.c.pk}": "20",
        f"tenia-{h.c.pk}": "75",
    }

    def ultima(partida):
        c = CapturaDeAvance.objects.filter(partida=partida).latest("id")
        return c.paso, c.medida_cantidad, c.medida_total, c.motivo

    assert ultima(h.a) == (45, D("18"), D("40"), "")
    assert ultima(h.b)[0] == 40
    assert ultima(h.c) == (50, D("20"), D("40"), MOTIVO)
    assert CapturaDeAvance.objects.filter(partida=h.d).count() == 1  # la de antes, nada nuevo


def test_la_que_otra_persona_cambio_se_rechaza_sola(navegador, cuatro, bucket):
    h = cuatro
    pagina = abrir(navegador, h.residente, h)
    _escribir_los_cuatro(pagina, h)
    con_foto_y_maistro(pagina, h, bucket)
    _con_motivo(pagina)
    ya_en(h, h.a, 50)  # otra persona, mientras tanto

    mandar(pagina)

    cambio = renglon(pagina, h.a).locator("[data-cambio]")
    assert "cambió mientras capturabas: vuelve a revisarlo" in cambio.text_content().lower()
    assert paso(h.a) == 50
    assert (paso(h.b), paso(h.c)) == (40, 50)


# Sin controles donde no se captura


def _controles(pagina) -> dict:
    return {
        "interruptor": pagina.locator("[data-capturar-en]:visible").count(),
        "casillas": pagina.locator("[data-marca], [data-marca-grupo]").count(),
        "hoy": pagina.locator("[data-hoy] input:visible").count(),
        "panel": pagina.locator("[data-envio]").count(),
    }


def _sin_errores(navegador, quien, ruta):
    errores = []
    pagina = navegador(quien)
    pagina.on("pageerror", lambda error: errores.append(str(error)))
    pagina.on("console", lambda m: errores.append(m.text) if m.type == "error" else None)
    pagina.set_viewport_size({"width": LAPTOP, "height": 900})
    pagina.goto(ruta)
    pagina.wait_for_load_state("load")
    return pagina, errores


def test_sin_capturar_avance_no_hay_controles_ni_errores(navegador, obra, h):
    consulta = con_rol(
        crear_administrador(), crear_usuario("consulta"), obra, Accion.VER_PRESUPUESTOS
    )
    pagina, errores = _sin_errores(navegador, consulta, url(h))

    assert _controles(pagina) == {"interruptor": 0, "casillas": 0, "hoy": 0, "panel": 0}
    assert pagina.locator("[data-rejilla] [data-renglon]").count() == 30
    assert errores == []
    # Control: el residente, con «Capturar avance», sí los tiene.
    residente = abrir(navegador, h.residente, h)
    assert _controles(residente) == {"interruptor": 1, "casillas": 33, "hoy": 30, "panel": 1}


def test_en_un_lote_retirado_no_hay_controles_aunque_se_tenga_el_permiso(navegador, obra, control):
    m = con_medidas(obra, control)
    cimbra_2 = PartidaDeControl.objects.get(
        presupuesto=m.presupuesto, renglon__opus_id=concepto_de_la_losa(2, 1, CIMBRA_DE_LOSA)
    )
    ya_en(m, cimbra_2, 25)
    publicar_sintetico(obra, con_cimentacion_y_losas(2, sin_edificios=[2]))
    medir(m.presupuesto, CIMBRA_1, "40", "M2")

    def la_hoja(lote):
        return reverse("avance:lote", args=[m.presupuesto.pk, lote.pk])

    pagina, errores = _sin_errores(navegador, m.residente, la_hoja(cimbra_2.lote))

    assert pagina.locator("[data-lote-retirado]").count() == 1
    assert _controles(pagina) == {"interruptor": 0, "casillas": 0, "hoy": 0, "panel": 0}
    assert errores == []
    # Control: el lote vigente de la misma obra, con el mismo residente: 4 renglones y 3 grupos.
    vigente = abrir_la_pagina(navegador, m.residente, la_hoja(m.cimbra.lote), LAPTOP)
    vigente.wait_for_selector("[data-barra-de-captura]:not([hidden])")
    assert _controles(vigente) == {"interruptor": 1, "casillas": 7, "hoy": 4, "panel": 1}


def test_con_el_saldo_inicial_abierto_no_hay_controles(navegador, obra, control, h):
    saldo_inicial.abrir(control, obra)
    pagina, errores = _sin_errores(navegador, h.residente, url(h))

    assert _controles(pagina) == {"interruptor": 0, "casillas": 0, "hoy": 0, "panel": 0}
    assert pagina.locator("[data-rejilla] [data-renglon]").count() == 30
    assert errores == []


# Con la política de seguridad de la app


def test_con_la_politica_de_la_app_pinta_al_momento_y_no_trae_nada_en_linea(navegador, h):
    pagina = navegador(h.residente)
    pagina.set_viewport_size({"width": LAPTOP, "height": 900})
    respuesta = pagina.goto(url(h))
    politica = respuesta.header_value("content-security-policy")
    html = respuesta.text()
    pagina.wait_for_selector("[data-barra-de-captura]:not([hidden])")

    escribir(pagina, h.a, "18")

    assert "script-src 'self'" in politica and "unsafe-inline" not in politica
    assert renglon(pagina, h.a).locator("[data-nuevo]").text_content() == "45 %"
    assert "<style" not in html and " style=" not in html
    scripts = html.split("<script")[1:]
    assert scripts and all(s.lstrip().startswith("src=") for s in scripts)


# Las fotos de la partida, con el mismo JavaScript


def test_en_la_partida_una_foto_sube_y_queda_en_la_captura(navegador, h, bucket):
    pagina = abrir_la_pagina(
        navegador, h.residente, f"{reverse('avance:partida', args=[h.b.pk])}", LAPTOP
    )
    con_el_bucket_en_memoria(pagina, bucket)

    pagina.locator("[data-fotos]").set_input_files(files=fotos(1))
    expect(pagina.locator("[data-estado-fotos]")).to_have_text("1 de 5 fotos listas.")
    pagina.locator("[data-atajos] label:has(input[value='50'])").click()
    pagina.select_option("#maistro", str(h.maistro.pk))
    with pagina.expect_navigation():
        pagina.get_by_role("button", name="Registrar avance").click()

    captura = CapturaDeAvance.objects.get(partida=h.b)
    assert captura.paso == 50
    assert [foto.clave for foto in captura.fotos.all()] == list(bucket.objetos)
