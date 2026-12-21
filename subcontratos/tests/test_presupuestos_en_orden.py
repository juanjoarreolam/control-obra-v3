"""El alcance del contrato, «Elige la posición» y la estimación de subcontrato siguen el orden
común de los presupuestos (spec #572, #575): la vivienda antes que la urbanización y, dentro de
cada tipo, por nombre en orden natural. Los cuatro presupuestos se dan de alta como «Prototipo
10», «Banquetas», «Accesos» y «Prototipo 2», y entran al contrato como Banquetas, Prototipo 10,
Accesos, Prototipo 2: el alfabético, el de alta, el de entrada y el común dan resultados
distintos."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cuentas.tests.montos import muestra_monto
from presupuesto import vigente
from presupuesto.tests.utiles import (
    EN_EL_ORDEN_COMUN,
    archivo_de_los_cuatro,
    de_los_cuatro_presupuestos,
    publicar_sintetico,
    renglones_con_el_4_en_lugar_del_3,
)
from subcontratos import contratos, estimaciones
from subcontratos.tests.utiles import autorizado, contrato, en_lotes
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

# Distintos entre sí, para que un total mal sumado dé otra cifra. «Prototipo 2» entra en dos
# lotes y «Prototipo 10» en uno; la urbanización no tiene lotes.
PRECIOS = {
    "Banquetas": D("100.10"),
    "Prototipo 10": D("20.20"),
    "Accesos": D("3.30"),
    "Prototipo 2": D("400.40"),
}
LOTES = {"Prototipo 10": (1,), "Prototipo 2": (1, 2)}
TOTAL = sum(precio * len(LOTES.get(nombre, (1,))) for nombre, precio in PRECIOS.items())


def _partidas(posicion, nombre: str) -> list:
    return en_lotes(posicion, *LOTES[nombre]) if nombre in LOTES else posicion.partidas


@pytest.fixture
def elegido(obra, control):
    """Un contrato con la primera posición de cada uno de los cuatro presupuestos, agregadas en
    el orden de `PRECIOS`."""
    presupuestos = de_los_cuatro_presupuestos(obra, control=control)
    elegido = contrato(obra, control)
    for nombre, precio in PRECIOS.items():
        posicion = vigente.posiciones(presupuestos[nombre])[0]
        contratos.editar(
            elegido.creado_por,
            elegido,
            contratos.Entra(posicion.clave, _partidas(posicion, nombre), precio),
        )
    return elegido


def test_las_bandas_del_alcance_salen_en_el_orden_comun(client, control, elegido):
    client.force_login(control)
    respuesta = client.get(reverse("subcontratos:contrato", args=[elegido.pk]))
    assert respuesta.status_code == 200
    alcance = elemento(respuesta.text, "[data-alcance]")

    bandas = re.findall(r'data-grupo="([^"]*)"', alcance)
    assert [banda.split(" › ")[0] for banda in bandas] == EN_EL_ORDEN_COMUN
    # Control: las cuatro posiciones están en el alcance, cada una con su precio.
    assert muestra_monto(elemento(alcance, "[data-total-del-alcance]"), TOTAL)


def _secciones_de_elige_la_posicion(client, control, elegido) -> tuple[str, list[str]]:
    """La pantalla y los nombres de sus secciones de presupuesto, como salen."""
    client.force_login(control)
    respuesta = client.get(reverse("subcontratos:alcance", args=[elegido.pk]))
    assert respuesta.status_code == 200
    html = elemento(respuesta.text, "#contenido")
    nombres = [
        texto(re.search(r"<h2[^>]*>(.*?)</h2>", seccion, re.S)[1]).split(" · ")[0]
        for seccion in elementos(html, "[data-presupuesto]")
    ]
    return html, nombres


def test_elige_la_posicion_lista_los_presupuestos_en_el_orden_comun(client, control, elegido):
    html, nombres = _secciones_de_elige_la_posicion(client, control, elegido)

    assert nombres == EN_EL_ORDEN_COMUN
    assert [
        texto(elemento(tipo, "[data-encabezado-de-tipo]"))
        for tipo in elementos(html, "[data-tipo-de-presupuesto]")
    ] == ["Vivienda", "Urbanización"]


def test_elige_la_posicion_no_lista_el_presupuesto_sin_posiciones_ni_su_tipo(client, obra, control):
    # Solo la urbanización tiene partidas de control; la vivienda, publicada, aún no.
    de_los_cuatro_presupuestos(obra, "Banquetas", "Accesos", control=control)
    de_los_cuatro_presupuestos(obra, "Prototipo 10", "Prototipo 2")

    html, nombres = _secciones_de_elige_la_posicion(client, control, contrato(obra, control))

    # El control: los que sí tienen posiciones salen, en su orden.
    assert nombres == ["Accesos", "Banquetas"]
    assert len(elementos(html, "[data-tipo-de-presupuesto]")) == 1
    assert "Prototipo" not in html
    assert elementos(html, "[data-encabezado-de-tipo]") == []


def test_la_estimacion_de_subcontrato_sigue_el_orden_comun(
    obra, control, residente, direccion, elegido, archivos_en_memoria
):
    autorizado(elegido, control, direccion)
    for renglon in contratos.alcance(elegido):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            [f.partida for f in renglon.partidas],
            50,
            maistro=el_maistro(obra),
        )

    def orden(renglones) -> list[tuple[str, str | None]]:
        return [(r.partida.presupuesto.nombre, r.lote and r.lote.nombre) for r in renglones]

    esperado = [
        ("Prototipo 2", "Entrega de Edificio 1"),
        ("Prototipo 2", "Entrega de Edificio 2"),
        ("Prototipo 10", "Entrega de Edificio 1"),
        ("Accesos", None),
        ("Banquetas", None),
    ]
    assert orden(estimaciones.borrador(elegido).renglones) == esperado
    enviada = estimaciones.enviar(control, elegido)
    assert orden(estimaciones.de(enviada).renglones) == esperado


def test_los_lotes_retirados_de_la_estimacion_tambien_siguen_el_orden_comun(
    obra, control, residente, direccion, archivos_en_memoria
):
    # «Prototipo 10» se dio de alta antes: sus lotes tienen el número interno más bajo, y por
    # ese número su Edificio 3 retirado saldría antes que el de «Prototipo 2».
    presupuestos = de_los_cuatro_presupuestos(obra, "Prototipo 10", "Prototipo 2", control=control)
    elegido = contrato(obra, control)
    for nombre in ("Prototipo 10", "Prototipo 2"):
        posicion = vigente.posiciones(presupuestos[nombre])[0]
        contratos.editar(
            elegido.creado_por,
            elegido,
            contratos.Entra(posicion.clave, en_lotes(posicion, 1, 3), PRECIOS[nombre]),
        )
    autorizado(elegido, control, direccion)
    for renglon in contratos.alcance(elegido):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            [f.partida for f in renglon.partidas],
            50,
            maistro=el_maistro(obra),
        )
    # Los dos cambian su Edificio 3 por el 4: el lote del 3 se retira en cada uno.
    for nombre in ("Prototipo 10", "Prototipo 2"):
        publicar_sintetico(
            obra,
            archivo_de_los_cuatro(nombre, renglones=renglones_con_el_4_en_lugar_del_3()),
        )
    retirados = {
        nombre: [lote.nombre for lote in vigente.lotes_retirados(presupuesto)]
        for nombre, presupuesto in presupuestos.items()
    }
    assert retirados == {
        "Prototipo 10": ["Entrega de Edificio 3"],
        "Prototipo 2": ["Entrega de Edificio 3"],
    }

    renglones = estimaciones.borrador(elegido).renglones

    assert [(r.partida.presupuesto.nombre, r.lote.nombre) for r in renglones] == [
        ("Prototipo 2", "Entrega de Edificio 1"),
        ("Prototipo 10", "Entrega de Edificio 1"),
        ("Prototipo 2", "Entrega de Edificio 3"),
        ("Prototipo 10", "Entrega de Edificio 3"),
    ]
