"""El estado de «Pedidos por facturar» (ticket #197, spec #187): todo lo que la persona tiene en la
pestaña, en un solo lugar que lo lee de la petición, lo vuelve a escribir en la dirección y arma lo
que se pinta. Los 404, los mensajes y los permisos sobre el pedido elegido (si se abre, si se ven
sus costos, si se liga) son de las vistas (`views_facturas`). Aquí se pregunta uno solo, sobre otros
pedidos: de las otras ligadas del proveedor se enlazan las de las obras donde quien mira abre
`acceso.LIGAR_AL_PEDIDO`, y de las demás solo se dice cuántas son (`_otras_ligadas`).

    leer(enviado, del_selector) -> Estado       # de la dirección o de un envío
    proveedor_del_filtro(enviado, del_selector) # solo el filtro: lo usan también las otras pestañas

    direccion(pedido, estado, candidatas, *, ancla="detalle") -> str   # con todo el estado
    del_pedido(pedido, proveedor=None) -> str                 # con él elegido, sin selección
    con_la_factura(pedido, factura, proveedor) -> str         # con ella marcada, desplegada y
                                                              # resaltada
    al_volver(quien, pedido, estado, *, a_la_resaltada=False) -> str  # la de una acción

    pestana(quien, pedido, estado, *, ve_costos, liga, al_ligar=None) -> dict   # el lado derecho
    barra_al_marcar(quien, pedido, estado, *, ve_costos, liga) -> BarraAlMarcar # solo la barra

**Qué lee** (`Estado`): el pedido elegido (`pedido`), el filtro (`proveedor`), las marcadas y las
desplegadas (`marcada` y `desplegada`, repetidas por factura), la resaltada (`resaltada`), si la
barra va desplegada (`barra=desplegada`) y el «Tomar … como SKU» por confirmar (`tomar` y `en`).
Lo que no se lee se ignora, y al escribir o pintar quedan solo las facturas que son candidatas del
pedido.

**Qué conserva y qué suelta cada acción**, además del pedido elegido:

- «Comparar las marcadas» y «Revisar estatus» conservan el filtro, las marcadas, las desplegadas, la
  resaltada y la barra como estaba. Un rechazo al ligar, también.
- Pulsar «Tomar … como SKU» conserva lo mismo, con la barra desplegada, y agrega el que se va a
  confirmar. Tomarlo (o su rechazo) conserva lo mismo, con la barra desplegada, y lo suelta.
- Marcar o desmarcar, y «Ver sus conceptos» u «Ocultar sus conceptos», cambian esa parte y conservan
  lo demás, salvo el «Tomar» por confirmar, que se cierra. Si la barra se va, porque ya no hay
  marcadas que se liguen, su estado también.
- Ligar, su segundo envío y Desligar conservan solo el filtro (`del_pedido`); elegir otro pedido de
  la lista, igual. Cambiar el filtro suelta hasta el pedido.
- La dirección de la pantalla vieja conserva las marcadas, las desplegadas y la resaltada
  (`Estado.solo_la_seleccion`).

Las lecturas de «cómo quedaría» el pedido (`lo_marcado`, `comparacion_por_linea`,
`facturas.dejan_de_contar`) son preguntas distintas y siguen aparte: aquí solo se piden."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone

from compras import (
    acceso,
    comparacion_por_linea,
    cuadre,
    facturas,
    lo_marcado,
    lo_que_tiene_el_pedido,
    tabla_de_la_comparacion,
    tomar_el_sku,
)
from compras.bandeja import PEDIDOS_POR_FACTURAR
from compras.comparacion_por_linea import Comparacion
from compras.models import Comprobante, Pedido, Proveedor
from cuentas import doble_envio, enviados

# Lo que dice `?barra=` (y el campo `barra` del formulario de las casillas) de la barra desplegada.
_DESPLEGADA = "desplegada"


# ───── Lo que se lee ─────


@dataclass(frozen=True)
class Estado:
    """Lo que la persona tiene en la pestaña. `proveedor`, el del filtro (None: «Todos»);
    `marcadas`, `desplegadas` y `resaltada`, por su pk, como llegaron: cuáles son del pedido lo
    dicen sus candidatas al escribir y al pintar. `pedido` es None si no lo pide o si no se lee."""

    pedido: int | None = None
    proveedor: Proveedor | None = None
    marcadas: frozenset[int] = frozenset()
    desplegadas: frozenset[int] = frozenset()
    resaltada: int | None = None
    barra_desplegada: bool = False
    tomar: tomar_el_sku.Pulsado | None = None

    def solo_la_seleccion(self) -> "Estado":
        """El mismo, solo con el pedido, las marcadas, las desplegadas y la resaltada."""
        return replace(self, proveedor=None, barra_desplegada=False, tomar=None)

    def tras_tomar(self) -> "Estado":
        """El mismo, con la barra desplegada, donde se pulsó «Tomar», y ninguno por confirmar."""
        return replace(self, barra_desplegada=True, tomar=None)


def leer(enviado, del_selector: Iterable[Proveedor]) -> Estado:
    """El estado que llegó en `enviado` (la dirección, `request.GET`; el formulario de las casillas,
    `request.POST`, que lo lleva consigo; o un `QueryDict` armado), con el filtro por uno de los
    proveedores `del_selector` (`bandeja.proveedores_de`)."""
    return Estado(
        pedido=enviados.entero(enviado.get("pedido")),
        proveedor=proveedor_del_filtro(enviado, del_selector),
        marcadas=frozenset(enviados.enteros(enviado.getlist("marcada"))),
        desplegadas=frozenset(enviados.enteros(enviado.getlist("desplegada"))),
        resaltada=enviados.entero(enviado.get("resaltada")),
        barra_desplegada=enviado.get("barra") == _DESPLEGADA,
        tomar=_tomar_pulsado(enviado),
    )


def proveedor_del_filtro(enviado, del_selector: Iterable[Proveedor]) -> Proveedor | None:
    """El proveedor de `proveedor` si es uno del selector de la empresa (`del_selector`, de
    `bandeja.proveedores_de`); si no lo pide, si no es un pk tal como lo escribe el selector («007»
    no lo es), si no hay ninguno con ese pk o si quien mira no ve nada suyo en esa empresa, None:
    «Todos», sin error."""
    pk = enviado.get("proveedor")
    return next((p for p in del_selector if str(p.pk) == pk), None)


def _tomar_pulsado(enviado) -> tomar_el_sku.Pulsado | None:
    """El «Tomar … como SKU» que se pulsó: en la dirección, el concepto (`tomar`) y la línea
    (`en`); en el envío de un concepto que no está en el pedido, el concepto en su botón y la línea
    en la lista de ese concepto (`en-<concepto>`)."""
    concepto = enviados.entero(enviado.get("tomar"))
    if concepto is None:
        return None
    linea = enviado.get("en", enviado.get(f"en-{concepto}"))
    return tomar_el_sku.Pulsado(concepto, enviados.texto(linea))


# ───── Lo que se escribe en la dirección ─────


def direccion(
    pedido: Pedido,
    estado: Estado,
    candidatas: Iterable[Comprobante],
    *,
    ancla: str = "detalle",
) -> str:
    """«Pedidos por facturar» de la empresa de `pedido`, con él elegido, lo demás de `estado` y su
    `ancla`. De las facturas, solo las que son de `candidatas`, en su orden. Con un «Tomar» por
    confirmar, la barra va desplegada: ahí sale su confirmación."""
    candidatas = list(candidatas)
    pares: list[tuple[str, object]] = [
        ("empresa", pedido.empresa_id),
        ("pestana", PEDIDOS_POR_FACTURAR.clave),
        ("pedido", pedido.pk),
    ]
    if estado.proveedor is not None:
        pares.append(("proveedor", estado.proveedor.pk))
    pares += [("marcada", f.pk) for f in candidatas if f.pk in estado.marcadas]
    pares += [("desplegada", f.pk) for f in candidatas if f.pk in estado.desplegadas]
    pares += [("resaltada", f.pk) for f in candidatas if f.pk == estado.resaltada]
    if estado.barra_desplegada or estado.tomar is not None:
        pares.append(("barra", _DESPLEGADA))
    if estado.tomar is not None:
        pares += [("tomar", estado.tomar.concepto), ("en", estado.tomar.linea)]
    return f"{reverse('compras:facturas')}?{urlencode(pares)}#{ancla}"


def del_pedido(pedido: Pedido, proveedor: Proveedor | None = None) -> str:
    """La pestaña con `pedido` elegido y el filtro de `proveedor` (sin él, de todos), sin nada de
    la selección."""
    return direccion(pedido, Estado(proveedor=proveedor), ())


def con_la_factura(pedido: Pedido, factura: Comprobante, proveedor: Proveedor | None) -> str:
    """Adónde lleva `pedido` en la tabla «Pedidos a {proveedor}» del detalle de `factura`: a la
    pestaña con él elegido y `factura` marcada, desplegada y resaltada, con el ancla en su renglón.
    Conserva el filtro de `proveedor`, que si lo hay es el del pedido: la factura del detalle sale
    de la lista de ese filtro (las del RFC del proveedor), la tabla trae los pedidos a ese RFC
    (`facturas.propuestos`) y un RFC es de un solo proveedor (`proveedor_unico_por_rfc`)."""
    sola = frozenset({factura.pk})
    estado = Estado(proveedor=proveedor, marcadas=sola, desplegadas=sola, resaltada=factura.pk)
    return direccion(pedido, estado, [factura], ancla=f"candidata-{factura.pk}")


def al_volver(quien, pedido: Pedido, estado: Estado, *, a_la_resaltada: bool = False) -> str:
    """Adónde lleva una acción de `pedido` que conserva `estado`: `direccion`, con las candidatas
    que `quien` ve ahora. El ancla va en la confirmación del «Tomar» si hay uno por confirmar; con
    `a_la_resaltada`, en el renglón de la resaltada, si es candidata; si no, en el detalle. Dos
    consultas (`facturas.candidatas_sin_conceptos`)."""
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, estado.marcadas)
    if estado.tomar is not None:
        ancla = "tomar-sku"
    elif a_la_resaltada and any(f.pk == estado.resaltada for f in candidatas):
        ancla = f"candidata-{estado.resaltada}"
    else:
        ancla = "detalle"
    return direccion(pedido, estado, candidatas, ancla=ancla)


# ───── Lo que se pinta: la pestaña ─────


@dataclass(frozen=True)
class AlLigar:
    """Un envío de ligar desde la barra que no ligó: el formulario, con el token que llegó y sus
    errores (`form`), y, si `facturas.ligar_varias` lo rechazó, por qué (`rechazo`)."""

    form: doble_envio.ConToken
    rechazo: facturas.NoSeLigoNinguna | None


def pestana(
    quien,
    pedido: Pedido,
    estado: Estado,
    *,
    ve_costos: bool,
    liga: bool,
    al_ligar: AlLigar | None = None,
) -> dict:
    """Lo que pinta el lado derecho de la pestaña con `pedido` elegido
    (`compras/_pedido_elegido.html`): el encabezado compacto, lo que tiene el pedido
    (`compras.lo_que_tiene_el_pedido`, que no depende de lo marcado), las facturas por ligar y la
    barra (`_facturas_por_ligar`), como dice `estado`, y las ligadas. Desliga (`desliga`) solo quien
    liga en la obra del pedido (`liga`). Los montos del pedido (`cuadre`, `se_emitio`) solo llegan
    a quien ve costos en ella (`ve_costos`); las ligadas, con sus importes, a todos los que lo
    abren. Las otras ligadas del proveedor enlazan a su pedido en la pestaña, con el filtro. Tras
    un rechazo de ligar desde la barra (`al_ligar`), el formulario con su token y sus errores, y el
    motivo de cada factura. La comparación por línea del pedido se lee una sola vez para lo que
    tiene el pedido y para la barra (`_comparaciones`)."""
    del_cuadre = cuadre.de(pedido) if ve_costos else None
    ligadas = del_cuadre.facturas if del_cuadre else cuadre.ligadas(pedido)
    # El aviso de lo que mueve desligar cada una, solo a quien desliga (liga ya incluye ver
    # costos): «con lo pagado al» momento en que se pinta.
    al_desligar = facturas.al_desligar(pedido, ligadas) if liga else {}
    candidatas = facturas.en_el_orden_del_pedido(
        pedido, facturas.candidatas(quien, pedido, estado.marcadas), con_la_falta=ve_costos
    )
    en_pantalla = _EnPantalla.de(pedido, candidatas, estado)
    comparacion, de_las_marcadas = _comparaciones(pedido, en_pantalla.se_ligan, ve_costos=ve_costos)
    return {
        "pedido": pedido,
        "desliga": liga,
        # Los montos del pedido ni siquiera llegan a la plantilla de quien no ve costos.
        "cuadre": del_cuadre,
        # Si tuvo recepciones: por su existencia, aunque se haya devuelto todo lo recibido.
        "tuvo_recepciones": comparacion.tuvo_recepciones if ve_costos else False,
        # Ligar, desde la barra (ticket #155), envía a `ligar_facturas`, con el token del registro
        # común y la huella de las cifras al pintar: solo a quien liga. Tras un rechazo, el mismo
        # formulario, con el token que llegó y sus errores.
        "form": (al_ligar.form if al_ligar else doble_envio.ConToken()) if liga else None,
        "no_se_ligo": [m.texto for m in al_ligar.rechazo.motivos]
        if al_ligar and al_ligar.rechazo
        else [],
        "huella": facturas.huella(del_cuadre) if liga else "",
        "se_emitio": _se_emitio(pedido) if ve_costos else None,
        "otras_ligadas": _otras_ligadas(quien, pedido, estado.proveedor),
        # Sus líneas con lo que les trajeron las ligadas; el precio, solo a quien ve costos.
        "lo_que_tiene": lo_que_tiene_el_pedido.de(comparacion, ve_costos=ve_costos),
        "ligadas": ligadas,
        "con_su_aviso": [(f, al_desligar.get(f.pk)) for f in ligadas],
        "ahora": timezone.now(),
    } | _facturas_por_ligar(quien, en_pantalla, del_cuadre, de_las_marcadas, liga=liga)


def _comparaciones(
    pedido: Pedido, se_ligan: list[Comprobante], *, ve_costos: bool
) -> tuple[Comparacion, Comparacion | None]:
    """De una sola lectura (`comparacion_por_linea.de_varios`), la comparación por línea de
    `pedido` con sus ligadas, sin ninguna que se sume (la de lo que tiene el pedido), y la de las
    marcadas que se ligan (`se_ligan`) juntas (la de la barra; None sin ninguna: no sale)."""
    if not se_ligan:
        return comparacion_por_linea.de(pedido, ve_costos=ve_costos), None
    del_pedido, de_las_marcadas = comparacion_por_linea.de_varios(
        [(pedido, ()), (pedido, se_ligan)], ve_costos=ve_costos
    )
    return del_pedido, de_las_marcadas


@dataclass(frozen=True)
class _EnPantalla:
    """El estado puesto sobre las candidatas del pedido en un pintado (la pestaña o la
    respuesta parcial de las casillas). Aquí se pregunta, una sola vez por pintado, cuáles ya no se
    ligan (`facturas.ya_no_se_liga`: la marcada que el SAT reportó cancelada o no encuentra, o que
    otra sustituye): se quedan con su casilla y su motivo, y no entran a la barra: ni a su suma,
    ni a su botón, ni a la comparación por línea."""

    pedido: Pedido
    candidatas: list[Comprobante]
    estado: Estado
    ya_no_se_ligan: dict[int, str]  # por su pk, por qué ya no se liga cada una que no

    @classmethod
    def de(cls, pedido: Pedido, candidatas: list[Comprobante], estado: Estado) -> "_EnPantalla":
        motivos = {f.pk: motivo for f in candidatas if (motivo := facturas.ya_no_se_liga(f))}
        return cls(pedido, candidatas, estado, motivos)

    @property
    def marcadas(self) -> list[Comprobante]:
        """Las candidatas con la casilla marcada, también la que ya no se liga."""
        return [f for f in self.candidatas if f.pk in self.estado.marcadas]

    @property
    def se_ligan(self) -> list[Comprobante]:
        """Las marcadas que se ligan: las de la suma, el botón y la comparación por línea."""
        return [f for f in self.marcadas if f.pk not in self.ya_no_se_ligan]

    @property
    def del_boton(self) -> str:
        """Lo que lleva consigo el botón de ligar que sale de este pintado (`del_boton`): los pk
        de las casillas marcadas, separados por comas. También el de la que ya no se liga, que no
        entra a su suma: su casilla viaja marcada, y al pulsarlo se rechaza con su motivo."""
        return ",".join(str(f.pk) for f in self.marcadas)

    def pintado(self, barra: "Barra | None") -> Estado:
        """El estado como queda pintado: la barra, desplegada solo si sale y va desplegada, y
        ningún «Tomar» por confirmar. Es el que llevan cada «Ver sus conceptos», en la pestaña y en
        la respuesta parcial, y la dirección que deja la respuesta parcial."""
        va_desplegada = barra is not None and barra.desplegada
        return replace(self.estado, barra_desplegada=va_desplegada, tomar=None)

    def alternar(self, factura: Comprobante, pintado: Estado) -> str:
        """La dirección de «Ver sus conceptos» (u «Ocultar sus conceptos») de `factura`: el estado
        `pintado` con ella desplegada o plegada, y su ancla."""
        estado = replace(pintado, desplegadas=pintado.desplegadas ^ {factura.pk})
        return direccion(self.pedido, estado, self.candidatas, ancla=f"candidata-{factura.pk}")

    def al_tomar(self, al_pulsarlo: tomar_el_sku.Pulsado) -> str:
        """La dirección de «Tomar … como SKU» de ese concepto en esa línea: el mismo estado, con él
        por confirmar, y el ancla en la confirmación."""
        estado = replace(self.estado, tomar=al_pulsarlo)
        return direccion(self.pedido, estado, self.candidatas, ancla="tomar-sku")


@dataclass(frozen=True)
class _PorLigar:
    """Una factura por ligar del pedido elegido en la pestaña: si va marcada, desplegada y
    resaltada, la dirección que la despliega o la pliega sin tocar lo demás de la selección
    (`alternar`) y, si va marcada y ya no se liga, por qué (`facturas.ya_no_se_liga`, o "").
    Marcar no la despliega. `con_pagos`: lo de los pagos que la nombran, que se van con ella al
    pedido al que se ligue (cero, sin ellos)."""

    factura: Comprobante
    marcada: bool
    desplegada: bool
    resaltada: bool
    alternar: str
    ya_no_se_liga: str
    con_pagos: Decimal


def _facturas_por_ligar(
    quien,
    en_pantalla: _EnPantalla,
    del_cuadre: cuadre.Cuadre | None,
    comparacion: Comparacion | None,
    *,
    liga: bool,
) -> dict:
    """Las facturas por ligar del lado derecho (`por_ligar`): las candidatas de `en_pantalla`,
    las de hoy (`facturas.candidatas`, con las marcadas aunque ya no cuenten), en el orden de hoy,
    de corrido (`facturas.en_el_orden_del_pedido`; la cercanía a la falta por facturar entra al
    orden solo a quien ve costos). Con lo de la selección que el formulario de las casillas lleva
    en campos ocultos (`desplegadas` y `resaltada`, solo de las candidatas) y la barra de lo
    marcado (`_barra`). Consultas fijas, sean cuantas sean las candidatas, las marcadas y las
    desplegadas."""
    candidatas, estado = en_pantalla.candidatas, en_pantalla.estado
    barra = _barra(quien, en_pantalla, del_cuadre, comparacion, liga=liga)
    pintado = en_pantalla.pintado(barra)
    con_pagos = cuadre.pagado_a_las_facturas([f.pk for f in candidatas])
    return {
        "por_ligar": [
            _PorLigar(
                factura=f,
                marcada=f.pk in estado.marcadas,
                desplegada=f.pk in estado.desplegadas,
                resaltada=f.pk == estado.resaltada,
                alternar=en_pantalla.alternar(f, pintado),
                ya_no_se_liga=en_pantalla.ya_no_se_ligan.get(f.pk, ""),
                con_pagos=con_pagos.get(f.pk, Decimal(0)),
            )
            for f in candidatas
        ],
        "desplegadas": [f.pk for f in candidatas if f.pk in estado.desplegadas],
        "resaltada": next((f.pk for f in candidatas if f.pk == estado.resaltada), None),
        "barra": barra,
    }


# ───── Lo que se pinta: la barra ─────


@dataclass(frozen=True)
class BarraAlMarcar:
    """La respuesta parcial de las casillas: lo que pinta (`contexto`, de
    `compras/_barra_al_marcar.html`) y la dirección que deja en la página (`direccion`)."""

    contexto: dict
    direccion: str


def barra_al_marcar(
    quien, pedido: Pedido, estado: Estado, *, ve_costos: bool, liga: bool
) -> BarraAlMarcar:
    """La barra de lo marcado (la misma que se pinta con la pestaña), calculada con todas las
    marcadas de `estado` juntas, y la liga «Ver sus conceptos» de cada factura con la selección de
    ahora y la barra como va. Sin marcadas que se liguen, la barra no viene. Los «Tomar» de los
    pares llevan la selección de ahora; ninguno queda por confirmar."""
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, estado.marcadas)
    en_pantalla = _EnPantalla.de(pedido, candidatas, replace(estado, tomar=None))
    se_ligan = en_pantalla.se_ligan
    barra = _barra(
        quien,
        en_pantalla,
        cuadre.de(pedido) if ve_costos else None,
        comparacion_por_linea.de(pedido, se_ligan, ve_costos=ve_costos) if se_ligan else None,
        liga=liga,
    )
    pintado = en_pantalla.pintado(barra)
    contexto = {
        "pedido": pedido,
        "barra": barra,
        "desplegar": [
            (f.pk, f.pk in estado.desplegadas, en_pantalla.alternar(f, pintado)) for f in candidatas
        ],
    }
    return BarraAlMarcar(contexto, direccion(pedido, pintado, candidatas))


@dataclass(frozen=True)
class Barra:
    """La barra de la pestaña (tickets #155 y #157), con al menos una marcada que se liga: cuántas
    son y, a quien ve costos en la obra del pedido, cómo dejarían el pedido (`marcado`,
    `lo_marcado.LoMarcado`; None a los demás) y lo que se avisa de cada ligada que dejaría de
    contar y de la que ya no contaba y tiene pagos en otro pedido (`dejan_de_contar`, con su
    factura: `facturas.dejan_de_contar`). A quien liga (`liga`), Ligar, con las marcadas con que se
    pintó (`del_boton`), y Revisar estatus.
    Desplegada (`desplegada`, plegada o desplegada como estaba: viaja en el formulario de las
    casillas, `estado`, y en la dirección, `?barra=`, para que las acciones vuelvan con ella así),
    los pares de la comparación de las marcadas que se ligan, juntas
    (`tabla_de_la_comparacion.Pares`; a quien liga, con sus «Tomar … como SKU», ticket #159), y el
    pie del pedido, solo a quien ve costos (`pie`)."""

    cuantas: int
    marcado: lo_marcado.LoMarcado | None
    liga: bool
    del_boton: str
    pares: tabla_de_la_comparacion.Pares
    pie: "_Pie | None"
    dejan_de_contar: list[tuple[Comprobante, str]]
    desplegada: bool = False

    @property
    def estado(self) -> str:
        """Lo que lleva su campo `barra` en el formulario de las casillas."""
        return _DESPLEGADA if self.desplegada else "plegada"


def _barra(
    quien,
    en_pantalla: _EnPantalla,
    del_cuadre: cuadre.Cuadre | None,
    comparacion: Comparacion | None,
    *,
    liga: bool,
) -> Barra | None:
    """La barra de lo marcado en `en_pantalla`, plegada o desplegada como diga su estado, con
    `comparacion`, la comparación por línea de las marcadas que se ligan, juntas (None si ninguna
    marcada se liga: la barra no sale). Con el cuadre (`del_cuadre`, solo de quien ve costos en la
    obra del pedido: None a los demás), cómo dejarían el pedido (`lo_marcado.de`, con lo recibido
    del cuadre y si el pedido tuvo recepciones), lo que dejaría de contar, también en otro pedido,
    que se le nombra a `quien` solo si lo lee (`facturas.dejan_de_contar`), los montos de los pares
    y el pie. La marcada que ya no se liga no cuenta (`_EnPantalla.se_ligan`): ni en la suma ni en
    los pares. A quien liga, los pares llevan sus «Tomar … como SKU» (`_pares_con_tomar`). Las
    consultas de `lo_marcado.de` y de `facturas.dejan_de_contar`, sean cuantas sean las
    marcadas."""
    if comparacion is None:
        return None
    pedido, se_ligan = en_pantalla.pedido, en_pantalla.se_ligan
    ve_costos = del_cuadre is not None
    pares = tabla_de_la_comparacion.pares(comparacion, ve_costos=ve_costos)
    if liga:
        pares = _pares_con_tomar(pares, comparacion, en_pantalla)
    marcado = (
        lo_marcado.de(
            pedido,
            se_ligan,
            recibido=del_cuadre.recibido,
            tuvo_recepciones=comparacion.tuvo_recepciones,
        )
        if del_cuadre is not None
        else None
    )
    return Barra(
        cuantas=len(se_ligan),
        marcado=marcado,
        dejan_de_contar=facturas.dejan_de_contar(quien, marcado.dejan_de_contar) if marcado else [],
        liga=liga,
        del_boton=en_pantalla.del_boton,
        desplegada=en_pantalla.estado.barra_desplegada,
        pares=pares,
        pie=_Pie(pedido.subtotal, pedido.iva, pedido.total, pedido.ajuste_de_iva_que_le_toca)
        if ve_costos
        else None,
    )


@dataclass(frozen=True)
class _TomarEnElPar:
    """El «Tomar <número> como SKU» de un par de la barra (ticket #159): el número; en el par de una
    línea, la pestaña que lo pide confirmar (`url`); en uno que no está en el pedido, las líneas
    sin SKU para elegir (`sin_sku`: su clave y «5. Pegamento PVC 1 L»), que lo piden con
    «Comparar las marcadas»; si es el que se pulsó, su confirmación (`por_confirmar`); o, si no
    se ofrece, por qué (`motivo`)."""

    numero: str = ""
    url: str = ""
    sin_sku: tuple[tuple[str, str], ...] = ()
    por_confirmar: tomar_el_sku.PorConfirmar | None = None
    motivo: str = ""


def _pares_con_tomar(
    pares: tabla_de_la_comparacion.Pares,
    comparacion: Comparacion,
    en_pantalla: _EnPantalla,
) -> tabla_de_la_comparacion.Pares:
    """`pares` con el «Tomar … como SKU» de cada par que lo ofrece (`tomar_el_sku.que_se_toma`,
    sobre la misma `comparacion`): en una línea sin SKU, el del primer concepto de cada número que
    llegó por otra regla; en cada concepto que no está en el pedido, con la lista de las líneas sin
    SKU. El que se pulsó lleva su confirmación."""
    tomar = tomar_el_sku.que_se_toma(comparacion, en_pantalla.estado.tomar)
    por_confirmar = tomar.por_confirmar
    sin_sku = tuple(
        (x.linea.clave, f"{x.numero}. {x.descripcion}") for x in comparacion.lineas if not x.sku
    )

    def en_la_linea(par: tabla_de_la_comparacion.Par, clave: str) -> _TomarEnElPar | None:
        este = tomar_el_sku.Pulsado(par.concepto, clave)
        if numero := tomar.ofrecidos.get(este):
            return _TomarEnElPar(
                numero=numero,
                url=en_pantalla.al_tomar(este),
                por_confirmar=por_confirmar
                if por_confirmar and por_confirmar.pulsado == este
                else None,
            )
        return _TomarEnElPar(motivo=tomar_el_sku.PASA_DEL_TOPE) if este in tomar.del_tope else None

    def del_pie(
        par: tabla_de_la_comparacion.Par, no_esta: tomar_el_sku.NoEstaConTomar
    ) -> _TomarEnElPar | None:
        if no_esta.numero:
            return _TomarEnElPar(
                numero=no_esta.numero,
                sin_sku=sin_sku,
                por_confirmar=por_confirmar
                if por_confirmar and por_confirmar.pulsado.concepto == par.concepto
                else None,
            )
        return _TomarEnElPar(motivo=no_esta.motivo) if no_esta.motivo else None

    return replace(
        pares,
        lineas=tuple(
            replace(
                linea,
                pares=tuple(
                    replace(par, tomar=en_la_linea(par, linea.clave)) for par in linea.pares
                ),
            )
            for linea in pares.lineas
        ),
        no_estan=tuple(
            replace(par, tomar=del_pie(par, no_esta))
            for par, no_esta in zip(pares.no_estan, tomar.no_estan, strict=True)
        ),
    )


@dataclass(frozen=True)
class _Pie:
    """El pie de las líneas: el del pedido entero, de lo que sigue pedido, como su página."""

    subtotal: Decimal
    iva: Decimal  # con el ajuste de IVA que le toca
    total: Decimal
    ajuste_de_iva: Decimal  # el que le toca a lo que sigue pedido (cero: no se dice)


@dataclass(frozen=True)
class _OtrasLigadas:
    """Las facturas del proveedor a la empresa ligadas a otros pedidos: `cuantas` en total, con
    folio y la dirección de su pedido en la pestaña las de las obras donde quien mira lo abre
    (`a_la_vista`), y cuántas más en las obras donde no (`fuera`)."""

    cuantas: int
    a_la_vista: list[tuple[Comprobante, str]]
    fuera: int


def _otras_ligadas(quien, pedido: Pedido, proveedor: Proveedor | None) -> _OtrasLigadas | None:
    """None si no hay ninguna: el renglón no sale. Cada una a la vista enlaza a su pedido en la
    pestaña, con el filtro de `proveedor`."""
    otras = facturas.ligadas_a_otros_pedidos(pedido)
    if not otras:
        return None
    donde_abre = set(
        acceso.LIGAR_AL_PEDIDO.obras_donde_abre(quien)
        .filter(pk__in={f.pedido.obra_id for f in otras})
        .values_list("pk", flat=True)
    )
    a_la_vista = [
        (f, del_pedido(f.pedido, proveedor)) for f in otras if f.pedido.obra_id in donde_abre
    ]
    return _OtrasLigadas(len(otras), a_la_vista, len(otras) - len(a_la_vista))


def _se_emitio(pedido: Pedido) -> Decimal | None:
    """El total con IVA de lo emitido, si lo que sigue pedido vale menos."""
    emitido = pedido.total_al_emitirlo
    return emitido if pedido.total < emitido else None
