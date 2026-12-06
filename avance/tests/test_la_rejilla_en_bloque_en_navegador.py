"""Las casillas y la acción en bloque de la rejilla de captura (#26, spec #20) en Chromium: la
casilla de un grupo marca solo sus partidas capturables; «Completas» lleva las marcadas a la
cantidad igual al total si tienen medida y a 100 % si no; «a … %», al % escrito. Las dos solo
suben: antes de aplicar avisan cuántas de las marcadas quedarían igual o bajarían, y esas no se
tocan (static/js/rejilla-de-avance.js).

Datos: la hoja de treinta (`treinta`) y la de PB y N1 con pendientes (`pb_y_n1`), de
`avance.tests.rejilla_en_navegador`."""

from decimal import Decimal as D

import pytest

from avance.models import CapturaDeAvance
from avance.tests.rejilla_en_navegador import (
    abrir,
    con_foto_y_maistro,
    escribir,
    hoy,
    mandar,
    nuevo,
    paso,
    pb_y_n1,
    registrar,
    renglon,
    resumen,
    treinta,
)
from avance.tests.utiles import ya_en
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.bucket_en_el_navegador import admitir_el_bucket

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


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


def _marcar(pagina, *partidas) -> None:
    for partida in partidas:
        renglon(pagina, partida).locator("[data-marca]").check()


def _grupo(pagina, grupo: str):
    return pagina.locator(f"[data-grupo={grupo}] [data-marca-grupo]")


def _marcadas(pagina) -> str:
    return pagina.locator("[data-marcadas]").text_content()


def _aviso(pagina) -> str:
    aviso = pagina.locator("[data-aviso-en-bloque]")
    return aviso.locator("[data-pregunta]").text_content() if aviso.is_visible() else ""


def _a(pagina, porcentaje: str) -> None:
    pagina.locator("[data-a-porcentaje]").fill(porcentaje)
    pagina.locator("[data-aplicar]").click()


def _completas(pagina) -> None:
    pagina.locator("[data-completas]").click()


def _confirmar(pagina) -> None:
    pagina.locator("[data-confirmar]").click()


# Las casillas


@pytest.fixture
def p(obra, control):
    return pb_y_n1(obra, control)


def test_la_casilla_de_pb_marca_solo_sus_tres_capturables(navegador, p):
    pagina = abrir(navegador, p.residente, p)

    _grupo(pagina, "PB").check()

    marcadas = pagina.locator("[data-marca]:checked")
    assert _marcadas(pagina) == "3 marcadas"
    assert [m.evaluate("e => e.closest('tr').dataset.renglon") for m in marcadas.all()] == [
        str(partida.pk) for partida in p.pb
    ]


def test_con_la_casilla_de_n1_van_cinco(navegador, p):
    pagina = abrir(navegador, p.residente, p)

    _grupo(pagina, "PB").check()
    _grupo(pagina, "N1").check()

    assert _marcadas(pagina) == "5 marcadas"


def test_desmarcar_una_de_pb_deja_cuatro_y_la_casilla_del_grupo_sin_marcar(navegador, p):
    pagina = abrir(navegador, p.residente, p)
    _grupo(pagina, "PB").check()
    _grupo(pagina, "N1").check()

    renglon(pagina, p.pb[1]).locator("[data-marca]").uncheck()

    assert _marcadas(pagina) == "4 marcadas"
    assert not _grupo(pagina, "PB").is_checked()
    assert _grupo(pagina, "N1").is_checked()  # control: la de N1 sigue marcada


def test_la_pendiente_no_tiene_casilla_y_las_capturables_si(navegador, p):
    pagina = abrir(navegador, p.residente, p)

    assert renglon(pagina, p.pendiente).locator("[data-marca]").count() == 0
    assert [renglon(pagina, partida).locator("[data-marca]").count() for partida in p.pb] == [
        1,
        1,
        1,
    ]


def test_marcar_sin_aplicar_no_cambia_nada(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    _grupo(pagina, "PB").check()
    registrar(pagina).click()

    assert _marcadas(pagina) == "10 marcadas"
    assert registrar(pagina).text_content() == "Registrar avance (0)"
    assert "No hay cambios que registrar" in pagina.locator("[data-error-envio]").text_content()
    assert not CapturaDeAvance.objects.exists()


# «Completas»


def test_completas_lleva_cada_una_a_su_total_o_al_100(navegador, h):
    ya_en(h, h.a, 45, ("18", "40", "M2"))
    ya_en(h, h.b, 30)
    pagina = abrir(navegador, h.residente, h)

    _marcar(pagina, h.a, h.f, h.b)
    _completas(pagina)

    assert [(hoy(pagina, x).input_value(), nuevo(pagina, x)) for x in (h.a, h.f, h.b)] == [
        ("40", "100 %"),
        ("51.8", "100 %"),
        ("100", "100 %"),
    ]
    assert hoy(pagina, h.b).get_attribute("name") == f"porcentaje-{h.b.pk}"
    assert registrar(pagina).text_content() == "Registrar avance (3)"


def test_completas_registra_la_cantidad_en_las_que_tienen_medida(navegador, h, bucket):
    ya_en(h, h.a, 45, ("18", "40", "M2"))
    ya_en(h, h.b, 30)
    pagina = abrir(navegador, h.residente, h)
    _marcar(pagina, h.a, h.f, h.b)
    _completas(pagina)

    con_foto_y_maistro(pagina, h, bucket)
    mandar(pagina)

    def ultima(partida):
        c = CapturaDeAvance.objects.filter(partida=partida).latest("id")
        return c.paso, c.medida_cantidad, c.medida_total

    assert ultima(h.a) == (100, D("40"), D("40"))
    assert ultima(h.f) == (100, D("51.8"), D("51.8"))
    assert ultima(h.b) == (100, None, None)


def test_completas_sube_la_del_99_a_su_total(navegador, h):
    ya_en(h, h.j, 99, ("99.9", "100", "M2"))
    pagina = abrir(navegador, h.residente, h)

    _marcar(pagina, h.j)
    _completas(pagina)

    assert (hoy(pagina, h.j).input_value(), nuevo(pagina, h.j)) == ("100", "100 %")
    assert resumen(pagina) == "1 cambia"


def test_completas_avisa_de_la_que_ya_esta_completa_y_no_la_toca(navegador, h):
    ya_en(h, h.a, 100, ("40", "40", "M2"))
    ya_en(h, h.c, 60)
    pagina = abrir(navegador, h.residente, h)
    _marcar(pagina, h.a, h.c)

    _completas(pagina)
    antes = (_aviso(pagina), hoy(pagina, h.c).input_value())
    _confirmar(pagina)

    assert antes == ("De las 2 marcadas, 1 quedaría igual: esa no se toca.", "")
    assert hoy(pagina, h.a).input_value() == ""
    assert (hoy(pagina, h.c).input_value(), nuevo(pagina, h.c)) == ("40", "100 %")
    assert registrar(pagina).text_content() == "Registrar avance (1)"


# «a … %»


def test_a_60_avisa_de_las_que_quedarian_igual_o_bajarian_y_no_las_toca(navegador, h):
    ya_en(h, h.a, 25)
    ya_en(h, h.c, 60)
    ya_en(h, h.d, 61)
    ya_en(h, h.e, 100)
    pagina = abrir(navegador, h.residente, h)
    _marcar(pagina, h.a, h.c, h.d, h.b, h.e)

    _a(pagina, "60")
    aviso = _aviso(pagina)
    _confirmar(pagina)

    assert aviso == "De las 5 marcadas, 1 quedaría igual y 2 bajarían: esas no se tocan."
    assert (nuevo(pagina, h.a), nuevo(pagina, h.b)) == ("60 %", "60 %")
    assert [hoy(pagina, x).input_value() for x in (h.c, h.d, h.e)] == ["", "", ""]
    assert registrar(pagina).text_content() == "Registrar avance (2)"
    assert "baja" not in resumen(pagina)


def test_a_60_con_solo_las_que_suben_aplica_sin_aviso(navegador, h):
    ya_en(h, h.a, 25)
    pagina = abrir(navegador, h.residente, h)
    _marcar(pagina, h.a, h.b)

    _a(pagina, "60")

    assert _aviso(pagina) == ""
    assert (nuevo(pagina, h.a), nuevo(pagina, h.b)) == ("60 %", "60 %")


def test_a_33_en_51_80_registra_33_y_no_32(navegador, h, bucket):
    ya_en(h, h.f, 10)
    pagina = abrir(navegador, h.residente, h)
    _marcar(pagina, h.f)

    _a(pagina, "33")
    en_vivo = nuevo(pagina, h.f)
    con_foto_y_maistro(pagina, h, bucket)
    mandar(pagina)

    assert en_vivo == "33 %"
    assert paso(h.f) == 33


def test_a_60_no_baja_lo_ya_escrito_en_80(navegador, h):
    ya_en(h, h.b, 20)
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, h.b, "80")
    _marcar(pagina, h.b)

    _a(pagina, "60")

    assert _aviso(pagina) == "De la marcada, 1 bajaría: esa no se toca."
    assert (hoy(pagina, h.b).input_value(), nuevo(pagina, h.b)) == ("80", "80 %")


@pytest.mark.parametrize("escrito", ["101", "40.5", "abc"])
def test_a_un_porcentaje_que_no_es_entero_de_0_a_100_no_toca_nada(navegador, h, escrito):
    pagina = abrir(navegador, h.residente, h)
    _marcar(pagina, h.a, h.b)

    _a(pagina, escrito)

    assert _aviso(pagina) == "Escribe el % al que van: un entero de 0 a 100."
    assert [hoy(pagina, x).input_value() for x in (h.a, h.b)] == ["", ""]
    assert registrar(pagina).text_content() == "Registrar avance (0)"
