"""Traspasos entre almacenes que surten a varias obras (#217): van de un almacén a otro, se envía
desde una obra todo lo que hay en el suyo, lo recibe quien edita el almacén en alguna de las del
destino y nadie ofrece ni acepta el propio.

«Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2, con 120 bulto de cemento (MAT-CEM) a $205.00 y
16 m3 de arena (MAT-ARE) que solo recibió Etapa 2; «Los Fresnos», solo a la suya, con 15 bulto a
$190.00. A la vez: `test_traspasos_de_varias_obras_a_la_vez.py`; los pendientes, en
`config/tests/test_pendientes_del_almacen.py`."""

import html
import re
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import almacenes, libro, traspasos, unidades
from almacen.models import Almacen, Traspaso
from almacen.tests.almacen_comun import compartir, cumbres
from almacen.tests.obras_sin_almacen import nacen_sin_almacen
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import entra, obra_con_almacen
from cuentas.acciones import Accion
from obras.models import Aviso, Obra
from obras.tests.utiles import (
    avisos_de,
    con_rol,
    crear_administrador,
    crear_obra,
    crear_usuario,
)
from presupuesto.models import Insumo
from presupuesto.tests.utiles import con_tabique_en_la_explosion
from tests.elementos import (
    columnas,
    elemento,
    elementos,
    mensajes,
    opciones,
    texto,
    texto_corrido,
)
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

CEMENTO, ARENA, TABIQUE, TEJA, VARILLA = "MAT-CEM", "MAT-ARE", "MAT-TAB", "MAT-TEJ", "MAT-VAR"
CON_SUS_OBRAS = "Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"


@pytest.fixture
def c():
    # Uno que ya no está, para que ningún almacén lleve el número de su obra.
    Almacen.objects.create(nombre="Torre Arce").delete()
    c = cumbres()
    c.fresnos.entra(CEMENTO, "15", costo="190")
    assert c.fresnos.obra.pk != almacenes.de(c.fresnos.obra).pk
    return c


@pytest.fixture
def tomas(c):
    """Edita el almacén solo en Etapa 2."""
    return c.con("tomas", c.etapa_2, Accion.EDITAR_ALMACEN)


def _enviar_url(de) -> str:
    return reverse("almacen:enviar_traspaso", args=[de.obra.pk])


def _recibir_url(traspaso, desde=None) -> str:
    url = reverse("almacen:recibir_traspaso", args=[traspaso.pk])
    return url if desde is None else f"{url}?obra={desde.obra.pk}"


def _traspaso_url(traspaso, desde=None) -> str:
    url = reverse("almacen:traspaso", args=[traspaso.pk])
    return url if desde is None else f"{url}?obra={desde.obra.pk}"


def _destinos(client, de) -> list[str]:
    pagina = client.get(_enviar_url(de)).text
    return [nombre for pk, nombre in opciones(elemento(pagina, "[data-destino]")) if pk]


def _manda(client, de, insumo, cantidad, destino, **cambios):
    """Abre la pantalla de enviar de `de` y manda `cantidad` de `insumo` a `destino` (un pk)."""
    url = _enviar_url(de)
    datos = envio_al_abrir(client, url) | {
        "destino": str(destino),
        f"cantidad-{insumo.pk}": cantidad,
    }
    return client.post(url, datos | cambios, follow=True)


def _error_del_destino(respuesta) -> str:
    """El que va junto al selector: lo rechazó el formulario."""
    assert elementos(respuesta.text, "[data-errores-del-envio]") == []
    return texto(elemento(respuesta.text, "#id_destino_error"))


def _error_del_envio(respuesta) -> str:
    """El general: el formulario pasó y lo rechazó `traspasos.enviar`."""
    assert elementos(respuesta.text, "#id_destino_error") == []
    return texto(elemento(respuesta.text, "[data-errores-del-envio]"))


def _envia(de, a, clave, cantidad, quien=None):
    """`de` le envía a `a` y el traspaso queda en tránsito."""
    renglon = traspasos.PorEnviar(de.insumo(clave), D(cantidad))
    return traspasos.enviar(quien or de.almacenista, de.obra, a.obra, [renglon])


def _recibe(traspaso, quien, cantidad, nota=""):
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(quien, traspaso, {renglon: D(cantidad)}, nota=nota)


def _saldo(de, clave=CEMENTO):
    insumo = de.insumo(clave)
    return libro.existencia(insumo), libro.costo_promedio(insumo)


# ───── A dónde se envía ─────


def test_se_ofrece_cada_almacen_menos_el_propio_una_sola_vez(client, c):
    client.force_login(c.etapa_1.almacenista)
    assert _destinos(client, c.etapa_1) == ["Los Fresnos"]
    client.force_login(c.etapa_2.almacenista)
    assert _destinos(client, c.etapa_2) == ["Los Fresnos"]
    client.force_login(c.fresnos.almacenista)
    assert _destinos(client, c.fresnos) == [CON_SUS_OBRAS]


def test_ofrecer_muchos_almacenes_cuesta_las_mismas_consultas(client, c):
    def consultas():
        ContentType.objects.clear_cache()
        with CaptureQueriesContext(connection) as hechas:
            ofrecidos = _destinos(client, c.fresnos)
        return len(hechas), ofrecidos

    client.force_login(c.fresnos.almacenista)
    con_uno, _ = consultas()
    compartir(crear_obra("Torre Norte"), crear_obra("Torre Sur"))
    crear_obra("Alameda")

    con_tres, ofrecidos = consultas()

    assert ofrecidos == [
        "Alameda",
        CON_SUS_OBRAS,
        "Torre Norte: surte a Torre Norte y Torre Sur",
    ]
    assert con_tres == con_uno


def test_el_envio_a_mano_al_propio_almacen_se_rechaza(client, c):
    cemento = c.etapa_1.insumo(CEMENTO)
    propio = f"{c.almacen.pk}:{c.etapa_1.obra.pk}-{c.etapa_2.obra.pk}"
    client.force_login(c.etapa_1.almacenista)

    respuesta = _manda(client, c.etapa_1, cemento, "5", c.almacen.pk, destinos=propio)

    assert _error_del_destino(respuesta).startswith(
        "Ese almacén ya no puede ser el destino: es el que surte a esta obra"
    )
    assert not Traspaso.objects.exists()
    assert _saldo(c.etapa_1) == (D("120"), D("205"))
    # Control: a Los Fresnos, el mismo envío sí sale.
    suyo = almacenes.de(c.fresnos.obra)
    respuesta = _manda(client, c.etapa_1, cemento, "5", suyo.pk)
    traspaso = Traspaso.objects.get()
    assert mensajes(respuesta.text) == [f"{traspaso} enviado a Los Fresnos."]
    assert (traspaso.origen, traspaso.destino) == (c.almacen, suyo)


@pytest.mark.parametrize("como", ["la_otra_obra", "el_almacen"])
def test_nada_se_envia_entre_dos_obras_del_mismo_almacen(c, como):
    destino = c.etapa_2.obra if como == "la_otra_obra" else c.almacen
    renglon = traspasos.PorEnviar(c.etapa_1.insumo(CEMENTO), D("5"))

    with pytest.raises(traspasos.TraspasoRechazado, match="no a otra obra del mismo"):
        traspasos.enviar(c.etapa_1.almacenista, c.etapa_1.obra, destino, [renglon])

    assert not Traspaso.objects.exists()


def test_el_destino_que_cambio_de_obras_mientras_se_capturaba_se_rechaza_y_se_puede_reenviar(
    client, c
):
    cemento = c.fresnos.insumo(CEMENTO)
    client.force_login(c.fresnos.almacenista)
    abierto = envio_al_abrir(client, _enviar_url(c.fresnos)) | {
        "destino": str(c.almacen.pk),
        f"cantidad-{cemento.pk}": "8",
    }
    compartir(c.etapa_1.obra, crear_obra("Cumbres Etapa 3"))

    respuesta = client.post(_enviar_url(c.fresnos), abierto)

    ahora = "ahora surte a Cumbres Etapa 1, Cumbres Etapa 2 y Cumbres Etapa 3"
    assert ahora in _error_del_destino(respuesta)
    assert not Traspaso.objects.exists()
    # Lo que vuelve a pintar ya dice las obras de hoy: volver a enviarlo sale.
    (manda,) = re.findall(r'name="destinos" value="([^"]*)"', respuesta.text)
    respuesta = client.post(_enviar_url(c.fresnos), abierto | {"destinos": manda}, follow=True)
    assert mensajes(respuesta.text) == [f"{Traspaso.objects.get()} enviado a Cumbres."]


def test_si_el_destino_cambio_al_enviar_se_vuelven_a_ofrecer_los_de_hoy(client, c, monkeypatch):
    """El formulario ya lo había leído como estaba: lo rechaza `traspasos.enviar`."""
    envia = traspasos.enviar

    def cambia_y_envia(*args, **opciones):
        compartir(c.etapa_1.obra, crear_obra("Cumbres Etapa 3"))
        return envia(*args, **opciones)

    monkeypatch.setattr(traspasos, "enviar", cambia_y_envia)
    client.force_login(c.fresnos.almacenista)

    respuesta = _manda(client, c.fresnos, c.fresnos.insumo(CEMENTO), "8", c.almacen.pk)

    las_de_hoy = "surte a Cumbres Etapa 1, Cumbres Etapa 2 y Cumbres Etapa 3"
    assert f"ahora {las_de_hoy}" in _error_del_envio(respuesta)
    destino = elemento(respuesta.text, "[data-destino]")
    assert [texto(uno) for uno in elementos(destino, "[data-surte]")] == [f"Cumbres: {las_de_hoy}"]
    assert (str(c.almacen.pk), f"Cumbres: {las_de_hoy}") in opciones(destino)
    assert not Traspaso.objects.exists()


@pytest.mark.parametrize("paso", ["desaparecio", "ya_es_el_propio"])
def test_el_destino_que_ya_no_puede_serlo_se_rechaza_con_un_mensaje(client, c, paso):
    norte = crear_obra("Torre Norte")
    destino = almacenes.de(norte)
    cemento = c.fresnos.insumo(CEMENTO)
    client.force_login(c.fresnos.almacenista)
    abierto = envio_al_abrir(client, _enviar_url(c.fresnos)) | {
        "destino": str(destino.pk),
        f"cantidad-{cemento.pk}": "8",
    }
    if paso == "desaparecio":
        almacenes.conectar(c.admin, norte, c.almacen)
    else:  # el almacén que se eligió ahora surte también a Los Fresnos
        compartir(norte, c.fresnos.obra)

    respuesta = client.post(_enviar_url(c.fresnos), abierto)

    assert respuesta.status_code == 200
    assert "Ese almacén ya no puede ser el destino" in _error_del_destino(respuesta)
    assert not Traspaso.objects.exists()


@pytest.mark.parametrize("paso", ["desaparecio", "ya_es_el_propio", "cambio_de_obras"])
def test_enviar_revisa_que_el_destino_siga_siendo_el_que_se_eligio(c, paso):
    """El destino como lo leyó la pantalla, ya cambiado cuando se envía."""
    norte = crear_obra("Torre Norte")
    destino = almacenes.de(norte)
    if paso == "desaparecio":
        almacenes.conectar(c.admin, norte, c.almacen)
        dice = "ya no existe: se quedó sin obras"
    elif paso == "ya_es_el_propio":
        compartir(norte, c.fresnos.obra)
        dice = "no a otra obra del mismo"
    else:
        compartir(norte, crear_obra("Torre Sur"))
        dice = "ahora surte a Torre Norte y Torre Sur"

    with pytest.raises(traspasos.TraspasoRechazado, match=dice):
        traspasos.enviar(
            c.fresnos.almacenista,
            c.fresnos.obra,
            destino,
            [traspasos.PorEnviar(c.fresnos.insumo(CEMENTO), D("8"))],
            surtia={norte.pk},
        )

    assert not Traspaso.objects.exists()


def test_una_pagina_de_antes_que_manda_el_numero_de_la_obra_pide_elegir_otra_vez(client, c):
    """Antes el destino viajaba como obra: su número puede ser el de otro almacén."""
    cemento = c.etapa_1.insumo(CEMENTO)
    client.force_login(c.etapa_1.almacenista)
    ajeno = almacenes.de(c.fresnos.obra)

    respuesta = _manda(client, c.etapa_1, cemento, "5", ajeno.pk, destinos="")

    assert _error_del_destino(respuesta) == "Elige el almacén de destino."
    assert "selected" not in elemento(respuesta.text, "[data-destino]").replace(
        '<option value="" selected>', ""
    )
    assert not Traspaso.objects.exists()


@pytest.mark.parametrize("destinos", ["x", "9999999999999999999999:1", "²:3", "1:²", ":", "1:-"])
def test_lo_que_no_se_lee_de_los_destinos_no_es_un_error(client, c, destinos):
    client.force_login(c.etapa_1.almacenista)

    respuesta = _manda(client, c.etapa_1, c.etapa_1.insumo(CEMENTO), "5", "1", destinos=destinos)

    assert respuesta.status_code == 200
    assert _error_del_destino(respuesta) == "Elige el almacén de destino."


@pytest.mark.parametrize("con_el_cero", [{"destino"}, {"destinos"}, {"destino", "destinos"}])
def test_el_numero_del_almacen_con_un_cero_delante_es_el_mismo_almacen(client, c, con_el_cero):
    """La página nunca lo manda así. Leído como otro, el envío daba un error al buscar qué obras
    surtía."""
    suyo = almacenes.de(c.fresnos.obra)
    escrito = {
        campo: f"{'0' * (campo in con_el_cero)}{suyo.pk}" for campo in ("destino", "destinos")
    }
    client.force_login(c.etapa_1.almacenista)

    respuesta = _manda(
        client,
        c.etapa_1,
        c.etapa_1.insumo(CEMENTO),
        "5",
        escrito["destino"],
        destinos=f"{escrito['destinos']}:{c.fresnos.obra.pk}",
    )

    traspaso = Traspaso.objects.get()
    assert mensajes(respuesta.text) == [f"{traspaso} enviado a Los Fresnos."]
    assert traspaso.destino == suyo


# ───── Quién envía, recibe y ve ─────


def test_tomas_recibe_en_cumbres_lo_que_mando_los_fresnos_y_quien_edita_en_los_fresnos_no(
    client, c, tomas
):
    traspaso = _envia(c.fresnos, c.etapa_1, CEMENTO, "8")
    (renglon,) = traspaso.renglones.all()
    recibido = {f"recibida-{renglon.pk}": "8"}
    client.force_login(c.fresnos.almacenista)
    assert client.get(_recibir_url(traspaso)).status_code == 403
    assert client.post(_recibir_url(traspaso), recibido).status_code == 403
    # Control: el mismo sí lo ve, sin el botón de recibir.
    suya = client.get(_traspaso_url(traspaso))
    assert suya.status_code == 200
    assert "/recibir/" not in elemento(suya.text, "#contenido")

    client.force_login(tomas)
    vista = client.get(_traspaso_url(traspaso)).text
    assert f'href="{_recibir_url(traspaso, c.etapa_2)}"' in elemento(vista, "#contenido")
    respuesta = client.post(_recibir_url(traspaso), recibido, follow=True)

    assert mensajes(respuesta.text) == [f"{traspaso} recibido en Cumbres."]
    assert respuesta.redirect_chain == [(_traspaso_url(traspaso, c.etapa_2), 302)]
    traspaso.refresh_from_db()
    assert traspaso.recibido_por == tomas
    assert _saldo(c.etapa_1)[0] == D("128")


def test_tomas_envia_desde_etapa_2_lo_que_compro_etapa_1_y_desde_etapa_1_no(client, c):
    """Aquí el cemento lo compró solo Etapa 1, y Etapa 2 ni tiene la clave de la cal."""
    cal = _insumo(c.etapa_1.obra, "MAT-CAL", "ton")
    c.etapa_1.entra("MAT-CAL", "9", costo="2000")
    tomas = c.con("tomas", c.etapa_2, Accion.EDITAR_ALMACEN)
    suyo = almacenes.de(c.fresnos.obra)
    client.force_login(tomas)
    abierto = envio_al_abrir(client, _enviar_url(c.etapa_2)) | {"destino": str(suyo.pk)}

    assert client.get(_enviar_url(c.etapa_1)).status_code == 403
    datos = abierto | {f"cantidad-{cal.pk}": "2"}
    assert client.post(_enviar_url(c.etapa_1), datos).status_code == 403
    assert not Traspaso.objects.exists()

    cemento = c.etapa_2.insumo(CEMENTO)
    datos |= {f"cantidad-{cemento.pk}": "100"}
    respuesta = client.post(_enviar_url(c.etapa_2), datos, follow=True)

    traspaso = Traspaso.objects.get()
    assert respuesta.redirect_chain == [(_traspaso_url(traspaso, c.etapa_2), 302)]
    assert {r.insumo.clave: r.enviada for r in traspaso.renglones.all()} == {
        "MAT-CAL": D("2"),
        CEMENTO: D("100"),
    }
    assert libro.existencia(cal) == D("7")
    assert _saldo(c.etapa_1) == (D("20"), D("205"))


def test_desde_etapa_2_se_envia_en_la_unidad_de_compra_del_insumo_de_etapa_1(client, c, tomas):
    cal = _insumo(c.etapa_1.obra, "MAT-CAL", "ton")
    c.etapa_1.entra("MAT-CAL", "9", costo="2000")
    saco = unidades.definir(c.etapa_1.almacenista, cal, "saco", D("0.025"))
    client.force_login(tomas)
    pagina = client.get(_enviar_url(c.etapa_2)).text
    assert (str(saco.pk), "1 saco = 0.025 ton") in opciones(
        elemento(pagina, "[data-enviar-una-vez]")
    )

    suyo = almacenes.de(c.fresnos.obra)
    _manda(client, c.etapa_2, cal, "40", suyo.pk, **{f"unidad-{cal.pk}": str(saco.pk)})

    renglon = Traspaso.objects.get().renglones.get()
    assert (renglon.enviada, renglon.nombre_de_unidad) == (D("40"), "saco")
    assert libro.existencia(cal) == D("8")
    assert Insumo.objects.filter(obra=c.etapa_2.obra, clave="MAT-CAL").count() == 0


def test_junto_al_destino_se_leen_las_obras_que_surte_cada_almacen_comun(client, c):
    c.almacen.nombre = "Cumbres <b>1</b>"
    c.almacen.save()
    crear_obra("Alameda")
    client.force_login(c.fresnos.almacenista)

    def junto_al_destino(pagina) -> list[str]:
        destino = elemento(pagina, "[data-destino]")
        assert 'aria-describedby="id_destino_helptext"' in destino
        return [texto(uno) for uno in elementos(destino, "[data-surte]")]

    pagina = client.get(_enviar_url(c.fresnos)).text
    con_sus_obras = "Cumbres <b>1</b>: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
    assert "&lt;b&gt;1" in elemento(pagina, "[data-destino]")
    assert [html.unescape(uno) for uno in junto_al_destino(pagina)] == [con_sus_obras]
    assert _destinos(client, c.fresnos)[0] == "Alameda"
    # Desde Cumbres ningún otro surte a varias: la pantalla es la de siempre.
    client.force_login(c.etapa_1.almacenista)
    assert "helptext" not in elemento(client.get(_enviar_url(c.etapa_1)).text, "[data-destino]")


def test_desde_un_almacen_comun_se_envia_a_otro_almacen_y_se_dice_por_que_falta_la_otra_etapa(
    client, c
):
    def rotulos(de):
        client.force_login(de.almacenista)
        lista = client.get(reverse("almacen:traspasos", args=[de.obra.pk])).text
        pagina = client.get(_enviar_url(de)).text
        return (
            texto(elemento(lista, "[data-enviar-un-traspaso]")),
            re.search(r"<title>\s*(.*?) · ", pagina)[1],
            re.search(r'aria-current="page">(.*?)<', elemento(pagina, "[data-migas]"))[1],
            re.search(r"<h1>(.*?)</h1>", elemento(pagina, "#contenido"))[1],
            [texto(uno) for uno in elementos(pagina, "[data-sin-traspaso]")],
        )

    assert rotulos(c.etapa_1) == (
        *["Enviar a otro almacén"] * 4,
        ["Cumbres surte a Cumbres Etapa 1 y Cumbres Etapa 2: entre ellas no hace falta traspaso."],
    )
    assert rotulos(c.fresnos) == (*["Enviar a otra obra"] * 4, [])


@pytest.mark.parametrize("comun", ["el_destino", "el_origen", "ninguno"])
def test_al_recibir_se_dice_quien_lo_vera_por_almacen_si_alguno_es_comun(client, c, comun):
    norte = obra_con_almacen("Torre Norte")
    de, a = {
        "el_destino": (c.fresnos, c.etapa_1),
        "el_origen": (c.etapa_1, c.fresnos),
        "ninguno": (c.fresnos, norte),
    }[comun]
    traspaso = _envia(de, a, CEMENTO, "8")
    client.force_login(a.almacenista)

    pagina = client.get(_recibir_url(traspaso)).text

    explica = texto(elemento(pagina, "[data-lo-que-falte]"))
    ayuda = texto(elemento(pagina, "#id_nota_helptext"))
    if comun == "ninguno":
        assert "a la vista de las dos obras" in explica and "en la obra que lo envió" in explica
        assert "las dos obras y quien autoriza ajustes en la que envió" in ayuda
    else:
        assert "a la vista de los dos almacenes" in explica
        assert "en el almacén que lo envió" in explica
        assert "los dos almacenes y quien autoriza ajustes en el que envió" in ayuda
        assert "obra" not in explica + ayuda


def test_la_lista_de_quien_no_comparte_dice_obra_y_almacen_si_alguno_es_comun(client, c):
    norte = obra_con_almacen("Torre Norte")
    _envia(c.fresnos, norte, CEMENTO, "2")

    def encabezados(de):
        client.force_login(de.almacenista)
        pagina = client.get(reverse("almacen:traspasos", args=[de.obra.pk])).text
        return columnas(elemento(pagina, "#contenido"))[1]

    assert encabezados(c.fresnos) == encabezados(norte) == "Obra"
    _envia(c.fresnos, c.etapa_1, CEMENTO, "2")
    assert encabezados(c.fresnos) == encabezados(c.etapa_1) == "Almacén"
    assert encabezados(norte) == "Obra"


def test_la_lista_y_el_envio_se_rotulan_con_el_almacen_comun(client, c):
    _envia(c.fresnos, c.etapa_1, CEMENTO, "8")
    client.force_login(c.etapa_2.almacenista)
    lista = client.get(reverse("almacen:traspasos", args=[c.etapa_2.obra.pk])).text
    assert texto(elemento(lista, "[data-almacen]")) == "Almacén Cumbres"
    assert "Almacén" in columnas(elemento(lista, "#contenido"))
    enviar = client.get(_enviar_url(c.etapa_2)).text
    assert "Sale del almacén Cumbres al enviarlo" in texto(elemento(enviar, "[data-almacen]"))

    client.force_login(c.fresnos.almacenista)
    lista = client.get(reverse("almacen:traspasos", args=[c.fresnos.obra.pk])).text
    assert texto(elemento(lista, "[data-almacen]")) == "Almacén de Los Fresnos"


def test_el_traspaso_en_camino_sale_en_la_lista_de_las_dos_etapas(client, c):
    traspaso = _envia(c.fresnos, c.etapa_1, CEMENTO, "8")
    otro = _envia(c.etapa_2, c.fresnos, ARENA, "3")

    def en_la_lista(de) -> list[str]:
        client.force_login(de.almacenista)
        pagina = client.get(reverse("almacen:traspasos", args=[de.obra.pk])).text
        filas = {t: elemento(pagina, f'[data-traspaso="{t.pk}"]') for t in (traspaso, otro)}
        for t, fila in filas.items():
            assert f'href="{_traspaso_url(t, de)}"' in html.unescape(fila)
        return [texto(fila) for fila in filas.values()]

    for etapa in (c.etapa_1, c.etapa_2):
        entra, sale = en_la_lista(etapa)
        assert "De Los Fresnos" in entra
        assert "ya salió de Los Fresnos y aún no se recibe en Cumbres" in entra
        assert "A Los Fresnos" in sale
    sale, entra = en_la_lista(c.fresnos)
    assert "A Cumbres" in sale and "De Cumbres" in entra
    # Control: una obra que no es de ninguno de los dos no los lista.
    norte = obra_con_almacen("Torre Norte")
    client.force_login(norte.almacenista)
    pagina = client.get(reverse("almacen:traspasos", args=[norte.obra.pk])).text
    assert elementos(pagina, "[data-traspaso]") == []


def test_quien_solo_tiene_rol_en_una_obra_de_ninguno_de_los_dos_no_lo_ve(client, c, tomas):
    norte = obra_con_almacen("Torre Norte")
    traspaso = _envia(c.fresnos, c.etapa_1, CEMENTO, "8")
    client.force_login(norte.almacenista)
    assert client.get(_traspaso_url(traspaso)).status_code == 403
    assert client.get(_traspaso_url(traspaso, norte)).status_code == 403
    client.force_login(tomas)
    # Pedida una donde no puede, se pinta desde la suya.
    for desde in (None, c.etapa_2, c.etapa_1, norte):
        vista = client.get(_traspaso_url(traspaso, desde))
        assert vista.status_code == 200
        assert vista.context["obra"] == c.etapa_2.obra
        ligas = elemento(vista.text, "#contenido")
        assert reverse("almacen:traspasos", args=[c.etapa_2.obra.pk]) in ligas
        assert reverse("almacen:traspasos", args=[c.etapa_1.obra.pk]) not in ligas


def test_ve_los_importes_quien_ve_costos_en_alguna_obra_de_los_dos_almacenes(client, c, tomas):
    norte = obra_con_almacen("Torre Norte")
    traspaso = _envia(c.fresnos, c.etapa_1, CEMENTO, "8")

    def costo(quien):
        client.force_login(quien)
        vista = client.get(_traspaso_url(traspaso, c.etapa_2)).text
        return [texto(celda) for celda in elementos(vista, "[data-costo-promedio]")]

    en_etapa_1 = c.con("lupe", c.etapa_1, Accion.VER_COSTOS)
    con_rol(c.admin, en_etapa_1, c.etapa_2.obra, Accion.VER_ALMACEN)
    ajena = c.con("nora", norte, Accion.VER_COSTOS)
    con_rol(c.admin, ajena, c.etapa_2.obra, Accion.VER_ALMACEN)

    assert costo(en_etapa_1) == ["$190.00 / bulto en Los Fresnos"]
    assert costo(ajena) == costo(tomas) == []


# ───── Lo que llega ─────


def test_ocho_de_los_fresnos_entran_a_lo_comun_y_el_consumo_no_cambia(c):
    antes = {de.obra: libro.consumo(de.obra) for de in (c.etapa_1, c.etapa_2)}
    traspaso = _envia(c.fresnos, c.etapa_1, CEMENTO, "8")
    assert _saldo(c.etapa_1) == _saldo(c.etapa_2) == (D("120"), D("205"))

    _recibe(traspaso, c.etapa_2.almacenista, "8")

    assert _saldo(c.etapa_1) == _saldo(c.etapa_2) == (D("128"), D("204.0625"))
    assert _saldo(c.fresnos) == (D("7"), D("190"))
    assert {de.obra: libro.consumo(de.obra) for de in (c.etapa_1, c.etapa_2)} == antes
    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.salida.obra is None and renglon.entrada.obra is None


def test_si_llegan_ocho_de_diez_avisa_a_los_fresnos_y_no_a_cumbres(c, tomas):
    vera = c.con("vera", c.fresnos, Accion.AUTORIZAR_AJUSTES, Accion.VER_ALMACEN)
    traspaso = _envia(c.fresnos, c.etapa_1, CEMENTO, "10")
    with pytest.raises(traspasos.TraspasoRechazado, match="Escribe por qué llegó menos"):
        _recibe(traspaso, tomas, "8")

    _recibe(traspaso, tomas, "8", nota="Se mojaron 2 bultos")

    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.faltante == D("2")
    assert avisos_de(vera) == [
        (
            f"tomas recibió el {traspaso} en Cumbres con faltante en 1 renglón: "
            "Se mojaron 2 bultos",
            _traspaso_url(traspaso, c.fresnos),
        )
    ]
    assert avisos_de(c.raul) == avisos_de(c.rosa) == []
    assert Aviso.objects.get().obra == c.fresnos.obra


def test_si_llegan_nueve_de_diez_a_quien_autoriza_en_las_dos_etapas_le_llega_un_solo_aviso(c):
    for quien in (c.raul, c.rosa):
        con_rol(c.admin, quien, c.etapa_2.obra, Accion.VER_ALMACEN)
    traspaso = _envia(c.etapa_1, c.fresnos, CEMENTO, "10")

    _recibe(traspaso, c.fresnos.almacenista, "9", nota="Uno roto")

    (raul,) = avisos_de(c.raul)
    assert raul[0].endswith(
        f"recibió el {traspaso} en Los Fresnos con faltante en 1 renglón: Uno roto"
    )
    assert avisos_de(c.rosa) == [(raul[0], _traspaso_url(traspaso, c.etapa_2))]


def test_a_quien_autoriza_en_una_etapa_y_abre_el_traspaso_desde_la_otra_le_llega_con_su_liga(c):
    vera = c.con("vera", c.etapa_1, Accion.AUTORIZAR_AJUSTES)
    con_rol(c.admin, vera, c.etapa_2.obra, Accion.VER_ALMACEN)
    traspaso = _envia(c.etapa_1, c.fresnos, CEMENTO, "10")

    _recibe(traspaso, c.fresnos.almacenista, "9", nota="Uno roto")

    ((_, liga),) = avisos_de(vera)
    assert liga == _traspaso_url(traspaso, c.etapa_2)


# ───── El insumo en el destino ─────


def test_la_varilla_en_ton_en_etapa_2_rechaza_la_que_va_en_kg_aunque_etapa_1_no_la_tenga(client, c):
    varilla = _insumo(c.fresnos.obra, VARILLA, "KG")
    _insumo(c.etapa_2.obra, VARILLA, "TON")
    arena = c.fresnos.entra(ARENA, "6", costo="310")
    c.fresnos.entra(VARILLA, "500", costo="22")
    client.force_login(c.fresnos.almacenista)

    respuesta = _manda(client, c.fresnos, varilla, "100", c.almacen.pk)

    dice = f"la clave {VARILLA} en Cumbres Etapa 2 está en TON y aquí en KG"
    assert dice in _error_del_envio(respuesta)
    assert not Traspaso.objects.exists()
    assert libro.existencia(varilla) == D("500")
    assert not Insumo.objects.filter(obra=c.etapa_1.obra, clave=VARILLA).exists()
    # Control: la arena, en m3 en los dos lados, sí sale.
    _manda(client, c.fresnos, arena, "2", c.almacen.pk)
    assert Traspaso.objects.get().renglones.get().insumo == arena


def test_si_otra_obra_del_origen_tiene_la_clave_en_otra_unidad_se_rechaza(client, c):
    """No pasa por conectar ni por publicar, que lo impiden."""
    etapa_3 = crear_obra("Cumbres Etapa 3")
    compartir(c.etapa_1.obra, etapa_3)
    en_ton = _insumo(etapa_3, CEMENTO, "ton")
    cemento, suyo = c.etapa_1.insumo(CEMENTO), almacenes.de(c.fresnos.obra)
    client.force_login(c.etapa_1.almacenista)

    respuesta = _manda(client, c.etapa_1, cemento, "5", suyo.pk)

    assert _error_del_envio(respuesta) == (
        f"{cemento.descripcion}: la clave {CEMENTO} está en ton en Cumbres Etapa 3 y en bulto en "
        "Cumbres Etapa 1; no se puede traspasar."
    )
    assert not Traspaso.objects.exists()
    assert _saldo(c.etapa_1) == (D("120"), D("205"))
    # Control: en la misma unidad, escrita de otro modo, sale.
    en_ton.unidad = "BULTO."
    en_ton.save()
    _manda(client, c.etapa_1, cemento, "5", suyo.pk)
    assert Traspaso.objects.get().destino == suyo


def test_el_tabique_solo_del_presupuesto_de_etapa_1_no_se_senala_y_la_teja_si(client):
    etapa_1 = obra_con_almacen("Cumbres Etapa 1", con_tabique_en_la_explosion())
    etapa_2 = obra_con_almacen("Cumbres Etapa 2")
    fresnos = obra_con_almacen("Los Fresnos")
    almacen = compartir(etapa_2.obra, etapa_1.obra)
    almacen.nombre = "Cumbres"
    almacen.save()
    tabique = _insumo(fresnos.obra, TABIQUE, "pza")
    teja = _insumo(fresnos.obra, TEJA, "pza")
    for clave in (TABIQUE, TEJA):
        fresnos.entra(clave, "100", costo="6")
    traspaso = traspasos.enviar(
        fresnos.almacenista,
        fresnos.obra,
        etapa_2.obra,
        [traspasos.PorEnviar(tabique, D("40")), traspasos.PorEnviar(teja, D("30"))],
    )
    de_la_teja = traspaso.renglones.get(insumo=teja)
    traspasos.recibir(
        etapa_2.almacenista, traspaso, {r: r.enviada for r in traspaso.renglones.all()}
    )

    assert traspasos.fuera_de_presupuestos(traspaso) == {de_la_teja.pk}
    client.force_login(etapa_2.almacenista)
    vista = client.get(_traspaso_url(traspaso)).text
    (senalado,) = elementos(vista, "[data-fuera-de-presupuestos]")
    assert texto_corrido(senalado) == (
        "No está en los presupuestos de ninguna obra de Cumbres: se recibe igual, como insumo "
        "fuera de presupuesto."
    )
    assert de_la_teja.insumo_destino.clave == TEJA


def test_el_tabique_que_presupuesta_etapa_2_no_se_senala_aunque_lo_haya_movido_etapa_1():
    """Ni la primera de las obras del destino ni la del insumo del renglón lo presupuestan."""
    etapa_1 = obra_con_almacen("Cumbres Etapa 1")
    etapa_2 = obra_con_almacen("Cumbres Etapa 2", con_tabique_en_la_explosion())
    fresnos = obra_con_almacen("Los Fresnos")
    compartir(etapa_1.obra, etapa_2.obra)
    tabique, teja = (_insumo(fresnos.obra, clave, "pza") for clave in (TABIQUE, TEJA))
    for clave in (TABIQUE, TEJA):
        fresnos.entra(clave, "100", costo="6")
    _insumo(etapa_1.obra, TABIQUE, "pza")
    etapa_1.entra(TABIQUE, "5", costo="6")

    traspaso = traspasos.enviar(
        fresnos.almacenista,
        fresnos.obra,
        etapa_1.obra,
        [traspasos.PorEnviar(tabique, D("40")), traspasos.PorEnviar(teja, D("30"))],
    )

    del_tabique, de_la_teja = (traspaso.renglones.get(insumo=i) for i in (tabique, teja))
    assert del_tabique.insumo_destino.obra == etapa_1.obra
    assert traspasos.fuera_de_presupuestos(traspaso) == {de_la_teja.pk}


def test_el_renglon_apunta_al_insumo_de_la_obra_que_movio_la_clave(c):
    """Las dos lo tienen y solo la segunda lo recibió: la primera no queda amarrada."""
    norte, sur = obra_con_almacen("Torre Norte"), obra_con_almacen("Torre Sur")
    compartir(norte.obra, sur.obra)
    sur.entra(CEMENTO, "3")
    assert norte.insumo(CEMENTO).pk < sur.insumo(CEMENTO).pk

    traspaso = _envia(c.fresnos, norte, CEMENTO, "8")

    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.insumo_destino.obra == sur.obra
    assert almacenes.con_historia([norte.obra.pk, sur.obra.pk]) == {sur.obra.pk}


def test_la_clave_que_nadie_tiene_se_da_de_alta_en_la_obra_con_historia(c):
    """La obra que se acaba de conectar no queda amarrada por lo que no movió."""
    norte, sur = crear_obra("Torre Norte"), obra_con_almacen("Torre Sur")
    compartir(norte, sur.obra)
    sur.entra(CEMENTO, "1")
    teja = _con_teja(c)

    traspaso = traspasos.enviar(
        c.fresnos.almacenista, c.fresnos.obra, norte, [traspasos.PorEnviar(teja, D("30"))]
    )

    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.insumo_destino.obra == sur.obra
    assert almacenes.con_historia([norte.pk, sur.obra.pk]) == {sur.obra.pk}


def test_sin_ninguna_con_historia_se_da_de_alta_en_la_primera(c):
    norte, sur = crear_obra("Torre Norte"), crear_obra("Torre Sur")
    compartir(sur, norte)
    teja = _con_teja(c)

    traspaso = traspasos.enviar(
        c.fresnos.almacenista, c.fresnos.obra, sur, [traspasos.PorEnviar(teja, D("30"))]
    )

    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.insumo_destino.obra == norte
    assert almacenes.con_historia([norte.pk, sur.pk]) == {norte.pk}


def test_el_traspaso_que_da_de_alta_la_clave_es_historia_de_la_obra_del_insumo(c):
    norte = crear_obra("Torre Norte")
    assert almacenes.con_historia([norte.pk]) == set()

    traspasos.enviar(
        c.fresnos.almacenista, c.fresnos.obra, norte, [traspasos.PorEnviar(_con_teja(c), D("30"))]
    )

    assert almacenes.con_historia([norte.pk]) == {norte.pk}


def _con_teja(c) -> Insumo:
    _insumo(c.fresnos.obra, TEJA, "pza")
    return c.fresnos.entra(TEJA, "100", costo="6")


# ───── Desde una obra que todavía no tiene almacén ─────


def test_la_obra_sin_almacen_no_envia_mas_de_lo_que_hay_ni_lo_de_otra_obra(c):
    """La que dio de alta la versión anterior mientras se despliega la de los almacenes."""
    nacen_sin_almacen("Torre Norte", "Torre Sur")
    norte, sur = (Obra.objects.get(nombre=nombre) for nombre in ("Torre Norte", "Torre Sur"))
    suyo, ajeno = (_insumo(obra, CEMENTO, "bulto") for obra in (norte, sur))

    def envia(insumo, cantidad):
        renglon = traspasos.PorEnviar(insumo, D(cantidad))
        return traspasos.enviar(c.admin, norte, c.fresnos.obra, [renglon])

    with pytest.raises(libro.MovimientoRechazado, match="Sale más de la existencia: hay 0"):
        envia(suyo, "1")
    with pytest.raises(traspasos.TraspasoRechazado, match="no es de Torre Norte"):
        envia(ajeno, "1")
    assert not Traspaso.objects.exists()
    # Control: con existencia, el suyo sí sale.
    entra(suyo, "3", c.admin)
    assert envia(suyo, "1").origen == almacenes.de(norte)


# ───── La obra que lo envió no cambia de almacén mientras va en camino ─────


def test_la_obra_que_envio_no_se_separa_hasta_que_se_reciba_y_se_entera_del_faltante(client, c):
    """Etapa 3 envía el cemento de otra etapa, sin tener la clave: no es historia suya."""
    etapa_3 = crear_obra("Cumbres Etapa 3")
    compartir(c.etapa_1.obra, etapa_3)
    ivan = con_rol(c.admin, crear_usuario("ivan"), etapa_3, Accion.EDITAR_ALMACEN)
    con_rol(c.admin, ivan, etapa_3, Accion.AUTORIZAR_AJUSTES)
    renglon = traspasos.PorEnviar(c.etapa_1.insumo(CEMENTO), D("4"))
    traspaso = traspasos.enviar(ivan, etapa_3, c.fresnos.obra, [renglon])
    motivo = (
        f"{etapa_3} envió el {traspaso}, que sigue en tránsito: no cambia de almacén hasta que se "
        "reciba."
    )

    def impedimentos():
        return {m.obra: m.impedimentos for m in almacenes.por_separar(c.almacen)}[etapa_3]

    assert almacenes.con_historia([etapa_3.pk]) == set()
    assert impedimentos() == [motivo]
    with pytest.raises(almacenes.AlmacenRechazado, match="sigue en tránsito"):
        almacenes.separar(c.admin, etapa_3, c.almacen)
    with pytest.raises(almacenes.AlmacenRechazado, match="sigue en tránsito"):
        almacenes.conectar(c.admin, etapa_3, almacenes.de(crear_obra("Torre Norte")))
    client.force_login(ivan)
    assert client.get(_traspaso_url(traspaso)).status_code == 200

    _recibe(traspaso, c.fresnos.almacenista, "3", nota="Uno roto")

    ((aviso, _),) = avisos_de(ivan)
    assert aviso.endswith("con faltante en 1 renglón: Uno roto")
    # Control: ya recibido, sí se separa.
    assert impedimentos() == []
    assert almacenes.separar(c.admin, etapa_3, c.almacen) is not None


# ───── Los de antes de compartir ─────


def test_el_ya_recibido_en_etapa_1_se_lee_igual_despues_de_conectar_etapa_2(client):
    etapa_1, fresnos = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Los Fresnos")
    c = SimpleNamespace(etapa_1=etapa_1, fresnos=fresnos)
    fresnos.entra(CEMENTO, "15", costo="190")
    traspaso = _envia(c.fresnos, c.etapa_1, CEMENTO, "10")
    _recibe(traspaso, etapa_1.almacenista, "8", nota="Se mojaron 2 bultos")

    def leido():
        t = Traspaso.objects.get()
        (r,) = traspasos.renglones(t)
        return (
            (r.enviada, r.recibida, r.faltante, r.salida.costo_unitario, r.entrada.costo_unitario),
            (t.enviado_en, t.enviado_por, t.recibido_en, t.recibido_por, t.nota_de_recepcion),
            (r.insumo, r.insumo_destino),
        )

    def en_pantalla(quien):
        client.force_login(quien)
        vista = client.get(_traspaso_url(traspaso))
        assert vista.status_code == 200
        return [texto(fila) for fila in elementos(vista.text, "[data-renglon]")]

    antes, fila = leido(), en_pantalla(etapa_1.almacenista)
    assert antes[0] == (D("10"), D("8"), D("2"), D("190"), D("190"))
    assert fila
    otra = crear_obra("Cumbres Etapa 2")
    assert almacenes.conectar(crear_administrador(), otra, almacenes.de(etapa_1.obra)) is True

    assert leido() == antes
    assert en_pantalla(etapa_1.almacenista) == fila
    assert Traspaso.objects.get().destino == almacenes.de(otra)
    assert list(traspasos.de_la_obra(otra)) == [traspaso]
