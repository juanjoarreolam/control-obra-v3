"""Un concepto con unidades en una estimación emitida no cambia su unidad de conteo ni pierde
posiciones (#414, ADR 0022); el borrador que nace de cancelar propone las unidades de hoy. Todo con
datos inventados."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import borradores, catalogo, contratos, emision
from cobro.tests.utiles import capturar, emitir, en_la_estimacion, ligado
from presupuesto import partidas, viviendas
from tests.elementos import elemento, mensajes

pytestmark = pytest.mark.django_db

SALIDA = "cancela desde la última estimación hacia atrás"


def _texto_de_sus_unidades(estimacion, concepto):
    return [u.texto for u in en_la_estimacion(estimacion, concepto).unidades]


def _convenio(elegido, quien):
    return contratos.agregar_convenio(
        quien,
        elegido,
        numero="CM-07",
        fecha=datetime.date(2027, 3, 1),
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2027, 12, 31),
        monto=None,
        tipos=["catalogo"],
        descripcion="Ajuste del catálogo",
    )


@pytest.fixture
def muro(obra, control, del_valle, lotes, muros, archivos_en_memoria):
    """«4.2.1 Muros» cuenta por nivel, ligado a PB y N1, con la PB del Edificio 1 terminada."""
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    return concepto


@pytest.mark.parametrize("otra", ["vivienda", "edificio", ""])
def test_no_cambia_la_unidad_de_conteo_con_una_unidad_emitida_y_el_mensaje_dice_la_salida(
    control, del_valle, muro, otra
):
    emitir(borradores.crear(control, del_valle))

    with pytest.raises(catalogo.CatalogoRechazado) as rechazo:
        catalogo.cambiar(control, muro, unidad_de_conteo=otra)

    assert "«4.2.1 Muros»" in str(rechazo.value)
    assert SALIDA in str(rechazo.value)
    muro.refresh_from_db()
    assert muro.unidad_de_conteo == "nivel"


def test_con_unidades_emitidas_cambia_sus_otros_datos(control, del_valle, muro):
    emitir(borradores.crear(control, del_valle))
    cm = _convenio(del_valle, control)

    # La pantalla manda todos los datos: la misma unidad de conteo no es un cambio.
    catalogo.cambiar(control, muro, convenio=cm, cantidad=D("64"), unidad_de_conteo="nivel")

    muro.refresh_from_db()
    assert (muro.cantidad, muro.unidad_de_conteo) == (D("64"), "nivel")


def test_con_unidades_solo_en_el_borrador_cambia_su_unidad_y_propone_las_de_hoy(
    obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    borrador = borradores.crear(control, del_valle)
    assert _texto_de_sus_unidades(borrador, muro) == ["PB"]

    catalogo.cambiar(control, muro, unidad_de_conteo="edificio")
    assert _texto_de_sus_unidades(borrador, muro) == []

    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N1"]])
    assert _texto_de_sus_unidades(borrador, muro) == ["Lote completo"]


# Las posiciones.


def _ligadas(concepto):
    return [p.nombre for p in catalogo.ligadas(concepto)]


def _desligandola(concepto, posicion):
    catalogo.desligar(concepto, posicion.clave)


def _sin_marcarla(concepto, posicion):
    suyas = [p.pk for p in catalogo.ligadas(concepto)]
    catalogo.elegir_posiciones(concepto, [pk for pk in suyas if pk != posicion.clave])


@pytest.mark.parametrize("quita", [_desligandola, _sin_marcarla])
def test_no_se_le_quita_una_posicion_aunque_lo_emitido_sea_de_otra(
    control, del_valle, muros, muro, quita
):
    """Lo emitido es la PB y se le quita el N1: la regla es por concepto, no por posición."""
    emitir(borradores.crear(control, del_valle))

    with pytest.raises(catalogo.CatalogoRechazado) as rechazo:
        quita(muro, muros["Muro N1"])

    assert "«4.2.1 Muros»" in str(rechazo.value)
    assert SALIDA in str(rechazo.value)
    assert _ligadas(muro) == ["Muro PB", "Muro N1"]


def test_elegir_posiciones_con_una_de_mas_y_una_de_menos_no_guarda_ninguna(
    control, del_valle, muros, muro
):
    emitir(borradores.crear(control, del_valle))

    with pytest.raises(catalogo.CatalogoRechazado, match=SALIDA):
        catalogo.elegir_posiciones(muro, [muros["Muro PB"].clave, muros["Muro N2"].clave])

    assert _ligadas(muro) == ["Muro PB", "Muro N1"]


def test_con_unidades_emitidas_se_le_agregan_posiciones(control, del_valle, muros, muro):
    emitir(borradores.crear(control, del_valle))
    suyas = [muros["Muro PB"].clave, muros["Muro N1"].clave]

    catalogo.ligar(muro, [muros["Muro N2"].clave])
    catalogo.elegir_posiciones(muro, [*suyas, muros["Muro N2"].clave, muros["Muro N3"].clave])

    assert _ligadas(muro) == ["Muro PB", "Muro N1", "Muro N2", "Muro N3"]


def test_con_unidades_solo_en_el_borrador_se_le_quitan_posiciones(control, del_valle, muros, muro):
    borradores.crear(control, del_valle)

    catalogo.desligar(muro, muros["Muro N1"].clave)

    assert _ligadas(muro) == ["Muro PB"]
    catalogo.elegir_posiciones(muro, [])
    assert _ligadas(muro) == []


# La pantalla.


def _datos_del_formulario(**cambios):
    return {
        "clave": "4.2.1",
        "grupo": "4.2 Obra civil",
        "descripcion": "Muros",
        "unidad": "NIVEL",
        "cantidad": "100",
        "precio_alzado": "1000",
        "unidad_de_conteo": "nivel",
        **cambios,
    }


def test_desligar_en_la_pantalla_lo_rechaza_en_la_pagina_del_concepto_y_otro_concepto_se_desliga(
    client, control, del_valle, muros, muro
):
    libre = ligado(del_valle, control, "nivel", [muros["Muro N3"]], clave="4.2.2")
    emitir(borradores.crear(control, del_valle))
    client.force_login(control)

    rechazo = client.post(
        reverse("cobro:desligar", args=[muro.pk]),
        {"posicion": muros["Muro PB"].clave},
        follow=True,
    )
    aceptado = client.post(
        reverse("cobro:desligar", args=[libre.pk]),
        {"posicion": muros["Muro N3"].clave},
        follow=True,
    )

    assert rechazo.redirect_chain[-1][0] == reverse("cobro:concepto", args=[muro.pk])
    (mensaje,) = mensajes(rechazo.text)
    assert "«4.2.1 Muros»" in mensaje
    assert SALIDA in mensaje
    assert _ligadas(muro) == ["Muro PB", "Muro N1"]
    # El mismo contrato, un concepto sin unidades emitidas: se desliga igual que hoy.
    assert mensajes(aceptado.text) == ["Posición desligada."]
    assert _ligadas(libre) == []


def test_guardar_posiciones_en_la_pantalla_lo_rechaza_con_el_mensaje(
    client, control, del_valle, muros, muro
):
    emitir(borradores.crear(control, del_valle))
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:posiciones", args=[muro.pk]),
        {"posicion": [muros["Muro PB"].clave]},
        follow=True,
    )

    assert respuesta.redirect_chain[-1][0] == reverse("cobro:concepto", args=[muro.pk])
    (mensaje,) = mensajes(respuesta.text)
    assert SALIDA in mensaje
    assert _ligadas(muro) == ["Muro PB", "Muro N1"]


def test_el_formulario_del_concepto_rechaza_la_unidad_y_guarda_la_misma_con_otros_datos(
    client, control, del_valle, muro
):
    emitir(borradores.crear(control, del_valle))
    client.force_login(control)
    cm = _convenio(del_valle, control)
    url = reverse("cobro:concepto", args=[muro.pk])

    rechazo = client.post(url, _datos_del_formulario(unidad_de_conteo="vivienda"))
    aceptado = client.post(url, _datos_del_formulario(cantidad="64", convenio=cm.pk))

    assert rechazo.status_code == 200
    formulario = elemento(rechazo.text, "[data-cambiar-datos]")
    assert "«4.2.1 Muros»" in formulario
    assert SALIDA in formulario
    assert aceptado.status_code == 302
    muro.refresh_from_db()
    assert (muro.cantidad, muro.unidad_de_conteo) == (D("64"), "nivel")


# Pasar sus posiciones a otro concepto.


def test_sus_posiciones_no_pasan_a_otro_y_el_siguiente_borrador_no_propone_ni_avisa_de_mas(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    """Pasarlas volvía a proponer lo cobrado en el otro concepto, que no tiene nada estimado, y
    avisaba una «bajada» falsa por cada unidad cobrada en este: 2 y 2 con 2 edificios emitidos."""
    pb = muros["Muro PB"]
    muro = ligado(del_valle, control, "edificio", [pb])
    otro = ligado(del_valle, control, "edificio", [], clave="4.2.2", descripcion="Losas")
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [pb])
    emitir(borradores.crear(control, del_valle))

    with pytest.raises(catalogo.CatalogoRechazado, match=SALIDA):
        catalogo.elegir_posiciones(muro, [])
    with pytest.raises(catalogo.CatalogoRechazado, match="ya está ligada"):
        catalogo.ligar(otro, [pb.clave])
    # Control: el tercer edificio es de este concepto y sí se propone, a él y no al otro.
    capturar(archivos_en_memoria, obra, control, lotes[2], [pb])
    siguiente = borradores.crear(control, del_valle)

    del_muro, del_otro = en_la_estimacion(siguiente, muro), en_la_estimacion(siguiente, otro)
    assert [u.lote for u in del_muro.unidades] == [lotes[2]]
    assert del_muro.bajaron == []
    assert del_muro.acumulado_anterior == 2
    assert del_otro.unidades == []
    assert del_otro.bajaron == []


# Solo cuentan las emitidas: una cancelada ya no bloquea, y el borrador propone las de hoy.


def test_el_rechazo_sigue_mientras_quede_una_emitida_y_se_va_al_cancelar_la_primera(
    obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    primera = emitir(borradores.crear(control, del_valle))
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N1"]])
    segunda = emitir(borradores.crear(control, del_valle))

    emision.cancelar(control, segunda, "Revisar el N1")
    with pytest.raises(catalogo.CatalogoRechazado) as rechazo:
        catalogo.cambiar(control, muro, unidad_de_conteo="edificio")
    assert "hasta la Estimación 1" in str(rechazo.value)

    emision.cancelar(control, primera, "Revisar la PB", borrar_borrador=True)
    catalogo.cambiar(control, muro, unidad_de_conteo="edificio")

    muro.refresh_from_db()
    assert muro.unidad_de_conteo == "edificio"


def _cancelada_y_su_borrador(control, del_valle):
    emitida = emitir(borradores.crear(control, del_valle))
    return emision.cancelar(control, emitida, "Revisar")


def test_de_nivel_a_edificio_no_trae_los_niveles_de_la_cancelada(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    """PB y N1 en la cancelada: dos niveles guardados no son dos edificios, y ninguno terminó."""
    muro = ligado(del_valle, control, "nivel", muros.values())
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"], muros["Muro N1"]])
    nuevo = _cancelada_y_su_borrador(control, del_valle)
    assert _texto_de_sus_unidades(nuevo, muro) == ["PB", "N1"]

    catalogo.cambiar(control, muro, unidad_de_conteo="edificio")

    del_muro = en_la_estimacion(nuevo, muro)
    assert del_muro.unidades == []
    assert del_muro.precargadas_sin_terminar == []
    assert del_muro.importe == D("0.00")
    # Con el edificio ya completo propone el de hoy, sin aviso.
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N2"], muros["Muro N3"]])
    del_muro = en_la_estimacion(nuevo, muro)
    assert [u.texto for u in del_muro.unidades] == ["Lote completo"]
    assert del_muro.precargadas_sin_terminar == []
    assert del_muro.importe == D("1000.00")


def test_de_nivel_a_vivienda_no_trae_el_nivel_que_bajo_y_propone_las_viviendas_de_hoy(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    viviendas.guardar_prototipo(
        control, presupuesto, {"PB": ["Norte", "Sur"], "N1": ["Norte", "Sur"]}
    )
    muro = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"], muros["Muro N1"]])
    nuevo = _cancelada_y_su_borrador(control, del_valle)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N1"]], 75)

    catalogo.cambiar(control, muro, unidad_de_conteo="vivienda")

    del_muro = en_la_estimacion(nuevo, muro)
    assert [u.texto for u in del_muro.unidades] == ["PB Norte", "PB Sur"]
    assert del_muro.precargadas_sin_terminar == []
    assert del_muro.importe == D("2000.00")


def test_de_vivienda_a_nivel_no_cobra_de_mas_la_vivienda_que_ya_no_cuenta(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte", "Sur"]})
    muro = ligado(del_valle, control, "vivienda", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    nuevo = _cancelada_y_su_borrador(control, del_valle)
    assert _texto_de_sus_unidades(nuevo, muro) == ["PB Norte", "PB Sur"]

    catalogo.cambiar(control, muro, unidad_de_conteo="nivel")

    del_muro = en_la_estimacion(nuevo, muro)
    assert [u.texto for u in del_muro.unidades] == ["PB"]
    assert del_muro.precargadas_sin_terminar == []
    assert del_muro.importe == D("1000.00")


@pytest.mark.parametrize("otra", ["nivel", "vivienda"])
def test_de_edificio_a_otra_unidad_no_trae_el_lote_completo(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria, otra
):
    viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte", "Sur"]})
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    nuevo = _cancelada_y_su_borrador(control, del_valle)
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]], 75)
    assert _texto_de_sus_unidades(nuevo, muro) == ["Lote completo"]

    catalogo.cambiar(control, muro, unidad_de_conteo=otra)

    del_muro = en_la_estimacion(nuevo, muro)
    assert del_muro.unidades == []
    assert del_muro.precargadas_sin_terminar == []


def test_religado_a_otra_posicion_no_trae_las_de_la_anterior_y_el_que_sigue_ligado_si(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    """El Muro se religa de PB a N1, sin capturas de N1. Las Losas siguen en su N2 y una ya bajó:
    las dos entran, con su aviso."""
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    losas = ligado(
        del_valle, control, "edificio", [muros["Muro N2"]], clave="4.2.2", descripcion="Losas"
    )
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"], muros["Muro N2"]])
    nuevo = _cancelada_y_su_borrador(control, del_valle)
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro N2"]], 75)

    catalogo.elegir_posiciones(muro, [muros["Muro N1"].clave])

    del_muro, de_losas = en_la_estimacion(nuevo, muro), en_la_estimacion(nuevo, losas)
    assert del_muro.unidades == []
    assert del_muro.precargadas_sin_terminar == []
    assert [u.lote for u in de_losas.unidades] == lotes[:2]
    assert [u.lote for u in de_losas.precargadas_sin_terminar] == [lotes[1]]
    # Con su N1 terminado propone el de hoy.
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N1"]])
    (de_hoy,) = en_la_estimacion(nuevo, muro).unidades
    assert de_hoy.lote == lotes[0]
    assert [p.etiqueta for p in de_hoy.partidas] == ["N1"]


def test_al_que_solo_se_le_agrego_una_posicion_conserva_las_de_la_suya(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    nuevo = _cancelada_y_su_borrador(control, del_valle)

    catalogo.ligar(muro, [muros["Muro N1"].clave])

    del_muro = en_la_estimacion(nuevo, muro)
    assert [u.lote for u in del_muro.unidades] == lotes[:2]
    assert [u.lote for u in del_muro.precargadas_sin_terminar] == lotes[:2]


def test_al_quitar_una_de_dos_posiciones_conserva_la_unidad_con_otra_en_comun_y_suelta_la_que_no(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    """Por nivel, cada nivel tiene su muro: se va el N1 y se queda la PB. Por edificio, la unidad
    tiene los dos: sigue, porque le queda una de sus posiciones."""
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    por_nivel = ligado(del_valle, control, "nivel", [pb, n1])
    n2, n3 = muros["Muro N2"], muros["Muro N3"]
    por_edificio = ligado(
        del_valle, control, "edificio", [n2, n3], clave="4.2.2", descripcion="Losas"
    )
    capturar(archivos_en_memoria, obra, control, lotes[0], [pb, n1, n2, n3])
    nuevo = _cancelada_y_su_borrador(control, del_valle)
    capturar(archivos_en_memoria, obra, control, lotes[0], [pb, n1, n3], 75)

    catalogo.desligar(por_nivel, n1.clave)
    catalogo.desligar(por_edificio, n2.clave)

    assert _texto_de_sus_unidades(nuevo, por_nivel) == ["PB"]
    assert _texto_de_sus_unidades(nuevo, por_edificio) == ["Lote completo"]


def test_en_un_lote_horizontal_la_vivienda_que_bajo_vuelve_con_o_sin_orientacion(
    obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria
):
    """Sin niveles, el lote es la vivienda: sin orientación se guarda igual que un edificio."""
    partidas.etiquetar(
        control,
        presupuesto,
        {next(p for p in m.partidas if p.pk == m.clave): "" for m in muros.values()},
    )
    viviendas.orientar_el_lote(lotes[1], "Norte")
    muro = ligado(del_valle, control, "vivienda", [muros["Muro PB"]])
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    nuevo = _cancelada_y_su_borrador(control, del_valle)
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]], 75)

    del_muro = en_la_estimacion(nuevo, muro)

    assert [u.texto for u in del_muro.unidades] == ["Lote completo", "Norte"]
    assert [u.lote for u in del_muro.precargadas_sin_terminar] == lotes[:2]


# Una unidad excluida.


def test_una_unidad_excluida_no_bloquea_ni_en_el_borrador_ni_en_la_emitida(
    obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    """Excluida no se cobró. Las Losas, en la misma emitida, llevan su unidad: esas no cambian."""
    losas = ligado(
        del_valle, control, "nivel", [muros["Muro N2"]], clave="4.2.2", descripcion="Losas"
    )
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N2"]])
    borrador = borradores.crear(control, del_valle)
    borradores.elegir_unidades(borrador, muro, excluidas=[(lotes[0], "PB", "")])

    catalogo.cambiar(control, muro, unidad_de_conteo="vivienda")
    catalogo.cambiar(control, muro, unidad_de_conteo="nivel")
    emitir(borrador)
    catalogo.cambiar(control, muro, unidad_de_conteo="edificio")

    muro.refresh_from_db()
    assert muro.unidad_de_conteo == "edificio"
    with pytest.raises(catalogo.CatalogoRechazado, match=SALIDA):
        catalogo.cambiar(control, losas, unidad_de_conteo="edificio")
