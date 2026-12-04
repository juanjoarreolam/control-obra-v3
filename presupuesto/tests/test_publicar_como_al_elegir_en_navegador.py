"""«Publicar como» en Chromium (fixture `navegador`, spec #654, ticket #661): elegir otro destino
rehace la revisión sin pulsar «Revisar», y «Publicar» publica en el destino que dice el selector.
Lo elegido en el formulario de publicar (el nombre, el tipo, el nivel de lotificación y la
resolución de cada clave en conflicto) se conserva entre destinos: «Versión nueva de…» no pide
nombre, tipo ni nivel de lotificación, y al regresar a «Presupuesto nuevo de la obra» vuelven los
que se habían puesto. Sin JavaScript, «Revisar» se ve y lleva al destino elegido.

La obra tiene «Edificios» (el sintético, con lotes en el nivel 2) publicado en su versión 1. El
archivo que se revisa viene de otro archivo de Opus (`de_otro_archivo`, «Urbanización
sintética»): del mismo archivo, la pantalla no ofrece «Publicar como»."""

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.models import Insumo, Presupuesto, TipoDePresupuesto
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    de_otro_archivo,
    de_un_tercer_archivo,
    obra_con_edificios_y_urbanizacion,
    publicar_sintetico,
    recursos_con,
    tercer_archivo_con_dos_conflictos,
)
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import (
    ESPERA,
    TRAE_LO_MANDADO,
    a_la_vista,
    elegir,
    sin_javascript,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

DESTINO = "#destino"
NUEVO = "Presupuesto nuevo de la obra"
EDIFICIOS = "Versión nueva de «Edificios»"
NOMBRE = "[data-publicar] input[name=nombre]"
TIPOS = "[data-publicar] [data-tipo-de-presupuesto]"
NIVELES = "[data-publicar] [data-nivel-de-lotificacion] input[type=radio]"
# Lo que propone la pantalla con «Presupuesto nuevo de la obra»: el nombre del proyecto en Opus.
NOMBRE_DE_OPUS = "Urbanización sintética"


def _tipo(pagina, tipo: str):
    return pagina.locator(f'{TIPOS} [data-tipo="{tipo}"] input')


CONSERVAR = "Conservar la de la obra"
TOMAR = "Tomar la de este archivo"
ETAPA_2 = "Urbanización etapa 2"


def _clave(pagina, clave: str):
    """El grupo de la clave en el formulario de publicar: con dos claves en conflicto, sus
    opciones salen dos veces en la página."""
    leyenda = pagina.locator("legend", has_text=f"{clave}: unidad y descripción")
    return pagina.locator("[data-publicar] fieldset").filter(has=leyenda)


def _decision(pagina, clave: str, opcion: str):
    return _clave(pagina, clave).get_by_label(opcion)


def _decidido(pagina, clave: str) -> list[str]:
    """Lo marcado en el grupo de la clave: [] si está sin decidir."""
    assert _clave(pagina, clave).count() == 1
    return [o for o in (CONSERVAR, TOMAR) if _decision(pagina, clave, o).is_checked()]


def _obra_con_edificios():
    obra = crear_obra()
    publicar_sintetico(obra, nivel_de_lotificacion=2, nombre="Edificios")
    return obra


def _revisar(navegador, obra, contenido):
    admin = crear_administrador()
    archivo = subir(admin, obra, "otro.presupuesto.json.gz", contenido)
    return abrir(navegador, admin, reverse("presupuesto:revisar", args=[archivo.pk]), ESCRITORIO)


def _la_version(pagina) -> str:
    return " ".join(pagina.locator("[data-la-version] h2").inner_text().split())


def _publicar(pagina) -> str:
    pagina.locator("[data-publicar] button[type=submit]").click()
    pagina.wait_for_url(lambda url: "/publicar/" not in url)
    return " ".join(pagina.locator("[data-mensajes]").inner_text().split())


def test_al_cambiar_publicar_como_la_revision_se_rehace_y_publica_en_ese_destino(navegador):
    obra = _obra_con_edificios()
    pagina = _revisar(navegador, obra, de_otro_archivo())
    assert a_la_vista(pagina, DESTINO) == NUEVO
    assert pagina.locator(NOMBRE).is_visible()
    assert pagina.locator(TIPOS).is_visible()
    assert _la_version(pagina) == f"Versión base de «{NOMBRE_DE_OPUS}»"

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)

    assert a_la_vista(pagina, DESTINO) == EDIFICIOS
    assert _la_version(pagina) == "Versión 2 de Edificios · Vivienda"
    # «Versión nueva de…» ya no pide nombre, tipo ni nivel de lotificación.
    assert pagina.locator(NOMBRE).count() == 0
    assert pagina.locator(TIPOS).count() == 0
    assert pagina.locator(NIVELES).count() == 0
    assert _publicar(pagina).startswith("Versión 2 de Edificios publicada")
    assert list(Presupuesto.objects.filter(obra=obra).values_list("nombre", flat=True)) == [
        "Edificios"
    ]


def test_el_nombre_y_el_tipo_puestos_vuelven_al_regresar_a_presupuesto_nuevo(navegador):
    obra = _obra_con_edificios()
    pagina = _revisar(navegador, obra, de_otro_archivo())
    assert pagina.locator(NOMBRE).input_value() == NOMBRE_DE_OPUS
    assert _tipo(pagina, "vivienda").is_checked()
    pagina.locator(NOMBRE).fill("Urbanización etapa 2")
    pagina.locator(f'{TIPOS} [data-tipo="urbanizacion"]').click()

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    assert pagina.locator(NOMBRE).count() == 0
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert a_la_vista(pagina, DESTINO) == NUEVO
    assert pagina.locator(NOMBRE).input_value() == "Urbanización etapa 2"
    assert _tipo(pagina, "urbanizacion").is_checked()
    assert not _tipo(pagina, "vivienda").is_checked()
    # Y se publica con ellos, como presupuesto nuevo.
    assert "Publicado como presupuesto de urbanización." in _publicar(pagina)
    nuevo = Presupuesto.objects.get(obra=obra, nombre="Urbanización etapa 2")
    assert nuevo.tipo == TipoDePresupuesto.URBANIZACION
    assert Presupuesto.objects.filter(obra=obra).count() == 2


def test_sin_tocar_nada_ida_y_vuelta_vuelve_lo_que_se_proponia(navegador):
    pagina = _revisar(navegador, _obra_con_edificios(), de_otro_archivo())

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert pagina.locator(NOMBRE).input_value() == NOMBRE_DE_OPUS
    assert _tipo(pagina, "vivienda").is_checked()
    assert not _tipo(pagina, "urbanizacion").is_checked()


def test_el_nivel_de_lotificacion_elegido_vuelve_al_regresar_a_presupuesto_nuevo(navegador):
    pagina = _revisar(navegador, _obra_con_edificios(), de_otro_archivo())
    niveles = pagina.locator(NIVELES)
    propuesto = [i for i in range(niveles.count()) if niveles.nth(i).is_checked()]
    otro = next(i for i in range(niveles.count()) if i not in propuesto)
    niveles.nth(otro).check()

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert [i for i in range(niveles.count()) if niveles.nth(i).is_checked()] == [otro]
    # Control: el propuesto era otro.
    assert propuesto and propuesto != [otro]


def test_la_resolucion_de_una_clave_en_conflicto_en_los_dos_destinos_se_conserva(navegador):
    """MAT-CEM llega en saco; en la obra está en bulto, en «Edificios» y en «Urbanización
    sintética». Como presupuesto nuevo choca con los dos; como versión de «Edificios», con el
    otro."""
    obra = _obra_con_edificios()
    publicar_sintetico(obra, de_otro_archivo())
    contenido = de_un_tercer_archivo(
        "Tercer archivo", recursos=recursos_con("MAT-CEM", UnidadMedida="saco")
    )
    pagina = _revisar(navegador, obra, contenido)
    tomar = pagina.get_by_label("Tomar la de este archivo")
    conservar = pagina.get_by_label("Conservar la de la obra")
    assert pagina.locator("[data-conflicto]").count() == 1
    assert not tomar.is_checked()
    tomar.check()

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)

    assert a_la_vista(pagina, DESTINO) == EDIFICIOS
    assert pagina.locator('[data-conflicto="MAT-CEM"]').count() == 1
    assert tomar.is_checked()
    assert not conservar.is_checked()


# Tras un rechazo al publicar (ticket #701), el formulario de publicar vuelve con lo mandado y
# lleva data-trae-lo-mandado: cambiar «Publicar como» conserva todo eso, cambiado o no.
#
# La obra tiene «Edificios» (vivienda, lotes en el nivel 2) y «Urbanización sintética»; «Tercer
# archivo», de otro archivo de Opus, trae MAT-CEM en saco (en la obra, en bulto) y MAT-ARE como
# «Arena fina» (en la obra, «Arena»): como presupuesto nuevo y como versión de «Edificios», las
# dos claves chocan (`utiles.obra_con_edificios_y_urbanizacion` y
# `utiles.tercer_archivo_con_dos_conflictos`).


def _revisar_el_tercero(navegador):
    obra = obra_con_edificios_y_urbanizacion()
    pagina = _revisar(navegador, obra, tercer_archivo_con_dos_conflictos())
    assert a_la_vista(pagina, DESTINO) == NUEVO
    assert pagina.locator("[data-conflicto]").count() == 2
    _sigue_lo_que_se_proponia(pagina)
    return obra, pagina


def _sigue_lo_que_se_proponia(pagina):
    assert pagina.locator(NOMBRE).input_value() == "Tercer archivo"
    assert _tipo(pagina, "vivienda").is_checked()
    assert not _tipo(pagina, "urbanizacion").is_checked()
    assert _decidido(pagina, "MAT-ARE") == []
    assert _decidido(pagina, "MAT-CEM") == []


def _publicar_con_rechazo(pagina) -> str:
    """Pulsa «Publicar» y espera la revisión que vuelve con el rechazo; da su error."""
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator("[data-publicar] button[type=submit]").click()
    return " ".join(pagina.locator("[data-publicar] .errorlist.nonfield").inner_text().split())


def _rechazo_por_mat_are(pagina, obra) -> None:
    """El primer caso: nombre, «Urbanización» y MAT-CEM tomada; MAT-ARE sin decidir."""
    pagina.locator(NOMBRE).fill(ETAPA_2)
    _tipo(pagina, "urbanizacion").check()
    _decision(pagina, "MAT-CEM", TOMAR).check()

    assert _publicar_con_rechazo(pagina) == "Falta decidir la unidad y descripción de: MAT-ARE."
    assert Presupuesto.objects.filter(obra=obra).count() == 2


def _a_edificios_tras_el_rechazo(navegador):
    obra, pagina = _revisar_el_tercero(navegador)
    _rechazo_por_mat_are(pagina, obra)
    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    assert a_la_vista(pagina, DESTINO) == EDIFICIOS
    assert pagina.locator("[data-conflicto]").count() == 2
    return obra, pagina


def test_tras_el_rechazo_lo_marcado_sigue_a_la_vista(navegador):
    obra, pagina = _revisar_el_tercero(navegador)

    _rechazo_por_mat_are(pagina, obra)

    assert pagina.locator(NOMBRE).input_value() == ETAPA_2
    assert _tipo(pagina, "urbanizacion").is_checked()
    assert not _tipo(pagina, "vivienda").is_checked()
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]
    assert _decidido(pagina, "MAT-ARE") == []


def test_tras_el_rechazo_cambiar_publicar_como_conserva_lo_decidido_en_cada_clave(navegador):
    _, pagina = _a_edificios_tras_el_rechazo(navegador)

    assert _la_version(pagina) == "Versión 2 de Edificios · Vivienda"
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]
    assert _decidido(pagina, "MAT-ARE") == []


def test_tras_el_rechazo_lo_cambiado_en_una_clave_tambien_se_conserva(navegador):
    obra, pagina = _revisar_el_tercero(navegador)
    _rechazo_por_mat_are(pagina, obra)
    _decision(pagina, "MAT-CEM", CONSERVAR).check()

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)

    assert a_la_vista(pagina, DESTINO) == EDIFICIOS
    assert _decidido(pagina, "MAT-CEM") == [CONSERVAR]
    assert _decidido(pagina, "MAT-ARE") == []


def test_tras_el_rechazo_al_regresar_a_presupuesto_nuevo_vuelven_el_nombre_y_el_tipo(navegador):
    _, pagina = _a_edificios_tras_el_rechazo(navegador)

    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert a_la_vista(pagina, DESTINO) == NUEVO
    assert pagina.locator(NOMBRE).input_value() == ETAPA_2
    assert _tipo(pagina, "urbanizacion").is_checked()
    assert not _tipo(pagina, "vivienda").is_checked()
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]
    assert _decidido(pagina, "MAT-ARE") == []


def _niveles_marcados(pagina) -> list[str]:
    radios = pagina.locator(NIVELES)
    return [
        radios.nth(i).get_attribute("value")
        for i in range(radios.count())
        if radios.nth(i).is_checked()
    ]


def test_tras_el_rechazo_al_regresar_a_presupuesto_nuevo_vuelve_el_nivel_mandado(navegador):
    """Con «Vivienda», el nivel 1 en lugar del propuesto (el 2), MAT-CEM tomada y MAT-ARE sin
    decidir: el rechazo vuelve con el nivel 1, y la ida y vuelta por «Edificios», también."""
    obra, pagina = _revisar_el_tercero(navegador)
    assert _niveles_marcados(pagina) == ["2"]  # control: el propuesto es otro
    pagina.locator(f'{NIVELES}[value="1"]').check()
    _decision(pagina, "MAT-CEM", TOMAR).check()
    assert _publicar_con_rechazo(pagina) == "Falta decidir la unidad y descripción de: MAT-ARE."
    assert _niveles_marcados(pagina) == ["1"]

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    assert pagina.locator(NIVELES).count() == 0
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert a_la_vista(pagina, DESTINO) == NUEVO
    assert _niveles_marcados(pagina) == ["1"]
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]
    assert Presupuesto.objects.filter(obra=obra).count() == 2


def test_tras_el_rechazo_el_error_no_vuelve_al_cambiar_publicar_como(navegador):
    """La revisión que llega es otra vista de la misma captura: sin el error ni la marca; el botón
    de publicar la revisa otra vez."""
    obra, pagina = _revisar_el_tercero(navegador)
    _rechazo_por_mat_are(pagina, obra)
    # Control: el rechazo está a la vista, en el formulario que lleva la marca.
    assert pagina.locator(f"[data-publicar][{TRAE_LO_MANDADO}] .errorlist").count() == 1

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)

    assert a_la_vista(pagina, DESTINO) == EDIFICIOS
    assert pagina.locator(".errorlist").count() == 0
    assert pagina.locator(f"[{TRAE_LO_MANDADO}]").count() == 0
    # Control: la misma revisión trae lo decidido.
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]


def test_tras_el_rechazo_y_la_ida_y_vuelta_se_publica_con_lo_mandado(navegador):
    obra, pagina = _a_edificios_tras_el_rechazo(navegador)
    elegir(pagina, DESTINO, etiqueta=NUEVO)
    _decision(pagina, "MAT-ARE", CONSERVAR).check()

    mensaje = _publicar(pagina)

    assert mensaje.startswith(f"Versión 1 de {ETAPA_2} publicada:")
    assert mensaje.endswith("Publicado como presupuesto de urbanización.")
    assert Presupuesto.objects.filter(obra=obra).count() == 3
    nuevo = Presupuesto.objects.get(obra=obra, nombre=ETAPA_2)
    assert nuevo.tipo == TipoDePresupuesto.URBANIZACION
    cemento = Insumo.objects.get(obra=obra, clave="MAT-CEM")
    arena = Insumo.objects.get(obra=obra, clave="MAT-ARE")
    assert cemento.unidad == "saco"
    assert (arena.descripcion, arena.unidad) == ("Arena", "m3")


def test_sin_rechazo_y_sin_tocar_nada_ida_y_vuelta_vuelve_lo_que_se_proponia(navegador):
    _, pagina = _revisar_el_tercero(navegador)

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert a_la_vista(pagina, DESTINO) == NUEVO
    _sigue_lo_que_se_proponia(pagina)


def test_tras_el_rechazo_lo_mandado_se_olvida_al_abrir_otra_vez_la_revision(navegador):
    _, pagina = _a_edificios_tras_el_rechazo(navegador)
    direccion = pagina.url.split("?")[0]
    # Control: antes de salir, la versión nueva de «Edificios» sí traía lo decidido.
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]

    pagina.goto(direccion)

    assert a_la_vista(pagina, DESTINO) == NUEVO
    _sigue_lo_que_se_proponia(pagina)


def test_con_javascript_revisar_no_se_ve(navegador):
    pagina = _revisar(navegador, _obra_con_edificios(), de_otro_archivo())
    revisar = pagina.locator(f"form:has({DESTINO}) button", has_text="Revisar")

    assert revisar.count() == 1
    assert revisar.is_hidden()
    # Control: el selector sí se ve.
    assert pagina.locator(DESTINO).is_visible()


def test_sin_javascript_revisar_se_ve_y_lleva_al_destino_elegido(navegador):
    pagina = sin_javascript(_revisar(navegador, _obra_con_edificios(), de_otro_archivo()))

    pagina.locator(DESTINO).select_option(label=EDIFICIOS)
    pagina.wait_for_timeout(500)
    # Sin el script, elegir no rehace la revisión.
    assert _la_version(pagina) == f"Versión base de «{NOMBRE_DE_OPUS}»"
    revisar = pagina.locator(f"form:has({DESTINO}) button", has_text="Revisar")
    assert revisar.is_visible()
    with pagina.expect_navigation(timeout=ESPERA):
        revisar.click()

    assert _la_version(pagina) == "Versión 2 de Edificios · Vivienda"


# Tras un segundo rechazo (ticket #741): lo que la versión nueva no muestra ni manda (el nombre, el
# tipo y el nivel) sigue del primero; lo que el último envío llevó gana.

FALTA_MAT_ARE = "Falta decidir la unidad y descripción de: MAT-ARE."
ETAPA_3 = "Urbanización etapa 3"


def _segundo_rechazo(navegador):
    """El primer rechazo, «Versión nueva de «Edificios»» y «Publicar» sin decidir MAT-ARE."""
    obra, pagina = _a_edificios_tras_el_rechazo(navegador)
    assert _publicar_con_rechazo(pagina) == FALTA_MAT_ARE
    assert a_la_vista(pagina, DESTINO) == EDIFICIOS
    assert Presupuesto.objects.filter(obra=obra).count() == 2
    return obra, pagina


def _sigue_lo_del_primero(pagina):
    assert pagina.locator(NOMBRE).input_value() == ETAPA_2
    assert _tipo(pagina, "urbanizacion").is_checked()
    assert not _tipo(pagina, "vivienda").is_checked()


def test_tras_el_segundo_rechazo_al_regresar_vuelven_el_nombre_y_el_tipo_del_primero(navegador):
    _, pagina = _segundo_rechazo(navegador)

    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert a_la_vista(pagina, DESTINO) == NUEVO
    _sigue_lo_del_primero(pagina)
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]
    assert _decidido(pagina, "MAT-ARE") == []


def test_tras_el_segundo_rechazo_al_regresar_vuelve_el_nivel_del_primero(navegador):
    obra, pagina = _revisar_el_tercero(navegador)
    assert _niveles_marcados(pagina) == ["2"]  # control: el propuesto es otro
    pagina.locator(f'{NIVELES}[value="1"]').check()
    _decision(pagina, "MAT-CEM", TOMAR).check()
    assert _publicar_con_rechazo(pagina) == FALTA_MAT_ARE
    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    assert _publicar_con_rechazo(pagina) == FALTA_MAT_ARE
    assert pagina.locator(NIVELES).count() == 0

    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert _tipo(pagina, "vivienda").is_checked()
    assert _niveles_marcados(pagina) == ["1"]
    assert Presupuesto.objects.filter(obra=obra).count() == 2


def test_un_tercer_rechazo_como_version_nueva_tampoco_los_pierde(navegador):
    _, pagina = _segundo_rechazo(navegador)
    assert _publicar_con_rechazo(pagina) == FALTA_MAT_ARE

    elegir(pagina, DESTINO, etiqueta=NUEVO)

    _sigue_lo_del_primero(pagina)


def test_tras_el_segundo_rechazo_se_publica_con_lo_del_primero(navegador):
    obra, pagina = _segundo_rechazo(navegador)
    elegir(pagina, DESTINO, etiqueta=NUEVO)
    _decision(pagina, "MAT-ARE", CONSERVAR).check()

    mensaje = _publicar(pagina)

    assert mensaje.startswith(f"Versión 1 de {ETAPA_2} publicada:")
    assert mensaje.endswith("Publicado como presupuesto de urbanización.")
    assert Presupuesto.objects.filter(obra=obra).count() == 3
    nuevo = Presupuesto.objects.get(obra=obra, nombre=ETAPA_2)
    assert nuevo.tipo == TipoDePresupuesto.URBANIZACION
    cemento = Insumo.objects.get(obra=obra, clave="MAT-CEM")
    arena = Insumo.objects.get(obra=obra, clave="MAT-ARE")
    assert cemento.unidad == "saco"
    assert (arena.descripcion, arena.unidad) == ("Arena", "m3")


def test_lo_cambiado_entre_los_dos_rechazos_gana_sobre_el_primero(navegador):
    _, pagina = _a_edificios_tras_el_rechazo(navegador)
    _decision(pagina, "MAT-CEM", CONSERVAR).check()
    assert _publicar_con_rechazo(pagina) == FALTA_MAT_ARE

    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert _decidido(pagina, "MAT-CEM") == [CONSERVAR]
    _sigue_lo_del_primero(pagina)


def test_el_nombre_del_ultimo_rechazo_gana_sobre_el_del_anterior(navegador):
    _, pagina = _a_edificios_tras_el_rechazo(navegador)
    elegir(pagina, DESTINO, etiqueta=NUEVO)
    pagina.locator(NOMBRE).fill(ETAPA_3)
    assert _publicar_con_rechazo(pagina) == FALTA_MAT_ARE

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert pagina.locator(NOMBRE).input_value() == ETAPA_3


def test_tras_el_segundo_rechazo_lo_conservado_se_olvida_al_abrir_otra_vez_la_revision(navegador):
    _, pagina = _segundo_rechazo(navegador)
    direccion = pagina.url.split("?")[0]
    # Control: antes de salir, la página tenía MAT-CEM tomada.
    assert _decidido(pagina, "MAT-CEM") == [TOMAR]

    pagina.goto(direccion)

    assert a_la_vista(pagina, DESTINO) == NUEVO
    _sigue_lo_que_se_proponia(pagina)


def _sin_javascript_tras_el_rechazo(navegador):
    """El primer rechazo, en un navegador sin JavaScript."""
    obra, pagina = _revisar_el_tercero(navegador)
    otra = sin_javascript(pagina)
    _rechazo_por_mat_are(otra, obra)
    return otra


def _revisar_sin_javascript(pagina, destino: str) -> None:
    pagina.locator(DESTINO).select_option(label=destino)
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator(f"form:has({DESTINO}) button", has_text="Revisar").click()
    assert a_la_vista(pagina, DESTINO) == destino


def test_sin_javascript_revisar_tras_el_rechazo_vuelve_a_lo_que_se_proponia(navegador):
    pagina = _sin_javascript_tras_el_rechazo(navegador)

    _revisar_sin_javascript(pagina, EDIFICIOS)
    _revisar_sin_javascript(pagina, NUEVO)

    _sigue_lo_que_se_proponia(pagina)


# El encabezado de la versión base dice lo que dice el campo del nombre (ticket #741); con el campo
# vacío, el nombre del proyecto en Opus, con el que se publicaría.


def test_el_encabezado_de_la_version_base_sigue_al_campo_del_nombre(navegador):
    _, pagina = _revisar_el_tercero(navegador)
    assert _la_version(pagina) == "Versión base de «Tercer archivo»"

    pagina.locator(NOMBRE).fill(ETAPA_2)
    assert _la_version(pagina) == f"Versión base de «{ETAPA_2}»"

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert pagina.locator(NOMBRE).input_value() == ETAPA_2
    assert _la_version(pagina) == f"Versión base de «{ETAPA_2}»"


def test_tras_los_rechazos_el_encabezado_dice_el_nombre_conservado(navegador):
    _, pagina = _a_edificios_tras_el_rechazo(navegador)
    elegir(pagina, DESTINO, etiqueta=NUEVO)
    assert _la_version(pagina) == f"Versión base de «{ETAPA_2}»"

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)
    assert _publicar_con_rechazo(pagina) == FALTA_MAT_ARE
    elegir(pagina, DESTINO, etiqueta=NUEVO)

    assert _la_version(pagina) == f"Versión base de «{ETAPA_2}»"


def test_sin_nombre_el_encabezado_dice_el_del_proyecto_en_opus_y_sin_espacios(navegador):
    _, pagina = _revisar_el_tercero(navegador)
    pagina.locator(NOMBRE).fill(ETAPA_2)
    assert _la_version(pagina) == f"Versión base de «{ETAPA_2}»"

    pagina.locator(NOMBRE).fill("")
    assert _la_version(pagina) == "Versión base de «Tercer archivo»"

    pagina.locator(NOMBRE).fill("  Etapa 3  ")
    assert pagina.locator("[data-la-version] h2").inner_text() == "Versión base de «Etapa 3»"


def test_con_el_nombre_de_otro_presupuesto_el_encabezado_lo_dice_y_no_se_publica(navegador):
    obra, pagina = _revisar_el_tercero(navegador)

    pagina.locator(NOMBRE).fill("Edificios")
    assert _la_version(pagina) == "Versión base de «Edificios»"
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator("[data-publicar] button[type=submit]").click()

    assert " ".join(pagina.locator(".errores").inner_text().split()) == (
        "Ya hay un presupuesto «Edificios» en la obra: elige otro nombre o publícalo como "
        "versión de ese presupuesto."
    )
    assert Presupuesto.objects.filter(obra=obra).count() == 2


def test_sin_javascript_el_encabezado_lo_pinta_el_servidor(navegador):
    pagina = _sin_javascript_tras_el_rechazo(navegador)
    assert _la_version(pagina) == f"Versión base de «{ETAPA_2}»"

    _revisar_sin_javascript(pagina, EDIFICIOS)
    _revisar_sin_javascript(pagina, NUEVO)

    assert pagina.locator(NOMBRE).input_value() == "Tercer archivo"
    assert _la_version(pagina) == "Versión base de «Tercer archivo»"


def test_en_la_version_nueva_el_encabezado_no_lleva_el_nombre(navegador):
    _, pagina = _revisar_el_tercero(navegador)
    pagina.locator(NOMBRE).fill(ETAPA_2)

    elegir(pagina, DESTINO, etiqueta=EDIFICIOS)

    assert _la_version(pagina) == "Versión 2 de Edificios · Vivienda"
    assert pagina.locator(NOMBRE).count() == 0
