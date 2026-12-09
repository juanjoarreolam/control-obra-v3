"""Los datos de los casos del reporte de pagos en Pagos (#49). El reporte se consulta el viernes 20
de noviembre de 2026.

Arboleda, empresa Robledo:

| Documento            | Datos                                                              |
|----------------------|--------------------------------------------------------------------|
| Pedido CA-1          | 30 días de crédito, emitido el 28 sep, $11,600.00                  |
| Factura F1 de CA-1   | del 5 oct; importe con IVA $4,640.00; total $4,590.00; vence el 4  |
|                      | nov                                                                |
| Factura F2 de CA-1   | del 6 nov; importe con IVA $3,480.00; total $3,442.50; vence el 6  |
|                      | dic                                                                |
| Pagos a CA-1         | $3,000.00 el domingo 1 nov, $1,590.00 el 3 nov y $2,000.00 el 10   |
|                      | nov                                                                |
| Pedido CA-2          | de contado, emitido el 20 oct, $2,320.00                           |
| Factura G1 de CA-2   | del 28 oct, por $2,320.00; vence el 28 oct; contabilidad movió su  |
|                      | programada al domingo 8 nov; sin pagos                             |
| Pedido CA-3          | de contado, emitido el 10 nov, $1,160.00                           |
| Factura J1 de CA-3   | del 15 nov a las 23:30, hora de la app; importe con IVA $1,160.00; |
|                      | retención $12.50; total $1,147.50; vence el 15 nov                 |
| Pago a CA-3          | $160.00 el 16 nov                                                  |
| Contrato C-1         | Eléctricos Sur, 15 días de crédito, autorizado el 20 oct           |
| Anticipo A1 de C-1   | del 20 oct, $5,000.00 (con IVA $5,800.00); un pago del anticipo de |
|                      | $2,000.00 el 3 nov                                                 |
| Anticipo A2 de C-1   | $1,000.00 (con IVA $1,160.00), del 16 nov; entró por un cambio     |
|                      | autorizado el 10 nov                                               |
| Estimación 1 de C-1  | autorizada el 30 oct; líquido $8,120.00; retuvo $406.00 de «Fondo  |
|                      | de garantía»; vence el 14 nov; un pago de $2,000.00 el 5 nov       |

Arboleda, empresa CIMA:

| Documento            | Datos                                                              |
|----------------------|--------------------------------------------------------------------|
| Pedido CI-2          | de contado, emitido el 30 oct, $1,160.00                           |
| Factura H1 de CI-2   | del lunes 2 nov, por $1,160.00 sin retención; vence el 2 nov; sin  |
|                      | pagos                                                              |

Cumbres, empresa CIMA. La semana de esta obra empieza en jueves, pero el reporte usa la de lunes
a domingo:

| Documento            | Datos                                                              |
|----------------------|--------------------------------------------------------------------|
| Pedido CI-1          | emitido el 20 oct, $2,320.00, sin facturas                         |
| Pago a CI-1          | $500.00 el lunes 2 nov                                             |

Los pedidos son los de `pagos.tests.casos` (a Materiales del Bosque, de un renglón de cemento con
IVA de 16 %), emitidos al crearse con el reloj en el día de su emisión; sus días de crédito se
ponen directo en la base: cómo los toma el pedido de sus cotizaciones lo vigila Compras. El
contrato y su estimación se hacen directo en la base, cada uno con el reloj en el día de su
autorización; A2 entra por un cambio al contrato que control de obra propone y dirección autoriza
el 10 nov. Las facturas, los pagos y la fecha programada que contabilidad le movió a G1 se
registran el día de la consulta, cada uno con su fecha.

Quién ve qué: los usuarios de `pagos.tests.casos.Casos`: contabilidad y dirección, con su rol de
serie en las dos obras, y «repartido», con «Ver pagos» en las dos y ver costos solo en Arboleda.
"""

import datetime
from decimal import Decimal as D

from django.utils import timezone

from compras import pagos as de_compras
from compras.models import Pedido
from cuentas.models import Contratista
from obras.models import DiaDeLaSemana, Obra
from obras.tests.utiles import asignar, crear_usuario
from pagos import fechas
from pagos.tests.casos import Casos
from subcontratos import contratos
from subcontratos import pagos as del_contrato
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    RetencionDeLaEstimacion,
    RetencionDelContrato,
)
from subcontratos.tests.utiles import VICIOS, autorizada_a_mano, devolucion_en_la_base
from tests.a_la_hora import a_las

# El viernes 20 de noviembre de 2026: el día en que se consulta el reporte.
HOY = datetime.date(2026, 11, 20)
FONDO = "Fondo de garantía"


def dia(mes: int, numero: int) -> datetime.date:
    return datetime.date(2026, mes, numero)


class Reporte(Casos):
    """Arboleda y Cumbres con los pedidos, las facturas, los pagos, el contrato, sus anticipos y su
    estimación de las tablas de arriba; el reloj queda quieto en `HOY`, a media mañana.
    `nombre(renglon)` dice el documento de un renglón como lo nombran los casos: «F1», «Por
    facturar CA-1», «Estimación 1», «A2»…; `grupo(del_grupo)`, su empresa y su obra:
    «Arboleda-Robledo»."""

    def __init__(self, archivos_en_memoria, time_machine):
        self.reloj = time_machine
        a_las(time_machine, dia(9, 28))
        super().__init__(archivos_en_memoria)

    def _pedidos(self) -> None:
        g, gc = self.g, self.gc
        Obra.objects.filter(pk=self.cumbres.pk).update(inicio_de_semana=DiaDeLaSemana.JUEVES)
        self.cumbres.refresh_from_db()
        self.control = crear_usuario("control-de-obra")
        for obra in (self.arboleda, self.cumbres):
            asignar(self.control, "control-de-obra", obra)

        self.ca1 = self._pedido(g, self.robledo, 1, "11600.00")
        self._a_dias(self.ca1, 30)

        a_las(self.reloj, dia(10, 20))
        self.ca2 = self._pedido(g, self.robledo, 2, "2320.00")
        self.ci1 = self._pedido(gc, self.cima, 1, "2320.00")
        self._el_contrato()

        a_las(self.reloj, dia(10, 30))
        self.ci2 = self._pedido(g, self.cima, 2, "1160.00")
        self._la_estimacion_1()

        a_las(self.reloj, dia(11, 10))
        self.ca3 = self._pedido(g, self.robledo, 3, "1160.00")
        cambio = contratos.proponer_cambio(
            self.control, self.c1, "Otro anticipo", contratos.Anticipo(D("1000"), dia(11, 16))
        )
        contratos.autorizar_cambio(self.direccion, cambio)
        self.a2 = AnticipoDelContrato.objects.get(contrato=self.c1, fecha=dia(11, 16))

        a_las(self.reloj, HOY)
        self.f1 = self._factura(
            self.ca1, "F", 1, 1, "4640.00", retenido="50.00", fecha="2026-10-05T12:00:00"
        )
        self.f2 = self._factura(
            self.ca1, "F", 2, 2, "3480.00", retenido="37.50", fecha="2026-11-06T12:00:00"
        )
        self.g1 = self._factura(self.ca2, "G", 1, 3, "2320.00", fecha="2026-10-28T12:00:00")
        self.j1 = self._factura(
            self.ca3, "J", 1, 4, "1160.00", retenido="12.50", fecha="2026-11-15T23:30:00"
        )
        self.h1 = self._factura(self.ci2, "H", 1, 5, "1160.00", fecha="2026-11-02T12:00:00")
        for pedido, monto, el_dia in (
            (self.ca1, "3000.00", dia(11, 1)),
            (self.ca1, "1590.00", dia(11, 3)),
            (self.ca1, "2000.00", dia(11, 10)),
            (self.ca3, "160.00", dia(11, 16)),
            (self.ci1, "500.00", dia(11, 2)),
        ):
            self.pagar(pedido, monto, el_dia)
        self.pagar_al_contrato("2000.00", dia(11, 3))
        self.pagar_al_contrato("2000.00", dia(11, 5), estimacion=self.e1)
        fechas.mover_programada(self.contabilidad, self.g1, dia(11, 8))

    # Lo que les pasa a los casos.

    def pagar(self, pedido: Pedido, monto: str, el_dia: datetime.date) -> None:
        """Contabilidad registra hoy un pago de `monto` al pedido, con fecha `el_dia`."""
        de_compras.registrar(
            self.contabilidad, pedido, fecha=el_dia, monto=D(monto), referencia="SPEI"
        )

    def pagar_al_contrato(self, monto: str, el_dia: datetime.date, *, estimacion=None) -> None:
        """Contabilidad registra hoy un pago al C-1, de `estimacion` o, sin ella, del anticipo,
        con fecha `el_dia`."""
        del_contrato.registrar(
            self.contabilidad,
            self.c1,
            estimacion=estimacion,
            fecha=el_dia,
            monto=D(monto),
            referencia="SPEI",
        )

    def otro_contrato(
        self, obra, autorizado_el: datetime.date, *, retenido_al_alta: str | None = None
    ) -> ContratoConContratista:
        """Otro subcontrato de Eléctricos Sur, con Robledo e IVA de 16 %, hecho directo en la
        base y autorizado el día `autorizado_el`, a media mañana. Nuevo y sin retenciones o, con
        `retenido_al_alta`, uno que ya iba antes de la app ($30,000.00 ya estimados) con eso
        retenido de «Fondo de garantía» a su fecha de alta."""
        ya_iba = retenido_al_alta is not None
        otro = ContratoConContratista.objects.create(
            obra=obra,
            numero=ContratoConContratista.objects.filter(obra=obra).count() + 1,
            tipo="subcontrato",
            contratista=self.c1.contratista,
            empresa=self.robledo,
            dias_de_credito=15,
            estado=EstadoDeContrato.AUTORIZADO,
            iva=D("16"),
            ya_estimado=D("30000") if ya_iba else D("0"),
            creado_por=self.control,
            autorizado_por=self.direccion,
            autorizado_en=timezone.make_aware(
                datetime.datetime.combine(autorizado_el, datetime.time(10))
            ),
        )
        if ya_iba:
            RetencionDelContrato.objects.create(
                contrato=otro, nombre=FONDO, porcentaje=D("5"), retenido_al_alta=D(retenido_al_alta)
            )
        return otro

    def devuelto_de_mas(self) -> ContratoConContratista:
        """Otro contrato de Arboleda con Robledo (`otro_contrato`, autorizado el 20 oct) con
        «Fondo de garantía» sin nada retenido y «Vicios ocultos» de 2 % con $200.00 retenidos a su
        fecha de alta, y su estimación 1, autorizada hoy, que devuelve $300.00 de Fondo
        (`devolucion_en_la_base`): al contrato le quedan $200.00 por devolver."""
        de_mas = self.otro_contrato(self.arboleda, dia(10, 20), retenido_al_alta="0")
        RetencionDelContrato.objects.create(
            contrato=de_mas, nombre=VICIOS, porcentaje=D("2"), retenido_al_alta=D("200")
        )
        devolucion_en_la_base(autorizada_a_mano(de_mas, self.control, 1, "300"), FONDO, "300")
        return de_mas

    # Cómo los nombran las pruebas.

    def nombre(self, renglon) -> str:
        """El documento del renglón como lo nombran los casos."""
        if renglon.factura is not None:
            return renglon.factura.folio_mostrado
        if renglon.estimacion is not None:
            return f"Estimación {renglon.estimacion.numero}"
        if renglon.anticipo is not None:
            return {self.a1.pk: "A1", self.a2.pk: "A2"}[renglon.anticipo.pk]
        return f"Por facturar {renglon.pedido.folio}"

    def grupo(self, del_grupo) -> str:
        """La obra y la empresa de un grupo del reporte: «Arboleda-Robledo»; «Arboleda-Sin
        empresa» el de los contratos que no la tienen."""
        if del_grupo.empresa is None:
            return f"{del_grupo.obra.nombre}-Sin empresa"
        empresa = {self.robledo.pk: "Robledo", self.cima.pk: "CIMA"}[del_grupo.empresa.pk]
        return f"{del_grupo.obra.nombre}-{empresa}"

    # Lo de dentro.

    def _a_dias(self, pedido: Pedido, dias: int) -> None:
        Pedido.objects.filter(pk=pedido.pk).update(dias_de_credito=dias)
        pedido.refresh_from_db()

    def _el_contrato(self) -> None:
        """C-1 de Eléctricos Sur en Arboleda, con Robledo, IVA de 16 % y 15 días de crédito,
        autorizado hoy (nuevo: sin saldos a la fecha de alta, así que cuentan sus anticipos), con
        su «Fondo de garantía» y su anticipo A1."""
        self.c1 = ContratoConContratista.objects.create(
            obra=self.arboleda,
            numero=1,
            tipo="subcontrato",
            contratista=Contratista.objects.get_or_create(nombre="Eléctricos Sur")[0],
            empresa=self.robledo,
            dias_de_credito=15,
            estado=EstadoDeContrato.AUTORIZADO,
            iva=D("16"),
            creado_por=self.control,
            autorizado_por=self.direccion,
            autorizado_en=timezone.now(),
        )
        self.fondo = RetencionDelContrato.objects.create(
            contrato=self.c1, nombre=FONDO, porcentaje=D("5")
        )
        self.a1 = AnticipoDelContrato.objects.create(
            contrato=self.c1, monto=D("5000"), fecha=dia(10, 20)
        )

    def _la_estimacion_1(self) -> None:
        """Autorizada hoy, con los 15 días de su contrato y sus montos congelados tal cual, hecha
        directo en la base: importe $7,350.00, IVA $1,176.00 y $406.00 de «Fondo de garantía», así
        que su líquido es $8,120.00."""
        self.e1 = EstimacionDeSubcontrato.objects.create(
            contrato=self.c1,
            numero=1,
            inicio=dia(10, 16),
            fin=dia(10, 31),
            importe=D("7350"),
            por_descontar=D("0"),
            amortizacion_calculada=D("0"),
            tasa_de_iva=D("16"),
            iva=D("1176"),
            liquido=D("8120"),
            monto_del_contrato=D("100000"),
            por_amortizar_inicial=D("0"),
            enviada_por=self.control,
            enviada_en=timezone.now() - datetime.timedelta(hours=1),
            estado=EstadoDeEstimacion.AUTORIZADA,
            autorizada_por=self.direccion,
            autorizada_en=timezone.now(),
            dias_de_credito=15,
        )
        RetencionDeLaEstimacion.objects.create(
            estimacion=self.e1, retencion=self.fondo, calculada=D("406")
        )
