"""Lo común de las pantallas de los contratos con contratistas (ADR 0004).

    CONTRATOS            # familia (`obras.familias`): la abre quien ve o autoriza contratos con
                         # contratistas; la edita quien los edita y ve costos
    ESTIMACIONES         # la abre quien abre los contratos y ve costos; la edita quien edita el
                         # contrato
    PAGOS_DEL_CONTRATO   # la abre quien abre los pagos de la obra (le pregunta a compras) o los
                         # contratos; la edita quien registra pagos

    contrato(pk) -> ContratoConContratista   # el de la ruta, con su obra y contratista (404 si no)
    ve_los_contratos(usuario, obra) -> bool  # «ver» o «autorizar contratos con contratistas»
    exigir_que_lo_vea(usuario, obra)         # el mismo, para vistas (403 si no)
    exigir_que_lo_edite(usuario, obra)       # además «editar» y «ver costos»
    abre_el_borrador(usuario, obra) -> bool  # la misma pregunta, sin el 403: la liga del aviso
                                             # al rechazar una estimación
    edita(usuario, obra) -> bool
    ve_montos(usuario, obra) -> bool         # «ver costos»: precios, montos, anticipos, saldos
    quitar_saldos(contrato, retenciones=())  # sin sus saldos a la fecha de alta ni lo retenido
                                             # a esa fecha de sus `retenciones`, para pintarlo a
                                             # quien no ve costos
    falta_el_anticipo_original(contrato, con_montos) -> str  # el aviso de un contrato que ya iba y
                                             # no lo tiene capturado; vacío si no aplica
    modificaciones(cambio, con_montos, plan=None) -> [str]   # qué cambia, en palabras
    huella_vista(request) -> str             # la que traía el formulario de autorizar

    estimacion(pk) -> EstimacionDeSubcontrato       # la de la ruta, con su contrato (404 si no)
    ve_las_estimaciones(usuario, contrato) -> bool  # la lista de las del contrato
    ve_la_estimacion(usuario, estimacion) -> bool   # una enviada (la pantalla imprimible)
    exigir_que_vea_las_estimaciones / exigir_que_vea_la_estimacion   # 403 si no

Autorizar abre lo que se autoriza: quien autoriza contratos con contratistas los abre, sin la
regla de autorizar lo propio (`tiene`); si le toca autorizar o rechazar cada uno lo responde el
dominio: el contrato y la estimación, su `le_toca_autorizar` (ninguno de sus autores: quien
los creó, llenó o envió); el cambio, `puede(..., autor=...)` con quien lo propuso. Editar exige
ver los costos: capturar el alcance y los anticipos es ver sus montos. Una estimación es toda
montos: verla exige `ve_los_contratos` y «ver costos»; su borrador se captura con
`exigir_que_lo_edite`, y su liga en un aviso la lleva quien `abre_el_borrador`. Los pagos de un
contrato los ve quien ve pagos o contratos en la obra y los registra quien tiene «registrar
pagos»; sus montos, solo con «ver costos».
"""

from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.template.defaultfilters import floatformat

from compras import acceso as de_compras
from cuentas import enviados, fechas
from cuentas.acciones import Accion
from cuentas.permisos import puede
from cuentas.pesos import pesos
from obras.familias import Con, Familia
from presupuesto import vigente
from subcontratos import caratula, contratos, pagos
from subcontratos.models import (
    CambioAlContrato,
    ContratoConContratista,
    EstadoDeCambio,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    QueCambia,
)

CONTRATOS = Familia(
    "Contratos con contratistas",
    abre=Con(Accion.VER_SUBCONTRATOS, Accion.AUTORIZAR_SUBCONTRATOS),
    edita=Con(Accion.EDITAR_SUBCONTRATOS) & Con(Accion.VER_COSTOS),
)

ESTIMACIONES = Familia(
    "Estimaciones de subcontrato",
    abre=CONTRATOS.quien_abre & Con(Accion.VER_COSTOS),
    edita=CONTRATOS.quien_edita,
)

PAGOS_DEL_CONTRATO = Familia(
    "Pagos de un contrato con contratista",
    abre=de_compras.PAGOS.quien_abre | CONTRATOS.quien_abre,
    edita=Con(Accion.REGISTRAR_PAGOS),
)


def contrato(pk) -> ContratoConContratista:
    return get_object_or_404(
        ContratoConContratista.objects.select_related(
            "obra",
            "contratista",
            "empresa",
            "creado_por",
            "enviado_por",
            "autorizado_por",
            "rechazado_por",
        ),
        pk=pk,
    )


def ve_los_contratos(usuario, obra) -> bool:
    return CONTRATOS.abre(usuario, obra)


def exigir_que_lo_vea(usuario, obra) -> None:
    CONTRATOS.exigir(usuario, obra)


def exigir_que_lo_edite(usuario, obra) -> None:
    CONTRATOS.exigir(usuario, obra, envia=True)


def abre_el_borrador(usuario, obra) -> bool:
    """Lo que pide `exigir_que_lo_edite` a la pantalla del borrador de la siguiente estimación,
    sin el 403: abrir los contratos y editarlos (un rol puede editarlos sin verlos). La pregunta
    `estimaciones.rechazar` para la liga de su aviso."""
    return CONTRATOS.abre(usuario, obra) and CONTRATOS.edita(usuario, obra)


def edita(usuario, obra) -> bool:
    return CONTRATOS.edita(usuario, obra)


def ve_montos(usuario, obra) -> bool:
    return puede(usuario, Accion.VER_COSTOS, obra)


def quitar_saldos(contrato: ContratoConContratista, retenciones=()) -> None:
    """Lo deja sin sus saldos a la fecha de alta, y a sus `retenciones` (las que se pintan) sin lo
    retenido a esa fecha: lo que no se debe ver no se pasa a la plantilla (README, Convenciones).
    A esa misma instancia llegan sus cambios (`cambio.contrato`), por eso no es una copia. Solo es
    para pintarlo: sin saldos, la base no deja guardarlo."""
    contrato.ya_estimado = contrato.anticipo_por_amortizar = None
    for retencion in retenciones:
        retencion.retenido_al_alta = None


def falta_el_anticipo_original(contrato: ContratoConContratista, *, con_montos: bool) -> str:
    """El aviso de que un contrato que ya iba trae saldo del anticipo por amortizar
    (`caratula.por_amortizar_del_alta`) y ningún anticipo con fecha hasta el día de su alta: el %
    que se amortiza sale de los anticipos capturados, así que sin el original las estimaciones no
    descuentan ese saldo. Solo avisa: no impide enviar ni autorizar. Vacío si no aplica. Se
    pregunta antes de `quitar_saldos`."""
    hay = caratula.por_amortizar_del_alta(contrato)
    if not hay or pagos.tiene_anticipos_de_antes_del_alta(contrato):
        return ""
    if not con_montos:
        return (
            "Falta el anticipo original: sin él, las estimaciones no descuentan el anticipo por "
            "amortizar."
        )
    return (
        f"Falta el anticipo original: hay {pesos(hay)} por amortizar y ningún anticipo con fecha "
        "hasta el alta. Sin él, las estimaciones no lo descuentan."
    )


def estimacion(pk) -> EstimacionDeSubcontrato:
    return get_object_or_404(
        EstimacionDeSubcontrato.objects.select_related(
            "contrato__obra",
            "contrato__contratista",
            "enviada_por",
            "autorizada_por",
            "rechazada_por",
        ),
        pk=pk,
    )


def ve_las_estimaciones(usuario, contrato: ContratoConContratista) -> bool:
    """La lista de estimaciones del contrato."""
    return _ve_estimaciones(usuario, contrato.obra_id)


def ve_la_estimacion(usuario, estimacion: EstimacionDeSubcontrato) -> bool:
    """El único punto que decide quién ve una estimación enviada (por autorizar o autorizada) en
    su pantalla imprimible: con «ver contratos con contratistas» y «ver costos» en la obra."""
    if estimacion.estado == EstadoDeEstimacion.BORRADOR:
        return False
    return _ve_estimaciones(usuario, estimacion.contrato.obra_id)


def exigir_que_vea_las_estimaciones(usuario, contrato: ContratoConContratista) -> None:
    if not ve_las_estimaciones(usuario, contrato):
        raise PermissionDenied


def exigir_que_vea_la_estimacion(usuario, estimacion: EstimacionDeSubcontrato) -> None:
    if not ve_la_estimacion(usuario, estimacion):
        raise PermissionDenied


def _ve_estimaciones(usuario, obra) -> bool:
    return ESTIMACIONES.abre(usuario, obra)


def modificaciones(
    cambio: CambioAlContrato, con_montos: bool, plan: contratos.PlanDelCambio | None = None
) -> list[str]:
    """Lo que cambia, en palabras; los precios y montos solo `con_montos`. Lo que entra o sale de
    una misma posición va junto: dos posiciones del mismo nombre, cada una en su texto.

    Un cambio por autorizar dice lo que su autorización aplicaría hoy (`contratos.plan_del_cambio`):
    lo que mete, en el lote de hoy de cada partida («(se propuso en …)» si no es el propuesto),
    desde qué paso contaría hoy cada lote con avance y, `con_montos`, con el precio que tomaría
    («(se propuso a …)» si no es el propuesto) y cuánto suman al monto, de ese paso a 100 %; lo
    que saca dice, `con_montos`, lo devengado que seguiría en el monto: por eso no baja al sacar
    algo ya ejecutado (ADR 0021). El de precio dice, `con_montos`, de cuánto a cuánto pasan el
    precio y el monto del contrato (`_el_precio_pasa`). Si hoy la autorización lo rechazaría, y en
    un cambio ya autorizado o rechazado, dice lo que se propuso, de sus filas; la razón del rechazo
    la dice la pantalla aparte. `plan`: el del cambio por autorizar, si ya se leyó.

    Si autorizarlo hoy le cambiaría el IVA al contrato, su línea del IVA dice además qué le pasa
    al anticipo (spec #846, `_el_iva_pasa`): lo ya pagado conserva su IVA y, `con_montos`, de
    cuánto a cuánto pasa lo que falta por pagar; o que ya está pagado y no cambia. Cada retención
    al contratista dice, por su nombre, de qué % a qué % pasa, que se agrega o que se quita
    (`_lo_que_hace_con_la_retencion`)."""
    textos, entran, salen = [], defaultdict(list), defaultdict(list)
    plan = _lo_que_haria(cambio, plan)
    que_entra = {e.partida.pk: e for e in plan.entran} if plan else {}
    que_sale = {(s.fila.partida_id, s.fila.lote_id): s for s in plan.salen} if plan else {}
    filas = cambio.modificaciones.select_related(
        *vigente.para_nombrar(partida="posicion", lote="lote")
    ).order_by("pk")
    for fila in filas:
        if fila.que in (QueCambia.ENTRA, QueCambia.SALE):
            # La posición, por su pk: el nombre se repite entre presupuestos.
            clave = (fila.posicion_id, fila.posicion.nombre, fila.precio)
            if fila.que == QueCambia.ENTRA:
                entran[clave].append(_lote_que_entra(fila, que_entra.get(fila.partida_id)))
            else:
                sale = que_sale.get((fila.partida_id, fila.lote_id))
                devengado = sale.devengado if sale and con_montos else Decimal(0)
                salen[clave].append((fila.lote.nombre if fila.lote else "", devengado))
        elif fila.que == QueCambia.PRECIO:
            texto = f"Cambia el precio de «{fila.posicion.nombre}»"
            textos.append(f"{texto} {_el_precio_pasa(fila, plan)}" if con_montos else texto)
        elif fila.que == QueCambia.IVA:
            textos.append(_el_iva_pasa(fila.porcentaje, plan, con_montos=con_montos))
        elif fila.que in (QueCambia.RETENCION, QueCambia.RETENCION_NUEVA, QueCambia.SIN_RETENCION):
            textos.append(_lo_que_hace_con_la_retencion(fila, plan))
        else:
            que = "Anticipo nuevo" if fila.que == QueCambia.ANTICIPO else "Se quita el anticipo"
            texto = f"{que} del {fechas.fecha(fila.fecha)}"
            textos.append(f"{texto} por {pesos(fila.monto)}" if con_montos else texto)
    movimientos = [
        _entra(posicion, precio, lotes, con_montos)
        for (_, posicion, precio), lotes in entran.items()
    ]
    movimientos += [_sale(posicion, lotes) for (_, posicion, _), lotes in salen.items()]
    return movimientos + textos


def huella_vista(request) -> str:
    """La huella que traía el formulario de autorizar (un contrato, un cambio o una estimación).
    Sin ella (una página abierta antes de que la llevara) va vacía: el dominio lo rechaza."""
    return enviados.texto(request.POST.get("huella"))


def _lo_que_haria(
    cambio: CambioAlContrato, plan: contratos.PlanDelCambio | None
) -> contratos.PlanDelCambio | None:
    """Lo que la autorización del cambio aplicaría hoy (`plan`, o se lee), si está por autorizar
    y hoy no se rechazaría; si no, None: el cambio dice lo que se propuso."""
    if cambio.estado != EstadoDeCambio.POR_AUTORIZAR:
        return None
    if plan is None:
        plan = contratos.plan_del_cambio(cambio)
    return None if plan.rechazo else plan


def _el_precio_pasa(fila, plan: contratos.PlanDelCambio | None) -> str:
    """«de $21,000.00 a $22,500.00 por lote, en 6 lotes: el monto pasa de $126,000.00 a $135,000.00
    (+$9,000.00)», con lo que la autorización haría hoy (`plan`, `contratos.QueCambiaDePrecio`).
    Si no cambiaría ese precio hoy, solo a cuál: el que se propuso."""
    de_la_posicion = (
        p for p in (plan.precios if plan else ()) if p.renglon.posicion_id == fila.posicion_id
    )
    hoy = next(de_la_posicion, None)
    if hoy is None:
        return f"a {pesos(fila.precio)}"
    texto = f"de {pesos(hoy.anterior)} a {pesos(hoy.precio)} por lote"
    if hoy.lotes:
        texto = f"{texto}, en {hoy.lotes} lote{'' if hoy.lotes == 1 else 's'}"
    diferencia = hoy.monto_despues - hoy.monto_antes
    if not diferencia:
        return f"{texto}: el monto no cambia"
    return (
        f"{texto}: el monto pasa de {pesos(hoy.monto_antes)} a {pesos(hoy.monto_despues)} "
        f"({'+' if diferencia > 0 else ''}{pesos(diferencia)})"
    )


def _lo_que_hace_con_la_retencion(fila, plan: contratos.PlanDelCambio | None) -> str:
    """Lo que el cambio hace con una retención al contratista, por su nombre: «Fondo de garantía:
    de 5 % a 3 %», «Vicios ocultos: retención nueva de 2 %» o «…: se quita». El % del que pasa es
    el de hoy si está por autorizar y hoy se autorizaría (`plan`; si ya está en ese %, lo dice),
    y si no, el que se guardó; sin él, solo a cuál pasa."""
    if fila.que == QueCambia.RETENCION_NUEVA:
        return f"{fila.nombre}: retención nueva de {_por_ciento(fila.porcentaje)}"
    if fila.que == QueCambia.SIN_RETENCION:
        return f"{fila.nombre}: se quita"
    nuevo, anterior = _por_ciento(fila.porcentaje), fila.porcentaje_anterior
    if plan is not None:
        hoy = [
            r.anterior
            for r in plan.retenciones
            if r.que == QueCambia.RETENCION and r.retencion.pk == fila.retencion_id
        ]
        if not hoy:
            return f"{fila.nombre}: ya está en {nuevo}"
        anterior = hoy[0]
    if anterior is None:
        return f"{fila.nombre}: pasa a {nuevo}"
    return f"{fila.nombre}: de {_por_ciento(anterior)} a {nuevo}"


def _el_iva_pasa(
    porcentaje: Decimal, plan: contratos.PlanDelCambio | None, *, con_montos: bool
) -> str:
    """«El IVA pasa a `porcentaje`» y, si autorizar el cambio hoy le cambiaría el IVA al contrato y
    éste tiene anticipos que cuentan (`plan.falta_del_anticipo`), qué le pasa al anticipo, con la
    regla de `pagos.lo_que_falta_del_anticipo`: lo ya pagado conserva su IVA y lo que falta por
    pagar pasa de lo de hoy a lo de `porcentaje`; si ya está pagado, que no cambia. Sin
    `con_montos`, sin cifras: con nada pagado no dice más."""
    texto = f"El IVA pasa a {_por_ciento(porcentaje)}"
    falta = plan.falta_del_anticipo if plan is not None else None
    if falta is None:
        return texto
    if falta.esta_pagado:
        return f"{texto}. El anticipo ya está pagado y no cambia."
    de_cuanto = f"pasa de {pesos(falta.hoy)} a {pesos(falta.con_el_otro_iva)}"
    if not falta.pagado:
        return f"{texto}. Lo que falta por pagar del anticipo {de_cuanto}." if con_montos else texto
    conserva = f"{texto}. Lo ya pagado del anticipo conserva su IVA"
    return f"{conserva}; lo que falta por pagar {de_cuanto}." if con_montos else f"{conserva}."


def _por_ciento(porcentaje: Decimal) -> str:
    """El IVA o la retención de un cambio como los dice el contrato: «16 %», «10.50 %»."""
    return f"{floatformat(porcentaje, '-2')} %"


def _lote_que_entra(
    fila, entra: contratos.QueEntra | None
) -> tuple[str, contratos.QueEntra | None]:
    """De una fila «entra», cómo se nombra su lote ("" si la posición no tiene lotes) y lo que la
    autorización haría hoy (`entra`; None si el cambio dice lo propuesto): el lote de hoy de la
    partida y, si no es el propuesto, el propuesto junto a él. La que entraría hoy tiene lote si
    se propuso con uno: sin lote, hoy estaría pendiente (fuera de los lotes) y el cambio diría lo
    propuesto."""
    propuesto = fila.lote.nombre if fila.lote else ""
    if entra is None or entra.lote_id == fila.lote_id or entra.lote is None:
        return propuesto, entra
    return f"{entra.lote.nombre} (se propuso en {propuesto})", entra


def _entra(
    posicion: str,
    precio: Decimal,
    lotes: list[tuple[str, contratos.QueEntra | None]],
    con_montos: bool,
) -> str:
    """«Entra» con sus `lotes`: de cada partida × lote, cómo se nombra su lote ("" si la posición
    no tiene lotes) y lo que la autorización haría hoy (None en todas si dice lo propuesto). Con
    eso, cada lote con avance dice el paso desde el que contaría hoy (el de una posición sin
    lotes, tras su nombre) y, `con_montos`, lo que suman al monto con el precio que tomaría; si
    no es el `precio` propuesto, dice también el propuesto. Sin lo que haría, el propuesto."""
    nombres, desde_de_la_posicion = [], ""
    for nombre, entraria in lotes:
        desde = f" · desde {entraria.paso} % hoy" if entraria and entraria.paso else ""
        if nombre:
            nombres.append(f"{nombre}{desde}")
        else:
            desde_de_la_posicion = desde
    texto = f"Entra «{posicion}»{desde_de_la_posicion}{_en(nombres)}"
    if not con_montos:
        return texto
    entrarian = [entraria for _, entraria in lotes if entraria]
    if not entrarian:
        return f"{texto} a {pesos(precio)} por lote"
    con_que_entra = entrarian[0].precio  # el de la posición: el mismo en todos sus lotes
    texto = f"{texto} a {pesos(con_que_entra)} por lote"
    if con_que_entra != precio:
        texto = f"{texto} (se propuso a {pesos(precio)})"
    verbo = "suma" if len(entrarian) == 1 else "suman"
    return f"{texto}: {verbo} {pesos(sum(e.cuenta for e in entrarian))} al monto"


def _sale(posicion: str, lotes: list[tuple[str, Decimal]]) -> str:
    """«Sale» con sus `lotes`: de cada partida × lote, el nombre de su lote ("" si la posición no
    tiene lotes) y lo devengado que seguiría en el monto (cero si no se dice)."""
    texto = f"Sale «{posicion}»{_en([nombre for nombre, _ in lotes], 'de')}"
    sigue = sum((devengado for _, devengado in lotes), Decimal(0))
    return f"{texto}: {pesos(sigue)} ya devengados siguen en el monto" if sigue else texto


def _en(lotes: list[str], preposicion: str = "en") -> str:
    lotes = [lote for lote in lotes if lote]
    if not lotes:
        return ""
    if len(lotes) == 1:
        return f" {preposicion} {lotes[0]}"
    return f" {preposicion} {', '.join(lotes[:-1])} y {lotes[-1]}"
