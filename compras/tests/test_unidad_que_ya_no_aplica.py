"""Reabrir lo capturado en una unidad de compra que dejó de aplicar (ADR 0019, consecuencia del 3
nov 2026): lo capturado la conserva, rotulada como que ya no aplica, hasta que alguien elija otra.
Lo que hace el navegador al dejarla (vacía lo escrito, sin regresar) está en
`test_unidad_que_ya_no_aplica_en_navegador.py`. El renglón de requisición la reabre en el selector
de unidad del insumo de «Editar cantidades» (#637), con el escenario `EnBulto`.

En Arboleda el cemento MAT-CEM está en TON. Un borrador del residente lleva 12 PZA (0.00672 TON)
en Muros del edificio 1 y 20 PZA en los del 2, y hay una compra previa de 12 PZA a $85.50. El
administrador publica una versión y toma la unidad del archivo, KG, así que PZA deja de aplicar.
Después se da de alta «1 COSTAL = 50 KG» y el administrador corrige directo el factor de PZA a
0.007 y la renombra PIEZA: lo capturado conserva 0.00672 y «PZA»."""

import datetime
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import UnidadDeCompra
from compras import previas, requisiciones
from compras.models import CompraPrevia, RenglonDeRequisicion, Requisicion
from compras.tests.utiles import (
    Arboleda,
    arboleda,
    cemento_en_ton_con_pza,
    pza_deja_de_aplicar,
    tomar_la_unidad_del_archivo,
)
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from tests.elementos import elegida, elemento, mensajes, opciones, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@dataclass
class Escenario:
    g: Arboleda
    cemento: Insumo
    pza: UnidadDeCompra
    costal: UnidadDeCompra
    borrador: Requisicion
    tocado: RenglonDeRequisicion
    sin_tocar: RenglonDeRequisicion
    compra: CompraPrevia


@pytest.fixture
def e() -> Escenario:
    g = arboleda()
    pza = cemento_en_ton_con_pza(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    en_ton = g.insumo("MAT-CEM")
    (tocado,) = requisiciones.agregar(borrador, [g.muros(1)], en_ton, D("12"), unidad=pza)
    (sin_tocar,) = requisiciones.agregar(borrador, [g.muros(2)], en_ton, D("20"), unidad=pza)
    compra = previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": D("12"),
            "unidad": "PZA",
            "precio": D("85.5"),
            "fecha": datetime.date(2026, 8, 1),
        },
    )

    costal = pza_deja_de_aplicar(g, pza)
    unidades.renombrar(pza.del_catalogo, "PIEZA")
    return Escenario(g, g.insumo("MAT-CEM"), pza, costal, borrador, tocado, sin_tocar, compra)


def _unidad_y_cantidad(renglon) -> tuple:
    renglon.refresh_from_db()
    return (renglon.unidad_de_compra, renglon.unidad, renglon.factor, renglon.cantidad)


def test_editar_la_cantidad_en_la_que_ya_no_aplica_conserva_su_nombre_y_su_factor(e):
    requisiciones.editar_cantidades(
        e.g.residente, e.borrador, e.cemento, {e.tocado.pk: D("15")}, unidad=e.pza
    )

    assert _unidad_y_cantidad(e.tocado) == (e.pza, "PZA", D("0.00672"), D("15"))
    assert _unidad_y_cantidad(e.sin_tocar) == (e.pza, "PZA", D("0.00672"), D("20"))
    assert e.tocado.partida == e.g.muros(1)


# «Editar cantidades» (#637): el selector de unidad del insumo, en el encabezado.


@dataclass
class EnBulto:
    """El cemento vuelve a bulto con un renglón del borrador en 12 PZA (0.00672 TON): PZA deja de
    aplicar y «1 kilo = 0.02 bulto», de antes, vuelve a aplicar. El administrador corrige el factor
    de PZA a 0.007 y la renombra PIEZA."""

    g: Arboleda
    cemento: Insumo
    pza: UnidadDeCompra
    kilo: UnidadDeCompra
    borrador: Requisicion
    renglon: RenglonDeRequisicion


def _en_bulto(*, otro_en_el_edificio_2: bool = False) -> EnBulto:
    """Con `otro_en_el_edificio_2`, el borrador lleva además 20 PZA en Muros del Edificio 2."""
    g = arboleda()
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    pza = cemento_en_ton_con_pza(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    en_ton = g.insumo("MAT-CEM")
    (renglon,) = requisiciones.agregar(borrador, [g.muros(1)], en_ton, D("12"), unidad=pza)
    if otro_en_el_edificio_2:
        requisiciones.agregar(borrador, [g.muros(2)], en_ton, D("20"), unidad=pza)
    tomar_la_unidad_del_archivo(g, "bulto")
    unidades.cambiar_factor(crear_administrador("admin-de-pza"), pza, D("0.007"), obra=g.obra)
    unidades.renombrar(pza.del_catalogo, "PIEZA")
    return EnBulto(g, g.insumo("MAT-CEM"), pza, kilo, borrador, renglon)


@pytest.fixture
def b() -> EnBulto:
    return _en_bulto()


def _editar(client, quien, requisicion, insumo, lote=None) -> tuple[str, str]:
    """«Editar cantidades» de `insumo` (con `lote`, en ese lote): su dirección y lo que pinta."""
    client.force_login(quien)
    url = f"{reverse('compras:requisicion', args=[requisicion.pk])}?insumo={insumo.pk}"
    url += f"&lote={lote}&editar=1" if lote is not None else "&editar=1"
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return url, respuesta.text


def _selector_del_insumo(pantalla: str, insumo) -> str:
    encabezado = elemento(pantalla, "[data-insumo-elegido]")
    return elemento(encabezado, f"[data-selector-de-unidad={insumo.pk}]")


def test_el_selector_la_ofrece_rotulada_y_guardar_otra_cantidad_sin_tocarla_la_conserva(client, b):
    url, edicion = _editar(client, b.g.residente, b.borrador, b.cemento)

    selector = _selector_del_insumo(edicion, b.cemento)
    assert opciones(selector) == [
        ("", "bulto (de Opus)"),
        (str(b.kilo.pk), "1 kilo = 0.02 bulto"),
        (str(b.pza.pk), "PZA (ya no aplica)"),
    ]
    assert elegida(selector) == str(b.pza.pk)
    assert f'data-ya-no-aplica="{b.pza.pk}"' in selector

    respuesta = client.post(
        url, {f"cantidad-{b.renglon.pk}": "15", "unidad": str(b.pza.pk)}, follow=True
    )

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _unidad_y_cantidad(b.renglon) == (b.pza, "PZA", D("0.00672"), D("15"))
    assert b.renglon.cantidad_en_opus == D("0.1008")


def test_elegir_kilo_lo_deja_en_kilo_y_la_que_ya_no_aplica_deja_de_ofrecerse(client, b):
    url, _ = _editar(client, b.g.residente, b.borrador, b.cemento)

    client.post(url, {f"cantidad-{b.renglon.pk}": "100", "unidad": str(b.kilo.pk)})

    assert _unidad_y_cantidad(b.renglon) == (b.kilo, "kilo", D("0.02"), D("100"))
    _, de_nuevo = _editar(client, b.g.residente, b.borrador, b.cemento)
    selector = _selector_del_insumo(de_nuevo, b.cemento)
    assert opciones(selector) == [("", "bulto (de Opus)"), (str(b.kilo.pk), "1 kilo = 0.02 bulto")]
    assert elegida(selector) == str(b.kilo.pk)
    assert "data-ya-no-aplica" not in selector


def test_la_de_opus_nueva_se_guarda_en_ella_sin_convertir(client, b):
    url, _ = _editar(client, b.g.residente, b.borrador, b.cemento)

    client.post(url, {f"cantidad-{b.renglon.pk}": "3.5", "unidad": ""})

    assert _unidad_y_cantidad(b.renglon) == (None, "bulto", D("1"), D("3.5"))


def test_un_insumo_cuyos_renglones_nunca_la_tuvieron_no_la_ofrece_ni_la_acepta(client, b):
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", b.g.obra)
    suyo = requisiciones.crear(otro, b.g.obra)
    (en_bulto,) = requisiciones.agregar(suyo, [b.g.muros(1)], b.cemento, D("2"))

    url, edicion = _editar(client, otro, suyo, b.cemento)

    selector = _selector_del_insumo(edicion, b.cemento)
    assert opciones(selector) == [("", "bulto (de Opus)"), (str(b.kilo.pk), "1 kilo = 0.02 bulto")]
    assert "data-ya-no-aplica" not in selector
    # Mandarla no la guarda: la edición se pinta de nuevo.
    respuesta = client.post(url, {f"cantidad-{en_bulto.pk}": "4", "unidad": str(b.pza.pk)})
    assert respuesta.status_code == 200
    assert _unidad_y_cantidad(en_bulto) == (None, "bulto", D("1"), D("2"))
    # Control: una que aplica sí.
    client.post(url, {f"cantidad-{en_bulto.pk}": "100", "unidad": str(b.kilo.pk)})
    assert _unidad_y_cantidad(en_bulto) == (b.kilo, "kilo", D("0.02"), D("100"))


def test_con_otro_renglon_en_otra_unidad_arranca_en_la_de_cada_renglon_sin_ofrecerla(client, b):
    (en_kilo,) = requisiciones.agregar(
        b.borrador, [b.g.muros(2)], b.cemento, D("50"), unidad=b.kilo
    )
    url, edicion = _editar(client, b.g.residente, b.borrador, b.cemento)

    selector = _selector_del_insumo(edicion, b.cemento)
    assert opciones(selector) == [
        ("cada", "La de cada renglón"),
        ("", "bulto (de Opus)"),
        (str(b.kilo.pk), "1 kilo = 0.02 bulto"),
    ]
    assert elegida(selector) == "cada"
    # El campo del de PZA lo dice, para que el navegador no lo convierta.
    assert "data-ya-no-aplica" in elemento(edicion, f"#renglon-{b.renglon.pk}")
    assert "data-ya-no-aplica" not in elemento(edicion, f"#renglon-{en_kilo.pk}")

    client.post(url, {f"cantidad-{b.renglon.pk}": "15", "unidad": "cada"})

    assert _unidad_y_cantidad(b.renglon) == (b.pza, "PZA", D("0.00672"), D("15"))
    assert _unidad_y_cantidad(en_kilo) == (b.kilo, "kilo", D("0.02"), D("50"))


def test_con_un_lote_elegido_la_de_otro_lote_que_ya_no_aplica_no_se_convierte(client):
    b = _en_bulto(otro_en_el_edificio_2=True)
    del_2 = b.borrador.renglones.get(partida=b.g.muros(2))
    url, _ = _editar(client, b.g.residente, b.borrador, b.cemento, lote=b.renglon.lote_id)

    respuesta = client.post(url, {f"cantidad-{b.renglon.pk}": "100", "unidad": str(b.kilo.pk)})

    # No se guarda: la edición se pinta de nuevo, con lo escrito y el porqué en el selector.
    assert respuesta.status_code == 200
    selector = _selector_del_insumo(respuesta.text, b.cemento)
    assert (
        "«PZA» ya no aplica y no se convierte: para pasar «Cemento gris» a kilo, edítalo con "
        "«Todos los lotes» y escribe cada cantidad."
    ) in texto(selector)
    assert elegida(selector) == str(b.kilo.pk)
    assert 'value="100"' in elemento(respuesta.text, f"#renglon-{b.renglon.pk}")
    assert _unidad_y_cantidad(b.renglon) == (b.pza, "PZA", D("0.00672"), D("12"))
    # Control: con «Todos los lotes» y cada cantidad escrita, sí.
    url, _ = _editar(client, b.g.residente, b.borrador, b.cemento)
    client.post(
        url,
        {
            f"cantidad-{b.renglon.pk}": "100",
            f"cantidad-{del_2.pk}": "150",
            "unidad": str(b.kilo.pk),
        },
    )
    assert _unidad_y_cantidad(b.renglon) == (b.kilo, "kilo", D("0.02"), D("100"))
    assert _unidad_y_cantidad(del_2) == (b.kilo, "kilo", D("0.02"), D("150"))


def test_al_agregar_un_renglon_no_se_ofrece_la_que_ya_no_aplica_y_si_una_que_aplica(client, e):
    client.force_login(e.g.residente)
    url = reverse("compras:agregar", args=[e.borrador.pk])
    # Lo último que se requisitó fue en ella: ni así arranca en ella.
    pantalla = client.get(f"{url}?p={e.g.cimentacion(2).pk}&insumo={e.cemento.pk}").text

    selector = elemento(pantalla, f"#id_unidad-{e.cemento.pk}")
    assert opciones(selector) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert elegida(selector) == ""
    assert "data-ya-no-aplica" not in selector


def _previa(e: Escenario, **cambios) -> CompraPrevia:
    """Otra compra previa del cemento, de 2 COSTAL a $900."""
    datos = {
        "clave": "MAT-CEM",
        "cantidad": D("2"),
        "unidad": "COSTAL",
        "precio": D("900"),
        "fecha": datetime.date(2026, 8, 2),
        **cambios,
    }
    return previas.guardar(e.g.compras, e.g.obra, datos)


def _url_de(compra: CompraPrevia) -> str:
    return reverse("compras:compra_previa", args=[compra.pk])


def _selector_de_la_previa(pantalla: str, e: Escenario) -> str:
    captura = elemento(pantalla, "[data-captura]")
    return elemento(captura, f"[data-selector-de-unidad={e.cemento.pk}]")


def test_corregir_abre_en_la_que_ya_no_aplica_rotulada_con_su_cantidad_y_su_precio(client, e):
    # La última compra previa del cemento fue en COSTAL: al corregir, manda la capturada.
    otra = _previa(e)
    client.force_login(e.g.compras)

    pantalla = client.get(_url_de(e.compra)).text

    selector = _selector_de_la_previa(pantalla, e)
    assert opciones(selector) == [
        ("", "KG (de Opus)"),
        (str(e.costal.pk), "1 COSTAL = 50 KG"),
        (str(e.pza.pk), "PZA (ya no aplica)"),
    ]
    assert elegida(selector) == str(e.pza.pk)
    assert f'data-ya-no-aplica="{e.pza.pk}"' in selector
    captura = elemento(pantalla, "[data-captura]")
    assert 'value="12"' in captura and 'value="85.5"' in captura
    # Control: la compra en COSTAL arranca en ella y no ofrece la que ya no aplica.
    selector = _selector_de_la_previa(client.get(_url_de(otra)).text, e)
    assert elegida(selector) == str(e.costal.pk)
    assert opciones(selector) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert "data-ya-no-aplica" not in selector


def _captura(**cambios) -> dict:
    return {
        "cantidad": "12",
        "unidad": "",
        "precio": "85.5",
        "fecha": "2026-08-01",
        "proveedor": "",
        "referencia": "",
        "partida": "",
        **cambios,
    }


def _compra(compra: CompraPrevia) -> tuple:
    compra.refresh_from_db()
    return (compra.unidad_de_compra, compra.unidad, compra.factor, compra.cantidad, compra.precio)


def test_corregir_sin_tocarla_conserva_la_unidad_la_cantidad_y_el_precio(client, e):
    client.force_login(e.g.compras)

    respuesta = client.post(
        _url_de(e.compra), _captura(unidad=str(e.pza.pk), referencia="F-9"), follow=True
    )

    assert mensajes(respuesta.text) == ["Compra previa de Cemento gris corregida."]
    assert _compra(e.compra) == (e.pza, "PZA", D("0.00672"), D("12"), D("85.5"))
    assert (e.compra.cantidad_en_opus, e.compra.referencia) == (D("0.08064"), "F-9")


def test_corregir_eligiendo_otra_que_aplica_la_guarda_en_ella_y_deja_de_ofrecer_la_anterior(
    client, e
):
    client.force_login(e.g.compras)

    respuesta = client.post(
        _url_de(e.compra),
        _captura(unidad=str(e.costal.pk), cantidad="3", precio="900"),
        follow=True,
    )

    assert mensajes(respuesta.text) == ["Compra previa de Cemento gris corregida."]
    assert _compra(e.compra) == (e.costal, "COSTAL", D("50"), D("3"), D("900"))
    assert e.compra.cantidad_en_opus == D("150")
    selector = _selector_de_la_previa(client.get(_url_de(e.compra)).text, e)
    assert elegida(selector) == str(e.costal.pk)
    assert opciones(selector) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]


def test_corregir_en_la_de_opus_nueva_la_guarda_en_ella_sin_dar_de_alta_nada(client, e):
    client.force_login(e.g.compras)

    client.post(_url_de(e.compra), _captura(cantidad="40", precio="17"), follow=True)

    assert _compra(e.compra) == (None, "KG", D("1"), D("40"), D("17"))
    assert unidades.de(e.cemento) == [e.costal]


def test_lo_capturado_en_la_de_opus_anterior_no_se_toma_por_una_unidad_de_compra(client, e):
    """Sin unidad de compra no hay pk que conservar: se guarda en la de Opus de hoy."""
    en_ton = CompraPrevia.objects.get(pk=e.compra.pk)
    en_ton.unidad_de_compra, en_ton.unidad, en_ton.factor = None, "TON", D("1")
    en_ton.save()
    client.force_login(e.g.compras)

    client.post(_url_de(en_ton), _captura(cantidad="40", precio="17"), follow=True)

    assert _compra(en_ton) == (None, "KG", D("1"), D("40"), D("17"))
    assert unidades.de(e.cemento) == [e.costal]


def test_solo_conserva_la_que_la_compra_ya_tenia_y_si_acepta_una_que_aplica(client, e):
    en_costal = _previa(e)
    client.force_login(e.g.compras)

    # En pantalla no es una opción: la captura se pinta de nuevo y no cambia nada.
    respuesta = client.post(_url_de(en_costal), _captura(unidad=str(e.pza.pk), cantidad="9"))
    assert respuesta.status_code == 200
    assert _selector_de_la_previa(respuesta.text, e)
    assert _compra(en_costal) == (e.costal, "COSTAL", D("50"), D("2"), D("900"))
    # Tampoco si se pide directo, por su pk y por su nombre: no aplica ni es la que tenía.
    datos = {
        "clave": "MAT-CEM",
        "cantidad": D("9"),
        "unidad": "PIEZA",
        "unidad_de_compra": e.pza.pk,
        "precio": D("85.5"),
        "fecha": datetime.date(2026, 8, 2),
    }
    with pytest.raises(previas.CompraRechazada, match="unidad nueva"):
        previas.guardar(e.g.compras, e.g.obra, datos, en_costal)
    with pytest.raises(previas.CompraRechazada, match="unidad nueva"):
        previas.guardar(e.g.compras, e.g.obra, datos)
    assert _compra(en_costal) == (e.costal, "COSTAL", D("50"), D("2"), D("900"))
    # Ni la compra que sí la tenía, si se corrige a otro insumo.
    with pytest.raises(previas.CompraRechazada, match="unidad nueva para MAT-ARE"):
        previas.guardar(e.g.compras, e.g.obra, {**datos, "clave": "MAT-ARE"}, e.compra)
    assert _compra(e.compra) == (e.pza, "PZA", D("0.00672"), D("12"), D("85.5"))

    # Control: la compra que sí la tenía la conserva con los mismos datos.
    previas.guardar(e.g.compras, e.g.obra, datos, e.compra)
    assert _compra(e.compra) == (e.pza, "PZA", D("0.00672"), D("9"), D("85.5"))


def test_corregir_a_otro_insumo_no_ofrece_la_que_ya_no_aplica_del_cemento(client, e):
    arena = e.g.insumo("MAT-ARE")
    cubeta = unidades.definir(e.g.compras, arena, "cubeta", D("0.003"))
    client.force_login(e.g.compras)

    pantalla = client.get(f"{_url_de(e.compra)}?clave=MAT-ARE").text

    selector = elemento(
        elemento(pantalla, "[data-captura]"), f"[data-selector-de-unidad={arena.pk}]"
    )
    assert opciones(selector) == [("", f"{arena.unidad} (de Opus)"), (str(cubeta.pk), str(cubeta))]
    assert elegida(selector) == ""
    assert "data-ya-no-aplica" not in selector


def test_una_que_aun_aplica_conserva_en_la_compra_el_nombre_y_el_factor_guardados(client, e):
    en_costal = _previa(e)
    unidades.cambiar_factor(crear_administrador("admin-2"), e.costal, D("60"), obra=e.g.obra)
    unidades.renombrar(e.costal.del_catalogo, "SACO")
    client.force_login(e.g.compras)

    client.post(_url_de(en_costal), _captura(unidad=str(e.costal.pk), cantidad="3", precio="900"))

    assert _compra(en_costal) == (e.costal, "COSTAL", D("50"), D("3"), D("900"))


def test_al_capturar_una_nueva_no_se_ofrece_la_que_ya_no_aplica_y_si_una_que_aplica(client, e):
    client.force_login(e.g.compras)
    url = reverse("compras:nueva_compra_previa", args=[e.g.obra.pk])

    selector = _selector_de_la_previa(client.get(f"{url}?clave=MAT-CEM").text, e)

    assert opciones(selector) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert "data-ya-no-aplica" not in selector
    # Y si se manda, se rechaza; control: en una que aplica, se guarda.
    abierta = envio_al_abrir(client, f"{url}?clave=MAT-CEM")
    respuesta = client.post(f"{url}?clave=MAT-CEM", {**abierta, **_captura(unidad=str(e.pza.pk))})
    assert respuesta.status_code == 200
    assert CompraPrevia.objects.filter(obra=e.g.obra).count() == 1
    corregida = {**abierta, **_captura(unidad=str(e.costal.pk), cantidad="1")}
    client.post(f"{url}?clave=MAT-CEM", corregida)
    assert CompraPrevia.objects.filter(obra=e.g.obra, unidad_de_compra=e.costal).count() == 1


def test_conservar_la_que_ya_no_aplica_no_cambia_con_que_arranca_lo_siguiente(client, e):
    # Lo último que se capturó, compra previa y requisición (de otro residente), fue en COSTAL.
    _previa(e)
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", e.g.obra)
    del_otro = requisiciones.crear(otro, e.g.obra)
    requisiciones.agregar(del_otro, [e.g.cimentacion(1)], e.cemento, D("0.5"), unidad=e.costal)
    nueva = reverse("compras:nueva_compra_previa", args=[e.g.obra.pk])
    agregar = reverse("compras:agregar", args=[e.borrador.pk])

    def arrancan() -> tuple[str, str]:
        client.force_login(e.g.compras)
        en_la_compra = _selector_de_la_previa(client.get(f"{nueva}?clave=MAT-CEM").text, e)
        client.force_login(e.g.residente)
        pantalla = client.get(f"{agregar}?p={e.g.cimentacion(2).pk}&insumo={e.cemento.pk}").text
        en_el_renglon = elemento(pantalla, f"#id_unidad-{e.cemento.pk}")
        return elegida(en_la_compra), elegida(en_el_renglon)

    # Control: antes de reabrir, lo siguiente arranca en COSTAL.
    assert arrancan() == (str(e.costal.pk), str(e.costal.pk))

    client.force_login(e.g.compras)
    client.post(_url_de(e.compra), _captura(unidad=str(e.pza.pk)))
    url, edicion = _editar(client, e.g.residente, e.borrador, e.cemento)
    assert elegida(_selector_del_insumo(edicion, e.cemento)) == str(e.pza.pk)
    client.post(url, {f"cantidad-{e.tocado.pk}": "15", "unidad": str(e.pza.pk)})
    assert _compra(e.compra)[0] == _unidad_y_cantidad(e.tocado)[0] == e.pza
    assert e.tocado.cantidad == D("15")

    assert arrancan() == (str(e.costal.pk), str(e.costal.pk))
