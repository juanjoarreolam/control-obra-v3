"""La migración del cambio que agregó cada anticipo (spec #35, ticket #49: `0016`): los anticipos
que ya había quedan ligados al cambio al contrato autorizado que los agregó, para que el pasivo del
reporte de pagos los cuente desde la autorización de ese cambio. La app no guardaba qué cambio
agregó cada anticipo: lo dice lo que el cambio guardó, el monto y la fecha de cada anticipo nuevo.
Cada prueba regresa la base a como estaba antes (`0015`), le pone lo que había con los modelos de
entonces y migra otra vez hasta hoy. Mueve la estructura de la base: son transaccionales, como las
de navegador, y al terminar la base queda migrada aunque fallen."""

import datetime
from decimal import Decimal as D

import pytest

from cuentas.models import Contratista
from subcontratos.models import AnticipoDelContrato, CambioAlContrato
from tests.migraciones import como_antes

ANTES = ("subcontratos", "0015_fechas_puestas_en_pagos")

transaccional = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _el(dia: int, mes: int = 10) -> datetime.date:
    return datetime.date(2026, mes, dia)


class _Entonces:
    """Los contratos, sus anticipos y sus cambios como los guardaba la app antes de `0016`."""

    def __init__(self, entonces, obra, control, direccion):
        self.modelo = lambda nombre: entonces.get_model("subcontratos", nombre)
        self.obra, self.control, self.direccion = obra, control, direccion
        self.numero = 0

    def contrato(self) -> int:
        """Un subcontrato autorizado el 1 oct, sin saldos a la fecha de alta."""
        self.numero += 1
        return (
            self.modelo("ContratoConContratista")
            .objects.create(
                obra_id=self.obra.pk,
                numero=self.numero,
                tipo="subcontrato",
                contratista_id=Contratista.objects.get_or_create(nombre="Eléctricos Sur")[0].pk,
                estado="autorizado",
                iva=D("16"),
                creado_por_id=self.control.pk,
                autorizado_por_id=self.direccion.pk,
                autorizado_en=datetime.datetime(2026, 10, 1, 18, tzinfo=datetime.UTC),
            )
            .pk
        )

    def anticipo(self, contrato: int, monto: str, fecha: datetime.date) -> int:
        return (
            self.modelo("AnticipoDelContrato")
            .objects.create(contrato_id=contrato, monto=D(monto), fecha=fecha)
            .pk
        )

    def cambio(self, contrato: int, numero: int, estado: str, *anticipos, dia=None) -> int:
        """El cambio `numero` al contrato que agrega `anticipos` (monto, fecha), en `estado`
        y, si se resolvió, el `dia` de octubre en que se resolvió."""
        resuelto = {}
        if dia is not None:
            en = datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC)
            resuelto = {"resuelto_por_id": self.direccion.pk, "resuelto_en": en}
        cambio = self.modelo("CambioAlContrato").objects.create(
            contrato_id=contrato,
            numero=numero,
            descripcion="Otro anticipo",
            propuesto_por_id=self.control.pk,
            estado=estado,
            motivo="No se justifica" if estado == "rechazado" else "",
            **resuelto,
        )
        for monto, fecha in anticipos:
            self.modelo("ModificacionDelCambio").objects.create(
                cambio=cambio, que="anticipo", monto=D(monto), fecha=fecha
            )
        return cambio.pk

    def quita(self, contrato: int, numero: int, anticipo: int, *, dia: int) -> int:
        """El cambio `numero` al contrato, autorizado el `dia` de octubre, que quitó el anticipo
        `anticipo`: su fila copia el monto y la fecha, y al autorizarse lo borró."""
        quitado = self.modelo("AnticipoDelContrato").objects.get(pk=anticipo)
        cambio = self.cambio(contrato, numero, "autorizado", dia=dia)
        self.modelo("ModificacionDelCambio").objects.create(
            cambio_id=cambio,
            que="sin_anticipo",
            monto=quitado.monto,
            fecha=quitado.fecha,
            anticipo=quitado,
        )
        quitado.delete()
        return cambio


def _cambio_de(pk: int) -> CambioAlContrato | None:
    return AnticipoDelContrato.objects.get(pk=pk).cambio


@transaccional
def test_el_anticipo_que_agrego_un_cambio_autorizado_queda_con_el_y_el_del_alta_sin_cambio(
    obra, control, direccion
):
    with como_antes(ANTES) as entonces:
        hubo = _Entonces(entonces, obra, control, direccion)
        c1 = hubo.contrato()
        del_alta = hubo.anticipo(c1, "5000", _el(1))
        # El cambio 1, autorizado el 7 oct, agregó el anticipo de $1,000.00 del 9 oct; el 2,
        # rechazado, quería otro de $700.00, y el 3, por autorizar, otro de $300.00: esos dos no
        # están en el contrato.
        con_el_1 = hubo.cambio(c1, 1, "autorizado", ("1000", _el(9)), dia=7)
        hubo.cambio(c1, 2, "rechazado", ("700", _el(10)), dia=8)
        hubo.cambio(c1, 3, "por_autorizar", ("300", _el(11)))
        del_cambio = hubo.anticipo(c1, "1000", _el(9))

    assert _cambio_de(del_cambio) == CambioAlContrato.objects.get(pk=con_el_1)
    assert _cambio_de(del_alta) is None


@transaccional
def test_con_el_mismo_monto_y_fecha_que_uno_del_alta_el_cambio_se_queda_con_el_mas_nuevo(
    obra, control, direccion
):
    with como_antes(ANTES) as entonces:
        hubo = _Entonces(entonces, obra, control, direccion)
        c1 = hubo.contrato()
        # Al alta, $5,000.00 del 1 oct; el cambio 1 agregó otro igual y el 2, uno de $2,000.00:
        # los de los cambios se crearon después, al autorizarse cada uno.
        del_alta = hubo.anticipo(c1, "5000", _el(1))
        el_1 = hubo.cambio(c1, 1, "autorizado", ("5000", _el(1)), dia=7)
        igual_al_del_alta = hubo.anticipo(c1, "5000", _el(1))
        el_2 = hubo.cambio(c1, 2, "autorizado", ("2000", _el(15)), ("5000", _el(1)), dia=12)
        del_2 = [hubo.anticipo(c1, "2000", _el(15)), hubo.anticipo(c1, "5000", _el(1))]
        # Control: otro contrato con un anticipo igual al de su alta y sin cambios.
        c2 = hubo.contrato()
        del_alta_del_c2 = hubo.anticipo(c2, "5000", _el(1))

    assert _cambio_de(del_alta) is None
    assert _cambio_de(igual_al_del_alta) == CambioAlContrato.objects.get(pk=el_1)
    assert [_cambio_de(pk) for pk in del_2] == [CambioAlContrato.objects.get(pk=el_2)] * 2
    assert _cambio_de(del_alta_del_c2) is None


@transaccional
def test_el_del_alta_igual_a_uno_que_un_cambio_agrego_y_otro_quito_queda_sin_cambio(
    obra, control, direccion
):
    with como_antes(ANTES) as entonces:
        hubo = _Entonces(entonces, obra, control, direccion)
        c1 = hubo.contrato()
        # Al alta, $5,000.00 del 1 oct. El cambio 1, autorizado el 7 oct, agregó otro igual, y el
        # 2, autorizado el 12, lo quitó: quitar lo borra, así que queda solo el del alta.
        del_alta = hubo.anticipo(c1, "5000", _el(1))
        hubo.cambio(c1, 1, "autorizado", ("5000", _el(1)), dia=7)
        hubo.quita(c1, 2, hubo.anticipo(c1, "5000", _el(1)), dia=12)
        # Control: el cambio 3, autorizado el 14 oct, agregó uno de $2,000.00 del 15 que sigue.
        el_3 = hubo.cambio(c1, 3, "autorizado", ("2000", _el(15)), dia=14)
        del_3 = hubo.anticipo(c1, "2000", _el(15))

    assert _cambio_de(del_alta) is None
    assert _cambio_de(del_3) == CambioAlContrato.objects.get(pk=el_3)
