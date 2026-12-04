"""Una partida de varios conceptos (ADR 0020, spec #375) se requisita, se pide y se nombra en las
compras previas como cualquier otra partida de control.

Los datos (`c`) son la cimentación de `con_cimentacion_y_losas` en tres edificios, con las
cuatro contraligas de «CIMENTACION EDIFICIO» juntas en «Contraligas». Su concreto viene de las
cuatro, con cantidades distintas: la CT-0 25x40 trae 31.4266 m3, la CT-0 25x35 0.9952, la CT-2
0.5664 y la CT-3 2.3636, 35.3518 m3 juntas. La losa plana, que va entre la primera y las otras
tres, trae 61.00575 m3 más y es su propia partida. El Edificio 3 no trae la CT-2: su réplica junta
las otras tres, 34.7854 m3. Las compras previas (`dos`) llevan otra partida de varios conceptos
en el mismo agrupador."""

import datetime
import io
import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import previas, requisiciones, saldo
from compras.tests.libros import llenar, renglones
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    EXCAVACION,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    losa,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@dataclass
class Cimentacion:
    obra: object
    control: object
    residente: object
    compras: object
    contraligas: list[PartidaDeControl]  # la del Edificio 1 y sus réplicas en el 2 y el 3
    losa_plana: PartidaDeControl  # la del Edificio 1, partida de concepto

    def insumo(self, clave: str) -> Insumo:
        return Insumo.objects.get(obra=self.obra, clave=clave)


def _usuarios(obra) -> dict:
    """Control de obra, un residente y compras, asignados en la obra."""
    usuarios = {}
    for rol, clave in (
        ("control", "control-de-obra"),
        ("residente", "residente"),
        ("compras", "compras"),
    ):
        usuarios[rol] = crear_usuario(rol)
        asignar(usuarios[rol], clave, obra)
    return usuarios


def _de_la_cimentacion(presupuesto, *cuales) -> list:
    """Esos conceptos de la «CIMENTACION EDIFICIO» del Edificio 1."""
    return [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in cuales]


@pytest.fixture
def c() -> Cimentacion:
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra, edificios=3, sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)]
    )
    usuarios = _usuarios(obra)
    control = usuarios["control"]
    contraligas = _de_la_cimentacion(presupuesto, *CONTRALIGAS)
    juntas = partidas.juntar(control, presupuesto, contraligas, "Contraligas").creadas
    losa_plana = _de_la_cimentacion(presupuesto, LOSA_PLANA)
    (losa_plana, *_) = partidas.elegir(control, presupuesto, losa_plana).creadas
    return Cimentacion(obra, contraligas=juntas, losa_plana=losa_plana, **usuarios)


def test_el_saldo_del_concreto_es_la_suma_de_las_explosiones_de_sus_conceptos(c):
    concreto = c.insumo("MAT-CONCRETO")

    # Las cuatro contraligas en los Edificios 1 y 2; en el 3, las tres que trae.
    assert [saldo.de(p, concreto).por_requisitar for p in c.contraligas] == [
        D("35.3518"),
        D("35.3518"),
        D("34.7854"),
    ]
    # Control: la losa plana, que va entre ellas, es de su partida.
    assert saldo.de(c.losa_plana, concreto).por_requisitar == D("61.00575")


def test_un_renglon_de_requisicion_se_compara_contra_la_explosion_sumada(c):
    concreto = c.insumo("MAT-CONCRETO")
    edificio_1, _, edificio_3 = c.contraligas
    requisicion = requisiciones.crear(c.residente, c.obra)

    # Justo lo de las cuatro en el Edificio 1: no pide motivo.
    (justo,) = requisiciones.agregar(requisicion, [edificio_1], concreto, D("35.3518"))
    # En el Edificio 3, una diezmilésima más que lo de sus tres sí lo pide.
    with pytest.raises(requisiciones.FaltaMotivo) as falta:
        requisiciones.agregar(requisicion, [edificio_3], concreto, D("34.7855"))
    assert falta.value.exceso == D("0.0001")
    (rebasa,) = requisiciones.agregar(
        requisicion, [edificio_3], concreto, D("34.7855"), motivo="Desperdicio en el colado"
    )

    requisiciones.enviar(c.residente, requisicion)

    justo.refresh_from_db()
    rebasa.refresh_from_db()
    assert (justo.exceso, rebasa.exceso) == (None, D("0.0001"))


def test_la_captura_muestra_lo_por_requisitar_de_los_lotes_elegidos_segun_su_explosion_sumada(
    client, c
):
    concreto = c.insumo("MAT-CONCRETO")
    edificio_1, _, edificio_3 = c.contraligas
    borrador = requisiciones.crear(c.residente, c.obra)
    client.force_login(c.residente)
    url = reverse("compras:agregar", args=[borrador.pk])

    html = client.get(f"{url}?p={edificio_1.pk}&p={edificio_3.pk}&insumo={concreto.pk}").text

    # Las cuatro contraligas del Edificio 1 y las tres del 3: 35.3518 + 34.7854.
    bloque = elemento(html, f"[data-insumo={concreto.pk}]")
    assert _texto(elemento(bloque, "[data-muestra=cifra]")) == "70.1372"


def _texto(html: str) -> str:
    return re.sub(r"<[^>]*>", "", html).strip()


# Compras previas: la hoja Partidas de la plantilla y la carga del Excel.


@dataclass
class DosJuntas:
    obra: object
    compras: object
    presupuesto: str  # su nombre, como lo escribe la plantilla
    contraligas: list[PartidaDeControl]  # la del Edificio 1 y su réplica en el 2
    excavacion_y_losa: list[PartidaDeControl]


@pytest.fixture
def dos() -> DosJuntas:
    """Dos partidas de varios conceptos en la «CIMENTACION EDIFICIO» de dos edificios: las cuatro
    contraligas y, junto con la excavación, la losa plana que va entre ellas. «LOSA N1» es
    partida de su agrupador, con nombre corto."""
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    usuarios = _usuarios(obra)
    control = usuarios["control"]
    contraligas = _de_la_cimentacion(presupuesto, *CONTRALIGAS)
    contraligas = partidas.juntar(control, presupuesto, contraligas, "Contraligas").creadas
    excavacion_y_losa = _de_la_cimentacion(presupuesto, EXCAVACION, LOSA_PLANA)
    excavacion_y_losa = partidas.juntar(
        control, presupuesto, excavacion_y_losa, "Excavación y losa"
    ).creadas
    losa_n1 = renglon_de_opus(presupuesto, losa(1, 1))
    partidas.elegir(control, presupuesto, [losa_n1], nombres={losa_n1: "Primer nivel"})
    return DosJuntas(obra, usuarios["compras"], presupuesto.nombre, contraligas, excavacion_y_losa)


def test_la_hoja_partidas_la_nombra_con_la_ruta_de_su_agrupador_y_su_nombre_corto(dos):
    plantilla = previas.plantilla(dos.obra)

    assert renglones(plantilla, "Partidas") == [
        (dos.presupuesto, f"Entrega de Edificio {n}", ruta)
        for n in (1, 2)
        for ruta in (
            "CIMENTACION EDIFICIO › Excavación y losa",
            "CIMENTACION EDIFICIO › Contraligas",
            # Control: la partida de un agrupador se nombra con su ruta, sin su nombre corto.
            "LOSA N1",
        )
    ]


CONCRETO = {
    "clave": "MAT-CONCRETO",
    "cantidad": 5,
    "unidad": "m3",
    "precio": 2350,
    "fecha": datetime.date(2026, 8, 14),
    "proveedor": "Concretos del Arboleda",
    "referencia": "F-881",
}


def test_la_carga_encuentra_la_partida_por_ese_nombre_y_le_asigna_la_compra(dos):
    plantilla = previas.plantilla(dos.obra)
    en_el_2 = {**CONCRETO, "presupuesto": dos.presupuesto, "lote": "Entrega de Edificio 2"}
    # La ruta del agrupador sola no nombra a ninguna de las dos.
    solo_el_agrupador = {**en_el_2, "partida": "CIMENTACION EDIFICIO"}
    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(dos.compras, dos.obra, io.BytesIO(llenar(plantilla, solo_el_agrupador)))
    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (
            2,
            f"No hay partida de control «CIMENTACION EDIFICIO» en «{dos.presupuesto}», lote "
            "«Entrega de Edificio 2» (ver la hoja Partidas).",
        )
    ]

    con_su_nombre = {**en_el_2, "partida": "CIMENTACION EDIFICIO › Contraligas"}
    (compra,) = previas.cargar(dos.compras, dos.obra, io.BytesIO(llenar(plantilla, con_su_nombre)))

    edificio_1, edificio_2 = dos.contraligas
    assert (compra.partida, compra.lote) == (edificio_2, edificio_2.lote)
    # Descuenta sus 5 m3 de los 35.3518 de las contraligas del Edificio 2; no de las del 1 ni de
    # la otra partida de su agrupador.
    assert [
        saldo.de(p, compra.insumo).por_requisitar
        for p in (edificio_1, edificio_2, dos.excavacion_y_losa[1])
    ] == [D("35.3518"), D("30.3518"), D("61.00575")]
