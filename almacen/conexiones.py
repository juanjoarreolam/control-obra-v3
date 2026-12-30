"""Las obras que surte cada almacén, para el catálogo de Administración (ADR 0039): conectar una
obra al almacén de otra, separarla y cambiarle el nombre al almacén.

    conectar(quien, obra, almacen, *, confirmadas="") -> Almacen
    separar(quien, obra, *, de=None) -> Almacen  # el suyo, nuevo y vacío
    renombrar(quien, almacen, nombre, *, mostrado=None)
    al_dar_de_alta_la_obra(quien, obra)         # quién creó el almacén que nació con ella
    al_renombrar_la_obra(quien, almacen, anterior, nuevo)  # su almacén la sigue
    revisar(obra, almacen) -> Revision          # las claves que no dicen lo mismo en los dos lados
    ConexionRechazada                           # `.mensajes`, para quien lo intentó
        FaltaConfirmar                          # hay otras descripciones por confirmar: `.revision`

Las usa quien administra obras; el permiso lo pide la vista. Cada cambio deja su renglón en el
historial, también el almacén que nace con una obra y el que toma el nombre nuevo de la suya; un
intento rechazado, ninguno. No se protegen contra el doble envío (ADR 0032): conectar
a donde ya está no hace nada, y separar la que ya se separó se rechaza sin cambiar nada.

**Se mueve la obra sin historia** (`almacenes.con_historia`); el almacén que la recibe sí puede
tener movimientos. Con un conteo abierto en cualquiera de los dos almacenes no entra ni sale
ninguna: lo contado se compara contra una existencia que la obra nueva podría mover.

**Las claves.** Conectadas, la misma clave es una sola existencia, así que tiene que estar en la
misma unidad de Opus en todas las obras (`unidad_de_opus.misma`); si no, no se conecta y se dicen
todas. Con otra descripción puede ser otro material: se enseñan las dos y no se conecta hasta que se
confirma justo lo enseñado (`Revision.huella`). Solo cuentan los insumos que se almacenan
(`que_se_compran`).

**Candados** (ADR 0010): los almacenes, por pk; todas sus ligas, en exclusiva, y ya con ellas se
pregunta todo lo demás. Quien opera en esos almacenes tomó su liga compartida: o terminó antes, y su
movimiento cuenta, o espera y lee el almacén que quedó. No se toma la obra.
"""

import hashlib
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from almacen import almacenes
from almacen.models import CONTEOS_ABIERTOS, Almacen, Conteo, Movimiento
from cuentas import historial
from cuentas.historial import Dato
from cuentas.listas import en_lista
from cuentas.lo_mostrado import lo_que_queda
from obras.models import Obra
from presupuesto import unidad_de_opus
from presupuesto.models import Insumo, que_se_compran


class ConexionRechazada(Exception):
    """No se conecta, no se separa o no se renombra; `mensajes` son para quien lo intentó."""

    def __init__(self, *mensajes: str):
        super().__init__(" ".join(mensajes))
        self.mensajes = list(mensajes)


class FaltaConfirmar(ConexionRechazada):
    """Hay claves con otra descripción y no se ha confirmado que son el mismo material."""

    def __init__(self, revision: "Revision"):
        super().__init__("Revisa las claves que traen otra descripción antes de conectar.")
        self.revision = revision


@dataclass(frozen=True)
class Diferencia:
    """Una clave que no dice lo mismo en una obra del almacén que en la que se conecta: la ficha de
    cada una, con su obra."""

    del_almacen: Insumo
    de_la_obra: Insumo

    @property
    def clave(self) -> str:
        return self.de_la_obra.clave

    @property
    def en_otra_unidad(self) -> str:
        una, otra = self.del_almacen, self.de_la_obra
        return f"{self.clave} está en {una.unidad} en {una.obra} y en {otra.unidad} en {otra.obra}."


@dataclass(frozen=True)
class Revision:
    unidades: list[Diferencia]  # impiden conectar; una por clave
    descripciones: list[Diferencia]  # se confirman; una por cada texto distinto del almacén

    @property
    def huella(self) -> str:
        """Lo que se confirma: justo estas claves con estas descripciones. Si otra persona publica
        otras mientras tanto, la confirmación ya no vale. Vacía si no hay nada que confirmar."""
        if not self.descripciones:
            return ""
        dicen = [(d.clave, _texto(d.del_almacen), _texto(d.de_la_obra)) for d in self.descripciones]
        return hashlib.sha256(repr(dicen).encode()).hexdigest()


@transaction.atomic
def conectar(quien, obra: Obra, almacen: Almacen, *, confirmadas: str = "") -> Almacen:
    """Pasa la obra a ese almacén y lo devuelve; el que la surtía, si se queda sin obras,
    desaparece. `confirmadas`: la `huella` de la revisión cuyas descripciones se confirmaron. Si ya
    la surte ese almacén, no hace nada. `ConexionRechazada` si la obra tiene historia, si alguno de
    los dos almacenes tiene un conteo abierto o si hay claves en otra unidad; `FaltaConfirmar` si
    falta."""
    tomados = {a.pk: a for a in almacenes.bloquear([almacenes.de(obra), almacen])}
    if almacen.pk not in tomados:
        raise ConexionRechazada(f"El almacén {almacen} ya no existe.")
    anterior = tomados.get(almacenes.de(obra).pk)  # releída: pudo moverse mientras esperaba
    if anterior is None:
        raise ConexionRechazada(f"{obra} cambió de almacén mientras tanto: vuelve a intentarlo.")
    destino = tomados[almacen.pk]
    if anterior == destino:
        return destino
    almacenes.tomar_las_ligas([anterior, destino])
    obra = Obra.objects.get(pk=obra.pk)
    _exigir_que_se_mueva(obra, [destino, anterior])
    revision = revisar(obra, destino)
    if revision.unidades:
        raise ConexionRechazada(*[diferencia.en_otra_unidad for diferencia in revision.unidades])
    if confirmadas != revision.huella and revision.descripciones:
        raise FaltaConfirmar(revision)
    almacenes.mover(obra, destino)
    desaparece = not almacenes.obras(anterior)
    del_anterior = (
        f" El almacén «{anterior}» se quedó sin obras y desapareció." if desaparece else ""
    )
    historial.registrar(
        quien,
        f"Conectó la obra «{obra}» al almacén «{destino}»; la surtía «{anterior}».{del_anterior}",
        detalle={"almacen": destino.pk, "obra": obra.pk, "almacen_anterior": anterior.pk},
    )
    return destino


@transaction.atomic
def separar(quien, obra: Obra, *, de: Almacen | None = None) -> Almacen:
    """Le da a la obra su propio almacén, vacío y con su nombre (o el siguiente libre), y lo
    devuelve. `de`: el almacén en cuya pantalla se pidió; si ya no es el de la obra, se rechaza.
    `ConexionRechazada` también si ese almacén la surte solo a ella, si la obra tiene historia o si
    el almacén tiene un conteo abierto."""
    almacen = almacenes.tomar_el_de(obra)
    if de is not None and de != almacen:
        raise ConexionRechazada(f"El almacén {de} ya no surte a {obra}.")
    if len(almacenes.tomar_las_ligas([almacen])) == 1:
        raise ConexionRechazada(f"El almacén {almacen} surte solo a {obra}: no hay qué separar.")
    obra = Obra.objects.get(pk=obra.pk)
    _exigir_que_se_mueva(obra, [almacen])
    suyo = almacenes.nuevo(obra.nombre)
    almacenes.mover(obra, suyo)
    historial.registrar(
        quien,
        f"Separó la obra «{obra}» del almacén «{almacen}»; ahora la surte «{suyo}».",
        detalle={"almacen": suyo.pk, "obra": obra.pk, "almacen_anterior": almacen.pk},
    )
    return suyo


@transaction.atomic
def renombrar(quien, almacen: Almacen, nombre: str, *, mostrado: dict | None = None) -> None:
    """Le cambia el nombre al almacén, que es único sin distinguir mayúsculas. Con lo `mostrado` en
    la pantalla, `lo_mostrado.Cambiaron` si otro ya le puso uno distinto. Sin cambios no deja
    renglón en el historial."""
    tomados = almacenes.bloquear([almacen])
    if not tomados:
        raise ConexionRechazada(f"El almacén {almacen} ya no existe.")
    (tomado,) = tomados
    enviado = {"nombre": " ".join((nombre or "").split())}
    nombre = lo_que_queda(mostrado, enviado, {"nombre": tomado.nombre})["nombre"]
    if not nombre:
        raise ConexionRechazada("Escribe el nombre del almacén.")
    ya_existe = ConexionRechazada(f"El almacén «{nombre}» ya existe.")
    if Almacen.objects.exclude(pk=tomado.pk).filter(nombre__iexact=nombre).exists():
        raise ya_existe
    almacen.nombre = nombre
    try:
        with transaction.atomic():
            almacen.save(update_fields=["nombre"])
    except IntegrityError as error:  # otro lo tomó mientras tanto
        raise ya_existe from error
    _anotar_el_nombre(quien, almacen, tomado.nombre)


def al_dar_de_alta_la_obra(quien, obra: Obra) -> None:
    """Deja en el historial quién creó el almacén que nació con la obra. La señal que se lo da
    (`almacenes.al_nacer_una_obra`) no sabe quién la dio de alta: esto lo llama
    `obras.parametros.dar_de_alta`, en su transacción."""
    almacen = almacenes.de(obra)
    historial.registrar(
        quien,
        f"Creó el almacén «{almacen}» al dar de alta la obra «{obra}».",
        detalle={"almacen": almacen.pk, "obra": obra.pk},
    )


def al_renombrar_la_obra(quien, almacen: Almacen, anterior: str, nuevo: str) -> None:
    """La obra que se llamaba `anterior` ahora se llama `nuevo`: si su almacén la sigue
    (`almacenes.seguir_a_su_obra`), deja su propio renglón, como si lo renombraran a mano. La
    llama `obras.parametros.cambiar`, con el almacén ya tomado."""
    antes = almacen.nombre
    almacenes.seguir_a_su_obra(almacen, anterior, nuevo)
    _anotar_el_nombre(quien, almacen, antes)


def _anotar_el_nombre(quien, almacen: Almacen, antes: str) -> None:
    """El renglón del almacén, ya con su nombre nuevo, que se llamaba `antes`; ninguno si es el
    mismo."""
    sus_obras = almacenes.obras(almacen)
    de_quien = (
        {"obra": sus_obras[0].pk}
        if len(sus_obras) == 1
        else {"obras": [obra.pk for obra in sus_obras]}
    )
    historial.registrar_cambio(
        quien,
        f"Cambió el almacén «{antes}», que surte a {en_lista([str(o) for o in sus_obras])}",
        {"nombre": Dato("nombre", antes)},
        {"nombre": Dato("nombre", almacen.nombre)},
        detalle={"almacen": almacen.pk, **de_quien},
    )


def revisar(obra: Obra, almacen: Almacen) -> Revision:
    """Las claves de los insumos que se almacenan que la obra comparte con las que ya surte el
    almacén y no dicen lo mismo: en otra unidad de Opus o con otra descripción."""
    suyas = que_se_compran(Insumo.objects.filter(obra=obra))
    las_de_la_obra = {ficha.clave: ficha for ficha in suyas.select_related("obra")}
    del_almacen = (
        que_se_compran(Insumo.objects.filter(obra__en_su_almacen__almacen=almacen))
        .filter(clave__in=suyas.order_by().values("clave"))
        .exclude(obra=obra)
        .select_related("obra")
        .order_by("clave", "obra__nombre")
    )
    unidades, descripciones = {}, {}
    for ficha in del_almacen:
        suya = las_de_la_obra[ficha.clave]
        if not unidad_de_opus.misma(ficha.unidad, suya.unidad):
            unidades.setdefault(ficha.clave, Diferencia(ficha, suya))
        if _texto(ficha) != _texto(suya):
            descripciones.setdefault((ficha.clave, _texto(ficha)), Diferencia(ficha, suya))
    return Revision(list(unidades.values()), list(descripciones.values()))


def _texto(ficha: Insumo) -> str:
    """La descripción como se lee en la pantalla: los espacios de más no la hacen otra."""
    return " ".join(ficha.descripcion.split())


def _exigir_que_se_mueva(obra: Obra, los_almacenes: list[Almacen]) -> None:
    """Con las ligas de esos almacenes tomadas."""
    if almacenes.con_historia([obra]):
        con_movimientos = Movimiento.objects.filter(insumo__obra=obra).exists()
        que = "movimientos de almacén" if con_movimientos else "traspasos, conteos o ajustes"
        raise ConexionRechazada(f"{obra} ya tiene {que}: no puede cambiar de almacén.")
    for almacen in los_almacenes:
        if Conteo.objects.filter(almacen=almacen, estado__in=CONTEOS_ABIERTOS).exists():
            raise ConexionRechazada(
                f"El almacén {almacen} tiene un conteo abierto: ninguna obra entra ni sale de él "
                "hasta que se autorice, se rechace o se descarte."
            )
