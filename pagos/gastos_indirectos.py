"""Los gastos indirectos de una obra (spec #36, ADR 0030): lo que contabilidad carga a la bolsa de
indirectos sin pasar por un pedido, ya pagado y sin IVA.

    capturar(quien, obra, concepto, fecha, monto, *, token=None) -> GastoIndirecto
    formulario(obra) -> doble_envio.Formulario    # la captura en esa obra, para el doble envío
    OTRO_GASTO                                    # el resto del mensaje de su segundo envío
    corregir(quien, gasto, concepto, fecha, monto, obra=None, mostrado=None) -> GastoIndirecto
                                                  # obra: a dónde; mostrado: lo de la pantalla
    quitar(quien, gasto)
    de(usuario, obra=None) -> QuerySet[GastoIndirecto]   # los de las obras donde abre Pagos
    GastoRechazado                                        # .porques: para quien lo intentó

Un gasto lleva concepto (sin espacios alrededor), fecha y monto sin IVA. La fecha no puede ser
futura, con el día en la hora de la app; sí puede ser de antes de la fecha de corte de la obra. El
monto es mayor que cero, a centavos. Capturar, corregir y quitar vuelven a preguntar «Registrar
pagos» en la obra del gasto, aquí y no solo en la pantalla, y solo ese permiso: no piden ver
costos, que pide Pagos para entrar (`pagos.acceso`). Cada uno es todo o nada: un rechazo dice todos
sus porqués y no cambia nada.

La captura en pantalla se registra una sola vez (ADR 0032): su formulario lleva el token del
registro común de formularios ya enviados (`cuentas.doble_envio`) y es «la captura del gasto
indirecto» de la obra enviada (`formulario`). `capturar` lo aparta como lo primero de su
transacción, porque capturar no toma ningún candado (ADR 0010): si ese formulario ya capturó su
gasto, lanza `doble_envio.YaSeEnvio` sin capturar otro ni avisar otro rebase; si el token es de
otro formulario (otra pantalla u otra obra), `doble_envio.Caduco`. Un rechazo deshace lo
apartado. Sin token, como la llaman las siembras y las pruebas de la operación, no aparta nada.
No anota: el destino del segundo envío es la obra del formulario. Corregir fija un valor y no
lleva token.

Corregir cambia el concepto, la fecha, el monto y, si se le da otra, la obra (#74), donde también
pide «Registrar pagos», y deja quién y cuándo lo corrigió; quitar lo borra, sin historial. Los
dos toman primero el renglón del gasto: si alguien lo quitó mientras tanto, se rechazan. Con lo que
mostraba la pantalla, corregir escribe solo lo que cambió quien la envía, comparado con el gasto ya
tomado (`cuentas.lo_mostrado`): si otra persona corrigió lo mismo, `Cambiaron` y nada cambia. Si no
cambia nada, el gasto se queda como está, también con quién lo corrigió.

No es por pagar: ni lo por pagar ni el reporte de pagos lo leen. Carga la bolsa de indirectos de
su obra (`pagos.bolsa_de_indirectos`): capturarlo, corregir su monto hacia arriba o pasarlo a otra
obra avisa si deja rebasada la de la obra donde queda; bajarlo, cambiar solo el concepto o la
fecha, quitarlo o sacarlo de una obra, no.
"""

import datetime
from decimal import Decimal

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.fechas import fecha as escrita
from cuentas.lo_mostrado import lo_que_queda
from cuentas.permisos import puede
from cuentas.pesos import CENTAVO
from obras.models import Obra
from pagos import acceso, bolsa_de_indirectos
from pagos.models import GastoIndirecto

_LARGO_DEL_CONCEPTO = GastoIndirecto._meta.get_field("concepto").max_length

# La clase de «el formulario» de la captura en el registro común del doble envío: con la obra
# enviada, es `formulario(obra)`.
_CAPTURA = "gasto indirecto"

# Lo que sigue al inicio común del mensaje del segundo envío (`doble_envio.informar`).
OTRO_GASTO = "no se capturó otro gasto indirecto. Para capturar otro, abre el formulario de nuevo."


class GastoRechazado(Exception):
    """El gasto no se guarda ni se quita; los porqués son para quien lo intentó."""

    def __init__(self, porques: list[str]):
        super().__init__(" ".join(porques))
        self.porques = porques


def de(usuario, obra: Obra | None = None) -> QuerySet[GastoIndirecto]:
    """Los gastos de las obras donde `usuario` abre Pagos (`acceso.PAGOS`), o solo los de `obra`
    si la abre: por obra y, en cada una, por fecha."""
    gastos = GastoIndirecto.objects.filter(obra__in=acceso.PAGOS.obras_donde_abre(usuario))
    if obra is not None:
        gastos = gastos.filter(obra=obra)
    return gastos.select_related("obra", "capturado_por").order_by(
        "obra__nombre", "obra", "fecha", "pk"
    )


@transaction.atomic
def capturar(
    quien,
    obra: Obra,
    concepto: str,
    fecha: datetime.date,
    monto: Decimal,
    *,
    token=None,
) -> GastoIndirecto:
    """Con el `token` de su formulario, lo aparta antes que nada (`doble_envio.apartar`):
    `doble_envio.YaSeEnvio` si ese formulario ya capturó, `doble_envio.Caduco` si es de otro."""
    doble_envio.apartar(token, formulario(obra), quien)
    if not puede(quien, Accion.REGISTRAR_PAGOS, obra):
        raise GastoRechazado([f"No puedes capturar gastos indirectos en {obra}."])
    concepto = _exigir(concepto, fecha, monto)
    gasto = GastoIndirecto.objects.create(
        obra=obra, concepto=concepto, fecha=fecha, monto=monto, capturado_por=quien
    )
    _avisar_si_rebasa(quien, gasto)
    return gasto


def formulario(obra: Obra) -> doble_envio.Formulario:
    """La captura de un gasto indirecto en `obra`, como formulario del registro común del doble
    envío."""
    return doble_envio.Formulario(_CAPTURA, obra.pk)


@transaction.atomic
def corregir(
    quien,
    gasto: GastoIndirecto,
    concepto: str,
    fecha: datetime.date,
    monto: Decimal,
    obra: Obra | None = None,
    mostrado: dict | None = None,
) -> GastoIndirecto:
    """Sin `obra`, o con la suya, el gasto se queda en su obra."""
    gasto = _tomar(quien, gasto)
    antes = gasto.monto
    ahora = {campo: getattr(gasto, campo) for campo in ("concepto", "fecha", "monto", "obra")}
    enviado = {"concepto": concepto, "fecha": fecha, "monto": monto, "obra": obra or gasto.obra}
    queda = lo_que_queda(mostrado, enviado, ahora)
    if queda == ahora:
        return gasto
    concepto, fecha, monto, obra = queda["concepto"], queda["fecha"], queda["monto"], queda["obra"]
    se_mueve = obra != gasto.obra
    porques = []
    if se_mueve and not puede(quien, Accion.REGISTRAR_PAGOS, obra):
        porques.append(f"No puedes pasar gastos indirectos a {obra}.")
    gasto.concepto = _exigir(concepto, fecha, monto, porques)
    if se_mueve:
        gasto.obra = obra
    gasto.fecha, gasto.monto, gasto.capturado_por = fecha, monto, quien
    gasto.save()
    if se_mueve or monto > antes:
        _avisar_si_rebasa(quien, gasto)
    return gasto


@transaction.atomic
def quitar(quien, gasto: GastoIndirecto) -> None:
    _tomar(quien, gasto).delete()


def _avisar_si_rebasa(quien, gasto: GastoIndirecto) -> None:
    bolsa_de_indirectos.avisar_si_rebasa(
        quien, gasto.obra, por=f"el gasto indirecto «{gasto.concepto}»"
    )


def _tomar(quien, gasto: GastoIndirecto) -> GastoIndirecto:
    """El gasto como está ahora, con su renglón tomado, si `quien` registra pagos en su obra."""
    tomado = GastoIndirecto.objects.select_for_update(of=("self",)).filter(pk=gasto.pk).first()
    if tomado is None:
        raise GastoRechazado(
            [f"El gasto indirecto «{gasto.concepto}» ya no existe: alguien lo quitó."]
        )
    if not puede(quien, Accion.REGISTRAR_PAGOS, tomado.obra):
        raise GastoRechazado(
            [f"No puedes corregir ni quitar los gastos indirectos de {tomado.obra}."]
        )
    return tomado


def _exigir(
    concepto: str, fecha: datetime.date, monto: Decimal, porques: list[str] | None = None
) -> str:
    """El concepto sin espacios alrededor, si el gasto se puede guardar así; si no,
    `GastoRechazado` con todos los porqués, empezando por los que ya trae `porques`."""
    concepto = concepto.strip()
    porques = list(porques or [])
    if not concepto:
        porques.append("Escribe el concepto del gasto indirecto.")
    elif len(concepto) > _LARGO_DEL_CONCEPTO:
        porques.append(f"El concepto va en {_LARGO_DEL_CONCEPTO} caracteres a lo más.")
    if fecha > timezone.localdate():
        porques.append(
            f"El {escrita(fecha)} aún no llega: el gasto indirecto se captura ya pagado."
        )
    if monto <= 0:
        porques.append("El monto del gasto indirecto debe ser mayor que cero.")
    if monto != monto.quantize(CENTAVO):
        porques.append("El monto del gasto indirecto va a centavos: con dos decimales a lo más.")
    if porques:
        raise GastoRechazado(porques)
    return concepto
