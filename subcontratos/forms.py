import json
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django import forms

from compras import empresas
from compras.models import TOPE_DE_LOS_DIAS_DE_CREDITO
from compras.pagos import monto_propuesto
from cuentas import doble_envio
from cuentas.campos import CampoDeFecha
from cuentas.models import Contratista
from cuentas.pesos import pesos
from subcontratos import contratos
from subcontratos.caratula import SaldoDeRetencion
from subcontratos.contratos import RetencionDelAlta
from subcontratos.models import LARGO_DEL_NOMBRE_DE_RETENCION, RetencionDelContrato, TipoDeContrato

# El mínimo de un monto mayor que cero. Un `Decimal`: con el flotante 0.01, Decimal("0.01") < 0.01
# y el formulario rechazaría el centavo.
UN_CENTAVO = Decimal("0.01")


def _monto(etiqueta: str, *, requerido: bool = True, **opciones) -> forms.DecimalField:
    return forms.DecimalField(
        label=etiqueta,
        required=requerido,
        max_digits=16,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
        **opciones,
    )


def _porcentaje(etiqueta: str, **opciones) -> forms.DecimalField:
    return forms.DecimalField(
        label=etiqueta,
        max_digits=5,
        decimal_places=2,
        min_value=0,
        max_value=100,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
        **opciones,
    )


def _descripcion() -> forms.CharField:
    return forms.CharField(
        label="Descripción del cambio",
        help_text="La verá dirección al autorizarlo y queda en el historial del contrato.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


def _empresa() -> forms.ModelChoiceField:
    return forms.ModelChoiceField(
        empresas.todas(),
        label="Empresa que le paga",
        empty_label="Elige la empresa",
        help_text="Desde la que contabilidad le paga al contratista.",
    )


def _dias_de_credito() -> forms.IntegerField:
    return forms.IntegerField(
        label="Días de crédito",
        min_value=0,
        max_value=TOPE_DE_LOS_DIAS_DE_CREDITO,
        help_text="0: de contado. Valen para las estimaciones que se autoricen después.",
        widget=forms.NumberInput(attrs={"inputmode": "numeric", "step": "1"}),
    )


class FormularioDeContrato(forms.Form):
    """El alta y los datos del contrato en borrador."""

    tipo = forms.ChoiceField(label="Tipo", choices=TipoDeContrato.choices)
    contratista = forms.ModelChoiceField(
        Contratista.objects.order_by("nombre"), label="Contratista"
    )
    empresa = _empresa()
    dias_de_credito = _dias_de_credito()
    iva = _porcentaje("% de IVA", help_text="El que lleva el contrato; 0 si no lleva.")
    ya_estimado = _monto(
        "Importe ya estimado a la fecha de alta",
        min_value=0,
        initial=0,
        help_text="Solo si el contrato ya iba antes de la app; si no, 0.",
    )
    anticipo_por_amortizar = _monto(
        "Saldo del anticipo por amortizar a la fecha de alta",
        min_value=0,
        initial=0,
        help_text=(
            "Solo si el contrato ya iba antes de la app; los anticipos con fecha hasta el alta se "
            "dan por pagados."
        ),
    )


def proponer_la_empresa(form: FormularioDeContrato) -> None:
    """En el campo de la empresa, la que el alta propone a cada contratista
    (`contratos.empresas_propuestas`): static/js/empresa-del-contratista.js la pone al elegirlo."""
    propuestas = {str(c): e for c, e in contratos.empresas_propuestas().items()}
    form.fields["empresa"].widget.attrs["data-empresas-propuestas"] = json.dumps(propuestas)


class FormularioDeEmpresaYDias(forms.Form):
    """La empresa que le paga al contratista y los días de crédito, en cualquier estado."""

    empresa = _empresa()
    dias_de_credito = _dias_de_credito()


# Las filas de retenciones al contratista que ofrecen el alta y los datos en borrador: las del
# contrato y, hasta tres, vacías; al menos una vacía. El botón «Otra retención» (su nombre,
# `OTRA_RETENCION`) agrega una vacía más cada vez, sin tope: la pantalla vuelve con lo escrito.
FILAS_DE_RETENCIONES = 3
OTRA_RETENCION = "otra_retencion"


class FormularioDeRetencion(forms.Form):
    """Una retención al contratista del alta o de los datos en borrador. La fila vacía no cuenta:
    así se quita una del borrador."""

    nombre = forms.CharField(
        label="Nombre",
        required=False,
        max_length=LARGO_DEL_NOMBRE_DE_RETENCION,
        help_text="Fondo de garantía, vicios ocultos…",
    )
    porcentaje = _porcentaje("% sobre el importe sin IVA", required=False)
    retenido = _monto(
        "Retenido a la fecha de alta",
        requerido=False,
        min_value=0,
        initial=0,
        help_text="Solo si el contrato ya iba antes de la app; si no, 0.",
    )

    def clean(self):
        datos = super().clean()
        nombre, porcentaje = (datos.get("nombre") or "").strip(), datos.get("porcentaje")
        if not nombre and porcentaje is None and not datos.get("retenido"):
            return {}
        if not nombre:
            self.add_error("nombre", "Escribe su nombre.")
        if porcentaje is None and "porcentaje" not in self.errors:
            self.add_error("porcentaje", "Escribe su %; 0 si ya no retiene.")
        return datos


class _FilasDeRetenciones(forms.BaseFormSet):
    @property
    def capturadas(self) -> list[RetencionDelAlta]:
        """Las filas con algo, en su orden, como las reciben el alta y los datos en borrador (lo
        retenido vacío es cero)."""
        return [_del_alta(**f.cleaned_data) for f in self.forms if f.cleaned_data]

    @property
    def escritas(self) -> list[dict]:
        """Lo escrito en cada fila, tal cual: sin revisarlo."""
        return [{campo: fila[campo].value() for campo in fila.fields} for fila in self.forms]


def _del_alta(*, nombre, porcentaje, retenido) -> RetencionDelAlta:
    return RetencionDelAlta(nombre, porcentaje, retenido or Decimal(0))


def pide_otra_retencion(datos) -> bool:
    """Lo enviado es el botón «Otra retención»: ni se revisa ni se guarda."""
    return datos is not None and OTRA_RETENCION in datos


def formulario_de_retenciones(
    datos=None, *, de_hoy: Iterable[RetencionDelAlta] = ()
) -> _FilasDeRetenciones:
    """Las filas de retenciones (`FILAS_DE_RETENCIONES`), con las `de_hoy` primero. Si `datos`
    pide otra retención (`pide_otra_retencion`), las filas no se revisan: traen lo escrito en
    cada una y una vacía más."""
    if pide_otra_retencion(datos):
        return _filas(None, iniciales=_filas(datos).escritas, extra=1)
    iniciales = [
        {"nombre": r.nombre, "porcentaje": r.porcentaje, "retenido": r.retenido} for r in de_hoy
    ]
    return _filas(datos, iniciales=iniciales, extra=max(1, FILAS_DE_RETENCIONES - len(iniciales)))


def _filas(datos, *, iniciales=(), extra: int = 1) -> _FilasDeRetenciones:
    filas = forms.formset_factory(FormularioDeRetencion, formset=_FilasDeRetenciones, extra=extra)
    return filas(datos, initial=list(iniciales) or None, prefix="retenciones")


@dataclass(frozen=True)
class RetencionEnElCambio:
    """Los dos campos de una retención del contrato en `FormularioDeCondiciones`: su % y la casilla
    de quitarla."""

    retencion: RetencionDelContrato
    porcentaje: forms.BoundField
    quitar: forms.BoundField


class FormularioDeCondiciones(forms.Form):
    """El IVA y las retenciones al contratista de un contrato autorizado: se cambian con un cambio
    al contrato. De cada retención del contrato (`retenciones`), su % (con el de hoy) o quitarla;
    y una nueva, con nombre y %, o vacía."""

    iva = _porcentaje("% de IVA")
    nombre_de_la_nueva = forms.CharField(
        label="Nombre",
        required=False,
        max_length=LARGO_DEL_NOMBRE_DE_RETENCION,
        help_text="Fondo de garantía, vicios ocultos… Vacío si no agregas ninguna.",
    )
    porcentaje_de_la_nueva = _porcentaje("% sobre el importe sin IVA", required=False)
    descripcion = _descripcion()

    def __init__(self, *args, retenciones, **kwargs):
        super().__init__(*args, **kwargs)
        self._retenciones = list(retenciones)
        for r in self._retenciones:
            self.fields[f"porcentaje_{r.pk}"] = _porcentaje(
                "% sobre el importe sin IVA", required=False, initial=r.porcentaje
            )
            self.fields[f"quitar_{r.pk}"] = forms.BooleanField(
                label="Quitarla del contrato", required=False
            )

    @property
    def de_cada_retencion(self) -> list[RetencionEnElCambio]:
        """Los campos de cada retención del contrato, en su orden, para pintarlos juntos."""
        return [
            RetencionEnElCambio(r, self[f"porcentaje_{r.pk}"], self[f"quitar_{r.pk}"])
            for r in self._retenciones
        ]

    def clean(self):
        datos = super().clean()
        for r in self._retenciones:
            campo = f"porcentaje_{r.pk}"
            sin_porcentaje = datos.get(campo) is None and campo not in self.errors
            if sin_porcentaje and not datos.get(f"quitar_{r.pk}"):
                self.add_error(campo, "Escribe su %; 0 si ya no retiene.")
        nombre = (datos.get("nombre_de_la_nueva") or "").strip()
        porcentaje = datos.get("porcentaje_de_la_nueva")
        if nombre and porcentaje is None and "porcentaje_de_la_nueva" not in self.errors:
            self.add_error("porcentaje_de_la_nueva", "Escribe su %.")
        if porcentaje is not None and not nombre:
            self.add_error("nombre_de_la_nueva", "Escribe su nombre.")
        return datos

    @property
    def porcentajes(self) -> list[tuple[RetencionDelContrato, Decimal]]:
        """El % que se pide para cada retención que se queda."""
        return [
            (r, self.cleaned_data[f"porcentaje_{r.pk}"])
            for r in self._retenciones
            if not self.cleaned_data[f"quitar_{r.pk}"]
        ]

    @property
    def se_quitan(self) -> list[RetencionDelContrato]:
        return [r for r in self._retenciones if self.cleaned_data[f"quitar_{r.pk}"]]

    @property
    def nueva(self) -> tuple[str, Decimal] | None:
        """El nombre y el % de la retención nueva; None si no se agrega ninguna."""
        nombre = self.cleaned_data["nombre_de_la_nueva"].strip()
        return (nombre, self.cleaned_data["porcentaje_de_la_nueva"]) if nombre else None


class FormularioDeAnticipo(forms.Form):
    monto = _monto("Monto sin IVA", min_value=UN_CENTAVO)
    fecha = CampoDeFecha(label="Fecha")

    def __init__(self, *args, con_descripcion: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if con_descripcion:
            self.fields["descripcion"] = _descripcion()


class FormularioDelRenglon(forms.Form):
    """El precio de la posición en el contrato; los lotes van como casillas aparte."""

    precio = _monto("Precio sin IVA por lote", min_value=UN_CENTAVO)

    def __init__(self, *args, con_descripcion: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if con_descripcion:
            self.fields["descripcion"] = _descripcion()


class FormularioDePeriodo(forms.Form):
    """El periodo del borrador de estimación."""

    inicio = CampoDeFecha(label="Inicio")
    fin = CampoDeFecha(label="Fin")


class FormularioDeDeduccion(forms.Form):
    texto = forms.CharField(
        label="Qué se deduce",
        max_length=200,
        help_text="Material que surtió la constructora, préstamo, multa… Lo verá el contratista.",
    )
    monto = _monto("Monto", min_value=UN_CENTAVO)


# El código del error de un monto negativo en `FormularioDeSobrescritura`: la pantalla lo dice
# con sus palabras.
NEGATIVO = "negativo"


class FormularioDeSobrescritura(forms.Form):
    """La amortización o una retención del borrador: un monto de cero o más con motivo, o vacío
    para volver a la calculada."""

    monto = _monto("Monto", requerido=False, help_text="Vacío: vuelve a la calculada.")
    motivo = forms.CharField(label="Motivo", required=False, max_length=500)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["monto"].validators.append(_cero_o_mas)


class _ConLoPorDevolver(forms.Select):
    """Cada opción, una retención con lo que tiene por devolver, marcada para las pruebas."""

    def create_option(self, *args, **kwargs):
        opcion = super().create_option(*args, **kwargs)
        opcion["attrs"]["data-retencion-por-devolver"] = True
        return opcion


class FormularioDeDevolucion(forms.Form):
    """Una devolución de retención en el borrador: una de las retenciones del contrato y el monto
    sin IVA. Con `saldos` (pk de la retención -> `caratula.SaldoDeRetencion`), la opción de cada
    retención dice lo que tiene por devolver, y `devueltas_de_mas` trae las que se devolvieron
    de más, en el orden de `saldos`: la pantalla lo dice de cada una en una nota junto al
    selector, porque dentro de la opción no cabe en el selector cerrado."""

    retencion = forms.ModelChoiceField(
        RetencionDelContrato.objects.none(),
        label="Retención",
        empty_label=None,
        widget=_ConLoPorDevolver,
        help_text=(
            "Lo por devolver de cada una no cuenta lo que este borrador le retiene: eso se "
            "devuelve ya autorizado."
        ),
    )
    monto = _monto("Monto sin IVA", min_value=UN_CENTAVO)

    def __init__(
        self, *args, contrato, saldos: dict[int, SaldoDeRetencion] | None = None, **kwargs
    ):
        super().__init__(*args, **kwargs)
        campo = self.fields["retencion"]
        campo.queryset = RetencionDelContrato.objects.filter(contrato=contrato)
        self.devueltas_de_mas: list[RetencionDelContrato] = []
        if saldos is not None:
            campo.label_from_instance = lambda r: (
                f"{r.nombre} · {pesos(saldos[r.pk].por_devolver)} por devolver"
            )
            self.devueltas_de_mas = [s.retencion for s in saldos.values() if s.devuelto_de_mas]


def _cero_o_mas(valor) -> None:
    if valor is not None and valor < 0:
        raise forms.ValidationError("Es de cero o más.", code=NEGATIVO)


class FormularioDePagoDelContrato(doble_envio.ConToken):
    """Un pago del anticipo o de una estimación autorizada: su fecha, su monto con IVA, su
    referencia y, si se captura, el folio de su factura, más a qué se paga (`documentos`: los de
    `subcontratos.pagos.cuenta`), escondido: la pantalla lo elige con la liga «Pagar» de cada
    documento, que lo pone en la dirección (`?documento=`), y nombra en el encabezado del registro
    el que lleva escondido (`elegido`). Viene elegido `elegido` (`Documento.valor`) si es uno de
    ellos; si no, el primero que tiene saldo. Con `propone` (quien ve costos), el monto se abre
    con el saldo del elegido (`compras.pagos.monto_propuesto`). Lleva el token del registro común
    (`cuentas.doble_envio.ConToken`), nuevo cada vez que se abre: repetir el envío (doble toque,
    reenvío del celular, «Atrás») no registra otro pago."""

    documento = forms.ChoiceField(label="Qué se paga", widget=forms.HiddenInput)
    fecha = CampoDeFecha(label="Fecha del pago")
    monto = _monto("Monto con IVA", min_value=UN_CENTAVO)
    referencia = forms.CharField(
        max_length=100, help_text="De la transferencia o el cheque.", label="Referencia"
    )
    folio_de_factura = forms.CharField(
        max_length=60, required=False, label="Folio de la factura (opcional)"
    )
    field_order = ["documento"]

    def __init__(self, *args, documentos, elegido: str | None = None, propone: bool, **kwargs):
        super().__init__(*args, **kwargs)
        por_valor = {d.valor: d for d in documentos}
        self._por_valor = por_valor
        self._estimaciones = {v: d.estimacion for v, d in por_valor.items()}
        self.opciones = [(v, d.concepto) for v, d in por_valor.items()]
        self.fields["documento"].choices = self.opciones
        if elegido not in por_valor:
            elegido = next((d.valor for d in documentos if d.saldo > 0), None)
        if elegido is not None:
            self.fields["documento"].initial = elegido
            self.fields["monto"].initial = monto_propuesto(
                por_valor[elegido].saldo, ve_costos=propone
            )

    @property
    def elegido(self):
        """El documento que el registro paga: el que lleva escondido (el que se mandó, si vuelve
        con su error). None si no es ninguno de `documentos`."""
        return self._por_valor.get(str(self["documento"].value()))

    @property
    def datos_del_pago(self) -> dict:
        """Lo que `subcontratos.pagos.registrar` recibe (con `estimacion`: None es el anticipo)."""
        datos = dict(self.cleaned_data)
        datos["estimacion"] = self._estimaciones[datos.pop("documento")]
        return datos
