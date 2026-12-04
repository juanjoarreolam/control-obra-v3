"""El contrato con el cliente: sus lotes, su monto vigente y sus anticipos (#201)."""

import datetime
from decimal import Decimal

import pytest

from cobro import contratos
from cobro.tests.utiles import contrato
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, vigente, viviendas
from presupuesto.tests.utiles import (
    edificio_4_en_lugar_del_3,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)

pytestmark = pytest.mark.django_db


def _lotes(obra):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    return vigente.lotes(presupuesto)


def test_un_lote_no_entra_en_un_segundo_contrato_de_la_misma_obra():
    obra = crear_obra()
    uno, dos, _ = _lotes(obra)
    primero = contrato(obra, "INF-0001")
    segundo = contrato(obra, "INF-0002")
    contratos.agregar_lotes(primero, [uno, dos])

    with pytest.raises(contratos.ContratoRechazado, match="ya está en el contrato INF-0001"):
        contratos.agregar_lotes(segundo, [dos])

    assert _de(primero) == [uno, dos]
    assert _de(segundo) == []


def test_un_lote_de_otra_obra_no_entra_en_el_contrato():
    arboleda, otra = crear_obra(), crear_obra("Valle del Sur")
    _lotes(arboleda)
    ajeno = _lotes(otra)[0]
    del_valle = contrato(arboleda)

    with pytest.raises(contratos.ContratoRechazado, match="no es de Bosques Arboleda"):
        contratos.agregar_lotes(del_valle, [ajeno])

    assert _de(del_valle) == []


def test_un_lote_que_se_quita_de_un_contrato_puede_entrar_en_otro():
    obra = crear_obra()
    uno = _lotes(obra)[0]
    primero, segundo = contrato(obra, "INF-0001"), contrato(obra, "INF-0002")
    contratos.agregar_lotes(primero, [uno])

    contratos.quitar_lote(primero, uno)
    contratos.agregar_lotes(segundo, [uno])

    assert _de(segundo) == [uno]


def test_los_lotes_por_agregar_son_los_vigentes_de_la_obra_que_no_estan_en_ningun_contrato():
    obra = crear_obra()
    uno, dos, tres = _lotes(obra)
    primero, segundo = contrato(obra, "INF-0001"), contrato(obra, "INF-0002")
    contratos.agregar_lotes(primero, [uno])

    assert [fila.lote for fila in contratos.lotes_por_agregar(segundo)] == [dos, tres]

    publicar_sintetico(obra, edificio_4_en_lugar_del_3())  # retira el lote del Edificio 3

    assert [fila.lote.nombre for fila in contratos.lotes_por_agregar(segundo)] == [
        "Entrega de Edificio 2",
        "Entrega de Edificio 4",
    ]


def test_el_monto_vigente_es_el_original_mas_sus_convenios():
    obra = crear_obra()
    del_valle = contrato(obra, monto_original=Decimal("10000000.00"))
    _convenio(del_valle, "CM-1", Decimal("750000.50"))
    _convenio(del_valle, "CM-2", Decimal("-120000.25"))

    assert contratos.monto_vigente(del_valle) == Decimal("10630000.25")


def test_sin_convenios_el_monto_vigente_es_el_original():
    del_valle = contrato(crear_obra(), monto_original=Decimal("8000000.00"))

    assert contratos.monto_vigente(del_valle) == Decimal("8000000.00")


def test_los_anticipos_se_suman_y_el_apoyo_complementario_va_aparte():
    del_valle = contrato(
        crear_obra(),
        apoyo_complementario=Decimal("400000.00"),
        fecha_del_apoyo=datetime.date(2026, 11, 15),
    )
    contratos.agregar_anticipo(
        del_valle, numero="1", fecha=datetime.date(2026, 10, 5), monto=Decimal("1500000.00")
    )
    contratos.agregar_anticipo(
        del_valle, numero="2", fecha=datetime.date(2027, 1, 10), monto=Decimal("500000.00")
    )

    resumen = contratos.resumen(del_valle)

    assert [a.numero for a in resumen.anticipos] == ["1", "2"]
    assert resumen.total_de_anticipos == Decimal("2000000.00")
    assert resumen.apoyo_complementario == Decimal("400000.00")


def test_el_numero_del_contrato_es_unico_en_la_obra():
    obra = crear_obra()
    contrato(obra, "INF-0001")

    with pytest.raises(contratos.ContratoRechazado, match="ya existe"):
        contrato(obra, "inf-0001")


@pytest.mark.parametrize(
    ("datos", "mensaje"),
    [
        ({"fin": datetime.date(2026, 9, 1)}, "El fin del periodo"),
        ({"monto_original": Decimal("0")}, "monto original"),
        ({"retencion": Decimal("101")}, "retención"),
        ({"apoyo_complementario": Decimal("1000")}, "apoyo complementario"),
    ],
)
def test_un_contrato_con_datos_que_no_cuadran_se_rechaza(datos, mensaje):
    with pytest.raises(contratos.ContratoRechazado, match=mensaje):
        contrato(crear_obra(), **datos)


def test_el_aviso_de_viviendas_compara_las_de_los_lotes_con_las_contractuales():
    obra = crear_obra()
    control = crear_usuario("control")
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    por_nivel = {nivel: ["Norte", "Sur"] for nivel in ("PB", "N1", "N2", "N3")}
    viviendas.guardar_prototipo(control, presupuesto, por_nivel)  # ocho por edificio
    del_valle = contrato(obra, viviendas=48)
    justo = contrato(obra, "INF-0002", viviendas=8)
    contratos.agregar_lotes(del_valle, vigente.lotes(presupuesto)[:2])
    contratos.agregar_lotes(justo, vigente.lotes(presupuesto)[2:])

    assert contratos.resumen(del_valle).aviso_de_viviendas == (
        "Los lotes del contrato suman 16 viviendas y el contrato dice 48."
    )
    assert contratos.resumen(justo).aviso_de_viviendas == ""


def _de(del_contrato):
    return [fila.lote for fila in contratos.lotes(del_contrato)]


def _convenio(del_contrato, numero, monto):
    return contratos.agregar_convenio(
        del_contrato.creado_por,
        del_contrato,
        numero=numero,
        fecha=datetime.date(2027, 2, 1),
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2027, 12, 31),
        monto=monto,
        tipos=["monto", "plazo"],
        descripcion="Ampliación de metas",
    )


def test_un_lote_en_un_contrato_no_deja_cambiar_el_nivel_de_lotificacion():
    # Sería un PROTECT y un error 500: cobro registra el uso y el rechazo dice por qué.
    obra = crear_obra()
    uno = _lotes(obra)[0]
    contratos.agregar_lotes(contrato(obra), [uno])
    (presupuesto,) = vigente.presupuestos(obra)

    with pytest.raises(lotificacion.CambioDeNivelRechazado, match="contratos"):
        lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 1)
