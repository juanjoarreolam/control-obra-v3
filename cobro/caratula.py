"""La carátula de una estimación al cliente (ADR 0012): una fila por cada estimación emitida del
contrato hasta ella (las canceladas no cuentan) con sus montos, y los saldos del contrato.

    de(estimacion, contenido=None) -> Caratula   # contenido: el de `cobro.estimaciones.de`
    amortizar(importe, adelanto, monto_vigente, *, saldo) -> Decimal
    retener(importe, porcentaje) -> Decimal
    pesos(valor) -> str                           # el común (`cuentas.pesos`): notas y PDF,
                                                  # el negativo con el menos antes del «$»

Las cifras derivadas de la carátula salen de aquí, redondeadas una sola vez con la regla de
cobro (`contratos.centavos`, half-up); el PDF y las páginas solo las leen:

- `porcentaje_acumulado`: el importe acumulado sobre el monto vigente, como el % de cada fila
  (0.00 sin monto vigente).
- `monto_por_vivienda`: el monto vigente entre las viviendas contractuales; None sin viviendas.
- `notas_al_pie`: las de todas las filas, por estimación (las amortizaciones sobrescritas, la
  retención sobrescrita y luego las liberaciones, deducciones y penalizaciones), cada una con
  el número de su estimación, su texto redactado y, si lo tiene, su monto. Sin ninguna, la
  carátula dice `sin_notas`.

- **Importe**: Σ volumen × P.A. de sus conceptos (`cobro.estimaciones`).
- **Amortización**: cada anticipo y el apoyo complementario amortizan, cada uno por su lado,
  (su monto / monto vigente del contrato) × importe, hasta agotar su saldo por amortizar (lo que
  no amortizaron las estimaciones anteriores). Control de obra puede sobrescribirla con motivo;
  la sobrescrita manda, también en los saldos de las siguientes, y la calculada se conserva.
- **Retención**: % del contrato × importe, sobrescribible con motivo igual que la amortización.
  Una **liberación** es una retención negativa con su nota.
- **Líquido a pagar** = importe - amortizaciones - retenciones - deducciones - penalizaciones.
  Sin IVA.

Una estimación emitida usa solo lo que congeló al emitir (`importe`, `retencion_calculada`,
`monto_vigente`, y la `calculada` y el monto de cada adelanto en sus amortizaciones): ni un
anticipo nuevo, ni otro monto del apoyo, ni un convenio cambian su fila (ni su %) ni sus
saldos. Un anticipo o el apoyo con amortización registrada ya no se quitan (`cobro.contratos`).
"""

from dataclasses import dataclass
from decimal import Decimal

from cobro import contratos, estimaciones
from cobro.models import (
    AmortizacionDeLaEstimacion,
    Anticipo,
    Contrato,
    EstimacionAlCliente,
    RenglonDeLaCaratula,
    TipoDeRenglon,
)
from cuentas.pesos import pesos

CERO = Decimal("0.00")


def amortizar(importe: Decimal, adelanto: Decimal, monto_vigente: Decimal, *, saldo) -> Decimal:
    """Lo que un adelanto amortiza de un importe: su parte del monto vigente, hasta su saldo."""
    if monto_vigente <= 0 or saldo <= 0:
        return CERO
    return min(contratos.centavos(adelanto * importe / monto_vigente), contratos.centavos(saldo))


def retener(importe: Decimal, porcentaje: Decimal) -> Decimal:
    return contratos.centavos(importe * porcentaje / 100)


SIN_NOTAS = "Sin liberaciones, deducciones, penalizaciones ni sobrescrituras."


@dataclass(frozen=True)
class NotaAlPie:
    """Una nota al pie de la carátula: el número de su estimación, su texto ya redactado y, si
    lo tiene, su monto. `redactada` es como la dicen el PDF y las páginas, antes del monto."""

    numero: int
    texto: str
    monto: Decimal | None = None

    @property
    def redactada(self) -> str:
        return f"Estimación {self.numero} · {self.texto}"

    @property
    def monto_en_pesos(self) -> str | None:
        return None if self.monto is None else pesos(self.monto)


@dataclass(frozen=True)
class Adelanto:
    """Un anticipo o, sin anticipo, el apoyo complementario."""

    anticipo: Anticipo | None
    monto: Decimal

    @property
    def nombre(self) -> str:
        return f"Anticipo {self.anticipo.numero}" if self.anticipo else "Apoyo complementario"


@dataclass(frozen=True)
class Amortizacion:
    adelanto: Adelanto
    calculada: Decimal
    sobrescrita: Decimal | None
    motivo: str

    @property
    def aplicada(self) -> Decimal:
        return self.calculada if self.sobrescrita is None else self.sobrescrita


@dataclass(frozen=True)
class Retencion:
    calculada: Decimal
    sobrescrita: Decimal | None
    motivo: str

    @property
    def aplicada(self) -> Decimal:
        return self.calculada if self.sobrescrita is None else self.sobrescrita


@dataclass(frozen=True)
class Nota:
    """Una liberación (con monto negativo: es retención), deducción o penalización."""

    renglon: RenglonDeLaCaratula

    @property
    def tipo(self) -> str:
        return self.renglon.tipo

    @property
    def texto(self) -> str:
        return self.renglon.texto

    @property
    def monto(self) -> Decimal:
        if self.renglon.tipo == TipoDeRenglon.LIBERACION:
            return -self.renglon.monto
        return self.renglon.monto

    @property
    def nombre(self) -> str:
        return self.renglon.get_tipo_display()


@dataclass(frozen=True)
class Fila:
    estimacion: EstimacionAlCliente
    importe: Decimal
    porcentaje: Decimal  # avance financiero: importe / monto vigente
    amortizaciones: list[Amortizacion]
    retencion: Retencion
    notas: list[Nota]

    @property
    def amortizacion_de_anticipos(self) -> Decimal:
        return sum((a.aplicada for a in self.amortizaciones if a.adelanto.anticipo), CERO)

    @property
    def amortizacion_del_apoyo(self) -> Decimal:
        return sum((a.aplicada for a in self.amortizaciones if not a.adelanto.anticipo), CERO)

    def _de(self, tipo) -> list[Nota]:
        return [n for n in self.notas if n.tipo == tipo]

    @property
    def liberaciones(self) -> list[Nota]:
        return self._de(TipoDeRenglon.LIBERACION)

    @property
    def retenciones(self) -> Decimal:
        """La retención aplicada menos las liberaciones."""
        return self.retencion.aplicada + sum((n.monto for n in self.liberaciones), CERO)

    @property
    def deducciones(self) -> Decimal:
        return sum((n.monto for n in self._de(TipoDeRenglon.DEDUCCION)), CERO)

    @property
    def penalizaciones(self) -> Decimal:
        return sum((n.monto for n in self._de(TipoDeRenglon.PENALIZACION)), CERO)

    @property
    def total_de_descuentos(self) -> Decimal:
        return (
            self.amortizacion_de_anticipos
            + self.amortizacion_del_apoyo
            + self.retenciones
            + self.deducciones
            + self.penalizaciones
        )

    @property
    def liquido(self) -> Decimal:
        return self.importe - self.total_de_descuentos


@dataclass(frozen=True)
class Caratula:
    contrato: Contrato
    monto_vigente: Decimal
    adelantos: list[Adelanto]
    filas: list[Fila]  # las emitidas anteriores y la estimación, por número

    @property
    def actual(self) -> Fila:
        return self.filas[-1]

    def _suma(self, que) -> Decimal:
        return sum((que(f) for f in self.filas), CERO)

    @property
    def importe_acumulado(self) -> Decimal:
        return self._suma(lambda f: f.importe)

    @property
    def porcentaje_acumulado(self) -> Decimal:
        """El avance financiero acumulado, con la regla de cada fila."""
        return _porcentaje(self.importe_acumulado, self.monto_vigente)

    @property
    def monto_por_vivienda(self) -> Decimal | None:
        """El monto vigente entre las viviendas contractuales; None sin viviendas."""
        if not self.contrato.viviendas:
            return None
        return contratos.centavos(self.monto_vigente / self.contrato.viviendas)

    @property
    def liquido_acumulado(self) -> Decimal:
        return self._suma(lambda f: f.liquido)

    @property
    def notas_al_pie(self) -> list[NotaAlPie]:
        """Las de todas las filas, por estimación: las amortizaciones sobrescritas, la retención
        sobrescrita y luego las liberaciones, deducciones y penalizaciones."""
        notas = []
        for fila in self.filas:
            numero = fila.estimacion.numero
            for a in fila.amortizaciones:
                if a.sobrescrita is not None:
                    notas.append(
                        NotaAlPie(
                            numero,
                            f"amortización del {a.adelanto.nombre.lower()}: {pesos(a.aplicada)} "
                            f"en lugar de {pesos(a.calculada)} calculados. {a.motivo}",
                        )
                    )
            retencion = fila.retencion
            if retencion.sobrescrita is not None:
                notas.append(
                    NotaAlPie(
                        numero,
                        f"retención: {pesos(retencion.aplicada)} en lugar de "
                        f"{pesos(retencion.calculada)} calculados. {retencion.motivo}",
                    )
                )
            notas += [NotaAlPie(numero, f"{n.nombre}: {n.texto}", n.monto) for n in fila.notas]
        return notas

    @property
    def sin_notas(self) -> str:
        """Lo que dice la carátula en lugar de las notas al pie, cuando no tiene ninguna."""
        return SIN_NOTAS

    @property
    def saldo_por_ejercer(self) -> Decimal:
        return self.monto_vigente - self.importe_acumulado

    @property
    def saldo_por_amortizar(self) -> Decimal:
        """De los anticipos."""
        anticipos = sum((a.monto for a in self.adelantos if a.anticipo), CERO)
        return anticipos - self._suma(lambda f: f.amortizacion_de_anticipos)

    @property
    def saldo_del_apoyo(self) -> Decimal | None:
        apoyo = next((a.monto for a in self.adelantos if not a.anticipo), None)
        if apoyo is None:
            return None
        return apoyo - self._suma(lambda f: f.amortizacion_del_apoyo)


def de(estimacion: EstimacionAlCliente, contenido=None) -> Caratula:
    """La carátula hasta `estimacion` (que puede ser el borrador): las emitidas anteriores y
    ella, con sus montos y los saldos que dejan.

    Las filas emitidas (y la carátula de una emitida, con sus saldos) usan solo lo que se
    registró al emitirlas: nada posterior las cambia (un anticipo nuevo, otro monto del apoyo,
    un convenio que cambia el monto vigente). La fila del borrador se calcula con los adelantos
    y el monto vigente de hoy."""
    contrato = estimacion.contrato
    monto_vigente = contratos.monto_vigente(contrato)
    previas = estimaciones.anteriores(estimacion)
    todas = [*previas, estimacion]
    registradas = {
        (a.estimacion_id, a.anticipo_id): a
        for a in AmortizacionDeLaEstimacion.objects.filter(estimacion__in=todas)
    }
    adelantos = _adelantos(contrato)
    if not estimacion.es_borrador:
        # Los adelantos que había al emitirla, con el monto que tenían.
        adelantos = [
            Adelanto(a.anticipo, registrada.monto_del_adelanto)
            for a in adelantos
            if (registrada := registradas.get((estimacion.pk, _clave(a)))) is not None
            and registrada.monto_del_adelanto is not None
        ]
    notas: dict[int, list[Nota]] = {e.pk: [] for e in todas}
    for renglon in RenglonDeLaCaratula.objects.filter(estimacion__in=todas):
        notas[renglon.estimacion_id].append(Nota(renglon))

    saldos = {_clave(a): a.monto for a in adelantos}
    filas = []
    for una in todas:
        congelada = not una.es_borrador
        importe = una.importe if congelada else (contenido or estimaciones.de(una)).importe
        amortizaciones = []
        for adelanto in adelantos:
            registrada = registradas.get((una.pk, _clave(adelanto)))
            if congelada:
                # Sin registro: el adelanto llegó después de emitirla y en ella no amortiza.
                calculada = registrada.calculada if registrada is not None else CERO
            else:
                calculada = amortizar(
                    importe, adelanto.monto, monto_vigente, saldo=saldos[_clave(adelanto)]
                )
            amortizacion = Amortizacion(
                adelanto,
                calculada,
                registrada.sobrescrita if registrada else None,
                registrada.motivo if registrada else "",
            )
            saldos[_clave(adelanto)] -= amortizacion.aplicada
            amortizaciones.append(amortizacion)
        retencion = Retencion(
            una.retencion_calculada if congelada else retener(importe, contrato.retencion),
            una.retencion_sobrescrita,
            una.motivo_de_la_retencion,
        )
        # Cada fila emitida, con el monto vigente que tenía el contrato al emitirla.
        porcentaje = _porcentaje(importe, una.monto_vigente if congelada else monto_vigente)
        filas.append(Fila(una, importe, porcentaje, amortizaciones, retencion, notas[una.pk]))
    if not estimacion.es_borrador:
        monto_vigente = estimacion.monto_vigente
    return Caratula(contrato, monto_vigente, adelantos, filas)


def _porcentaje(importe: Decimal, monto_vigente: Decimal) -> Decimal:
    if not monto_vigente:
        return CERO
    return contratos.centavos(importe * 100 / monto_vigente)


def _adelantos(contrato: Contrato) -> list[Adelanto]:
    """Los de hoy: los anticipos y, al final, el apoyo complementario."""
    adelantos = [Adelanto(a, a.monto) for a in Anticipo.objects.filter(contrato=contrato)]
    if contrato.apoyo_complementario is not None:
        adelantos.append(Adelanto(None, contrato.apoyo_complementario))
    return adelantos


def _clave(adelanto: Adelanto) -> int | None:
    return adelanto.anticipo.pk if adelanto.anticipo else None
