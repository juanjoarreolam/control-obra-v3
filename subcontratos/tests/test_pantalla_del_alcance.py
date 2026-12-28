"""El alcance en el detalle del contrato (spec #329, #344): agrupado por presupuesto › etiqueta
de ubicación, con las posiciones en el orden del árbol y las retiradas al final, los lotes de
cada renglón plegados por etapa o manzana, y los subtotales solo para quien ve lo que suman."""

import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import (
    con_edificios,
    edificio_4_en_lugar_del_3,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from subcontratos import contratos
from subcontratos.tests.utiles import (
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    detalle,
    en_lotes,
)
from tests.elementos import elemento, elementos, mensajes

pytestmark = pytest.mark.django_db

# Distintos entre sí, para que un subtotal mal sumado dé otra cifra: N2 en dos lotes ($200),
# PB en uno ($1,000), N1 en tres ($30) y N3 en uno ($7).
PRECIOS = {"Muro N2": D("100"), "Muro PB": D("1000"), "Muro N1": D("10"), "Muro N3": D("7")}
LOTES = {"Muro N2": (1, 2), "Muro PB": (1,), "Muro N1": (1, 2, 3), "Muro N3": (3,)}


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _banda(grupo: str) -> str:
    return _texto(elemento(grupo, "[data-banda]"))


def _posiciones(grupo: str) -> list[str]:
    return [_texto(p) for p in elementos(grupo, "[data-posicion]")]


@pytest.fixture
def con_niveles(obra, control, presupuesto, muros):
    """Muro N2 lleva la etiqueta N1 y Muro PB ninguna (todo el edificio); el alcance entra en
    otro orden que el del árbol: N2, PB, N1, N3."""
    partidas.etiquetar(
        control,
        presupuesto,
        {muros["Muro N2"].partidas[0]: "N1", muros["Muro PB"].partidas[0]: ""},
    )
    elegido = contrato(obra, control)
    for nombre in PRECIOS:
        con_alcance(elegido, muros[nombre], PRECIOS[nombre], *LOTES[nombre])
    return elegido


def test_el_alcance_se_agrupa_por_presupuesto_y_etiqueta_en_el_orden_del_arbol(
    client, direccion, presupuesto, con_niveles
):
    opus = _opus_por_nombre(con_niveles)
    html = elemento(detalle(client, direccion, con_niveles), "[data-alcance]")

    grupos = elementos(html, "[data-grupo]")
    assert [_banda(g) for g in grupos] == [
        f"{presupuesto.nombre} › N1 2",
        f"{presupuesto.nombre} › N3 1",
        f"{presupuesto.nombre} › Todo el edificio 1",
    ]
    assert [_posiciones(g) for g in grupos] == [["Muro N1", "Muro N2"], ["Muro N3"], ["Muro PB"]]
    subtotales = [elemento(g, "[data-subtotal-de-grupo]") for g in grupos]
    for subtotal, monto, de_opus in zip(
        subtotales,
        (D("230"), D("7"), D("1000")),
        (opus["Muro N1"] + opus["Muro N2"], opus["Muro N3"], opus["Muro PB"]),
        strict=True,
    ):
        assert muestra_monto(elemento(subtotal, "[data-subtotal-monto]"), monto)
        assert muestra_monto(elemento(subtotal, "[data-segundo-subtotal]"), de_opus)
    assert muestra_monto(elemento(html, "[data-total-del-alcance]"), D("1237"))
    # El servicio del alcance conserva su orden de entrada; solo la pantalla lo agrupa.
    assert [r.nombre for r in contratos.alcance(con_niveles)] == list(PRECIOS)


def _opus_por_nombre(elegido) -> dict:
    opus = contratos.importes_de_opus(elegido, sin_porcentaje=False)
    return {r.nombre: opus[r.renglon.pk] for r in contratos.alcance(elegido)}


def test_una_posicion_retirada_del_presupuesto_va_al_final_de_su_grupo_y_rotulada(
    client, obra, control, con_niveles
):
    # «Muro N1» sale del presupuesto: en el árbol iba antes que «Muro N2», de su mismo grupo.
    publicar_sintetico(obra, con_edificios(3, niveles=("PB", "N2", "N3")))

    html = elemento(detalle(client, control, con_niveles), "[data-alcance]")

    (de_n1,) = [g for g in elementos(html, "[data-grupo]") if "› N1" in _banda(g)]
    assert _posiciones(de_n1) == ["Muro N2", "Muro N1"]
    vigente, retirada = elementos(de_n1, "[data-renglon]")
    assert [_texto(r) for r in elementos(retirada, "[data-retirada]")] == ["retirada"]
    assert elementos(vigente, "[data-retirada]") == []


def _lotes(renglon: str) -> list[str]:
    return [_texto(li) for li in elementos(renglon, "[data-lote-del-alcance]")]


def _sin_desplegar(renglon: str) -> str:
    """Lo que el renglón dice de sus lotes retirados, fuera de los plegados de sus lotes."""
    aviso = elemento(renglon, "[data-lotes-retirados]")
    assert all(aviso not in plegado for plegado in elementos(renglon, "[data-lotes]"))
    return _texto(aviso)


def test_un_lote_retirado_lleva_su_rotulo_y_el_renglon_dice_sin_desplegar_cuantos_tiene(
    client, obra, control, muros
):
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("1000"), 1, 2, 3)
    con_alcance(elegido, muros["Muro N1"], D("10"), 1, 2)  # no llega al lote que se retira
    publicar_sintetico(obra, con_edificios(3, sin=(3,)))

    html = elemento(detalle(client, control, elegido), "[data-alcance]")

    de_pb, de_n1 = elementos(html, "[data-renglon]")
    assert _lotes(de_pb) == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3 retirado",
    ]
    assert _sin_desplegar(de_pb) == "1 lote retirado sigue contando en el monto hasta sacarlo"
    assert elementos(de_pb, "[data-retirada]") == []  # la posición sigue viva
    assert _lotes(de_n1) == ["Entrega de Edificio 1", "Entrega de Edificio 2"]
    assert elementos(de_n1, "[data-lote-retirado]") == []
    assert elementos(de_n1, "[data-lotes-retirados]") == []
    # Sigue contando: no se recalcula solo.
    assert muestra_monto(elemento(de_pb, "[data-etiqueta=Monto]"), D("3000"))
    assert muestra_monto(elemento(html, "[data-total-del-alcance]"), D("3020"))


def test_por_etapa_el_renglon_dice_cuantos_retirados_tiene_fuera_de_los_plegados(
    client, obra, control, muros
):
    pb = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 2, 3)
    una, otra = (ficha_del_lote.nueva_etapa(obra, f"Etapa {n}") for n in (1, 2))
    lotes = {p.lote.nombre: p.lote for p in pb.partidas}
    for numero, etapa in ((1, una), (2, otra), (3, otra)):
        ficha_del_lote.cambiar(lotes[f"Entrega de Edificio {numero}"], manzana=None, etapa=etapa)
    publicar_sintetico(obra, con_edificios(3, sin=(2, 3)))

    html = elemento(detalle(client, control, elegido), "[data-alcance]")

    (renglon,) = elementos(html, "[data-renglon]")
    de_una, de_otra = elementos(renglon, "[data-lotes]")
    assert all(" open" not in p.split(">", 1)[0] for p in (de_una, de_otra))
    assert _lotes(de_una) == ["Entrega de Edificio 1"]
    assert _lotes(de_otra) == ["Entrega de Edificio 2 retirado", "Entrega de Edificio 3 retirado"]
    assert _sin_desplegar(renglon) == "2 lotes retirados siguen contando en el monto hasta sacarlos"


def test_una_posicion_entera_retirada_conserva_su_rotulo_y_dice_que_sus_lotes_cuentan(
    client, obra, control, muros
):
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("1000"), 1)
    con_alcance(elegido, muros["Muro N3"], D("7"), 1, 2)
    publicar_sintetico(obra, con_edificios(3, niveles=("PB", "N1", "N2")))

    html = elemento(detalle(client, control, elegido), "[data-alcance]")

    (de_n3,) = [r for r in elementos(html, "[data-renglon]") if "Muro N3" in r]
    assert _texto(elemento(de_n3, "[data-retirada]")) == "retirada"
    assert _sin_desplegar(de_n3) == "2 lotes retirados siguen contando en el monto hasta sacarlos"
    (de_pb,) = [r for r in elementos(html, "[data-renglon]") if "Muro PB" in r]
    assert elementos(de_pb, "[data-retirada]") == []
    assert elementos(de_pb, "[data-lotes-retirados]") == []


def test_una_replica_retirada_de_un_lote_vivo_tambien_se_rotula(client, obra, control, muros):
    """El Edificio 3 sigue, sin su «Muro N3»: la posición vive en los otros dos y esa fila ya no
    está, cuenta en el monto y no deja enviar el contrato, igual que un lote retirado."""
    elegido = con_alcance(contrato(obra, control), muros["Muro N3"], D("7"), 2, 3)
    publicar_sintetico(obra, con_edificios(3, formas={3: ("PB", "N1", "N2")}))

    html = elemento(detalle(client, control, elegido), "[data-alcance]")

    (renglon,) = elementos(html, "[data-renglon]")
    assert _lotes(renglon) == ["Entrega de Edificio 2", "Entrega de Edificio 3 retirado"]
    assert _sin_desplegar(renglon) == "1 lote retirado sigue contando en el monto hasta sacarlo"
    assert elementos(renglon, "[data-retirada]") == []


def _no_entran(renglon: str) -> dict[str, tuple[str, str]]:
    """De cada lote rotulado porque ya no entra (no por retirado): su rótulo y su porqué, los dos
    como se leen en la fila."""
    return {
        _texto(li).split(" ")[3]: (
            _texto(elemento(li, "[data-lote-no-entra]")),
            _texto(elemento(li, "[data-por-que-no-entra]")),
        )
        for li in elementos(renglon, "[data-lote-del-alcance]")
        if "data-lote-no-entra" in li
    }


def test_una_fila_pendiente_o_en_otro_lote_se_rotula_con_el_porque_con_que_el_envio_la_rechaza(
    client, obra, control, muros
):
    """Una versión mueve «Muro N1» del Edificio 2 al 3, que ya tiene el suyo: la fila del 2 ya es
    de otro lote y la del 3 queda pendiente para control de obra. Las dos siguen con su lote
    vigente y cuentan en el monto, pero el envío las rechaza. El porqué se lee en la fila, no
    solo al pasar el cursor."""
    elegido = con_alcance(contrato(obra, control), muros["Muro N1"], D("10"), 1, 2, 3)
    con_alcance(elegido, muros["Muro N3"], D("7"), 1)
    publicar_sintetico(obra, con_edificios(3, niveles=("PB", "N1", "N2"), movidos={2020: 3000}))

    alcance = elemento(detalle(client, control, elegido), "[data-alcance]")

    (de_n1,) = [r for r in elementos(alcance, "[data-renglon]") if "Muro N1" in r]
    otro_lote = "«Muro N1 · Entrega de Edificio 2» ya es de otro lote: no entra al alcance en este."
    pendiente = (
        "«Muro N1 · Entrega de Edificio 3» está pendiente para control de obra tras la versión "
        "nueva del presupuesto: no entra al alcance hasta que la revise."
    )
    assert _lotes(de_n1) == [
        "Entrega de Edificio 1",  # control: sigue entrando, sin rótulo
        f"Entrega de Edificio 2 en otro lote {otro_lote}",
        f"Entrega de Edificio 3 pendiente para control de obra {pendiente}",
    ]
    assert elementos(de_n1, "[data-lote-retirado]") == []
    no_entran = _no_entran(de_n1)
    # Control: la retirada sigue «retirado», sin el rótulo de las que ya no entran.
    (de_n3,) = [r for r in elementos(alcance, "[data-renglon]") if "Muro N3" in r]
    assert _lotes(de_n3) == ["Entrega de Edificio 1 retirado"]
    assert _no_entran(de_n3) == {}

    client.force_login(control)
    enviar = reverse("subcontratos:enviar", args=[elegido.pk])
    assert mensajes(client.post(enviar, follow=True).text) == [no_entran["2"][1]]
    dos = en_lotes(muros["Muro N1"], 2)[0]
    contratos.editar(elegido.creado_por, elegido, contratos.Sale([(dos, dos.lote_id)]))
    assert mensajes(client.post(enviar, follow=True).text) == [no_entran["3"][1]]
    assert no_entran["3"][1] == pendiente


def test_quien_no_ve_costos_ve_cuantos_lotes_se_retiraron_sin_lo_del_monto(
    client, obra, control, direccion, muros
):
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1, 3)
    publicar_sintetico(obra, con_edificios(3, sin=(3,)))
    sin_costos = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")

    html = elemento(detalle(client, sin_costos, elegido), "[data-alcance]")

    assert _sin_desplegar(html) == "1 lote retirado"
    assert _lotes(html) == ["Entrega de Edificio 1", "Entrega de Edificio 3 retirado"]


def test_autorizado_el_lote_que_salio_ya_no_cuenta_como_retirado(
    client, obra, control, direccion, muros
):
    pb = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 3)
    autorizado(elegido, control, direccion)
    publicar_sintetico(obra, con_edificios(3, sin=(3,)))
    html = elemento(detalle(client, control, elegido), "[data-alcance]")
    assert _sin_desplegar(html).startswith("1 lote retirado")  # control positivo
    assert _lotes(html)[1].startswith("Entrega de Edificio 3 retirado · base 0 %")

    tres = en_lotes(pb, 3)[0]
    cambio = contratos.proponer_cambio(
        control, elegido, "Sale el Edificio 3", contratos.Sale([(tres, tres.lote_id)])
    )
    contratos.autorizar_cambio(direccion, cambio)

    html = elemento(detalle(client, control, elegido), "[data-alcance]")
    assert [li.split(" ·")[0] for li in _lotes(html)] == ["Entrega de Edificio 1"]
    assert elementos(html, "[data-lote-retirado]") == []
    assert elementos(html, "[data-lotes-retirados]") == []


def test_sin_lotes_una_partida_retirada_no_habla_de_lotes():
    """Urbanización: la partida es su propia posición; su rótulo es el de la posición."""
    g = arboleda(obra="Urbanización del Valle", nivel_de_lotificacion=None)
    control = get_user_model().objects.get(username="control")
    uno, _, tres = vigente.posiciones(g.presupuesto)
    elegido = contrato(g.obra, control)
    for posicion in (uno, tres):
        contratos.editar(
            elegido.creado_por,
            elegido,
            contratos.Entra(posicion.clave, posicion.partidas, D(posicion.clave)),
        )
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    client = Client()
    html = elemento(detalle(client, control, elegido), "[data-alcance]")

    viva, retirada = elementos(html, "[data-renglon]")
    assert _texto(elemento(retirada, "[data-retirada]")) == "retirada"  # control positivo
    assert elementos(viva, "[data-retirada]") == []
    assert _lotes(retirada) == ["Sin lotes"]
    assert elementos(html, "[data-lote-retirado]") == []
    assert elementos(html, "[data-lotes-retirados]") == []


def test_los_lotes_retirados_se_preguntan_de_una_vez_y_no_por_fila(client, obra, control, muros):
    chico = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 3)
    grande = contrato(obra, control)
    for nombre, precio in (("Muro PB", "1000"), ("Muro N1", "10"), ("Muro N2", "100")):
        con_alcance(grande, muros[nombre], D(precio), 1, 2, 3)
    publicar_sintetico(obra, con_edificios(3, sin=(3,)))
    client.force_login(control)

    def consultas_y_rotulos(elegido) -> tuple[int, int]:
        with CaptureQueriesContext(connection) as consultas:
            html = client.get(reverse("subcontratos:contrato", args=[elegido.pk])).text
        return len(consultas), len(elementos(html, "[data-lote-retirado]"))

    consultas_del_chico, rotulos_del_chico = consultas_y_rotulos(chico)
    consultas_del_grande, rotulos_del_grande = consultas_y_rotulos(grande)

    assert (rotulos_del_chico, rotulos_del_grande) == (1, 3)
    assert consultas_del_grande == consultas_del_chico


def test_los_lotes_de_cada_renglon_se_agrupan_por_etapa_plegados_con_su_cuenta(
    client, obra, control, muros, con_niveles
):
    dos, diez = (ficha_del_lote.nueva_etapa(obra, f"Etapa {n}") for n in (2, 10))
    lotes = {p.lote.nombre: p.lote for p in muros["Muro N1"].partidas}
    for numero, etapa in ((1, diez), (2, dos), (3, diez)):
        ficha_del_lote.cambiar(lotes[f"Entrega de Edificio {numero}"], manzana=None, etapa=etapa)

    html = elemento(detalle(client, control, con_niveles), "[data-alcance]")

    (de_n1,) = [r for r in elementos(html, "[data-renglon]") if "Muro N1" in r]
    plegados = elementos(de_n1, "[data-lotes]")
    assert [_texto(elemento(p, "[data-cuenta-de-lotes]")) for p in plegados] == [
        "Etapa 2 · 1 lote",
        "Etapa 10 · 2 lotes",
    ]
    assert all(" open" not in p.split(">", 1)[0] for p in plegados)
    assert "Entrega de Edificio 2" in plegados[0] and "Entrega de Edificio 1" not in plegados[0]
    assert "Entrega de Edificio 1" in plegados[1] and "Entrega de Edificio 3" in plegados[1]


def test_el_lote_que_entra_con_un_cambio_va_en_su_lugar_del_arbol_dentro_de_su_etapa(
    client, obra, control, direccion
):
    # El renglón entra con los edificios 1 a 10 menos el 5; un cambio autorizado agrega el 5,
    # que entra al último pero en el árbol va entre el 4 y el 6.
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=10)
    pb = {p.nombre: p for p in vigente.posiciones(presupuesto)}["Muro PB"]
    una, otra = (ficha_del_lote.nueva_etapa(obra, f"Etapa {n}") for n in (1, 2))
    for partida in pb.partidas:
        numero = int(partida.lote.nombre.rsplit(" ", 1)[1])
        ficha_del_lote.cambiar(partida.lote, manzana=None, etapa=una if numero <= 7 else otra)
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 2, 3, 4, 6, 7, 8, 9, 10)
    autorizado(elegido, control, direccion)
    cambio = contratos.proponer_cambio(
        control, elegido, "Entra el Edificio 5", contratos.Entra(pb.clave, en_lotes(pb, 5))
    )
    contratos.autorizar_cambio(direccion, cambio)

    html = elemento(detalle(client, control, elegido), "[data-alcance]")

    (renglon,) = elementos(html, "[data-renglon]")
    de_una, de_otra = elementos(renglon, "[data-lotes]")
    assert [li.split(" ·")[0] for li in _lotes(de_una)] == [
        f"Entrega de Edificio {n}" for n in (1, 2, 3, 4, 5, 6, 7)
    ]
    assert [li.split(" ·")[0] for li in _lotes(de_otra)] == [
        f"Entrega de Edificio {n}" for n in (8, 9, 10)
    ]


def test_sin_etapas_los_lotes_se_agrupan_por_manzana(client, obra, control, muros, con_niveles):
    manzana = ficha_del_lote.nueva_manzana(obra, "Manzana 4")
    (primero, *_) = [p.lote for p in muros["Muro N1"].partidas]
    ficha_del_lote.cambiar(primero, manzana=manzana, etapa=None)

    html = elemento(detalle(client, control, con_niveles), "[data-alcance]")

    (de_n1,) = [r for r in elementos(html, "[data-renglon]") if "Muro N1" in r]
    assert [
        _texto(elemento(p, "[data-cuenta-de-lotes]")) for p in elementos(de_n1, "[data-lotes]")
    ] == [
        "Manzana 4 · 1 lote",
        "Sin manzana · 2 lotes",
    ]


def test_el_subtotal_de_monto_es_de_quien_ve_costos_y_el_de_opus_de_quien_ademas_ve_la_bolsa(
    client, obra, direccion, con_niveles
):
    sin_costos = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")
    sin_bolsa = con_rol(obra, direccion, "Costos", "subcontratos.ver", "costos.ver")
    con_bolsa = con_rol(obra, direccion, "Bolsa", "subcontratos.ver", "costos.ver", "bolsa.ver")

    html = elemento(detalle(client, con_bolsa, con_niveles), "[data-alcance]")
    assert len(elementos(html, "[data-segundo-subtotal]")) == 3

    html = elemento(detalle(client, sin_bolsa, con_niveles), "[data-alcance]")
    subtotales = elementos(html, "[data-subtotal-de-grupo]")
    assert len(subtotales) == 3
    assert muestra_monto(elemento(subtotales[0], "[data-subtotal-monto]"), D("230"))
    assert elementos(html, "[data-segundo-subtotal]") == []

    html = elemento(detalle(client, sin_costos, con_niveles), "[data-alcance]")
    assert len(elementos(html, "[data-grupo]")) == 3  # ve el alcance agrupado…
    assert elementos(html, "[data-subtotal-de-grupo]") == []  # …sin ninguna cifra
    assert elementos(html, "[data-total-del-alcance]") == []
    assert not re.search(r"\$\s*\d", _texto(html))


def test_al_elegir_la_posicion_lo_sin_etiqueta_sale_al_final_con_el_rotulo_unico(
    client, control, con_niveles
):
    client.force_login(control)
    html = client.get(reverse("subcontratos:alcance", args=[con_niveles.pk])).text

    grupos = elementos(html, "[data-grupo]")
    bandas = [elemento(g, "[data-banda]") for g in grupos]
    assert [re.search(r"<th[^>]*>\s*([^<]*?)\s*<", b)[1] for b in bandas] == [
        "N1",
        "N3",
        "Todo el edificio",
    ]
    assert "Muro N1" in grupos[0] and "Muro N2" in grupos[0] and "Muro PB" in grupos[2]
    assert "Sin nivel" not in html


def test_al_elegir_la_posicion_sin_lotes_lo_sin_etiqueta_es_sin_area(client):
    """Sin lotes (urbanización) el rótulo único de lo sin etiqueta es «Sin área»."""
    g = arboleda(obra="Urbanización del Valle", nivel_de_lotificacion=None)
    uno, dos, tres = (p.partidas[0] for p in vigente.posiciones(g.presupuesto))
    control = get_user_model().objects.get(username="control")
    partidas.etiquetar(control, g.presupuesto, {uno: "Norte", dos: "", tres: "Norte"})
    client.force_login(control)

    html = client.get(reverse("subcontratos:alcance", args=[contrato(g.obra, control).pk])).text

    grupos = elementos(html, "[data-grupo]")
    assert [_banda(grupo).rsplit(" ", 1)[0] for grupo in grupos] == ["Norte", "Sin área"]
    assert "Todo el edificio" not in html
