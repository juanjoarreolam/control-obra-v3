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
from subcontratos.tests.utiles import (
    CIMA,
    HERRERIA,
    autorizado,
    con_alcance,
    contratista,
    contrato,
    empresa,
    en_lotes,
    solo_la_retencion,
)
from tests.elementos import elemento, texto
from tests.envio import envio_al_abrir
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

NO_PUEDES = (
    "No puedes autorizarlo: lo creaste, lo llenaste o lo enviaste tú. Lo autoriza dirección u "
    "otra persona con ese permiso."
)
NO_PUEDES_LA_ESTIMACION = (
    "No puedes autorizarla: la llenaste o la enviaste tú. La autoriza dirección u otra persona "
    "con ese permiso."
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
    envio = envio_al_abrir(client, _url("contrato", c1.pk), "[data-autorizar-contrato]")
    client.post(_url("autorizar", c1.pk), envio)
    c1.refresh_from_db()
    assert (c1.estado, c1.autorizado_por) == (EstadoDeContrato.AUTORIZADO, gente["marta"])


SIN_AUTORIZAR = ("subcontratos.ver", "subcontratos.editar", "costos.ver")
SE_REVISA = "Por autorizar: no se edita mientras dirección lo revisa."


def test_a_quien_lo_lleno_sin_el_permiso_de_autorizar_no_se_le_dice_que_es_su_autor(
    client, obra, direccion, gente, pb
):
    """Rita captura sin «autorizar»: aunque lo llenó, la nota de «No puedes autorizarlo» no es
    para ella. A Luis, que también lo llenó y sí tiene el permiso, le sale."""
    rita = con_rol(direccion, crear_usuario("rita"), obra, *SIN_AUTORIZAR)
    elegido = _con_el_alcance(rita, contrato(obra, gente["ana"]), pb, 1)
    contratos.cambiar_datos(gente["luis"], elegido, iva=D("8"))
    contratos.enviar(gente["beto"], elegido)
    assert rita.pk in contratos.autores(elegido)

    client.force_login(rita)
    de_rita = client.get(_url("contrato", elegido.pk)).content.decode()
    client.force_login(gente["luis"])
    de_luis = client.get(_url("contrato", elegido.pk)).content.decode()

    assert "data-es-su-autor" not in de_rita
    assert NO_PUEDES not in de_rita
    assert texto(elemento(de_rita, "[data-por-autorizar]")) == SE_REVISA
    assert texto(elemento(de_luis, "[data-es-su-autor]")) == NO_PUEDES  # control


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


def _los_datos_como_estan(elegido) -> dict:
    """Lo que manda «Datos» cuando se pulsa Guardar sin tocar nada: sus datos y su «Retención»."""
    (retencion,) = elegido.retenciones.all()
    return {
        "tipo": elegido.tipo,
        "contratista": elegido.contratista_id,
        "empresa": elegido.empresa_id,
        "dias_de_credito": str(elegido.dias_de_credito),
        "iva": str(elegido.iva),
        "ya_estimado": str(elegido.ya_estimado),
        "anticipo_por_amortizar": str(elegido.anticipo_por_amortizar),
        "retenciones-TOTAL_FORMS": "1",
        "retenciones-INITIAL_FORMS": "1",
        "retenciones-0-nombre": retencion.nombre,
        "retenciones-0-porcentaje": str(retencion.porcentaje),
        "retenciones-0-retenido": str(retencion.retenido_al_alta),
    }


def _de_ana_con_saldos(obra, gente, pb):
    """De Ana, en borrador y con alcance: a 15 días, con $3,000.00 retenidos, $40,000.00 ya
    estimados y $12,000.00 de anticipo por amortizar a la fecha de alta."""
    elegido = contrato(
        obra,
        gente["ana"],
        dias_de_credito=15,
        retencion_acumulada=D("3000"),
        ya_estimado=D("40000"),
        anticipo_por_amortizar=D("12000"),
    )
    return _con_el_alcance(gente["ana"], elegido, pb, 1)


def test_guardar_los_datos_sin_cambios_no_hace_autor(client, obra, gente, pb):
    """Luis pulsa Guardar en «Datos» sin tocar nada y, ya enviado, Carla guarda la misma empresa
    y los mismos días: ninguno lo llenó, y los dos lo pueden autorizar."""
    elegido = _de_ana_con_saldos(obra, gente, pb)
    como_estaba = contratos.datos_de(elegido)

    client.force_login(gente["luis"])
    guardado = client.post(_url("datos", elegido.pk), _los_datos_como_estan(elegido))
    contratos.cambiar_datos(gente["diego"], elegido, **como_estaba)
    contratos.enviar(gente["ana"], elegido)
    client.force_login(gente["carla"])
    de_la_empresa = client.post(
        _url("empresa", elegido.pk), {"empresa": elegido.empresa_id, "dias_de_credito": "15"}
    )

    assert (guardado.status_code, de_la_empresa.status_code) == (302, 302)
    elegido.refresh_from_db()
    assert contratos.datos_de(elegido) == como_estaba
    assert contratos.autores(elegido) == {gente["ana"].pk}
    for nombre in ("luis", "diego", "carla"):
        assert contratos.autorizable(gente[nombre], elegido), nombre
    assert not contratos.autorizable(gente["ana"], elegido)  # control: Ana sí es su autora


_UN_DATO_DISTINTO = {
    "tipo": lambda c: {"tipo": "destajo"},
    "contratista": lambda c: {"contratista": contratista(HERRERIA)},
    "empresa": lambda c: {"empresa": empresa(CIMA)},
    "dias": lambda c: {"dias_de_credito": 30},
    "iva": lambda c: {"iva": D("8")},
    "ya-estimado": lambda c: {"ya_estimado": D("40000.01")},
    "anticipo": lambda c: {"anticipo_por_amortizar": D("11999.99")},
    "retencion-otro-porcentaje": lambda c: {"retenciones": solo_la_retencion(D("4"), D("3000"))},
    "retencion-otro-retenido": lambda c: {"retenciones": solo_la_retencion(D("5"), D("2999.99"))},
    "retencion-otro-nombre": lambda c: {
        "retenciones": [contratos.RetencionDelAlta("Fondo de garantía", D("5"), D("3000"))]
    },
    "sin-retenciones": lambda c: {"retenciones": []},
    "una-retencion-mas": lambda c: {
        "retenciones": [
            *solo_la_retencion(D("5"), D("3000")),
            contratos.RetencionDelAlta("Vicios ocultos", D("2")),
        ]
    },
}


@pytest.mark.parametrize("dato", list(_UN_DATO_DISTINTO))
def test_guardar_los_datos_con_uno_solo_distinto_si_hace_autor(obra, gente, pb, dato):
    elegido = _de_ana_con_saldos(obra, gente, pb)

    contratos.cambiar_datos(gente["luis"], elegido, **_UN_DATO_DISTINTO[dato](elegido))

    assert contratos.autores(elegido) == {gente["ana"].pk, gente["luis"].pk}


def test_cambiar_solo_la_empresa_antes_de_autorizarse_es_llenarlo(obra, gente, pb):
    elegido = _de_ana_luis_y_beto(obra, gente, pb)

    contratos.cambiar_empresa_y_dias(
        gente["carla"], elegido, empresa=empresa(CIMA), dias_de_credito=elegido.dias_de_credito
    )

    assert gente["carla"].pk in contratos.autores(elegido)
    assert not contratos.autorizable(gente["carla"], elegido)
    assert contratos.autorizable(gente["marta"], elegido)  # control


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
    assert texto(elemento(html, "[data-es-su-autor]")) == NO_PUEDES_LA_ESTIMACION
    assert "sin-imprimir" in elemento(html, "[data-es-su-autor]")  # no sale en lo impreso
    assert "Autorizar estimación" not in html
    assert client.post(_url("autorizar_estimacion", enviada.pk)).status_code == 403
    rechazo = {"motivo": "Revisa el periodo"}
    assert client.post(_url("rechazar_estimacion", enviada.pk), rechazo).status_code == 403

    client.force_login(gente["marta"])
    de_marta = client.get(_url("estimacion", enviada.pk)).content.decode()
    assert "data-es-su-autor" not in de_marta
    assert "Autorizar estimación" in texto(elemento(de_marta, "[data-autorizacion]"))
    envio = envio_al_abrir(client, _url("estimacion", enviada.pk), "[data-autorizar-estimacion]")
    client.post(_url("autorizar_estimacion", enviada.pk), envio)
    enviada.refresh_from_db()
    assert (enviada.estado, enviada.autorizada_por) == (
        EstadoDeEstimacion.AUTORIZADA,
        gente["marta"],
    )


def test_a_quien_la_lleno_sin_el_permiso_de_autorizar_no_se_le_dice_que_es_su_autora(
    client, obra, direccion, gente, del_block
):
    """Rita captura sin «autorizar» y le agrega una deducción: la ve por autorizar sin la nota,
    que sí le sale a Beto, que también la llenó y tiene el permiso."""
    rita = con_rol(direccion, crear_usuario("rita"), obra, *SIN_AUTORIZAR)
    estimaciones.agregar_deduccion(rita, del_block, texto="Andamios", monto=D("300"))
    enviada = _de_ana_beto_y_carla(gente, del_block)
    assert rita.pk in estimaciones.autores(enviada)

    client.force_login(rita)
    de_rita = client.get(_url("estimacion", enviada.pk))
    client.force_login(gente["beto"])
    de_beto = client.get(_url("estimacion", enviada.pk)).content.decode()

    assert de_rita.status_code == 200
    assert "data-es-su-autor" not in de_rita.content.decode()
    assert "No puedes autorizarla" not in de_rita.content.decode()
    assert "Andamios" in de_rita.content.decode()  # control: es la estimación, con lo suyo
    assert texto(elemento(de_beto, "[data-es-su-autor]")) == NO_PUEDES_LA_ESTIMACION  # control


def test_rechazada_y_reenviada_por_otro_quien_la_envio_sigue_sin_poder(direccion, gente, del_block):
    enviada = _de_ana_beto_y_carla(gente, del_block)
    estimaciones.rechazar(direccion, enviada, "Revisa el periodo")
    otra_vez = estimaciones.enviar(gente["diego"], del_block)

    assert otra_vez.pk == enviada.pk
    for nombre in ("carla", "diego", "ana", "beto"):
        assert not estimaciones.autorizable(gente[nombre], otra_vez), nombre
    assert estimaciones.autorizable(gente["marta"], otra_vez)


def test_a_la_que_solo_dice_quien_la_envio_no_la_autoriza_quien_la_envio(gente, del_block):
    """De la que ya estaba enviada al cambiar la regla no consta quién intervino: la protege
    quien la envió (ADR 0002, enmienda del 2026-12-21), también en Pendientes."""
    enviada = estimaciones.enviar(gente["carla"], del_block)
    enviada.intervinieron.clear()
    que = "Estimación de subcontrato por autorizar"

    assert estimaciones.autores(enviada) == {gente["carla"].pk}
    assert not estimaciones.autorizable(gente["carla"], enviada)
    assert not any(p.que == que for p in pendientes.de(gente["carla"]))
    # Control: a Marta, que no la envió, sí le toca y le sale.
    assert estimaciones.autorizable(gente["marta"], enviada)
    assert any(p.que == que for p in pendientes.de(gente["marta"]))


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


def test_quitar_lo_que_otro_ya_quito_no_hace_autor(gente, del_block):
    deduccion = _deduccion_de_ana(gente, del_block)
    devolucion = _devolucion_de_ana(gente, del_block)
    estimaciones.quitar_deduccion(gente["ana"], deduccion)
    estimaciones.quitar_devolucion(gente["ana"], devolucion)

    estimaciones.quitar_deduccion(gente["luis"], deduccion)
    estimaciones.quitar_devolucion(gente["luis"], devolucion)

    assert estimaciones.autores(_el_borrador(del_block)) == {gente["ana"].pk}


def test_capturar_desde_la_pantalla_deja_autor(client, gente, del_block):
    client.force_login(gente["luis"])

    client.post(
        _url("deducciones_del_borrador", del_block.pk), {"texto": "Limpieza", "monto": "1200"}
    )

    assert estimaciones.autores(_el_borrador(del_block)) == {gente["luis"].pk}


def test_guardar_el_borrador_sin_cambios_no_hace_autor(client, gente, del_block):
    """Ana le pone al borrador su periodo, una amortización y lo que retiene. Luis guarda cada
    uno tal como estaba, desde la pantalla: no la llenó, y la autoriza."""
    retencion = del_block.retenciones.get()
    periodo = {"inicio": datetime.date(2026, 10, 7), "fin": datetime.date(2026, 10, 8)}
    estimaciones.cambiar_periodo(gente["ana"], del_block, **periodo)
    estimaciones.sobrescribir_amortizacion(
        gente["ana"], del_block, monto=D("0"), motivo="Sin anticipo"
    )
    estimaciones.sobrescribir_retencion(
        gente["ana"], del_block, retencion, monto=D("100"), motivo="Acuerdo con el contratista"
    )

    client.force_login(gente["luis"])
    client.post(
        _url("periodo_del_borrador", del_block.pk), {"inicio": "2026-10-07", "fin": "2026-10-08"}
    )
    client.post(
        _url("amortizacion_del_borrador", del_block.pk), {"monto": "0.00", "motivo": "Sin anticipo"}
    )
    client.post(
        _url("retencion_del_borrador", del_block.pk),
        {"retencion": retencion.pk, "monto": "100", "motivo": "Acuerdo con el contratista"},
    )

    borrador = _el_borrador(del_block)
    assert (borrador.inicio, borrador.fin) == (periodo["inicio"], periodo["fin"])
    assert (borrador.amortizacion_sobrescrita, borrador.motivo_de_la_amortizacion) == (
        D("0.00"),
        "Sin anticipo",
    )
    assert borrador.retenciones.get().sobrescrita == D("100.00")
    assert estimaciones.autores(borrador) == {gente["ana"].pk}
    enviada = estimaciones.enviar(gente["carla"], del_block)
    assert estimaciones.autorizable(gente["luis"], enviada)
    assert not estimaciones.autorizable(gente["ana"], enviada)  # control: Ana sí la llenó


def test_volver_a_lo_calculado_sin_nada_sobrescrito_no_hace_autor(gente, del_block):
    """Guardar vacías la amortización y la retención de un borrador que no las sobrescribe no
    cambia nada: ni lo hace autor ni le crea la fila al borrador."""
    retencion = del_block.retenciones.get()

    estimaciones.sobrescribir_amortizacion(gente["luis"], del_block, monto=None, motivo="")
    estimaciones.sobrescribir_retencion(gente["luis"], del_block, retencion, monto=None, motivo="")

    assert not EstimacionDeSubcontrato.objects.filter(contrato=del_block).exists()
    # Con el borrador ya capturado por Ana, igual.
    _deduccion_de_ana(gente, del_block)
    estimaciones.sobrescribir_amortizacion(gente["luis"], del_block, monto=None, motivo="Nada")
    estimaciones.sobrescribir_retencion(gente["luis"], del_block, retencion, monto=None, motivo="")
    assert estimaciones.autores(_el_borrador(del_block)) == {gente["ana"].pk}


_OTRA_CAPTURA = {
    "otro-inicio": lambda luis, c: estimaciones.cambiar_periodo(
        luis, c, inicio=datetime.date(2026, 10, 8), fin=datetime.date(2026, 10, 8)
    ),
    "otro-fin": lambda luis, c: estimaciones.cambiar_periodo(
        luis, c, inicio=datetime.date(2026, 10, 7), fin=datetime.date(2026, 10, 7)
    ),
    "otra-amortizacion": lambda luis, c: estimaciones.sobrescribir_amortizacion(
        luis, c, monto=D("0.01"), motivo="Sin anticipo"
    ),
    "otro-motivo-de-la-amortizacion": lambda luis, c: estimaciones.sobrescribir_amortizacion(
        luis, c, monto=D("0"), motivo="Ya se amortizó"
    ),
    "la-amortizacion-calculada": lambda luis, c: estimaciones.sobrescribir_amortizacion(
        luis, c, monto=None, motivo=""
    ),
    "otra-retencion": lambda luis, c: estimaciones.sobrescribir_retencion(
        luis, c, c.retenciones.get(), monto=D("99.99"), motivo="Acuerdo con el contratista"
    ),
    "otro-motivo-de-la-retencion": lambda luis, c: estimaciones.sobrescribir_retencion(
        luis, c, c.retenciones.get(), monto=D("100"), motivo="Lo pidió dirección"
    ),
    "la-retencion-calculada": lambda luis, c: estimaciones.sobrescribir_retencion(
        luis, c, c.retenciones.get(), monto=None, motivo=""
    ),
}


@pytest.mark.parametrize("captura", list(_OTRA_CAPTURA))
def test_guardar_el_borrador_con_un_solo_cambio_si_hace_autor(gente, del_block, captura):
    estimaciones.cambiar_periodo(
        gente["ana"], del_block, inicio=datetime.date(2026, 10, 7), fin=datetime.date(2026, 10, 8)
    )
    estimaciones.sobrescribir_amortizacion(
        gente["ana"], del_block, monto=D("0"), motivo="Sin anticipo"
    )
    estimaciones.sobrescribir_retencion(
        gente["ana"],
        del_block,
        del_block.retenciones.get(),
        monto=D("100"),
        motivo="Acuerdo con el contratista",
    )

    _OTRA_CAPTURA[captura](gente["luis"], del_block)

    assert estimaciones.autores(_el_borrador(del_block)) == {gente["ana"].pk, gente["luis"].pk}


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
