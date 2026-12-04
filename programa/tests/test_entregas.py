"""Programa de entregas (#218): la fecha comprometida de cada lote del contrato con su historial,
su entrega y el semáforo, y la leyenda de entregas. Hoy es el martes 20/10/2026."""

import datetime

import pytest

from cobro import contratos
from cobro.tests.utiles import contrato
from cuentas.fechas import fecha as escrita
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, lotificacion, vigente
from presupuesto.lotificacion import CambioDeNivelRechazado
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from programa import entregas
from programa.entregas import Estado, ProgramaDeEntregasRechazado
from programa.models import Entrega

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 20)
AYER = HOY - datetime.timedelta(days=1)
MANANA = HOY + datetime.timedelta(days=1)
DICIEMBRE = datetime.date(2026, 12, 15)
ENERO = datetime.date(2027, 1, 29)
MARZO = datetime.date(2027, 3, 31)


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


def _con_lotes(obra, edificios: int):
    presupuesto = publicar_sintetico(
        obra, con_edificios(edificios), nivel_de_lotificacion=2
    ).presupuesto
    lotes = vigente.lotes(presupuesto)
    elegido = contrato(obra)
    contratos.agregar_lotes(elegido, lotes)
    return presupuesto, elegido, lotes


@pytest.fixture
def diez(obra):
    """Un contrato con los 10 edificios de un presupuesto; devuelve (contrato, lotes)."""
    _, elegido, lotes = _con_lotes(obra, 10)
    return elegido, lotes


def _fila(contrato, lote) -> entregas.Fila:
    return next(f for f in entregas.lotes(contrato) if f.lote == lote)


def test_poner_fecha_por_primera_vez_a_los_lotes_de_una_etapa_no_pide_motivo(obra, control, diez):
    elegido, lotes = diez
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    for lote in lotes[:5]:
        ficha_del_lote.cambiar(lote, manzana=None, etapa=primera)
    de_la_etapa = [lote for lote in lotes if lote.etapa_id == primera.pk]

    cambiados = entregas.comprometer(control, elegido, de_la_etapa, DICIEMBRE)

    assert cambiados == lotes[:5]
    for lote in lotes[:5]:
        (registro,) = entregas.historial(lote)
        assert (registro.anterior, registro.nueva, registro.motivo) == (None, DICIEMBRE, "")
        assert registro.registrado_por == control
    assert [f.fecha for f in entregas.lotes(elegido)] == [DICIEMBRE] * 5 + [None] * 5


def test_cambiar_la_fecha_de_los_que_ya_tenian_pide_un_motivo_y_guarda_la_anterior(control, diez):
    elegido, lotes = diez
    entregas.comprometer(control, elegido, lotes[:3], DICIEMBRE)

    with pytest.raises(ProgramaDeEntregasRechazado, match="motivo del cambio: 3 lotes ya tenían"):
        entregas.comprometer(control, elegido, lotes[:3], ENERO, "  ")
    entregas.comprometer(control, elegido, lotes[:3], ENERO, "El cliente movió la entrega.")

    for lote in lotes[:3]:
        _, cambio = entregas.historial(lote)
        assert (cambio.anterior, cambio.nueva) == (DICIEMBRE, ENERO)
        assert cambio.motivo == "El cliente movió la entrega."
        assert _fila(elegido, lote).fecha == ENERO


def test_si_alguno_de_los_marcados_ya_tenia_fecha_se_pide_motivo_para_todos(control, diez):
    elegido, lotes = diez
    entregas.comprometer(control, elegido, [lotes[0]], DICIEMBRE)

    with pytest.raises(ProgramaDeEntregasRechazado, match="1 lote ya tenía"):
        entregas.comprometer(control, elegido, lotes[:4], ENERO)

    assert [f.fecha for f in entregas.lotes(elegido)][:4] == [DICIEMBRE, None, None, None]


def test_la_misma_fecha_que_ya_tenia_no_cambia_nada_ni_pide_motivo(control, diez):
    elegido, lotes = diez
    entregas.comprometer(control, elegido, lotes[:2], DICIEMBRE)

    assert entregas.comprometer(control, elegido, lotes[:3], DICIEMBRE) == [lotes[2]]
    assert len(entregas.historial(lotes[0])) == 1


def test_la_fecha_original_de_un_lote_cambiado_dos_veces_es_la_primera(control, diez):
    elegido, lotes = diez
    entregas.comprometer(control, elegido, [lotes[0]], DICIEMBRE)
    entregas.comprometer(control, elegido, [lotes[0]], ENERO, "Lluvias.")
    entregas.comprometer(control, elegido, [lotes[0]], MARZO, "Cambio del cliente.")

    fila = _fila(elegido, lotes[0])

    assert (fila.original, fila.fecha, fila.cambios) == (DICIEMBRE, MARZO, 2)
    assert [r.nueva for r in entregas.historial(lotes[0])] == [DICIEMBRE, ENERO, MARZO]


def test_la_entrega_del_lote_7_bloquea_su_fecha_y_no_admite_otra(control, diez):
    elegido, lotes = diez
    septimo = lotes[6]
    entregas.comprometer(control, elegido, [septimo], DICIEMBRE)

    entrega = entregas.entregar(control, elegido, septimo, AYER)

    assert (entrega.fecha_del_acta, entrega.registrada_por) == (AYER, control)
    with pytest.raises(ProgramaDeEntregasRechazado, match="ya se entregó"):
        entregas.comprometer(control, elegido, [septimo], ENERO, "Se movió.")
    with pytest.raises(ProgramaDeEntregasRechazado, match="ya tiene su entrega"):
        entregas.entregar(control, elegido, septimo, HOY)
    assert _fila(elegido, septimo).fecha == DICIEMBRE
    assert Entrega.objects.filter(lote=septimo).count() == 1


def test_un_lote_entregado_rechaza_el_cambio_en_masa_de_todos_sin_tocar_a_los_demas(control, diez):
    elegido, lotes = diez
    entregas.entregar(control, elegido, lotes[6], HOY)

    with pytest.raises(ProgramaDeEntregasRechazado, match="«Entrega de Edificio 7» ya se entregó"):
        entregas.comprometer(control, elegido, lotes, DICIEMBRE)

    assert {f.fecha for f in entregas.lotes(elegido)} == {None}


def test_la_fecha_del_acta_es_obligatoria_y_no_puede_ser_despues_de_hoy(control, diez):
    elegido, lotes = diez

    with pytest.raises(ProgramaDeEntregasRechazado, match="fecha del acta"):
        entregas.entregar(control, elegido, lotes[0], None)
    with pytest.raises(ProgramaDeEntregasRechazado, match="después de hoy"):
        entregas.entregar(control, elegido, lotes[0], MANANA)

    assert not Entrega.objects.exists()


def test_comprometer_pide_fecha_y_al_menos_un_lote(control, diez):
    elegido, lotes = diez

    with pytest.raises(ProgramaDeEntregasRechazado, match="Escribe la fecha"):
        entregas.comprometer(control, elegido, lotes, None)
    with pytest.raises(ProgramaDeEntregasRechazado, match="al menos un lote"):
        entregas.comprometer(control, elegido, [], DICIEMBRE)


def test_un_lote_de_otro_contrato_no_se_toca(obra, control):
    presupuesto = publicar_sintetico(obra, con_edificios(2), nivel_de_lotificacion=2).presupuesto
    uno, dos = vigente.lotes(presupuesto)
    primero, segundo = contrato(obra, "INF-0001"), contrato(obra, "INF-0002")
    contratos.agregar_lotes(primero, [uno])
    contratos.agregar_lotes(segundo, [dos])

    with pytest.raises(ProgramaDeEntregasRechazado, match="no es del Contrato INF-0001"):
        entregas.comprometer(control, primero, [dos], DICIEMBRE)
    with pytest.raises(ProgramaDeEntregasRechazado, match="no es del Contrato INF-0001"):
        entregas.entregar(control, primero, dos, HOY)


def test_un_lote_retirado_se_muestra_y_ya_no_cambia(obra, control):
    presupuesto, elegido, lotes = _con_lotes(obra, 3)
    entregas.comprometer(control, elegido, [lotes[2]], DICIEMBRE)
    publicar_sintetico(obra, con_edificios(2), presupuesto=presupuesto)

    fila = _fila(elegido, lotes[2])

    assert fila.retirado and fila.fecha == DICIEMBRE
    with pytest.raises(ProgramaDeEntregasRechazado, match="retirado"):
        entregas.comprometer(control, elegido, [lotes[2]], ENERO, "x")
    with pytest.raises(ProgramaDeEntregasRechazado, match="retirado"):
        entregas.entregar(control, elegido, lotes[2], HOY)


@pytest.mark.parametrize(
    ("fecha", "entregado", "esperado"),
    [
        (AYER, False, Estado.VENCIDO),
        (HOY, False, Estado.EN_FECHA),
        (MANANA, False, Estado.EN_FECHA),
        (AYER, True, Estado.ENTREGADO),
        (None, False, Estado.SIN_FECHA),
    ],
)
def test_el_semaforo(control, diez, fecha, entregado, esperado):
    elegido, lotes = diez
    if fecha:
        entregas.comprometer(control, elegido, [lotes[0]], fecha)
    if entregado:
        entregas.entregar(control, elegido, lotes[0], AYER)

    assert _fila(elegido, lotes[0]).estado == esperado


def test_la_leyenda_agrupa_47_lotes_con_3_fechas_y_2_sin_fecha_en_4_grupos(obra, control):
    _, elegido, lotes = _con_lotes(obra, 47)
    entregas.comprometer(control, elegido, lotes[:20], ENERO)
    entregas.comprometer(control, elegido, lotes[20:35], DICIEMBRE)
    entregas.comprometer(control, elegido, lotes[35:45], MARZO)
    entregas.entregar(control, elegido, lotes[0], HOY)

    grupos = entregas.leyenda(entregas.lotes(elegido))

    assert [(g.clave, g.etiqueta, g.cuenta) for g in grupos] == [
        (DICIEMBRE, escrita(DICIEMBRE), 15),
        (ENERO, escrita(ENERO), 20),
        (MARZO, escrita(MARZO), 10),
        (None, "Sin fecha comprometida", 2),
    ]
    assert [f.lote for f in grupos[-1].filas] == lotes[45:]


def test_la_leyenda_deja_fuera_a_los_retirados(obra, control):
    presupuesto, elegido, lotes = _con_lotes(obra, 3)
    entregas.comprometer(control, elegido, lotes, DICIEMBRE)
    publicar_sintetico(obra, con_edificios(2), presupuesto=presupuesto)

    (grupo,) = entregas.leyenda(entregas.lotes(elegido))

    assert [f.lote for f in grupo.filas] == lotes[:2]


def test_un_lote_con_fecha_comprometida_ya_no_sale_del_contrato(control, diez):
    elegido, lotes = diez
    entregas.comprometer(control, elegido, [lotes[0]], DICIEMBRE)

    with pytest.raises(contratos.ContratoRechazado, match="programa de entregas"):
        contratos.quitar_lote(elegido, lotes[0])
    contratos.quitar_lote(elegido, lotes[1])

    assert [f.lote for f in contratos.lotes(elegido)] == [lotes[0], *lotes[2:]]


def test_un_lote_entregado_ya_no_sale_del_contrato(control, diez):
    elegido, lotes = diez
    entregas.entregar(control, elegido, lotes[0], HOY)

    with pytest.raises(contratos.ContratoRechazado, match="programa de entregas"):
        contratos.quitar_lote(elegido, lotes[0])


def test_el_programa_de_entregas_es_un_uso_del_lote_para_la_lotificacion(obra, control):
    presupuesto, elegido, lotes = _con_lotes(obra, 2)
    entregas.comprometer(control, elegido, [lotes[0]], DICIEMBRE)

    assert "programa de entregas" in lotificacion.usos(presupuesto)[lotes[0]]
    with pytest.raises(CambioDeNivelRechazado):
        lotificacion.cambiar_nivel(control, presupuesto, None)
