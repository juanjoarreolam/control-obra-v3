"""Los datos de los casos de las fechas y los colores de lo por pagar en Pagos (#44). Hoy es el
miércoles 4 de noviembre de 2026: esta semana va del lunes 2 al domingo 8, y la próxima, del 9
al 15.

| Documento                | Datos                                            | Vence         |
|--------------------------|--------------------------------------------------|---------------|
| Pedido CA-1, Arboleda    | 30 días de crédito, sin pagos, con por facturar  | —             |
| Factura Fa de CA-1       | 1 oct                                            | 31 oct        |
| Factura Fb de CA-1       | 5 oct a las 23:30, hora de la app                | 4 nov         |
| Factura Fc de CA-1       | 12 oct                                           | 11 nov        |
| Factura Fd de CA-1       | 20 oct                                           | 19 nov        |
| Facturas He, Hf, Hg, Hh  | 9, 10, 16 y 17 oct                               | 8, 9, 15 y 16 |
|                          |                                                  | nov           |
| Pedido CA-2, Arboleda    | de contado (0 días)                              | —             |
| Factura Ga de CA-2       | 3 nov                                            | 3 nov         |
| Factura Gb de CA-2       | 4 nov                                            | 4 nov         |
| Contrato C-1, Arboleda   | 15 días de crédito                               | —             |
| Estimación 1 de C-1      | autorizada el 20 oct a las 23:30, hora de la app | 4 nov         |
|                          | (05:30 del 21 oct en UTC), con 15 días           |               |
| Estimación 2 de C-1      | autorizada el 1 oct, antes de Pagos, con 0 días  | 1 oct         |
| Anticipo A1 de C-1       | 1 sep                                            | 1 sep         |
| Anticipo A2 de C-1       | 10 nov                                           | 10 nov        |
| Pedido CA-5, Arboleda    | $1,160.00 a favor                                | —             |
| Pedido CI-1, Cumbres     | 30 días de crédito; la semana de Cumbres empieza | —             |
|                          | en jueves, pero Pagos usa la de lunes a domingo  |               |
| Facturas K1 y K2 de CI-1 | 9 y 10 oct                                       | domingo 8 y   |
|                          |                                                  | lunes 9 nov   |

En la app, las facturas se llaman por su serie y su folio: Fa a Fd son F1 a F4; He a Hh, H5 a
H8; Ga y Gb, G9 y G10; y K1 y K2, K11 y K12.

Los pedidos son los de `pagos.tests.casos` (a Materiales del Bosque, de un renglón de cemento con
IVA de 16 %, emitidos al crearse) y sus días de crédito se ponen directo en la base: cómo los toma
el pedido de sus cotizaciones lo vigila Compras. El contrato y sus estimaciones también se hacen
directo en la base, con los días que congeló cada estimación al autorizarse.

Los usuarios son los de `pagos.tests.casos.Casos`: contabilidad, con su rol de serie en las dos
obras, ve todo.
"""

import datetime
from decimal import Decimal as D

from django.utils import timezone

from compras.models import Pedido
from cuentas.models import Contratista
from obras.models import DiaDeLaSemana, Obra
from obras.tests.utiles import crear_usuario
from pagos.tests.casos import Casos
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)

# El miércoles 4 de noviembre de 2026.
HOY = datetime.date(2026, 11, 4)


def dia(mes: int, numero: int) -> datetime.date:
    return datetime.date(2026, mes, numero)


class Fechas(Casos):
    """Arboleda y Cumbres con los pedidos, las facturas, el contrato, sus estimaciones y sus
    anticipos de la tabla de arriba. `nombre(renglon)` dice el documento de un renglón como lo
    nombran los casos: «Fa», «Por facturar CA-1», «Estimación 1», «A1»…"""

    def _pedidos(self) -> None:
        g, gc = self.g, self.gc
        self._nombres: dict[tuple[str, int], str] = {}
        Obra.objects.filter(pk=self.cumbres.pk).update(inicio_de_semana=DiaDeLaSemana.JUEVES)
        self.cumbres.refresh_from_db()

        self.ca1 = self._pedido(g, self.robledo, 1, "11600.00")
        self._a_dias(self.ca1, 30)
        for nombre, folio, con_iva, fecha in (
            ("Fa", 1, "1160.00", "2026-10-01T12:00:00"),
            ("Fb", 2, "580.00", "2026-10-05T23:30:00"),
            ("Fc", 3, "348.00", "2026-10-12T12:00:00"),
            ("Fd", 4, "232.00", "2026-10-20T12:00:00"),
            ("He", 5, "116.00", "2026-10-09T12:00:00"),
            ("Hf", 6, "174.00", "2026-10-10T12:00:00"),
            ("Hg", 7, "290.00", "2026-10-16T12:00:00"),
            ("Hh", 8, "406.00", "2026-10-17T12:00:00"),
        ):
            self._la_factura(nombre, self.ca1, folio, con_iva, fecha)

        self.ca2 = self._pedido(g, self.robledo, 2, "1740.00")
        assert self.ca2.dias_de_credito == 0
        self._la_factura("Ga", self.ca2, 9, "580.00", "2026-11-03T12:00:00")
        self._la_factura("Gb", self.ca2, 10, "1160.00", "2026-11-04T12:00:00")

        # CA-5: pagado completo y cerrado con un faltante de $1,160.00, que queda a favor.
        self.ca5 = self._pedido(g, self.robledo, 5, "2320.00", bultos=2)
        self._pagar(self.ca5, "2320.00")
        self._cerrar_con_faltante(self.ca5, bultos=1)

        self.ci1 = self._pedido(gc, self.cima, 1, "2320.00")
        self._a_dias(self.ci1, 30)
        self._la_factura("K1", self.ci1, 11, "1160.00", "2026-10-09T12:00:00")
        self._la_factura("K2", self.ci1, 12, "580.00", "2026-10-10T12:00:00")

        self._el_contrato()

    def _a_dias(self, pedido: Pedido, dias: int) -> None:
        Pedido.objects.filter(pk=pedido.pk).update(dias_de_credito=dias)
        pedido.refresh_from_db()

    def _la_factura(self, nombre: str, pedido: Pedido, numero: int, con_iva: str, fecha: str):
        factura = self._factura(pedido, nombre[0], numero, numero, con_iva, fecha=fecha)
        self._nombres[("factura", factura.pk)] = nombre
        setattr(self, nombre.lower(), factura)

    def _el_contrato(self) -> None:
        """C-1 de Eléctricos Sur en Arboleda, con Robledo e IVA de 16 %, autorizado y nuevo (sin
        saldos a la fecha de alta, así que cuentan sus dos anticipos), a 15 días de crédito."""
        self.control = crear_usuario("control-de-obra")
        self.c1 = self.otro_contrato(self.arboleda, 1)
        self.e1 = self._estimacion(
            1, liquido="8120", autorizada=(dia(10, 20), 23, 30), dias_de_credito=15
        )
        self.e2 = self._estimacion(2, liquido="4060", autorizada=(dia(10, 1), 12, 0))
        self.a1 = AnticipoDelContrato.objects.create(
            contrato=self.c1, monto=D("10000"), fecha=dia(9, 1)
        )
        self.a2 = AnticipoDelContrato.objects.create(
            contrato=self.c1, monto=D("5000"), fecha=dia(11, 10)
        )
        self._nombres[("estimacion", self.e1.pk)] = "Estimación 1"
        self._nombres[("estimacion", self.e2.pk)] = "Estimación 2"
        self._nombres[("anticipo", self.a1.pk)] = "A1"
        self._nombres[("anticipo", self.a2.pk)] = "A2"

    def otro_contrato(
        self, obra, numero: int, *, autorizado: bool = True
    ) -> ContratoConContratista:
        """Otro subcontrato de Eléctricos Sur, con Robledo, IVA de 16 % y 15 días de crédito, nuevo
        y sin anticipos ni estimaciones: autorizado o, sin `autorizado`, por autorizar."""
        firmado = {"autorizado_por": self.direccion, "autorizado_en": timezone.now()}
        return ContratoConContratista.objects.create(
            obra=obra,
            numero=numero,
            tipo="subcontrato",
            contratista=Contratista.objects.get_or_create(nombre="Eléctricos Sur")[0],
            empresa=self.robledo,
            dias_de_credito=15,
            estado=EstadoDeContrato.AUTORIZADO if autorizado else EstadoDeContrato.POR_AUTORIZAR,
            iva=D("16"),
            ya_estimado=D("0"),
            creado_por=self.control,
            **(firmado if autorizado else {}),
        )

    def _estimacion(
        self, numero: int, *, liquido: str, autorizada: tuple, dias_de_credito: int = 0
    ) -> EstimacionDeSubcontrato:
        """Sin IVA aparte, amortización ni retenciones: lo que lee Pagos es su líquido, el
        momento de su autorización (`autorizada`: el día, la hora y el minuto en la hora de la
        app) y los días que congeló."""
        fecha, hora, minuto = autorizada
        momento = timezone.make_aware(datetime.datetime.combine(fecha, datetime.time(hora, minuto)))
        return EstimacionDeSubcontrato.objects.create(
            contrato=self.c1,
            numero=numero,
            inicio=dia(9, 16),
            fin=dia(9, 30),
            importe=D(liquido),
            por_descontar=D("0"),
            amortizacion_calculada=D("0"),
            tasa_de_iva=D("0"),
            iva=D("0"),
            liquido=D(liquido),
            monto_del_contrato=D("100000"),
            por_amortizar_inicial=D("0"),
            enviada_por=self.control,
            enviada_en=momento - datetime.timedelta(hours=1),
            estado=EstadoDeEstimacion.AUTORIZADA,
            autorizada_por=self.direccion,
            autorizada_en=momento,
            dias_de_credito=dias_de_credito,
        )

    def nombre(self, renglon) -> str:
        """El documento del renglón como lo nombran los casos."""
        if renglon.factura is not None:
            return self._nombres[("factura", renglon.factura.pk)]
        if renglon.estimacion is not None:
            return self._nombres[("estimacion", renglon.estimacion.pk)]
        if renglon.anticipo is not None:
            return self._nombres[("anticipo", renglon.anticipo.pk)]
        return f"Por facturar {renglon.pedido.folio}"
