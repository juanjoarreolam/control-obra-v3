"""Los formularios de Pagos."""

from decimal import Decimal

from django import forms

from compras.models import RenglonDeTransferencia
from cuentas import doble_envio
from cuentas.campos import CampoDeFecha
from cuentas.lo_mostrado import ConLoMostrado
from cuentas.pesos import CENTAVO, pesos
from obras.models import Obra
from pagos import registrar_pago
from pagos.models import GastoIndirecto

_MONTO = GastoIndirecto._meta.get_field("monto")
_DEL_RENGLON = RenglonDeTransferencia._meta.get_field("monto")
# Un pago va en pesos y centavos: los enteros que caben en su columna, con dos decimales.
_DECIMALES = 2
_DIGITOS = _DEL_RENGLON.max_digits - _DEL_RENGLON.decimal_places + _DECIMALES


def _campo_de_monto(etiqueta: str, marca: str, **opciones) -> forms.DecimalField:
    """El campo de un monto de «Registrar pago», con la `marca` por la que lo sigue la suma en
    vivo (`static/js/suma-del-pago.js`)."""
    return forms.DecimalField(
        label=etiqueta,
        min_value=CENTAVO,
        max_digits=_DIGITOS,
        decimal_places=_DECIMALES,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01", marca: ""}),
        **opciones,
    )


class _Marcados(forms.MultipleChoiceField):
    """Las claves de los documentos marcados: las de la lista y cualquier otra bien escrita, la
    de un documento que salió de la lista entre abrir y enviar (lo desligaron, lo cancelaron, ya
    no tiene saldo) o que ya no se puede pagar (espera autorización), para que el registro diga por
    qué ya no se paga."""

    def valid_value(self, value) -> bool:
        return super().valid_value(value) or registrar_pago.bien_escrita(value)


class FormularioDePago(doble_envio.ConToken):
    """Un pago a un proveedor (spec #172): la transferencia (su fecha, su referencia y su monto con
    IVA) y, por cada documento de lo que se le debe (`pagos.registrar_pago.Documento`), su casilla
    en `documento` (marcada, la nombra por su clave) y su monto en `monto-<clave>`. Con los
    documentos marcados en la dirección, llega con ellos marcados y, a quien ve costos, con lo que
    se puede pagar ya de cada uno propuesto. El que hoy no se puede pagar (`Documento.se_paga`) no
    tiene casilla ni campo. `filas` da cada documento con los suyos, en el orden de la lista. Lleva
    el token del registro común (`cuentas.doble_envio.ConToken`, ADR 0032).

    Enviado, `renglones` da cada documento marcado con su monto, también el de uno que ya no está
    en la lista (su monto se lee de lo enviado: no tiene campo). Lo que el monto de cada marcado
    debe ser, y si los renglones suman el de la transferencia, lo dice el registro del pago
    (`compras.pagos.registrar_transferencia`); `rechazar` pone su rechazo junto al renglón del
    documento, si está en la lista."""

    fecha = CampoDeFecha(label="Fecha del pago")
    referencia = forms.CharField(
        max_length=100, help_text="De la transferencia o el cheque.", label="Referencia"
    )
    monto = _campo_de_monto(
        "Monto con IVA", "data-monto-de-la-transferencia", help_text="El de la transferencia."
    )
    documento = _Marcados(
        required=False, widget=forms.CheckboxSelectMultiple, label="Lo que se paga"
    )

    def __init__(self, *args, documentos, hoy, **kwargs):
        super().__init__(*args, **kwargs)
        self.documentos = documentos
        self.se_pagan = [d for d in documentos if d.se_paga]
        self.fields["documento"].choices = [(d.clave, d.folio) for d in self.se_pagan]
        self.initial.setdefault("fecha", hoy)
        self.initial.setdefault("documento", [d.clave for d in self.se_pagan if d.marcado])
        for d in self.se_pagan:
            nombre = self.nombre_del_monto(d)
            self.fields[nombre] = _campo_de_monto(
                f"Monto de {d.folio}" if d.factura else f"Monto por facturar de {d.folio}",
                "data-monto-del-documento",
                required=False,
            )
            self.initial.setdefault(nombre, d.propuesto)

    @staticmethod
    def nombre_del_monto(documento) -> str:
        return _monto_de(documento.clave)

    def renglones(self) -> list[tuple[str, Decimal | None]]:
        """Tras validar: cada documento marcado, por su clave y una sola vez, con su monto; None si
        no se escribió o no se lee."""
        return [
            (clave, self._monto(clave)) for clave in dict.fromkeys(self.cleaned_data["documento"])
        ]

    def suma(self) -> Decimal:
        """Enviado, la suma de los montos de los marcados de la lista, como llegaron (lo que se
        lee); sin enviar, la de lo propuesto a los marcados."""
        if not self.is_bound:
            return sum((d.propuesto or Decimal(0) for d in self.se_pagan if d.marcado), Decimal(0))
        marcados = set(self.data.getlist("documento"))
        return sum(
            (
                _leido(self.data.get(self.nombre_del_monto(d))) or Decimal(0)
                for d in self.se_pagan
                if d.clave in marcados
            ),
            Decimal(0),
        )

    def rechazar(self, clave: str, porque: str) -> None:
        """El rechazo del registro, junto al monto del documento de `clave` si está en la lista;
        si no, entre los errores generales."""
        nombre = _monto_de(clave)
        self.add_error(nombre if nombre in self.fields else None, porque)

    def _monto(self, clave: str) -> Decimal | None:
        nombre = _monto_de(clave)
        if nombre in self.fields:
            return self.cleaned_data.get(nombre)
        return _leido(self.data.get(nombre))

    def filas(self) -> list[tuple]:
        """Cada documento con su casilla y el campo de su monto; None y None en el que hoy no se
        puede pagar."""
        casillas = dict(zip((d.clave for d in self.se_pagan), list(self["documento"]), strict=True))
        return [
            (d, casillas[d.clave], self[self.nombre_del_monto(d)]) if d.se_paga else (d, None, None)
            for d in self.documentos
        ]


def _monto_de(clave: str) -> str:
    """El nombre del campo del monto del documento de `clave`."""
    return f"monto-{clave}"


def _leido(valor) -> Decimal | None:
    """El monto que llegó en `valor`, como cifra; None si no llegó, no se lee o no cabe en su
    columna. Los decimales de más no se redondean: los rechaza el registro, con su motivo."""
    try:
        return forms.DecimalField(required=False, max_digits=_DIGITOS).clean(valor)
    except forms.ValidationError:
        return None


class FormularioDeFecha(forms.Form):
    """Mover una de las fechas de un documento de lo por pagar: `que` dice cuál."""

    VENCIMIENTO, PROGRAMADA = "vencimiento", "programada"

    que = forms.ChoiceField(
        choices=[(VENCIMIENTO, "Fecha de vencimiento"), (PROGRAMADA, "Fecha programada")],
        widget=forms.HiddenInput,
    )
    fecha = CampoDeFecha()

    def __init__(self, *args, que: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        if que is not None:
            self.initial["que"] = que
            self.fields["fecha"].label = dict(self.fields["que"].choices)[que]


class FormularioDeGasto(forms.Form):
    """Capturar o corregir un gasto indirecto en una de `obras` (las obras donde se puede). Lo
    demás (un monto mayor que cero y a centavos, una fecha que no es futura) lo dice el dominio
    (`pagos.gastos_indirectos`), con sus palabras."""

    obra = forms.ModelChoiceField(queryset=Obra.objects.none())
    concepto = forms.CharField(max_length=GastoIndirecto._meta.get_field("concepto").max_length)
    fecha = CampoDeFecha()
    # Sin decimales fijos: el medio centavo lo rechaza el dominio; el tope es el de la columna.
    monto = forms.DecimalField(
        label="Monto sin IVA",
        max_digits=_MONTO.max_digits,
        max_value=Decimal(10) ** (_MONTO.max_digits - _MONTO.decimal_places) - CENTAVO,
    )

    def __init__(self, *args, obras, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["obra"].queryset = obras


class FormularioDeCorreccionDeGasto(ConLoMostrado, FormularioDeGasto):
    """Corregir un gasto indirecto: el mismo, con lo que mostraba cada campo al abrirlo
    (`cuentas.lo_mostrado`), para guardar solo lo que se cambió."""

    SE_LEE = {"monto": pesos}


class FormularioDeCapturaDeGasto(doble_envio.ConToken, FormularioDeGasto):
    """La captura de un gasto indirecto: el mismo, con el token del registro común
    (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre. Corregir un gasto no lo lleva:
    fija un valor."""
