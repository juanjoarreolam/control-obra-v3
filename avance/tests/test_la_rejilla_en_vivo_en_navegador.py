"""El «Nuevo %» y el «Δ» en vivo de la rejilla de captura (#26, spec #20; ADR 0031) en Chromium:
al escribir en «Hoy», cada renglón dice el % que guardará el servidor (100 solo si la cantidad
llega al total; si no, cantidad × 100 ÷ total truncado, con aritmética entera y no con punto
flotante) y la diferencia con lo que llevaba; «Hoy» vacío no es un cambio, ni lo es un valor que
deja el mismo %; y el interruptor «Capturar en: Cantidad | %» cambia lo que se escribe sin cambiar
lo que se registra (static/js/rejilla-de-avance.js y avance-en-vivo.js).

Datos: la hoja de treinta (`avance.tests.rejilla_en_navegador.treinta`), en el lote «Edificio A»."""

import pytest

from avance.models import CapturaDeAvance
from avance.tests.rejilla_en_navegador import (
    abrir,
    aviso,
    con_foto_y_maistro,
    delta,
    en_modo,
    escribir,
    hoy,
    mandar,
    nuevo,
    paso,
    registrar,
    renglon,
    resumen,
    treinta,
)
from avance.tests.utiles import ya_en
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.bucket_en_el_navegador import admitir_el_bucket

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

NO_HAY_CAMBIO = "no hay cambio que registrar"
DE_MAS = "más de lo presupuestado"
MENOS = "\u2212"  # el signo de menos, no el guion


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


def test_sin_nada_escrito_el_pie_pide_lo_que_va_hecho_en_total(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    pide = "Sin cambios: escribe en «Hoy» lo que va hecho en total, no solo lo de hoy."
    assert resumen(pagina) == pide
    # Control: con algo escrito, el pie cuenta.
    escribir(pagina, h.a, "20")
    assert resumen(pagina) == "1 cambia"


# El «Nuevo %», igual al del servidor


@pytest.mark.parametrize(
    ("letra", "escrito", "esperado"),
    [
        ("a", "18", "45 %"),
        ("g", "0.29", "29 %"),
        ("g", "0.57", "57 %"),
        ("i", "4.35", "87 %"),
        ("j", "99.9", "99 %"),
        ("j", "100", "100 %"),
        ("a", "18.123456", "45 %"),
        ("f", "17.09", "32 %"),
        ("f", "17.10", "33 %"),
        ("k", "249.39", "49 %"),
        ("k", "249.40", "50 %"),
        ("l", "1,247", "50 %"),
        ("l", "2,494.00", "100 %"),
    ],
    ids=[
        "18_de_40",
        "0.29_de_1",
        "0.57_de_1",
        "4.35_de_5",
        "99.9_de_100",
        "100_de_100",
        "18.123456_de_40",
        "17.09_de_51.80",
        "17.10_de_51.80",
        "249.39_de_498.80",
        "249.40_de_498.80",
        "1,247_de_2,494.00",
        "2,494.00_de_2,494.00",
    ],
)
def test_el_nuevo_porcentaje_en_vivo_es_el_del_servidor(navegador, h, letra, escrito, esperado):
    partida = getattr(h, letra)
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, partida, escrito)

    assert nuevo(pagina, partida) == esperado
    assert aviso(pagina, partida) == ""  # ni «no es válida» ni «más de lo presupuestado»


@pytest.mark.parametrize(
    ("escrito", "esperado", "de_mas"),
    [("51.79", "99 %", False), ("51.80", "100 %", False), ("51.81", "100 %", True)],
    ids=["51.79", "51.80", "51.81"],
)
def test_en_51_80_m3_que_llevaba_10_solo_lo_que_pasa_del_total_va_marcado(
    navegador, h, escrito, esperado, de_mas
):
    ya_en(h, h.f, 10)
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.f, escrito)

    assert nuevo(pagina, h.f) == esperado
    assert (DE_MAS in aviso(pagina, h.f)) is de_mas


def test_cero_en_una_que_llevaba_25_da_cero_y_baja_25(navegador, h):
    ya_en(h, h.a, 25)
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "0")

    assert (nuevo(pagina, h.a), delta(pagina, h.a)) == ("0 %", f"{MENOS}25")


@pytest.mark.parametrize(
    ("letra", "escrito", "se_lee"),
    [
        ("l", "1,2", "1,247"),
        ("a", "18.1234567", "18"),
        ("a", "-1", "18"),
        ("a", "abc", "18"),
        ("a", "1000000000000000000", "18"),
    ],
    ids=["1,2", "siete_decimales", "negativa", "texto", "19_cifras_enteras"],
)
def test_lo_que_no_es_cantidad_no_da_nuevo_ni_delta_y_no_cuenta(
    navegador, h, letra, escrito, se_lee
):
    partida = getattr(h, letra)
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, partida, escrito)

    assert "La cantidad no es válida" in aviso(pagina, partida)
    assert (nuevo(pagina, partida), delta(pagina, partida)) == ("", "")
    assert registrar(pagina).text_content() == "Registrar avance (0)"
    # Control: la misma partida con una cantidad que sí se lee.
    escribir(pagina, partida, se_lee)
    assert nuevo(pagina, partida) != "" and aviso(pagina, partida) == ""


def test_18_cifras_enteras_si_se_leen_y_pasan_del_total(navegador, h):
    """El tope del servidor (`reglas.cantidad_escrita`) es de 18 cifras enteras: con 19 la
    rejilla dice que no es válida (arriba); con 18, la lee, al 100 % y de más."""
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "999999999999999999")

    assert nuevo(pagina, h.a) == "100 %"
    assert DE_MAS in aviso(pagina, h.a)


def test_en_la_hoja_del_presupuesto_sin_lotes_18_de_40_es_45(navegador):
    obra = crear_obra("Urbanización")
    u = treinta(obra, crear_usuario("control"), con_lotes=False)
    assert u.lote is None
    pagina = abrir(navegador, u.residente, u)

    escribir(pagina, u.a, "18")

    assert nuevo(pagina, u.a) == "45 %"


def test_lo_que_pinto_la_pantalla_es_lo_que_registra_el_servidor(navegador, h, bucket):
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.g, "0.29")
    escribir(pagina, h.i, "4.35")
    pintados = (nuevo(pagina, h.g), nuevo(pagina, h.i))
    con_foto_y_maistro(pagina, h, bucket)
    mandar(pagina)

    assert pintados == ("29 %", "87 %")
    assert (paso(h.g), paso(h.i)) == (29, 87)


# El «Δ», con su signo


def test_de_25_a_18_de_40_sube_20(navegador, h):
    ya_en(h, h.a, 25)
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "18")

    assert (nuevo(pagina, h.a), delta(pagina, h.a)) == ("45 %", "+20")


def test_de_30_de_40_a_20_baja_25(navegador, h):
    ya_en(h, h.a, 75, ("30", "40", "M2"))
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "20")

    assert (nuevo(pagina, h.a), delta(pagina, h.a)) == ("50 %", f"{MENOS}25")


def test_cada_renglon_usa_su_propio_total(navegador, h):
    ya_en(h, h.a, 25)
    ya_en(h, h.f, 10)
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "18")
    escribir(pagina, h.f, "17.10")

    assert (delta(pagina, h.a), delta(pagina, h.f)) == ("+20", "+23")


# «Hoy» vacío es sin cambio


def test_al_abrir_los_30_hoy_van_vacios_y_no_hay_nada_que_registrar(navegador, h):
    ya_en(h, h.a, 25)
    pagina = abrir(navegador, h.residente, h)

    campos = pagina.locator("[data-hoy] [data-en]:not([hidden]) input")

    assert campos.count() == 30
    assert campos.evaluate_all("cs => cs.map(c => c.value)") == [""] * 30
    assert registrar(pagina).text_content() == "Registrar avance (0)"


def test_escribir_cuenta_un_cambio_y_borrarlo_lo_quita(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "18")
    con_uno = registrar(pagina).text_content()
    escribir(pagina, h.a, "")

    assert con_uno == "Registrar avance (1)"
    assert registrar(pagina).text_content() == "Registrar avance (0)"
    assert (nuevo(pagina, h.a), delta(pagina, h.a)) == ("", "")


def test_una_cantidad_que_deja_el_mismo_porcentaje_no_es_cambio(navegador, h):
    ya_en(h, h.a, 75, ("30", "40", "M2"))
    ya_en(h, h.c, 75, ("30", "40", "M2"))
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "30.2")
    sin_cambio = registrar(pagina).text_content()
    escribir(pagina, h.c, "30.4")

    assert aviso(pagina, h.a) == f"sigue en 75 %: {NO_HAY_CAMBIO}"
    assert sin_cambio == "Registrar avance (0)"
    # Control: la otra de 40 M2 al 75 % sí cambia.
    assert (nuevo(pagina, h.c), delta(pagina, h.c)) == ("76 %", "+1")
    assert registrar(pagina).text_content() == "Registrar avance (1)"


def test_la_que_ya_esta_al_100_no_cambia_ni_se_marca_de_mas(navegador, h):
    ya_en(h, h.a, 100, ("40", "40", "M2"))
    ya_en(h, h.c, 75, ("30", "40", "M2"))
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "45")
    sin_cambio = registrar(pagina).text_content()
    escribir(pagina, h.c, "45")

    assert aviso(pagina, h.a) == f"sigue en 100 %: {NO_HAY_CAMBIO}"
    assert sin_cambio == "Registrar avance (0)"
    # Control: la del 75 % con 45 llega al 100, marcada, y sube.
    assert nuevo(pagina, h.c) == "100 %" and DE_MAS in aviso(pagina, h.c)
    assert registrar(pagina).text_content() == "Registrar avance (1)"
    assert resumen(pagina) == "1 cambia"


def test_en_modo_porcentaje_el_mismo_porcentaje_no_es_cambio(navegador, h):
    ya_en(h, h.a, 40)
    pagina = abrir(navegador, h.residente, h)

    en_modo(pagina, "porcentaje")
    escribir(pagina, h.a, "40")

    assert aviso(pagina, h.a) == f"sigue en 40 %: {NO_HAY_CAMBIO}"
    assert registrar(pagina).text_content() == "Registrar avance (0)"


# «Capturar en: Cantidad | %»


def _nombre_del_campo(pagina, partida) -> str:
    return hoy(pagina, partida).get_attribute("name")


def test_abre_en_cantidad_y_la_que_no_tiene_medida_va_solo_en_porcentaje(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    assert pagina.locator("[data-modo=cantidad] input").is_checked()
    assert _nombre_del_campo(pagina, h.a) == f"cantidad-{h.a.pk}"
    assert "de 40 M2" in renglon(pagina, h.a).locator("[data-hoy]").inner_text()
    assert _nombre_del_campo(pagina, h.b) == f"porcentaje-{h.b.pk}"
    assert renglon(pagina, h.b).locator("[data-hoy] input[name^=cantidad-]").count() == 0


def test_en_modo_porcentaje_la_de_40_m2_tambien_va_en_porcentaje(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    en_modo(pagina, "porcentaje")
    escribir(pagina, h.a, "40")

    assert _nombre_del_campo(pagina, h.b) == f"porcentaje-{h.b.pk}"
    assert _nombre_del_campo(pagina, h.a) == f"porcentaje-{h.a.pk}"
    assert nuevo(pagina, h.a) == "40 %"


def test_cambiar_de_modo_no_cambia_lo_que_se_registra_de_la_cantidad(navegador, h, bucket):
    pagina = abrir(navegador, h.residente, h)

    escribir(pagina, h.a, "18")
    en_modo(pagina, "porcentaje")
    tras_cambiar = nuevo(pagina, h.a)
    con_foto_y_maistro(pagina, h, bucket)
    mandar(pagina)

    assert tras_cambiar == "45 %"
    assert paso(h.a) == 45


def test_cambiar_de_modo_no_cambia_lo_que_se_registra_del_porcentaje(navegador, h, bucket):
    ya_en(h, h.f, 10)
    pagina = abrir(navegador, h.residente, h)

    en_modo(pagina, "porcentaje")
    escribir(pagina, h.f, "33")
    en_modo(pagina, "cantidad")
    con_foto_y_maistro(pagina, h, bucket)
    mandar(pagina)

    assert paso(h.f) == 33  # no 32, que daría 17.09
    assert CapturaDeAvance.objects.filter(partida=h.f).latest("id").medida_cantidad is None


@pytest.mark.parametrize(
    ("escrito", "esperado"),
    [("100", "100 %"), ("101", None), ("40.5", None), ("-1", None)],
    ids=["100", "101", "40.5", "negativo"],
)
def test_en_modo_porcentaje_solo_vale_un_entero_de_0_a_100(navegador, h, escrito, esperado):
    pagina = abrir(navegador, h.residente, h)

    en_modo(pagina, "porcentaje")
    escribir(pagina, h.a, escrito)

    if esperado is None:
        assert "El % no es válido" in aviso(pagina, h.a)
        assert nuevo(pagina, h.a) == ""
    else:
        assert nuevo(pagina, h.a) == esperado and aviso(pagina, h.a) == ""


def test_en_modo_porcentaje_cero_en_una_que_llevaba_25_baja(navegador, h):
    ya_en(h, h.a, 25)
    pagina = abrir(navegador, h.residente, h)

    en_modo(pagina, "porcentaje")
    escribir(pagina, h.a, "0")

    assert (nuevo(pagina, h.a), delta(pagina, h.a)) == ("0 %", f"{MENOS}25")
    assert resumen(pagina) == "1 cambia · 1 baja, pide motivo"
