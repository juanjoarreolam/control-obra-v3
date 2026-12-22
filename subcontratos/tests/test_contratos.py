"""Contrato con contratista (#224): alta, alcance por posición, autorización y cambios al
contrato, por las funciones de `subcontratos.contratos`."""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from avance import alcance as de_avance
from avance.tests.utiles import el_maistro, muro_partido
from compras.tests.utiles import arboleda
from cuentas.models import Cambio
from obras.models import AvisoRecibido
from obras.tests.utiles import avisos_de
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    de_otro_archivo,
    edificio_1_rehecho,
    modificado_en_opus,
    prototipo_con_menos_replicas_en_el_2,
    publicar_sintetico,
    renglon_de_opus,
)
from subcontratos import alcance, contratos
from subcontratos.models import ContratoConContratista, EstadoDeCambio, EstadoDeContrato
from subcontratos.tests.utiles import (
    BLOCK,
    FALTAN_PRECIOS,
    HERRERIA,
    NO_SE_JUSTIFICA,
    autorizado,
    capturado,
    con_alcance,
    contrato,
    en_lotes,
    solo_con,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _arboleda(**opciones):
    """La obra sintética de compras (`arboleda`) y su control de obra."""
    g = arboleda(**opciones)
    return g, get_user_model().objects.get(username="control")


def _pasos_base(elegido):
    return {
        (f.partida.nombre, f.lote.nombre): (f.paso_base, f.entro_el)
        for r in contratos.alcance(elegido)
        for f in r.partidas
    }


def test_el_alta_lleva_el_siguiente_numero_de_la_obra_y_queda_en_borrador(obra, control, otra_obra):
    valle, control_valle, _ = otra_obra
    primero = contrato(obra, control, tipo="destajo", iva=D("0"), retencion=D("0"))
    segundo = contrato(obra, control, HERRERIA, ya_estimado=D("40000"))
    en_valle = contrato(valle, control_valle)  # el consecutivo es de cada obra

    assert (primero.folio, segundo.folio, en_valle.folio) == ("C-1", "C-2", "C-1")
    assert primero.estado == EstadoDeContrato.BORRADOR
    assert primero.get_tipo_display() == "Destajo"
    assert str(segundo) == f"C-2 de {HERRERIA}"
    assert (segundo.iva, segundo.retenciones.get().porcentaje, segundo.ya_estimado) == (
        D("16"),
        D("5"),
        D("40000"),
    )
    assert primero.creado_por == control


@pytest.mark.parametrize("datos", [{"iva": D("101")}, {"retencion": D("-1")}])
def test_los_porcentajes_van_de_0_a_100(obra, control, datos):
    with pytest.raises(contratos.ContratoRechazado, match="va de 0 a 100"):
        contrato(obra, control, **datos)


def test_el_monto_es_precio_por_partidas_lote_del_alcance(obra, control, muros):
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("1000"), 1, 2, 3)
    con_alcance(elegido, muros["Muro N1"], D("2000"), 1, 2)

    assert contratos.monto(elegido) == D("7000")
    filas = [(r.nombre, r.precio, len(r.partidas), r.monto) for r in contratos.alcance(elegido)]
    assert filas == [("Muro PB", D("1000"), 3, D("3000")), ("Muro N1", D("2000"), 2, D("4000"))]


def test_mezcla_presupuestos_de_la_obra_y_sin_lotes_la_partida_va_sin_lote():
    g, control = _arboleda()
    urbanizacion = publicar_sintetico(
        g.obra, de_otro_archivo("Urbanización"), nivel_de_lotificacion=None
    ).presupuesto
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 10)])
    (banqueta,) = vigente.posiciones(urbanizacion)
    muros = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Muros")
    elegido = contrato(g.obra, control)

    contratos.editar(
        elegido.creado_por,
        elegido,
        contratos.Entra(muros.clave, [g.muros(1), g.muros(2)], D("500")),
        contratos.Entra(banqueta.clave, banqueta.partidas, D("2000")),
    )

    assert contratos.monto(elegido) == D("3000")
    filas = [(r.presupuesto, [f.lote_id for f in r.partidas]) for r in contratos.alcance(elegido)]
    assert filas == [
        (g.presupuesto, [g.muros(1).lote_id, g.muros(2).lote_id]),
        (urbanizacion, [None]),
    ]


def test_agregar_una_partida_lote_que_ya_esta_en_otro_contrato_autorizado_lo_nombra(
    obra, control, direccion, muros
):
    primero = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1, 2, 3)
    autorizado(primero, control, direccion)
    segundo = contrato(obra, control, HERRERIA)

    with pytest.raises(contratos.ContratoRechazado, match=f"C-1 de {BLOCK}"):
        con_alcance(segundo, muros["Muro PB"], D("900"), 3)
    con_alcance(segundo, muros["Muro N1"], D("900"), 3)  # otra posición en el mismo lote, sí

    assert contratos.monto(segundo) == D("900")


def test_un_borrador_no_aparta_ni_tiene_pasos_base(
    obra, control, residente, direccion, muros, archivos_en_memoria
):
    pb = muros["Muro PB"]
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 50, maistro=el_maistro(obra)
    )
    primero = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    segundo = con_alcance(contrato(obra, control, HERRERIA), pb, D("900"), 1)  # no lo aparta

    assert _pasos_base(primero) == {("Muro PB", "Entrega de Edificio 1"): (None, None)}
    autorizado(segundo, control, direccion)
    with pytest.raises(contratos.ContratoRechazado, match=f"C-2 de {HERRERIA}"):
        contratos.enviar(control, primero)


def test_autorizar_guarda_el_paso_validado_ese_dia_como_paso_base(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 20)
    pb = muros["Muro PB"]
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 50, maistro=el_maistro(obra)
    )
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 2)
    contratos.enviar(control, elegido)
    # Entre el envío y la autorización avanza: cuenta el paso del día en que se autoriza.
    _hoy(time_machine, 21)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )

    _hoy(time_machine, 22)
    contratos.autorizar(direccion, elegido)

    elegido.refresh_from_db()
    assert elegido.estado == EstadoDeContrato.AUTORIZADO
    assert elegido.autorizado_por == direccion
    hoy = datetime.date(2026, 10, 22)
    assert _pasos_base(elegido) == {
        ("Muro PB", "Entrega de Edificio 1"): (75, hoy),
        ("Muro PB", "Entrega de Edificio 2"): (0, hoy),
    }


def test_nadie_autoriza_lo_que_creo_salvo_direccion(obra, direccion, gerente, muros):
    suyo = con_alcance(contrato(obra, gerente), muros["Muro PB"], D("1000"), 1)
    contratos.enviar(gerente, suyo)
    suyo.refresh_from_db()

    assert not contratos.autorizable(gerente, suyo)
    with pytest.raises(
        contratos.ContratoRechazado, match="nadie autoriza lo que creó, llenó o envió"
    ):
        contratos.autorizar(gerente, suyo)

    de_direccion = con_alcance(contrato(obra, direccion, HERRERIA), muros["Muro N1"], D("10"), 1)
    contratos.enviar(direccion, de_direccion)
    de_direccion.refresh_from_db()
    assert contratos.autorizable(direccion, de_direccion)
    contratos.autorizar(direccion, de_direccion)  # dirección sí autoriza lo suyo


def test_sin_alcance_no_se_envia_y_por_autorizar_no_se_edita(obra, control, muros):
    elegido = contrato(obra, control)
    with pytest.raises(contratos.ContratoRechazado, match="al menos una partida"):
        contratos.enviar(control, elegido)

    con_alcance(elegido, muros["Muro PB"], D("1000"), 1)
    contratos.enviar(control, elegido)
    with pytest.raises(contratos.ContratoRechazado, match="por autorizar"):
        con_alcance(elegido, muros["Muro N1"], D("1000"), 1)


def test_como_se_modifica_y_modificar_deciden_por_los_tres_estados(obra, control, direccion, muros):
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1)
    assert contratos.como_se_modifica(elegido).modo == contratos.ModoDeModificar.DIRECTO

    arranque = contratos.Anticipo(D("30000"), datetime.date(2026, 10, 15))
    assert contratos.modificar(control, elegido, "", arranque) is None
    (primero,) = elegido.anticipos.all()
    assert (primero.monto, primero.fecha) == (D("30000"), datetime.date(2026, 10, 15))
    assert not elegido.cambios.exists()

    contratos.enviar(control, elegido)
    elegido.refresh_from_db()
    porque = "El C-1 está por autorizar: no se edita mientras dirección lo revisa."
    por_autorizar = contratos.como_se_modifica(elegido)
    assert por_autorizar.modo == contratos.ModoDeModificar.NO_SE_MODIFICA
    assert por_autorizar.porque == porque
    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        contratos.modificar(
            control,
            elegido,
            "Otro anticipo",
            contratos.Anticipo(D("12500"), datetime.date(2026, 10, 20)),
            contratos.SinAnticipo(primero),
        )
    assert str(rechazo.value) == porque
    assert [a.monto for a in elegido.anticipos.all()] == [D("30000")]
    assert not elegido.cambios.exists()

    contratos.autorizar(direccion, elegido)
    elegido.refresh_from_db()
    assert contratos.como_se_modifica(elegido).modo == contratos.ModoDeModificar.CON_UN_CAMBIO
    with pytest.raises(contratos.ContratoRechazado, match="Describe el cambio"):
        contratos.modificar(control, elegido, " ", contratos.SinAnticipo(primero))
    cambio = contratos.modificar(
        control, elegido, "Se cancela el anticipo", contratos.SinAnticipo(primero)
    )

    assert cambio.estado == EstadoDeCambio.POR_AUTORIZAR
    assert cambio.descripcion == "Se cancela el anticipo"
    assert list(elegido.cambios.all()) == [cambio]
    assert [a.monto for a in elegido.anticipos.all()] == [D("30000")]


def test_modificar_decide_con_el_contrato_de_la_base_y_no_con_el_que_recibe(
    obra, control, direccion, muros
):
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1)
    anticipo = contratos.Anticipo(D("30000"), datetime.date(2026, 10, 15))

    en_borrador = ContratoConContratista.objects.get(pk=elegido.pk)
    contratos.enviar(control, elegido)
    assert en_borrador.estado == EstadoDeContrato.BORRADOR
    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        contratos.modificar(control, en_borrador, "", anticipo)
    assert str(rechazo.value) == (
        "El C-1 está por autorizar: no se edita mientras dirección lo revisa."
    )
    assert not elegido.anticipos.exists()
    assert not elegido.cambios.exists()

    por_autorizar = ContratoConContratista.objects.get(pk=elegido.pk)
    contratos.rechazar(
        direccion, ContratoConContratista.objects.get(pk=elegido.pk), "Falta el anticipo"
    )
    assert por_autorizar.estado == EstadoDeContrato.POR_AUTORIZAR
    assert contratos.modificar(control, por_autorizar, "", anticipo) is None
    assert [(a.monto, a.fecha) for a in elegido.anticipos.all()] == [
        (D("30000"), datetime.date(2026, 10, 15))
    ]
    assert not elegido.cambios.exists()


def test_un_contrato_autorizado_no_se_edita_solo_cambia_con_cambios(
    obra, control, direccion, muros
):
    elegido = autorizado(
        con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1), control, direccion
    )

    with pytest.raises(contratos.ContratoRechazado, match="propone un cambio"):
        con_alcance(elegido, muros["Muro N1"], D("1000"), 1)
    with pytest.raises(contratos.ContratoRechazado, match="propone un cambio"):
        contratos.cambiar_datos(elegido.creado_por, elegido, iva=D("8"))
    assert contratos.monto(elegido) == D("1000")


def test_el_rechazo_vuelve_a_borrador_editable_con_el_motivo_y_queda_en_el_historial(
    obra, control, direccion, muros
):
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1)
    contratos.enviar(control, elegido)

    with pytest.raises(contratos.ContratoRechazado, match="motivo"):
        contratos.rechazar(direccion, elegido, "  ")
    contratos.rechazar(direccion, elegido, "El precio está por encima de Opus")

    elegido.refresh_from_db()
    assert elegido.estado == EstadoDeContrato.BORRADOR
    assert elegido.motivo_del_rechazo == "El precio está por encima de Opus"
    assert elegido.rechazado_por == direccion
    contratos.editar(
        elegido.creado_por, elegido, contratos.Precio(muros["Muro PB"].clave, D("800"))
    )  # editable
    contratos.enviar(control, elegido)
    contratos.autorizar(direccion, elegido)

    rechazo, autorizacion = Cambio.objects.filter(descripcion__contains="C-1").order_by("id")
    assert rechazo.quien == direccion
    assert "Rechazó el contrato C-1" in rechazo.descripcion
    assert "El precio está por encima de Opus" in rechazo.descripcion
    assert autorizacion.quien == direccion
    assert "Autorizó el contrato C-1" in autorizacion.descripcion
    assert autorizacion.detalle["contrato_con_contratista"] == elegido.pk


def test_un_cambio_no_cambia_nada_hasta_que_dirección_lo_autoriza(obra, control, direccion, muros):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    elegido = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    with pytest.raises(contratos.ContratoRechazado, match="Describe el cambio"):
        contratos.proponer_cambio(control, elegido, "", contratos.Iva(D("8")))

    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Entra el muro de N1 en el edificio 2 y baja el IVA",
        contratos.Entra(n1.clave, en_lotes(n1, 2), D("2000")),
        contratos.Precio(pb.clave, D("1100")),
        contratos.Iva(D("8")),
        contratos.Retencion(D("0"), elegido.retenciones.get()),
        contratos.Anticipo(D("30000"), datetime.date(2026, 10, 15)),
    )

    assert cambio.estado == EstadoDeCambio.POR_AUTORIZAR
    assert contratos.monto(elegido) == D("1000")
    assert not elegido.anticipos.exists()
    elegido.refresh_from_db()
    assert (elegido.iva, elegido.retenciones.get().porcentaje) == (D("16"), D("5"))

    contratos.autorizar_cambio(direccion, cambio)

    elegido.refresh_from_db()
    assert contratos.monto(elegido) == D("3100")
    assert (elegido.iva, elegido.retenciones.get().porcentaje) == (D("8"), D("0"))
    assert [(a.monto, a.fecha) for a in elegido.anticipos.all()] == [
        (D("30000"), datetime.date(2026, 10, 15))
    ]
    assert "Autorizó el cambio 1 al contrato C-1" in Cambio.objects.first().descripcion


def test_un_cambio_rechazado_no_se_aplica_y_queda_en_el_historial(obra, control, direccion, muros):
    pb = muros["Muro PB"]
    elegido = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    cambio = contratos.proponer_cambio(
        control, elegido, "Sube el precio", contratos.Precio(pb.clave, D("5000"))
    )

    contratos.rechazar_cambio(direccion, cambio, "No se justifica")

    cambio.refresh_from_db()
    assert (cambio.estado, cambio.motivo, cambio.resuelto_por) == (
        EstadoDeCambio.RECHAZADO,
        "No se justifica",
        direccion,
    )
    assert contratos.monto(elegido) == D("1000")
    assert "Rechazó el cambio 1 al contrato C-1" in Cambio.objects.first().descripcion
    with pytest.raises(contratos.ContratoRechazado, match="no está por autorizar"):
        contratos.autorizar_cambio(direccion, cambio)


def test_un_cambio_que_quita_una_partida_la_libera_ese_dia_y_conserva_lo_validado(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 20)
    pb = muros["Muro PB"]
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 25, maistro=el_maistro(obra)
    )
    primero = autorizado(
        con_alcance(contrato(obra, control), pb, D("1000"), 1, 2), control, direccion
    )
    _hoy(time_machine, 27)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    cambio = contratos.proponer_cambio(
        control, primero, "El edificio 1 pasa a Herrería", contratos.Sale(en_lotes(pb, 1))
    )
    segundo = contrato(obra, control, HERRERIA)
    with pytest.raises(contratos.ContratoRechazado, match=f"C-1 de {BLOCK}"):
        con_alcance(segundo, pb, D("900"), 1)  # mientras el cambio no se autorice, sigue en C-1

    contratos.autorizar_cambio(direccion, cambio)
    autorizado(con_alcance(segundo, pb, D("900"), 1), control, direccion)  # ese mismo día

    (renglon,) = contratos.alcance(primero)
    (quitada,) = renglon.quitadas
    assert (quitada.lote.nombre, quitada.quitada_el, quitada.paso_al_quitar) == (
        "Entrega de Edificio 1",
        datetime.date(2026, 10, 27),
        75,
    )
    assert quitada.paso_base == 25  # lo estimable para A: de 25 a 75
    # El edificio 2 de su base 0 a 100 %, más lo devengado por el 1: de 25 a 75.
    assert contratos.monto(primero) == D("1500")
    hoy = datetime.date(2026, 10, 27)
    assert _pasos_base(segundo) == {("Muro PB", "Entrega de Edificio 1"): (75, hoy)}
    assert contratos.monto(segundo) == D("225")  # quien lo toma, de 75 a 100


def test_un_cambio_se_revisa_otra_vez_al_autorizarse(obra, control, direccion, muros):
    pb = muros["Muro PB"]
    primero = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    segundo = autorizado(
        con_alcance(contrato(obra, control, HERRERIA), muros["Muro N1"], D("10"), 2),
        control,
        direccion,
    )
    cambio = contratos.proponer_cambio(
        control,
        segundo,
        "Herrería toma el PB del 2",
        contratos.Entra(pb.clave, en_lotes(pb, 2), D("900")),
    )
    contratos.proponer_cambio(
        control, primero, "Block toma el PB del 2", contratos.Entra(pb.clave, en_lotes(pb, 2))
    )
    contratos.autorizar_cambio(direccion, primero.cambios.get())

    with pytest.raises(contratos.ContratoRechazado, match=f"C-1 de {BLOCK}"):
        contratos.autorizar_cambio(direccion, cambio)
    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.POR_AUTORIZAR


def test_el_editor_del_renglon_propone_lo_que_entra_sale_y_el_precio(obra, control, muros):
    pb = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 2)

    modificaciones = contratos.modificaciones_del_renglon(
        elegido, pb.clave, precio=D("1200"), cargos=en_lotes(pb, 2, 3)
    )
    contratos.editar(elegido.creado_por, elegido, *modificaciones)

    (renglon,) = contratos.alcance(elegido)
    assert renglon.precio == D("1200")
    assert [f.lote.nombre for f in renglon.partidas] == [
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    contratos.editar(
        elegido.creado_por,
        elegido,
        *contratos.modificaciones_del_renglon(elegido, pb.clave, precio=D("1200"), cargos=[]),
    )
    assert contratos.alcance(elegido) == []  # en borrador, el renglón sin lotes se va


def test_en_borrador_cambiar_el_precio_y_todos_los_lotes_a_la_vez_guarda_el_precio_nuevo(
    obra, control, muros
):
    pb = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1)

    contratos.editar(
        elegido.creado_por,
        elegido,
        *contratos.modificaciones_del_renglon(
            elegido, pb.clave, precio=D("1200"), cargos=en_lotes(pb, 2)
        ),
    )

    (renglon,) = contratos.alcance(elegido)
    assert renglon.precio == D("1200")
    assert [f.lote.nombre for f in renglon.partidas] == ["Entrega de Edificio 2"]


def test_las_opciones_dicen_que_lotes_estan_en_el_contrato_y_cuales_en_otro(
    obra, control, direccion, muros
):
    pb = muros["Muro PB"]
    autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    elegido = con_alcance(contrato(obra, control, HERRERIA), pb, D("900"), 2)

    opciones = contratos.opciones(elegido, pb.clave)

    assert [(o.lote, o.en_el_contrato, str(o.ocupada_por or "")) for o in opciones] == [
        ("Entrega de Edificio 1", False, f"C-1 de {BLOCK}"),
        ("Entrega de Edificio 2", True, ""),
        ("Entrega de Edificio 3", False, ""),
    ]


def test_cuando_sucede_otro_lote_a_la_rama_modelo_el_alcance_sigue_y_su_partida_no_se_quita(
    obra, control
):
    presupuesto = prototipo_con_menos_replicas_en_el_2(obra, control)
    muros = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    destajo = con_alcance(contrato(obra, control), muros["Muro N1"], D("9500"), 2)

    publicar_sintetico(obra, edificio_1_rehecho())

    (en_el_alcance,) = contratos.alcance(destajo)
    assert en_el_alcance.renglon.posicion_id == muros["Muro N1"].clave
    # El alcance es del Edificio 2 y guarda la clave: la del 3 no tiene nada cargado.
    del_3 = next(p for p in vigente.partidas(presupuesto) if p.renglon.opus_id == 3020)
    with pytest.raises(
        partidas.QuitarRechazado, match="su posición está ligada al alcance de un contratista"
    ):
        partidas.quitar(control, del_3)
    # Control: la de una posición que no está en un alcance sí se quita.
    del_3_n2 = next(p for p in vigente.partidas(presupuesto) if p.renglon.opus_id == 3030)
    assert partidas.quitar(control, del_3_n2)


def test_lo_retirado_del_presupuesto_no_entra_al_alcance():
    g, control = _arboleda()
    muros_del_3 = g.muros(3)
    muros = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Muros")
    # Dos contratos ya lo traían antes de la versión nueva: uno en borrador y otro por autorizar.
    en_borrador = contrato(g.obra, control)
    contratos.editar(
        en_borrador.creado_por, en_borrador, contratos.Entra(muros.clave, [muros_del_3], D("500"))
    )
    por_autorizar = contrato(g.obra, control, HERRERIA)
    contratos.editar(
        por_autorizar.creado_por,
        por_autorizar,
        contratos.Entra(muros.clave, [muros_del_3], D("450")),
    )
    contratos.enviar(control, por_autorizar)

    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    retirada = "ya no está en el presupuesto vigente: no entra al alcance"
    with pytest.raises(contratos.ContratoRechazado, match=retirada):
        contratos.enviar(control, en_borrador)
    with pytest.raises(contratos.ContratoRechazado, match=retirada):
        contratos.autorizar(g.direccion, por_autorizar)
    muros = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Muros")
    with pytest.raises(contratos.ContratoRechazado, match="no es de «Muros»"):
        contratos.editar(
            control,
            contrato(g.obra, control),
            contratos.Entra(muros.clave, [muros_del_3], D("500")),
        )


def test_sin_lotes_la_partida_es_su_propia_posicion_y_tambien_es_de_un_solo_contrato():
    g, control = _arboleda(nivel_de_lotificacion=None)  # los edificios son partidas, sin lotes
    direccion = g.direccion
    edificio = vigente.posiciones(g.presupuesto)[0]
    (partida,) = edificio.partidas
    primero = contrato(g.obra, control)
    contratos.editar(
        primero.creado_por, primero, contratos.Entra(edificio.clave, [partida], D("500"))
    )
    autorizado(primero, control, direccion)
    segundo = contrato(g.obra, control, HERRERIA)

    assert [(f.lote_id, f.paso_base) for f in contratos.alcance(primero)[0].partidas] == [(None, 0)]
    with pytest.raises(contratos.ContratoRechazado, match=f"C-1 de {BLOCK}"):
        contratos.editar(
            segundo.creado_por, segundo, contratos.Entra(edificio.clave, [partida], D("500"))
        )


def test_la_fuente_de_alcance_responde_solo_lo_vigente_de_cada_contratista(
    obra, control, direccion, muros
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    de_a = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1, 2), control, direccion)
    autorizado(con_alcance(contrato(obra, control, HERRERIA), pb, D("900"), 3), control, direccion)
    con_alcance(contrato(obra, control), n1, D("1000"), 1)  # borrador de A: no cuenta

    suyas = {(p.pk, p.lote_id) for p in en_lotes(pb, 1, 2)}
    de_herreria = {(p.pk, p.lote_id) for p in en_lotes(pb, 3)}
    para_avance = de_avance.contratistas(pb.partidas + n1.partidas)
    assert {par: c.nombre for par, c in para_avance.items()} == {
        **dict.fromkeys(suyas, BLOCK),
        **dict.fromkeys(de_herreria, HERRERIA),
    }

    duenos = alcance.de_quien(pb.partidas + n1.partidas)
    assert {par: c.contratista.nombre for par, c in duenos.items()} == {
        **dict.fromkeys(suyas, BLOCK),
        **dict.fromkeys({(p.pk, p.lote_id) for p in en_lotes(pb, 3)}, HERRERIA),
    }
    assert alcance.de_quien(en_lotes(pb, 1)) == {
        (en_lotes(pb, 1)[0].pk, en_lotes(pb, 1)[0].lote_id): de_a
    }


COLADOS = "Concretos y Colados Laguna"


def test_el_fierro_el_molde_y_el_colado_de_un_muro_son_de_tres_contratistas_en_el_mismo_lote(
    obra, control, direccion
):
    # Un muro partido en sus tres conceptos (ADR 0018): cada oficio es su propia partida × lote.
    molde, fierro, colado = muro_partido(obra, control).los_tres

    del_molde, del_fierro, del_colado = (
        autorizado(
            con_alcance(contrato(obra, control, de), posicion, precio, 1), control, direccion
        )
        for de, posicion, precio in (
            (BLOCK, molde, D("970")),
            (HERRERIA, fierro, D("1330")),
            (COLADOS, colado, D("2150")),
        )
    )

    assert [
        (str(c), [(r.nombre, r.precio) for r in contratos.alcance(c)], contratos.monto(c))
        for c in (del_molde, del_fierro, del_colado)
    ] == [
        (f"C-1 de {BLOCK}", [("MURO N1 › Cimbra de muro", D("970"))], D("970")),
        (f"C-2 de {HERRERIA}", [("MURO N1 › Malla electrosoldada en muro", D("1330"))], D("1330")),
        (f"C-3 de {COLADOS}", [("MURO N1 › Concreto en muro", D("2150"))], D("2150")),
    ]
    del_edificio_1 = en_lotes(molde, 1) + en_lotes(fierro, 1) + en_lotes(colado, 1)
    duenos = alcance.de_quien(molde.partidas + fierro.partidas + colado.partidas)
    assert {
        (p.nombre, p.lote.nombre): c.contratista.nombre
        for p in del_edificio_1
        if (c := duenos.get((p.pk, p.lote_id)))
    } == {
        ("MURO N1 › Cimbra de muro", "Entrega de Edificio 1"): BLOCK,
        ("MURO N1 › Malla electrosoldada en muro", "Entrega de Edificio 1"): HERRERIA,
        ("MURO N1 › Concreto en muro", "Entrega de Edificio 1"): COLADOS,
    }
    assert len(duenos) == 3  # el Edificio 2 no es de nadie

    # Un cuarto contrato no entra en ninguno de los tres en el Edificio 1, que ya tienen dueño…
    cuarto = contrato(obra, control, COLADOS)
    for donde, dueno in ((molde, del_molde), (fierro, del_fierro), (colado, del_colado)):
        with pytest.raises(contratos.ContratoRechazado, match=str(dueno)):
            con_alcance(cuarto, donde, D("1200"), 1)
    # …pero sí en el fierro del Edificio 2.
    con_alcance(cuarto, fierro, D("1200"), 2)
    assert [(r.nombre, [f.lote.nombre for f in r.partidas]) for r in contratos.alcance(cuarto)] == [
        ("MURO N1 › Malla electrosoldada en muro", ["Entrega de Edificio 2"])
    ]


# El rechazo le avisa a quien lo mandó (spec #805, F2).


def _liga(elegido) -> str:
    return reverse("subcontratos:contrato", args=[elegido.pk])


def test_rechazar_un_contrato_le_avisa_a_quien_lo_capturo_y_a_quien_lo_envio(
    obra, residente, control, direccion, otro_residente, gerente, contabilidad_de_serie, muros
):
    c1 = capturado(obra, residente, muros["Muro PB"], envia=control)

    contratos.rechazar(direccion, c1, FALTAN_PRECIOS)

    aviso = (f"{direccion} rechazó el C-1: {FALTAN_PRECIOS}", _liga(c1))
    assert avisos_de(residente) == [aviso]
    assert avisos_de(control) == [aviso]
    for nadie in (direccion, otro_residente, gerente, contabilidad_de_serie):
        assert avisos_de(nadie) == []
    assert "$" not in aviso[0]


def test_a_quien_lo_capturo_y_lo_envio_le_llega_un_solo_aviso(obra, control, direccion, muros):
    c1 = capturado(obra, control, muros["Muro PB"], envia=control)

    contratos.rechazar(direccion, c1, FALTAN_PRECIOS)

    assert avisos_de(control) == [(f"{direccion} rechazó el C-1: {FALTAN_PRECIOS}", _liga(c1))]


def test_el_segundo_rechazo_le_avisa_a_quien_lo_envio_esa_vez(
    obra, residente, control, direccion, gerente, muros
):
    c1 = capturado(obra, residente, muros["Muro PB"], envia=control)
    contratos.rechazar(direccion, c1, FALTAN_PRECIOS)
    contratos.enviar(gerente, c1)

    contratos.rechazar(direccion, c1, "Sigue sin el Muro N1")

    primero = (f"{direccion} rechazó el C-1: {FALTAN_PRECIOS}", _liga(c1))
    segundo = (f"{direccion} rechazó el C-1: Sigue sin el Muro N1", _liga(c1))
    assert avisos_de(residente) == [segundo, primero]
    assert avisos_de(gerente) == [segundo]
    assert avisos_de(control) == [primero]


def test_sin_motivo_no_se_rechaza_ni_se_avisa(obra, residente, control, direccion, muros):
    c1 = capturado(obra, residente, muros["Muro PB"], envia=control)

    with pytest.raises(contratos.ContratoRechazado, match=r"^Escribe el motivo\.$"):
        contratos.rechazar(direccion, c1, "  ")

    c1.refresh_from_db()
    assert c1.estado == EstadoDeContrato.POR_AUTORIZAR
    assert not AvisoRecibido.objects.exists()


def test_direccion_no_se_avisa_a_si_misma_lo_que_envio_y_rechazo(obra, residente, direccion, muros):
    c1 = capturado(obra, residente, muros["Muro PB"], envia=direccion)

    contratos.rechazar(direccion, c1, FALTAN_PRECIOS)

    assert avisos_de(residente) == [(f"{direccion} rechazó el C-1: {FALTAN_PRECIOS}", _liga(c1))]
    assert avisos_de(direccion) == []


def _sube_el_precio(quien, elegido, muros, precio="1200"):
    return contratos.proponer_cambio(
        quien, elegido, "Sube el precio", contratos.Precio(muros["Muro PB"].clave, D(precio))
    )


def test_rechazar_un_cambio_le_avisa_a_quien_lo_propuso(
    obra, residente, control, direccion, gerente, muros
):
    c1 = autorizado(capturado(obra, residente, muros["Muro PB"]), control, direccion)
    uno = _sube_el_precio(control, c1, muros)

    contratos.rechazar_cambio(direccion, uno, NO_SE_JUSTIFICA)

    al_uno = (
        f"{direccion} rechazó el cambio 1 al C-1: {NO_SE_JUSTIFICA}",
        f"{_liga(c1)}#cambio-{uno.pk}",
    )
    assert avisos_de(control) == [al_uno]
    assert avisos_de(residente) == []  # lo capturó, pero el cambio no es suyo

    dos = _sube_el_precio(gerente, c1, muros, "1300")
    contratos.rechazar_cambio(direccion, dos, NO_SE_JUSTIFICA)

    assert avisos_de(gerente) == [
        (
            f"{direccion} rechazó el cambio 2 al C-1: {NO_SE_JUSTIFICA}",
            f"{_liga(c1)}#cambio-{dos.pk}",
        )
    ]
    assert avisos_de(control) == [al_uno]
    assert "$" not in al_uno[0]


def test_direccion_no_se_avisa_el_cambio_que_propuso_y_rechazo(
    obra, residente, control, direccion, muros
):
    c1 = autorizado(capturado(obra, residente, muros["Muro PB"]), control, direccion)
    suyo = _sube_el_precio(direccion, c1, muros)

    contratos.rechazar_cambio(direccion, suyo, NO_SE_JUSTIFICA)

    suyo.refresh_from_db()
    assert suyo.estado == EstadoDeCambio.RECHAZADO
    assert not AvisoRecibido.objects.exists()
    # Control: el que propone control de obra sí le avisa al rechazarlo.
    de_control = _sube_el_precio(control, c1, muros, "1300")
    contratos.rechazar_cambio(direccion, de_control, NO_SE_JUSTIFICA)
    assert [texto for texto, _ in avisos_de(control)] == [
        f"{direccion} rechazó el cambio 2 al C-1: {NO_SE_JUSTIFICA}"
    ]


# La liga del aviso le llega solo a quien abre su pantalla.


def test_quien_ya_no_abre_los_contratos_recibe_el_aviso_del_rechazo_sin_liga(
    obra, residente, control, direccion, muros
):
    c1 = capturado(obra, residente, muros["Muro PB"], envia=control)
    solo_con(obra, direccion, residente, "pagos.ver")

    contratos.rechazar(direccion, c1, FALTAN_PRECIOS)

    texto = f"{direccion} rechazó el C-1: {FALTAN_PRECIOS}"
    assert avisos_de(residente) == [(texto, "")]
    assert avisos_de(control) == [(texto, _liga(c1))]


def test_quien_ya_no_abre_los_contratos_recibe_el_aviso_del_cambio_sin_liga(
    obra, residente, control, direccion, gerente, muros
):
    c1 = autorizado(capturado(obra, residente, muros["Muro PB"]), control, direccion)
    uno = _sube_el_precio(control, c1, muros)
    dos = _sube_el_precio(gerente, c1, muros, "1300")
    solo_con(obra, direccion, control, "pagos.ver")

    contratos.rechazar_cambio(direccion, uno, NO_SE_JUSTIFICA)
    contratos.rechazar_cambio(direccion, dos, NO_SE_JUSTIFICA)

    assert avisos_de(control) == [
        (f"{direccion} rechazó el cambio 1 al C-1: {NO_SE_JUSTIFICA}", "")
    ]
    assert avisos_de(gerente) == [
        (
            f"{direccion} rechazó el cambio 2 al C-1: {NO_SE_JUSTIFICA}",
            f"{_liga(c1)}#cambio-{dos.pk}",
        )
    ]


# Ni quien lo capturó ni quien lo envió lo autoriza, salvo dirección.

NO_PUEDES_EL_C1 = (
    "^No puedes autorizar el contrato C-1: nadie autoriza lo que creó, llenó o envió, salvo "
    "dirección\\.$"
)


def test_quien_envio_el_contrato_que_capturo_otro_no_lo_autoriza_ni_lo_rechaza(
    obra, residente, direccion, gerente, muros
):
    c1 = capturado(obra, residente, muros["Muro PB"])
    contratos.editar(c1.creado_por, c1, contratos.Precio(muros["Muro PB"].clave, D("1200")))
    contratos.enviar(gerente, c1)
    c1.refresh_from_db()

    assert not contratos.le_toca_autorizar(gerente, c1)
    assert not contratos.autorizable(gerente, c1)
    with pytest.raises(contratos.ContratoRechazado, match=NO_PUEDES_EL_C1):
        contratos.autorizar(gerente, c1)
    with pytest.raises(contratos.ContratoRechazado, match=NO_PUEDES_EL_C1):
        contratos.rechazar(gerente, c1, FALTAN_PRECIOS)
    c1.refresh_from_db()
    assert c1.estado == EstadoDeContrato.POR_AUTORIZAR
    assert contratos.le_toca_autorizar(direccion, c1)
    contratos.autorizar(direccion, c1)


def test_le_toca_autorizar_el_contrato_a_quien_ni_lo_capturo_ni_lo_envio(
    obra, residente, control, gerente, muros
):
    c1 = capturado(obra, residente, muros["Muro PB"], envia=control)

    assert contratos.le_toca_autorizar(gerente, c1)
    assert not contratos.le_toca_autorizar(control, c1)  # lo envió
    assert not contratos.le_toca_autorizar(residente, c1)  # lo capturó (y no autoriza)


def test_un_borrador_que_nunca_se_envio_solo_pregunta_por_quien_lo_capturo(
    obra, control, gerente, muros
):
    de_control = capturado(obra, control, muros["Muro PB"])
    del_gerente = capturado(obra, gerente, muros["Muro PB"], 2)

    assert de_control.enviado_por is None
    assert contratos.le_toca_autorizar(gerente, de_control)
    assert not contratos.le_toca_autorizar(gerente, del_gerente)
    assert not contratos.autorizable(gerente, de_control)  # no está por autorizar
    with pytest.raises(
        contratos.ContratoRechazado, match=r"^El contrato C-1 no está por autorizar\.$"
    ):
        contratos.autorizar(gerente, de_control)


def test_el_borrador_de_quien_lo_capturo_no_esta_por_autorizar_antes_que_no_puedes(
    obra, control, gerente, muros
):
    """El dominio mira el estado antes que a la persona: a quien no le toca autorizarlo, su
    borrador le dice que no está por autorizar; ya enviado, que no puede."""
    suyo = capturado(obra, gerente, muros["Muro PB"])

    assert not contratos.le_toca_autorizar(gerente, suyo)
    no_esta_por_autorizar = r"^El contrato C-1 no está por autorizar\.$"
    with pytest.raises(contratos.ContratoRechazado, match=no_esta_por_autorizar):
        contratos.autorizar(gerente, suyo)
    with pytest.raises(contratos.ContratoRechazado, match=no_esta_por_autorizar):
        contratos.rechazar(gerente, suyo, FALTAN_PRECIOS)

    contratos.enviar(control, suyo)
    with pytest.raises(contratos.ContratoRechazado, match=NO_PUEDES_EL_C1):
        contratos.autorizar(gerente, suyo)
    with pytest.raises(contratos.ContratoRechazado, match=NO_PUEDES_EL_C1):
        contratos.rechazar(gerente, suyo, FALTAN_PRECIOS)


def test_el_cambio_ya_resuelto_de_quien_lo_propuso_no_esta_por_autorizar_antes_que_no_puedes(
    obra, residente, control, direccion, gerente, muros
):
    c1 = autorizado(capturado(obra, residente, muros["Muro PB"]), control, direccion)
    suyo = _sube_el_precio(gerente, c1, muros)

    no_puedes = r"^No puedes autorizar el cambio 1: nadie autoriza lo que creó, salvo dirección\.$"
    with pytest.raises(contratos.ContratoRechazado, match=no_puedes):
        contratos.autorizar_cambio(gerente, suyo)
    with pytest.raises(contratos.ContratoRechazado, match=no_puedes):
        contratos.rechazar_cambio(gerente, suyo, NO_SE_JUSTIFICA)

    contratos.autorizar_cambio(direccion, suyo)
    no_esta_por_autorizar = r"^El cambio 1 no está por autorizar\.$"
    with pytest.raises(contratos.ContratoRechazado, match=no_esta_por_autorizar):
        contratos.autorizar_cambio(gerente, suyo)
    with pytest.raises(contratos.ContratoRechazado, match=no_esta_por_autorizar):
        contratos.rechazar_cambio(gerente, suyo, NO_SE_JUSTIFICA)


def test_direccion_autoriza_el_contrato_que_capturo_y_envio(obra, direccion, muros):
    suyo = capturado(obra, direccion, muros["Muro N1"], envia=direccion)

    assert contratos.autorizable(direccion, suyo)
    contratos.autorizar(direccion, suyo)

    suyo.refresh_from_db()
    assert suyo.estado == EstadoDeContrato.AUTORIZADO
