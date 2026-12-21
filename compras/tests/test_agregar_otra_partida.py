"""«Agregar por insumo», paso 3 (#643): «Agregar otra partida». En el encabezado de cada insumo,
las partidas de control de los lotes marcados que no salieron entre sus celdas (las que no lo
piden en su explosión o ya no tienen saldo), agrupadas por etiqueta de ubicación. Elegida una,
sus celdas se suman a las del insumo, una por lote marcado, sin sugerencia: lo que se escriba en
ellas rebasa, y el insumo pide motivo. Las reglas del cargo no cambian.

Datos: para la partida que no pide el insumo, el muro por conceptos con su cimentación
(`con_muros_de_conceptos(con_cimentacion=True)`), con «Cimentación», «MURO N1 › Malla» y «MURO N1
› Concreto» como partidas de control en sus tres lotes: la malla (MAT-MALLA, en pza) solo la pide
«MURO N1 › Malla». Para la partida sin saldo, la obra sintética (`arboleda()`): «Muros» pide 4
bulto de cemento gris por lote."""

import re
from decimal import Decimal as D
from html import unescape
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from almacen import unidades
from compras import requisiciones
from compras.tests.utiles import arboleda
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CONCRETO,
    MALLA,
    cimentacion_del_edificio,
    con_muros_de_conceptos,
    concepto_del_muro,
    modificado_en_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

# Los nombres de las partidas de los conceptos del muro (los casos del ticket las abrevian).
MALLA_N1 = "MURO N1 › Malla electrosoldada en muro"
CONCRETO_N1 = "MURO N1 › Concreto en muro"


class _Muros:
    """La obra del muro por conceptos, con sus partidas por (nombre, edificio)."""

    def __init__(self):
        contenido = con_muros_de_conceptos(3, con_cimentacion=True)
        self.g = arboleda(contenido=contenido, con_partidas=False)
        control = get_user_model().objects.get(username="control")  # el de `arboleda`
        presupuesto = self.g.presupuesto
        del_1 = [cimentacion_del_edificio(1)] + [
            concepto_del_muro(1, 1, cual) for cual in (MALLA, CONCRETO)
        ]
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, r) for r in del_1])
        self._partidas = {(p.nombre, p.lote.nombre): p for p in vigente.partidas(presupuesto)}

    def partida(self, nombre: str, edificio: int):
        return self._partidas[(nombre, f"Entrega de Edificio {edificio}")]

    def lotes(self, *edificios):
        return [self.partida("Cimentación", n).lote for n in edificios]


@pytest.fixture
def m():
    return _Muros()


@pytest.fixture
def g():
    return arboleda()


def _url(requisicion, insumos, lotes, **mas) -> str:
    datos = {
        "insumo": [i.pk for i in insumos],
        "lote": [lote.pk for lote in lotes],
        "cantidades": "1",
        **mas,
    }
    return (
        f"{reverse('compras:agregar_por_insumo', args=[requisicion.pk])}?"
        f"{urlencode(datos, doseq=True)}"
    )


def _campo(insumo, partida) -> str:
    return f"q-{insumo.pk}-{partida.pk}"


def _otra(insumo, partida) -> str:
    """El valor que elige una partida en «Agregar otra partida»."""
    return f"{insumo.pk}-{partida.pk}"


def _de_insumo(html: str, insumo) -> str:
    return elemento(html, f"[data-de-insumo={insumo.pk}]")


def _celdas(html: str, insumo) -> set[int]:
    return {
        int(pk) for pk in re.findall(rf'data-celda="q-{insumo.pk}-(\d+)"', _de_insumo(html, insumo))
    }


def _ofrece(html: str, insumo) -> dict[str, list[str]]:
    """Lo que ofrece «Agregar otra partida» del insumo: {grupo: [partida]}."""
    otra = elemento(_de_insumo(html, insumo), "[data-otra-partida]")
    return {
        grupo: re.findall(r'<option value="\d+-\d+">([^<]*)</option>', opciones)
        for grupo, opciones in re.findall(r'<optgroup label="([^"]*)">(.*?)</optgroup>', otra, re.S)
    }


def _sugiere(html: str, insumo, partida) -> str:
    celda = elemento(_de_insumo(html, insumo), f"[data-celda={_campo(insumo, partida)}]")
    (sugerencia,) = re.findall(r'placeholder="([^"]*)"', celda)
    return sugerencia


def _mandar(client, url, escrito: dict, **mas):
    """Manda el formulario del paso como el navegador sin JavaScript: sus celdas y sus motivos,
    vacíos salvo los de `escrito`, la unidad de cada insumo como la trae escondida, y `mas` tal
    cual (lo que se elige o se oprime)."""
    return client.post(url, _lo_que_manda(client.get(url).text, escrito) | mas, follow=True)


def _lo_que_manda(html: str, escrito: dict) -> dict:
    """Lo que manda el formulario de la pantalla `html`: sus celdas y sus motivos, con `escrito`
    en lugar de lo que traigan, y la unidad de cada insumo como la trae escondida."""
    abierto = elemento(html, "[data-captura-por-insumo]")
    campos = re.findall(r'<input[^>]*name="((?:q|motivo)-\d+(?:-\d+)?)"', abierto)
    assert set(escrito) <= set(campos), "Lo escrito va en campos que la pantalla trae"
    escondidas = dict(
        re.findall(r'<input type="hidden" name="(unidad-\d+)" value="([^"]*)"', abierto)
    )
    return escondidas | {campo: escrito.get(campo, "") for campo in campos}


def _renglones(requisicion) -> set[tuple]:
    """(clave del insumo, partida, lote, cantidad, motivo de exceso)."""
    return {
        (
            r.insumo.clave,
            r.partida.nombre,
            r.lote.nombre,
            r.cantidad.normalize(),
            r.motivo_de_exceso,
        )
        for r in requisicion.renglones.select_related("insumo", "partida", "lote__renglon")
    }


def _no_se_agrego(respuesta, borrador):
    assert respuesta.redirect_chain == []
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "Las cantidades"
    assert not borrador.renglones.exists()


# «Agregar otra partida» ofrece las partidas que no salieron y carga a ellas con motivo.


def test_la_malla_ofrece_cimentacion_y_el_concreto_y_no_su_propia_partida(client, m):
    malla = m.g.insumo("MAT-MALLA")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    client.force_login(m.g.residente)

    html = client.get(_url(borrador, [malla], m.lotes(1, 2))).text

    assert _celdas(html, malla) == {m.partida(MALLA_N1, n).pk for n in (1, 2)}
    # Por etiqueta, como «¿Para qué partida?»: el muro en «N1», la cimentación sin etiqueta.
    assert _ofrece(html, malla) == {"N1": [CONCRETO_N1], "Todo el edificio": ["Cimentación"]}


def _accion(html: str, requisicion) -> str:
    """A dónde manda el formulario del paso: la misma pantalla, con lo que diga su dirección."""
    (accion,) = re.findall(r'<form method="post" action="([^"]*)" data-captura-por-insumo', html)
    return reverse("compras:agregar_por_insumo", args=[requisicion.pk]) + unescape(accion)


def test_elegir_cimentacion_trae_sus_celdas_de_los_edificios_1_y_2_sin_sugerencia(client, m):
    malla = m.g.insumo("MAT-MALLA")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    client.force_login(m.g.residente)
    url = _url(borrador, [malla], m.lotes(1, 2))
    del_1 = m.partida("Cimentación", 1)

    respuesta = _mandar(
        client,
        url,
        {_campo(malla, m.partida(MALLA_N1, 1)): "3"},
        otra=_otra(malla, del_1),
        **{"agregar-otra": malla.pk},
    )

    # No agrega: vuelve a la pantalla con las celdas nuevas y lo escrito.
    _no_se_agrego(respuesta, borrador)
    html = respuesta.text
    cimentacion = {m.partida("Cimentación", n).pk for n in (1, 2)}
    assert _celdas(html, malla) == cimentacion | {m.partida(MALLA_N1, n).pk for n in (1, 2)}
    assert _sugiere(html, malla, del_1) == ""
    assert _sugiere(html, malla, m.partida("Cimentación", 2)) == ""
    # Control: la de la malla sí sugiere lo que le falta.
    assert _sugiere(html, malla, m.partida(MALLA_N1, 1)) == "100"
    assert 'value="3"' in elemento(
        _de_insumo(html, malla), f"[data-celda={_campo(malla, m.partida(MALLA_N1, 1))}]"
    )
    # Ya no la ofrece; el concreto sigue.
    assert _ofrece(html, malla) == {"N1": [CONCRETO_N1]}
    # Se ve la malla en el lote de la primera celda nueva, y ahí sigue al agregar.
    visibles = [
        re.match(r'<tbody data-si-lote="([^"]*)"', tbody)[1]
        for tbody in elementos(_de_insumo(html, malla), "[data-si-lote]")
        if not re.match(r"<[^>]*\bhidden\b", tbody)
    ]
    assert visibles == [str(del_1.lote_id)]
    accion = parse_qs(urlsplit(_accion(html, borrador)).query)
    assert (accion["ver"], accion["en"]) == ([str(malla.pk)], [str(del_1.lote_id)])
    # El formulario sigue cargándola: lo que se agregue después la trae.
    assert accion["otra"] == [_otra(malla, del_1)]


def test_5_pza_en_cimentacion_del_edificio_1_con_motivo_se_agregan_ahi(client, m):
    """Elegida «Cimentación» con «Agregar», se escribe y se agrega desde la misma pantalla."""
    malla = m.g.insumo("MAT-MALLA")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    client.force_login(m.g.residente)
    del_1 = m.partida("Cimentación", 1)
    elegida = _mandar(
        client,
        _url(borrador, [malla], m.lotes(1, 2)),
        {},
        otra=_otra(malla, del_1),
        **{"agregar-otra": malla.pk},
    )

    respuesta = _mandar(
        client,
        _accion(elegida.text, borrador),
        {_campo(malla, del_1): "5", f"motivo-{malla.pk}": "Para el firme"},
    )

    assert mensajes(respuesta.text) == ["Malla 6x6 agregado."]
    assert _renglones(borrador) == {
        ("MAT-MALLA", "Cimentación", "Entrega de Edificio 1", D("5"), "Para el firme")
    }


def test_en_caja_la_partida_agregada_se_captura_y_se_agrega_en_caja(client, m):
    """La malla en caja de 10 pza (#642): «Agregar» conserva la unidad y lo escrito, la celda nueva
    va en caja, cuánto rebasa lo dice en caja y el renglón queda en caja."""
    malla = m.g.insumo("MAT-MALLA")
    caja = unidades.definir(m.g.compras, malla, "caja", D("10"))
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    client.force_login(m.g.residente)
    url = _url(borrador, [malla], m.lotes(1, 2))
    del_1 = m.partida("Cimentación", 1)
    de_la_malla = _campo(malla, m.partida(MALLA_N1, 1))

    # La caja se eligió en la página (con JavaScript): llega en el envío, no en la dirección.
    elegida = _mandar(
        client,
        url,
        {de_la_malla: "3"},
        otra=_otra(malla, del_1),
        **{f"unidad-{malla.pk}": str(caja.pk), "agregar-otra": malla.pk},
    )

    html = elegida.text
    celda = elemento(_de_insumo(html, malla), f"[data-celda={_campo(malla, del_1)}]")
    assert texto(elemento(celda, "[data-unidad-del-campo]")) == "caja"
    assert re.search(rf'<input type="hidden" name="unidad-{malla.pk}" value="{caja.pk}"', html), (
        "Lo escrito sigue en caja"
    )
    assert 'value="3"' in elemento(_de_insumo(html, malla), f"[data-celda={de_la_malla}]")

    # Lo que sigue se manda desde esa pantalla, como el navegador.
    sin_motivo = client.post(
        _accion(html, borrador), _lo_que_manda(html, {_campo(malla, del_1): "0.5"}), follow=True
    )
    _no_se_agrego(sin_motivo, borrador)
    del_motivo = elemento(_de_insumo(sin_motivo.text, malla), f"[data-motivo-de={malla.pk}]")
    assert texto(elemento(del_motivo, "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 0.5 caja: escribe el motivo."
    )

    respuesta = client.post(
        _accion(html, borrador),
        _lo_que_manda(html, {_campo(malla, del_1): "0.5", f"motivo-{malla.pk}": "Para el firme"}),
        follow=True,
    )
    assert mensajes(respuesta.text) == ["Malla 6x6 agregado."]
    (renglon,) = borrador.renglones.all()
    assert (renglon.partida, renglon.cantidad, renglon.unidad_de_compra, renglon.unidad) == (
        del_1,
        D("0.5"),
        caja,
        "caja",
    )
    assert renglon.motivo_de_exceso == "Para el firme"


def test_5_pza_en_cimentacion_sin_motivo_no_se_agregan_y_lo_pide(client, m):
    malla = m.g.insumo("MAT-MALLA")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    client.force_login(m.g.residente)
    del_1 = m.partida("Cimentación", 1)
    url = _url(borrador, [malla], m.lotes(1, 2), otra=_otra(malla, del_1))

    respuesta = _mandar(client, url, {_campo(malla, del_1): "5"})

    _no_se_agrego(respuesta, borrador)
    del_motivo = elemento(_de_insumo(respuesta.text, malla), f"[data-motivo-de={malla.pk}]")
    assert texto(elemento(del_motivo, "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 5 pza: escribe el motivo."
    )
    assert 'value="5"' in elemento(
        _de_insumo(respuesta.text, malla), f"[data-celda={_campo(malla, del_1)}]"
    )
    # Escrita, la celda agregada sigue sin sugerencia (no un «0»); la de la malla sí sugiere.
    assert _sugiere(respuesta.text, malla, del_1) == ""
    assert _sugiere(respuesta.text, malla, m.partida(MALLA_N1, 1)) == "100"


def test_muros_sin_saldo_del_edificio_1_se_ofrece_y_con_reposicion_se_agrega(client, g):
    cemento = g.insumo("MAT-CEM")
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], cemento, D("4"))
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lotes = [g.muros(n).lote for n in (1, 2, 3)]

    html = client.get(_url(borrador, [cemento], lotes)).text

    assert g.muros(1).pk not in _celdas(html, cemento)
    assert _ofrece(html, cemento) == {"Todo el edificio": ["Muros"]}
    # Control: las otras cinco sí salieron.
    assert len(_celdas(html, cemento)) == 5

    url = _url(borrador, [cemento], lotes, otra=_otra(cemento, g.muros(1)))
    respuesta = _mandar(
        client, url, {_campo(cemento, g.muros(1)): "1", f"motivo-{cemento.pk}": "Reposición"}
    )

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Muros", "Entrega de Edificio 1", D("1"), "Reposición")
    }


# Las reglas del cargo siguen.


def _retirada(g):
    """«Muros» del Edificio 3, que una versión retira."""
    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, modificado_en_opus())
    return muros_del_3, (
        "«Muros · Entrega de Edificio 3» ya no está en el presupuesto vigente: no admite "
        "requisiciones."
    )


YA_NO_ESTA = (
    "Una de las partidas que agregaste no es de esta obra o ya se quitó. Revisa las cantidades y "
    "vuelve a enviar."
)


def _de_otra_obra(g):
    otra = arboleda(obra="Otra obra", sufijo="-otra")
    return otra.cimentacion(1), YA_NO_ESTA


def _quitada(g):
    """«Muros» del Edificio 3, que control de obra quitó mientras el residente capturaba."""
    de_antes = g.muros(3)
    pk = de_antes.pk
    partidas.quitar(get_user_model().objects.get(username="control"), de_antes)
    assert not PartidaDeControl.objects.filter(pk=pk).exists()
    return SimpleNamespace(pk=pk), YA_NO_ESTA


@pytest.mark.parametrize("cual", [_retirada, _de_otra_obra, _quitada])
@pytest.mark.parametrize("donde", ["dirección", "envío"])
def test_una_partida_retirada_quitada_o_de_otra_obra_no_se_acepta_y_lo_dice(client, g, cual, donde):
    cemento = g.insumo("MAT-CEM")
    partida, dice = cual(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lotes = [g.muros(n).lote for n in (1, 2)]
    bien = {_campo(cemento, g.cimentacion(1)): "2"}
    mala = _otra(cemento, partida)

    if donde == "dirección":
        respuesta = _mandar(client, _url(borrador, [cemento], lotes, otra=mala), bien)
    else:
        respuesta = _mandar(client, _url(borrador, [cemento], lotes), bien, otra=mala)

    _no_se_agrego(respuesta, borrador)
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
        f"No se agregó nada: {dice}"
    )
    assert f"q-{cemento.pk}-{partida.pk}" not in respuesta.text
    # El formulario ya no la carga: el mismo envío, bien armado, agrega la Cimentación.
    accion = _accion(respuesta.text, borrador)
    assert "otra" not in parse_qs(urlsplit(accion).query)
    respuesta = _mandar(client, accion, bien)
    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Cimentación", "Entrega de Edificio 1", D("2"), "")}


def test_la_partida_de_otra_obra_se_contesta_igual_que_un_numero_que_no_existe(client, g):
    cemento = g.insumo("MAT-CEM")
    de_otra, dice = _de_otra_obra(g)
    no_existe = PartidaDeControl.objects.order_by("pk").last().pk + 1
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lotes = [g.muros(n).lote for n in (1, 2)]

    def error(*pks) -> str:
        otras = [f"{cemento.pk}-{pk}" for pk in pks]
        html = client.get(_url(borrador, [cemento], lotes, otra=otras)).text
        return texto(elemento(html, "[data-error-de-la-captura]"))

    assert error(de_otra.pk) == error(no_existe) == dice
    # Las dos juntas se dicen una vez.
    assert error(de_otra.pk, no_existe) == dice
    # Control: la retirada, que sí es de la obra, se nombra, también junto a la que no lo es.
    retirada, la_nombra = _retirada(g)
    assert "«Muros · Entrega de Edificio 3»" in la_nombra
    assert error(retirada.pk) == la_nombra
    assert error(de_otra.pk, retirada.pk) == f"{la_nombra} {dice}"


@pytest.mark.parametrize("cual", ["insumo", "partida"])
@pytest.mark.parametrize("donde", ["dirección", "envío"])
def test_otra_partida_con_un_pk_de_4301_cifras_se_ignora(client, g, cual, donde):
    """Un pk de 4,301 cifras (más de las que `int` lee) daba error 500; como el valor que no es
    `<insumo>-<partida>`, se ignora, y lo demás se agrega."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lotes = [g.muros(n).lote for n in (1, 2)]
    bien = {_campo(cemento, g.cimentacion(1)): "2"}
    largo = "1" * 4301
    mala = f"{largo}-{g.cimentacion(1).pk}" if cual == "insumo" else f"{cemento.pk}-{largo}"

    if donde == "dirección":
        respuesta = _mandar(client, _url(borrador, [cemento], lotes, otra=mala), bien)
    else:
        respuesta = _mandar(client, _url(borrador, [cemento], lotes), bien, otra=mala)

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Cimentación", "Entrega de Edificio 1", D("2"), "")}


def test_al_abrir_el_paso_con_una_partida_que_no_se_acepta_dice_por_que_sin_hablar_de_agregar(
    client, g
):
    """En la dirección, sin que se haya intentado agregar: dice por qué, no «No se agregó nada»."""
    cemento = g.insumo("MAT-CEM")
    partida, dice = _de_otra_obra(g)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], [g.muros(n).lote for n in (1, 2)], otra=_otra(cemento, partida))

    html = client.get(url).text

    assert texto(elemento(html, "[data-error-de-la-captura]")) == dice
    # Control: al agregar desde ahí, sí dice que no se agregó.
    respuesta = _mandar(client, url, {_campo(cemento, g.cimentacion(1)): "2"})
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
        f"No se agregó nada: {dice}"
    )


def test_un_lote_que_no_se_marco_no_trae_celdas_en_la_partida_agregada(client, m):
    """Se elige «Cimentación» por su partida del Edificio 3, que no se marcó."""
    malla = m.g.insumo("MAT-MALLA")
    borrador = requisiciones.crear(m.g.residente, m.g.obra)
    client.force_login(m.g.residente)
    del_3 = m.partida("Cimentación", 3)

    html = client.get(_url(borrador, [malla], m.lotes(1, 2), otra=_otra(malla, del_3))).text

    assert _celdas(html, malla) == {
        *(m.partida("Cimentación", n).pk for n in (1, 2)),
        *(m.partida(MALLA_N1, n).pk for n in (1, 2)),
    }
    assert _campo(malla, del_3) not in html
    assert "Entrega de Edificio 3" not in html


# El insumo sin celdas (decisión del dueño, 19 nov 2026): el agotado sale con su encabezado, su
# unidad y su motivo, sin celdas, y «Agregar otra partida» le ofrece las partidas de los lotes
# marcados que lo piden (ya sin saldo) y las demás. Lo que se escriba pide motivo.


def _agotar(g, insumo):
    """Todo el insumo de la obra, en una requisición ya enviada: 4 bulto en «Muros» y 61.20204 en
    «Cimentación» de cada edificio."""
    enviada = requisiciones.crear(g.residente, g.obra)
    for n in (1, 2, 3):
        requisiciones.agregar(enviada, [g.muros(n)], insumo, D("4"))
        requisiciones.agregar(enviada, [g.cimentacion(n)], insumo, D("61.20204"))
    requisiciones.enviar(g.residente, enviada)


def test_el_insumo_agotado_sale_con_su_encabezado_su_unidad_y_su_motivo_sin_celdas(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    _agotar(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lotes = [g.muros(n).lote for n in (1, 2, 3)]

    html = client.get(_url(borrador, [arena, cemento], lotes)).text

    lista = elemento(html, "[data-insumos]")
    assert texto(elemento(elemento(lista, f"[data-insumo={cemento.pk}]"), "[data-nombre]")) == (
        "Cemento gris"
    )
    seccion = _de_insumo(html, cemento)
    assert texto(elemento(seccion, f"#insumo-{cemento.pk}")) == "Cemento gris MAT-CEM"
    selector = elemento(seccion, f"[data-selector-de-unidad={cemento.pk}]")
    assert f'name="unidad-{cemento.pk}"' in selector
    motivo = elemento(seccion, f"[data-motivo-de={cemento.pk}]")
    assert f'name="motivo-{cemento.pk}"' in motivo
    assert _celdas(html, cemento) == set()
    assert texto(elemento(seccion, "[data-sin-celdas]")) == (
        "Ninguna partida con saldo lo pide en esos lotes."
    )
    # Las que lo piden, ya sin saldo, y en el orden del árbol.
    assert _ofrece(html, cemento) == {"Todo el edificio": ["Cimentación", "Muros"]}
    # Control: la arena trae sus seis celdas y la pantalla, su botón.
    assert len(_celdas(html, arena)) == 6
    assert "data-sin-celdas" not in _de_insumo(html, arena)
    assert "data-agregar" in html


def test_el_insumo_agotado_se_carga_por_agregar_otra_partida_y_pide_motivo(client, g):
    cemento = g.insumo("MAT-CEM")
    _agotar(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], [g.muros(n).lote for n in (1, 2, 3)])

    html = client.get(url).text

    assert texto(elemento(html, "[data-vacio]")) == (
        "Ninguna partida con saldo pide esos insumos en esos lotes."
    )
    assert _ofrece(html, cemento) == {"Todo el edificio": ["Cimentación", "Muros"]}
    # Sin celdas no hay qué agregar todavía.
    assert "data-agregar" not in html

    elegida = _mandar(
        client, url, {}, otra=_otra(cemento, g.muros(1)), **{"agregar-otra": cemento.pk}
    )

    _no_se_agrego(elegida, borrador)
    assert _celdas(elegida.text, cemento) == {g.muros(n).pk for n in (1, 2, 3)}
    assert _sugiere(elegida.text, cemento, g.muros(1)) == ""
    assert "data-vacio" not in elegida.text
    accion = _accion(elegida.text, borrador)
    escrito = {_campo(cemento, g.muros(1)): "1"}

    sin_motivo = _mandar(client, accion, escrito)

    _no_se_agrego(sin_motivo, borrador)
    del_motivo = elemento(_de_insumo(sin_motivo.text, cemento), f"[data-motivo-de={cemento.pk}]")
    assert texto(elemento(del_motivo, "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 1 bulto: escribe el motivo."
    )

    respuesta = _mandar(client, accion, escrito | {f"motivo-{cemento.pk}": "Reposición"})

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Muros", "Entrega de Edificio 1", D("1"), "Reposición")
    }
