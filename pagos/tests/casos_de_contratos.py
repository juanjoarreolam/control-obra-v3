"""Los datos de los casos de los contratos con contratista en Pagos (#42): sus estimaciones y
sus anticipos en lo por pagar.

Arboleda:

- El subcontrato C-1 de Eléctricos Sur, con Robledo e IVA de 16 %, autorizado (nuevo: sin saldos
  a la fecha de alta, así que cuentan todos sus anticipos).
  - Sus estimaciones: la 1, autorizada, con líquido de $8,120.00 y $3,000.00 pagados; la 2,
    autorizada, con $4,060.00 y sin pagos; y la 3, por autorizar, con $2,030.00.
  - Sus anticipos: A1, del 1 sep, de $10,000.00 ($11,600.00 con IVA), desde el alta; y A2, del 15
    oct, de $5,000.00 ($5,800.00), que entró por un cambio autorizado.
  - Pagos del anticipo: $8,000.00 a la tasa de 16 % (u otro monto, `pago_del_anticipo`).

Cumbres:

- El destajo D-1 de Albañilería Centro, autorizado y sin empresa (es de antes de la spec #35), sin
  IVA. Su folio en la app es C-1, el primero de Cumbres: el folio no distingue el destajo. Su
  estimación 1, autorizada, con líquido de $1,500.00 y sin pagos.
- El subcontrato C-2 de Eléctricos Sur, con CIMA, por autorizar, con un anticipo de $20,000.00.

Quién ve qué: contabilidad y dirección con su rol de serie en las dos obras; «repartido», con «Ver
pagos» en las dos y ver costos solo en Arboleda; y control de obra, con su rol de serie en las
dos, que propone los cambios al contrato (dirección los autoriza).

`Contratos(base)` los siembra sobre las obras, las empresas y los usuarios de `base`: los de los
casos de #41 (`pagos.tests.casos.Casos`, con sus pedidos) o, sin pedidos, los de `Base`. Pide el
reloj quieto en `HOY` (`AHORA`): los pagos son del 30 oct.
"""

import datetime
from decimal import Decimal as D

from django.utils import timezone

from compras import empresas
from cuentas.acciones import Accion
from cuentas.models import Contratista
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from subcontratos import contratos, pagos
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)

# El miércoles 4 de noviembre de 2026 a mediodía en la hora de la app (las 18:00 en UTC).
AHORA = datetime.datetime(2026, 11, 4, 18, tzinfo=datetime.UTC)
HOY = datetime.date(2026, 11, 4)
# El día de los pagos: ya pasó.
DIA_DE_PAGO = datetime.date(2026, 10, 30)

ELECTRICOS, ALBANILERIA = "Eléctricos Sur", "Albañilería Centro"
A1_EL, A2_EL = datetime.date(2026, 9, 1), datetime.date(2026, 10, 15)


class Base:
    """Lo que piden los contratos, sin pedidos: Arboleda y Cumbres, Robledo y CIMA, y contabilidad,
    dirección y «repartido» (los mismos que `pagos.tests.casos.Casos`)."""

    def __init__(self):
        self.admin = crear_administrador()
        self.arboleda, self.cumbres = crear_obra("Arboleda"), crear_obra("Cumbres")
        self.robledo = empresas.dar_de_alta(
            self.admin, "Constructora Robledo", clave="CA", rfc="CRO010101AB1"
        )
        self.cima = empresas.dar_de_alta(self.admin, "Grupo CIMA", clave="CI", rfc="GCI010101AB1")
        self.contabilidad = crear_usuario("contabilidad")
        self.direccion = crear_usuario("direccion-de-las-dos")
        for obra in (self.arboleda, self.cumbres):
            asignar(self.contabilidad, "contabilidad", obra)
            asignar(self.direccion, "direccion", obra)
        self.repartido = con_rol(self.admin, crear_usuario("repartido"), None, Accion.VER_PAGOS)
        con_rol(self.admin, self.repartido, self.arboleda, Accion.VER_COSTOS)


class Contratos:
    """C-1 en Arboleda, D-1 y C-2 en Cumbres, sobre `base`; con `pago_del_anticipo` (el monto
    con IVA que se registra, a la tasa de 16 %) en lugar de los $8,000.00 de los casos."""

    def __init__(self, base, *, pago_del_anticipo: str = "8000.00"):
        self.base = base
        self.admin, self.arboleda, self.cumbres = base.admin, base.arboleda, base.cumbres
        self.robledo, self.cima = base.robledo, base.cima
        self.contabilidad, self.direccion = base.contabilidad, base.direccion
        self.repartido = base.repartido
        self.control = crear_usuario("control-de-obra")
        asignar(self.control, "control-de-obra", self.arboleda)
        asignar(self.control, "control-de-obra", self.cumbres)
        self._nombres: dict[int, str] = {}

        self.c1 = self._autorizado(self.arboleda, ELECTRICOS, "C-1", empresa=self.robledo, iva="16")
        self.e1 = self._estimacion(self.c1, 1, importe="7000", iva="1120", liquido="8120")
        self.e2 = self._estimacion(self.c1, 2, importe="3500", iva="560", liquido="4060")
        self.e3 = self._estimacion(
            self.c1, 3, importe="1750", iva="280", liquido="2030", autorizada=False
        )
        self.a1 = AnticipoDelContrato.objects.create(
            contrato=self.c1, monto=D("10000"), fecha=A1_EL
        )
        self.agregar_un_anticipo(self.c1, "5000", A2_EL)
        self.a2 = AnticipoDelContrato.objects.get(contrato=self.c1, fecha=A2_EL)
        self.pagar_el_anticipo(self.c1, pago_del_anticipo)
        self.pagar(self.e1, "3000")

        self.d1 = self._autorizado(
            self.cumbres, ALBANILERIA, "D-1", tipo="destajo", empresa=None, iva="0"
        )
        self.d1_e1 = self._estimacion(self.d1, 1, importe="1500", iva="0", liquido="1500")

        self.c2 = self._contrato(
            self.cumbres, ELECTRICOS, "C-2", empresa=self.cima, iva="16", estado="por_autorizar"
        )
        AnticipoDelContrato.objects.create(
            contrato=self.c2, monto=D("20000"), fecha=datetime.date(2026, 10, 1)
        )

    # Lo que les pasa a los casos.

    def pagar_el_anticipo(self, contrato, monto: str) -> None:
        """Contabilidad registra un pago del anticipo de `monto`, con el IVA de hoy del contrato."""
        pagos.registrar(
            self.contabilidad, contrato, fecha=DIA_DE_PAGO, monto=D(monto), referencia="SPEI"
        )

    def pagar(self, estimacion, monto: str) -> None:
        pagos.registrar(
            self.contabilidad,
            estimacion.contrato,
            estimacion=estimacion,
            fecha=DIA_DE_PAGO,
            monto=D(monto),
            referencia="SPEI",
        )

    def agregar_un_anticipo(self, contrato, monto: str, fecha: datetime.date) -> None:
        self._cambio(contrato, "Otro anticipo", contratos.Anticipo(D(monto), fecha))

    def quitar(self, anticipo) -> None:
        self._cambio(anticipo.contrato, "Se cancela", contratos.SinAnticipo(anticipo))

    def cambiar_el_iva(self, contrato, porcentaje: str) -> None:
        self._cambio(contrato, f"El IVA pasa a {porcentaje} %", contratos.Iva(D(porcentaje)))
        contrato.refresh_from_db()

    def uno_que_ya_iba(self):
        """El C-3 de Eléctricos Sur en Arboleda, con Robledo, que ya iba antes de la app ($50,000.00
        ya estimados a su alta, el 1 oct), con dos anticipos: uno de $30,000.00 del mismo día de su
        alta, que ya va en su saldo y no cuenta, y otro de $5,000.00 del 20 oct ($5,800.00)."""
        elegido = self._autorizado(
            self.arboleda, ELECTRICOS, "C-3", empresa=self.robledo, iva="16", ya_estimado="50000"
        )
        alta = timezone.make_aware(datetime.datetime(2026, 10, 1, 12))
        ContratoConContratista.objects.filter(pk=elegido.pk).update(creado_en=alta)
        AnticipoDelContrato.objects.create(
            contrato=elegido, monto=D("30000"), fecha=datetime.date(2026, 10, 1)
        )
        AnticipoDelContrato.objects.create(
            contrato=elegido, monto=D("5000"), fecha=datetime.date(2026, 10, 20)
        )
        return elegido

    def otro(self, nombre: str, *, iva: str, anticipos=()) -> ContratoConContratista:
        """Otro subcontrato de Eléctricos Sur en Arboleda, con Robledo, autorizado y nuevo, con ese
        IVA y sus `anticipos` de (monto, fecha); `nombre` es su folio en la app (C-2, C-3…)."""
        elegido = self._autorizado(self.arboleda, ELECTRICOS, nombre, empresa=self.robledo, iva=iva)
        assert elegido.folio == nombre
        for monto, fecha in anticipos:
            AnticipoDelContrato.objects.create(contrato=elegido, monto=D(monto), fecha=fecha)
        return elegido

    # Cómo los nombran las pruebas.

    def nombre(self, renglon) -> str:
        """El documento de un renglón de un contrato, como lo nombran los casos: «C-1,
        estimación 1», «C-1, A1» o «D-1, estimación 1»."""
        contrato = self._nombres[renglon.contrato.pk]
        if renglon.estimacion is not None:
            return f"{contrato}, estimación {renglon.estimacion.numero}"
        fecha = renglon.anticipo.fecha
        return f"{contrato}, {({A1_EL: 'A1', A2_EL: 'A2'}).get(fecha, f'anticipo del {fecha}')}"

    def nombre_del_contrato(self, contrato) -> str:
        return self._nombres[contrato.pk]

    # Lo de dentro.

    def _cambio(self, contrato, descripcion: str, *modificaciones) -> None:
        """Control de obra propone el cambio al contrato y dirección lo autoriza."""
        cambio = contratos.proponer_cambio(self.control, contrato, descripcion, *modificaciones)
        contratos.autorizar_cambio(self.direccion, cambio)

    def _autorizado(self, obra, de: str, nombre: str, **datos) -> ContratoConContratista:
        return self._contrato(obra, de, nombre, estado=EstadoDeContrato.AUTORIZADO, **datos)

    def _contrato(
        self,
        obra,
        de: str,
        nombre: str,
        *,
        empresa,
        iva: str,
        estado: str,
        tipo: str = "subcontrato",
        ya_estimado: str = "0",
    ) -> ContratoConContratista:
        """Hecho directo en la base, sin alcance: lo que lee Pagos es su estado, su empresa, su
        IVA, sus anticipos y sus estimaciones."""
        autorizado = estado == EstadoDeContrato.AUTORIZADO
        elegido = ContratoConContratista.objects.create(
            obra=obra,
            numero=ContratoConContratista.objects.filter(obra=obra).count() + 1,
            tipo=tipo,
            contratista=Contratista.objects.get_or_create(nombre=de)[0],
            empresa=empresa,
            estado=estado,
            iva=D(iva),
            ya_estimado=D(ya_estimado),
            creado_por=self.control,
            autorizado_por=self.direccion if autorizado else None,
            autorizado_en=timezone.now() if autorizado else None,
        )
        self._nombres[elegido.pk] = nombre
        return elegido

    def _estimacion(
        self, contrato, numero: int, *, importe: str, iva: str, liquido: str, autorizada=True
    ) -> EstimacionDeSubcontrato:
        """Con sus montos congelados tal cual, hecha directo en la base, sin amortización ni
        retenciones; autorizada el 20 oct a mediodía, o por autorizar."""
        momento = timezone.make_aware(datetime.datetime(2026, 10, 20, 12))
        autorizacion = (
            {
                "estado": EstadoDeEstimacion.AUTORIZADA,
                "autorizada_por": self.direccion,
                "autorizada_en": momento,
            }
            if autorizada
            else {"estado": EstadoDeEstimacion.POR_AUTORIZAR}
        )
        return EstimacionDeSubcontrato.objects.create(
            contrato=contrato,
            numero=numero,
            inicio=datetime.date(2026, 10, 1),
            fin=datetime.date(2026, 10, 15),
            importe=D(importe),
            por_descontar=D("0"),
            amortizacion_calculada=D("0"),
            tasa_de_iva=contrato.iva,
            iva=D(iva),
            liquido=D(liquido),
            monto_del_contrato=D("100000"),
            por_amortizar_inicial=D("0"),
            enviada_por=self.control,
            enviada_en=momento - datetime.timedelta(hours=1),
            **autorizacion,
        )
