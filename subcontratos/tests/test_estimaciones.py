"""Estimación de subcontrato (#227): el borrador que se arma al abrirlo con los incrementos de
paso validados, el periodo propuesto, el envío que congela, la autorización de dirección y el
arrastre de lo que bajó. La carátula, en `test_caratula.py`."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance import capturas
from avance.tests.utiles import el_maistro, muro_partido
from cuentas.models import Cambio, Rol
from obras.asignaciones import asignar_rol
from obras.models import AvisoRecibido
from obras.tests.utiles import avisos_de, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    CONCRETO,
    MALLA,
    con_edificios,
    con_muros_de_conceptos,
    concepto_del_muro,
    prototipo_de_cuatro_niveles,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)
from subcontratos import contratos, devengado, estimaciones
from subcontratos.models import EstadoDeEstimacion, EstimacionDeSubcontrato
from subcontratos.tests.utiles import (
    HERRERIA,
    NO_SE_JUSTIFICA,
    autorizado,
    capturado,
    con_alcance,
    con_rol,
    contrato,
    en_lotes,
    estimacion_autorizada,
    solo_con,
)
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

SIN_IVA = {"iva": D("0"), "retencion": D("0")}


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _dia(dia: int) -> datetime.date:
    return datetime.date(2026, 10, dia)


def _renglones(contenido) -> list[tuple[str, int, int, D]]:
    return [(r.partida.nombre, r.anterior, r.paso, r.importe) for r in contenido.renglones]


@pytest.fixture
def pb(muros):
    return muros["Muro PB"]


@pytest.fixture
def del_block(obra, control, residente, direccion, pb, time_machine, archivos_en_memoria):
    """Un subcontrato sin IVA de «Muro PB» en el edificio 1 a 1 000, autorizado el día 6 con la
    partida capturada en 25 (su paso base)."""
    _hoy(time_machine, 5)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 25, maistro=el_maistro(obra)
    )
    elegido = con_alcance(contrato(obra, control, **SIN_IVA), pb, D("1000"), 1)
    _hoy(time_machine, 6)
    return autorizado(elegido, control, direccion)


def test_paga_el_incremento_desde_el_paso_base_y_lo_que_baja_entra_negativo(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 9)
    primera = estimaciones.borrador(del_block)
    assert _renglones(primera) == [("Muro PB", 25, 75, D("500.00"))]
    assert primera.importe == D("500.00")
    assert estimacion_autorizada(del_block, control, direccion).numero == 1

    _hoy(time_machine, 12)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 100, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 13)
    assert _renglones(estimaciones.borrador(del_block)) == [("Muro PB", 75, 100, D("250.00"))]
    assert estimacion_autorizada(del_block, control, direccion).numero == 2

    _hoy(time_machine, 15)
    capturas.capturar(
        residente, obra, en_lotes(pb, 1), 50, motivo="Se demolió", maistro=el_maistro(obra)
    )
    _hoy(time_machine, 16)
    tercera = estimaciones.borrador(del_block)
    assert _renglones(tercera) == [("Muro PB", 100, 50, D("-500.00"))]
    assert tercera.estimacion.numero == 3


def test_entra_todo_lo_validado_hasta_el_fin_del_periodo_que_no_se_ha_estimado(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 7)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 50, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 9)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 10)

    estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(8), fin=_dia(8))
    # Lo del 7 entra aunque es de antes del inicio (sin periodos cerrados); lo del 9, no.
    assert _renglones(estimaciones.borrador(del_block)) == [("Muro PB", 25, 50, D("250.00"))]
    estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(8), fin=_dia(9))
    assert _renglones(estimaciones.borrador(del_block)) == [("Muro PB", 25, 75, D("500.00"))]


def test_lo_que_captura_control_de_obra_cuenta_de_inmediato_en_el_paso_y_en_el_borrador(
    obra, control, pb, del_block, time_machine, archivos_en_memoria
):
    # Sin avance reportado ni validación (ADR 0017): la captura de la constructora cuenta el
    # mismo día en que se guarda, sin maistro por ser del contratista.
    _hoy(time_machine, 8)
    (del_contrato,) = capturar_con_foto(archivos_en_memoria, control, obra, en_lotes(pb, 1), 50)
    capturar_con_foto(
        archivos_en_memoria, control, obra, en_lotes(pb, 2), 75, maistro=el_maistro(obra)
    )  # otro edificio, fuera del contrato

    assert del_contrato.maistro is None
    (del_1,) = en_lotes(pb, 1)
    assert capturas.pasos([del_1]) == {(del_1.pk, del_1.lote_id): 50}
    borrador = estimaciones.borrador(del_block)
    assert borrador.fin == _dia(8)
    assert _renglones(borrador) == [("Muro PB", 25, 50, D("250.00"))]


def test_el_periodo_del_subcontrato_va_de_la_fecha_de_alta_o_el_fin_de_la_anterior_a_hoy(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 9)
    assert estimaciones.periodo_propuesto(del_block) == (_dia(5), _dia(9))
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(5), fin=_dia(9))
    estimacion_autorizada(del_block, control, direccion)

    _hoy(time_machine, 14)
    assert estimaciones.periodo_propuesto(del_block) == (_dia(10), _dia(14))
    borrador = estimaciones.borrador(del_block)
    assert (borrador.inicio, borrador.fin) == (_dia(10), _dia(14))
    with pytest.raises(estimaciones.EstimacionRechazada, match="fin antes del inicio"):
        estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(14), fin=_dia(10))


def test_la_fecha_de_alta_del_periodo_es_el_dia_de_la_obra_aunque_en_utc_ya_sea_el_siguiente(
    obra, control, time_machine
):
    # El 5 a las 23:30 en la obra: en UTC ya es el 6.
    time_machine.move_to(datetime.datetime(2026, 10, 6, 5, 30, tzinfo=datetime.UTC), tick=False)
    subcontrato = contrato(obra, control, **SIN_IVA)
    _hoy(time_machine, 9)

    assert estimaciones.periodo_propuesto(subcontrato) == (_dia(5), _dia(9))


def test_el_periodo_no_termina_despues_de_hoy_ni_empieza_antes_del_fin_de_la_anterior(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 9)
    capturar_con_foto(archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75)
    with pytest.raises(estimaciones.EstimacionRechazada, match="termina después de hoy"):
        estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(5), fin=_dia(10))
    estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(5), fin=_dia(9))
    estimacion_autorizada(del_block, control, direccion)

    _hoy(time_machine, 20)
    with pytest.raises(estimaciones.EstimacionRechazada, match="Estimación 1 llega al 09/10/2026"):
        estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(9), fin=_dia(20))
    estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(10), fin=_dia(20))
    borrador = estimaciones.borrador(del_block)
    assert (borrador.inicio, borrador.fin) == (_dia(10), _dia(20))


def test_si_la_anterior_llega_a_hoy_el_borrador_no_propone_periodo_ni_se_envia(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 9)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    assert estimacion_autorizada(del_block, control, direccion).fin == _dia(9)
    # Lo que se captura el mismo día, después de enviarla, ya no cabe en ningún periodo de hoy.
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 100, maistro=el_maistro(obra)
    )

    assert estimaciones.periodo_propuesto(del_block) is None
    sin_periodo = estimaciones.borrador(del_block)
    assert (sin_periodo.inicio, sin_periodo.fin, sin_periodo.renglones) == (None, None, [])
    porque = "La Estimación 1 llega al 09/10/2026: la siguiente se estima a partir del 10/10/2026."
    assert sin_periodo.por_que_no_se_envia == porque
    with pytest.raises(estimaciones.EstimacionRechazada) as rechazo:
        estimaciones.enviar(control, del_block)
    assert str(rechazo.value) == porque

    _hoy(time_machine, 10)  # control: al día siguiente sí cabe, y entra lo del 9
    assert estimaciones.periodo_propuesto(del_block) == (_dia(10), _dia(10))
    siguiente = estimaciones.borrador(del_block)
    assert _renglones(siguiente) == [("Muro PB", 75, 100, D("250.00"))]
    assert siguiente.enviable


def test_el_periodo_del_destajo_es_la_ultima_semana_terminada_que_dice_la_fuente(
    obra, control, time_machine
):
    _hoy(time_machine, 21)
    destajo = contrato(obra, control, tipo="destajo", **SIN_IVA)
    preguntas = []

    def semana_terminada(de_la_obra, hoy):
        preguntas.append((de_la_obra, hoy))
        return _dia(12), _dia(18)

    anterior = estimaciones.registrar_semana_terminada(semana_terminada)
    try:
        assert estimaciones.periodo_propuesto(destajo) == (_dia(12), _dia(18))
    finally:
        estimaciones.registrar_semana_terminada(anterior)
    assert preguntas == [(destajo.obra, _dia(21))]


@pytest.fixture
def semanas_de_lunes():
    """La fuente de la semana terminada, con semanas de lunes a domingo (el 5 de octubre de 2026
    es lunes)."""

    def semana_terminada(_obra, hoy):
        lunes = hoy - datetime.timedelta(days=hoy.weekday())
        return lunes - datetime.timedelta(days=7), lunes - datetime.timedelta(days=1)

    anterior = estimaciones.registrar_semana_terminada(semana_terminada)
    yield
    estimaciones.registrar_semana_terminada(anterior)


def test_la_semana_del_destajo_se_recorta_para_empezar_despues_de_la_anterior(
    obra, control, residente, direccion, pb, time_machine, archivos_en_memoria, semanas_de_lunes
):
    _hoy(time_machine, 12)  # lunes
    destajo = con_alcance(contrato(obra, control, tipo="destajo", **SIN_IVA), pb, D("1000"), 1)
    autorizado(destajo, control, direccion)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 50, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 14)  # la 1 se captura a mano hasta el miércoles de la semana en curso
    estimaciones.cambiar_periodo(destajo.creado_por, destajo, inicio=_dia(12), fin=_dia(14))
    assert estimacion_autorizada(destajo, control, direccion).importe == D("500.00")

    _hoy(time_machine, 15)  # jueves: la semana terminada (5 al 11) queda antes de la 1
    assert estimaciones.periodo_propuesto(destajo) is None
    sin_periodo = estimaciones.borrador(destajo)
    assert _renglones(sin_periodo) == []  # nada «bajó»
    assert sin_periodo.por_que_no_se_envia == (
        "La Estimación 1 llega al 14/10/2026: la siguiente se estima a partir del 15/10/2026."
    )

    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 21)  # la terminada (12 al 18) se recorta: sin encimarse con la 1
    assert estimaciones.periodo_propuesto(destajo) == (_dia(15), _dia(18))
    assert _renglones(estimaciones.borrador(destajo)) == [("Muro PB", 50, 75, D("250.00"))]
    assert estimacion_autorizada(destajo, control, direccion).fin == _dia(18)

    _hoy(time_machine, 28)  # control: la semana siguiente, la terminada completa
    assert estimaciones.periodo_propuesto(destajo) == (_dia(19), _dia(25))


def test_enviar_congela_y_rechazar_lo_devuelve_a_borrador_que_se_recalcula(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    enviada = estimaciones.enviar(control, del_block)
    assert enviada.estado == EstadoDeEstimacion.POR_AUTORIZAR
    assert (enviada.inicio, enviada.fin, enviada.liquido) == (_dia(5), _dia(8), D("500.00"))

    _hoy(time_machine, 9)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 100, maistro=el_maistro(obra)
    )
    assert _renglones(estimaciones.de(enviada)) == [("Muro PB", 25, 75, D("500.00"))]
    with pytest.raises(estimaciones.EstimacionRechazada, match="por autorizar"):
        estimaciones.borrador(del_block)

    estimaciones.rechazar(direccion, enviada, "Falta revisar el lote")
    enviada.refresh_from_db()
    assert enviada.estado == EstadoDeEstimacion.BORRADOR
    assert enviada.motivo_del_rechazo == "Falta revisar el lote"
    de_nuevo = estimaciones.borrador(del_block)
    assert de_nuevo.estimacion.pk == enviada.pk
    assert (de_nuevo.inicio, de_nuevo.fin) == (_dia(5), _dia(9))
    assert _renglones(de_nuevo) == [("Muro PB", 25, 100, D("750.00"))]
    assert Cambio.objects.filter(descripcion__startswith="Rechazó la estimación 1").exists()


def test_sin_importe_positivo_no_se_envia_y_lo_que_bajo_se_descuenta_en_la_siguiente(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 5)
    elegido = con_alcance(contrato(obra, control, **SIN_IVA), pb, D("1000"), 1)
    con_alcance(elegido, n1, D("2000"), 1)
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 6)
    with pytest.raises(estimaciones.EstimacionRechazada, match="no tiene importe"):
        estimaciones.enviar(control, elegido)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 100, maistro=el_maistro(obra)
    )
    estimacion_autorizada(elegido, control, direccion)

    _hoy(time_machine, 8)
    capturas.capturar(
        residente, obra, en_lotes(pb, 1), 50, motivo="Se demolió", maistro=el_maistro(obra)
    )
    negativa = estimaciones.borrador(elegido)
    assert (negativa.importe, negativa.por_descontar) == (D("-500.00"), D("500.00"))
    assert not negativa.enviable
    with pytest.raises(estimaciones.EstimacionRechazada, match="por descontar"):
        estimaciones.enviar(control, elegido)

    _hoy(time_machine, 15)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(n1, 1), 100, maistro=el_maistro(obra)
    )
    siguiente = estimaciones.borrador(elegido)
    assert siguiente.por_descontar == D("500.00")
    assert siguiente.importe == D("1500.00")
    assert siguiente.caratula.actual.liquido == D("1500.00")
    enviada = estimaciones.enviar(control, elegido)
    assert (enviada.importe, enviada.por_descontar, enviada.liquido) == (
        D("1500.00"),
        D("500.00"),
        D("1500.00"),
    )


def test_lo_quitado_del_alcance_se_estima_hasta_el_paso_con_que_salio(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    cambio = contratos.proponer_cambio(
        control, del_block, "Sale el edificio 1", contratos.Sale(en_lotes(pb, 1))
    )
    contratos.autorizar_cambio(direccion, cambio)
    _hoy(time_machine, 9)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 100, maistro=el_maistro(obra)
    )

    assert _renglones(estimaciones.borrador(del_block)) == [("Muro PB", 25, 75, D("500.00"))]
    estimacion_autorizada(del_block, control, direccion)
    _hoy(time_machine, 10)
    assert estimaciones.borrador(del_block).renglones == []


def test_nadie_autoriza_la_estimacion_que_envio_salvo_direccion(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    gerente = crear_usuario("gerente")
    rol = Rol.objects.create(
        nombre="Gerente de obra",
        permisos=[
            "subcontratos.ver",
            "subcontratos.editar",
            "subcontratos.autorizar",
            "costos.ver",
        ],
    )
    asignar_rol(direccion, gerente, rol, obra)
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    suya = estimaciones.enviar(gerente, del_block)

    assert not estimaciones.autorizable(gerente, suya)
    assert not estimaciones.autorizable(control, suya)
    with pytest.raises(
        estimaciones.EstimacionRechazada, match="nadie autoriza lo que creó, llenó o envió"
    ):
        estimaciones.autorizar(gerente, suya)
    estimaciones.rechazar(direccion, suya, "Otra vez")

    de_direccion = estimaciones.enviar(direccion, del_block)
    assert estimaciones.autorizable(direccion, de_direccion)
    estimaciones.autorizar(direccion, de_direccion)  # dirección sí autoriza lo suyo


def test_autorizarla_no_avisa_al_contratista_queda_en_el_historial_y_ya_no_se_edita(
    client, obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    """ADR 0017: nadie del contratista entra a la app, así que nadie recibe el aviso; el
    pendiente interno de la estimación por autorizar sigue."""
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    estimaciones.agregar_deduccion(
        del_block.creado_por, del_block, texto="Cemento que surtimos", monto=D("100")
    )
    enviada = estimaciones.enviar(control, del_block)
    url = reverse("subcontratos:estimacion", args=[enviada.pk])
    client.force_login(direccion)
    assert url in [p.url for p in client.get(reverse("inicio")).context["pendientes"]]

    estimaciones.autorizar(direccion, enviada)
    autorizada = EstimacionDeSubcontrato.objects.get(pk=enviada.pk)

    assert autorizada.estado == EstadoDeEstimacion.AUTORIZADA
    assert autorizada.liquido == D("400.00")
    assert not AvisoRecibido.objects.exists()
    assert url not in [p.url for p in client.get(reverse("inicio")).context["pendientes"]]
    assert Cambio.objects.filter(descripcion__startswith="Autorizó la estimación 1").exists()

    with pytest.raises(estimaciones.EstimacionRechazada, match="autorizada"):
        estimaciones.quitar_deduccion(
            autorizada.deducciones.get().estimacion.contrato.creado_por,
            autorizada.deducciones.get(),
        )
    with pytest.raises(estimaciones.EstimacionRechazada, match="no está por autorizar"):
        estimaciones.rechazar(direccion, autorizada, "Ya no")


def test_un_contrato_sin_autorizar_no_tiene_estimaciones(obra, control, pb):
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    with pytest.raises(estimaciones.EstimacionRechazada, match="no está autorizado"):
        estimaciones.borrador(elegido)
    with pytest.raises(estimaciones.EstimacionRechazada, match="no está autorizado"):
        estimaciones.agregar_deduccion(elegido.creado_por, elegido, texto="Préstamo", monto=D("10"))


def test_si_la_amortizacion_pasa_del_importe_dice_que_es_ella_y_como_se_destraba(
    obra, control, residente, direccion, muros, client, time_machine, archivos_en_memoria
):
    """9 partidas de $10,000.00 y un anticipo de $30,000.00; un cambio saca 7 sin avance, así que el
    contrato queda en $20,000.00 y la terminada, de $10,000.00, amortiza $15,000.00."""
    _hoy(time_machine, 5)
    elegido = contrato(obra, control, retencion=D("0"))
    con_alcance(elegido, muros["Muro PB"], D("10000"), 1, 2, 3)
    con_alcance(elegido, muros["Muro N1"], D("10000"), 1, 2, 3)
    con_alcance(elegido, muros["Muro N2"], D("10000"), 1, 2, 3)
    contratos.editar(control, elegido, contratos.Anticipo(D("30000"), _dia(5)))
    autorizado(elegido, control, direccion)
    salen = [
        *en_lotes(muros["Muro PB"], 3),
        *en_lotes(muros["Muro N1"], 1, 2, 3),
        *en_lotes(muros["Muro N2"], 1, 2, 3),
    ]
    cambio = contratos.proponer_cambio(control, elegido, "Salen siete", contratos.Sale(salen))
    contratos.autorizar_cambio(direccion, cambio)
    _hoy(time_machine, 6)
    capturar_con_foto(
        archivos_en_memoria,
        residente,
        obra,
        en_lotes(muros["Muro PB"], 1),
        100,
        maistro=el_maistro(obra),
    )

    fila = estimaciones.borrador(elegido).caratula.actual
    assert (fila.importe, fila.amortizacion.calculada) == (D("10000.00"), D("15000.00"))
    assert (fila.iva, fila.liquido) == (D("-800.00"), D("-5800.00"))
    porque = (
        "La amortización del anticipo ($15,000.00) es mayor que el importe del periodo "
        "($10,000.00): el líquido sale negativo. Puedes sobrescribir la amortización, con su "
        "motivo."
    )
    with pytest.raises(estimaciones.EstimacionRechazada) as rechazo:
        estimaciones.enviar(control, elegido)
    assert str(rechazo.value) == porque
    client.force_login(control)
    html = client.get(reverse("subcontratos:borrador", args=[elegido.pk])).content.decode()
    assert texto(elemento(html, "[data-por-que-no-se-envia]")) == porque

    # Sobrescrita a lo que cabe, lo que deja el líquido en negativo ya es otra cosa: lo dice.
    estimaciones.sobrescribir_amortizacion(control, elegido, monto=D("9000"), motivo="Lo que cabe")
    deduccion = estimaciones.agregar_deduccion(
        control, elegido, texto="Material de más", monto=D("1500")
    )
    assert estimaciones.borrador(elegido).por_que_no_se_envia == (
        "El líquido sale negativo: revisa las deducciones y las retenciones."
    )
    # Y sin la deducción, se envía.
    estimaciones.quitar_deduccion(control, deduccion)
    assert estimaciones.borrador(elegido).por_que_no_se_envia == ""


def test_deducciones_y_sobrescrituras_piden_texto_motivo_y_montos_validos(
    obra, control, del_block, time_machine
):
    _hoy(time_machine, 8)
    with pytest.raises(estimaciones.EstimacionRechazada, match="Escribe qué se deduce"):
        estimaciones.agregar_deduccion(del_block.creado_por, del_block, texto=" ", monto=D("10"))
    with pytest.raises(estimaciones.EstimacionRechazada, match="mayor que cero"):
        estimaciones.agregar_deduccion(
            del_block.creado_por, del_block, texto="Préstamo", monto=D("0")
        )
    with pytest.raises(estimaciones.EstimacionRechazada, match="motivo"):
        estimaciones.sobrescribir_amortizacion(
            del_block.creado_por, del_block, monto=D("10"), motivo=""
        )
    with pytest.raises(estimaciones.EstimacionRechazada, match="cero o más"):
        estimaciones.sobrescribir_amortizacion(
            del_block.creado_por, del_block, monto=D("-1"), motivo="Así"
        )
    with pytest.raises(estimaciones.EstimacionRechazada, match="motivo"):
        estimaciones.sobrescribir_retencion(
            del_block.creado_por, del_block, del_block.retenciones.first(), monto=D("10"), motivo=""
        )


def test_la_estimacion_del_fierrero_sale_del_avance_del_fierro_y_no_del_colado_del_muro(
    obra, control, residente, direccion, time_machine, archivos_en_memoria
):
    # «MURO N1» partido (ADR 0018): el fierrero tiene el fierro de los dos edificios y otro
    # contratista el colado del Edificio 1. Cada oficio avanza distinto.
    muro = muro_partido(obra, control)
    molde, fierro, colado = muro.los_tres
    _hoy(time_machine, 5)
    del_fierro = con_alcance(contrato(obra, control, HERRERIA, **SIN_IVA), fierro, D("1330"), 1, 2)
    del_colado = con_alcance(
        contrato(obra, control, "Colados Laguna", **SIN_IVA), colado, D("2150"), 1
    )
    del_fierro, del_colado = (autorizado(c, control, direccion) for c in (del_fierro, del_colado))
    _hoy(time_machine, 8)
    for posicion, edificio, paso in (
        (fierro, 1, 50),
        (fierro, 2, 25),
        (molde, 1, 75),
        (colado, 1, 100),
    ):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            [muro.en(posicion, edificio)],
            paso,
            maistro=el_maistro(obra),
        )
    _hoy(time_machine, 9)

    def renglones(de):
        return [
            (r.partida.nombre, r.lote.nombre, r.anterior, r.paso, r.importe)
            for r in estimaciones.borrador(de).renglones
        ]

    malla, concreto = "MURO N1 › Malla electrosoldada en muro", "MURO N1 › Concreto en muro"
    assert renglones(del_fierro) == [
        (malla, "Entrega de Edificio 1", 0, 50, D("665.00")),
        (malla, "Entrega de Edificio 2", 0, 25, D("332.50")),
    ]
    assert estimaciones.borrador(del_fierro).importe == D("997.50")
    assert renglones(del_colado) == [(concreto, "Entrega de Edificio 1", 0, 100, D("2150.00"))]
    # El devengado al mismo corte, igual: lo del fierro al fierrero y lo del colado al otro.
    fierro_1, fierro_2, colado_1 = muro.en(fierro, 1), muro.en(fierro, 2), muro.en(colado, 1)
    al_8 = {d.contrato: d for d in devengado.de_la_obra(obra, _dia(8))}
    assert al_8[del_fierro].por_partida == {
        (fierro_1.pk, fierro_1.lote_id): D("665.00"),
        (fierro_2.pk, fierro_2.lote_id): D("332.50"),
    }
    assert al_8[del_colado].por_partida == {(colado_1.pk, colado_1.lote_id): D("2150.00")}


def test_los_renglones_van_por_lote_y_en_el_orden_del_arbol_de_la_version_vigente(
    obra, control, residente, direccion, time_machine, archivos_en_memoria
):
    # «MURO N1» del Edificio 1 llega sin malla y su concreto se elige (con su réplica en el 2).
    # Una versión nueva le agrega la malla antes del concreto y se elige también: su renglón es
    # más nuevo que el del concreto, pero en el árbol va antes.
    presupuesto = prototipo_de_muros(obra, edificios=2, sin_malla_en=(1,))

    def elegir(cual):
        renglon = renglon_de_opus(presupuesto, concepto_del_muro(1, 1, cual))
        partidas.elegir(control, presupuesto, [renglon])

    elegir(CONCRETO)
    publicar_sintetico(obra, con_muros_de_conceptos(2))
    elegir(MALLA)
    por_nombre = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    malla, concreto = "MURO N1 › Malla electrosoldada en muro", "MURO N1 › Concreto en muro"
    _hoy(time_machine, 5)
    elegido = contrato(obra, control, **SIN_IVA)
    con_alcance(elegido, por_nombre[concreto], D("2150"), 1, 2)
    con_alcance(elegido, por_nombre[malla], D("1330"), 1, 2)
    elegido = autorizado(elegido, control, direccion)
    _hoy(time_machine, 8)
    for nombre, edificio, paso in (
        (concreto, 1, 100),
        (malla, 1, 50),
        (concreto, 2, 25),
        (malla, 2, 75),
    ):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(por_nombre[nombre], edificio),
            paso,
            maistro=el_maistro(obra),
        )
    _hoy(time_machine, 9)

    renglones = estimaciones.borrador(elegido).renglones

    assert [(r.partida.nombre, r.lote.nombre, r.paso) for r in renglones] == [
        (malla, "Entrega de Edificio 1", 50),
        (concreto, "Entrega de Edificio 1", 100),
        (malla, "Entrega de Edificio 2", 75),
        (concreto, "Entrega de Edificio 2", 25),
    ]


def test_un_lote_que_crea_una_version_posterior_va_en_su_lugar_del_arbol(
    obra, control, residente, direccion, time_machine, archivos_en_memoria
):
    # La primera versión trae los edificios 1 y 3; la segunda agrega el 2 entre ellos: su lote
    # es el más nuevo, pero en el árbol va segundo.
    prototipo_de_cuatro_niveles(obra, control, edificios=3, sin=(2,))
    presupuesto = publicar_sintetico(obra, con_edificios(3)).presupuesto
    por_nombre = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    pb, n1 = por_nombre["Muro PB"], por_nombre["Muro N1"]
    _hoy(time_machine, 5)
    elegido = contrato(obra, control, **SIN_IVA)
    con_alcance(elegido, pb, D("1000"), 1, 2, 3)
    con_alcance(elegido, n1, D("10"), 3)
    elegido = autorizado(elegido, control, direccion)
    _hoy(time_machine, 8)
    for posicion, edificio, paso in ((pb, 1, 25), (pb, 2, 50), (pb, 3, 75), (n1, 3, 100)):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(posicion, edificio),
            paso,
            maistro=el_maistro(obra),
        )
    _hoy(time_machine, 9)
    en_orden = [
        ("Muro PB", "Entrega de Edificio 1", 25),
        ("Muro PB", "Entrega de Edificio 2", 50),
        ("Muro PB", "Entrega de Edificio 3", 75),
        ("Muro N1", "Entrega de Edificio 3", 100),
    ]

    def lo_que_estima(renglones):
        return [(r.partida.nombre, r.lote.nombre, r.paso) for r in renglones]

    assert lo_que_estima(estimaciones.borrador(elegido).renglones) == en_orden
    autorizada = estimacion_autorizada(elegido, control, direccion)
    assert lo_que_estima(estimaciones.de(autorizada).renglones) == en_orden


def test_el_renglon_de_un_lote_retirado_va_despues_de_los_vigentes(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    """«Muro PB» en los edificios 1 y 2, con avance en los dos, y una versión que retira el 1: su
    renglón sigue en la estimación, después del 2, aunque su lote es más viejo."""
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = autorizado(
        con_alcance(contrato(obra, control, **SIN_IVA), pb, D("1000"), 1, 2), control, direccion
    )
    _hoy(time_machine, 8)
    for edificio, paso in ((1, 25), (2, 50)):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(pb, edificio),
            paso,
            maistro=el_maistro(obra),
        )
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    _hoy(time_machine, 9)

    renglones = estimaciones.borrador(elegido).renglones

    assert [(r.lote.nombre, r.paso) for r in renglones] == [
        ("Entrega de Edificio 2", 50),
        ("Entrega de Edificio 1", 25),
    ]


# El rechazo le avisa a quien la envió (spec #805, F2).

FALTA_LA_FOTO = "Falta la foto del Muro PB"


@pytest.fixture
def c1_al_25(obra, control, residente, direccion, pb, time_machine, archivos_en_memoria):
    """El C-1 de la spec #805: lo captura el residente con «Muro PB» a 1 000 en el Edificio 1, lo
    envía control de obra y dirección lo autoriza el día 6, sin avance; el día 8 el residente
    captura «Muro PB» al 25 %."""
    _hoy(time_machine, 6)
    c1 = capturado(obra, residente, pb, envia=control)
    contratos.autorizar(direccion, c1)
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 25, maistro=el_maistro(obra)
    )
    c1.refresh_from_db()
    return c1


def _aviso_al_rechazarla(direccion, c1) -> tuple[str, str]:
    """El aviso que deja el rechazo de la Estimación 1 del C-1: (texto, liga al borrador)."""
    return (
        f"{direccion} rechazó la Estimación 1 del C-1: {FALTA_LA_FOTO}",
        reverse("subcontratos:borrador", args=[c1.pk]),
    )


def test_rechazar_la_estimacion_le_avisa_a_quien_la_envio_con_liga_al_borrador(
    client, control, residente, direccion, c1_al_25
):
    enviada = estimaciones.enviar(control, c1_al_25)

    estimaciones.rechazar(direccion, enviada, FALTA_LA_FOTO)

    aviso = _aviso_al_rechazarla(direccion, c1_al_25)
    assert avisos_de(control) == [aviso]
    assert avisos_de(residente) == []  # capturó el contrato y el avance, no la envió
    assert "$" not in aviso[0]
    enviada.refresh_from_db()
    assert (enviada.estado, enviada.enviada_por) == (EstadoDeEstimacion.BORRADOR, None)
    client.force_login(control)
    borrador = client.get(aviso[1])
    assert borrador.status_code == 200
    assert texto(elemento(borrador.text, "[data-rechazada]")).startswith(
        f"Rechazada: {FALTA_LA_FOTO}"
    )


def test_si_la_envia_el_residente_el_aviso_le_llega_a_el(control, residente, direccion, c1_al_25):
    enviada = estimaciones.enviar(residente, c1_al_25)

    estimaciones.rechazar(direccion, enviada, FALTA_LA_FOTO)

    assert avisos_de(residente) == [_aviso_al_rechazarla(direccion, c1_al_25)]
    assert avisos_de(control) == []


def test_direccion_no_se_avisa_la_estimacion_que_envio_y_rechazo(control, direccion, c1_al_25):
    enviada = estimaciones.enviar(direccion, c1_al_25)

    estimaciones.rechazar(direccion, enviada, FALTA_LA_FOTO)

    enviada.refresh_from_db()
    assert enviada.estado == EstadoDeEstimacion.BORRADOR
    assert not AvisoRecibido.objects.exists()
    # Control: la misma, enviada por control de obra, sí le avisa al rechazarla.
    estimaciones.rechazar(direccion, estimaciones.enviar(control, c1_al_25), FALTA_LA_FOTO)
    assert avisos_de(control) == [_aviso_al_rechazarla(direccion, c1_al_25)]


@pytest.fixture
def capturista(obra, direccion):
    """Ve y edita contratos con contratistas y ve costos."""
    return con_rol(
        obra, direccion, "Capturista", "subcontratos.ver", "subcontratos.editar", "costos.ver"
    )


@pytest.mark.parametrize(
    "le_queda",
    [("subcontratos.ver", "costos.ver"), ("subcontratos.editar", "costos.ver")],
    ids=["sin-editar", "sin-ver"],
)
def test_quien_ya_no_abre_el_borrador_recibe_el_aviso_sin_liga(
    client, obra, direccion, capturista, c1_al_25, le_queda
):
    texto_del_aviso, liga = _aviso_al_rechazarla(direccion, c1_al_25)
    # Control: con su rol entero, el aviso le llega con la liga y la liga le abre el borrador.
    estimaciones.rechazar(direccion, estimaciones.enviar(capturista, c1_al_25), FALTA_LA_FOTO)
    client.force_login(capturista)
    assert client.get(liga).status_code == 200

    enviada = estimaciones.enviar(capturista, c1_al_25)
    solo_con(obra, direccion, capturista, *le_queda)

    estimaciones.rechazar(direccion, enviada, FALTA_LA_FOTO)

    assert avisos_de(capturista) == [(texto_del_aviso, ""), (texto_del_aviso, liga)]
    assert client.get(liga).status_code == 403  # sin liga, porque el borrador ya no le abre


def test_autorizar_el_contrato_el_cambio_y_la_estimacion_no_avisa(control, direccion, pb, c1_al_25):
    """Dirección ya autorizó el C-1 (`c1_al_25`)."""
    uno = contratos.proponer_cambio(
        control, c1_al_25, "Sube el precio", contratos.Precio(pb.clave, D("1200"))
    )
    contratos.autorizar_cambio(direccion, uno)
    estimaciones.autorizar(direccion, estimaciones.enviar(control, c1_al_25))

    assert not AvisoRecibido.objects.exists()
    dos = contratos.proponer_cambio(
        control, c1_al_25, "Sube el precio", contratos.Precio(pb.clave, D("1300"))
    )
    contratos.rechazar_cambio(direccion, dos, NO_SE_JUSTIFICA)
    assert len(avisos_de(control)) == 1  # rechazar sí avisa
