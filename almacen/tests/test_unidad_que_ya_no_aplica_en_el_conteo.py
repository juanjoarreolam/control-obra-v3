"""Un renglón contado en una unidad de compra que dejó de aplicar (ADR 0019, consecuencia del 3 nov
2026): la captura lo abre en ella, rotulada, y un renglón que nadie tocó no se vuelve a contar. Lo
que hace el navegador al dejarla (vacía lo escrito, sin regresar) está en
`test_unidad_que_ya_no_aplica_en_el_conteo_en_navegador.py`.

En Arboleda el cemento MAT-CEM está en TON, con «1 PZA = 0.00672 TON», y la arena MAT-ARE en m3.
Hay 1 TON de cemento y 6 m3 de arena. El conteo lleva 10 PZA de cemento (0.0672 TON) y 7 m3 de
arena. El administrador publica una versión y toma la unidad del archivo, KG, así que PZA deja de
aplicar; se da de alta «1 COSTAL = 50 KG» y entran 5 de cemento y 3 de arena: al volver a contar, el
registrado del cemento sería 6 en lugar de 1, y el de la arena, 9 en lugar de 6."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.contrib.auth.base_user import AbstractBaseUser
from django.urls import reverse

from almacen import conteos, libro, unidades
from almacen.models import Conteo, RenglonDeConteo, TipoDeDocumento, UnidadDeCompra
from almacen.tests.inventario_inicial import direccion_de
from almacen.unidades import Cantidad
from obras.models import Obra
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo
from presupuesto.publicacion import TOMAR_LA_DEL_ARCHIVO, publicar, subir
from presupuesto.tests.utiles import con_unidades_de_opus, publicar_sintetico
from tests.elementos import elegida, elemento, elementos, mensajes, opciones, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db


@dataclass
class Escenario:
    obra: Obra
    almacenista: AbstractBaseUser
    administrador: AbstractBaseUser
    cemento: Insumo
    arena: Insumo
    pza: UnidadDeCompra
    costal: UnidadDeCompra
    conteo: Conteo
    del_cemento: RenglonDeConteo
    de_la_arena: RenglonDeConteo

    def url(self) -> str:
        return reverse("almacen:conteo", args=[self.conteo.pk])


def conteo_con_pza(*, inicial: bool = False) -> Escenario:
    """El conteo (o, con `inicial`, el inventario inicial) de arriba."""
    obra = crear_obra()
    administrador = publicar_sintetico(obra, con_unidades_de_opus({"MAT-CEM": "TON"})).publicada_por
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", obra)

    def insumo(clave: str) -> Insumo:
        return Insumo.objects.get(obra=obra, clave=clave)

    def entra(clave: str, cantidad: str) -> None:
        libro.registrar_entrada(
            insumo(clave),
            Cantidad(D(cantidad)),
            costo_unitario=D("4000"),
            origen=obra,
            quien=almacenista,
        )

    entra("MAT-CEM", "1")
    entra("MAT-ARE", "6")
    pza = unidades.definir(almacenista, insumo("MAT-CEM"), "PZA", D("0.00672"))
    conteo = (
        conteos.crear_inventario_inicial(almacenista, obra)
        if inicial
        else conteos.crear(almacenista, obra, todos=True)
    )

    def renglon(clave: str) -> RenglonDeConteo:
        return conteo.renglones.get(insumo__clave=clave)

    capturado = {renglon("MAT-CEM"): (D("10"), pza), renglon("MAT-ARE"): (D("7"), None)}
    assert conteos.capturar(conteo.creado_por, conteo, capturado).errores == []

    archivo = subir(administrador, obra, "v2.json.gz", con_unidades_de_opus({"MAT-CEM": "KG"}))
    publicar(administrador, archivo, resoluciones={"MAT-CEM": TOMAR_LA_DEL_ARCHIVO})
    costal = unidades.definir(almacenista, insumo("MAT-CEM"), "COSTAL", D("50"))
    entra("MAT-CEM", "5")
    entra("MAT-ARE", "3")
    return Escenario(
        obra,
        almacenista,
        administrador,
        insumo("MAT-CEM"),
        insumo("MAT-ARE"),
        pza,
        costal,
        conteo,
        renglon("MAT-CEM"),
        renglon("MAT-ARE"),
    )


@pytest.fixture
def e() -> Escenario:
    return conteo_con_pza()


def _captura(client, e: Escenario) -> str:
    client.force_login(e.almacenista)
    return client.get(e.url()).text


def _renglon_de(pantalla: str, insumo: Insumo) -> str:
    return elemento(pantalla, f"#insumo-{insumo.pk}")


def test_el_renglon_abre_en_la_unidad_que_ya_no_aplica_elegida_y_rotulada_con_su_nombre_guardado(
    client, e
):
    unidades.renombrar(e.pza.del_catalogo, "PIEZA")

    pantalla = _captura(client, e)

    del_cemento = _renglon_de(pantalla, e.cemento)
    assert opciones(del_cemento) == [
        ("", "KG (de Opus)"),
        (str(e.costal.pk), "1 COSTAL = 50 KG"),
        (str(e.pza.pk), "PZA (ya no aplica)"),
    ]
    assert elegida(del_cemento) == str(e.pza.pk)
    assert f'data-ya-no-aplica="{e.pza.pk}"' in del_cemento
    assert 'value="10"' in del_cemento
    # Control: la arena, contada en la de Opus, arranca en ella y sin la marca.
    de_la_arena = _renglon_de(pantalla, e.arena)
    assert opciones(de_la_arena) == [("", "m3 (de Opus)")]
    assert elegida(de_la_arena) == ""
    assert "data-ya-no-aplica" not in de_la_arena
    assert 'value="7"' in de_la_arena


def _lo_que_manda(pantalla: str) -> dict[str, str]:
    """La tabla de la captura tal como se abrió: lo contado y la unidad elegida de cada renglón."""
    datos = {}
    for renglon in elementos(pantalla, "[data-captura]"):
        ((contado, escrito),) = re.findall(r'name="(c-\d+)"[^>]*value="([^"]*)"', renglon)
        (unidad,) = re.findall(r'<select name="(u-\d+)"', renglon)
        datos |= {contado: escrito, unidad: elegida(renglon)}
    return datos


def _manda_la_tabla(client, e: Escenario, cambios: dict, accion: str = "guardar"):
    """Manda la tabla como se abrió, con `cambios`: lo que tocó quien captura."""
    datos = _lo_que_manda(_captura(client, e))
    return client.post(e.url(), {**datos, **cambios, "accion": accion}, follow=True)


def _contado(renglon: RenglonDeConteo) -> tuple:
    renglon.refresh_from_db()
    return (
        renglon.unidad_de_compra,
        renglon.unidad,
        renglon.factor,
        renglon.contado,
        renglon.contado_en_opus,
        renglon.registrado,
    )


def test_guardar_la_tabla_cambiando_solo_la_arena_no_vuelve_a_contar_el_cemento(client, e):
    contado_en = RenglonDeConteo.objects.get(pk=e.del_cemento.pk).contado_en

    respuesta = _manda_la_tabla(client, e, {f"c-{e.de_la_arena.pk}": "8"})

    assert mensajes(respuesta.text) == ["Se guardó lo contado."]
    assert _contado(e.del_cemento) == (e.pza, "PZA", D("0.00672"), D("10"), D("0.0672"), D("1"))
    assert e.del_cemento.contado_en == contado_en
    assert elegida(_renglon_de(respuesta.text, e.cemento)) == str(e.pza.pk)
    # Control: la arena sí se vuelve a contar, con los 9 que hay ahora.
    assert _contado(e.de_la_arena) == (None, "m3", D("1"), D("8"), D("8"), D("9"))


def _el_administrador_corrige_pza(e: Escenario) -> None:
    """Otro factor y otro nombre: si se reescriben con los de hoy, dan otra cifra."""
    unidades.cambiar_factor(e.administrador, e.pza, D("0.007"), obra=e.obra)
    unidades.renombrar(e.pza.del_catalogo, "PIEZA")


def test_volver_a_contar_otra_cantidad_sin_tocar_la_unidad_conserva_el_nombre_y_el_factor_guardados(
    client, e
):
    _el_administrador_corrige_pza(e)

    respuesta = _manda_la_tabla(client, e, {f"c-{e.del_cemento.pk}": "12"})

    assert mensajes(respuesta.text) == ["Se guardó lo contado."]
    # 12 × 0.00672 TON; lo registrado sí es lo de ahora: se volvió a contar.
    assert _contado(e.del_cemento) == (e.pza, "PZA", D("0.00672"), D("12"), D("0.08064"), D("6"))
    del_cemento = _renglon_de(respuesta.text, e.cemento)
    assert elegida(del_cemento) == str(e.pza.pk)
    assert (str(e.pza.pk), "PZA (ya no aplica)") in opciones(del_cemento)


def test_cambiado_a_una_que_aplica_se_guarda_en_ella_y_la_que_ya_no_aplica_deja_de_ofrecerse(
    client, e
):
    _el_administrador_corrige_pza(e)

    respuesta = _manda_la_tabla(
        client, e, {f"c-{e.del_cemento.pk}": "0.05", f"u-{e.del_cemento.pk}": e.costal.pk}
    )

    assert mensajes(respuesta.text) == ["Se guardó lo contado."]
    assert _contado(e.del_cemento) == (e.costal, "COSTAL", D("50"), D("0.05"), D("2.5"), D("6"))
    del_cemento = _renglon_de(respuesta.text, e.cemento)
    assert elegida(del_cemento) == str(e.costal.pk)
    assert opciones(del_cemento) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert "data-ya-no-aplica" not in del_cemento


def test_la_unidad_de_opus_nueva_se_guarda_en_ella_sin_convertir(client, e):
    _manda_la_tabla(client, e, {f"c-{e.del_cemento.pk}": "3.5", f"u-{e.del_cemento.pk}": ""})

    assert _contado(e.del_cemento) == (None, "KG", D("1"), D("3.5"), D("3.5"), D("6"))


def test_dejar_la_que_ya_no_aplica_es_volver_a_contar_aunque_la_cifra_sea_la_de_convertir(
    client, e
):
    """10 PZA eran 0.0672 TON; la de Opus ya es KG, y 0.0672 KG no son lo mismo."""
    _manda_la_tabla(client, e, {f"c-{e.del_cemento.pk}": "0.0672", f"u-{e.del_cemento.pk}": ""})

    assert _contado(e.del_cemento) == (None, "KG", D("1"), D("0.0672"), D("0.0672"), D("6"))


def test_una_que_aun_aplica_tambien_conserva_el_nombre_y_el_factor_guardados(client, e):
    _manda_la_tabla(
        client, e, {f"c-{e.del_cemento.pk}": "0.05", f"u-{e.del_cemento.pk}": e.costal.pk}
    )
    unidades.cambiar_factor(e.administrador, e.costal, D("60"), obra=e.obra)
    unidades.renombrar(e.costal.del_catalogo, "SACO")

    respuesta = _manda_la_tabla(client, e, {f"c-{e.del_cemento.pk}": "0.1"})

    assert _contado(e.del_cemento) == (e.costal, "COSTAL", D("50"), D("0.1"), D("5"), D("6"))
    # Aplica: se ofrece como las demás, sin rótulo ni marca.
    del_cemento = _renglon_de(respuesta.text, e.cemento)
    assert elegida(del_cemento) == str(e.costal.pk)
    assert (str(e.costal.pk), "1 SACO = 60 KG") in opciones(del_cemento)
    assert "ya no aplica" not in del_cemento and "data-ya-no-aplica" not in del_cemento


def test_elegir_una_unidad_sin_contar_no_guarda_su_factor_para_cuando_se_cuente(e):
    conteos.contar(e.del_cemento.conteo.creado_por, e.del_cemento, None, unidad=e.costal)
    unidades.cambiar_factor(e.administrador, e.costal, D("60"), obra=e.obra)
    e.costal.refresh_from_db()

    conteos.contar(e.del_cemento.conteo.creado_por, e.del_cemento, D("2"), unidad=e.costal)

    assert _contado(e.del_cemento) == (e.costal, "COSTAL", D("60"), D("2"), D("120"), D("6"))


def _se_abre_otro_conteo(e: Escenario) -> RenglonDeConteo:
    """Se descarta el conteo y se abre otro con el cemento, sin contar."""
    conteos.descartar(e.conteo)
    e.conteo = conteos.crear(e.almacenista, e.obra)
    return conteos.agregar(e.conteo.creado_por, e.conteo, e.cemento)


def test_un_renglon_sin_contar_no_ofrece_la_que_ya_no_aplica_y_si_una_que_aplica(client, e):
    _se_abre_otro_conteo(e)

    del_cemento = _renglon_de(_captura(client, e), e.cemento)

    assert opciones(del_cemento) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert elegida(del_cemento) == ""
    assert "data-ya-no-aplica" not in del_cemento


def test_un_renglon_que_no_la_tenia_no_acepta_la_que_ya_no_aplica_y_si_una_que_aplica(client, e):
    renglon = _se_abre_otro_conteo(e)

    respuesta = _manda_la_tabla(client, e, {f"c-{renglon.pk}": "5", f"u-{renglon.pk}": e.pza.pk})

    assert mensajes(respuesta.text) == ["Cemento gris: esa unidad no es del insumo."]
    assert _contado(renglon) == (None, "KG", D("1"), None, None, None)
    with pytest.raises(conteos.ConteoRechazado, match="no es una unidad"):
        conteos.contar(renglon.conteo.creado_por, renglon, D("5"), unidad=e.pza)
    assert _contado(renglon) == (None, "KG", D("1"), None, None, None)

    # Control: el mismo renglón sí acepta una que aplica.
    _manda_la_tabla(client, e, {f"c-{renglon.pk}": "0.05", f"u-{renglon.pk}": e.costal.pk})
    assert _contado(renglon) == (e.costal, "COSTAL", D("50"), D("0.05"), D("2.5"), D("6"))


def test_la_que_ya_no_aplica_del_cemento_no_se_acepta_en_la_arena(client, e):
    respuesta = _manda_la_tabla(
        client, e, {f"c-{e.de_la_arena.pk}": "8", f"u-{e.de_la_arena.pk}": e.pza.pk}
    )

    assert mensajes(respuesta.text) == ["Arena: esa unidad no es del insumo."]
    assert _contado(e.de_la_arena) == (None, "m3", D("1"), D("7"), D("7"), D("6"))
    # Control: el cemento, que sí la tenía, la conserva en la misma tabla.
    assert _contado(e.del_cemento)[0] == e.pza


def test_vaciar_el_renglon_deja_de_ofrecer_la_que_ya_no_aplica(client, e):
    respuesta = _manda_la_tabla(client, e, {f"c-{e.del_cemento.pk}": ""})

    assert mensajes(respuesta.text) == ["Se guardó lo contado."]
    assert _contado(e.del_cemento)[3:] == (None, None, None)
    del_cemento = _renglon_de(respuesta.text, e.cemento)
    assert opciones(del_cemento) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert elegida(del_cemento) == ""
    assert "data-ya-no-aplica" not in del_cemento
    with pytest.raises(conteos.ConteoRechazado, match="no es una unidad"):
        conteos.contar(e.del_cemento.conteo.creado_por, e.del_cemento, D("3"), unidad=e.pza)

    # Control: se vuelve a contar en una que aplica.
    _manda_la_tabla(
        client, e, {f"c-{e.del_cemento.pk}": "0.05", f"u-{e.del_cemento.pk}": e.costal.pk}
    )
    assert _contado(e.del_cemento) == (e.costal, "COSTAL", D("50"), D("0.05"), D("2.5"), D("6"))


def test_enviar_a_autorizar_no_cambia_el_renglon_que_nadie_toco(client, e):
    respuesta = _manda_la_tabla(client, e, {f"c-{e.de_la_arena.pk}": "12"}, accion="terminar")

    assert mensajes(respuesta.text) == ["Se envió el conteo. Falta que lo autoricen."]
    assert _contado(e.del_cemento) == (e.pza, "PZA", D("0.00672"), D("10"), D("0.0672"), D("1"))
    assert "10 PZA" in _renglon_de(respuesta.text, e.cemento)
    # 0.0672 contra el 1 registrado, en PZA; vuelto a contar, 10 KG contra 6 serían 4 en más.
    faltante = e.conteo.ajustes.get(insumo=e.cemento)
    assert (faltante.en_mas, faltante.cantidad_en_opus) == (False, D("0.9328"))
    assert (faltante.unidad_de_compra, faltante.unidad, faltante.factor) == (
        e.pza,
        "PZA",
        D("0.00672"),
    )
    # Control: la arena sí se vuelve a contar, 12 contra los 9 de ahora.
    sobrante = e.conteo.ajustes.get(insumo=e.arena)
    assert (sobrante.en_mas, sobrante.cantidad_en_opus) == (True, D("3"))

    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", e.obra)
    conteos.autorizar(direccion, e.conteo)

    # 1 + 5 que entraron - 0.9328: lo que entró después del conteo no se pierde.
    assert libro.existencia(e.cemento) == D("5.0672")
    assert libro.existencia(e.arena) == D("12")


def test_enviar_el_inventario_inicial_no_cambia_el_renglon_que_nadie_toco(client):
    e = conteo_con_pza(inicial=True)

    respuesta = _manda_la_tabla(client, e, {f"c-{e.de_la_arena.pk}": "12"}, accion="terminar")

    assert mensajes(respuesta.text) == ["Se envió el inventario inicial. Falta que lo autoricen."]
    assert _contado(e.del_cemento) == (e.pza, "PZA", D("0.00672"), D("10"), D("0.0672"), D("1"))
    faltante = e.conteo.ajustes.get(insumo=e.cemento)
    assert (faltante.en_mas, faltante.cantidad_en_opus, faltante.unidad) == (
        False,
        D("0.9328"),
        "PZA",
    )
    conteos.autorizar(direccion_de(e.obra), e.conteo)
    assert libro.existencia(e.cemento) == D("5.0672")
    # Control: la arena sí se vuelve a contar, 12 contra los 9 de ahora.
    assert libro.existencia(e.arena) == D("12")


def test_volver_a_contar_en_la_que_ya_no_aplica_no_cambia_con_que_arranca_lo_siguiente(client, e):
    unidades.anotar(e.cemento, TipoDeDocumento.CONTEO, e.costal)

    _manda_la_tabla(client, e, {f"c-{e.del_cemento.pk}": "12"})

    assert _contado(e.del_cemento)[0] == e.pza
    _se_abre_otro_conteo(e)
    assert elegida(_renglon_de(_captura(client, e), e.cemento)) == str(e.costal.pk)


def _abre_vacio_en_costal(client, e: Escenario) -> dict:
    """Lo que manda la pantalla que abre el cemento, sin contar, en COSTAL, la última unidad usada;
    después, el presupuesto regresa el cemento a TON y COSTAL deja de aplicarle."""
    renglon = _se_abre_otro_conteo(e)
    conteos.agregar(e.almacenista, e.conteo, e.arena)
    unidades.anotar(e.cemento, TipoDeDocumento.CONTEO, e.costal)
    envio = como_datos(lo_que_manda(_captura(client, e), "[data-captura-del-conteo]"))
    assert (envio[f"c-{renglon.pk}"], envio[f"u-{renglon.pk}"]) == ([""], [str(e.costal.pk)])
    archivo = subir(e.administrador, e.obra, "v3.json.gz", con_unidades_de_opus({"MAT-CEM": "TON"}))
    publicar(e.administrador, archivo, resoluciones={"MAT-CEM": TOMAR_LA_DEL_ARCHIVO})
    e.del_cemento, e.de_la_arena = renglon, e.conteo.renglones.get(insumo=e.arena)
    return envio | {"accion": "guardar"}


def test_uno_sin_contar_que_nadie_toco_no_da_error_si_su_unidad_dejo_de_aplicar(client, e):
    envio = _abre_vacio_en_costal(client, e)

    respuesta = client.post(e.url(), {**envio, f"c-{e.de_la_arena.pk}": "8"}, follow=True)

    assert mensajes(respuesta.text) == ["Se guardó lo contado."]
    assert _contado(e.de_la_arena)[3] == D("8")
    assert _contado(e.del_cemento)[3] is None
    # Control: escrito en ella, sí es un error.
    con_cifra = {**envio, f"c-{e.del_cemento.pk}": "2"}
    respuesta = client.post(e.url(), con_cifra, follow=True)
    assert mensajes(respuesta.text) == ["Cemento gris: esa unidad no es del insumo."]
    assert _contado(e.del_cemento)[3] is None


def _abre_y_otro_lo_pasa_a_costal(client, e: Escenario) -> dict:
    """Lo que manda la pantalla abierta con 10 PZA de cemento; después, otro lo deja en 0.05
    COSTAL, y PZA, que ya no aplica, deja de poder elegirse."""
    envio = como_datos(lo_que_manda(_captura(client, e), "[data-captura-del-conteo]"))
    conteos.contar(e.administrador, e.del_cemento, D("0.05"), unidad=e.costal)
    return envio | {"accion": "guardar"}


def test_sin_tocar_el_que_otro_saco_de_la_que_ya_no_aplica_no_da_error(client, e):
    envio = _abre_y_otro_lo_pasa_a_costal(client, e)

    respuesta = client.post(e.url(), {**envio, f"c-{e.de_la_arena.pk}": "8"}, follow=True)

    assert mensajes(respuesta.text) == ["Se guardó lo contado."]
    assert _contado(e.del_cemento)[:4] == (e.costal, "COSTAL", D("50"), D("0.05"))
    assert _contado(e.de_la_arena)[3] == D("8")


def test_el_que_vuelve_en_la_que_ya_no_aplica_la_conserva_y_no_pasa_a_la_de_opus(client, e):
    envio = _abre_y_otro_lo_pasa_a_costal(client, e)

    respuesta = client.post(e.url(), {**envio, f"c-{e.del_cemento.pk}": "12"})

    del_cemento = _renglon_de(respuesta.text, e.cemento)
    assert "ahora dice 0.05 COSTAL" in texto(elemento(del_cemento, "[data-cambio]"))
    assert 'value="12"' in del_cemento
    assert elegida(del_cemento) == str(e.pza.pk)
    assert (str(e.pza.pk), "PZA (ya no aplica)") in opciones(del_cemento)
    # Reenviado así no se guarda: ya no es una unidad del insumo.
    de_nuevo = como_datos(lo_que_manda(respuesta.text, "[data-captura-del-conteo]"))
    otra_vez = client.post(e.url(), de_nuevo | {"accion": "guardar"}, follow=True)
    assert mensajes(otra_vez.text) == ["Cemento gris: esa unidad no es del insumo."]
    assert _contado(e.del_cemento)[:4] == (e.costal, "COSTAL", D("50"), D("0.05"))
