"""Facturas de los proveedores: los CFDI que llegan a la app.

    subir(quien, archivos, *, por_el_script=False) -> Subida  # [Resultado], y si el SAT estaba
                                                # ocupado; archivos: [(nombre, bytes o archivo
                                                # abierto)]

Cada archivo es un XML o un ZIP de XML, tal cual. De un ZIP se lee cada entrada `.xml` como si
se subiera suelta; lo demás, y un ZIP dentro del ZIP, se rechaza sin abrirse, y uno que
descomprimido pesaría más de `TOPE_DE_UN_ZIP`, o que trae más de `ARCHIVOS_POR_ZIP` (carpetas
incluidas: `archivos.zips`), se rechaza entero sin abrirse. De cada XML se lee a
lo más un byte más de lo que admite el lector. Una subida lleva a lo más `COMPROBANTES_POR_SUBIDA`
comprobantes: con uno más se rechaza entera (`SubidaRechazada`) antes de guardar nada.

Cada XML se lee con `cfdi.lector` y se verifica su sello (`cfdi.sello`, ADR 0037): solo entra si
coincide con lo que trae. El que no coincide se rechaza con su motivo, a mano y por el script,
antes de tocar la base o el bucket, así que uno alterado con el UUID de uno guardado sale
rechazado, no repetido; el que firmó una autoridad del SAT que esta versión de la app no conoce, en
una subida del script, queda «por reintentar» con ese motivo, y el script lo cuenta como falla. Si
es un comprobante nuevo, se guarda con todo lo que trae (`compras.models.Comprobante`) y su XML
original en el bucket, en la empresa de su RFC receptor.
Solo entra si cumple la regla del ADR 0033 (`proveedores.permite`): su emisor es un proveedor
validado al que esa empresa le emitió algún pedido. Se pregunta antes de tocar el bucket, con el
RFC del receptor y el del emisor; lo que no la cumple no se guarda: a mano se rechaza y en una
subida del script queda «por reintentar», con el mismo motivo, sin RFC (`NO_CUMPLE_LA_REGLA`).
Una factura nueva queda por ligar. Una factura nueva que sustituye (04) a una ya ligada se liga sola
al mismo pedido, y lo dice, solo si el SAT la reporta «Vigente», es del mismo emisor y de la misma
empresa que lo que sustituye, está en pesos y no vale más que eso (sin lo que restan los egresos
que con ella dejarían de restar, y con un peso de tolerancia), con ella el pedido no tendría
facturado de más esperando autorización, y con
las mismas reglas que a mano (`por_que_no_se_liga_sola`, ADR 0035); si no, queda por ligar con su
razón (completa a mano; al script, sin cifras ni folios), y la sustituida sigue contando mientras la
nueva siga por ligar. Si la sustituida no está ligada, la nueva queda por ligar como cualquiera, y
la sustituida ya no se liga: se liga la nueva. Uno ya subido (el mismo UUID) es «repetido» y no se
vuelve a guardar, pero la subida que lo guardó pudo cortarse antes de terminar: si nunca se consultó
en el SAT, se consulta, y si es una factura por ligar que sustituye a una ligada, se evalúa para
ligarse sola como una nueva. Lo que no se lee, lo que no es una factura, un egreso ni un complemento
de pago (un traslado, una nómina), lo que va a otro receptor y lo que trae un dato que no cabe en su
campo se rechazan con su motivo, sin guardar nada ni tirar el resto; la regla se pregunta antes que
lo que no cabe. Uno que el administrador sacó de la app (`sacar_comprobantes`) no vuelve solo:
al script se le contesta «rechazada», con el día en que se sacó y su motivo, y el script lo da por
entregado; a mano entra como uno nuevo, sale del registro de los sacados y lo dice el historial
de cambios. Se pregunta antes que la regla. Si el almacenamiento falla al
guardar un XML, no es culpa del XML: a mano, se rechaza con el motivo; en una subida del script,
se interrumpe la subida entera sin guardar ninguno (`SubidaInterrumpida`), y el script la
reintenta. En una subida del script, lo que va a un receptor que no es empresa de la app tampoco
se rechaza: queda «por reintentar», sin guardar nada. El script no envía lo de una empresa sin alta
ni lo que no cumple la regla (lo sabe por su pregunta, el envío sin archivos de la entrada), así
que solo le llega si la lista cambió entre la pregunta y el envío: lo deja en resguardo. Como no
llega al bucket, lo que queda por reintentar o se rechaza no interrumpe la subida aunque el bucket
falle.

Quién sube lo decide la vista (`Accion.SUBIR_FACTURAS`, del administrador), o la entrada del
script de descarga, a nombre de quien generó su token (`compras.token_del_script`). Cada subida es
un renglón del historial de cambios, que dice si la hizo el script.

    revisar_estatus(comprobantes) -> Revision   # su estatus en el SAT, al momento
    revisar_estatus_del_pedido(pedido) -> Revision  # el de lo que lee su cuadre
    revisar_estatus_con_su_cadena(factura) -> RevisionConSuCadena  # el de ella y el de su
                                                # cadena de sustituciones (`cuadre.cadena`)
    revisar_estatus_de_las_marcadas(pedido, marcadas) -> RevisionDeLasMarcadas  # el de las
                                                # marcadas en la barra, sus cadenas y
                                                # los egresos que empezarían a restar

Ya guardados los nuevos de una subida, se consulta su estatus en el SAT (`cfdi.estatus`), y el de
los repetidos que nunca se consultaron, con un tiempo límite por consulta y otro para todas: lo que
no alcanza, o por lo que el SAT no responde, queda «sin consultar» y cuenta como vigente. Cada envío
del script con archivos, en la misma consulta, vuelve a consultar lo guardado que sigue sin
consultar y lo que el SAT no encontró, hasta completar `COMPROBANTES_POR_SUBIDA`, con hasta
`LUGARES_DE_LO_NO_ENCONTRADO` de esos para lo no encontrado, que se pregunta primero
(`_por_reconsultar`). Al revisarlo a mano, lo que no responde se queda con el que tenía. Cada
revisión ocupa uno de los lugares del SAT (`estatus.LUGARES`) mientras espera, consulte lo que
consulte: sin lugar, las revisiones a mano dejan pasar `estatus.SatOcupado` sin cambiar nada, y la
vista lo dice; la subida guarda lo suyo igual, lo deja sin consultar y lo dice
(`Subida.sat_ocupado`). Una factura cancelada o sustituida (`cuadre.ya_no_cuenta`) sigue donde
estaba, pero no cuenta en el cuadre ni se liga, como la que el SAT no encuentra, hasta que la
reconozca.

    propuestos(quien, factura) -> Propuestos    # los pedidos a los que se liga, por folio, cada
                                                # uno con si espera factura, y cuántos más hay
                                                # donde no liga
    candidatas(quien, pedido, marcadas=()) -> [Comprobante]  # las facturas que se le pueden
                                                # ligar, de la más antigua a la más reciente, con
                                                # sus conceptos (y las marcadas que ya no cuentan)
    cuantas_candidatas(quien, pedido) -> int    # cuántas son, sin leerlas: el atajo del cuadre
    ligadas_a_otros_pedidos(pedido) -> [Comprobante]  # las de su proveedor a su empresa
                                                # ligadas a otro pedido
    cercanias(pedido, candidatas) -> {pk: Decimal}  # qué tan cerca de cero dejaría la falta por
                                                # facturar cada candidata en pesos sola
    en_el_orden_del_pedido(pedido, candidatas, con_la_falta=) -> [Comprobante]  # las que se
                                                # parecen a alguna línea, las que no y las de otra
                                                # moneda, en una sola lista
    ya_no_se_liga(factura) -> str               # por qué ya no se liga (cancelada, no encontrada
                                                # en el SAT o sustituida), o ""
    ligar(quien, factura, pedido)               # `FacturaRechazada` si no se puede
    ligar_varias(quien, pedido, facturas, huella, *, token=None) -> Ligadas  # todas o ninguna:
                                                # `NoSeLigoNinguna`, con el motivo de cada una
    huella(cuadre) -> str                       # lo que se leyó de las cifras del pedido al pintar
    dejan_de_contar(quien, dejan) -> [(Comprobante, str)]  # lo que la barra y el mensaje al
                                                # ligar dicen de cada ligada que una marcada
                                                # sustituye, también la de otro pedido, y de la
                                                # que ya no contaba y tiene pagos en otro
    formulario_de_ligar(pedido) -> doble_envio.Formulario  # el de ligar de la barra
    bloquear_varias(pks) -> [Comprobante]       # las de `pks`, con su candado, en una sola
                                                # consulta y por pk (ADR 0010)
    marcar(quien, factura)                      # «no es de pedido», sin motivo
    regresar(quien, factura)                    # una marcada, a por ligar
    desligar(quien, factura, pedido)            # una ligada a `pedido`, a por ligar
    al_desligar(pedido, ligadas) -> {factura_pk: AlDesligar}  # lo que movería desligar cada
                                                # una: el aviso antes de confirmar
    lo_que_quedo(pedido) -> str                 # cómo quedó lo pagado tras desligar: el mensaje
    como_va(documento) -> str                   # «pagada», «pagada en parte por $X» o «sin pago»
    del_pedido_cancelado(quien, pedido) -> [Comprobante]  # sus ligadas, a por ligar; la llama
                                                # `pedidos.cancelar`

Las candidatas de un pedido son, al revés, las facturas por ligar que se le pueden ligar: las de
su proveedor (por el RFC del emisor) a su empresa, de cualquier obra, sin las canceladas en el SAT
ni las sustituidas, y solo las que quien mira ve en la bandeja de facturas (`bandeja.visibles`):
quien no la abre (contabilidad, Dirección) no recibe ninguna.

Una factura por ligar se propone contra los pedidos emitidos o cerrados de su proveedor (el que
tiene su RFC de emisor) y su empresa, en las obras donde quien la mira liga
(`acceso.LIGAN_FACTURAS`). De cada uno se dice lo que le falta facturar: su total menos lo ya
facturado, el de su cuadre (`cuadre.facturado`). Es la tabla
«Pedidos a {proveedor}» del detalle de la factura en la bandeja, que pliega al final los que ya no
tienen nada por facturar (`Propuesto.espera_factura`) y que ya no liga: cada pedido enlaza a la
pestaña «Pedidos por facturar», con él elegido, donde se liga.

Cada acción parte de una situación (marcar, de por ligar; regresar, de «no es de pedido»;
desligar, de ligada) y, si la factura ya no está ahí, se rechaza con `FacturaRechazada` sin
cambiar nada. Si salió de la app (su proveedor perdió la validación: `proveedores`) mientras la
acción esperaba su candado, ligar, marcar, regresar y desligar lanzan `Comprobante.DoesNotExist`
sin cambiar nada. Ligar y marcar guardan quién y cuándo; regresar y desligar la dejan por ligar, sin
pedido ni decisión. Todas quedan en el historial de cambios. Desliga solo quien liga en la obra
del pedido, desde su pantalla: desligar recibe ese pedido y rechaza la que ya no está ligada a él
(el segundo envío, o la que se ligó a otro), sin nombrar el otro; quién marca y regresa (quien
liga en alguna obra) lo decide la vista.

Ligar varias (`ligar_varias`) liga de un golpe las marcadas en la barra de «Pedidos por facturar»,
todas o ninguna, en una transacción: toma el pedido una vez, aparta el token de su
formulario (`cuentas.doble_envio`, ADR 0032) y luego toma todas las facturas, por pk, en una sola
consulta y solo sus filas (ADR 0010). Con todo tomado compara la huella que llegó con la del
pedido (`huella`: los pk de sus ligadas que cuentan, los de sus egresos que restan y su total con
IVA; lo recibido no entra) y valida cada factura con las reglas de `ligar`. Si las cifras
cambiaron, aunque el cambio se compense, o alguna no se liga, no liga ninguna:
`NoSeLigoNinguna` dice el motivo de cada una; de una sustituida, también su sustituta. La que
quien liga ya no ve en la bandeja, o que salió de la app (también mientras se esperaba su
candado), dice solo que ya no está disponible (`NO_DISPONIBLE`), sin folio, UUID, pedido ni obra.
La que está ligada a un pedido de una obra que quien liga no abre no nombra ese pedido. Toda la
tanda queda ligada a la misma hora, en el orden de su fecha de emisión, de subida y pk, con un
renglón del historial por factura. `ligar` es su caso de uno, con las mismas reglas: la que salió
de la app lanza `Comprobante.DoesNotExist`. Ninguna consulta al SAT.
"""

import datetime
import io
import lzma
import zipfile
import zlib
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import partial
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.db.models import prefetch_related_objects
from django.template.defaultfilters import date
from django.urls import reverse
from django.utils import timezone

import archivos
from archivos import turno, zips
from cfdi import estatus, lector, sello
from compras import (
    acceso,
    bandeja,
    comparacion_por_linea,
    cuadre,
    pedidos,
    por_pagar,
    proveedores,
    rfc,
    sacar_comprobantes,
)
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    ConceptoDelComprobante,
    ConFechasPuestas,
    DocumentoPagado,
    Empresa,
    ImpuestoDelConcepto,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas import doble_envio, historial
from cuentas.listas import en_lista
from cuentas.pesos import pesos
from obras import avisos

# Dónde quedan los XML originales en el bucket.
PREFIJO = "facturas/"

# Lo que basta leer de cada archivo subido: con un byte más del tope, el lector ya lo rechaza por
# pesado sin que el servidor cargue el resto.
BYTES_POR_ARCHIVO = lector.TAMANO_MAXIMO + 1

# A lo más tantos comprobantes por subida, para que quepa en el tiempo del servidor.
COMPROBANTES_POR_SUBIDA = 20

# De lo que un envío del script vuelve a consultar (`_por_reconsultar`), los lugares para lo que
# el SAT no encontró, que se pregunta primero: lo sin consultar que no se acaba, o que el SAT no
# contesta, no lo deja sin reconsulta.
LUGARES_DE_LO_NO_ENCONTRADO = 5

# Lo más que puede pesar un ZIP descomprimido: lo que pesarían sus comprobantes, todos del tamaño
# más grande que lee el lector.
TOPE_DE_UN_ZIP = COMPROBANTES_POR_SUBIDA * lector.TAMANO_MAXIMO

# A lo más tantos archivos en un ZIP, se lean o no: de sobra para sus comprobantes con sus PDF.
ARCHIVOS_POR_ZIP = zips.ENTRADAS_MAXIMAS


class QuePaso(models.TextChoices):
    """Lo que pasó con un archivo de la subida."""

    NUEVA = "nueva", "Nueva"
    REPETIDA = "repetida", "Repetida"
    RECHAZADA = "rechazada", "Rechazada"
    # Solo por el script: el receptor no es empresa de la app (casi siempre un alta que falta), el
    # emisor no cumple la regla del ADR 0033 (`proveedores.permite`) o la firmó una autoridad del
    # SAT que esta versión de la app no conoce (`sello.AUTORIDAD_DESCONOCIDA`, con su código en
    # `Resultado.codigo`, ADR 0037). No se guarda nada y el script no la da por entregada; a mano,
    # sale rechazada con el mismo motivo.
    POR_REINTENTAR = "por_reintentar", "Por reintentar"


# Por qué no entra lo que no cumple la regla del ADR 0033, sin ningún RFC: el motivo viaja al
# registro del script.
NO_CUMPLE_LA_REGLA = (
    "Su emisor no es un proveedor validado al que esa empresa le emitió algún pedido."
)


@dataclass(frozen=True)
class Resultado:
    archivo: str  # su nombre, como se subió
    que_paso: QuePaso
    comprobante: Comprobante | None = None  # el guardado, o el que ya estaba si es repetido
    # Por qué se rechazó o quedó por reintentar; de la que sustituye a una ligada, a qué pedido
    # se ligó sola o por qué no se ligó sola.
    motivo: str = ""
    # El del motivo que el script reconoce sin leer su redacción; hoy, solo
    # `sello.CODIGO_DE_AUTORIDAD_DESCONOCIDA`.
    codigo: str = ""


class Subida(list):
    """Lo que pasó con cada XML de una subida, en su orden (`Resultado`). `sat_ocupado`: no hubo
    lugar para consultar al SAT (`estatus.SatOcupado`), así que lo guardado quedó sin consultar."""

    def __init__(self, resultados: Iterable[Resultado] = (), *, sat_ocupado: bool = False):
        super().__init__(resultados)
        self.sat_ocupado = sat_ocupado


@dataclass(frozen=True)
class _PorLeer:
    """Un XML de la subida, suelto o de un ZIP, todavía sin leer."""

    archivo: str  # su nombre; el de un ZIP lleva antes el del ZIP: «octubre.zip/A1532.xml»
    leer: Callable[[], bytes]


class SubidaRechazada(Exception):
    """La subida entera se rechaza, sin guardar nada; el mensaje dice por qué."""


class SubidaInterrumpida(Exception):
    """El almacenamiento falló durante una subida del script: no es culpa de ningún XML, así que
    no se guarda ninguno y el script la reintenta entera. El mensaje dice por qué."""


def subir(quien, archivos, *, por_el_script: bool = False) -> Subida:
    """Guarda los comprobantes nuevos de `archivos` (pares de nombre y contenido: los bytes o el
    archivo abierto de un XML o de un ZIP de XML) y dice qué pasó con cada XML, en su orden.
    `SubidaRechazada` si trae más de `COMPROBANTES_POR_SUBIDA`. `por_el_script`: los subió el
    script de descarga a nombre de `quien`, y así lo dice el historial; si el almacenamiento falla
    al guardar un XML, `SubidaInterrumpida` sin guardar ninguno. A mano, ese XML sale rechazado
    con el motivo y el resto sigue (los que también habría que guardar, sin volver a pedírselo al
    almacenamiento). `turno.Ocupado` si otro trabajo pesado no le deja turno.

    Ya guardados, consulta su estatus en el SAT (`revisar_estatus`), y el de los repetidos que
    nunca se consultaron, fuera de la transacción: la espera no detiene a nadie más. En un envío
    del script, en la misma consulta, también vuelve a consultar lo guardado que sigue sin
    consultar o que el SAT no encontró (`_por_reconsultar`); la factura por ligar que así pasa a
    vigente se evalúa para ligarse sola. Si el SAT
    está ocupado (`estatus.SatOcupado`), lo guardado se queda sin consultar, cada resultado como
    estaba, y `Subida.sat_ocupado` lo dice. Luego liga sola cada factura nueva, o repetida por
    ligar, que sustituye a una ligada y cumple `por_que_no_se_liga_sola`."""
    with turno.de_uno_en_uno():  # leer y guardar la subida pesa; esperar al SAT, no
        resultados = _guardar(quien, archivos, por_el_script)
    de_la_subida = [r.comprobante for r in resultados if _por_consultar(r)]
    reconsultados = _por_reconsultar(de_la_subida) if por_el_script else []
    try:
        revisar_estatus(de_la_subida + reconsultados)
    except estatus.SatOcupado:
        sat_ocupado = True
    else:
        sat_ocupado = False
    subida = Subida(
        [_si_sustituye(quien, r, por_el_script=por_el_script) for r in resultados],
        sat_ocupado=sat_ocupado,
    )
    for comprobante in reconsultados:
        if _ya_cuenta_en_el_sat(comprobante):
            with transaction.atomic():
                _ligar_si_sustituye(quien, comprobante)
    return subida


def _por_reconsultar(de_la_subida: list[Comprobante]) -> list[Comprobante]:
    """Lo que un envío del script vuelve a consultar en el SAT además de `de_la_subida` (lo nuevo y
    lo repetido sin consultar), hasta completar `COMPROBANTES_POR_SUBIDA`, en el orden en que se
    pregunta: primero hasta `LUGARES_DE_LO_NO_ENCONTRADO` de los que el SAT no encontró; luego los
    guardados sin consultar, en lo que queda; al final, en lo que lo sin consultar no llene, más
    de lo no encontrado. Lo sin consultar va del primero que se subió al último; lo no encontrado,
    del que se consultó hace más al más reciente. Lo no encontrado va antes porque lo que el SAT no
    contesta agota el tiempo de la consulta (`SEGUNDOS_PARA_CONSULTAR`): después ya no se
    preguntaría. El script no vuelve a mandar lo que ya entregó, así que sin esto lo que no se pudo
    consultar (el SAT caído u ocupado) o lo que el SAT aún no tenía se quedaría así para siempre.
    Cabe en el mismo tiempo y el mismo lugar del SAT que la subida."""
    cupo = COMPROBANTES_POR_SUBIDA - len(de_la_subida)
    if cupo <= 0:
        return []
    guardados = Comprobante.objects.exclude(pk__in=[c.pk for c in de_la_subida]).select_related(
        "empresa"
    )
    no_encontrados = list(
        guardados.filter(consultado_en__isnull=False, estado=estatus.NO_ENCONTRADO).order_by(
            "consultado_en", "pk"
        )[:cupo]
    )
    apartados = min(len(no_encontrados), LUGARES_DE_LO_NO_ENCONTRADO)  # ya a lo más el cupo
    sin_consultar = list(
        guardados.filter(consultado_en__isnull=True).order_by("subido_en", "pk")[: cupo - apartados]
    )
    return (
        no_encontrados[:apartados]
        + sin_consultar
        + no_encontrados[apartados : cupo - len(sin_consultar)]
    )


def _ya_cuenta_en_el_sat(comprobante: Comprobante) -> bool:
    """La reconsulta lo deja por ligar y vigente: se evalúa como una nueva para ligarse sola."""
    return (
        comprobante.situacion == SituacionDeLaFactura.POR_LIGAR
        and comprobante.del_sat is not None
        and comprobante.del_sat.vigente
    )


def _por_consultar(resultado: Resultado) -> bool:
    """Lo recién guardado y lo repetido «sin consultar»: la subida que lo guardó pudo cortarse
    antes de consultarlo, o el SAT no respondió."""
    if resultado.que_paso == QuePaso.NUEVA:
        return True
    return resultado.que_paso == QuePaso.REPETIDA and resultado.comprobante.sin_consultar


@transaction.atomic
def _guardar(quien, archivos, por_el_script: bool) -> list[Resultado]:
    """Lee todos los XML de la subida y, antes de guardar el primero, toma a los proveedores de
    sus emisores (`proveedores.bloquear_por_rfc`, ADR 0010): la regla se pregunta con ellos
    tomados, así que validarlos, quitarles la validación o cambiarles el RFC espera a la subida, o
    la subida a ellos."""
    with ExitStack() as zips_abiertos:
        piezas = [
            pieza
            for nombre, contenido in archivos
            for pieza in _piezas(nombre, contenido, zips_abiertos)
        ]
        comprobantes = sum(isinstance(pieza, _PorLeer) for pieza in piezas)
        if comprobantes > COMPROBANTES_POR_SUBIDA:
            raise SubidaRechazada(
                f"Una subida lleva a lo más {COMPROBANTES_POR_SUBIDA} comprobantes y esta trae "
                f"{comprobantes}: no se guardó ninguno."
            )
        leidas = [_leer(pieza, por_el_script) for pieza in piezas]
    proveedores.bloquear_por_rfc(leida.rfc_emisor for leida in leidas if isinstance(leida, _Leida))
    guardar = _guardado_de_la_subida()
    resultados = [_subir_uno(quien, leida, por_el_script, guardar) for leida in leidas]
    historial.registrar(quien, _renglon_del_historial(resultados, por_el_script))
    return resultados


def _piezas(nombre: str, contenido, zips_abiertos: ExitStack) -> list[_PorLeer | Resultado]:
    """Lo que trae un archivo de la subida: él mismo si es un XML; si es un ZIP, sus XML y lo que
    de él se rechaza sin abrirse."""
    if isinstance(contenido, bytes):
        contenido = io.BytesIO(contenido)
    if _extension(nombre) != ".zip":
        return [_PorLeer(nombre, partial(contenido.read, BYTES_POR_ARCHIVO))]
    try:
        zip_ = zips_abiertos.enter_context(zips.abrir(contenido, entradas=ARCHIVOS_POR_ZIP))
    except zips.DemasiadasEntradas:
        return [_rechazado(nombre, f"Trae más de {ARCHIVOS_POR_ZIP} archivos: no se abrió.")]
    except _ZIP_ILEGIBLE:
        return [_rechazado(nombre, "No es un ZIP o está dañado: no se abrió.")]
    entradas = [entrada for entrada in zip_.infolist() if not entrada.is_dir()]
    # Lo que el ZIP dice que pesa cada entrada: `zipfile` no descomprime más que eso.
    if sum(entrada.file_size for entrada in entradas) > TOPE_DE_UN_ZIP:
        return [
            _rechazado(
                nombre, f"Descomprimido pesa más de {TOPE_DE_UN_ZIP // 2**20} MB: no se abrió."
            )
        ]
    return [_entrada(f"{nombre}/{entrada.filename}", zip_, entrada) for entrada in entradas]


def _entrada(nombre: str, zip_: zipfile.ZipFile, entrada: zipfile.ZipInfo) -> _PorLeer | Resultado:
    match _extension(entrada.filename):
        case ".xml":
            return _PorLeer(nombre, partial(_leer_del_zip, zip_, entrada))
        case ".zip":
            return _rechazado(nombre, "Es un ZIP dentro del ZIP: no se abrió.")
        case _:
            return _rechazado(nombre, "De un ZIP solo se leen los .xml: este no se abrió.")


def _extension(nombre: str) -> str:
    return PurePosixPath(nombre).suffix.lower()


def _rechazado(nombre: str, motivo: str) -> Resultado:
    return Resultado(nombre, QuePaso.RECHAZADA, motivo=motivo)


class _EntradaDanada(Exception):
    pass


# Lo que levanta `zipfile` al abrir un ZIP dañado o al leer una entrada dañada, cifrada o en una
# versión o compresión que no conoce (un `seek` negativo da ValueError o OSError; la versión y la
# compresión, NotImplementedError, que es un RuntimeError).
_ZIP_ILEGIBLE = (
    zipfile.BadZipFile,
    zlib.error,
    lzma.LZMAError,
    EOFError,
    OSError,
    ValueError,
    RuntimeError,
)


def _leer_del_zip(zip_: zipfile.ZipFile, entrada: zipfile.ZipInfo) -> bytes:
    try:
        with zip_.open(entrada) as abierta:
            return abierta.read(BYTES_POR_ARCHIVO)
    except _ZIP_ILEGIBLE:
        raise _EntradaDanada("Esta entrada del ZIP está dañada: no se leyó.") from None


@dataclass(frozen=True)
class _Leida:
    """Un XML de la subida que se lee como comprobante, todavía sin guardar. De él solo se conserva
    el emisor: leído entero pesa decenas de veces el XML, y una subida lleva 20 en una instancia de
    512 MB. Se vuelve a leer cuando le toca."""

    archivo: str
    contenido: bytes
    rfc_emisor: str


def _leer(pieza: _PorLeer | Resultado, por_el_script: bool) -> _Leida | Resultado:
    """Lee el XML de `pieza`: el comprobante, o por qué se rechaza (no se lee, su sello no
    coincide con lo que trae, o no es una factura, un egreso ni un complemento de pago). El sello
    se verifica antes de tocar la base o el bucket: el XML alterado con el UUID de uno guardado
    sale rechazado, no repetido. El que firmó una autoridad del SAT que esta versión de la app no
    conoce queda «por reintentar» si lo subió el script, para que lo reenvíe cada noche y lo cuente
    como falla; a mano, se rechaza con el mismo motivo. Lleva su código, que es lo que el script
    compara."""
    if isinstance(pieza, Resultado):  # rechazada sin abrirse
        return pieza
    try:
        contenido = pieza.leer()
        leido = lector.leer(contenido)
        sello.verificar(contenido)
    except (_EntradaDanada, lector.CfdiRechazado) as error:
        return _rechazado(pieza.archivo, str(error))
    except sello.SelloInvalido as error:
        por_reintentar = error.reintentar and por_el_script
        return Resultado(
            pieza.archivo,
            QuePaso.POR_REINTENTAR if por_reintentar else QuePaso.RECHAZADA,
            motivo=error.motivo,
            codigo=sello.CODIGO_DE_AUTORIDAD_DESCONOCIDA if error.reintentar else "",
        )
    if leido.tipo not in TipoDeComprobante.values:  # un traslado, una nómina…
        return _rechazado(
            pieza.archivo,
            f"No es una factura, un egreso ni un complemento de pago: es de tipo {leido.tipo}.",
        )
    return _Leida(pieza.archivo, contenido, leido.rfc_emisor)


def _guardado_de_la_subida() -> Callable[[bytes], str]:
    """El guardado de los XML de una subida en el almacenamiento. La primera vez que no responde ya
    no se le vuelve a pedir: cada intento tarda decenas de segundos, con los proveedores de la
    subida tomados."""
    caido = None

    def guardar(contenido: bytes) -> str:
        nonlocal caido
        if caido is None:
            try:
                return archivos.guardar(PREFIJO, contenido, "application/xml")
            except archivos.AlmacenamientoNoDisponible as error:
                caido = error
        raise caido

    return guardar


def _subir_uno(
    quien, leida: _Leida | Resultado, por_el_script: bool, guardar: Callable[[bytes], str]
) -> Resultado:
    if isinstance(leida, Resultado):  # rechazada al leerla
        return leida
    nombre, contenido = leida.archivo, leida.contenido
    leido = lector.leer(contenido)  # `_leer` ya vio que se lee
    ya = Comprobante.objects.filter(uuid=leido.uuid).first()
    if ya is not None:
        return Resultado(nombre, QuePaso.REPETIDA, ya)
    # El que sacó el administrador no vuelve solo: el script lo da por entregado así.
    sacado = sacar_comprobantes.sacado(leido.uuid)
    if sacado is not None and por_el_script:
        return Resultado(
            nombre, QuePaso.RECHAZADA, motivo=sacar_comprobantes.rechazo_del_script(sacado)
        )
    empresa = Empresa.objects.filter(rfc=rfc.limpio(leido.rfc_receptor)).first()
    if empresa is None:  # el script lo sube cuando se dé de alta
        return Resultado(
            nombre,
            QuePaso.POR_REINTENTAR if por_el_script else QuePaso.RECHAZADA,
            motivo=f"El receptor no es una empresa del grupo (RFC {leido.rfc_receptor}).",
        )
    if not proveedores.permite(empresa.rfc, leido.rfc_emisor):  # antes de tocar el bucket
        return Resultado(
            nombre,
            QuePaso.POR_REINTENTAR if por_el_script else QuePaso.RECHAZADA,
            motivo=NO_CUMPLE_LA_REGLA,
        )
    filas = _armar(quien, leido, empresa)
    if motivo := filas.lo_que_no_cabe():
        return Resultado(nombre, QuePaso.RECHAZADA, motivo=motivo)
    try:
        clave = guardar(contenido)
    except archivos.ArchivoRechazado as error:  # el bucket falló o no está configurado
        if por_el_script:  # deshace lo ya guardado de la subida (`_guardar` es atómica)
            raise SubidaInterrumpida(
                f"{error} No se guardó ninguna factura de esta subida."
            ) from error
        return Resultado(nombre, QuePaso.RECHAZADA, motivo=str(error))
    try:
        with transaction.atomic():
            comprobante = filas.guardar(clave)
    except IntegrityError:
        # Otra subida lo guardó al mismo tiempo: este esperó a que terminara.
        ya = Comprobante.objects.filter(uuid=leido.uuid).first()
        if ya is None:
            raise
        return Resultado(nombre, QuePaso.REPETIDA, ya)
    if sacado is not None:  # a mano: vuelve a entrar
        sacar_comprobantes.volvio_a_entrar(quien, sacado, comprobante)
    return Resultado(nombre, QuePaso.NUEVA, comprobante)


def _si_sustituye(quien, resultado: Resultado, *, por_el_script: bool = False) -> Resultado:
    """El resultado de una factura nueva o repetida, ya consultada en el SAT, que se liga sola si
    sustituye a una ligada (`_ligar_si_sustituye`): con el pedido en su motivo. La repetida, si
    sigue por ligar: la subida que la guardó pudo cortarse antes de ligarla, o llegó cuando la
    sustituida aún no estaba ligada. Si dice sustituir a una ligada y no se liga sola, su motivo
    dice por qué (`por_que_no_se_liga_sola`); al script, sin cifras ni folios
    (`NO_SE_LIGO_SOLA`): la razón está en la bandeja."""
    if resultado.que_paso not in (QuePaso.NUEVA, QuePaso.REPETIDA):
        return resultado
    with transaction.atomic():
        intento = _ligar_si_sustituye(quien, resultado.comprobante)
    if intento.dice and not intento.se_ligo and por_el_script:
        return replace(resultado, motivo=NO_SE_LIGO_SOLA)
    return replace(resultado, motivo=intento.dice)


# Lo que el script recibe de una factura que dice sustituir a una ligada y no se ligó sola: ni
# cifras ni folios ajenos (ADR 0033: el token no ve importes).
NO_SE_LIGO_SOLA = "No se ligó sola: queda por ligar; la razón está en la bandeja."


@dataclass(frozen=True)
class _Intento:
    """Lo que pasó al evaluar una factura para ligarla sola: si `se_ligo`, y lo que `dice`: a
    qué pedido se ligó y a qué sustituye o, si dice sustituir a una ligada y no se ligó, por qué;
    "" si no dice sustituir a ninguna ligada, o si alguien más ya la decidió mientras se
    consultaba el SAT."""

    se_ligo: bool = False
    dice: str = ""


def _ligar_si_sustituye(quien, factura: Comprobante) -> _Intento:
    """Liga sola al pedido de lo que sustituye a una factura que se liga sola
    (`por_que_no_se_liga_sola`), a nombre de quien la subió y en el historial de cambios.

    Como `ligar`, bloquea el pedido (primero, ADR 0010) y luego la factura, y ya con los dos
    vuelve a leer todo: pudieron desligar lo que sustituye, o ligar otra que lo sustituye."""
    if factura.tipo != TipoDeComprobante.FACTURA:
        return _Intento()
    pedido, motivo = _liga_sola(factura)
    if pedido is None:
        return _Intento(dice=motivo)
    pedidos.bloquear(pedido)
    factura = _bloquear(factura)
    de_nuevo, motivo = _liga_sola(factura)
    if de_nuevo != pedido:
        return _Intento(dice=motivo)
    sustituidas = _que_sustituye(factura)
    _ligada(quien, factura, pedido, timezone.now())
    sustituye = f"sustituye a {', '.join(f.folio_mostrado for f in sustituidas)}"
    historial.registrar(
        quien,
        f"La factura {factura.folio_mostrado} de {pedido.proveedor} se ligó sola "
        f"al {pedido} de {pedido.obra}: {sustituye}.",
        detalle={"factura": factura.pk, "uuid": factura.uuid, "pedido": pedido.pk},
    )
    return _Intento(se_ligo=True, dice=f"Se ligó sola al {pedido}: {sustituye}.")


def por_que_no_se_liga_sola(quien, factura: Comprobante) -> str:
    """Por qué una factura por ligar que dice sustituir (`cuadre.SUSTITUCION`) a una ligada no se
    liga sola al pedido de esa; "" si no dice sustituir a ninguna ligada. Es lo que dice el
    detalle de la bandeja (ADR 0035); la subida a mano dice lo mismo, y la subida, la bandeja y la
    reconsulta del script la evalúan igual (`_liga_sola`). La que hoy cumple todo para ligarse
    sola y sigue por ligar (pasó a «Vigente» con «Revisar estatus» a mano, que no liga, y ya no
    entra a la reconsulta del script) dice que se liga a mano: «Sustituye a A-1, ligada al pedido
    COD-7: se liga a mano.», o «…, ligada a un pedido de otra obra: …» si `quien` no lo lee
    (`_lee_el_pedido`)."""
    pedido, motivo = _liga_sola(factura)
    if pedido is None:
        return motivo
    sustituidas = [f.folio_mostrado for f in _que_sustituye(factura)]
    ligadas = "ligada" if len(sustituidas) == 1 else "ligadas"
    a_cual = _a_que_pedido(pedido, lo_lee=_lee_el_pedido(quien, pedido))
    return f"Sustituye a {en_lista(sustituidas)}, {ligadas} {a_cual}: se liga a mano."


def _lee_el_pedido(quien, pedido: Pedido) -> bool:
    """Si `quien` lee el folio de `pedido` en la bandeja (`bandeja.LEEN_EL_PEDIDO`, en su obra):
    quien abre los pedidos de esa obra y quien solo lo abre en «Pedidos por facturar» (el
    administrador, todos). Lo preguntan «No se ligó sola» y lo que dejaría de contar en otro
    pedido. «Ligadas» y el rechazo de una ya ligada (`_ya_ligada`) solo se lo nombran a
    quien abre los pedidos de su obra (`acceso.PEDIDOS`)."""
    return bandeja.LEEN_EL_PEDIDO.en(quien, pedido.obra_id)


def _a_que_pedido(pedido: Pedido, *, lo_lee: bool) -> str:
    """A qué pedido está ligada una factura, después de «ligada»: «al pedido COD-7» o, a quien no
    lo lee, «a un pedido de otra obra». Quién lo lee lo decide quien la llama. «Ligadas» arma la
    suya en `compras/facturas.html`, con la liga al pedido y su obra."""
    return f"al {pedido}" if lo_lee else "a un pedido de otra obra"


def _ya_ligada(quien, factura: Comprobante) -> str:
    """Lo que se le dice a `quien` de una factura ligada al rechazar ligarla, marcarla o
    regresarla: «ya está ligada al pedido COD-7», solo si abre los pedidos de esa obra."""
    lo_lee = acceso.PEDIDOS.abre(quien, factura.pedido.obra)
    return f"ya está ligada {_a_que_pedido(factura.pedido, lo_lee=lo_lee)}"


def _liga_sola(factura: Comprobante) -> tuple[Pedido | None, str]:
    """El pedido al que `factura` se ligaría sola y "", o None y por qué no. Se liga sola si
    está por ligar y nada la sustituye; el SAT la reporta exactamente «Vigente»; está en pesos;
    las que sustituye de su mismo emisor y su misma empresa y están ligadas son de un mismo pedido,
    en pesos, y a ninguna la sustituye ya otra ligada (lo que sustituye y sigue por ligar no lo
    impide); no dice sustituir a una ligada de otro emisor o de otra empresa; no consume del
    pedido más que lo que consumen las que sustituye, aunque el SAT ya las cancelara, menos lo que
    hoy restan los egresos que con ella dejarían de restar (`_lo_que_dejaria_de_restar`), más
    `cuadre.UN_PESO`: ligada sola, lo facturado del pedido no sube; a mano se ligaría a ese pedido
    (`_por_que_no_se_liga_a`); y con ella ligada, al pedido no le quedaría facturado de más
    esperando autorización (`_si_con_ella_esperaria`).
    Si varias razones aplican, el motivo es la primera en el orden de la cadena de abajo.
    (None, "") si no está por ligar, si ya está sustituida o si no dice sustituir a ninguna
    ligada."""
    (factura,) = cuadre.con_sustituta([factura])
    if factura.situacion != SituacionDeLaFactura.POR_LIGAR or factura.sustituida:
        return None, ""
    ligadas = _que_sustituye(factura)
    propias = [f for f in ligadas if _del_mismo(f, factura)]
    if not ligadas or factura.cancelado:
        return None, ""
    pedidos_de_las_propias = {f.pedido for f in propias}
    pedido = next(iter(pedidos_de_las_propias)) if len(pedidos_de_las_propias) == 1 else None
    con_ella = cuadre.como_quedaria(pedido, mas=[factura]) if pedido is not None else None
    lo_que_sustituye = sum((f.consume_del_pedido for f in propias), cuadre.CERO)
    if con_ella is not None:
        lo_que_sustituye -= _lo_que_dejaria_de_restar(con_ella)
    motivo = ""
    if propias and factura.consume_del_pedido > lo_que_sustituye + cuadre.UN_PESO:
        motivo = (
            f"Vale {pesos(factura.consume_del_pedido)} y lo que sustituye vale "
            f"{pesos(lo_que_sustituye)}: se liga a mano."
        )
    elif factura.estado != estatus.VIGENTE or factura.sin_consultar:
        motivo = f"El SAT aún no la reconoce como vigente ({factura.estatus})."
    elif len(pedidos_de_las_propias) > 1:
        motivo = "Sustituye facturas de pedidos distintos."
    elif factura.moneda != cuadre.PESOS:
        motivo = f"Está en {_moneda(factura.moneda)}."
    elif any(f.moneda != cuadre.PESOS for f in propias):
        otra = next(f.moneda for f in propias if f.moneda != cuadre.PESOS)
        motivo = f"Lo que sustituye está en {_moneda(otra)}."
    elif pedido is not None and _por_que_no_se_liga_al(pedido):
        motivo = "El pedido ya no está emitido ni cerrado."
    elif len(propias) != len(ligadas):
        motivo = "Dice sustituir un comprobante de otro emisor o de otra empresa: se liga a mano."
    elif any(f.sustituida for f in propias):
        motivo = "Lo que sustituye ya lo sustituye otra factura ligada."
    else:
        motivo = _por_que_no_se_liga_a(factura, pedido) or _si_con_ella_esperaria(pedido, con_ella)
    return (None, motivo) if motivo else (pedido, "")


def _lo_que_dejaria_de_restar(con_ella: cuadre.ComoQuedaria) -> Decimal:
    """Lo que restan hoy del pedido los egresos que dejarían de restar si la factura se le
    ligara (`con_ella`, de `cuadre.como_quedaria`): los que solo acreditan lo que ella
    sustituye. Lo que sustituye vale eso menos: sin descontarlo, ligarla sola subiría lo facturado
    del pedido."""
    return sum((-e.importe for e in con_ella.dejan_de_restar), cuadre.CERO)


# Por qué no se liga sola la sustituta con la que el pedido tendría facturado de más esperando
# autorización (`compras.facturado_de_mas`).
CON_ELLA_ESPERARIA = "Con ella, lo facturado de más del pedido esperaría autorización."


def _si_con_ella_esperaria(pedido: Pedido, con_ella: cuadre.ComoQuedaria) -> str:
    """`CON_ELLA_ESPERARIA` si, con la factura ligada (`con_ella`, de `cuadre.como_quedaria`),
    `pedido` tendría facturado de más esperando autorización (`por_pagar.de_supuestos`); "" si
    no. Ligada sola no la ligaría nadie: quien ligó lo que sustituye, al desligarlo, ya no sería
    autor y autorizaría lo que causó. La sustituta no hereda lo que se le autorizó a la que
    sustituye, así que con ella vuelve a esperar. Queda por ligar: quien la ligue a mano no lo
    autoriza."""
    (lectura,) = por_pagar.de_supuestos(pedido, {"con_ella": con_ella.que_cuentan}).values()
    return CON_ELLA_ESPERARIA if lectura.en_espera else ""


def _moneda(moneda: str) -> str:
    return "dólares" if moneda == "USD" else moneda


def _del_mismo(sustituida: Comprobante, factura: Comprobante) -> bool:
    """Del mismo emisor y de la misma empresa: solo así una factura sustituye a otra."""
    return (sustituida.rfc_emisor, sustituida.empresa_id) == (
        factura.rfc_emisor,
        factura.empresa_id,
    )


def _que_sustituye(factura: Comprobante) -> list[Comprobante]:
    """Las facturas ligadas que `factura` relaciona con `cuadre.SUSTITUCION`, de cualquier
    emisor y empresa, cada una con su pedido y con `sustituida`, por fecha de emisión."""
    return list(
        Comprobante.objects.filter(
            uuid__in=factura.relacionados.filter(tipo_relacion=cuadre.SUSTITUCION).values("uuid"),
            tipo=TipoDeComprobante.FACTURA,
            situacion=SituacionDeLaFactura.LIGADA,
        )
        .annotate(sustituida=cuadre.sustituida())
        .select_related("pedido__empresa", "pedido__obra", "pedido__proveedor")
        .order_by("fecha_emision", "pk")
    )


@dataclass(frozen=True)
class _Filas:
    """Las filas de un comprobante, armadas sin guardar: se revisan antes de tocar el bucket."""

    comprobante: Comprobante
    conceptos: list[tuple[ConceptoDelComprobante, list[ImpuestoDelConcepto]]]
    relacionados: list[CfdiRelacionado]
    documentos_pagados: list[DocumentoPagado]

    def todas(self):
        yield self.comprobante
        for concepto, impuestos in self.conceptos:
            yield concepto
            yield from impuestos
        yield from self.relacionados
        yield from self.documentos_pagados

    def lo_que_no_cabe(self) -> str:
        """Por qué un dato no cabe en su campo (más largo, con más dígitos…); "" si todo cabe.
        La base lo rechazaría a medio guardar."""
        for fila in self.todas():
            for campo in fila._meta.concrete_fields:
                # Un vacío siempre cabe, y no se pregunta: el campo de lista (`ArrayField`, el de
                # `de_mas_autorizado_con`, que nace vacío) truena con TypeError al validar un None.
                try:
                    if (valor := getattr(fila, campo.attname)) is not None:
                        campo.run_validators(valor)
                except ValidationError as error:
                    return (
                        f"No cabe en la app: {campo.verbose_name} del {fila._meta.verbose_name}. "
                        f"{' '.join(error.messages)}"
                    )
        return ""

    def guardar(self, clave: str) -> Comprobante:
        """Las guarda con `clave`, la del XML en el bucket."""
        self.comprobante.xml = clave
        self.comprobante.save(force_insert=True)
        for concepto, impuestos in self.conceptos:
            concepto.save(force_insert=True)
            ImpuestoDelConcepto.objects.bulk_create(impuestos)
        CfdiRelacionado.objects.bulk_create(self.relacionados)
        DocumentoPagado.objects.bulk_create(self.documentos_pagados)
        return self.comprobante


def _armar(quien, leido: lector.Comprobante, empresa: Empresa) -> _Filas:
    es_factura = leido.tipo == TipoDeComprobante.FACTURA
    comprobante = Comprobante(
        uuid=leido.uuid,
        tipo=leido.tipo,
        empresa=empresa,
        rfc_emisor=rfc.limpio(leido.rfc_emisor),
        nombre_emisor=leido.nombre_emisor,
        serie=leido.serie,
        folio=leido.folio,
        # Sin zona: en la de la app se lee con la misma hora que escribió el emisor.
        fecha_emision=timezone.make_aware(leido.fecha_emision),
        fecha_timbrado=leido.fecha_timbrado,
        metodo_pago=leido.metodo_pago,
        forma_pago=leido.forma_pago,
        moneda=leido.moneda,
        tipo_cambio=leido.tipo_cambio,
        subtotal=leido.subtotal,
        descuento=leido.descuento,
        total=leido.total,
        trasladados=leido.trasladados,
        retenidos=leido.retenidos,
        sello=leido.sello_ultimos_8,
        subido_por=quien,
        situacion=SituacionDeLaFactura.POR_LIGAR if es_factura else "",
    )
    return _Filas(
        comprobante,
        [_armar_concepto(comprobante, concepto) for concepto in leido.conceptos],
        [
            CfdiRelacionado(comprobante=comprobante, tipo_relacion=r.tipo_relacion, uuid=r.uuid)
            for r in leido.relacionados
        ],
        [
            DocumentoPagado(
                comprobante=comprobante,
                uuid_factura=d.uuid_factura,
                parcialidad=d.parcialidad,
                importe_pagado=d.importe_pagado,
                saldo_insoluto=d.saldo_insoluto,
            )
            for d in leido.documentos_pagados
        ],
    )


def _armar_concepto(
    comprobante: Comprobante, concepto: lector.Concepto
) -> tuple[ConceptoDelComprobante, list[ImpuestoDelConcepto]]:
    armado = ConceptoDelComprobante(
        comprobante=comprobante,
        clave_prod_serv=concepto.clave_prod_serv,
        no_identificacion=concepto.no_identificacion,
        cantidad=concepto.cantidad,
        clave_unidad=concepto.clave_unidad,
        unidad=concepto.unidad,
        descripcion=concepto.descripcion,
        valor_unitario=concepto.valor_unitario,
        importe=concepto.importe,
        descuento=concepto.descuento,
        objeto_imp=concepto.objeto_imp,
    )
    return armado, [
        ImpuestoDelConcepto(
            concepto=armado,
            es_retencion=es_retencion,
            base=impuesto.base,
            impuesto=impuesto.impuesto,
            tipo_factor=impuesto.tipo_factor,
            tasa_o_cuota=impuesto.tasa_o_cuota,
            importe=impuesto.importe,
        )
        for es_retencion, impuestos in ((False, concepto.traslados), (True, concepto.retenciones))
        for impuesto in impuestos
    ]


def _renglon_del_historial(resultados: list[Resultado], por_el_script: bool) -> str:
    """Cuántos archivos tuvo cada resultado; «por reintentar», solo en las del script."""
    *primeras, ultima = (
        _cuenta_de(que, sum(r.que_paso == que for r in resultados))
        for que in QuePaso
        if por_el_script or que != QuePaso.POR_REINTENTAR
    )
    return (
        f"{'El script de descarga subió' if por_el_script else 'Subió'} "
        f"{_cuantas(len(resultados), 'archivo')} de facturas: {', '.join(primeras)} y {ultima}."
    )


def _cuenta_de(que: QuePaso, cuantas: int) -> str:
    if que == QuePaso.POR_REINTENTAR:  # no lleva plural
        return f"{cuantas} {que.label.lower()}"
    return _cuantas(cuantas, que.label.lower())


def _cuantas(cuantas: int, nombre: str) -> str:
    """«1 nueva», «2 nuevas»: el plural va en la primera palabra."""
    palabra, espacio, resto = nombre.partition(" ")
    return f"{cuantas} {palabra}{'' if cuantas == 1 else 's'}{espacio}{resto}"


# El estatus en el SAT.

# Lo que se espera al SAT: por consulta y, al subir o al revisar varios, todas juntas. Gunicorn no
# corta una petición lenta (`gunicorn.conf.py`): este es el tope de la espera al SAT.
SEGUNDOS_POR_CONSULTA = 5
SEGUNDOS_PARA_CONSULTAR = 25

# Los campos de la respuesta del SAT en `Comprobante`.
_DEL_SAT = ("codigo_estatus", "estado", "es_cancelable", "estatus_cancelacion", "validacion_efos")


@dataclass(frozen=True)
class Revision:
    comprobantes: int  # cuántos se revisaron
    respondidos: int  # por cuántos respondió el SAT


def revisar_estatus(comprobantes) -> Revision:
    """Consulta al SAT, al momento, el estatus de `comprobantes` (con su empresa) y guarda cada
    respuesta con la hora en que llegó. Al que el SAT no responde, o que ya no alcanza el tiempo,
    se le queda el que tenía: «sin consultar» si nunca se consultó. Al que salió de la app mientras
    tanto no se le guarda nada. Ocupa un lugar del SAT mientras consulta; sin lugar,
    `estatus.SatOcupado` sin consultar ni guardar nada. Sin comprobantes no lo ocupa."""
    comprobantes = list(comprobantes)
    respuestas = estatus.consultar(
        [_pregunta(c) for c in comprobantes],
        por_consulta=SEGUNDOS_POR_CONSULTA,
        en_total=SEGUNDOS_PARA_CONSULTAR,
    )
    for comprobante, respuesta in zip(comprobantes, respuestas, strict=True):
        if respuesta is None:
            continue
        for campo in _DEL_SAT:
            largo = Comprobante._meta.get_field(campo).max_length
            setattr(comprobante, campo, getattr(respuesta, campo)[:largo])
        comprobante.consultado_en = timezone.now()
        # Por su pk y no con `save`: si salió de la app mientras se consultaba (su proveedor
        # perdió la validación), no hay qué guardar y no es un error.
        Comprobante.objects.filter(pk=comprobante.pk).update(
            **{campo: getattr(comprobante, campo) for campo in [*_DEL_SAT, "consultado_en"]}
        )
    return Revision(len(comprobantes), sum(respuesta is not None for respuesta in respuestas))


def revisar_estatus_del_pedido(pedido: Pedido) -> Revision:
    """`revisar_estatus` de los comprobantes de los que dependen las cifras del cuadre de
    `pedido` (`cuadre.de_los_que_depende`)."""
    return revisar_estatus(cuadre.de_los_que_depende(pedido))


@dataclass(frozen=True)
class RevisionConSuCadena(Revision):
    cadena: list[Comprobante]  # las otras de su cadena de sustituciones, por fecha de emisión


def revisar_estatus_con_su_cadena(factura: Comprobante) -> RevisionConSuCadena:
    """`revisar_estatus` de `factura` y de las otras de su cadena de sustituciones
    (`cuadre.cadena`), todas por fecha de emisión: si el SAT canceló una sustituta, la que ella
    sustituía vuelve a contar, y de su estatus depende que cuente de verdad."""
    otras = cuadre.cadena(factura)
    revision = revisar_estatus(sorted([factura, *otras], key=lambda f: (f.fecha_emision, f.pk)))
    return RevisionConSuCadena(
        comprobantes=revision.comprobantes, respondidos=revision.respondidos, cadena=otras
    )


@dataclass(frozen=True)
class RevisionDeLasMarcadas(Revision):
    # Alguno de los revisados dejó de contar en el SAT (cancelado o no encontrado) o volvió a
    # contar: las cifras de la pantalla de ligar cambiaron. De «sin consultar» a «Vigente» no
    # cambia ninguna.
    cambiaron_las_cifras: bool


def revisar_estatus_de_las_marcadas(
    pedido: Pedido, marcadas: list[Comprobante]
) -> RevisionDeLasMarcadas:
    """`revisar_estatus`, para «Revisar estatus de las marcadas» de la barra de `pedido` en
    «Pedidos por facturar»: primero las `marcadas` con sus cadenas de sustituciones
    (`cuadre.cadenas`); después
    los egresos que empezarían a restar del pedido con cada marcada sola o con todas juntas
    (`cuadre.como_quedarian`: los que nombran sus filas o la suma) y, de cada uno, los que van
    después de él en su cadena (`lo_siguen`). Cada grupo por fecha de emisión, y nada más: ni las
    ligadas ni otros egresos. Como `revisar_estatus`, fuera de una transacción y sin candados.
    Lee en un número fijo de consultas, sean cuantas sean las marcadas; cada respuesta del SAT se
    guarda en la suya (`revisar_estatus`)."""
    if not marcadas:
        return RevisionDeLasMarcadas(0, 0, cambiaron_las_cifras=False)
    primero = {f.pk for f in [*marcadas, *cuadre.cadenas(marcadas)]}
    supuestos = [cuadre.Supuesto(pedido, {m}) for m in marcadas]
    supuestos.append(cuadre.Supuesto(pedido, marcadas))
    egresos = [
        cambia.egreso
        for como in cuadre.como_quedarian(supuestos).values()
        for cambia in como.empiezan_a_restar
    ]
    despues = {e.pk for e in egresos} | {pk for e in egresos for pk in e.lo_siguen}
    leidos = Comprobante.objects.select_related("empresa").in_bulk(primero | despues)

    def por_fecha(pks: set[int]) -> list[Comprobante]:
        return sorted(
            (leidos[pk] for pk in pks if pk in leidos), key=lambda c: (c.fecha_emision, c.pk)
        )

    comprobantes = por_fecha(primero) + por_fecha(despues - primero)
    antes = [c.no_cuenta_en_el_sat for c in comprobantes]
    revision = revisar_estatus(comprobantes)
    return RevisionDeLasMarcadas(
        revision.comprobantes,
        revision.respondidos,
        cambiaron_las_cifras=antes != [c.no_cuenta_en_el_sat for c in comprobantes],
    )


def _pregunta(comprobante: Comprobante) -> estatus.Pregunta:
    return estatus.Pregunta(
        rfc_emisor=comprobante.rfc_emisor,
        rfc_receptor=comprobante.empresa.rfc,  # la empresa es la de su RFC receptor
        total=comprobante.total,
        uuid=comprobante.uuid,
        sello=comprobante.sello,
    )


# Ligar.

# Los pedidos a los que se liga una factura: los emitidos (con folio) y los cerrados.
PEDIDOS_QUE_SE_LIGAN = bandeja.PEDIDOS_QUE_SE_LIGAN

# La clase del formulario de ligar (el de la barra de «Pedidos por facturar») en el registro común
# del doble envío: con el pk del pedido, es su formulario (`formulario_de_ligar`). Conserva el
# nombre de la pantalla donde nació: los tokens ya guardados lo llevan.
LIGAR_FACTURAS = "ligar facturas al pedido"

# Lo que dice `ligar_varias` de una marcada que quien liga ya no ve o que salió de la app: nada
# que la delate (ni su folio, su UUID, su pedido o su obra).
NO_DISPONIBLE = "Una factura que marcaste ya no está disponible."

# Lo que dice `ligar_varias` si no le llega ninguna factura.
MARCA_LAS_FACTURAS = "Marca las facturas que vas a ligar."


class FacturaRechazada(Exception):
    """La factura no se puede ligar; el mensaje es para quien lo intentó."""


@dataclass(frozen=True)
class Motivo:
    """Por qué no se liga una de las facturas de `ligar_varias`: el texto para quien liga, la
    factura (None si ya no está disponible: no se delata) y, si otra la sustituye, esa
    (`sustituta`), que se liga en su lugar."""

    texto: str
    factura: Comprobante | None = None
    sustituta: Comprobante | None = None


class NoSeLigoNinguna(Exception):
    """`ligar_varias` no ligó ninguna: alguna no se liga (`motivos`, cada una con el suyo, en
    el orden en que se habrían ligado y al final las que ya no están disponibles) o las cifras del
    pedido cambiaron desde que se leyó su huella (`cifras_cambiaron`), o las dos cosas."""

    def __init__(self, motivos: list[Motivo], *, cifras_cambiaron: bool):
        textos = [m.texto for m in motivos]
        super().__init__(" ".join(textos) or "Las cifras del pedido cambiaron.")
        self.motivos = motivos
        self.cifras_cambiaron = cifras_cambiaron


@dataclass(frozen=True)
class Ligadas:
    """Lo que ligó `ligar_varias`: las facturas, en el orden en que se ligaron, y la falta por
    facturar con que quedó el pedido (`cuadre.Cuadre.falta_por_facturar`). `en_otros_pedidos`: lo
    que se le dice a quien ligó de cada ligada a otro pedido que ellas sustituyen y así dejó de
    contar, y de la que ya no contaba y tiene pagos en otro (`dejan_de_contar`)."""

    facturas: list[Comprobante]
    falta_por_facturar: Decimal
    en_otros_pedidos: list[str]


@transaction.atomic
def ligar(quien, factura: Comprobante, pedido: Pedido) -> None:
    """Liga a `pedido` una factura por ligar: queda ligada, con quién y cuándo, y en el historial
    de cambios. Un pedido lleva las facturas que haga falta. Es el caso de uno de `ligar_varias`,
    con sus reglas y sus textos (`_por_que_no_se_liga`), sin huella, sin token y sin preguntar
    si quien liga la ve.

    `FacturaRechazada`, sin cambiar nada, con el primero de sus motivos en el orden de siempre
    (#137: «los mismos motivos de hoy»): si es un egreso o un complemento de pago, si quien liga
    no puede en la obra del pedido, si ya no está por ligar, si el SAT la reporta cancelada, si
    otra la sustituye (`cuadre.con_sustituta`: se liga esa), o si el pedido es de otra empresa,
    de otro proveedor o no está emitido ni cerrado. `Comprobante.DoesNotExist` si la factura
    salió de la app mientras se esperaba su candado.

    Bloquea el pedido (primero, ADR 0010) y luego la factura: dos que la ligan a la vez se forman
    en fila y la segunda ya no la encuentra por ligar."""
    pedidos.bloquear(pedido)
    (factura,) = cuadre.con_sustituta([_bloquear(factura)])
    motivo = (
        _por_su_tipo(factura)
        or _sin_permiso(quien, pedido)
        or _por_que_no_se_liga(quien, factura, pedido)
    )
    if motivo:
        raise FacturaRechazada(motivo)
    esperaba = por_pagar.de(pedido).en_espera
    _ligar(quien, factura, pedido, timezone.now())
    _avisar_si_espera_mas(quien, pedido, esperaba)


@transaction.atomic
def ligar_varias(
    quien, pedido: Pedido, facturas: Iterable[int], huella_vista: str | None, *, token=None
) -> Ligadas:
    """Liga a `pedido` las facturas de `facturas` (sus pk, como llegaron), todas o ninguna, con
    las reglas de `ligar`, si sus cifras siguen como las dice `huella_vista` (`huella`, leída
    al pintar la pantalla): todas a la misma hora, en el orden de su fecha de emisión, su fecha de
    subida y su pk, cada una con su renglón en el historial de cambios. Devuelve lo que ligó, la
    falta por facturar con que quedó el pedido y lo que se avisa de otros pedidos (`Ligadas`).

    `NoSeLigoNinguna`, sin cambiar nada, si alguna no se liga o si las cifras cambiaron, aunque el
    cambio se compense; `FacturaRechazada` si no llegó ninguna, si quien liga no puede en la obra
    del pedido o si el pedido ya no está emitido ni cerrado.

    Bloquea el pedido una vez (primero, ADR 0010), aparta el token de su formulario
    (`formulario_de_ligar`, `doble_envio.apartar`: `YaSeEnvio` si ya ligó, `Caduco` si es de
    otro formulario) y luego toma todas las facturas por pk en una sola consulta, solo sus filas:
    dos tandas que comparten facturas, en cualquier orden, se forman en fila sin interbloquearse,
    y la segunda ve lo que ligó la primera. La que salió de la app mientras se esperaba su
    candado ya no viene, y dice, como la que quien liga no ve, `NO_DISPONIBLE`."""
    pks = list(dict.fromkeys(facturas))
    if not pks:
        raise FacturaRechazada(MARCA_LAS_FACTURAS)
    _tomar_el_pedido(quien, pedido, token)
    cifras_cambiaron = huella(cuadre.de(pedido)) != huella_vista
    esperaba = por_pagar.de(pedido).en_espera
    tomadas = bloquear_varias(pks)
    que_ve = set(
        bandeja.visibles(quien).filter(pk__in=[f.pk for f in tomadas]).values_list("pk", flat=True)
    )
    las_que_ve = [f for f in tomadas if f.pk in que_ve]
    # Antes de ligarlas: después, lo que sustituyen ya no cuenta ni se lee qué tenía pagado.
    dejan = cuadre.como_quedaria(pedido, mas=las_que_ve).dejan_de_contar
    en_otros = dejan_de_contar(quien, [d for d in dejan if d.de_otro_pedido])
    ligadas = _ligar_las_tomadas(
        quien,
        pedido,
        las_que_ve,
        no_disponibles=len(pks) - len(que_ve),
        cifras_cambiaron=cifras_cambiaron,
    )
    _avisar_si_espera_mas(quien, pedido, esperaba)
    return Ligadas(ligadas, cuadre.de(pedido).falta_por_facturar, [texto for _, texto in en_otros])


def dejan_de_contar(
    quien, dejan: Iterable[cuadre.FacturaQueDejaDeContar]
) -> list[tuple[Comprobante, str]]:
    """Lo que se le dice a `quien` de cada ligada que dejaría de contar al ligar lo marcado (las de
    `cuadre.ComoQuedaria.dejan_de_contar`), en su orden: «A-1 deja de contar: la sustituye S-1» o,
    de la ligada a otro pedido, «A-1, del COD-7, deja de contar: la sustituye S-1; lo pagado de A-1
    se queda en el COD-7». Lo pagado, solo si lo hay: algún pago nombra a A-1
    (`cuadre.pagado_a_las_facturas`), aunque un egreso ya la haya dejado en cero, o algo de lo
    pagado al COD-7 le toca (`por_pagar.Documento.pagado`, también de un pago sin factura). De la
    que ya no contaba y tiene pagos en el COD-7, «A-1, por ligar, tiene pagos en el COD-7: la
    sustituye S-1 y lo pagado se queda en el COD-7», con su situación si ya se desligó de él o, si
    sigue ligada, «cancelada en el SAT» o «que el SAT no encuentra». A quien no lee ese pedido
    (`_lee_el_pedido`) no se lo nombra. Sin importes. Un número fijo de consultas, y solo si hay
    alguna de otro pedido."""
    dejan = list(dejan)
    de_otros = [d.factura for d in dejan if d.de_otro_pedido]
    prefetch_related_objects(
        de_otros, "pedido__empresa", "pedido__renglones", "ultimo_pedido__empresa"
    )
    ligadas = [d.factura for d in dejan if d.de_otro_pedido and not d.ya_no_contaba]
    con_pago = set(cuadre.pagado_a_las_facturas(ligadas)) | {
        documento.factura.pk
        for lectura in por_pagar.de_varios({f.pedido for f in ligadas}).values()
        for documento in lectura.facturas
        if documento.pagado > 0
    }

    def dice(deja: cuadre.FacturaQueDejaDeContar) -> str:
        if not deja.de_otro_pedido:
            return str(deja)
        factura, sustituta = deja.factura.folio_mostrado, deja.sustituta.folio_mostrado
        folio = deja.su_pedido.folio if _lee_el_pedido(quien, deja.su_pedido) else None
        se_queda_en = f"el {folio}" if folio else "ese pedido"
        if deja.ya_no_contaba:
            donde = f"el {folio}" if folio else "un pedido de otra obra"
            return (
                f"{factura}, {_por_que_no_contaba(deja.factura)}, tiene pagos en {donde}: la "
                f"sustituye {sustituta} y lo pagado se queda en {se_queda_en}"
            )
        del_pedido = f"del {folio}" if folio else "de un pedido de otra obra"
        texto = f"{factura}, {del_pedido}, deja de contar: la sustituye {sustituta}"
        if deja.factura.pk in con_pago:
            texto += f"; lo pagado de {factura} se queda en {se_queda_en}"
        return texto

    return [(d.factura, dice(d)) for d in dejan]


def _por_que_no_contaba(factura: Comprobante) -> str:
    """Cómo está una sustituida que ya no contaba (`cuadre.FacturaQueDejaDeContar.ya_no_contaba`),
    para decirlo tras su folio: sin liga, su situación; ligada, lo que dice de ella el SAT."""
    if factura.situacion == SituacionDeLaFactura.POR_LIGAR:
        return "por ligar"
    if factura.situacion == SituacionDeLaFactura.NO_ES_DE_PEDIDO:
        return "marcada como «no es de pedido»"
    return "cancelada en el SAT" if factura.cancelado else "que el SAT no encuentra"


def _avisar_si_espera_mas(quien, pedido: Pedido, esperaba: Decimal) -> None:
    """Si lo que se acaba de ligar deja facturado de más en espera de autorización
    (`compras.facturado_de_mas`) por encima de lo que ya esperaba (`esperaba`, leído antes de
    ligar), un aviso por tanda, sin montos, a quienes lo autorizan (`quienes_autorizan`): no a
    quien creó el pedido ni a quien ligó alguna de sus facturas, salvo dirección. La ligada que no
    le agrega nada a lo que espera (la que no es en pesos) no vuelve a avisar."""
    # `facturado_de_mas` importa este módulo (`bloquear_las_ligadas`): importarlo arriba lo
    # cargaría a medias.
    from compras import facturado_de_mas

    lectura = por_pagar.de(pedido)
    if lectura.en_espera <= esperaba:
        return
    avisos.avisar(
        pedido.obra,
        f"El {pedido} tiene facturado de más por autorizar: lo que pasa de lo pedido espera "
        "autorización.",
        a=facturado_de_mas.quienes_autorizan(pedido, lectura, excepto=quien),
        de=quien,
        enlace=reverse("compras:pedido", args=[pedido.pk]),
        abre=acceso.PEDIDOS.abre,
    )


def _tomar_el_pedido(quien, pedido: Pedido, token=None) -> None:
    """El primer paso de `ligar_varias`: bloquea `pedido` (primero, ADR 0010), aparta `token`,
    si lo hay, para su formulario (`doble_envio.apartar`) y pregunta, una sola vez, lo que no
    depende de cada factura: `FacturaRechazada` si `quien` no liga en la obra del pedido o si el
    pedido no está emitido ni cerrado."""
    pedidos.bloquear(pedido)
    doble_envio.apartar(token, formulario_de_ligar(pedido), quien)
    if motivo := _sin_permiso(quien, pedido) or _por_que_no_se_liga_al(pedido):
        raise FacturaRechazada(motivo)


def _sin_permiso(quien, pedido: Pedido) -> str:
    """Por qué `quien` no liga facturas a `pedido`: no liga en su obra; "" si sí."""
    if not acceso.LIGAN_FACTURAS.en(quien, pedido.obra):
        return f"No puedes ligar facturas a los pedidos de {pedido.obra}."
    return ""


def _ligar_las_tomadas(
    quien,
    pedido: Pedido,
    tomadas: Iterable[Comprobante],
    *,
    no_disponibles: int = 0,
    cifras_cambiaron: bool = False,
) -> list[Comprobante]:
    """El segundo paso de `ligar_varias`, con el pedido tomado (`_tomar_el_pedido`) y cada
    factura de `tomadas` con su candado: las liga todas o ninguna, a la misma hora y en el orden
    de su fecha de emisión, su fecha de subida y su pk, y las devuelve en ese orden.
    `NoSeLigoNinguna`, sin cambiar nada, con el motivo de cada una que no se liga
    (`_por_que_no_se_liga`), un `NO_DISPONIBLE` por cada una de `no_disponibles` y
    `cifras_cambiaron`."""
    en_orden = sorted(cuadre.con_sustituta(tomadas), key=lambda f: f.antiguedad)
    motivos = [
        Motivo(motivo, f, f.sustituida_por)
        for f in en_orden
        if (motivo := _por_que_no_se_liga(quien, f, pedido))
    ]
    motivos += [Motivo(NO_DISPONIBLE)] * no_disponibles
    if motivos or cifras_cambiaron:
        raise NoSeLigoNinguna(motivos, cifras_cambiaron=cifras_cambiaron)
    hora = timezone.now()  # la de toda la tanda: se toma una vez
    for factura in en_orden:
        _ligar(quien, factura, pedido, hora)
    return en_orden


def huella(del_cuadre: cuadre.Cuadre) -> str:
    """La huella de las cifras de un pedido, de su cuadre: los pk de sus ligadas que cuentan, los
    de sus egresos que restan y su total con IVA de lo que sigue pedido. Lo recibido no entra. El
    formulario de ligar la lleva como se leyó al pintar, y `ligar_varias` la compara con la de la
    base: cambia con lo facturado, el total o el conjunto de ligadas, aunque se compense."""
    cuentan = del_cuadre.que_cuentan
    de = {
        tipo: ",".join(str(pk) for pk in sorted(c.pk for c in cuentan if c.tipo == tipo))
        for tipo in (TipoDeComprobante.FACTURA, TipoDeComprobante.EGRESO)
    }
    return (
        f"facturas:{de[TipoDeComprobante.FACTURA]};egresos:{de[TipoDeComprobante.EGRESO]};"
        f"total:{del_cuadre.pedido:.2f}"
    )


def formulario_de_ligar(pedido: Pedido) -> doble_envio.Formulario:
    """El formulario de ligar a `pedido` (la barra de «Pedidos por facturar»), como formulario
    del registro común del doble envío."""
    return doble_envio.Formulario(LIGAR_FACTURAS, pedido.pk)


def bloquear_varias(pks: list[int]) -> list[Comprobante]:
    """Las facturas de `pks` que siguen en la app, con su candado, en una sola consulta y en el
    orden de su pk: solo sus filas (ADR 0010). La toman `ligar_varias` y registrar un pago a un
    proveedor (`compras.pagos.registrar_transferencia`), después del pedido o los pedidos. La que
    salió de la app mientras se esperaba su candado ya no viene. Su pedido y su obra se leen
    después, ya con el candado: con la fila que otro acaba de ligar, un `select_related` en la
    consulta del candado traería el pedido de antes (ninguno)."""
    tomadas = list(
        Comprobante.objects.select_for_update(of=("self",)).filter(pk__in=pks).order_by("pk")
    )
    prefetch_related_objects(tomadas, "pedido__obra")
    return tomadas


def _por_que_no_se_liga(quien, factura: Comprobante, pedido: Pedido) -> str:
    """Por qué `factura` (con `sustituida`, `cuadre.con_sustituta`) no se liga a `pedido`,
    al que `quien` ya puede ligar (`_tomar_el_pedido` en `ligar_varias`, `_sin_permiso` en
    `ligar`); "" si sí. Una ligada a un pedido de una obra cuyos pedidos `quien` no abre no nombra
    ese pedido, como en «Ligadas»."""
    if motivo := _por_su_tipo(factura):
        return motivo
    folio = factura.folio_mostrado
    if factura.situacion == SituacionDeLaFactura.LIGADA:
        return f"La factura {folio} {_ya_ligada(quien, factura)}."
    if factura.situacion != SituacionDeLaFactura.POR_LIGAR:
        return (
            f"La factura {folio} está marcada como «no es de pedido»: regrésala a por ligar "
            "para ligarla."
        )
    if motivo := ya_no_se_liga(factura):
        return motivo
    return _por_que_no_se_liga_a(factura, pedido)


def _por_su_tipo(factura: Comprobante) -> str:
    """Por qué `factura` no se liga a ningún pedido por lo que es: un egreso o un complemento de
    pago; "" si es una factura."""
    if factura.tipo == TipoDeComprobante.EGRESO:
        return "Un egreso no se liga a un pedido: sigue a las facturas que relaciona."
    if factura.tipo == TipoDeComprobante.COMPLEMENTO_DE_PAGO:
        return "Un complemento de pago no se liga a un pedido: sigue a las facturas que paga."
    return ""


def ya_no_se_liga(factura: Comprobante) -> str:
    """Por qué una factura por ligar ya no se liga a ningún pedido: el SAT la reporta cancelada, o
    no la encuentra (hasta que la reconozca), u otra la sustituye (con `sustituida_por`, de
    `cuadre.con_sustituta`): se liga esa. "" si nada de eso. Es el motivo con que se rechaza
    ligarla, y el que la pestaña pone junto a la marcada que ya no se liga."""
    folio = factura.folio_mostrado
    if factura.cancelado:
        return f"La factura {folio} está cancelada en el SAT: ya no se liga."
    if factura.no_encontrado:
        return (
            f"La factura {folio} no está en el SAT (No Encontrado): no se liga hasta que el SAT "
            "la reconozca."
        )
    if factura.sustituida_por is not None:
        sustituta = factura.sustituida_por.folio_mostrado
        return (
            f"La factura {folio} está sustituida por {sustituta}: ya no se liga. Liga {sustituta} "
            "en su lugar."
        )
    return ""


def _por_que_no_se_liga_a(factura: Comprobante, pedido: Pedido) -> str:
    """A qué pedido se liga una factura, a mano o sola: uno de su misma empresa y su mismo
    proveedor (el del RFC del emisor), emitido o cerrado. Por qué no a `pedido`; "" si sí."""
    if pedido.empresa_id != factura.empresa_id:
        return f"El {pedido} es de {pedido.empresa} y la factura, de {factura.empresa}."
    if pedido.proveedor.rfc != factura.rfc_emisor:
        return (
            f"El {pedido} es a {pedido.proveedor} y la factura la emitió otro RFC "
            f"({factura.rfc_emisor})."
        )
    return _por_que_no_se_liga_al(pedido)


def _por_que_no_se_liga_al(pedido: Pedido) -> str:
    """Por qué a `pedido` no se le liga ninguna factura (no está emitido ni cerrado); "" si sí."""
    if pedido.estado not in PEDIDOS_QUE_SE_LIGAN:
        return (
            f"El {pedido} está {pedido.get_estado_display().lower()}: solo se ligan pedidos "
            "emitidos o cerrados."
        )
    return ""


def _ligar(quien, factura: Comprobante, pedido: Pedido, hora) -> None:
    """La liga a `pedido` a la `hora` dada y lo deja en el historial de cambios."""
    _ligada(quien, factura, pedido, hora)
    historial.registrar(
        quien,
        f"Ligó la factura {factura.folio_mostrado} de {pedido.proveedor} al "
        f"{pedido} de {pedido.obra}.",
        detalle={"factura": factura.pk, "uuid": factura.uuid, "pedido": pedido.pk},
    )


def _ligada(quien, factura: Comprobante, pedido: Pedido, hora) -> None:
    """La deja ligada a `pedido`, con quién y a qué `hora`: la de su tanda, o la suya."""
    factura.situacion = SituacionDeLaFactura.LIGADA
    factura.pedido = pedido
    factura.decidida_por = quien
    factura.decidida_en = hora
    factura.save(update_fields=["situacion", "pedido", "decidida_por", "decidida_en"])


# Marcar, regresar y desligar.


@transaction.atomic
def marcar(quien, factura: Comprobante) -> None:
    """Marca una factura por ligar como «no es de pedido», sin motivo: queda con quién y cuándo,
    y en el historial de cambios."""
    factura = _bloquear(factura)
    _exigir_que_este(quien, factura, SituacionDeLaFactura.POR_LIGAR)
    factura.situacion = SituacionDeLaFactura.NO_ES_DE_PEDIDO
    factura.decidida_por = quien
    factura.decidida_en = timezone.now()
    factura.save(update_fields=["situacion", "decidida_por", "decidida_en"])
    historial.registrar(
        quien,
        f"Marcó la factura {factura.folio_mostrado} de {_emisor(factura)} como «no es de pedido».",
        detalle={"factura": factura.pk, "uuid": factura.uuid},
    )


@transaction.atomic
def regresar(quien, factura: Comprobante) -> None:
    """Regresa a por ligar una factura marcada como «no es de pedido»; queda en el historial de
    cambios."""
    factura = _bloquear(factura)
    _exigir_que_este(quien, factura, SituacionDeLaFactura.NO_ES_DE_PEDIDO)
    _por_ligar(factura)
    historial.registrar(
        quien,
        f"Regresó a por ligar la factura {factura.folio_mostrado} de {_emisor(factura)}.",
        detalle={"factura": factura.pk, "uuid": factura.uuid},
    )


@transaction.atomic
def desligar(quien, factura: Comprobante, pedido: Pedido) -> None:
    """Regresa a por ligar una factura ligada a `pedido`, el de la pantalla desde la que se
    desliga, y lo ya facturado de ese pedido baja; queda en el historial de cambios.
    `FacturaRechazada`, sin cambiar nada, si ya no está ligada a `pedido` (ya se desligó, o la
    ligaron a otro entre un envío y otro: el motivo no nombra ese otro pedido ni su obra) o si
    quien desliga no liga en su obra. No compara las cifras con las que se vieron al pintar.

    Bloquea el pedido de ahora de la factura (primero, ADR 0010) y luego la factura, y compara
    ese pedido con `pedido`."""
    de_ahora = Pedido.objects.filter(facturas=factura.pk).first()
    if de_ahora is not None:
        pedidos.bloquear(de_ahora)
    factura = _bloquear(factura)
    if factura.tipo != TipoDeComprobante.FACTURA:
        raise FacturaRechazada(f"El comprobante {factura.folio_mostrado} no es una factura.")
    if factura.situacion != SituacionDeLaFactura.LIGADA or factura.pedido_id != pedido.pk:
        raise FacturaRechazada(
            f"La factura {factura.folio_mostrado} ya no está ligada a este pedido."
        )
    if de_ahora is None or de_ahora.pk != pedido.pk:  # la ligaron a él mientras esperaba
        raise FacturaRechazada(
            f"La factura {factura.folio_mostrado} cambió de pedido mientras la "
            "desligabas: vuelve a intentarlo."
        )
    pedido = de_ahora
    if not acceso.LIGAN_FACTURAS.en(quien, pedido.obra):
        raise FacturaRechazada(f"No puedes desligar facturas de los pedidos de {pedido.obra}.")
    _por_ligar(factura)
    historial.registrar(
        quien,
        f"Desligó la factura {factura.folio_mostrado} de {_emisor(factura)} del "
        f"{pedido} de {pedido.obra}.",
        detalle={"factura": factura.pk, "uuid": factura.uuid, "pedido": pedido.pk},
    )


@dataclass(frozen=True)
class LoPagado:
    """Cómo quedaría lo pagado de uno de los documentos de lo por pagar de un pedido
    (`por_pagar.Documento`: una factura que sigue ligada, o lo por facturar) al desligar otra
    factura, junto a cómo está hoy."""

    documento: por_pagar.Documento  # como quedaría
    hoy: por_pagar.Documento | None  # como está hoy; None, si hoy no lo hay (lo por facturar)

    @property
    def clave(self) -> str:
        """Su marca en la pantalla: el pk de la factura, o «por_facturar»."""
        factura = self.documento.factura
        return "por_facturar" if factura is None else str(factura.pk)

    @property
    def nombre(self) -> str:
        """«CV-1105», o «Lo pedido aún sin factura ($40,159.20)»: lo por facturar, con el término
        de la pestaña (ticket #167); Pagos sigue diciendo «lo por facturar»."""
        factura = self.documento.factura
        if factura is None:
            return f"Lo pedido aún sin factura ({pesos(self.documento.cobra)})"
        return factura.folio_mostrado

    @property
    def como_queda(self) -> str:
        return como_va(self.documento)

    @property
    def como_esta(self) -> str | None:
        """Cómo está hoy, solo si cambia."""
        if self.hoy is None or como_va(self.hoy) == self.como_queda:
            return None
        return como_va(self.hoy)


@dataclass(frozen=True)
class AlDesligar:
    """Lo que movería desligar una ligada de su pedido (`al_desligar`): el aviso antes de
    confirmar."""

    factura: Comprobante
    # Las fechas que contabilidad le puso en Pagos y que se borrarían: (cuál, el día).
    fechas: list[tuple[str, datetime.date]]
    # Los egresos que hoy restan y ya no restarían (`cuadre.ComoQuedaria.dejan_de_restar`).
    dejan_de_restar: list[cuadre.EgresoQueCambia]
    # Lo pagado, aplicado otra vez (ADR 0029) sin lo que nombra a la factura: cada factura que
    # seguiría ligada y contaría, y lo por facturar.
    pagado: list[LoPagado]
    a_favor: Decimal
    # Lo de los pagos que nombran a la factura, en uno de los dos: se va con ella y, mientras esté
    # por ligar, no cuenta en ninguna obra; o, si ella no contaría ya desligada
    # (`cuadre.ComoQuedaria.desligadas_que_no_contarian`), se queda en el pedido.
    se_va: Decimal
    se_queda: Decimal

    @property
    def las_fechas(self) -> str:
        """«el vencimiento 15 Ene 2027 y la fecha programada 22 Ene 2027»: las de `fechas`, como
        las dice el aviso."""
        return en_lista([f"{cual} {date(dia, 'j M Y')}" for cual, dia in self.fechas])


def al_desligar(pedido: Pedido, ligadas: list[Comprobante]) -> dict[int, AlDesligar]:
    """Lo que movería desligar cada una de `ligadas` (las de `pedido`), por su pk, sin escribir
    nada: cómo quedaría el pedido sin ella (`cuadre.como_quedarian`, en un solo lote) y lo por
    pagar de lo que contaría entonces (`por_pagar.de_supuestos`), contra lo por pagar de hoy.
    Lo que nombra a la factura se va con ella (`se_va`): no queda en lo pagado del pedido. Lo de una
    que, ya por ligar, no contaría se queda en él (`se_queda`), también si hoy, ligada, cuenta
    porque la que la sustituye sigue por ligar. Un número fijo de consultas, sean cuantas sean."""
    if not ligadas:
        return {}
    supuestos = {f.pk: cuadre.Supuesto(pedido, menos=[f]) for f in ligadas}
    quedarian = cuadre.como_quedarian(supuestos.values())
    se_van = {
        pk: [pk]
        for pk, s in supuestos.items()
        if pk not in quedarian[s].desligadas_que_no_contarian
    }
    despues = por_pagar.de_supuestos(
        pedido,
        {pk: quedarian[s].que_cuentan for pk, s in supuestos.items()},
        se_van=se_van,
    )
    nombran = cuadre.pagado_a_las_facturas(ligadas)
    hoy = {_de_cual(d): d for d in por_pagar.de(pedido).documentos}
    return {
        f.pk: AlDesligar(
            factura=f,
            fechas=[
                (cual, dia)
                for cual, dia in (
                    ("el vencimiento", f.vencimiento_puesto),
                    ("la fecha programada", f.programada_puesta),
                )
                if dia is not None
            ],
            dejan_de_restar=quedarian[supuestos[f.pk]].dejan_de_restar,
            pagado=[LoPagado(d, hoy.get(_de_cual(d))) for d in despues[f.pk].documentos],
            a_favor=despues[f.pk].a_favor,
            se_va=nombran.get(f.pk, Decimal(0)) if f.pk in se_van else Decimal(0),
            se_queda=Decimal(0) if f.pk in se_van else nombran.get(f.pk, Decimal(0)),
        )
        for f in ligadas
    }


def lo_que_quedo(pedido: Pedido) -> str:
    """Cómo quedó lo pagado de `pedido` tras desligarle una factura, para el mensaje: los
    documentos pagados en parte y el saldo a favor («CV-1105 quedó pagada en parte por $3,119.40;
    saldo a favor $0.00»); a lo por facturar lo llama «lo pedido aún sin factura», como la pestaña
    (ticket #167). Lo lee de la base: es lo que pasó de verdad."""
    suyo = por_pagar.de(pedido)
    en_parte = [
        f"{'lo pedido aún sin factura' if d.factura is None else d.factura.folio_mostrado} quedó "
        f"{como_va(d)}"
        for d in suyo.documentos
        if 0 < d.pagado < d.cobra
    ]
    return "; ".join([*en_parte, f"saldo a favor {pesos(suyo.a_favor)}"])


def como_va(documento: por_pagar.Documento) -> str:
    """«pagada», «pagada en parte por $3,119.40» o «sin pago»; de lo por facturar, «pagado»."""
    a = "o" if documento.factura is None else "a"
    if documento.pagado <= 0:
        return "sin pago" if documento.cobra > 0 else "sin nada que pagar"
    if documento.saldo > 0:
        return f"pagad{a} en parte por {pesos(documento.pagado)}"
    return f"pagad{a}"


def _de_cual(documento: por_pagar.Documento) -> int | None:
    """El pk de la factura del documento; None, lo por facturar."""
    return None if documento.factura is None else documento.factura.pk


def del_pedido_cancelado(quien, pedido: Pedido) -> list[Comprobante]:
    """Las facturas ligadas a `pedido`, que se acaba de cancelar, quedan por ligar, sin pedido ni
    decisión, como al desligarlas, cada una en el historial de cambios; las devuelve. La llama
    `pedidos.cancelar`, que ya tomó el candado del pedido: aquí se toman los de sus facturas,
    después (ADR 0010)."""
    ligadas = list(
        pedido.facturas.select_for_update(of=("self",))
        .filter(situacion=SituacionDeLaFactura.LIGADA)
        .order_by("pk")
    )
    for factura in ligadas:
        _por_ligar(factura)
        historial.registrar(
            quien,
            f"La factura {factura.folio_mostrado} de {pedido.proveedor} volvió a por ligar: se "
            f"canceló el {pedido} de {pedido.obra}.",
            detalle={"factura": factura.pk, "uuid": factura.uuid, "pedido": pedido.pk},
        )
    return ligadas


# Las fechas que contabilidad le pone en Pagos (`ConFechasPuestas`, cada una con quién y cuándo):
# son de la factura en su pedido, así que se van con él.
_FECHAS_PUESTAS = [campo.name for campo in ConFechasPuestas._meta.fields]


def _por_ligar(factura: Comprobante) -> None:
    """La deja por ligar, sin pedido ni decisión, y sin las fechas que contabilidad le puso en
    Pagos: desligada (a mano o al cancelar su pedido), vuelve a vencer en su fecha calculada. El
    pedido de su liga queda como el último que tuvo (`ultimo_pedido`); la que ya no tenía liga, una
    marcada «no es de pedido» que se regresa, conserva el suyo."""
    if factura.pedido_id is not None:
        factura.ultimo_pedido_id = factura.pedido_id
    factura.situacion = SituacionDeLaFactura.POR_LIGAR
    factura.pedido = factura.decidida_por = factura.decidida_en = None
    for campo in _FECHAS_PUESTAS:
        setattr(factura, campo, None)
    # Lo facturado de más que se le autorizó es de su pedido: ligada otra vez, vuelve a esperar.
    for campo in _DE_MAS_AUTORIZADO:
        setattr(factura, campo, None)
    factura.save(
        update_fields=[
            "situacion",
            "pedido",
            "ultimo_pedido",
            "decidida_por",
            "decidida_en",
            *_FECHAS_PUESTAS,
            *_DE_MAS_AUTORIZADO,
        ]
    )


# Lo facturado de más que se le autorizó en su pedido (`compras.facturado_de_mas`).
_DE_MAS_AUTORIZADO = [
    "de_mas_autorizado",
    "de_mas_autorizado_por",
    "de_mas_autorizado_en",
    "de_mas_autorizado_con",
]


def bloquear_las_ligadas(pedido: Pedido) -> list[Comprobante]:
    """Las facturas ligadas a `pedido` (ya bloqueado: ADR 0010), con su candado, por pk y solo sus
    filas: autorizar lo facturado de más las toma así, después del pedido."""
    return list(
        Comprobante.objects.select_for_update(of=("self",))
        .filter(pedido=pedido, situacion=SituacionDeLaFactura.LIGADA)
        .order_by("pk")
    )


def _exigir_que_este(quien, factura: Comprobante, situacion: SituacionDeLaFactura) -> None:
    """`FacturaRechazada` si `factura` no está en `situacion`, con la que tiene: otro ya la
    decidió, o no es una factura. De la ligada, el pedido que `quien` lee (`_ya_ligada`)."""
    if factura.situacion == situacion:
        return
    folio = factura.folio_mostrado
    match factura.situacion:
        case SituacionDeLaFactura.POR_LIGAR:
            esta = "ya está por ligar"
        case SituacionDeLaFactura.LIGADA:
            esta = _ya_ligada(quien, factura)
        case SituacionDeLaFactura.NO_ES_DE_PEDIDO:
            esta = "ya está marcada como «no es de pedido»"
        case _:
            raise FacturaRechazada(f"El comprobante {folio} no es una factura.")
    raise FacturaRechazada(f"La factura {folio} {esta}.")


def _bloquear(factura: Comprobante) -> Comprobante:
    """La factura, releída con su candado. `Comprobante.DoesNotExist` si ya no está: salió de la
    app mientras se esperaba su candado."""
    return Comprobante.objects.select_for_update(of=("self",)).get(pk=factura.pk)


def _emisor(factura: Comprobante) -> str:
    """El nombre del proveedor que la emitió, como está registrado; el del CFDI si no lo está."""
    registrado = (
        Proveedor.objects.filter(rfc=factura.rfc_emisor).values_list("nombre", flat=True).first()
    )
    return registrado or factura.nombre_emisor


@dataclass(frozen=True)
class Propuesto:
    """Un pedido al que se puede ligar la factura: su total con IVA, de lo que sigue pedido, y lo
    ya facturado."""

    pedido: Pedido
    total: Decimal  # con IVA, de lo que sigue pedido
    ya_facturado: Decimal

    @property
    def falta_facturar(self) -> Decimal:
        return self.total - self.ya_facturado

    @property
    def espera_factura(self) -> bool:
        """Si le falta por facturar más de un peso, con la regla del cuadre (`cuadre.como_queda`).
        Si no, ya no tiene nada por facturar: le falta un peso o menos, o ya se rebasó."""
        return cuadre.como_queda(self.falta_facturar) == cuadre.Queda.FALTA


@dataclass(frozen=True)
class Propuestos:
    pedidos: list[Propuesto]
    otros: int  # los que se propondrían en obras donde quien mira no liga


def propuestos(quien, factura: Comprobante) -> Propuestos:
    """Los pedidos a los que `quien` puede ligar `factura`, por el número de su folio, esperen
    factura o no (`Propuesto.espera_factura`). Los de «Pedidos a {proveedor}», en el detalle de una
    factura en «Por ligar»: la tabla trae los que la esperan y, al final, plegados, van los que ya
    no tienen nada por facturar. Cada uno enlaza a la pestaña «Pedidos por facturar», con él
    elegido, donde se liga."""
    del_proveedor = Pedido.objects.filter(
        empresa=factura.empresa_id,
        proveedor__rfc=factura.rfc_emisor,
        estado__in=PEDIDOS_QUE_SE_LIGAN,
    )
    donde_liga = acceso.LIGAN_FACTURAS.obras(quien)
    suyos = list(
        del_proveedor.filter(obra__in=donde_liga)
        .select_related("obra", "empresa")
        .prefetch_related("renglones")
        .order_by("numero", "pk")
    )
    ya_facturado = cuadre.facturado(suyos)
    lista = [
        Propuesto(pedido, pedido.total, ya_facturado.get(pedido.pk, Decimal(0))) for pedido in suyos
    ]
    return Propuestos(lista, del_proveedor.exclude(obra__in=donde_liga).count())


def candidatas(quien, pedido: Pedido, marcadas: Iterable[int] = ()) -> list[Comprobante]:
    """Las facturas por ligar que `quien` ve en la bandeja (`bandeja.visibles`) del proveedor de
    `pedido` (las del RFC de su emisor) a su empresa, de cualquier obra, sin las canceladas en el
    SAT ni las sustituidas (`cuadre.ya_no_cuentan`): las que se le pueden ligar. Las de
    `marcadas` (sus pk) también si ya no cuentan: la marcada que el SAT reporta cancelada al
    revisar su estatus no desaparece de la pantalla, que dice por qué ya no se liga
    (`ya_no_se_liga`). Primero las en pesos y luego las de otra moneda, cada grupo de la más
    antigua a la más reciente (`Comprobante.antiguedad`: por fecha de emisión, de subida y pk),
    cada una con sus conceptos precargados y con `sustituida_por` (`cuadre.con_sustituta`).
    Tres consultas, sean cuantas sean."""
    return _en_su_orden(
        cuadre.con_sustituta(_las_candidatas(quien, pedido, marcadas).prefetch_related("conceptos"))
    )


def candidatas_sin_conceptos(
    quien, pedido: Pedido, marcadas: Iterable[int] = ()
) -> list[Comprobante]:
    """Las de `candidatas`, en su mismo orden y con `sustituida_por`, sin precargar sus
    conceptos: para quien no los pinta, y solo las nombra (la dirección de la pestaña con la
    selección) o revisa su estatus. Dos consultas."""
    return _en_su_orden(cuadre.con_sustituta(_las_candidatas(quien, pedido, marcadas)))


def _en_su_orden(leidas: Iterable[Comprobante]) -> list[Comprobante]:
    """El orden de `candidatas`: primero las en pesos y luego las de otra moneda, cada grupo de
    la más antigua a la más reciente."""
    return sorted(leidas, key=lambda f: (f.moneda != cuadre.PESOS, *f.antiguedad))


def cuantas_candidatas(quien, pedido: Pedido) -> int:
    """Cuántas `candidatas` tiene `pedido` para `quien`, sin leerlas: la N del atajo «Ligar
    facturas (N por ligar)» del cuadre. Una consulta."""
    return _las_candidatas(quien, pedido).count()


def _las_candidatas(quien, pedido: Pedido, marcadas: Iterable[int] = ()) -> models.QuerySet:
    """Las facturas de `candidatas`, sin orden ni conceptos. La pestaña «Pedidos por facturar»
    escribe otra vez esta regla (`bandeja.pedidos_por_facturar`): si cambia aquí, cambia allá."""
    return bandeja.visibles(quien).filter(
        ~cuadre.ya_no_cuentan() | models.Q(pk__in=list(marcadas)),
        tipo=TipoDeComprobante.FACTURA,
        situacion=SituacionDeLaFactura.POR_LIGAR,
        empresa=pedido.empresa_id,
        rfc_emisor=pedido.proveedor.rfc,
    )


def cercanias(pedido: Pedido, candidatas: list[Comprobante]) -> dict[int, Decimal]:
    """De cada una de `candidatas` en pesos, por su pk, qué tan cerca de cero dejaría la falta por
    facturar de `pedido` si se le ligara sola, con sus ligadas de hoy: la falta que quedaría, sin
    signo (lo que aún faltaría o en cuánto rebasaría). Cuenta los egresos que empezarían a restar
    con ella; uno que también acredita otra candidata no cuenta en ninguna sola. Es la forma por
    lotes de `cuadre.como_quedarian`, «cada candidata sola contra las ligadas». Las de otra
    moneda no vienen: no se comparan. Las consultas de `cuadre.como_quedarian`, sean cuantas sean
    las candidatas."""
    supuestos = {
        f.pk: cuadre.Supuesto(pedido, mas=(f,)) for f in candidatas if f.moneda == cuadre.PESOS
    }
    if not supuestos:
        return {}
    quedarian = cuadre.como_quedarian(supuestos.values())
    return {pk: abs(quedarian[s].falta_por_facturar) for pk, s in supuestos.items()}


def en_el_orden_del_pedido(
    pedido: Pedido, candidatas: list[Comprobante], *, con_la_falta: bool
) -> list[Comprobante]:
    """`candidatas` de `pedido` en el orden en que se le proponen, en una sola lista: primero
    las en pesos que se parecen a alguna línea (con una pareja, un empate o un anticipo del
    proveedor, aunque sumen $0, como la factura repetida), luego las en pesos que no se parecen a
    ninguna y al final las de otra moneda. Cada una en pesos se compara sola contra las ligadas,
    nunca contra otras candidatas (`comparacion_por_linea.de_varios`, con `ve_costos` igual a
    `con_la_falta`: quien ve costos en la obra del pedido). Con `con_la_falta`, entre las suyas
    va primero la que empareja más pesos (su cifra de orden) y, con los mismos, la que deja su falta
    por facturar más cerca de cero (`cercanias`); luego, de la más antigua a la más reciente, por
    fecha de emisión, de subida y pk. Sin la falta, cada grupo va de la más antigua a la más
    reciente, sin leer la cifra de orden: a quien no ve costos no se le entrega un orden que dependa
    de un precio ni de un importe (enmienda del 2026-12-21 del ADR 0034). Las de otra moneda, de la
    más antigua a la más reciente. Consultas fijas, sean cuantas sean las candidatas: las de la
    comparación y, con la falta, las de `cercanias`."""
    en_pesos = [f for f in candidatas if f.moneda == cuadre.PESOS]
    comparaciones = comparacion_por_linea.de_varios(
        [(pedido, [f]) for f in en_pesos], ve_costos=con_la_falta
    )
    cerca = cercanias(pedido, en_pesos) if con_la_falta else {}
    claves = {}
    for f, comparacion in zip(en_pesos, comparaciones, strict=True):
        comparada = comparacion.factura(f.pk)
        por_pesos = (-comparada.cifra_de_orden, cerca.get(f.pk, Decimal(0))) if con_la_falta else ()
        claves[f.pk] = (not comparada.se_parece, *por_pesos, *f.antiguedad)
    otra_moneda = [f for f in candidatas if f.moneda != cuadre.PESOS]
    return sorted(en_pesos, key=lambda f: claves[f.pk]) + sorted(
        otra_moneda, key=lambda f: f.antiguedad
    )


def ligadas_a_otros_pedidos(pedido: Pedido) -> list[Comprobante]:
    """Las facturas del proveedor de `pedido` (por el RFC de su emisor) a su empresa que están
    ligadas a otro pedido, de cualquier obra, de la más antigua a la más reciente, cada una con
    su pedido precargado. Una consulta. Cuáles nombra la pantalla lo decide la obra de ese otro
    pedido (la vista)."""
    return list(
        Comprobante.objects.filter(
            tipo=TipoDeComprobante.FACTURA,
            situacion=SituacionDeLaFactura.LIGADA,
            empresa=pedido.empresa_id,
            rfc_emisor=pedido.proveedor.rfc,
        )
        .exclude(pedido=pedido)
        .select_related("pedido__empresa")
        .order_by("fecha_emision", "pk")
    )
