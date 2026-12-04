"""El catálogo del contrato (#202): sus conceptos se capturan libremente mientras el catálogo
original está abierto; cerrado, todo cambio (cantidad, P.A., un extraordinario) cita un convenio
de catálogo del contrato y queda en el historial del concepto."""

import datetime
from decimal import Decimal as D

import pytest

from cobro import catalogo, contratos
from cobro.tests.utiles import contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def del_valle(obra, control):
    return contrato(obra, quien=control)


def concepto(elegido, quien, clave="4.2.1", **datos):
    datos = {
        "grupo": "4.2 Obra civil",
        "descripcion": "Muros de planta baja",
        "unidad": "NIVEL",
        "cantidad": D("60"),
        "precio_alzado": D("12345.67"),
        "unidad_de_conteo": "nivel",
        **datos,
    }
    return catalogo.agregar(quien, elegido, clave=clave, **datos)


def convenio(elegido, quien, numero="CM-01", tipos=("catalogo",)):
    return contratos.agregar_convenio(
        quien,
        elegido,
        numero=numero,
        fecha=datetime.date(2027, 3, 1),
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2027, 12, 31),
        monto=None,
        tipos=list(tipos),
        descripcion="Ajuste del catálogo",
    )


def test_con_el_catalogo_original_abierto_se_captura_y_se_corrige_sin_convenio(del_valle, control):
    muros = concepto(del_valle, control)

    catalogo.cambiar(control, muros, cantidad=D("61"), precio_alzado=D("12000"))

    muros.refresh_from_db()
    assert (muros.cantidad, muros.precio_alzado) == (D("61"), D("12000.00"))
    assert not muros.extraordinario
    assert list(muros.cambios.all()) == []


def test_con_el_catalogo_cerrado_cambiar_la_cantidad_sin_convenio_se_rechaza(del_valle, control):
    muros = concepto(del_valle, control)
    catalogo.cerrar(control, del_valle)

    with pytest.raises(catalogo.CatalogoRechazado, match="convenio"):
        catalogo.cambiar(control, muros, cantidad=D("64"))

    muros.refresh_from_db()
    assert muros.cantidad == D("60")


def test_con_convenio_el_historial_muestra_el_valor_anterior_el_nuevo_y_el_convenio(
    del_valle, control
):
    muros = concepto(del_valle, control)
    catalogo.cerrar(control, del_valle)
    cm = convenio(del_valle, control)

    catalogo.cambiar(control, muros, convenio=cm, cantidad=D("64"))

    (cambio,) = muros.cambios.all()
    assert (cambio.que, cambio.anterior, cambio.nuevo) == ("Cantidad contractual", "60", "64")
    assert (cambio.convenio, cambio.hecho_por) == (cm, control)
    muros.refresh_from_db()
    assert muros.cantidad == D("64")


def test_cambiar_solo_la_unidad_de_conteo_no_pide_convenio(del_valle, control):
    muros = concepto(del_valle, control)
    catalogo.cerrar(control, del_valle)

    catalogo.cambiar(control, muros, unidad_de_conteo="vivienda")

    muros.refresh_from_db()
    assert muros.unidad_de_conteo == "vivienda"
    assert list(muros.cambios.all()) == []


def test_con_el_catalogo_cerrado_un_concepto_nuevo_es_extraordinario_y_cita_su_convenio(
    del_valle, control
):
    concepto(del_valle, control)
    catalogo.cerrar(control, del_valle)
    with pytest.raises(catalogo.CatalogoRechazado, match="convenio"):
        concepto(del_valle, control, clave="9.1")
    cm = convenio(del_valle, control)

    banqueta = concepto(del_valle, control, clave="9.1", convenio=cm, unidad_de_conteo="")

    assert banqueta.extraordinario
    assert banqueta.convenio == cm
    (cambio,) = banqueta.cambios.all()
    assert (cambio.que, cambio.anterior, cambio.convenio) == ("Extraordinario", "", cm)


def test_el_convenio_que_cambia_el_catalogo_es_de_catalogo_y_del_mismo_contrato(
    obra, del_valle, control
):
    muros = concepto(del_valle, control)
    catalogo.cerrar(control, del_valle)
    de_plazo = convenio(del_valle, control, tipos=("plazo",))
    otro = contrato(obra, "INF-0002", quien=control)
    ajeno = convenio(otro, control)

    with pytest.raises(catalogo.CatalogoRechazado, match="catálogo"):
        catalogo.cambiar(control, muros, convenio=de_plazo, cantidad=D("64"))
    with pytest.raises(catalogo.CatalogoRechazado, match="no es de este contrato"):
        catalogo.cambiar(control, muros, convenio=ajeno, cantidad=D("64"))


def test_cerrar_el_catalogo_original_queda_con_quien_y_no_se_reabre(del_valle, control):
    with pytest.raises(catalogo.CatalogoRechazado, match="no tiene conceptos"):
        catalogo.cerrar(control, del_valle)
    concepto(del_valle, control)

    assert catalogo.cerrar(control, del_valle) is True
    assert catalogo.cerrar(control, del_valle) is False  # ya estaba cerrado: no cambia nada

    del_valle.refresh_from_db()
    assert not del_valle.catalogo_abierto
    assert del_valle.catalogo_cerrado_por == control


def test_la_clave_del_cliente_es_unica_en_el_contrato_y_los_datos_se_validan(del_valle, control):
    concepto(del_valle, control)

    with pytest.raises(catalogo.CatalogoRechazado, match=r"4.2.1 ya está"):
        concepto(del_valle, control, clave=" 4.2.1 ")
    with pytest.raises(catalogo.CatalogoRechazado, match="cantidad"):
        concepto(del_valle, control, clave="4.2.2", cantidad=D("-1"))
    with pytest.raises(catalogo.CatalogoRechazado, match="precio alzado"):
        concepto(del_valle, control, clave="4.2.2", precio_alzado=D("0"))


def test_un_concepto_se_quita_solo_con_el_catalogo_abierto(del_valle, control):
    muros = concepto(del_valle, control)
    losas = concepto(del_valle, control, clave="4.2.2")

    catalogo.quitar(muros)
    catalogo.cerrar(control, del_valle)

    with pytest.raises(catalogo.CatalogoRechazado, match="cerrado"):
        catalogo.quitar(losas)
    assert catalogo.de(del_valle) == [losas]
