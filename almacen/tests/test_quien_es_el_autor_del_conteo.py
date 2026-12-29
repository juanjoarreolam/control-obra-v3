"""Quién es el autor de un conteo físico o de un inventario inicial: quien lo abrió, quien lo contó
(agregó, quitó, contó o vació un renglón) y quien lo envió. Ninguno lo autoriza ni lo rechaza, salvo
dirección en alguna obra de su almacén: así lo autoriza siempre alguien que no lo hizo. Guardar sin
cambiar nada no es contar, ni cambiar solo la unidad
(`test_cambiar_solo_la_unidad_del_conteo.py`)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import conteos
from almacen.models import EstadoDeConteo
from almacen.tests.test_ajustes import _con_existencia
from config import pendientes
from obras.tests.utiles import asignar, con_rol, crear_obra, crear_usuario
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

NO_PUEDES = (
    "No puedes autorizarlo: lo creaste, lo llenaste o lo enviaste tú. Lo autoriza dirección u "
    "otra persona con ese permiso."
)
# Captura y autoriza: el almacén, los ajustes y sus importes.
DEL_ALMACEN = (
    "almacen.ver",
    "almacen.editar",
    "ajustes.ver",
    "ajustes.solicitar",
    "ajustes.autorizar",
    "costos.ver",
)


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def direccion(arboleda):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", arboleda)
    return usuario


@pytest.fixture
def gente(arboleda, direccion):
    """Pedro, Raúl, Sara, Tomás y Uriel, con el mismo rol: capturan y autorizan en el almacén."""
    return {
        nombre: con_rol(direccion, crear_usuario(nombre), arboleda, *DEL_ALMACEN)
        for nombre in ("pedro", "raul", "sara", "tomas", "uriel")
    }


@pytest.fixture
def insumos(arboleda, direccion):
    """Cemento con 50 y arena con 30 en existencia."""
    cemento = _con_existencia(arboleda, direccion, "50")
    arena = _con_existencia(arboleda, direccion, "30", "300", "MAT-ARE", "m3")
    return cemento, arena


def _abierto(quien, obra, clase: str, insumos):
    """Un conteo de la `clase` («fisico» o «inicial») que abre `quien`, con los dos insumos."""
    if clase == "inicial":
        return conteos.crear_inventario_inicial(quien, obra)
    conteo = conteos.crear(quien, obra)
    for insumo in insumos:
        conteos.agregar(quien, conteo, insumo)
    return conteo


def _contado_por(quien, conteo, cemento, arena):
    """`quien` cuenta 40 de cemento (faltan 10) y 30 de arena (cuadra)."""
    conteos.contar(quien, conteo.renglones.get(insumo=cemento), D("40"))
    conteos.contar(quien, conteo.renglones.get(insumo=arena), D("30"))


def _de_pedro_raul_y_sara(gente, arboleda, clase, insumos):
    """Pedro lo abre, Raúl lo cuenta y Sara lo envía: queda por autorizar."""
    conteo = _abierto(gente["pedro"], arboleda, clase, insumos)
    _contado_por(gente["raul"], conteo, *insumos)
    conteo = conteos.terminar(gente["sara"], conteo)
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    return conteo


@pytest.mark.parametrize("clase", ["fisico", "inicial"])
def test_quien_lo_abrio_lo_conto_o_lo_envio_no_lo_autoriza_ni_lo_rechaza(
    arboleda, gente, insumos, clase
):
    conteo = _de_pedro_raul_y_sara(gente, arboleda, clase, insumos)

    for nombre in ("pedro", "raul", "sara"):
        assert not conteos.le_toca_autorizar(gente[nombre], conteo), nombre
        with pytest.raises(conteos.ConteoRechazado, match="nadie autoriza lo que creó, llenó o"):
            conteos.autorizar(gente[nombre], conteo)
        with pytest.raises(conteos.ConteoRechazado, match="nadie autoriza lo que creó, llenó o"):
            conteos.rechazar(gente[nombre], conteo, "Cuenta otra vez")
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR

    # Un cuarto con el mismo permiso sí.
    assert conteos.le_toca_autorizar(gente["tomas"], conteo)
    conteos.autorizar(gente["tomas"], conteo)
    conteo.refresh_from_db()
    assert (conteo.estado, conteo.resuelto_por) == (EstadoDeConteo.AUTORIZADO, gente["tomas"])


@pytest.mark.parametrize("clase", ["fisico", "inicial"])
def test_un_cuarto_con_el_permiso_lo_rechaza(arboleda, gente, insumos, clase):
    conteo = _de_pedro_raul_y_sara(gente, arboleda, clase, insumos)

    conteos.rechazar(gente["tomas"], conteo, "Cuenta otra vez")

    conteo.refresh_from_db()
    assert (conteo.estado, conteo.resuelto_por) == (EstadoDeConteo.RECHAZADO, gente["tomas"])


@pytest.mark.parametrize("clase", ["fisico", "inicial"])
def test_direccion_autoriza_el_que_conto(arboleda, gente, direccion, insumos, clase):
    conteo = _abierto(gente["pedro"], arboleda, clase, insumos)
    _contado_por(direccion, conteo, *insumos)
    conteo = conteos.terminar(gente["sara"], conteo)

    assert direccion.pk in conteos.autores(conteo)
    conteos.autorizar(direccion, conteo)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.AUTORIZADO


def test_quien_guarda_sin_cambiar_nada_no_queda_como_autor(arboleda, gente, insumos):
    cemento, arena = insumos
    conteo = _abierto(gente["pedro"], arboleda, "fisico", insumos)
    _contado_por(gente["raul"], conteo, cemento, arena)
    uriel = gente["uriel"]
    de_cemento = conteo.renglones.get(insumo=cemento)

    conteos.contar(uriel, de_cemento, D("40.000"))  # lo mismo, con otros decimales
    conteos.capturar(uriel, conteo, {de_cemento: (D("40"), None)})
    conteos.agregar(uriel, conteo, cemento)  # ya estaba: devuelve su renglón

    assert conteos.autores(conteo) == {gente["pedro"].pk, gente["raul"].pk}
    # Control: en cuanto cambia lo contado, sí cuenta.
    conteos.capturar(uriel, conteo, {de_cemento: (D("41"), None)})
    assert uriel.pk in conteos.autores(conteo)


@pytest.mark.parametrize("como", ["vacia", "quita", "agrega"])
def test_vaciar_quitar_o_agregar_un_renglon_es_contarlo(arboleda, gente, insumos, como):
    cemento, arena = insumos
    conteo = conteos.crear(gente["pedro"], arboleda)
    conteos.agregar(gente["pedro"], conteo, cemento)
    de_cemento = conteo.renglones.get(insumo=cemento)
    conteos.contar(gente["pedro"], de_cemento, D("40"))
    uriel = gente["uriel"]

    if como == "vacia":
        conteos.contar(uriel, de_cemento, None)
    elif como == "quita":
        conteos.quitar(uriel, de_cemento)
    else:
        conteos.agregar(uriel, conteo, arena)

    assert conteos.autores(conteo) == {gente["pedro"].pk, uriel.pk}


def test_lo_rechazado_al_contar_no_deja_autor(arboleda, gente, insumos):
    cemento, _ = insumos
    conteo = conteos.crear(gente["pedro"], arboleda)
    de_cemento = conteos.agregar(gente["pedro"], conteo, cemento)

    with pytest.raises(conteos.ConteoRechazado, match="no puede ser negativo"):
        conteos.contar(gente["uriel"], de_cemento, D("-1"))

    assert conteos.autores(conteo) == {gente["pedro"].pk}


@pytest.mark.parametrize("clase", ["fisico", "inicial"])
def test_no_lo_autoriza_por_autor_solo_quien_tiene_el_permiso_y_lo_hizo(
    arboleda, direccion, gente, insumos, clase
):
    """La pregunta de la pantalla vive en el dominio: por autorizar, con el permiso y autor."""
    conteo = _de_pedro_raul_y_sara(gente, arboleda, clase, insumos)
    vera = con_rol(direccion, crear_usuario("vera"), arboleda, "almacen.ver", "ajustes.ver")

    for nombre in ("pedro", "raul", "sara"):
        assert conteos.no_autoriza_por_autor(gente[nombre], conteo), nombre
    assert not conteos.no_autoriza_por_autor(gente["tomas"], conteo)  # no intervino: le toca
    assert not conteos.no_autoriza_por_autor(vera, conteo)  # no tiene el permiso
    assert not conteos.no_autoriza_por_autor(direccion, conteo)  # dirección sí lo autoriza
    conteos.autorizar(gente["tomas"], conteo)
    conteo.refresh_from_db()
    assert not conteos.no_autoriza_por_autor(gente["raul"], conteo)  # ya no está por autorizar


def _conteo(client, quien, conteo) -> str:
    client.force_login(quien)
    return client.get(reverse("almacen:conteo", args=[conteo.pk])).content.decode()


@pytest.mark.parametrize("clase", ["fisico", "inicial"])
def test_a_quien_lo_conto_la_pantalla_le_dice_por_que_no_lo_autoriza(
    client, arboleda, gente, insumos, clase
):
    conteo = _de_pedro_raul_y_sara(gente, arboleda, clase, insumos)

    html = _conteo(client, gente["raul"], conteo)

    assert texto(elemento(html, "[data-es-su-autor]")) == NO_PUEDES
    assert "Autorizar el" not in html
    autorizar = reverse("almacen:autorizar_conteo", args=[conteo.pk])
    rechazar = reverse("almacen:rechazar_conteo", args=[conteo.pk])
    assert client.post(autorizar).status_code == 403
    assert client.post(rechazar, {"motivo": "Cuenta otra vez"}).status_code == 403
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR

    # Control: Tomás, que no intervino, ve el botón y no la línea.
    de_tomas = _conteo(client, gente["tomas"], conteo)
    assert "data-es-su-autor" not in de_tomas
    boton = "Autorizar el inventario inicial" if clase == "inicial" else "Autorizar el conteo"
    assert boton in de_tomas
    client.post(autorizar)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.AUTORIZADO


@pytest.mark.parametrize("clase", ["fisico", "inicial"])
def test_a_quien_no_tiene_el_permiso_la_pantalla_no_le_dice_que_lo_hizo(
    client, arboleda, direccion, gente, insumos, clase
):
    """Vera ve el almacén y los ajustes, sin autorizarlos, y no intervino: no lo autoriza porque
    no tiene el permiso, no porque lo haya creado, llenado o enviado."""
    conteo = _de_pedro_raul_y_sara(gente, arboleda, clase, insumos)
    vera = con_rol(direccion, crear_usuario("vera"), arboleda, "almacen.ver", "ajustes.ver")

    html = _conteo(client, vera, conteo)

    assert "data-es-su-autor" not in html
    assert "Autorizar el" not in html
    # Control: la pantalla sí le abre el conteo, con quién lo abrió.
    assert "Abrió pedro" in texto(elemento(html, "[data-firmas]"))
    # Y a Raúl, que tiene el permiso y lo contó, sí se lo dice.
    de_raul = _conteo(client, gente["raul"], conteo)
    assert texto(elemento(de_raul, "[data-es-su-autor]")) == NO_PUEDES


def test_guardar_agregar_y_quitar_desde_la_pantalla_anotan_a_quien_lo_hace(
    client, arboleda, gente, insumos
):
    cemento, arena = insumos
    conteo = conteos.crear(gente["pedro"], arboleda)
    de_cemento = conteos.agregar(gente["pedro"], conteo, cemento)
    de_arena = conteos.agregar(gente["pedro"], conteo, arena)
    url = reverse("almacen:conteo", args=[conteo.pk])

    client.force_login(gente["sara"])
    client.post(url, {f"c-{de_cemento.pk}": ""})  # guarda sin cambiar nada
    assert conteos.autores(conteo) == {gente["pedro"].pk}

    client.force_login(gente["raul"])
    client.post(url, {f"c-{de_cemento.pk}": "40"})
    client.force_login(gente["tomas"])
    client.post(url, {"quitar": de_arena.pk})
    client.force_login(gente["uriel"])
    client.post(reverse("almacen:agregar_al_conteo", args=[conteo.pk]), {"insumo": arena.pk})

    assert conteos.autores(conteo) == {gente[n].pk for n in ("pedro", "raul", "tomas", "uriel")}
    assert conteo.renglones.get(insumo=cemento).contado == D("40")
    assert conteo.renglones.filter(insumo=arena).exists()


@pytest.mark.parametrize("clase", ["fisico", "inicial"])
def test_en_pendientes_no_le_sale_a_quien_lo_conto_y_a_un_cuarto_si(
    arboleda, gente, insumos, clase
):
    conteo = _de_pedro_raul_y_sara(gente, arboleda, clase, insumos)
    que = "Inventario inicial por autorizar" if clase == "inicial" else "Conteo por autorizar"

    def los_de(nombre):
        return [p for p in pendientes.de(gente[nombre]) if p.que == que]

    assert [p.url for p in los_de("tomas")] == [reverse("almacen:conteo", args=[conteo.pk])]
    for nombre in ("pedro", "raul", "sara"):
        assert los_de(nombre) == [], nombre
    for nombre in ("tomas", "raul"):
        assert pendientes.contar(gente[nombre]) == len(pendientes.de(gente[nombre]))
