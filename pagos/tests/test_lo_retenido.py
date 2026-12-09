"""Lo retenido de todas las obras del usuario, en Pagos (#43): la consulta
(`pagos.lo_retenido`), con los filtros de empresa y de obra y el acceso del módulo. La aritmética es
la de Subcontratos (`subcontratos.retenido`, con la de la carátula).

Los datos están en `pagos.tests.casos_de_lo_retenido`.
"""

from decimal import Decimal as D

import pytest

from compras import empresas
from pagos import lo_por_pagar, lo_retenido
from pagos.filtro import SIN_EMPRESA
from pagos.tests.casos_de_lo_retenido import ALBANILERIA, ELECTRICOS, PINTORES, Casos
from subcontratos.contratos import RetencionDelAlta
from subcontratos.models import RetencionDeLaEstimacion
from subcontratos.tests.utiles import FONDO, VICIOS, autorizada_a_mano, contrato

pytestmark = pytest.mark.django_db


@pytest.fixture
def c():
    return Casos()


def _filas(lectura) -> list[tuple]:
    """Cada renglón: obra, contratista, contrato, retención, retenido, devuelto y por devolver."""
    return [
        (
            de_la_obra.obra.nombre,
            del_contratista.contratista.nombre,
            del_contrato.contrato.folio,
            renglon.saldo.retencion.nombre,
            renglon.saldo.retenido,
            renglon.saldo.devuelto,
            renglon.saldo.por_devolver,
        )
        for de_la_obra in lectura.obras
        for del_contratista in de_la_obra.contratistas
        for del_contrato in del_contratista.contratos
        for renglon in del_contrato.renglones
    ]


def _de(lectura, nombre: str):
    (de_la_obra,) = [o for o in lectura.obras if o.obra.nombre == nombre]
    return de_la_obra


def _tres(totales) -> tuple[D, D, D]:
    return (totales.retenido, totales.devuelto, totales.por_devolver)


def _del_contratista(de_la_obra, nombre: str):
    (del_contratista,) = [c for c in de_la_obra.contratistas if c.contratista.nombre == nombre]
    return del_contratista


# Junta todas las obras del usuario, con totales por contratista, por obra y general.


def test_contabilidad_ve_en_arboleda_el_fondo_del_c1_y_el_total_de_arboleda_es_el_mismo(c):
    arboleda = _de(lo_retenido.de(c.contabilidad), "Arboleda")

    assert _filas(lo_retenido.de(c.contabilidad, obra=c.arboleda)) == [
        ("Arboleda", ELECTRICOS, "C-1", FONDO, D("3000.00"), D("1000.00"), D("2000.00"))
    ]
    assert _tres(arboleda.total) == (D("3000.00"), D("1000.00"), D("2000.00"))


def test_en_cumbres_salen_el_c2_y_las_dos_retenciones_del_destajo_con_su_total(c):
    lectura = lo_retenido.de(c.contabilidad)
    cumbres = _de(lectura, "Cumbres")

    assert [f for f in _filas(lectura) if f[0] == "Cumbres"] == [
        ("Cumbres", ALBANILERIA, "C-1", FONDO, D("400.00"), D("0.00"), D("400.00")),
        ("Cumbres", ALBANILERIA, "C-1", VICIOS, D("200.00"), D("0.00"), D("200.00")),
        ("Cumbres", ELECTRICOS, "C-2", FONDO, D("1500.00"), D("0.00"), D("1500.00")),
    ]
    assert _tres(_del_contratista(cumbres, ALBANILERIA).total) == (
        D("600.00"),
        D("0.00"),
        D("600.00"),
    )
    assert _tres(cumbres.total) == (D("2100.00"), D("0.00"), D("2100.00"))


def test_el_total_general_junta_las_dos_obras(c):
    lectura = lo_retenido.de(c.contabilidad)

    assert [o.obra.nombre for o in lectura.obras] == ["Arboleda", "Cumbres"]
    assert _tres(lectura.total) == (D("5100.00"), D("1000.00"), D("4100.00"))


def test_electricos_sur_sale_en_cada_obra_con_su_propio_total(c):
    lectura = lo_retenido.de(c.contabilidad)

    por_obra = {
        o.obra.nombre: _del_contratista(o, ELECTRICOS).total.por_devolver for o in lectura.obras
    }

    assert por_obra == {"Arboleda": D("2000.00"), "Cumbres": D("1500.00")}


# Se filtra por empresa y por obra; «Sin empresa» junta los contratos que aún no la tienen.


def test_con_robledo_sale_solo_arboleda(c):
    lectura = lo_retenido.de(c.contabilidad, empresa=c.robledo)

    assert [o.obra.nombre for o in lectura.obras] == ["Arboleda"]
    assert _tres(lectura.total) == (D("3000.00"), D("1000.00"), D("2000.00"))


def test_sin_empresa_sale_solo_el_destajo_de_albanileria(c):
    lectura = lo_retenido.de(c.contabilidad, empresa=SIN_EMPRESA)

    assert [(f[0], f[1], f[2]) for f in _filas(lectura)] == [
        ("Cumbres", ALBANILERIA, "C-1"),
        ("Cumbres", ALBANILERIA, "C-1"),
    ]
    assert _tres(lectura.total) == (D("600.00"), D("0.00"), D("600.00"))


def test_con_cima_sale_solo_el_c2_de_cumbres(c):
    lectura = lo_retenido.de(c.contabilidad, empresa=c.cima)

    assert [f[:3] for f in _filas(lectura)] == [("Cumbres", ELECTRICOS, "C-2")]


def test_con_la_obra_cumbres_el_total_general_es_el_de_cumbres(c):
    lectura = lo_retenido.de(c.contabilidad, obra=c.cumbres)

    assert [o.obra.nombre for o in lectura.obras] == ["Cumbres"]
    assert _tres(lectura.total) == (D("2100.00"), D("0.00"), D("2100.00"))


def test_el_filtro_de_empresa_ofrece_robledo_cima_y_sin_empresa(c):
    assert lo_por_pagar.empresas(c.contabilidad) == [c.robledo, c.cima, SIN_EMPRESA]


# Por lo retenido, el filtro ofrece una empresa solo si alguno de sus contratos ya retuvo algo.


def _otra_empresa(c, nombre: str, clave: str, rfc: str):
    return empresas.dar_de_alta(c.admin, nombre, clave=clave, rfc=rfc)


def test_valle_con_su_fondo_en_cero_no_se_ofrece_y_norte_con_250_al_alta_si(c):
    valle = _otra_empresa(c, "Inmobiliaria Valle", "VA", "IVA010101AB1")
    norte = _otra_empresa(c, "Desarrollos Norte", "CN", "DNO010101AB1")
    c.con_el_fondo(valle, "0", muro="Muro N2")
    c.con_el_fondo(norte, "250", muro="Muro N3")

    assert lo_por_pagar.empresas(c.contabilidad) == [c.robledo, norte, c.cima, SIN_EMPRESA]
    # Los dos contratos entran a lo retenido: el de Valle, con su fondo en cero.
    con_valle = lo_retenido.de(c.contabilidad, empresa=valle)
    assert [f[2:] for f in _filas(con_valle)] == [("C-2", FONDO, D("0.00"), D("0.00"), D("0.00"))]


def test_lo_que_retuvo_una_estimacion_autorizada_tambien_ofrece_su_empresa(c):
    valle = _otra_empresa(c, "Inmobiliaria Valle", "VA", "IVA010101AB1")
    sin_nada = c.con_el_fondo(valle, "0", muro="Muro N2")
    assert valle not in lo_retenido.empresas(c.contabilidad)

    estimacion = autorizada_a_mano(sin_nada, c.control, 1, "1000")
    RetencionDeLaEstimacion.objects.create(
        estimacion=estimacion, retencion=sin_nada.retenciones.get(), calculada=D("50.00")
    )

    assert valle in lo_retenido.empresas(c.contabilidad)
    # Control: lo retenido de su contrato es el de esa estimación.
    assert _tres(lo_retenido.de(c.contabilidad, empresa=valle).total) == (
        D("50.00"),
        D("0.00"),
        D("50.00"),
    )


def test_sin_ver_costos_en_cumbres_el_filtro_ofrece_solo_robledo(c):
    assert lo_por_pagar.empresas(c.repartido) == [c.robledo]
    # Control: a contabilidad, que ve costos en las dos, también CIMA y «Sin empresa».
    assert len(lo_por_pagar.empresas(c.contabilidad)) == 3


# Lo por devolver no baja de cero.


def test_lo_devuelto_de_mas_queda_en_cero_avisa_y_no_resta_del_total_de_arboleda(c):
    de_mas = c.devuelto_de_mas()

    lectura = lo_retenido.de(c.contabilidad)

    arboleda = _de(lectura, "Arboleda")
    pintores = _del_contratista(arboleda, PINTORES)
    assert [f[2:] for f in _filas(lectura) if f[1] == PINTORES] == [
        ("C-2", FONDO, D("0.00"), D("300.00"), D("0.00")),
        ("C-2", VICIOS, D("200.00"), D("0.00"), D("200.00")),
        ("C-3", FONDO, D("150.00"), D("0.00"), D("150.00")),
    ]
    # Cada total suma lo por devolver de sus retenciones, una por una: lo devuelto de más de
    # Fondo no resta de lo de Vicios ocultos, ni de lo del otro contrato, ni de lo de Eléctricos
    # Sur, ni de lo de Cumbres.
    del_contrato, _ = pintores.contratos
    assert del_contrato.contrato == de_mas
    assert _tres(del_contrato.total) == (D("200.00"), D("300.00"), D("200.00"))
    assert _tres(pintores.total) == (D("350.00"), D("300.00"), D("350.00"))
    assert _tres(arboleda.total) == (D("3350.00"), D("1300.00"), D("2350.00"))
    assert _tres(lectura.total) == (D("5450.00"), D("1300.00"), D("4450.00"))
    de_fondo, de_vicios = del_contrato.renglones
    assert de_fondo.saldo.devuelto_de_mas
    # Control: ni Vicios ocultos del mismo contrato ni el C-1, que devolvió menos de lo retenido.
    assert not de_vicios.saldo.devuelto_de_mas
    assert not any(
        r.saldo.devuelto_de_mas for r in _del_contratista(arboleda, ELECTRICOS).renglones
    )


# Lo abre quien entra a Pagos en esa obra.


def test_con_ver_pagos_en_las_dos_y_ver_costos_solo_en_arboleda_ve_solo_el_c1(c):
    assert [f[:3] for f in _filas(lo_retenido.de(c.repartido))] == [("Arboleda", ELECTRICOS, "C-1")]


def test_pedir_cumbres_sin_ver_costos_ahi_no_trae_nada(c):
    assert lo_retenido.de(c.repartido, obra=c.cumbres).obras == []
    # Control: contabilidad sí la trae.
    assert len(lo_retenido.de(c.contabilidad, obra=c.cumbres).obras) == 1


def test_quien_ve_contratos_y_costos_sin_pagos_no_ve_nada(c):
    assert lo_retenido.de(c.ve_contratos).obras == []
    assert lo_por_pagar.empresas(c.ve_contratos) == []


def test_un_contrato_sin_autorizar_no_entra(c):
    contrato(
        c.arboleda,
        c.control,
        PINTORES,
        empresa=c.robledo,
        retenciones=[RetencionDelAlta(FONDO, D("5"), D("777"))],
    )

    assert [f[2] for f in _filas(lo_retenido.de(c.contabilidad, obra=c.arboleda))] == ["C-1"]
