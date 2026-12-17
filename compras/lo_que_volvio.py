"""Lo que vuelve a quedar por pedir, dicho (spec #92): el escritor del mensaje de las cuatro
pantallas que regresan lo pedido, Cancelar, Rechazar, Cerrar con faltante y Devolver.

    mensaje(frases, regresos, de_mas=()) -> str
    CANCELAR, RECHAZAR, CERRAR, DEVOLVER   # las frases de cada pantalla (`Frases`)

`regresos` es lo que contestó `comprometido.regresar` (`Regreso`: por renglón de pedido, lo que
dejó de contar y lo que volvió a su origen); `de_mas`, solo en Devolver, lo que era de más de lo
pedido, que no pasa por regresar: [(renglón de pedido, cantidad)]. Cada renglón llega una vez en
cada uno: `regresar` contesta una vez por renglón, y Devolver, una por renglón de su recepción.

Las reglas, las mismas para las cuatro:

- Por insumo del pedido (`insumo_del_pedido`: sus renglones juntos, con las sumas), en el orden
  de la pantalla del pedido (por la clave del insumo y al final los de la bolsa, por folio), no en
  el del regreso, separados por punto y coma.
- En cada insumo, sus partes en este orden: lo que volvió a quedar por pedir, lo que cubría el
  excedente del pedido y no vuelve (lo que dejó de contar menos lo que volvió) y lo que era de más
  (solo Devolver). La primera nombra el insumo; las demás dicen «la otra» o «las otras».
- Las cifras y las unidades, como en la pantalla del pedido: en la unidad del renglón de pedido y
  con `almacen.cifras.cifra` (hasta cuatro decimales, con miles). Una parte que así se
  escribiría «0» no se menciona, y un insumo sin partes tampoco.
- «Nada volvió a quedar por pedir» sale solo si ningún insumo tiene una parte que vuelve: pegado a
  la única parte del mensaje, si es una, o como frase aparte al final. Si otro insumo sí vuelve,
  el insumo sin lo que vuelve dice que no vuelve (o que no cambia el pedido).
- Una parte de exactamente 1 va en singular («la otra 1 TON … era»); lo que vuelve, siempre en
  plural («volvieron a quedar por pedir 1 TON»).
- Con más de tres insumos, los tres primeros y «… y N insumos más: el detalle está en el pedido».

Las frases propias de cada pantalla viven en su `Frases`; las reglas, en `mensaje`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import prefetch_related_objects

from almacen.cifras import cifra
from compras.comprometido import Regreso
from compras.insumo_del_pedido import CARGADO_PARA_CONTAR, insumos_para_contar
from compras.models import RenglonDePedido

CERO = Decimal(0)

# Cuántos insumos dice el mensaje antes de «… y N insumos más».
TOPE_DE_INSUMOS = 3

VOLVIERON = "volvieron a quedar por pedir {cifra} {unidad} de «{descripcion}»"
NADA_VOLVIO = "nada volvió a quedar por pedir"

# Cada frase de una `Parte` va en sus dos formas, (singular, plural): su índice.
SINGULAR, PLURAL = 0, 1


@dataclass(frozen=True)
class Parte:
    """Cómo dice una pantalla una parte que no vuelve (lo que cubría el excedente, lo que era de
    más). Cada frase va en (singular, plural), con `{cifra}` y `{unidad}`; la que nombra al
    insumo, además, con `{descripcion}`. Las colas siguen a `primera_del_insumo`.

    tras_otra             # detrás de otra parte del mismo insumo: «las otras 0.25 TON …»
    primera_del_insumo    # la primera del insumo, que lo nombra: «las 0.2 TON de «Cemento gris» …»
    cola_si_otro_vuelve   # otro insumo sí vuelve: « y no vuelven»
    cola_si_nada_vuelve   # nada vuelve y el mensaje dice más partes, con «Nada volvió a quedar
                          # por pedir.» aparte al final
    cola_si_es_la_unica   # es la única parte del mensaje: « y nada volvió …»
    """

    tras_otra: tuple[str, str]
    primera_del_insumo: tuple[str, str]
    cola_si_otro_vuelve: tuple[str, str]
    cola_si_nada_vuelve: tuple[str, str]
    cola_si_es_la_unica: tuple[str, str]


@dataclass(frozen=True)
class Frases:
    """Las frases de una pantalla: su `inicio` («Pedido cerrado: »), cómo dice lo que cubría el
    excedente del pedido (`excedente`) y lo que era de más (`de_mas`, solo Devolver)."""

    inicio: str
    excedente: Parte
    de_mas: Parte | None = None


def _sin_plural(frase: str) -> tuple[str, str]:
    """La misma frase en singular y en plural."""
    return (frase, frase)


_Y_NO_VUELVE = (" y no vuelve", " y no vuelven")
_Y_NADA_VOLVIO = _sin_plural(f" y {NADA_VOLVIO}")


def _de_cancelar_o_rechazar(inicio: str) -> Frases:
    """Cancelar y Rechazar regresan todo lo comprometido: en su pantalla, a un insumo solo le
    falta lo que vuelve si se escribiría «0» (pedido casi todo como excedente). Para ese caso
    son `primera_del_insumo` y sus colas."""
    return Frases(
        inicio,
        excedente=Parte(
            tras_otra=(
                "la {cifra} {unidad} restante era excedente del pedido y no vuelve",
                "las {cifra} {unidad} restantes eran excedente del pedido y no vuelven",
            ),
            primera_del_insumo=_sin_plural(
                "lo pedido ({cifra} {unidad} de «{descripcion}») era excedente del pedido"
            ),
            cola_si_otro_vuelve=_sin_plural(" y no vuelve"),
            cola_si_nada_vuelve=_sin_plural(""),
            cola_si_es_la_unica=_Y_NADA_VOLVIO,
        ),
    )


CANCELAR = _de_cancelar_o_rechazar("Pedido cancelado: ")
RECHAZAR = _de_cancelar_o_rechazar("Pedido rechazado: ")

CERRAR = Frases(
    "Pedido cerrado: ",
    excedente=Parte(
        tras_otra=(
            "la otra {cifra} {unidad} del faltante era excedente del pedido y no vuelve",
            "las otras {cifra} {unidad} del faltante eran excedente del pedido y no vuelven",
        ),
        primera_del_insumo=_sin_plural(
            "lo que no llegó ({cifra} {unidad} de «{descripcion}») era excedente del pedido: "
            "dejó de contar en el pedido"
        ),
        cola_si_otro_vuelve=_sin_plural(" y no vuelve"),
        cola_si_nada_vuelve=_sin_plural(""),
        cola_si_es_la_unica=_Y_NADA_VOLVIO,
    ),
)

DEVOLVER = Frases(
    "Devolución registrada: ",
    excedente=Parte(
        tras_otra=(
            "la otra {cifra} {unidad} cubría el excedente del pedido: dejó de contar en el pedido "
            "y no vuelve",
            "las otras {cifra} {unidad} cubrían el excedente del pedido: dejaron de contar en el "
            "pedido y no vuelven",
        ),
        primera_del_insumo=(
            "la {cifra} {unidad} de «{descripcion}» cubría el excedente del pedido: dejó de "
            "contar en el pedido",
            "las {cifra} {unidad} de «{descripcion}» cubrían el excedente del pedido: dejaron de "
            "contar en el pedido",
        ),
        cola_si_otro_vuelve=_Y_NO_VUELVE,
        cola_si_nada_vuelve=_sin_plural(""),
        cola_si_es_la_unica=_Y_NADA_VOLVIO,
    ),
    de_mas=Parte(
        tras_otra=(
            "la otra {cifra} {unidad} era de más de lo pedido y no cambia el pedido",
            "las otras {cifra} {unidad} eran de más de lo pedido y no cambian el pedido",
        ),
        primera_del_insumo=(
            "la {cifra} {unidad} de «{descripcion}» era de más de lo pedido",
            "las {cifra} {unidad} de «{descripcion}» eran de más de lo pedido",
        ),
        cola_si_otro_vuelve=(" y no cambia el pedido", " y no cambian el pedido"),
        cola_si_nada_vuelve=(" y no cambia el pedido", " y no cambian el pedido"),
        cola_si_es_la_unica=_sin_plural(f": el pedido no cambia y {NADA_VOLVIO}"),
    ),
)


def mensaje(
    frases: Frases,
    regresos: Sequence[Regreso],
    de_mas: Sequence[tuple[RenglonDePedido, Decimal]] = (),
) -> str:
    """El mensaje de la pantalla de `frases` con lo que contestó `comprometido.regresar` y, en
    Devolver, lo que era de más (ver el docstring del módulo)."""
    insumos = [i for i in _insumos(regresos, de_mas) if i.partes]
    if not insumos:
        return f"{frases.inicio}{NADA_VOLVIO}."
    alguno_vuelve = any(i.vuelve for i in insumos)
    unica = not alguno_vuelve and len(insumos) == 1 and len(insumos[0].partes) == 1
    dichos = [_clausula(frases, i, alguno_vuelve, unica) for i in insumos[:TOPE_DE_INSUMOS]]
    texto = frases.inicio + "; ".join(dichos)
    if (sin_decir := len(insumos) - TOPE_DE_INSUMOS) > 0:
        insumos_mas = "insumo" if sin_decir == 1 else "insumos"
        texto += f"… y {sin_decir} {insumos_mas} más: el detalle está en el pedido"
    texto += "."
    if not alguno_vuelve and not unica:
        texto += f" {NADA_VOLVIO[0].upper()}{NADA_VOLVIO[1:]}."
    return texto


@dataclass(frozen=True)
class _InsumoConSusPartes:
    """Un insumo del pedido con sus partes ya escritas en cifra: [(cuál, cifra)], en su orden y
    sin las que se escribirían «0». `cuál`: «vuelve», «excedente» o «de_mas»."""

    descripcion: str
    unidad: str
    partes: list[tuple[str, str]]

    @property
    def vuelve(self) -> bool:
        return any(cual == "vuelve" for cual, _ in self.partes)


def _insumos(
    regresos: Sequence[Regreso], de_mas: Sequence[tuple[RenglonDePedido, Decimal]]
) -> list[_InsumoConSusPartes]:
    """Los insumos del pedido de los renglones de `regresos` y `de_mas`, en el orden de la
    pantalla del pedido, cada uno con las sumas de sus renglones en cifra."""
    renglones = {r.renglon.pk: r.renglon for r in regresos}
    for renglon, _ in de_mas:
        renglones.setdefault(renglon.pk, renglon)
    # `regresar` relee sus renglones: sin esto, cada uno leería su origen y su insumo aparte.
    prefetch_related_objects(list(renglones.values()), *CARGADO_PARA_CONTAR)
    dejo_de_contar = {r.renglon.pk: r.dejo_de_contar for r in regresos}
    volvio = {r.renglon.pk: r.volvio for r in regresos}
    lo_de_mas = {renglon.pk: cantidad for renglon, cantidad in de_mas}
    dichos = []
    for insumo in insumos_para_contar(sorted(renglones.values(), key=lambda r: r.pk)):
        pks = [r.pk for r in insumo.renglones]
        vuelve = sum((volvio.get(pk, CERO) for pk in pks), CERO)
        excedente = sum((dejo_de_contar.get(pk, CERO) for pk in pks), CERO) - vuelve
        sumas = [
            ("vuelve", vuelve),
            ("excedente", excedente),
            ("de_mas", sum((lo_de_mas.get(pk, CERO) for pk in pks), CERO)),
        ]
        partes = [(cual, cifra(valor)) for cual, valor in sumas if cifra(valor) != "0"]
        dichos.append(_InsumoConSusPartes(insumo.descripcion, insumo.unidad, partes))
    return dichos


def _clausula(frases: Frases, insumo: _InsumoConSusPartes, alguno_vuelve: bool, unica: bool) -> str:
    """Lo que dice un insumo: su primera parte lo nombra y las demás dicen «la otra»."""
    dicho = []
    for cual, escrita in insumo.partes:
        forma = SINGULAR if escrita == "1" else PLURAL
        datos = {"cifra": escrita, "unidad": insumo.unidad, "descripcion": insumo.descripcion}
        if cual == "vuelve":
            dicho.append(VOLVIERON.format(**datos))
            continue
        parte = frases.excedente if cual == "excedente" else frases.de_mas
        if dicho:
            dicho.append(parte.tras_otra[forma].format(**datos))
            continue
        if unica:
            cola = parte.cola_si_es_la_unica
        elif alguno_vuelve:
            cola = parte.cola_si_otro_vuelve
        else:
            cola = parte.cola_si_nada_vuelve
        dicho.append(parte.primera_del_insumo[forma].format(**datos) + cola[forma])
    return "; ".join(dicho)
