"""Lo facturado de más de un pedido: lo que sus facturas cobran por encima de lo pedido, cuando lo
facturado rebasa el umbral de autorización de su obra. Lo que pasa de lo pedido no se paga: espera a
quien autoriza pedidos en esa obra.

    por_autorizar(pedido) -> PorPagar | None       # la lectura, si algo espera hoy; None si nada
    autores(pedido, lectura) -> set[int]           # quienes no lo autorizan, salvo dirección
    puede_autorizar(quien, pedido, lectura) -> bool
    quienes_autorizan(pedido, lectura, *, excepto=None) -> [usuario]  # a quienes se les avisa
    autorizar(quien, pedido, huella_vista)         # FacturadoDeMasRechazado si no
    huella(lectura) -> str                         # de lo que se vio esperar, con clave
    diferencias(pedido, lectura, *, ve_costos) -> {factura_pk: [str]}  # en qué difiere cada una
                                                   # de las que esperan de lo pedido

**La regla** (la cuenta es de `compras.por_pagar`, que la lee con lo por pagar). Con T, lo que sigue
pedido (`Pedido.total`, con su IVA y su ajuste), y F, lo facturado (`cuadre.Cuadre.facturado`: lo
que consumen sus facturas que cuentan menos lo que consumen sus egresos que restan), solo hay
facturado de más si F rebasa el umbral de hoy de la obra y rebasa T; F igual al umbral no rebasa.
Lo pedido se llena con las facturas, de la más antigua a la más nueva (fecha de emisión, subida y
pk), con su consumo neto (sin lo que les consumen los egresos que las acreditan, repartido como lo
que cobran), y la parte de más de cada una es lo que de su consumo neto cae fuera de lo pedido, a
lo más lo que cobra. Espera, de cada una, lo que pase de lo que ya se le autorizó y sigue valiendo
(`Comprobante.de_mas_autorizado`); en total, a lo más lo por pagar. Si eso suma `cuadre.UN_PESO` o
menos, no espera nada; si pasa, espera completo. Lo facturado se compara con su IVA real y solo con
lo de ese pedido: no se suman los pedidos recientes al proveedor (ADR 0036).

Es una lectura: se recalcula si cambia el umbral, se liga o desliga una factura, llega un egreso,
se cierra con faltante o se devuelve al proveedor. Lo que se le debe al proveedor no cambia (lo por
pagar, el saldo y lo a favor se ven completos); lo que se puede pagar ya sí, y son los dos topes de
un pago (`compras.pagos`, ADR 0029): de cada factura, su saldo menos lo que de ella espera
(`Documento.pagable`), y de todo el pedido, su saldo menos lo que espera (`PorPagar.pagable`).
Eso es también lo que se propone. Lo programado no se toca y lo pagado no se reclama.

**Autorizar** lo hace quien tiene «Autorizar pedidos sobre el umbral de la obra» en la obra, salvo
quien creó el pedido y quien ligó cualquiera de sus facturas ligadas, cuente o no (no solo las que
esperan: una factura de fecha anterior deja marcada a otra, y la que sustituye a una ligada se liga
sola, a nombre de quien la subió, en lugar de la que alguien ligó, aunque solo si con ella nada
esperaría: `compras.facturas`); dirección siempre puede. Cuando ligar deja algo en espera, se les
avisa a quienes lo autorizan (`quienes_autorizan`), no a todos los que tienen el permiso. Guarda
en cada factura que cuenta su parte de más completa de ese momento, quién, cuándo y con qué facturas
(`de_mas_autorizado_con`: las que contaban): si después baja lo pedido o llega otra factura, lo
nuevo vuelve a esperar. **Lo autorizado se acaba si una de esas facturas se va**: si se desliga, el
SAT la cancela o deja de encontrarla, o la sustituyen, lo que quede de más en el pedido vuelve a
esperar completo, aunque lo de más esté en otra. Se compara al leer lo por pagar
(`por_pagar._autorizado`), sin escribir en las demás filas: si la misma factura vuelve a contar, el
pedido es otra vez el que se autorizó, y lo autorizado de las otras vuelve a valer. Un egreso no lo
acaba. Desligar la factura (también al cancelar su pedido) borra lo suyo, que no revive al ligarla
otra vez, y una sustituta no lo hereda. No hay rechazo ni motivo: lo no autorizado no se paga, y la
salida es desligar la factura. El formulario lleva la huella de lo que se vio esperar,
con clave y sin cifras legibles (la recibe también quien no ve costos): si al enviar ya es otra, no
autoriza y pide revisar de nuevo. Queda en el historial de cambios (en el detalle, cada factura que
esperaba, por su pk, con su folio y su monto: dos facturas pueden traer el mismo folio) y avisa,
sin montos, a quien creó el pedido y a quienes registran pagos en la obra.

Toma el pedido (`pedidos.bloquear`) y luego sus facturas ligadas, por pk y solo sus filas
(`facturas.bloquear_las_ligadas`): el orden del ADR 0010, sin candados nuevos. Frente al doble envío
no se protege con el registro común (ADR 0032): el segundo envío encuentra que ya nada espera y lo
dice.
"""

from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from compras import comparacion_por_linea, facturas, pedidos, por_pagar
from compras.acceso import PEDIDOS
from compras.models import Comprobante, Pedido
from cuentas import historial
from cuentas.acciones import Accion
from cuentas.permisos import ambito, puede, quienes_tienen
from cuentas.pesos import pesos
from obras import avisos

_SAL = "compras.facturado_de_mas"


class FacturadoDeMasRechazado(Exception):
    """No se autorizó; el mensaje es para quien lo intentó."""


def por_autorizar(pedido: Pedido) -> por_pagar.PorPagar | None:
    """La lectura de lo por pagar de `pedido` (`esperan`, `en_espera`), si algo espera
    autorización hoy; None si nada espera."""
    lectura = por_pagar.de(pedido)
    return lectura if lectura.en_espera else None


def huella(lectura: por_pagar.PorPagar) -> str:
    """La huella de lo que espera: qué facturas y cuánto de cada una, con clave (`salted_hmac`):
    no deja leer las cifras."""
    vista = ";".join(f"{d.factura.pk}:{d.espera:.2f}" for d in lectura.esperan)
    return salted_hmac(_SAL, f"{lectura.pedido.pk}|{vista}", algorithm="sha256").hexdigest()


def diferencias(
    pedido: Pedido, lectura: por_pagar.PorPagar, *, ve_costos: bool
) -> dict[int, list[str]]:
    """De cada factura que espera (por su pk), en qué difieren sus conceptos de lo pedido, una
    línea por diferencia, como las juzga la comparación por línea (`compras.comparacion_por_linea`):
    el precio, la cantidad que rebasa, el IVA a otra tasa y lo que no está en el pedido. De la
    línea a la que le llegó algo en dos unidades la comparación ya no dice si rebasa: aquí se lee
    por qué (`comparacion_por_linea.DOS_CANTIDADES`), para que quien autoriza sepa que falta ese
    dato. Solo hechos: no dicen cuál causó lo que espera. Sin `ve_costos` no llevan precios ni
    importes, ni lo que no está en el pedido (con la regla recortada, afirmarlo podría ser
    falso)."""
    comparacion = comparacion_por_linea.de(pedido, ve_costos=ve_costos)
    comparadas = {f.factura.pk: f for f in comparacion.ligadas}
    return {
        d.factura.pk: _diferencias_de(comparadas[d.factura.pk], ve_costos)
        for d in lectura.esperan
        if d.factura.pk in comparadas
    }


def _diferencias_de(factura: comparacion_por_linea.FacturaComparada, ve_costos: bool) -> list[str]:
    distinto = comparacion_por_linea.Estado.DISTINTO
    dichas = []
    for concepto in factura.conceptos:
        if concepto.marca == comparacion_por_linea.Marca.NO_ESTA_EN_EL_PEDIDO and ve_costos:
            dichas.append(
                f"{concepto.descripcion}: {concepto.marca.value} "
                f"({pesos(concepto.importe)} sin IVA)"
            )
        if concepto.casillas is None:
            continue
        linea, precio = concepto.lineas[0], concepto.casillas.precio
        if precio is not None and precio.estado == distinto:
            dichas.append(
                f"{linea.descripcion}: se facturó a {precio.del_concepto} / {linea.unidad} y se "
                f"pidió a {precio.de_la_linea}"
            )
        cantidad = concepto.casillas.cantidad
        if cantidad.estado == distinto or cantidad.texto == comparacion_por_linea.DOS_CANTIDADES:
            dichas.append(f"{linea.descripcion}: {cantidad.texto}")
        if concepto.iva_a_otra_tasa:
            dichas.append(f"{linea.descripcion}: IVA a otra tasa")
    # Los conceptos de una misma línea se juzgan juntos en la cantidad y dicen lo mismo.
    return list(dict.fromkeys(dichas))


def autores(pedido: Pedido, lectura: por_pagar.PorPagar) -> set[int]:
    """Los pk de quienes causaron lo facturado de más y no lo autorizan (salvo dirección): quien
    creó el pedido y quien ligó cualquiera de sus facturas ligadas, cuente o no
    (`PorPagar.ligaron`)."""
    return {pedido.creado_por_id, *lectura.ligaron} - {None}


def puede_autorizar(quien, pedido: Pedido, lectura: por_pagar.PorPagar) -> bool:
    """¿Autoriza `quien` lo facturado de más de `pedido`? Con el permiso en su obra, y sin ser
    ninguno de sus autores, salvo dirección."""
    return puede(quien, Accion.AUTORIZAR_PEDIDOS, pedido.obra, autor=autores(pedido, lectura))


def quienes_autorizan(pedido: Pedido, lectura: por_pagar.PorPagar, *, excepto=None) -> list:
    """Los usuarios activos que autorizan lo facturado de más de `pedido` (`puede_autorizar`),
    por su pk, salvo `excepto`: a ellos, y no a todos los que tienen el permiso en la obra, les
    avisa `compras.facturas` cuando lo ligado deja algo en espera."""
    autor = autores(pedido, lectura)
    with ambito():  # los roles de los candidatos se leen una vez
        return [
            usuario
            for usuario in quienes_tienen([Accion.AUTORIZAR_PEDIDOS], pedido.obra, excepto=excepto)
            if puede(usuario, Accion.AUTORIZAR_PEDIDOS, pedido.obra, autor=autor)
        ]


@transaction.atomic
def autorizar(quien, pedido: Pedido, huella_vista: str) -> None:
    """Autoriza lo facturado de más de `pedido` que se vio esperar (`huella_vista`, la que llevó
    el formulario). `FacturadoDeMasRechazado`, sin cambiar nada, si `quien` no puede, si ya nada
    espera (otro lo autorizó, o se desligó la factura) o si lo que espera ya no es lo que se vio."""
    pedidos.bloquear(pedido)
    facturas.bloquear_las_ligadas(pedido)
    lectura = por_pagar.de(pedido)
    if not puede_autorizar(quien, pedido, lectura):
        raise FacturadoDeMasRechazado(
            "No puedes autorizar lo facturado de más de este pedido: nadie autoriza lo que pidió "
            "o lo que ligó, salvo dirección."
        )
    if not lectura.en_espera:
        raise FacturadoDeMasRechazado(f"El {pedido} ya no tiene facturado de más por autorizar.")
    if huella(lectura) != huella_vista:
        raise FacturadoDeMasRechazado(
            f"Lo facturado de más del {pedido} cambió desde que abriste la pantalla: revísalo y "
            "vuelve a autorizar."
        )
    ahora = timezone.now()
    cuentan = sorted(d.factura.pk for d in lectura.facturas)
    for d in lectura.de_mas:
        Comprobante.objects.filter(pk=d.factura.pk).update(
            de_mas_autorizado=d.de_mas,
            de_mas_autorizado_por=quien,
            de_mas_autorizado_en=ahora,
            de_mas_autorizado_con=cuentan,
        )
    folios = ", ".join(d.factura.folio_mostrado for d in lectura.esperan)
    historial.registrar(
        quien,
        f"Autorizó lo facturado de más del {pedido} de {pedido.obra} (facturas {folios}).",
        detalle={
            "pedido": pedido.pk,
            "obra": pedido.obra_id,
            "en_espera": f"{lectura.en_espera:.2f}",
            "facturas": [
                {
                    "factura": d.factura.pk,
                    "folio": d.factura.folio_mostrado,
                    "espera": f"{d.espera:.2f}",
                }
                for d in lectura.esperan
            ],
        },
    )
    avisos.avisar(
        pedido.obra,
        f"{quien} autorizó lo facturado de más del {pedido}: ya se puede pagar completo.",
        a=[pedido.creado_por],
        a_quienes_puedan=[Accion.REGISTRAR_PAGOS],
        de=quien,
        enlace=reverse("compras:pedido", args=[pedido.pk]),
        abre=PEDIDOS.abre,
    )
