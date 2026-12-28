"""Los renglones de la estimación de subcontrato agrupados (spec #329, #345): por lote, con su
manzana y su etapa en la banda, el subtotal de cada lote y el total, en el borrador y en el
impreso; en un contrato sin lotes, por la etiqueta de ubicación de cada partida, con el rótulo
único para lo que no la tiene. Los montos del pie, solo para quien ve costos. El % al fin del
periodo lleva al avance de la partida en ese lote, solo a quien abre el avance."""

import re
from decimal import Decimal as D

import pytest
from django.template.loader import render_to_string
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cuentas.tests.montos import muestra_monto
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.models import Renglon
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from subcontratos import contratos, estimaciones, vista_de_la_estimacion
from subcontratos.tests.utiles import autorizado, con_alcance, con_rol, contrato, en_lotes
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

# Distintos entre sí, para que un subtotal mal sumado dé otra cifra.
PB, N1 = D("1000.10"), D("30.40")


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _banda(grupo: str) -> str:
    return _texto(elemento(grupo, "[data-banda]"))


def _partidas(grupo: str) -> list[str]:
    return [
        _texto(elemento(r, "[data-nombre-de-la-partida]"))
        for r in elementos(grupo, "[data-renglon]")
    ]


def _subtotal(grupo: str) -> str:
    return elemento(elemento(grupo, "[data-subtotal-de-grupo]"), "[data-subtotal-monto]")


def _capturar(archivos, residente, obra, cargos, paso):
    capturar_con_foto(archivos, residente, obra, cargos, paso, maistro=el_maistro(obra))


@pytest.fixture
def por_lotes(obra, control, residente, direccion, muros, archivos_en_memoria):
    """«Muro PB» en los edificios 1 y 2 y «Muro N1» en el 1 y el 3, capturados a pasos distintos:
    el lote 1 debe $500.05 + $7.60, el 2 $1,000.10 y el 3 $15.20. El 1 es de la Manzana 2 y la
    Primera etapa; el 2, de la Manzana 10 sin etapa; el 3, sin ninguna."""
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    elegido = contrato(obra, control, iva=D("16"), retencion=D("5"))
    con_alcance(elegido, pb, PB, 1, 2)
    con_alcance(elegido, n1, N1, 1, 3)
    autorizado(elegido, control, direccion)
    _capturar(archivos_en_memoria, residente, obra, en_lotes(pb, 1), 50)
    _capturar(archivos_en_memoria, residente, obra, en_lotes(pb, 2), 100)
    _capturar(archivos_en_memoria, residente, obra, en_lotes(n1, 1), 25)
    _capturar(archivos_en_memoria, residente, obra, en_lotes(n1, 3), 50)
    dos, diez = (ficha_del_lote.nueva_manzana(obra, f"Manzana {n}") for n in (2, 10))
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(en_lotes(pb, 1)[0].lote, manzana=dos, etapa=primera)
    ficha_del_lote.cambiar(en_lotes(pb, 2)[0].lote, manzana=diez, etapa=None)
    return elegido


def _renglones(client, quien, nombre, pk) -> str:
    client.force_login(quien)
    respuesta = client.get(reverse(f"subcontratos:{nombre}", args=[pk]))
    assert respuesta.status_code == 200
    return elemento(respuesta.text, "[data-renglones-de-la-estimacion]")


def _revisar_por_lote(html: str) -> None:
    grupos = elementos(html, "[data-grupo]")
    assert [_banda(g) for g in grupos] == [
        "Entrega de Edificio 1 2 Manzana 2 · Primera etapa",
        "Entrega de Edificio 2 1 Manzana 10 · Sin etapa",
        "Entrega de Edificio 3 1 Sin manzana · Sin etapa",
    ]
    assert [_partidas(g) for g in grupos] == [["Muro PB", "Muro N1"], ["Muro PB"], ["Muro N1"]]
    for grupo, subtotal in zip(grupos, (D("507.65"), D("1000.10"), D("15.20")), strict=True):
        assert muestra_monto(_subtotal(grupo), subtotal)
    assert muestra_monto(elemento(html, "[data-total-de-la-estimacion]"), D("1522.95"))


def test_el_borrador_lleva_por_lote_su_manzana_y_etapa_su_subtotal_y_el_total(
    client, control, por_lotes
):
    _revisar_por_lote(_renglones(client, control, "borrador", por_lotes.pk))


def test_el_impreso_lleva_lo_mismo_que_el_borrador(client, control, direccion, por_lotes):
    enviada = estimaciones.enviar(control, por_lotes)

    _revisar_por_lote(_renglones(client, direccion, "estimacion", enviada.pk))


@pytest.fixture
def sin_lotes(obra, control, residente, direccion, archivos_en_memoria):
    """Un presupuesto sin lotes (urbanización): cuatro muros de tres edificios, que son partidas
    sin lote. El PB del 1 y el del 2 son del «Área Norte» (no consecutivos en el árbol: entre
    ellos va el N1 del 1, del «Área Sur») y el N2 del 3 no tiene etiqueta."""
    presupuesto = publicar_sintetico(obra, con_edificios(3), nivel_de_lotificacion=None).presupuesto
    ids = {"PB 1": 1010, "N1 1": 1020, "PB 2": 2010, "N2 3": 3030}
    partidas.elegir(
        control,
        presupuesto,
        list(Renglon.objects.filter(presupuesto=presupuesto, opus_id__in=ids.values())),
    )
    por_opus = {p.partidas[0].renglon.opus_id: p for p in vigente.posiciones(presupuesto)}
    posicion = {nombre: por_opus[i] for nombre, i in ids.items()}
    partidas.etiquetar(
        control,
        presupuesto,
        {
            posicion["PB 1"].partidas[0]: "Área Norte",
            posicion["N1 1"].partidas[0]: "Área Sur",
            posicion["PB 2"].partidas[0]: "Área Norte",
            posicion["N2 3"].partidas[0]: "",
        },
    )
    elegido = contrato(obra, control)
    precios = {"PB 1": D("100"), "N1 1": D("40"), "PB 2": D("8"), "N2 3": D("2000")}
    contratos.editar(
        elegido.creado_por,
        elegido,
        *(
            contratos.Entra(posicion[n].clave, posicion[n].partidas, precio)
            for n, precio in precios.items()
        ),
    )
    autorizado(elegido, control, direccion)
    for nombre in ids:
        _capturar(archivos_en_memoria, residente, obra, posicion[nombre].partidas, 50)
    return elegido


def test_sin_lotes_los_grupos_son_las_etiquetas_y_lo_sin_etiqueta_va_al_final_con_el_rotulo(
    client, control, sin_lotes
):
    html = _renglones(client, control, "borrador", sin_lotes.pk)

    grupos = elementos(html, "[data-grupo]")
    assert [_banda(g) for g in grupos] == ["Área Norte 2", "Área Sur 1", "Sin área 1"]
    assert [len(elementos(g, "[data-renglon]")) for g in grupos] == [2, 1, 1]
    for grupo, subtotal in zip(grupos, (D("54"), D("20"), D("1000")), strict=True):
        assert muestra_monto(_subtotal(grupo), subtotal)
    assert muestra_monto(elemento(html, "[data-total-de-la-estimacion]"), D("1074"))
    assert "Sin lotes" not in html and "Sin nivel" not in html
    assert elementos(html, "[data-clasificacion]") == []  # sin lote, no hay manzana ni etapa


def test_sin_ver_costos_no_salen_subtotales_ni_total(control, por_lotes):
    contenido = estimaciones.borrador(por_lotes)
    sin = vista_de_la_estimacion.agrupada(contenido, con_montos=False)
    con = vista_de_la_estimacion.agrupada(contenido, con_montos=True)

    def pinta(agrupada):
        return render_to_string("subcontratos/_renglones.html", {"agrupada": agrupada})

    sin_montos, con_montos = pinta(sin), pinta(con)
    assert len(elementos(sin_montos, "[data-banda]")) == 3  # los grupos sí salen
    assert "data-subtotal-de-grupo" not in sin_montos
    assert "data-total-de-la-estimacion" not in sin_montos
    assert (sin.total, [g.grupo.subtotal for g in sin.grupos]) == (None, [None, None, None])
    # Control: con costos, los mismos grupos llevan su pie y el total.
    assert len(elementos(con_montos, "[data-subtotal-de-grupo]")) == 3
    assert muestra_monto(elemento(con_montos, "[data-total-de-la-estimacion]"), D("1522.95"))


def _al_fin_del_periodo(html: str) -> list[tuple[str, str]]:
    """De cada renglón, su % al fin del periodo y a dónde lleva (vacío, si a ningún lado)."""
    celdas = [
        elemento(r, "[data-etiqueta='Avance al fin del periodo']")
        for r in elementos(html, "[data-renglon]")
    ]
    return [(_texto(c), "".join(re.findall(r'href="([^"]*)"', c))) for c in celdas]


def test_el_porcentaje_al_fin_del_periodo_lleva_a_las_capturas_de_la_partida_en_ese_lote(
    client, control, direccion, muros, por_lotes
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]

    def avance(posicion, edificio: int) -> str:
        (partida,) = en_lotes(posicion, edificio)
        return f"{reverse('avance:partida', args=[partida.pk])}?lote={partida.lote_id}"

    esperado = [
        ("50 %", avance(pb, 1)),
        ("25 %", avance(n1, 1)),
        ("100 %", avance(pb, 2)),
        ("50 %", avance(n1, 3)),
    ]
    assert _al_fin_del_periodo(_renglones(client, control, "borrador", por_lotes.pk)) == esperado
    enviada = estimaciones.enviar(control, por_lotes)

    html = _renglones(client, direccion, "estimacion", enviada.pk)

    assert _al_fin_del_periodo(html) == esperado
    # La liga lleva a la captura que sustenta ese %.
    respuesta = client.get(esperado[1][1])
    assert respuesta.status_code == 200
    assert "25 %" in _texto(elemento(respuesta.text, "[data-historial]"))


def test_sin_lote_la_liga_lleva_a_la_partida(client, control, sin_lotes):
    html = _renglones(client, control, "borrador", sin_lotes.pk)

    ligas = [liga for _, liga in _al_fin_del_periodo(html)]
    assert len(ligas) == 4
    for liga in ligas:
        assert "?" not in liga
        assert client.get(liga).status_code == 200


def test_quien_no_abre_el_avance_lee_el_porcentaje_sin_liga(
    client, obra, control, direccion, por_lotes
):
    enviada = estimaciones.enviar(control, por_lotes)
    auditora = con_rol(obra, direccion, "Auditora", "subcontratos.ver", "costos.ver")

    html = _renglones(client, auditora, "estimacion", enviada.pk)

    assert _al_fin_del_periodo(html) == [("50 %", ""), ("25 %", ""), ("100 %", ""), ("50 %", "")]
