"""Formulario de recepción (aparte de `compras.forms` para no chocar con otros tickets)."""

from dataclasses import dataclass
from decimal import Decimal

from django import forms

from almacen import topes
from almacen.cifras import cifra
from compras import recepciones
from compras.insumo_del_pedido import InsumoDelPedido, insumos_del_pedido
from compras.models import RenglonDePedido
from cuentas import doble_envio

CERO = Decimal(0)


def _por_recibir(renglones: list["RenglonPorRecibir"]) -> list["RenglonPorRecibir"]:
    """Los renglones con algo por recibir."""
    return [r for r in renglones if r.falta > 0]


def _lo_que_se_escribio(insumo: InsumoDelPedido, llego: Decimal, falta: Decimal) -> str:
    """«Escribiste 300 rollo 100 m = 30,000 m; faltaban 4.»"""
    escrito = topes.del_documento(insumo.renglones[0], llego)
    en_opus = "" if escrito.es_de_opus else f" = {cifra(escrito.en_opus)} {escrito.de_opus}"
    if falta:
        faltaba = f"{'faltaba' if falta == 1 else 'faltaban'} {cifra(falta)}"
    else:
        faltaba = "ya no faltaba nada"
    return f"Escribiste {cifra(llego)} {escrito.nombre}{en_opus}; {faltaba}."


@dataclass(frozen=True)
class RenglonPorRecibir:
    """Un renglón del insumo, para el detalle: lo pedido (lo comprometido), lo recibido y lo
    que falta, en la unidad del pedido."""

    renglon: RenglonDePedido
    pedido: Decimal
    recibido: Decimal
    falta: Decimal


@dataclass(frozen=True)
class LoDeMas:
    """Un insumo del que se escribió más de lo que falta, con la casilla que lo confirma: su
    `nombre` en el formulario y su `valor`, la cantidad escrita, así que cambiarla pide confirmar
    otra vez. `enfocada`: la primera por confirmar, donde se abre la pantalla que regresa."""

    nombre: str
    valor: str
    confirmado: bool
    enfocada: bool


@dataclass(frozen=True)
class InsumoPorRecibir:
    """Un insumo del pedido en Recibir: su campo, sus renglones en el orden del reparto y, en
    los de requisición, su casilla «Llegó directo al frente» (None en los de la bolsa).

    pedido, recibido, falta   # las sumas de sus renglones
    por_recibir               # lo que falta como `almacen.topes.EnUnidad`: el máx del campo
    de_mas                    # LoDeMas, si lo enviado pasa de lo que falta
    """

    insumo: InsumoDelPedido
    campo: forms.BoundField
    renglones: list[RenglonPorRecibir]
    directo: forms.BoundField | None
    de_mas: LoDeMas | None = None

    @property
    def directo_a(self) -> str | None:
        """A qué lote y concepto llega directo si no hay duda: su único renglón por recibir."""
        por_recibir = _por_recibir(self.renglones)
        if len(por_recibir) != 1:
            return None
        return por_recibir[0].renglon.renglon_de_requisicion.cargado_a

    @property
    def renglon(self) -> RenglonDePedido:
        """El primero: todos comparten unidad y factor."""
        return self.insumo.renglones[0]

    @property
    def pedido(self) -> Decimal:
        return sum((r.pedido for r in self.renglones), CERO)

    @property
    def recibido(self) -> Decimal:
        return sum((r.recibido for r in self.renglones), CERO)

    @property
    def falta(self) -> Decimal:
        return sum((r.falta for r in self.renglones), CERO)

    @property
    def por_recibir(self) -> topes.EnUnidad:
        return topes.del_documento(self.renglon, self.falta)


class FormularioDeRecepcion(doble_envio.ConToken):
    """Cuánto llegó de cada insumo del pedido (`cantidad-<clave>`, la de
    `InsumoDelPedido.clave`, en su unidad; vacío = nada), si llegó directo al frente cada
    insumo de requisición (`directo-<clave>`), si así llegó lo que pasa de lo que falta
    (`de-mas-<clave>`, la cantidad que se confirma), el número de remisión, una nota si llegó algo
    distinto y la ficha de la foto ya subida al bucket (`foto`, la llena static/js/remision.js).
    Lleva el token del registro común (`cuentas.doble_envio.ConToken`), nuevo cada vez que se
    abre: repetir el envío (doble toque, reenvío del celular, «Atrás») no registra otra recepción.
    La ficha de la foto no hace de token.

    La cantidad de un insumo se acredita en orden (`recepciones.repartir`) entre sus renglones
    con algo por recibir; lo de más, al último. Con la casilla, todo lo que el reparto
    acredita del insumo llega directo al frente, y solo vale si no hay duda del lote: le queda un
    solo renglón por recibir, o llega justo lo que falta.

    Más de lo que falta se recibe, pero se confirma antes en la misma pantalla: el error del campo
    dice lo escrito en la unidad del pedido y en la de Opus, y lo que faltaba."""

    foto = forms.CharField(
        widget=forms.HiddenInput,
        error_messages={"required": "Falta la foto de la remisión: tómala antes de guardar."},
    )
    remision = forms.CharField(max_length=60, required=False, label="Número de remisión")
    nota = forms.CharField(
        required=False,
        label="¿Llegó algo distinto? (opcional)",
        help_text="Otra marca, otra medida, dañado… Le llega un aviso a compras.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, renglones: list[tuple[RenglonDePedido, Decimal]], **kwargs):
        """`renglones`: los del pedido, cada uno con lo recibido (`recepciones.recibido`); traen
        cargado lo que pide `insumos_del_pedido`."""
        super().__init__(*args, **kwargs)
        self._recibido = {renglon.pk: recibido for renglon, recibido in renglones}
        self._falta = recepciones.por_recibir([r for r, _ in renglones], self._recibido)
        self._insumos = insumos_del_pedido(renglon for renglon, _ in renglones)
        self._de_mas: dict[str, LoDeMas] = {}  # lo llena `clean`, por la clave del insumo
        for insumo in self._insumos:
            llego = f"Llegó ({insumo.unidad})"
            self.fields[f"cantidad-{insumo.clave}"] = forms.DecimalField(
                required=False,
                min_value=Decimal(0),
                max_digits=24,
                decimal_places=10,
                label=llego,
                widget=forms.NumberInput(
                    attrs={
                        "inputmode": "decimal",
                        "step": "any",
                        "aria-label": f"{llego}: {insumo.descripcion}",
                    }
                ),
            )
            if not insumo.es_de_la_bolsa:
                self.fields[f"directo-{insumo.clave}"] = forms.BooleanField(
                    required=False, label="Llegó directo al frente"
                )

    def insumos(self) -> list[InsumoPorRecibir]:
        """Para la plantilla, en el orden de `insumos_del_pedido`."""
        return [
            InsumoPorRecibir(
                insumo=insumo,
                campo=self[f"cantidad-{insumo.clave}"],
                renglones=[self._por_recibir(renglon) for renglon in insumo.renglones],
                directo=self[f"directo-{insumo.clave}"]
                if f"directo-{insumo.clave}" in self.fields
                else None,
                de_mas=self._de_mas.get(insumo.clave),
            )
            for insumo in self._insumos
        ]

    def clean(self):
        datos = super().clean()
        self._confirmar_los_directos(datos)
        self._confirmar_lo_de_mas(datos)
        return datos

    def _confirmar_lo_de_mas(self, datos) -> None:
        """Lo que pasa de lo que falta pide su casilla, con la cantidad que se escribió."""
        for insumo in self._insumos:
            llego = datos.get(f"cantidad-{insumo.clave}")
            falta = sum((self._por_recibir(r).falta for r in insumo.renglones), CERO)
            if not llego or llego <= falta:
                continue
            nombre, valor = f"de-mas-{insumo.clave}", str(llego)
            confirmado = self.data.get(nombre) == valor
            enfocada = not confirmado and all(otro.confirmado for otro in self._de_mas.values())
            self._de_mas[insumo.clave] = LoDeMas(nombre, valor, confirmado, enfocada)
            if not confirmado:
                self.add_error(
                    f"cantidad-{insumo.clave}", _lo_que_se_escribio(insumo, llego, falta)
                )

    def _confirmar_los_directos(self, datos) -> None:
        """La casilla de un insumo solo vale con un solo renglón por recibir o si llega justo lo
        que falta: si no, el reparto acreditaría a un lote que no es el que lo recibió. Sin
        renglones por recibir no vale ninguna de las dos: lo de más iría al último sin saber si es
        el suyo."""
        for insumo in self._insumos:
            llego = datos.get(f"cantidad-{insumo.clave}")
            if not llego or not datos.get(f"directo-{insumo.clave}"):
                continue
            por_recibir = _por_recibir([self._por_recibir(r) for r in insumo.renglones])
            if len(por_recibir) == 1 or llego == sum((r.falta for r in por_recibir), CERO):
                continue
            motivo = (
                "tiene más de un lote o partida por recibir y lo que llegó no es justo lo que falta"
                if por_recibir
                else "ya no tiene nada por recibir"
            )
            self.add_error(
                f"directo-{insumo.clave}",
                f"«{insumo.descripcion}» {motivo}: recíbelo al almacén y dale salida a su lote "
                "desde Salidas.",
            )

    def directos(self) -> set[RenglonDePedido]:
        """Los renglones que llegan directo al frente (tras `is_valid`): todos los de los
        insumos con la casilla marcada (`recepciones.recibir` toma los que llevan algo)."""
        return {
            renglon
            for insumo in self._insumos
            if self.cleaned_data.get(f"directo-{insumo.clave}")
            for renglon in insumo.renglones
        }

    def cantidades(self) -> dict[RenglonDePedido, Decimal]:
        """Lo que llegó de cada renglón (tras `is_valid`): la cantidad de cada insumo repartida en
        orden entre sus renglones con algo por recibir (`recepciones.repartir`). Si ninguno tiene,
        toda va al último."""
        acreditado = {}
        for insumo in self._insumos:
            llego = self.cleaned_data.get(f"cantidad-{insumo.clave}")
            if not llego:
                continue
            faltan = [(r, self._por_recibir(r).falta) for r in insumo.renglones]
            acreditado |= recepciones.repartir(faltan, llego)
        return acreditado

    def _por_recibir(self, renglon: RenglonDePedido) -> RenglonPorRecibir:
        return RenglonPorRecibir(
            renglon, renglon.comprometida, self._recibido[renglon.pk], self._falta[renglon.pk]
        )
