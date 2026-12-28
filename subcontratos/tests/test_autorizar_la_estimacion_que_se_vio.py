"""Autorizar una estimación de subcontrato solo vale para lo que la pantalla mostraba (ticket #194
de la spec #186): si cambió desde que se abrió, no se autoriza y pide revisarla. Cada caso manda el
formulario tal como se pintó al abrir. Los datos comunes, en `con_la_tercera` (`conftest.py`): la
Estimación 3 del C-1, por $80,000.00 líquidos."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cuentas.models import Cambio
from subcontratos import contratos, estimaciones
from subcontratos.models import EstadoDeEstimacion
from subcontratos.tests.utiles import (
    HERRERIA,
    VICIOS,
    anticipo_por_cambio,
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    estimacion_autorizada,
    iva_por_cambio,
)
from tests.elementos import elemento, mensajes, texto
from tests.envio import como_datos, envio_al_abrir, lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

AUTORIZAR = "[data-autorizar-estimacion]"
CAMBIO = (
    "La Estimación 3 del C-1 cambió desde que abriste la pantalla: revísala y vuelve a autorizar."
)
AUTORIZADA = "Estimación 3 del C-1 autorizada."
POR_AUTORIZAR = EstadoDeEstimacion.POR_AUTORIZAR


def _url(nombre, estimacion):
    return reverse(f"subcontratos:{nombre}", args=[estimacion.pk])


@pytest.fixture
def enviada(control, con_la_tercera):
    estimacion = estimaciones.enviar(control, con_la_tercera)
    assert (estimacion.numero, estimacion.liquido) == (3, D("80000.00"))
    return estimacion


@pytest.fixture
def de_direccion(client, direccion):
    """El cliente de dirección: sus pestañas."""
    client.force_login(direccion)
    return client


def _abrir(cliente, estimacion) -> dict:
    """Abre la página de la estimación; devuelve lo que manda su formulario de autorizar."""
    return envio_al_abrir(cliente, _url("estimacion", estimacion), AUTORIZAR)


def _autorizar(cliente, estimacion, envio) -> list[str]:
    """Oprime «Autorizar estimación» en la pestaña que manda `envio`; devuelve lo que se lee."""
    respuesta = cliente.post(_url("autorizar_estimacion", estimacion), envio, follow=True)
    assert respuesta.status_code == 200
    estimacion.refresh_from_db()
    return mensajes(respuesta.text)


def _liquido_del_titulo(cliente, estimacion) -> str:
    html = cliente.get(_url("estimacion", estimacion)).text
    return texto(elemento(html, "[data-liquido-del-titulo]"))


def _devolver_fondo(residente, elegido):
    fondo = elegido.retenciones.get()
    estimaciones.agregar_devolucion(residente, elegido, fondo, monto=D("15000"))


def _otra_deduccion(quien, estimacion, nombre: str, monto: str):
    """La única deducción del borrador se quita y se agrega otra."""
    estimaciones.quitar_deduccion(quien, estimacion.deducciones.get())
    estimaciones.agregar_deduccion(quien, estimacion.contrato, texto=nombre, monto=D(monto))


# La que cambió no se autoriza desde la pantalla vieja, y sí al recargar.


def test_la_que_cambio_no_se_autoriza_desde_la_pestana_vieja_y_si_al_recargar(
    de_direccion, gerente, residente, enviada
):
    vieja = _abrir(de_direccion, enviada)
    assert _liquido_del_titulo(de_direccion, enviada) == "$80,000.00 líquido a pagar"
    estimaciones.rechazar(gerente, enviada, "Falta la devolución")
    _devolver_fondo(residente, enviada.contrato)
    estimaciones.enviar(residente, enviada.contrato)

    assert _autorizar(de_direccion, enviada, vieja) == [CAMBIO]
    assert (enviada.estado, enviada.autorizada_por) == (POR_AUTORIZAR, None)

    al_dia = _abrir(de_direccion, enviada)
    assert _liquido_del_titulo(de_direccion, enviada) == "$95,000.00 líquido a pagar"
    assert _autorizar(de_direccion, enviada, al_dia) == [AUTORIZADA]
    assert (enviada.estado, enviada.liquido) == (EstadoDeEstimacion.AUTORIZADA, D("95000.00"))


# Reenviada idéntica, o si solo se movió lo que la página no muestra, sí.


def _reenviada_por_otro(enviada, gerente, otro_residente, time_machine, **_):
    estimaciones.rechazar(gerente, enviada, "Revisa el fondo")
    time_machine.move_to(datetime.datetime(2026, 10, 9, 20, tzinfo=datetime.UTC), tick=False)
    estimaciones.enviar(otro_residente, enviada.contrato)
    antes = enviada.enviada_por, enviada.enviada_en
    enviada.refresh_from_db()
    assert enviada.enviada_por != antes[0] and enviada.enviada_en != antes[1]


def _con_la_deduccion_vuelta_a_agregar(enviada, gerente, residente, **_):
    antes = enviada.deducciones.get().pk
    estimaciones.rechazar(gerente, enviada, "¿Y el material?")
    _otra_deduccion(residente, enviada, "Material", "7800")
    estimaciones.enviar(residente, enviada.contrato)
    assert enviada.deducciones.get().pk != antes


def _con_otro_anticipo_en_el_contrato(enviada, control, direccion, **_):
    anticipo_por_cambio(enviada.contrato, control, direccion, "40000", 9)
    assert enviada.contrato.anticipos.count() == 2


@pytest.mark.parametrize(
    "mover",
    [_reenviada_por_otro, _con_la_deduccion_vuelta_a_agregar, _con_otro_anticipo_en_el_contrato],
)
def test_si_la_pagina_dice_lo_mismo_se_autoriza_desde_la_pestana_vieja(
    mover,
    de_direccion,
    control,
    residente,
    otro_residente,
    direccion,
    gerente,
    enviada,
    time_machine,
):
    vieja = _abrir(de_direccion, enviada)
    mover(
        enviada,
        control=control,
        residente=residente,
        otro_residente=otro_residente,
        direccion=direccion,
        gerente=gerente,
        time_machine=time_machine,
    )

    assert _autorizar(de_direccion, enviada, vieja) == [AUTORIZADA]
    assert (enviada.estado, enviada.liquido) == (EstadoDeEstimacion.AUTORIZADA, D("80000.00"))


# Cuenta todo lo que muestra la página, no solo el líquido.


def _la_deduccion_se_llama_distinto(enviada, residente, **_):
    _otra_deduccion(residente, enviada, "Renta de equipo", "7800")


def _el_avance_es_de_otro_lote(enviada, residente, obra, muros, archivos_en_memoria, **_):
    for edificio, paso in ((1, 0), (2, 50)):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros["Muro PB"], edificio),
            paso,
            maistro=el_maistro(obra),
            motivo="Era el otro edificio",
        )


def _sobrescribe_la_retencion(quien, estimacion, monto: str):
    elegido = estimacion.contrato
    estimaciones.sobrescribir_retencion(
        quien, elegido, elegido.retenciones.get(), monto=D(monto), motivo="Acuerdo"
    )


def _la_retencion_y_la_deduccion_se_compensan(enviada, residente, **_):
    _sobrescribe_la_retencion(residente, enviada, "4000")
    _otra_deduccion(residente, enviada, "Material", "8800")


def _la_retencion_se_sobrescribe_en_lo_mismo(enviada, residente, **_):
    """Los mismos $5,000.00, ahora con su motivo a la vista."""
    _sobrescribe_la_retencion(residente, enviada, "5000")


def _la_amortizacion_se_sobrescribe_en_lo_mismo(enviada, residente, **_):
    """Los mismos $20,000.00, ahora con su motivo a la vista."""
    estimaciones.sobrescribir_amortizacion(
        residente, enviada.contrato, monto=D("20000"), motivo="Acuerdo"
    )


def _el_monto_y_el_anticipo_bajan_a_la_par(enviada, control, direccion, muros, **_):
    """Sale un lote sin avance: el monto baja de $800,000.00 a $600,000.00. Con el anticipo de
    $160,000.00 a $120,000.00, la estimación sigue amortizando 20 %."""
    elegido = enviada.contrato
    anticipo = elegido.anticipos.get()
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Sale un lote y baja el anticipo",
        contratos.Sale(en_lotes(muros["Muro PB"], 2)),
        contratos.SinAnticipo(anticipo),
        contratos.Anticipo(D("120000"), anticipo.fecha),
    )
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(elegido) == D("600000.00")


@pytest.mark.parametrize(
    "cambiar",
    [
        _la_deduccion_se_llama_distinto,
        _el_avance_es_de_otro_lote,
        _la_retencion_y_la_deduccion_se_compensan,
        _la_retencion_se_sobrescribe_en_lo_mismo,
        _la_amortizacion_se_sobrescribe_en_lo_mismo,
        _el_monto_y_el_anticipo_bajan_a_la_par,
    ],
)
def test_con_el_mismo_liquido_y_otra_cosa_distinta_no_se_autoriza(
    cambiar,
    de_direccion,
    control,
    residente,
    direccion,
    gerente,
    obra,
    muros,
    archivos_en_memoria,
    enviada,
):
    vieja = _abrir(de_direccion, enviada)
    antes = enviada.inicio, enviada.fin, enviada.importe, enviada.liquido
    estimaciones.rechazar(gerente, enviada, "Revísala")
    cambiar(
        enviada,
        control=control,
        residente=residente,
        direccion=direccion,
        obra=obra,
        muros=muros,
        archivos_en_memoria=archivos_en_memoria,
    )
    estimaciones.enviar(residente, enviada.contrato)

    assert _autorizar(de_direccion, enviada, vieja) == [CAMBIO]
    assert enviada.estado == POR_AUTORIZAR
    # Solo cambió lo que el caso dice: el periodo, el importe y el líquido son los de antes.
    assert (enviada.inicio, enviada.fin, enviada.importe, enviada.liquido) == antes
    assert _autorizar(de_direccion, enviada, _abrir(de_direccion, enviada)) == [AUTORIZADA]


def _la_retencion_es_de_4000(enviada, residente, **_):
    _sobrescribe_la_retencion(residente, enviada, "4000")


def _el_iva_es_de_8(enviada, control, direccion, **_):
    iva_por_cambio(enviada.contrato, control, direccion, "8")


@pytest.mark.parametrize(
    ("cambiar", "liquido"),
    [(_la_retencion_es_de_4000, "$81,000.00"), (_el_iva_es_de_8, "$73,600.00")],
)
def test_si_solo_cambia_una_cifra_de_la_caratula_no_se_autoriza(
    cambiar, liquido, de_direccion, control, residente, direccion, gerente, enviada
):
    vieja = _abrir(de_direccion, enviada)
    assert _liquido_del_titulo(de_direccion, enviada) == "$80,000.00 líquido a pagar"
    estimaciones.rechazar(gerente, enviada, "Revísala")
    cambiar(enviada, control=control, residente=residente, direccion=direccion)
    estimaciones.enviar(residente, enviada.contrato)

    assert _autorizar(de_direccion, enviada, vieja) == [CAMBIO]
    assert enviada.estado == POR_AUTORIZAR
    al_dia = _abrir(de_direccion, enviada)
    assert _liquido_del_titulo(de_direccion, enviada) == f"{liquido} líquido a pagar"
    assert _autorizar(de_direccion, enviada, al_dia) == [AUTORIZADA]


def test_si_el_contrato_gana_una_retencion_sus_saldos_ya_son_otros_y_no_se_autoriza(
    de_direccion, control, direccion, enviada
):
    """La estimación enviada no la lleva, pero su página ya dice el saldo de la retención nueva."""
    vieja = _abrir(de_direccion, enviada)
    cambio = contratos.proponer_cambio(
        control, enviada.contrato, "Vicios ocultos", contratos.RetencionNueva(VICIOS, D("2"))
    )
    contratos.autorizar_cambio(direccion, cambio)

    assert _autorizar(de_direccion, enviada, vieja) == [CAMBIO]
    assert (enviada.estado, enviada.liquido) == (POR_AUTORIZAR, D("80000.00"))
    assert _autorizar(de_direccion, enviada, _abrir(de_direccion, enviada)) == [AUTORIZADA]


def test_con_los_mismos_renglones_y_el_periodo_un_dia_mas_largo_no_se_autoriza(
    de_direccion, control, residente, gerente, con_la_tercera, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 10, 18, tzinfo=datetime.UTC), tick=False)
    nueve, diez = datetime.date(2026, 10, 9), datetime.date(2026, 10, 10)
    estimaciones.cambiar_periodo(control, con_la_tercera, inicio=nueve, fin=nueve)
    enviada = estimaciones.enviar(control, con_la_tercera)
    vieja = _abrir(de_direccion, enviada)
    estimaciones.rechazar(gerente, enviada, "Falta un día")
    estimaciones.cambiar_periodo(residente, con_la_tercera, inicio=nueve, fin=diez)
    estimaciones.enviar(residente, con_la_tercera)

    assert _autorizar(de_direccion, enviada, vieja) == [CAMBIO]
    assert (enviada.estado, enviada.fin, enviada.liquido) == (POR_AUTORIZAR, diez, D("80000.00"))
    assert _autorizar(de_direccion, enviada, _abrir(de_direccion, enviada)) == [AUTORIZADA]


# Sin huella, o con una que no es la suya.


def test_sin_huella_no_se_autoriza_y_al_recargar_si(de_direccion, enviada):
    de_antes = _abrir(de_direccion, enviada)
    del de_antes["huella"]  # la pantalla abierta antes de instalar esto

    assert _autorizar(de_direccion, enviada, de_antes) == [CAMBIO]
    assert enviada.estado == POR_AUTORIZAR
    assert _autorizar(de_direccion, enviada, _abrir(de_direccion, enviada)) == [AUTORIZADA]


def test_con_la_huella_de_otra_estimacion_no_se_autoriza(
    de_direccion,
    obra,
    control,
    residente,
    direccion,
    muros,
    enviada,
    archivos_en_memoria,
    time_machine,
):
    muro = muros["Muro N2"]
    c2 = con_alcance(contrato(obra, control, HERRERIA), muro, D("1000"), 1)
    autorizado(c2, control, direccion)

    def capturar(paso):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, en_lotes(muro, 1), paso, maistro=el_maistro(obra)
        )

    capturar(50)
    estimacion_autorizada(c2, control, direccion)
    time_machine.move_to(datetime.datetime(2026, 10, 10, 18, tzinfo=datetime.UTC), tick=False)
    capturar(100)
    segunda = estimaciones.enviar(control, c2)
    assert str(segunda) == "Estimación 2 del C-2"

    assert _autorizar(de_direccion, enviada, _abrir(de_direccion, segunda)) == [CAMBIO]
    assert enviada.estado == POR_AUTORIZAR
    # Control: es la buena de la otra.
    suya = _abrir(de_direccion, segunda)
    assert _autorizar(de_direccion, segunda, suya) == ["Estimación 2 del C-2 autorizada."]


# «Rechazar» no lleva huella.


def test_rechazar_funciona_desde_la_pestana_vieja(de_direccion, gerente, residente, enviada):
    pagina = de_direccion.get(_url("estimacion", enviada)).text
    vieja = como_datos(lo_que_manda(pagina, "#rechazar"))
    estimaciones.rechazar(gerente, enviada, "Falta la devolución")
    _devolver_fondo(residente, enviada.contrato)
    estimaciones.enviar(residente, enviada.contrato)
    enviada.refresh_from_db()
    assert enviada.liquido == D("95000.00")

    assert "huella" not in vieja
    respuesta = de_direccion.post(
        _url("rechazar_estimacion", enviada), {**vieja, "motivo": "Falta la factura"}, follow=True
    )

    assert mensajes(respuesta.text) == ["Estimación 3 del C-1 rechazada: vuelve a borrador."]
    enviada.refresh_from_db()
    assert (enviada.estado, enviada.motivo_del_rechazo) == (
        EstadoDeEstimacion.BORRADOR,
        "Falta la factura",
    )


# Las reglas de hoy se dicen antes que la huella, y la huella no enseña cifras.


def test_la_segunda_vez_desde_la_misma_pestana_dice_que_ya_no_esta_por_autorizar(
    de_direccion, enviada
):
    envio = _abrir(de_direccion, enviada)

    assert _autorizar(de_direccion, enviada, envio) == [AUTORIZADA]
    assert _autorizar(de_direccion, enviada, envio) == ["La estimación 3 no está por autorizar."]

    assert enviada.estado == EstadoDeEstimacion.AUTORIZADA
    del_historial = Cambio.objects.filter(descripcion__startswith="Autorizó la estimación 3 ")
    assert del_historial.count() == 1


def test_quien_la_lleno_no_la_autoriza_ni_con_la_huella_buena(
    client, control, gerente, direccion, con_la_tercera
):
    estimaciones.agregar_deduccion(gerente, con_la_tercera, texto="Limpieza", monto=D("100"))
    enviada = estimaciones.enviar(control, con_la_tercera)
    client.force_login(direccion)
    buena = _abrir(client, enviada)

    client.force_login(gerente)
    assert client.post(_url("autorizar_estimacion", enviada), buena).status_code == 403
    enviada.refresh_from_db()
    assert enviada.estado == POR_AUTORIZAR

    client.force_login(direccion)
    assert _autorizar(client, enviada, buena) == [AUTORIZADA]
    assert enviada.autorizada_por == direccion


def test_el_formulario_de_autorizar_no_trae_cifras_en_claro(de_direccion, enviada):
    pagina = de_direccion.get(_url("estimacion", enviada)).text
    formulario = elemento(pagina, AUTORIZAR)
    envio = como_datos(lo_que_manda(pagina, AUTORIZAR))

    assert set(envio) == {"csrfmiddlewaretoken", "huella"}
    (huella,) = envio["huella"]
    assert re.fullmatch("[0-9a-f]{64}", huella)  # un resumen, no los datos
    # Sin los dos valores al azar, que pueden traer cualquier secuencia de dígitos.
    for al_azar in (huella, *envio["csrfmiddlewaretoken"]):
        formulario = formulario.replace(al_azar, "")
    sin_comas = pagina.replace(",", "")
    for cifra in ("80000", "100000", "20000", "12800", "5000", "7800"):
        assert cifra in sin_comas  # control: la página sí las dice
        assert cifra not in formulario
