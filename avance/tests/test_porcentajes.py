"""% físico ponderado por el importe de Opus (#196): el de una partida × lote es su paso; el de un
lote, presupuesto u obra, Σ(importe × paso) / Σ importe de sus partidas de control, sin la bolsa
de la obra (#412). Quien la ve lee el importe completo, pero el % es el mismo."""

from decimal import Decimal as D

import pytest

from avance import hoja, porcentajes
from avance.porcentajes import Montos
from avance.tests.utiles import (
    EDIFICIO_DEL_SINTETICO,
    EDIFICIO_SIN_LA_BOLSA,
    con_importes_redondos,
    edificio_1_con_diez,
    el_maistro,
    muro_partido,
)
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

EDIFICIO_1, EDIFICIO_2, EDIFICIO_3 = (f"Entrega de Edificio {n}" for n in (1, 2, 3))


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def redondos(obra, control):
    """Edificio 1: Muros de 100 y Cimentación de 300 (partidas), Limpieza de 500 (sin partida)."""
    return con_importes_redondos(obra, control)


def _partida(presupuesto, nombre, lote):
    return next(
        p for p in vigente.partidas(presupuesto) if p.nombre == nombre and p.lote.nombre == lote
    )


def _del_lote(del_presupuesto, nombre):
    return next(f.avance for f in del_presupuesto.lotes if f.lote.nombre == nombre)


def test_un_lote_pondera_el_paso_de_cada_partida_por_su_importe(
    obra, control, redondos, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_1)],
        100,
        maistro=el_maistro(obra),
    )

    lote = _del_lote(porcentajes.del_presupuesto(redondos), EDIFICIO_1)

    assert lote.porcentaje == 25  # 100 al 100 % y 300 al 0 %


def test_los_conceptos_sin_partida_no_mueven_el_porcentaje_y_se_informan_como_no_cubiertos(
    obra, control, redondos, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_1)],
        100,
        maistro=el_maistro(obra),
    )

    del_presupuesto = porcentajes.del_presupuesto(redondos, montos=Montos.COMPLETOS)

    lote = _del_lote(del_presupuesto, EDIFICIO_1)
    assert lote.porcentaje == 25  # Limpieza (500) no está en el denominador
    assert lote.importe == 400
    assert del_presupuesto.no_entra == porcentajes.NoEntra(True, D("500"))


def test_el_presupuesto_suma_sus_lotes(obra, control, redondos, archivos_en_memoria):
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_1)],
        100,
        maistro=el_maistro(obra),
    )
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Cimentación", EDIFICIO_2)],
        50,
        maistro=el_maistro(obra),
    )

    avance = porcentajes.del_presupuesto(redondos).avance

    # (100 × 100 % + 13,332.4444 × 50 %) / (400 + 2 × 17,772.4444)
    assert round(avance.porcentaje, 4) == round(D("6766.2222") * 100 / D("35944.8888"), 4)
    assert avance.importe is None  # sin montos, ningún importe


def test_el_filtro_por_etapa_suma_solo_los_lotes_de_esa_etapa(
    obra, control, redondos, archivos_en_memoria
):
    lotes = {lote.nombre: lote for lote in vigente.lotes(redondos)}
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(lotes[EDIFICIO_1], manzana=None, etapa=primera)
    ficha_del_lote.cambiar(
        lotes[EDIFICIO_3], manzana=None, etapa=ficha_del_lote.nueva_etapa(obra, "Segunda")
    )
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_1)],
        100,
        maistro=el_maistro(obra),
    )
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_2)],
        100,
        maistro=el_maistro(obra),
    )

    de_la_primera = porcentajes.del_presupuesto(redondos, etapa=primera)
    sin_etapa = porcentajes.del_presupuesto(redondos, etapa=ficha_del_lote.SIN)

    assert [f.lote.nombre for f in de_la_primera.lotes] == [EDIFICIO_1]
    assert de_la_primera.avance.porcentaje == 25
    assert [f.lote.nombre for f in sin_etapa.lotes] == [EDIFICIO_2]
    assert sin_etapa.avance.porcentaje == D("4440.00") * 100 / EDIFICIO_SIN_LA_BOLSA


def test_el_filtro_por_manzana_cuenta_sin_manzana_como_un_valor(obra, control, redondos):
    lotes = {lote.nombre: lote for lote in vigente.lotes(redondos)}
    ficha_del_lote.cambiar(
        lotes[EDIFICIO_2], manzana=ficha_del_lote.nueva_manzana(obra, "M1"), etapa=None
    )

    sin_manzana = porcentajes.del_presupuesto(redondos, manzana=ficha_del_lote.SIN)

    assert [f.lote.nombre for f in sin_manzana.lotes] == [EDIFICIO_1, EDIFICIO_3]


@pytest.fixture
def urbanizacion(obra, control):
    """Sin lotes: los tres «Entrega de Edificio n» son sus partidas (17,896.80 cada una)."""
    presupuesto = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    elegidos = [renglon_de_opus(presupuesto, opus_id) for opus_id in (10, 20, 30)]
    partidas.elegir(control, presupuesto, elegidos)
    return presupuesto


def test_la_obra_suma_sus_presupuestos_y_en_urbanizacion_cuentan_sus_partidas(
    obra, control, redondos, urbanizacion, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_1)],
        100,
        maistro=el_maistro(obra),
    )
    edificio_1 = next(p for p in vigente.partidas(urbanizacion) if p.nombre == EDIFICIO_1)
    capturar_con_foto(
        archivos_en_memoria, control, obra, [edificio_1], 100, maistro=el_maistro(obra)
    )

    de_la_obra = porcentajes.de_la_obra(obra, montos=Montos.COMPLETOS)

    assert [p.presupuesto for p in de_la_obra.presupuestos] == [redondos, urbanizacion]
    vivienda, areas = de_la_obra.vivienda, de_la_obra.urbanizacion
    assert vivienda.avance.importe == D("400") + 2 * EDIFICIO_DEL_SINTETICO
    assert areas.avance.importe == 3 * EDIFICIO_DEL_SINTETICO
    # El % va sin la bolsa, aunque a quien la ve se le muestre el importe completo.
    assert round(vivienda.avance.porcentaje, 4) == round(
        100 * D("100") / (D("400") + 2 * EDIFICIO_SIN_LA_BOLSA), 4
    )
    assert round(areas.avance.porcentaje, 4) == round(D("100") / 3, 4)
    # Cada una avisa lo suyo: la Limpieza es de la vivienda y las áreas se cubren todas.
    assert vivienda.no_entra == porcentajes.NoEntra(True, D("500"))
    assert areas.no_entra == porcentajes.NoEntra(False, D("0"))


def test_la_obra_lista_la_vivienda_antes_que_una_urbanizacion_de_nombre_anterior(
    obra, control, redondos
):
    """«Accesos y vialidades» va antes en el alfabeto que la vivienda: por nombre iría primero."""
    accesos = publicar_sintetico(obra, de_otro_archivo("Accesos y vialidades")).presupuesto
    assert accesos.nombre < redondos.nombre

    de_la_obra = porcentajes.de_la_obra(obra)

    assert [p.presupuesto for p in de_la_obra.presupuestos] == [redondos, accesos]


def test_con_un_filtro_la_obra_cuenta_solo_lotes(
    obra, control, redondos, urbanizacion, archivos_en_memoria
):
    """ADR 0024: el Edificio 1 de la vivienda, en su etapa, va al 25 %. Las áreas, al 100 %, no
    tienen etapa ni manzana: si contaran, entrarían en «Sin etapa» y en «Sin manzana»."""
    areas = vigente.partidas(urbanizacion)
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    lote_1 = next(lote for lote in vigente.lotes(redondos) if lote.nombre == EDIFICIO_1)
    ficha_del_lote.cambiar(lote_1, manzana=None, etapa=primera)
    maistro = el_maistro(obra)
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_1)],
        100,
        maistro=maistro,
    )
    capturar_con_foto(archivos_en_memoria, control, obra, areas, 100, maistro=maistro)

    de_la_primera = porcentajes.de_la_obra(obra, etapa=primera)
    assert de_la_primera.vivienda.avance.porcentaje == 25
    assert de_la_primera.urbanizacion is None
    sin_etapa = porcentajes.de_la_obra(obra, etapa=ficha_del_lote.SIN)
    assert sin_etapa.vivienda.avance.porcentaje == 0
    # Los tres edificios, sin manzana: 100 de 400 + 2 × 17,772.4444.
    sin_manzana = porcentajes.de_la_obra(obra, manzana=ficha_del_lote.SIN)
    assert round(sin_manzana.vivienda.avance.porcentaje, 4) == (
        round(100 * D("100") / (D("400") + 2 * EDIFICIO_SIN_LA_BOLSA), 4)
    )
    # Control: sin filtro, las áreas sí salen, en su propia cifra, y la de vivienda es la misma.
    sin_filtro = porcentajes.de_la_obra(obra)
    assert sin_filtro.urbanizacion.avance.porcentaje == 100
    assert sin_filtro.vivienda.avance.porcentaje == sin_manzana.vivienda.avance.porcentaje


def test_quien_no_ve_la_bolsa_ve_los_importes_sin_lo_que_va_en_porcentaje(
    obra, control, redondos, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_2)],
        100,
        maistro=el_maistro(obra),
    )

    sin_bolsa = porcentajes.del_presupuesto(redondos, montos=Montos.SIN_BOLSA)
    completos = porcentajes.del_presupuesto(redondos, montos=Montos.COMPLETOS)

    # Edificio 2: Muros 40 m2 × 111.00 y Firme 120.004 m2 × 111.10, sin la herramienta menor.
    assert _del_lote(sin_bolsa, EDIFICIO_2).importe == D("4440.00") + D("13332.4444")
    assert _del_lote(completos, EDIFICIO_2).importe == EDIFICIO_DEL_SINTETICO
    # El % es el mismo para todos: sin la bolsa (Muros del 2: 4,440.00), no con el importe completo
    # que se le muestra a quien la ve (4,536.00), que daría otra cifra.
    sin_la_bolsa = D("4440.00") * 100 / (D("400") + 2 * EDIFICIO_SIN_LA_BOLSA)
    assert round(completos.avance.porcentaje, 4) == round(sin_la_bolsa, 4)
    assert sin_bolsa.avance.porcentaje == completos.avance.porcentaje


def test_dentro_de_un_lote_cada_etiqueta_tiene_su_porcentaje(obra, control, archivos_en_memoria):
    # Edificio 1, sin la bolsa: Cimentación 13,332.4444, Muros 4,440 y ocho más de 111 cada una.
    diez = edificio_1_con_diez(obra, control)
    muro_pb, losa_pb = diez[2], diez[3]
    capturar_con_foto(
        archivos_en_memoria, control, obra, [muro_pb, losa_pb], 100, maistro=el_maistro(obra)
    )

    de_la_hoja = porcentajes.de_la_hoja(hoja.de(muro_pb.presupuesto, muro_pb.lote))

    por_etiqueta = {grupo.etiqueta: avance.porcentaje for grupo, avance in de_la_hoja.grupos}
    assert round(por_etiqueta["PB"], 2) == D("66.67")  # dos de las tres de PB, del mismo importe
    assert por_etiqueta["N1"] == por_etiqueta["Todo el edificio"] == 0
    assert round(de_la_hoja.avance.porcentaje, 4) == round(D("222") * 100 / D("18660.4444"), 4)


def test_por_posicion_pondera_la_partida_en_todos_los_lotes(
    obra, control, redondos, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_partida(redondos, "Muros", EDIFICIO_2)],
        100,
        maistro=el_maistro(obra),
    )

    por_posicion = {p.nombre: a for p, a in porcentajes.por_posicion(redondos)}

    # Muros: 100 en el Edificio 1 y 4,440 en el 2 y en el 3, sin la bolsa.
    assert list(por_posicion) == ["Cimentación", "Muros"]
    assert round(por_posicion["Muros"].porcentaje, 4) == round(D("4440") * 100 / D("8980"), 4)
    assert por_posicion["Cimentación"].porcentaje == 0


def test_el_fierro_de_un_muro_partido_al_100_sube_lo_que_vale_y_no_un_tercio_del_muro(
    obra, control, archivos_en_memoria
):
    # «MURO N1» partido: molde $97 mil, fierro $133 mil y colado $215 mil en cada edificio.
    muro = muro_partido(obra, control, edificios=2)
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [muro.en(muro.fierro, 1)],
        100,
        maistro=el_maistro(obra),
    )

    del_presupuesto = porcentajes.del_presupuesto(muro.presupuesto, montos=Montos.COMPLETOS)

    edificio_1 = _del_lote(del_presupuesto, EDIFICIO_1)
    # 133 de 445 (29.89 %), no un tercio del muro (33.33 %).
    assert round(edificio_1.porcentaje, 4) == round(D("133000") * 100 / D("445000"), 4)
    assert edificio_1.importe == D("445000")
    assert _del_lote(del_presupuesto, EDIFICIO_2).porcentaje == 0
    assert round(del_presupuesto.avance.porcentaje, 4) == round(D("133000") * 100 / D("890000"), 4)
    assert del_presupuesto.no_entra.importe == 2 * D("222500")  # «MURO N2» de los dos edificios
    por_posicion = {p.nombre: a.porcentaje for p, a in porcentajes.por_posicion(muro.presupuesto)}
    assert por_posicion == {
        "MURO N1 › Cimbra de muro": 0,
        "MURO N1 › Malla electrosoldada en muro": 50,
        "MURO N1 › Concreto en muro": 0,
    }
