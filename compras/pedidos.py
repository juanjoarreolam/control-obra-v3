"""Pedidos: compras pide a un proveedor, a nombre de una empresa, lo por pedir de una obra.

    propuesta(obra, proveedor) -> [Renglon]   # lo listo para pedirle, al precio de su oferta
    empresa_propuesta(proveedor) -> Empresa | None   # la última usada con ese proveedor
    crear(quien, obra, proveedor, empresa, renglones, *, condiciones="", token=None,
          uso_del_cfdi="", ajuste_de_iva=0, motivo_de_autorizacion="") -> Pedido
    SinMotivo                                 # el PedidoRechazado del que rebasa sin motivo
    formulario_nuevo(obra) -> doble_envio.Formulario   # el pedido nuevo de la obra, en el
                                              # registro común de formularios ya enviados
    autorizar(quien, pedido)                  # nadie autoriza lo suyo, salvo dirección
    rechazar(quien, pedido, motivo) -> [comprometido.Regreso]   # quien puede autorizarlo;
                                              # vuelve a por pedir, y contesta lo que volvió
    cancelar(quien, pedido, motivo) -> Cancelacion   # sin recepciones; vuelve a por pedir, y
                                              # sus facturas, a por ligar: contesta lo que
                                              # volvió y cuáles facturas
    cancelable(pedido) -> bool                # por autorizar o emitido, sin recepciones
    corregir_sku(quien, pedido, clave_en_el_pedido, sku) -> CorreccionDeSku
                                              # el de un insumo del pedido (su
                                              # `InsumoDelPedido.clave`), por autorizar, emitido
                                              # o cerrado
    sku_corregible(pedido) -> bool            # por autorizar, emitido o cerrado
    bloquear(pedido)                          # su candado; lo toma quien opera el pedido
    bloquear_varios(pks) -> [Pedido]          # los de varios, por pk, releídos: registrar un
                                              # pago que toca varios pedidos
    pdf(pedido) -> bytes                      # con folio; si se canceló, lo dice; sin
                                              # sus imágenes, PedidoRechazado
    correo(pedido) -> EmailMessage | None     # al proveedor con el PDF, sin mandarlo
    Renglon(fila, cantidad, precio, tasa_de_iva=16, unidad_de_compra=None, factor=None,
            cotizacion=None, excedente=0, motivo_del_excedente="", sku="")
                              # fila: RenglonDeRequisicion o ArticuloDeLaBolsa
    renglon.origen_del_pedido -> comprometido.OrigenDelPedido   # el adapter de su fila
    renglon.origen, .descripcion, .su_unidad   # como en `RenglonDePedido`

Lo pedido se lleva por **cantidades**: cada renglón de pedido viene de un renglón de requisición o
de un artículo de la bolsa (su **origen del pedido**), y al crearlo su cantidad (convertida a la
unidad de su origen del pedido) deja de estar por pedir (`comprometido.apartar`). Se puede pedir
menos de lo que falta; más, solo como **excedente del pedido** (spec #78): el renglón declara cuánto
de su cantidad pasa de lo por pedir de su origen (`excedente`) y por qué (`motivo_del_excedente`,
sin el que no se crea: el mismo en los renglones con excedente de su insumo del pedido, y sin
excedente no se guarda), y aparta solo lo demás, que debe completar lo por pedir; cuánto le toca a
cada renglón lo reparte quien pide (`reparto.con_excedente`). Lo que se necesita del origen del
pedido (obra, descripción, unidad, factor, lo por pedir) lo da su adapter
(`comprometido.OrigenDelPedido`): aquí no se pregunta de qué tipo es.

Al crearlo se mide contra el umbral de la obra (`compras.umbral`, ADR 0036): lo que cuenta el
pedido (con IVA de 16 % por renglón y sin restar el ajuste de IVA, o su total si es mayor) más lo
que cuentan los demás pedidos de la obra al mismo proveedor de los últimos 7 días. Si rebasa, el
pedido queda por autorizar, sin folio, y quien lo crea escribe por qué (`motivo_de_autorizacion`,
spec #2): sin motivo no se crea, y `SinMotivo` dice si rebasa por la suma con los recientes. Si
no, se emite al crearlo con el siguiente folio de la empresa, y el motivo no se guarda. Se emita o
no, el pedido guarda lo que contó él, lo que contaron los recientes y cuáles fueron: la medida se
congela al crearlo y no se reevalúa. El aviso a quienes autorizan dice que rebasa el umbral (y si
es junto con otros pedidos recientes a ese proveedor), sin montos ni el motivo.

Cada renglón de un insumo guarda al crearlo el costo de Opus por unidad de Opus de su insumo en
la versión vigente del presupuesto de su partida (`RenglonDePedido.costo_de_opus`,
`presupuesto.costos_de_opus`), no `Insumo.costo`, que es de la obra: con dos presupuestos, cada
renglón el del suyo. Si el insumo no viene en esa versión, queda vacío. Publicar otra versión no
cambia el ahorro de compra de los pedidos ya creados (`Pedido.ahorro_de_compra`). Los renglones
que ya existían cuando empezó a guardarse lo tomaron con la misma regla, de la versión de su
presupuesto vigente al crearse su pedido (la migración `costo_de_opus_de_los_pedidos_existentes`).

El uso del CFDI (una clave de `UsoDelCfdi`, o vacío: sin uso) se fija al crearlo y ya no
cambia: no hay operación para cambiarlo después.

El SKU del proveedor (spec #86) va por insumo del pedido: cada renglón lleva el de su insumo del
pedido (`Renglon.sku`, el mismo en todos los suyos y de `TOPE_DEL_SKU` caracteres a lo más), que
`crear` copia sin espacios a los lados. La propuesta lo trae con el recordado de ese proveedor
para el insumo en su unidad (`compras.skus`). Al crear el pedido (también si queda por
autorizar), el SKU de cada insumo que no es de la bolsa se vuelve el recordado; uno vacío no lo
borra, y un artículo de la bolsa no se recuerda.

Los días de crédito con que vencen sus facturas (ADR 0029) también se fijan al crearlo, aunque
quede por autorizar: los menores de las cotizaciones de sus renglones. Un renglón de contado, sin
cotización o con una cotización que no dice los días (a crédito sin días, o sin forma de pago)
cuenta como cero, así que basta uno así para que el pedido quede de contado. Corregir después una
cotización no los cambia. Los pedidos de antes los tomaron con la migración
`dias_de_credito_de_los_pedidos_existentes`. Cada renglón guarda también la vigencia que tenía su
cotización (`RenglonDePedido.vigencia_de_la_cotizacion`): de ahí sale la señal «cotización vencida».
Si no guardó ninguna, sale de la que diga su cotización (`vigencia_con_que_se_pidio`).

Al emitirse (al darle folio: al crearlo bajo el umbral, o al autorizarlo dirección) toma la firma
de autorización que su obra tiene en ese momento (imagen, cargo y nombre), sea cual sea su
empresa, y la conserva: cambiarla o quitarla en la obra no toca los pedidos ya emitidos, y uno
emitido sin firma sigue sin ella. Una obra sin firma emite sin ella. Para medirlo contra el umbral,
crear toma la obra (solo su fila, con `FOR NO KEY UPDATE`) después de los orígenes del pedido; luego
toma la empresa para el folio (`empresas.bloquear`) y al final la fila de la firma de la obra
(`firmas_de_autorizacion.bloquear`), la misma que toma quien la cambia: no se cruzan (ADR 0010).
Autorizarlo no toma la obra: no vuelve a medir nada.

El formulario del pedido nuevo lleva el token del registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032). El formulario es el pedido nuevo de la obra, con cualquier
proveedor (`formulario_nuevo`). Con token, crear lo aparta antes que nada, porque el pedido aún no
existe y no hay documento que bloquear, y anota el pedido que creó: el segundo envío del mismo
formulario (doble clic, reenvío, «Atrás») lleva a él. Si ese formulario ya creó su pedido, crear
lanza `doble_envio.YaSeEnvio` sin crear otro, aunque los dos envíos lleguen a la vez: el segundo
espera al primero en el token. Si el token lo apartó otro formulario (el pedido nuevo de otra obra,
Devolver al proveedor), lanza `doble_envio.Caduco`. Un pedido rechazado no deja apartado el token.
Sin token (las siembras y las pruebas de la operación) no aparta nada.

El SKU del proveedor (spec #86) se corrige en un pedido ya creado, por autorizar, emitido (aunque
tenga recepciones) o cerrado (recibido todo o con faltante), con `corregir_sku`: cambia el de
todos los renglones del insumo del pedido, lo recuerda para el siguiente pedido con el nombre de
hoy de su unidad, aunque el catálogo la haya renombrado (`compras.skus`; no en la bolsa ni si
queda vacío) y queda en el historial de cambios. No toca el estado, la autorización, el folio ni
los importes, ni avisa a nadie; el mismo SKU que ya tiene no registra nada. Quién corrige lo
decide la vista (`EDITAR_PEDIDOS`).

Rechazar o cancelar un pedido regresa a por pedir toda su cantidad comprometida salvo su
excedente, en un solo lote (`comprometido.regresar`): su total queda en cero, así que ya no se
debe y lo pagado como anticipo queda a favor (`pagos`). Cancelarlo, además, deja por ligar las
facturas ligadas a él, aunque tenga un anticipo pagado: la factura nunca impide cancelar.
"""

import datetime
import uuid
from dataclasses import dataclass, replace
from decimal import Decimal

from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models import Max, prefetch_related_objects
from django.urls import reverse
from django.utils import timezone

from almacen.models import UnidadDeCompra
from almacen.unidades import Unidad, aplica
from compras import (
    bolsa,
    comparativo,
    comprometido,
    empresas,
    firmas_de_autorizacion,
    skus,
    umbral,
)
from compras import pdf as pdf_de_pedido
from compras.acceso import PEDIDOS
from compras.insumo_del_pedido import CARGADO_PARA_CONTAR, InsumoDelPedido, insumos_para_contar
from compras.models import (
    CAMPOS_DE_LA_FIRMA,
    TOPE_DEL_SKU,
    ArticuloDeLaBolsa,
    Comprobante,
    Cotizacion,
    Empresa,
    EstadoDePedido,
    FormaDePago,
    Pedido,
    Proveedor,
    RenglonDePedido,
    RenglonDeRequisicion,
    TasaDeIva,
    UsoDelCfdi,
)
from cuentas import doble_envio, historial
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras import avisos
from obras.models import Obra
from presupuesto import costos_de_opus

_CANCELABLES = (EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.EMITIDO)


class PedidoRechazado(Exception):
    """Lo que se intentó no se puede hacer; el mensaje es para quien lo intentó."""


class SinMotivo(PedidoRechazado):
    """El pedido rebasa el umbral de la obra y no trae el motivo: el formulario lo dice en su
    campo."""


@dataclass(frozen=True)
class Renglon:
    """Lo que se pide de un origen del pedido (`fila`: el renglón de requisición o el artículo
    de la bolsa), en la unidad y al precio (sin IVA) de la cotización."""

    fila: RenglonDeRequisicion | ArticuloDeLaBolsa
    cantidad: Decimal
    precio: Decimal
    tasa_de_iva: int = TasaDeIva.DIECISEIS
    unidad_de_compra: UnidadDeCompra | None = None  # None: la de Opus (o la del artículo)
    factor: Decimal | None = None  # el de la cotización; None: el de `unidad_de_compra` hoy
    cotizacion: Cotizacion | None = None
    # Su parte del excedente del pedido de su insumo, ya incluida en `cantidad` (en su unidad), y
    # el motivo, el de su insumo: lo exige `crear` si hay excedente.
    excedente: Decimal = Decimal(0)
    motivo_del_excedente: str = ""
    # El SKU del proveedor (spec #86): el de su insumo del pedido; vacío si no lleva.
    sku: str = ""

    @property
    def origen_del_pedido(self) -> comprometido.OrigenDelPedido:
        return comprometido.origen_del_pedido(self.fila)

    @property
    def origen(self) -> RenglonDeRequisicion | ArticuloDeLaBolsa:
        """Su fila, con el nombre que tiene en `RenglonDePedido.origen`."""
        return self.fila

    @property
    def descripcion(self) -> str:
        return self.origen_del_pedido.descripcion

    @property
    def su_unidad(self) -> Unidad | None:
        """La unidad en que se pide, con su factor a la de Opus, como
        `RenglonDePedido.su_unidad`; None en la bolsa."""
        factor = self.factor_a_opus
        return None if factor is None else Unidad(self.unidad, factor)

    @property
    def unidad(self) -> str:
        if self.unidad_de_compra is not None:
            return self.unidad_de_compra.nombre
        return self.origen_del_pedido.unidad_de_opus

    @property
    def dias_de_credito(self) -> int:
        """Los de su cotización; cero (de contado) sin cotización, con una de contado o con una que
        no dice los días."""
        if self.cotizacion is None or self.cotizacion.forma_de_pago != FormaDePago.CREDITO:
            return 0
        return self.cotizacion.dias_de_credito or 0

    @property
    def vigencia_con_que_se_pidio(self) -> datetime.date | None:
        """La de su cotización, que guardará el renglón al crearse el pedido
        (`RenglonDePedido.vigencia_con_que_se_pidio`)."""
        return self.cotizacion.vigencia if self.cotizacion is not None else None

    @property
    def cotizacion_vencida(self) -> bool:
        """¿Pasó la vigencia de su cotización? Se pide igual: la pantalla avisa."""
        return self.cotizacion is not None and self.cotizacion.vencida

    @property
    def factor_a_opus(self) -> Decimal | None:
        factor = self.factor if self.factor is not None else Unidad.de(self.unidad_de_compra).factor
        return self.origen_del_pedido.factor_en_el_pedido(factor)


def propuesta(obra, proveedor: Proveedor) -> list[Renglon]:
    """Todo lo por pedir de la obra cuyo proveedor es este (elegido o única cotización), un
    renglón por renglón de requisición o artículo de la bolsa, en la unidad y al precio de su
    oferta, con IVA de 16 % y, si es de un insumo, el SKU recordado de ese proveedor para su
    insumo en esa unidad (`compras.skus`; vacío si no hay, y siempre en la bolsa)."""
    renglones = []
    for c in comparativo.listos_para_pedir(obra).get(proveedor, []):
        oferta = c.elegida
        for fila in c.por_pedir:
            cotizado = oferta.renglon
            origen_del_pedido = comprometido.origen_del_pedido(fila)
            renglones.append(
                Renglon(
                    fila=fila,
                    cantidad=origen_del_pedido.por_pedir_en(cotizado.su_unidad),
                    precio=cotizado.precio,
                    unidad_de_compra=cotizado.unidad_de_compra,
                    factor=cotizado.factor,
                    cotizacion=oferta.cotizacion,
                )
            )
    return _con_su_sku_recordado(proveedor, renglones)


def _con_su_sku_recordado(proveedor: Proveedor, renglones: list[Renglon]) -> list[Renglon]:
    """`renglones` con el SKU recordado de `proveedor` para su insumo del pedido en su unidad,
    leídos de una vez, como los recuerda `crear` (`_recordar_los_skus`); los de la bolsa, sin él."""
    de_insumos = [i for i in insumos_para_contar(renglones) if not i.es_de_la_bolsa]
    recordados = skus.recordados(proveedor, [(i.insumo, i.unidad) for i in de_insumos])
    sku_de = {
        r.origen: sku for i, sku in zip(de_insumos, recordados, strict=True) for r in i.renglones
    }
    return [replace(r, sku=sku_de[r.origen]) if r.origen in sku_de else r for r in renglones]


def empresa_propuesta(proveedor: Proveedor) -> Empresa | None:
    """La empresa del último pedido a ese proveedor (en cualquier obra); si no hay, la única
    empresa dada de alta, si es una sola."""
    ultimo = Pedido.objects.filter(proveedor=proveedor).order_by("-creado_en", "-pk").first()
    if ultimo is not None:
        return ultimo.empresa
    empresas = list(Empresa.objects.all()[:2])
    return empresas[0] if len(empresas) == 1 else None


@transaction.atomic
def crear(
    quien,
    obra,
    proveedor: Proveedor,
    empresa: Empresa,
    renglones: list[Renglon],
    *,
    condiciones: str = "",
    token: uuid.UUID | None = None,
    uso_del_cfdi: str = "",
    ajuste_de_iva: Decimal = Decimal(0),
    motivo_de_autorizacion: str = "",
) -> Pedido:
    """Arma el pedido y aparta lo pedido de sus orígenes. Lo mide contra el umbral de la obra (lo
    suyo con IVA de 16 % y sin restar el ajuste, o su total si es mayor, más los pedidos recientes
    de la obra a `proveedor`: `compras.umbral`): si no lo rebasa se emite de una vez; si lo
    rebasa queda por autorizar.
    `ajuste_de_iva`: en pesos y con signo, con dos decimales a lo más (los cuida el formulario),
    lo que se suma al IVA calculado de todo el pedido; queda fijo. `token`: el del formulario del
    pedido nuevo de `obra` (ver el docstring del módulo); si ese formulario ya creó su pedido,
    `doble_envio.YaSeEnvio`, y si el token es de otro formulario, `doble_envio.Caduco`, sin crear
    nada. `motivo_de_autorizacion`: por qué rebasa el umbral; sobre él, sin motivo (o de solo
    espacios) se rechaza (`SinMotivo`) y no queda nada; bajo él, no se guarda. El token se aparta
    antes que nada, como siempre: el doble envío no cambia. Contesta el pedido con su obra como la
    leyó con su candado al medirlo: su umbral es el de la medida."""
    # Lo primero: el pedido aún no existe, así que no hay documento que bloquear antes.
    doble_envio.apartar(token, formulario_nuevo(obra), quien)
    _validar(obra, renglones)
    if uso_del_cfdi and uso_del_cfdi not in UsoDelCfdi.values:
        raise PedidoRechazado(f"«{uso_del_cfdi}» no es un uso del CFDI del catálogo del SAT.")
    pedido = Pedido.objects.create(
        obra=obra,
        proveedor=proveedor,
        empresa=empresa,
        estado=EstadoDePedido.POR_AUTORIZAR,
        condiciones=(condiciones or "").strip(),
        uso_del_cfdi=uso_del_cfdi or "",
        ajuste_de_iva=ajuste_de_iva,
        dias_de_credito=_dias_de_credito(renglones),
        creado_por=quien,
    )
    creados = [
        RenglonDePedido.objects.create(
            pedido=pedido,
            **renglon.origen_del_pedido.en_el_pedido,
            descripcion=renglon.origen_del_pedido.descripcion,
            unidad_de_compra=renglon.unidad_de_compra,
            unidad=renglon.unidad,
            factor=renglon.factor_a_opus,
            cantidad=renglon.cantidad,
            precio=renglon.precio,
            tasa_de_iva=renglon.tasa_de_iva,
            cotizacion=renglon.cotizacion,
            vigencia_de_la_cotizacion=renglon.cotizacion.vigencia if renglon.cotizacion else None,
            costo_de_opus=costo_de_opus,
            excedente=renglon.excedente,
            # Vacío sin excedente, como el motivo de autorización bajo el umbral.
            motivo_del_excedente=(renglon.motivo_del_excedente or "").strip()
            if renglon.excedente
            else "",
            sku=skus.limpio(renglon.sku),
        )
        for renglon, costo_de_opus in zip(renglones, _costos_de_opus(renglones), strict=True)
    ]
    _validar_el_ajuste_de_iva(pedido)
    _apartar(creados)
    medida = _medir_contra_el_umbral(pedido)
    if not medida.rebasa:
        _emitir(pedido)
    else:
        pedido.motivo_de_autorizacion = (motivo_de_autorizacion or "").strip()
        if not pedido.motivo_de_autorizacion:
            raise SinMotivo(SIN_MOTIVO_POR_LA_SUMA if medida.por_la_suma else SIN_MOTIVO)
        pedido.save(update_fields=["motivo_de_autorizacion"])
        por_la_suma = (
            " junto con otros pedidos recientes a este proveedor" if medida.por_la_suma else ""
        )
        avisos.avisar(
            obra,
            f"Hay un pedido a {proveedor} por autorizar (de {quien}): rebasa el umbral de la obra"
            f"{por_la_suma}.",
            a_quienes_puedan=[Accion.AUTORIZAR_PEDIDOS],
            de=quien,
            enlace=_enlace(pedido),
            abre=PEDIDOS.abre,
        )
    if any(r.origen_del_pedido.compromete_la_bolsa for r in renglones):
        bolsa.avisar_si_rebasa(quien, obra, por=f"el {pedido}")
    _recordar_los_skus(proveedor, renglones)
    doble_envio.anotar(token, pedido.pk)
    return pedido


# Lo que dice `SinMotivo`: el pedido rebasa solo, o con los demás pedidos recientes a su proveedor
# en la obra (`compras.umbral`).
SIN_MOTIVO = "El pedido rebasa el umbral de la obra: escribe por qué."
SIN_MOTIVO_POR_LA_SUMA = (
    "Con los otros pedidos a este proveedor de los últimos 7 días, rebasa el umbral de la obra: "
    "escribe por qué."
)


def _medir_contra_el_umbral(pedido: Pedido) -> umbral.Medida:
    """Mide el pedido recién armado contra el umbral de su obra (`compras.umbral`, ADR 0036): lo
    que cuenta él más lo que cuentan los demás pedidos de la obra al mismo proveedor de los últimos
    7 días. Toma la obra, solo su fila y con `FOR NO KEY UPDATE` (no frena las altas con llave a
    ella), al final del orden del ADR 0010, después de los orígenes del pedido y antes de la
    empresa y la firma; con ella tomada relee el umbral y suma: dos pedidos a la vez en la obra se
    forman en fila y el segundo ve al primero, y un cambio del umbral a la vez también espera. No
    toma al proveedor: un pedido nuevo no espera a la subida de sus facturas. Con la obra tomada no
    se llama a la red. Guarda en el pedido las dos cifras y cuáles se sumaron, se emita o no, y le
    deja la obra tomada: `pedido.obra.umbral_de_autorizacion` es el umbral con que se midió."""
    tomada = Obra.objects.select_for_update(no_key=True, of=("self",)).get(pk=pedido.obra_id)
    pedido.obra = tomada
    tope = tomada.umbral_de_autorizacion
    suyo = umbral.valor(pedido)
    otros = umbral.recientes(tomada, pedido.proveedor, timezone.localdate(), excepto=pedido)
    pedido.valor_para_el_umbral = suyo
    pedido.recientes_para_el_umbral = otros.suma
    pedido.save(update_fields=["valor_para_el_umbral", "recientes_para_el_umbral"])
    pedido.sumados_al_umbral.set(otros.pedidos)
    return umbral.medir(suyo, otros.suma, tope)


def _recordar_los_skus(proveedor: Proveedor, renglones: list[Renglon]) -> None:
    """El SKU de cada insumo del pedido que no es de la bolsa se vuelve el recordado de
    `proveedor` para su insumo en su unidad; uno vacío no borra el recordado (`skus.recordar`).
    Corre dentro de la transacción de `crear`: si el pedido se rechaza, aun después de esto, lo
    recordado no cambia."""
    for insumo in insumos_para_contar(renglones):
        if not insumo.es_de_la_bolsa:
            skus.recordar(proveedor, insumo.insumo, insumo.unidad, insumo.sku)


def _dias_de_credito(renglones: list[Renglon]) -> int:
    """Los menores días de crédito de `renglones` (`Renglon.dias_de_credito`)."""
    return min((r.dias_de_credito for r in renglones), default=0)


# La clase del formulario del pedido nuevo en el registro común de formularios ya enviados. La
# migración que copió los tokens de los pedidos al registro escribe la misma.
PEDIDO_NUEVO = "pedido nuevo"


def formulario_nuevo(obra) -> doble_envio.Formulario:
    """El formulario del pedido nuevo de `obra`, con cualquier proveedor, en el registro común de
    formularios ya enviados: su segundo envío lleva al pedido que anotó el primero."""
    return doble_envio.Formulario(PEDIDO_NUEVO, obra.pk)


@transaction.atomic
def autorizar(quien, pedido: Pedido) -> None:
    """Dirección (o quien tenga el permiso) autoriza un pedido sobre el umbral y se emite con el
    siguiente folio de la empresa. No vuelve a medirlo contra el umbral ni a sumar nada. Nadie
    autoriza lo que creó, salvo dirección. Queda en el historial de cambios y quien lo creó recibe
    un aviso."""
    bloquear(pedido)
    _exigir_por_autorizar(quien, pedido)
    pedido.autorizado_por = quien
    pedido.autorizado_en = timezone.now()
    pedido.save(update_fields=["autorizado_por", "autorizado_en"])
    _emitir(pedido)
    historial.registrar(
        quien,
        f"Autorizó el pedido {pedido.folio} de {pedido.obra} a {pedido.proveedor}.",
        detalle={"pedido": pedido.pk, "obra": pedido.obra_id, "total": str(pedido.total)},
    )
    avisos.avisar(
        pedido.obra,
        f"{quien} autorizó el pedido {pedido.folio} a {pedido.proveedor}.",
        a=[pedido.creado_por],
        de=quien,
        enlace=_enlace(pedido),
        abre=PEDIDOS.abre,
    )


@transaction.atomic
def rechazar(quien, pedido: Pedido, motivo: str) -> list[comprometido.Regreso]:
    """Quien puede autorizarlo lo rechaza con motivo: lo pedido vuelve a quedar por pedir (su
    total queda en cero) y quien lo creó recibe un aviso. Queda en el historial de cambios, con
    el total que tenía antes de rechazarlo. Contesta lo que contestó `comprometido.regresar`:
    por renglón, lo que dejó de contar y lo que de eso volvió a su origen (lo demás era su
    excedente del pedido), para decirlo (`lo_que_volvio`)."""
    motivo = _motivo(motivo)
    bloquear(pedido)
    _exigir_por_autorizar(quien, pedido)
    total = pedido.total  # el que tenía: al regresar lo pedido queda en cero
    regresos = _resolver(quien, pedido, EstadoDePedido.RECHAZADO, motivo)
    historial.registrar(
        quien,
        f"Rechazó el {pedido} de {pedido.obra}: {motivo}",
        detalle={"pedido": pedido.pk, "obra": pedido.obra_id, "total": str(total)},
    )
    avisos.avisar(
        pedido.obra,
        f"{quien} rechazó el {pedido}: {motivo}",
        a=[pedido.creado_por],
        de=quien,
        enlace=_enlace(pedido),
        abre=PEDIDOS.abre,
    )
    return regresos


@dataclass(frozen=True)
class Cancelacion:
    """Lo que contesta `cancelar`, para decirlo: lo que contestó `comprometido.regresar` (por
    renglón, lo que dejó de contar y lo que volvió a su origen) y las facturas que volvieron a
    quedar por ligar."""

    regresos: list[comprometido.Regreso]
    por_ligar: list[Comprobante]


@transaction.atomic
def cancelar(quien, pedido: Pedido, motivo: str) -> Cancelacion:
    """Compras cancela, con motivo, un pedido por autorizar o emitido que no tenga recepciones;
    lo pedido vuelve a quedar por pedir y su total queda en cero (sus pagos sin factura quedan a
    favor, en el pedido, como los de una factura que ya no cuenta). Un pedido emitido conserva su
    folio. Sus facturas ligadas vuelven a quedar por ligar, las que sí cuentan con los pagos que
    las nombran, cada una en el historial de cambios (`facturas.del_pedido_cancelado`, que las
    bloquea después del pedido, ADR 0010). Contesta, para decirlo (`Cancelacion`), lo que volvió a
    quedar por pedir y esas facturas. Quién puede cancelar lo decide la vista
    (`EDITAR_PEDIDOS`)."""
    motivo = _motivo(motivo)
    bloquear(pedido)
    if pedido.estado not in _CANCELABLES:
        raise PedidoRechazado(f"El {pedido} ya está {pedido.get_estado_display().lower()}.")
    if pedido.recepciones.exists():
        raise PedidoRechazado(
            f"El {pedido} ya tiene recepciones: no se cancela. Ciérralo con faltante."
        )
    regresos = _resolver(quien, pedido, EstadoDePedido.CANCELADO, motivo)
    # `facturas` importa este módulo (`bloquear`), y `recepciones` también, desde `cuadre`:
    # importarlo arriba lo cargaría a medias.
    from compras import facturas

    return Cancelacion(regresos, facturas.del_pedido_cancelado(quien, pedido))


def cancelable(pedido: Pedido) -> bool:
    """¿Se puede cancelar? Por autorizar o emitido, y sin recepciones."""
    return pedido.estado in _CANCELABLES and not pedido.recepciones.exists()


# Los estados en que se corrige el SKU: por autorizar, emitido (al crearlo o al autorizarlo) o
# cerrado (recibido todo o con faltante: se le sigue facturando). No cancelado ni rechazado: ya no
# se le mandan al proveedor.
_CON_SKU_CORREGIBLE = (EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO)

# Como dicen un SKU vacío el historial de cambios y los mensajes.
SIN_SKU = "(sin SKU)"


def sku_corregible(pedido: Pedido) -> bool:
    """¿Se le puede corregir el SKU? Por autorizar, emitido o cerrado."""
    return pedido.estado in _CON_SKU_CORREGIBLE


@dataclass(frozen=True)
class CorreccionDeSku:
    """Lo que hizo `corregir_sku`: el insumo del pedido (su descripción), su SKU anterior y el
    nuevo; vacío, sin SKU."""

    descripcion: str
    anterior: str
    nuevo: str

    @property
    def cambio(self) -> bool:
        return self.anterior != self.nuevo


@transaction.atomic
def corregir_sku(quien, pedido: Pedido, clave_en_el_pedido: str, sku: str) -> CorreccionDeSku:
    """Cambia a `sku` (sin espacios a los lados) el SKU de todos los renglones del insumo del
    pedido cuya clave es `clave_en_el_pedido` (`InsumoDelPedido.clave`, «r<pk>» o «a<pk>»: no la
    del insumo de Opus), en un pedido por autorizar, emitido o cerrado (no cancelado ni
    rechazado). Lo recuerda para el siguiente pedido a su proveedor si no es de la bolsa y no queda
    vacío, y lo registra en el historial de cambios con el anterior y el nuevo. Si ya tenía ese SKU
    no hace nada (la corrección devuelta no `cambio`). No toca el estado, el folio ni los
    importes."""
    sku = skus.limpio(sku)
    bloquear(pedido)
    if not sku_corregible(pedido):
        raise PedidoRechazado(
            f"El {pedido} ya está {pedido.get_estado_display().lower()}: su SKU no se corrige."
        )
    if len(sku) > TOPE_DEL_SKU:
        raise PedidoRechazado(f"El SKU lleva a lo más {TOPE_DEL_SKU} caracteres.")
    renglones = pedido.renglones.select_related(
        *CARGADO_PARA_CONTAR, "unidad_de_compra__del_catalogo"
    )
    elegido = next(
        (i for i in insumos_para_contar(renglones) if i.clave == clave_en_el_pedido), None
    )
    if elegido is None:
        raise PedidoRechazado("Ese insumo no es de este pedido.")
    correccion = CorreccionDeSku(elegido.descripcion, elegido.sku, sku)
    if not correccion.cambio:
        return correccion
    anterior = correccion.anterior
    RenglonDePedido.objects.filter(pk__in=[r.pk for r in elegido.renglones]).update(sku=sku)
    if elegido.es_de_la_bolsa:
        clave = elegido.articulo.folio
    else:
        clave = elegido.insumo.clave
        skus.recordar(pedido.proveedor, elegido.insumo, _unidad_de_hoy(elegido), sku)
    historial.registrar(
        quien,
        f"Cambió el SKU de «{elegido.descripcion}» ({clave}) en el {pedido} de {pedido.obra}: "
        f"{anterior or SIN_SKU} → {sku or SIN_SKU}.",
        detalle={
            "pedido": pedido.pk,
            "obra": pedido.obra_id,
            "insumo": clave,
            "anterior": anterior,
            "nuevo": sku,
        },
    )
    return correccion


def _unidad_de_hoy(insumo: InsumoDelPedido) -> str:
    """El nombre de hoy de la unidad en que se pidió `insumo` (uno de Opus), como lo lee la
    propuesta (`Renglon.unidad`): el del catálogo de unidades, aunque se haya renombrado después de
    crear el pedido, que guarda el de entonces; o su unidad de Opus."""
    primero = insumo.renglones[0]
    if primero.unidad_de_compra_id is None:
        return insumo.insumo.unidad
    return primero.unidad_de_compra.nombre


def bloquear(pedido: Pedido) -> None:
    """Toma el candado del pedido y relee su estado, dentro de la transacción de quien lo opera
    (autorizar, rechazar, cancelar, corregir el SKU, recibir, cerrar con faltante, devolver al
    proveedor). Es el primero del orden de candados (ADR 0010): se toma antes que los de sus
    insumos y sus orígenes.

    Solo el del pedido (`of`): el orden por omisión pasa por la obra y, sin `of`, también la
    bloquearía. Con la obra bloqueada, un pedido que se crea a la vez y ya tomó sus
    requisiciones esperaría a la obra al confirmar (su llave foránea) mientras este espera esas
    requisiciones: deadlock."""
    Pedido.objects.select_for_update(of=("self",)).filter(pk=pedido.pk).first()
    pedido.refresh_from_db()


def bloquear_varios(pks) -> list[Pedido]:
    """Toma los candados de los pedidos de `pks`, en una sola consulta y en el orden de su pk,
    solo sus filas (ADR 0010), y los da releídos, con su obra, su empresa, su proveedor y sus
    renglones (para su total). Así los toma registrar un pago que toca varios pedidos
    (`compras.pagos.registrar_transferencia`): dos pagos que comparten pedidos, en cualquier
    orden, se forman en fila sin interbloquearse. Lo de sus llaves se lee después del candado y no
    con un `select_related` en la consulta que bloquea (ver `facturas.bloquear_varias`)."""
    tomados = list(
        Pedido.objects.select_for_update(of=("self",))
        .filter(pk__in=sorted(set(pks)))
        .order_by("pk")
    )
    prefetch_related_objects(tomados, "obra", "empresa", "proveedor", "renglones")
    return tomados


def _resolver(quien, pedido: Pedido, estado, motivo: str) -> list[comprometido.Regreso]:
    """Rechaza o cancela el pedido (ya bloqueado): todo lo que sigue pedido regresa, así que su
    total queda en cero. Contesta lo que contestó `comprometido.regresar`."""
    renglones = pedido.renglones.order_by("pk")
    regresos = comprometido.regresar([(r, r.comprometida) for r in renglones if r.comprometida > 0])
    pedido.estado = estado
    pedido.motivo = motivo
    pedido.resuelto_por = quien
    pedido.resuelto_en = timezone.now()
    pedido.save(update_fields=["estado", "motivo", "resuelto_por", "resuelto_en"])
    return regresos


def _motivo(motivo: str) -> str:
    motivo = (motivo or "").strip()
    if not motivo:
        raise PedidoRechazado("Escribe el motivo.")
    return motivo


def _exigir_por_autorizar(quien, pedido: Pedido) -> None:
    if pedido.estado != EstadoDePedido.POR_AUTORIZAR:
        raise PedidoRechazado(f"El {pedido} no está por autorizar.")
    if not puede(quien, Accion.AUTORIZAR_PEDIDOS, pedido.obra, autor=pedido.creado_por):
        raise PedidoRechazado(
            "No puedes autorizar este pedido: nadie autoriza lo que creó, salvo dirección."
        )


def pdf(pedido: Pedido) -> bytes:
    """El PDF para descargar o mandar al proveedor; solo de un pedido emitido (tiene folio). Un
    pedido cancelado se sigue pudiendo bajar, con su estado bien visible. Si el almacenamiento
    no responde o una imagen (el logo, la firma) no se puede leer, no hay PDF: PedidoRechazado
    con el mensaje, para reintentar."""
    if pedido.numero is None:
        raise PedidoRechazado(f"El {pedido} no se ha emitido: no tiene folio ni PDF.")
    try:
        return pdf_de_pedido.del_pedido(pedido)
    except pdf_de_pedido.PdfRechazado as rechazo:
        raise PedidoRechazado(str(rechazo)) from rechazo


def correo(pedido: Pedido) -> EmailMessage | None:
    """El correo al proveedor con el PDF adjunto, listo para `.send()`; None si el proveedor no
    tiene correo. No se manda solo: falta configurar el servidor de correo (`EMAIL_*`)."""
    if not pedido.proveedor.correo:
        return None
    mensaje = EmailMessage(
        subject=f"Pedido {pedido.folio} de {pedido.empresa}",
        body=(
            f"Le enviamos el pedido {pedido.folio} de {pedido.empresa} para la obra "
            f"{pedido.obra}. Va adjunto en PDF."
        ),
        to=[pedido.proveedor.correo],
    )
    mensaje.attach(f"pedido-{pedido.folio}.pdf", pdf(pedido), "application/pdf")
    return mensaje


def _costos_de_opus(renglones: list[Renglon]) -> list[Decimal | None]:
    """El costo de Opus por unidad de Opus que guarda cada renglón al crearse: el de su insumo en la
    versión vigente del presupuesto de su partida (None en la bolsa, o si el insumo no viene en
    ella), cada archivo leído una vez."""
    claves = [renglon.origen_del_pedido.clave_en_su_presupuesto for renglon in renglones]
    vigentes = costos_de_opus.de_las_vigentes(c[0] for c in claves if c is not None)
    return [None if c is None else vigentes.get(c[0], {}).get(c[1]) for c in claves]


def _validar(obra, renglones: list[Renglon]) -> None:
    if not renglones:
        raise PedidoRechazado("El pedido no tiene renglones.")
    vistos = set()
    for renglon in renglones:
        origen = renglon.origen_del_pedido
        if origen.obra_id != obra.pk:
            raise PedidoRechazado(f"«{origen.descripcion}» es de otra obra.")
        if origen.clave in vistos:
            raise PedidoRechazado(f"«{origen.descripcion}» viene dos veces.")
        vistos.add(origen.clave)
        if renglon.cantidad is None or renglon.cantidad <= 0:
            raise PedidoRechazado("La cantidad debe ser mayor que cero.")
        if renglon.precio is None or renglon.precio <= 0:
            raise PedidoRechazado("El precio debe ser mayor que cero.")
        if not 0 <= renglon.excedente < renglon.cantidad:
            raise PedidoRechazado(
                f"El excedente de «{origen.descripcion}» va de cero a menos que lo pedido."
            )
        if renglon.excedente and not (renglon.motivo_del_excedente or "").strip():
            raise PedidoRechazado(
                f"De «{origen.descripcion}» se pide más de lo por pedir: escribe por qué."
            )
        if renglon.tasa_de_iva not in TasaDeIva.values:
            raise PedidoRechazado("El IVA es de 16, 8 o 0 %.")
        if len(skus.limpio(renglon.sku)) > TOPE_DEL_SKU:
            raise PedidoRechazado(
                f"El SKU de «{origen.descripcion}» lleva a lo más {TOPE_DEL_SKU} caracteres."
            )
        unidad = renglon.unidad_de_compra
        if unidad is not None and not (
            origen.insumo_id is not None and aplica(unidad, origen.item)
        ):
            raise PedidoRechazado(f"«{unidad.nombre}» no es una unidad de «{origen.descripcion}».")
    for insumo in insumos_para_contar(renglones):
        # El motivo es del insumo del pedido: el detalle y la autorización leen uno.
        motivos = {(r.motivo_del_excedente or "").strip() for r in insumo.renglones if r.excedente}
        if len(motivos) > 1:
            raise PedidoRechazado(f"El excedente de «{insumo.descripcion}» lleva un solo motivo.")
        # El SKU también: el PDF y las pantallas leen uno por insumo del pedido.
        if len({skus.limpio(r.sku) for r in insumo.renglones}) > 1:
            raise PedidoRechazado(f"«{insumo.descripcion}» lleva un solo SKU.")


def _validar_el_ajuste_de_iva(pedido: Pedido) -> None:
    """El ajuste de IVA del pedido recién armado no va en un pedido sin IVA y no deja su IVA bajo
    cero, contra el IVA calculado al crearlo (`Pedido.iva_calculado_al_crearlo`). Rechazado,
    `crear` deshace el pedido y sus renglones. Con un ajuste negativo en un pedido sin IVA se
    cumplen las dos: dice la de sin IVA, que se corrige poniendo la tasa al insumo."""
    if not pedido.ajuste_de_iva:
        return
    calculado = pedido.iva_calculado_al_crearlo
    if not calculado:
        raise PedidoRechazado("Un pedido sin IVA no lleva ajuste.")
    if calculado + pedido.ajuste_de_iva < 0:
        raise PedidoRechazado("El ajuste deja el IVA del pedido en negativo.")


def _apartar(creados: list[RenglonDePedido]) -> None:
    """Lo pedido deja de estar por pedir en sus orígenes, todos juntos (`comprometido.apartar`,
    que toma sus candados)."""
    try:
        comprometido.apartar(creados)
    except comprometido.ComprometidoRechazado as error:
        raise PedidoRechazado(str(error)) from None


def _emitir(pedido: Pedido) -> None:
    """Le da el siguiente folio de su empresa, bajo el candado de la empresa, y lo emite con la
    firma que su obra tiene ahora, bajo el candado de esa firma."""
    empresas.bloquear(pedido.empresa)
    ultimo = Pedido.objects.filter(empresa=pedido.empresa_id).aggregate(n=Max("numero"))["n"]
    pedido.numero = (ultimo or 0) + 1
    pedido.estado = EstadoDePedido.EMITIDO
    pedido.emitido_en = timezone.now()
    de_la_obra = firmas_de_autorizacion.bloquear(pedido.obra_id)
    for campo in CAMPOS_DE_LA_FIRMA:  # vacíos si la obra no tiene firma
        setattr(pedido, campo, getattr(de_la_obra, campo) if de_la_obra else "")
    pedido.save(update_fields=["numero", "estado", "emitido_en", *CAMPOS_DE_LA_FIRMA])


def _enlace(pedido: Pedido) -> str:
    return reverse("compras:pedido", args=[pedido.pk])
