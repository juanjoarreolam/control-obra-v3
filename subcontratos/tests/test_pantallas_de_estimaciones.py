"""Pantallas de las estimaciones de subcontrato (#227): el borrador, el envío, la lista, la
pantalla imprimible y su autorización, por `client`; y sus permisos (ADR 0002 y 0004)."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from avance.tests.utiles import el_maistro
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_usuario
from subcontratos import contratos, estimaciones
from subcontratos.models import EstadoDeEstimacion, EstimacionDeSubcontrato, RetencionDelContrato
from subcontratos.tests.utiles import (
    HERRERIA,
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
)
from tests.elementos import elemento, texto
from tests.envio import envio_al_abrir
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

PRECIO = D("123456.78")  # llamativo: no aparece por casualidad


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]] if respuesta.context else []


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture
def del_block(obra, control, residente, direccion, muros, archivos_en_memoria):
    """Un subcontrato sin IVA ni retención de «Muro PB» en el edificio 1, autorizado, con la
    partida capturada de 0 a 50: medio precio por estimar."""
    pb = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control, iva=D("0"), retencion=D("0")), pb, PRECIO, 1)
    autorizado(elegido, control, direccion)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 50, maistro=el_maistro(obra)
    )
    return elegido


def _con_permisos(obra, direccion, nombre, *permisos):
    usuario = crear_usuario(nombre)
    rol = Rol.objects.create(nombre=nombre.capitalize(), permisos=list(permisos))
    asignar_rol(direccion, usuario, rol, obra)
    return usuario


def test_control_de_obra_arma_el_borrador_y_lo_envia(client, control, del_block):
    client.force_login(control)

    assert _url("estimaciones", del_block.pk) in client.get(_url("contrato", del_block.pk)).text
    lista = client.get(_url("estimaciones", del_block.pk)).text
    assert _url("borrador", del_block.pk) in lista

    borrador = client.get(_url("borrador", del_block.pk))
    assert borrador.status_code == 200
    texto = borrador.text
    assert "Entrega de Edificio 1" in texto and "Muro PB" in texto
    # Sin IVA, retención ni anticipo, la carátula y el título repiten el importe: en el renglón.
    renglon = elemento(texto, "[data-renglon]")
    assert "$61,728.39" in renglon  # medio precio
    assert "periodo propuesto" in texto

    client.post(
        _url("deducciones_del_borrador", del_block.pk),
        {"texto": "Cemento que surtimos", "monto": "728.39"},
    )
    # Sin retención (0 % y nada retenido a la fecha de alta), no hay qué sobrescribir ni devolver.
    ajuste = {"monto": "0", "motivo": "Sin fondo de garantía", "retencion": "0"}
    assert _url("retencion_del_borrador", del_block.pk) not in texto
    assert _url("devoluciones_del_borrador", del_block.pk) not in texto
    sin_retencion = client.post(_url("retencion_del_borrador", del_block.pk), ajuste, follow=True)
    assert "Esa retención no es de este contrato." in _mensajes(sin_retencion)
    # Una devolución regresa lo retenido: con $1,000.00 retenidos a la fecha de alta, el contrato
    # lleva su «Retención», sin % (no retiene más). Directo en la lista: es un contrato autorizado.
    suya = RetencionDelContrato.objects.create(
        contrato=del_block,
        nombre=contratos.RETENCION,
        porcentaje=D("0"),
        retenido_al_alta=D("1000"),
    )
    con_retencion = client.get(_url("borrador", del_block.pk)).text
    assert _url("retencion_del_borrador", del_block.pk) in con_retencion
    assert _url("devoluciones_del_borrador", del_block.pk) in con_retencion
    client.post(
        _url("devoluciones_del_borrador", del_block.pk), {"retencion": suya.pk, "monto": "1000"}
    )
    con_todo = client.get(_url("borrador", del_block.pk)).text
    assert "Cemento que surtimos" in con_todo
    assert "Devolución de Retención" in elemento(con_todo, "[data-caratula-del-periodo]")

    enviada = client.post(_url("enviar_estimacion", del_block.pk))
    estimacion = EstimacionDeSubcontrato.objects.get()
    assert enviada.url == _url("estimacion", estimacion.pk)
    assert estimacion.estado == EstadoDeEstimacion.POR_AUTORIZAR
    assert estimacion.liquido == D("62000.00")
    imprimible = client.get(_url("estimacion", estimacion.pk)).text
    assert "Por autorizar" in imprimible and "Autorizar estimación" not in imprimible


def test_el_periodo_y_la_amortizacion_se_capturan_y_los_errores_se_dicen(
    client, control, del_block
):
    client.force_login(control)

    mal = client.post(
        _url("periodo_del_borrador", del_block.pk),
        {"inicio": "2026-10-20", "fin": "2026-10-10"},
        follow=True,
    )
    assert any("fin antes del inicio" in m for m in _mensajes(mal))
    sin_motivo = client.post(
        _url("amortizacion_del_borrador", del_block.pk), {"monto": "10", "motivo": ""}, follow=True
    )
    assert "Para sobrescribir la amortización escribe el motivo." in _mensajes(sin_motivo)
    hoy = str(timezone.localdate())
    client.post(_url("periodo_del_borrador", del_block.pk), {"inicio": "2026-10-01", "fin": hoy})
    client.post(
        _url("amortizacion_del_borrador", del_block.pk),
        {"monto": "1234.56", "motivo": "Acuerdo con Block"},
    )
    estimacion = EstimacionDeSubcontrato.objects.get()
    assert (str(estimacion.inicio), str(estimacion.fin)) == ("2026-10-01", hoy)
    assert (estimacion.amortizacion_sobrescrita, estimacion.motivo_de_la_amortizacion) == (
        D("1234.56"),
        "Acuerdo con Block",
    )
    assert not estimacion.retenciones.exists()  # la retención sigue en la calculada


def test_direccion_la_autoriza_desde_la_pantalla_imprimible(client, control, direccion, del_block):
    enviada = estimaciones.enviar(control, del_block)
    client.force_login(direccion)

    pantalla = client.get(_url("estimacion", enviada.pk)).text
    assert "Autorizar estimación" in pantalla and "Rechazar" in pantalla
    envio = envio_al_abrir(client, _url("estimacion", enviada.pk), "[data-autorizar-estimacion]")
    client.post(_url("autorizar_estimacion", enviada.pk), envio)
    enviada.refresh_from_db()
    assert enviada.estado == EstadoDeEstimacion.AUTORIZADA

    imprimible = client.get(_url("estimacion", enviada.pk)).text
    assert "Autorizada" in imprimible and "Autorizar estimación" not in imprimible
    assert "Líquido a pagar" in imprimible and "Muro PB" in imprimible
    assert enviada.folio in client.get(_url("estimaciones", del_block.pk)).text


def test_por_autorizar_dice_que_se_le_comparte_al_contratista_sin_prometer_un_aviso(
    client, control, direccion, del_block
):
    """ADR 0017: el contratista no entra a la app; lo que necesite ver se le comparte fuera."""
    enviada = estimaciones.enviar(control, del_block)
    client.force_login(direccion)

    pantalla = client.get(_url("estimacion", enviada.pk)).text

    autorizacion = elemento(pantalla, "[data-autorizacion]")
    assert "Autorizada ya no cambia ni se cancela y pasa a pago" in autorizacion
    assert "compártele al contratista esta pantalla imprimible" in autorizacion
    # Control positivo: la negativa se pregunta en la pantalla que sí ofrece autorizar.
    assert "Autorizar estimación" in autorizacion
    assert "recibe un aviso" not in pantalla


def test_rechazarla_la_devuelve_a_borrador_con_el_motivo(client, control, direccion, del_block):
    enviada = estimaciones.enviar(control, del_block)
    client.force_login(direccion)
    # «Rechazar» va después de «Autorizar estimación» y pide el motivo en su ventana.
    autorizacion = elemento(client.get(_url("estimacion", enviada.pk)).text, "[data-autorizacion]")
    ventana = elemento(autorizacion, "#rechazar")
    assert autorizacion.index("Autorizar estimación") < autorizacion.index(
        'popovertarget="rechazar">Rechazar<'
    )
    assert _url("rechazar_estimacion", enviada.pk) in ventana and 'name="motivo"' in ventana
    assert texto(elemento(ventana, "#rechazar-titulo")) == "Rechazar estimación"

    respuesta = client.post(_url("rechazar_estimacion", enviada.pk), {"motivo": "Revisa el lote"})
    assert respuesta.url == _url("estimaciones", del_block.pk)
    client.force_login(control)
    assert "Revisa el lote" in client.get(_url("borrador", del_block.pk)).text
    # Ya en borrador, su liga lleva al borrador.
    assert client.get(_url("estimacion", enviada.pk)).url == _url("borrador", del_block.pk)


def test_si_la_anterior_llega_a_hoy_el_borrador_lo_dice_sin_fechas_ni_envio(
    client, obra, control, residente, direccion, muros, del_block, archivos_en_memoria
):
    hoy = timezone.localdate()
    assert estimaciones.enviar(control, del_block).fin == hoy  # termina hoy: la propuesta
    estimaciones.autorizar(direccion, EstimacionDeSubcontrato.objects.get())
    pb = muros["Muro PB"]
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    client.force_login(control)

    texto = client.get(_url("borrador", del_block.pk)).text

    manana = hoy + datetime.timedelta(days=1)
    assert _texto(elemento(texto, "[data-por-que-no-se-envia]")) == (
        f"La Estimación 1 llega al {hoy:%d/%m/%Y}: la siguiente se estima a partir del "
        f"{manana:%d/%m/%Y}."
    )
    assert "Estimación 2 de" in elemento(texto, "#contenido")  # control: el borrador de la 2
    assert "periodo propuesto" not in texto
    assert "Enviar a autorización" not in texto


def test_un_borrador_sin_importe_no_ofrece_enviar(client, obra, control, direccion, muros):
    sin_avance = autorizado(
        con_alcance(contrato(obra, control), muros["Muro N1"], PRECIO, 2), control, direccion
    )
    client.force_login(control)

    texto = client.get(_url("borrador", sin_avance.pk)).text
    assert "no tiene importe" in texto and "Enviar a autorización" not in texto
    con_contrato_sin_autorizar = con_alcance(
        contrato(obra, control, HERRERIA), muros["Muro N2"], PRECIO, 2
    )
    respuesta = client.get(_url("borrador", con_contrato_sin_autorizar.pk), follow=True)
    assert any("no está autorizado" in m for m in _mensajes(respuesta))


# Permisos (ADR 0002 y 0004).


def test_sin_ver_contratos_con_contratistas_no_entra(client, obra, control, direccion, del_block):
    enviada = estimaciones.enviar(control, del_block)
    sin_ver = _con_permisos(obra, direccion, "costos", "costos.ver", "obra.ver")
    client.force_login(sin_ver)

    assert client.get(_url("estimaciones", del_block.pk)).status_code == 403
    assert client.get(_url("estimacion", enviada.pk)).status_code == 403
    assert client.get(_url("borrador", del_block.pk)).status_code == 403


def test_sin_editar_ve_pero_no_captura_ni_envia(client, obra, control, direccion, del_block):
    solo_ve = _con_permisos(obra, direccion, "supervisor", "subcontratos.ver", "costos.ver")
    client.force_login(solo_ve)

    lista = client.get(_url("estimaciones", del_block.pk))
    assert lista.status_code == 200 and _url("borrador", del_block.pk) not in lista.text
    assert client.get(_url("borrador", del_block.pk)).status_code == 403
    assert client.post(_url("enviar_estimacion", del_block.pk)).status_code == 403
    assert (
        client.post(
            _url("deducciones_del_borrador", del_block.pk), {"texto": "x", "monto": "1"}
        ).status_code
        == 403
    )
    assert not EstimacionDeSubcontrato.objects.exists()

    enviada = estimaciones.enviar(control, del_block)
    assert client.get(_url("estimacion", enviada.pk)).status_code == 200
    assert client.post(_url("autorizar_estimacion", enviada.pk)).status_code == 403


def test_sin_ver_costos_no_ve_estimaciones(client, obra, control, direccion, del_block):
    enviada = estimaciones.enviar(control, del_block)
    sin_costos = _con_permisos(obra, direccion, "sin-costos", "subcontratos.ver")
    client.force_login(sin_costos)

    assert _url("estimaciones", del_block.pk) not in client.get(_url("contrato", del_block.pk)).text
    assert client.get(_url("estimacion", enviada.pk)).status_code == 403


def test_quien_la_envio_no_la_autoriza_salvo_direccion(client, obra, direccion, del_block):
    gerente = _con_permisos(
        obra,
        direccion,
        "gerente",
        "subcontratos.ver",
        "subcontratos.editar",
        "subcontratos.autorizar",
        "costos.ver",
    )
    enviada = estimaciones.enviar(gerente, del_block)
    client.force_login(gerente)

    assert "Autorizar estimación" not in client.get(_url("estimacion", enviada.pk)).text
    assert client.post(_url("autorizar_estimacion", enviada.pk)).status_code == 403
    enviada.refresh_from_db()
    assert enviada.estado == EstadoDeEstimacion.POR_AUTORIZAR

    # Dirección sí autoriza la que ella misma envió.
    estimaciones.rechazar(direccion, enviada, "La envía dirección")
    suya = estimaciones.enviar(direccion, del_block)
    client.force_login(direccion)

    assert "Autorizar estimación" in client.get(_url("estimacion", suya.pk)).text
    envio = envio_al_abrir(client, _url("estimacion", suya.pk), "[data-autorizar-estimacion]")
    client.post(_url("autorizar_estimacion", suya.pk), envio)
    suya.refresh_from_db()
    assert suya.estado == EstadoDeEstimacion.AUTORIZADA
