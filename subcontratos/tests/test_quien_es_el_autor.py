"""Quién es el autor de un contrato con contratista y de una estimación de subcontrato: quien lo
creó, quien lo llenó y quien lo envió, en cualquier momento; ni un rechazo ni un reenvío lo borran.
Ninguno lo autoriza ni lo rechaza, salvo dirección en su obra: así lo autoriza siempre alguien que
no lo hizo. Marta, Luis, Ana, Beto, Carla y Diego tienen el mismo rol: capturan, ven costos y
autorizan."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from config import pendientes
from obras.tests.utiles import asignar, con_rol, crear_obra, crear_usuario
from subcontratos import contratos, estimaciones
from subcontratos.models import (
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

NO_PUEDES = (
    "No puedes autorizarlo: lo creaste, lo llenaste o lo enviaste tú. Lo autoriza dirección u "
    "otra persona con ese permiso."
)
NADIE = "nadie autoriza lo que creó, llenó o envió, salvo dirección"
CAPTURA_Y_AUTORIZA = (
    "subcontratos.ver",
    "subcontratos.editar",
    "subcontratos.autorizar",
    "costos.ver",
)


@pytest.fixture
def gente(obra, direccion):
    return {
        nombre: con_rol(direccion, crear_usuario(nombre), obra, *CAPTURA_Y_AUTORIZA)
        for nombre in ("marta", "luis", "ana", "beto", "carla", "diego")
    }


@pytest.fixture
def pb(muros):
    return muros["Muro PB"]


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _con_el_alcance(quien, elegido, pb, *edificios):
    contratos.editar(quien, elegido, contratos.Entra(pb.clave, en_lotes(pb, *edificios), D("1000")))
    return elegido


def _de_ana_luis_y_beto(obra, gente, pb, edificio: int = 1):
    """Ana lo crea, Luis pone el alcance y Beto lo envía."""
    elegido = _con_el_alcance(gente["luis"], contrato(obra, gente["ana"]), pb, edificio)
    contratos.enviar(gente["beto"], elegido)
    elegido.refresh_from_db()
    return elegido


# El contrato.


def test_quien_lo_creo_lo_lleno_o_lo_envio_no_lo_autoriza_y_marta_si(client, obra, gente, pb):
    c1 = _de_ana_luis_y_beto(obra, gente, pb)

    for nombre in ("ana", "luis", "beto"):
        assert not contratos.le_toca_autorizar(gente[nombre], c1), nombre
        with pytest.raises(contratos.ContratoRechazado, match=NADIE):
            contratos.autorizar(gente[nombre], c1)
        with pytest.raises(contratos.ContratoRechazado, match=NADIE):
            contratos.rechazar(gente[nombre], c1, "Faltan precios")
    assert contratos.autores(c1) == {gente[n].pk for n in ("ana", "luis", "beto")}

    client.force_login(gente["luis"])
    html = client.get(_url("contrato", c1.pk)).content.decode()
    assert texto(elemento(html, "[data-es-su-autor]")) == NO_PUEDES
    assert "Autorizar contrato" not in html
    assert client.post(_url("autorizar", c1.pk)).status_code == 403
    assert client.post(_url("rechazar", c1.pk), {"motivo": "Faltan precios"}).status_code == 403
    c1.refresh_from_db()
    assert c1.estado == EstadoDeContrato.POR_AUTORIZAR

    # Marta, que no intervino, ve el botón y no la línea, y lo autoriza.
    client.force_login(gente["marta"])
    de_marta = client.get(_url("contrato", c1.pk)).content.decode()
    assert "data-es-su-autor" not in de_marta
    assert "Autorizar contrato" in texto(elemento(de_marta, "[data-autorizacion]"))
    client.post(_url("autorizar", c1.pk))
    c1.refresh_from_db()
    assert (c1.estado, c1.autorizado_por) == (EstadoDeContrato.AUTORIZADO, gente["marta"])


def test_direccion_autoriza_el_que_lleno(obra, direccion, gente, pb):
    elegido = _con_el_alcance(direccion, contrato(obra, gente["ana"]), pb, 1)
    contratos.enviar(gente["beto"], elegido)

    assert direccion.pk in contratos.autores(elegido)
    contratos.autorizar(direccion, elegido)
    elegido.refresh_from_db()
    assert elegido.estado == EstadoDeContrato.AUTORIZADO


def test_direccion_de_otra_obra_que_lo_lleno_no_lo_autoriza_aqui(obra, direccion, gente, pb):
    alameda = crear_obra("Alameda")
    de_alameda = crear_usuario("direccion-de-alameda")
    asignar(de_alameda, "direccion", alameda)
    con_rol(direccion, de_alameda, obra, *CAPTURA_Y_AUTORIZA)
    elegido = _con_el_alcance(de_alameda, contrato(obra, gente["ana"]), pb, 1)
    contratos.enviar(gente["beto"], elegido)

    assert not contratos.le_toca_autorizar(de_alameda, elegido)
    with pytest.raises(contratos.ContratoRechazado, match=NADIE):
        contratos.autorizar(de_alameda, elegido)
    contratos.autorizar(gente["marta"], elegido)  # control: quien no intervino, sí
    elegido.refresh_from_db()
    assert elegido.estado == EstadoDeContrato.AUTORIZADO


def test_cambiar_la_empresa_o_los_dias_antes_de_autorizarse_es_llenarlo(obra, gente, pb):
    elegido = _de_ana_luis_y_beto(obra, gente, pb)

    contratos.cambiar_empresa_y_dias(
        gente["carla"], elegido, empresa=elegido.empresa, dias_de_credito=15
    )

    assert not contratos.le_toca_autorizar(gente["carla"], elegido)
    contratos.autorizar(gente["marta"], elegido)
    elegido.refresh_from_db()
    # Ya autorizado, cambiarlos no hace autor a nadie.
    contratos.cambiar_empresa_y_dias(
        gente["diego"], elegido, empresa=elegido.empresa, dias_de_credito=30
    )
    elegido.refresh_from_db()
    assert elegido.dias_de_credito == 30
    assert gente["diego"].pk not in contratos.autores(elegido)
    assert gente["carla"].pk in contratos.autores(elegido)


def test_ni_el_rechazo_ni_el_reenvio_borran_a_quien_lo_envio(obra, direccion, gente, pb):
    elegido = _con_el_alcance(gente["ana"], contrato(obra, gente["ana"]), pb, 1)
    contratos.enviar(gente["beto"], elegido)
    contratos.rechazar(direccion, elegido, "Faltan precios")
    contratos.enviar(gente["carla"], elegido)
    elegido.refresh_from_db()

    assert elegido.enviado_por == gente["carla"]
    for nombre in ("beto", "carla"):
        assert not contratos.le_toca_autorizar(gente[nombre], elegido), nombre
    contratos.autorizar(gente["marta"], elegido)
    elegido.refresh_from_db()
    assert elegido.estado == EstadoDeContrato.AUTORIZADO


def test_editar_sin_modificaciones_y_abrir_la_pantalla_no_hacen_autor(client, obra, gente, pb):
    elegido = _con_el_alcance(gente["ana"], contrato(obra, gente["ana"]), pb, 1)

    contratos.editar(gente["luis"], elegido)
    client.force_login(gente["beto"])
    assert client.get(_url("contrato", elegido.pk)).status_code == 200

    assert contratos.autores(elegido) == {gente["ana"].pk}
    # Control: cambiar sus datos sí lo hace autor.
    contratos.cambiar_datos(gente["luis"], elegido, iva=D("8"))
    assert contratos.autores(elegido) == {gente["ana"].pk, gente["luis"].pk}


def test_lo_rechazado_al_llenarlo_no_deja_autor(obra, gente, pb):
    elegido = contrato(obra, gente["ana"])
    contratos.enviar(gente["ana"], _con_el_alcance(gente["ana"], elegido, pb, 1))

    with pytest.raises(contratos.ContratoRechazado):
        contratos.editar(gente["luis"], elegido, contratos.Precio(pb.clave, D("1200")))

    assert gente["luis"].pk not in contratos.autores(elegido)


# La estimación.


@pytest.fixture
def del_block(obra, control, residente, direccion, pb, time_machine, archivos_en_memoria):
    """Un subcontrato de «Muro PB» en el edificio 1 a 100 000, autorizado el día 6 con la
    partida en 25, con $5,000.00 retenidos a la fecha de alta; el día 8 la partida llega a 75."""
    _hoy(time_machine, 5)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 25, maistro=el_maistro(obra)
    )
    elegido = con_alcance(
        contrato(obra, control, retencion_acumulada=D("5000")), pb, D("100000"), 1
    )
    _hoy(time_machine, 6)
    elegido = autorizado(elegido, control, direccion)
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    return elegido


def _el_borrador(elegido) -> EstimacionDeSubcontrato:
    return EstimacionDeSubcontrato.objects.get(contrato=elegido, estado=EstadoDeEstimacion.BORRADOR)


def _de_ana_beto_y_carla(gente, del_block):
    """Ana cambia el periodo, Beto agrega una deducción de $12,000.00 y Carla la envía."""
    estimaciones.cambiar_periodo(
        gente["ana"], del_block, inicio=datetime.date(2026, 10, 7), fin=datetime.date(2026, 10, 8)
    )
    estimaciones.agregar_deduccion(gente["beto"], del_block, texto="Limpieza", monto=D("12000"))
    return estimaciones.enviar(gente["carla"], del_block)


def test_quien_la_lleno_o_la_envio_no_la_autoriza_y_marta_si(client, gente, del_block):
    enviada = _de_ana_beto_y_carla(gente, del_block)

    assert enviada.deducciones.get().monto == D("12000.00")
    for nombre in ("ana", "beto", "carla"):
        assert not estimaciones.autorizable(gente[nombre], enviada), nombre
        with pytest.raises(estimaciones.EstimacionRechazada, match=NADIE):
            estimaciones.autorizar(gente[nombre], enviada)
        with pytest.raises(estimaciones.EstimacionRechazada, match=NADIE):
            estimaciones.rechazar(gente[nombre], enviada, "Revisa el periodo")

    client.force_login(gente["beto"])
    html = client.get(_url("estimacion", enviada.pk)).content.decode()
    assert texto(elemento(html, "[data-es-su-autor]")) == NO_PUEDES
    assert "sin-imprimir" in elemento(html, "[data-es-su-autor]")  # no sale en lo impreso
    assert "Autorizar estimación" not in html
    assert client.post(_url("autorizar_estimacion", enviada.pk)).status_code == 403
    rechazo = {"motivo": "Revisa el periodo"}
    assert client.post(_url("rechazar_estimacion", enviada.pk), rechazo).status_code == 403

    client.force_login(gente["marta"])
    de_marta = client.get(_url("estimacion", enviada.pk)).content.decode()
    assert "data-es-su-autor" not in de_marta
    assert "Autorizar estimación" in texto(elemento(de_marta, "[data-autorizacion]"))
    client.post(_url("autorizar_estimacion", enviada.pk))
    enviada.refresh_from_db()
    assert (enviada.estado, enviada.autorizada_por) == (
        EstadoDeEstimacion.AUTORIZADA,
        gente["marta"],
    )


def test_rechazada_y_reenviada_por_otro_quien_la_envio_sigue_sin_poder(direccion, gente, del_block):
    enviada = _de_ana_beto_y_carla(gente, del_block)
    estimaciones.rechazar(direccion, enviada, "Revisa el periodo")
    otra_vez = estimaciones.enviar(gente["diego"], del_block)

    assert otra_vez.pk == enviada.pk
    for nombre in ("carla", "diego", "ana", "beto"):
        assert not estimaciones.autorizable(gente[nombre], otra_vez), nombre
    assert estimaciones.autorizable(gente["marta"], otra_vez)


def _deduccion_de_ana(gente, del_block):
    return estimaciones.agregar_deduccion(gente["ana"], del_block, texto="Limpieza", monto=D("1"))


def _devolucion_de_ana(gente, del_block):
    retencion = del_block.retenciones.get()
    return estimaciones.agregar_devolucion(gente["ana"], del_block, retencion, monto=D("1000"))


_CAPTURAS = {
    "periodo": lambda luis, c, g: estimaciones.cambiar_periodo(
        luis, c, inicio=datetime.date(2026, 10, 7), fin=datetime.date(2026, 10, 8)
    ),
    "amortizacion": lambda luis, c, g: estimaciones.sobrescribir_amortizacion(
        luis, c, monto=D("0"), motivo="Sin anticipo"
    ),
    "retencion": lambda luis, c, g: estimaciones.sobrescribir_retencion(
        luis, c, c.retenciones.get(), monto=D("100"), motivo="Acuerdo con el contratista"
    ),
    "deduccion": lambda luis, c, g: estimaciones.agregar_deduccion(
        luis, c, texto="Limpieza", monto=D("1200")
    ),
    "quitar-deduccion": lambda luis, c, g: estimaciones.quitar_deduccion(
        luis, _deduccion_de_ana(g, c)
    ),
    "devolucion": lambda luis, c, g: estimaciones.agregar_devolucion(
        luis, c, c.retenciones.get(), monto=D("1000")
    ),
    "quitar-devolucion": lambda luis, c, g: estimaciones.quitar_devolucion(
        luis, _devolucion_de_ana(g, c)
    ),
}


@pytest.mark.parametrize("captura", list(_CAPTURAS))
def test_cada_captura_de_la_estimacion_deja_autor(gente, del_block, captura):
    _CAPTURAS[captura](gente["luis"], del_block, gente)

    borrador = _el_borrador(del_block)
    assert gente["luis"].pk in estimaciones.autores(borrador)
    enviada = estimaciones.enviar(gente["carla"], del_block)
    assert not estimaciones.autorizable(gente["luis"], enviada)
    assert estimaciones.autorizable(gente["marta"], enviada)


def test_una_captura_rechazada_no_deja_autor(gente, del_block):
    _deduccion_de_ana(gente, del_block)
    retencion = del_block.retenciones.get()

    with pytest.raises(estimaciones.EstimacionRechazada, match="por devolver"):
        estimaciones.agregar_devolucion(gente["luis"], del_block, retencion, monto=D("999999"))

    assert estimaciones.autores(_el_borrador(del_block)) == {gente["ana"].pk}


def test_capturar_desde_la_pantalla_deja_autor(client, gente, del_block):
    client.force_login(gente["luis"])

    client.post(
        _url("deducciones_del_borrador", del_block.pk), {"texto": "Limpieza", "monto": "1200"}
    )

    assert estimaciones.autores(_el_borrador(del_block)) == {gente["luis"].pk}


# Pendientes.


def test_en_pendientes_no_le_sale_a_quien_lo_lleno_y_a_marta_si(
    obra, direccion, gente, pb, del_block
):
    c2 = _de_ana_luis_y_beto(obra, gente, pb, 2)  # el edificio 1 ya es del de Block
    enviada = _de_ana_beto_y_carla(gente, del_block)

    def folios(quien):
        return {(p.que, p.folio) for p in pendientes.de(quien)}

    de_marta = folios(gente["marta"])
    assert ("Contrato por autorizar", c2.folio) in de_marta
    assert any(que == "Estimación de subcontrato por autorizar" for que, _ in de_marta)
    assert ("Contrato por autorizar", c2.folio) not in folios(gente["luis"])
    assert not any(
        que == "Estimación de subcontrato por autorizar" for que, _ in folios(gente["ana"])
    )
    # Control: a Luis sí le sale la estimación, que no llenó, y a Ana no el contrato que creó.
    assert any(que == "Estimación de subcontrato por autorizar" for que, _ in folios(gente["luis"]))
    assert ("Contrato por autorizar", c2.folio) not in folios(gente["ana"])
    assert enviada.estado == EstadoDeEstimacion.POR_AUTORIZAR


def test_con_tres_que_intervinieron_la_cuenta_de_partidas_no_se_multiplica(
    obra, direccion, gente, pb
):
    # Nora autoriza sin ver costos: ve cuántas partidas × lote lleva el contrato.
    nora = con_rol(
        direccion, crear_usuario("nora"), obra, "subcontratos.ver", "subcontratos.autorizar"
    )
    elegido = _con_el_alcance(gente["luis"], contrato(obra, gente["ana"]), pb, 1, 2, 3)
    contratos.cambiar_datos(gente["carla"], elegido, iva=D("8"))
    contratos.enviar(gente["beto"], elegido)
    # Uno suyo, por autorizar, para que Pendientes le quite lo propio.
    suyo = _con_el_alcance(nora, contrato(obra, gente["ana"]), pb, 1)
    contratos.enviar(gente["beto"], suyo)

    (del_contrato,) = [p for p in pendientes.de(nora) if p.que == "Contrato por autorizar"]

    assert len(contratos.autores(elegido)) == 4  # Ana, Luis, Carla y Beto
    assert (del_contrato.folio, del_contrato.cifra, del_contrato.unidad) == (
        elegido.folio,
        "3",
        "partidas × lote",
    )
    for quien in (nora, gente["marta"], gente["luis"]):
        assert pendientes.contar(quien) == len(pendientes.de(quien))
