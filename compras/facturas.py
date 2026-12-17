"""Facturas de los proveedores: los CFDI que llegan a la app.

    subir(quien, archivos, *, por_el_script=False) -> list[Resultado]
                                                # archivos: [(nombre, bytes o archivo abierto)]

Cada archivo es un XML o un ZIP de XML, tal cual. De un ZIP se lee cada entrada `.xml` como si
se subiera suelta; lo demás, y un ZIP dentro del ZIP, se rechaza sin abrirse, y uno que
descomprimido pesaría más de `TOPE_DE_UN_ZIP` se rechaza entero sin abrirse. De cada XML se lee a
lo más un byte más de lo que admite el lector. Una subida lleva a lo más `COMPROBANTES_POR_SUBIDA`
comprobantes: con uno más se rechaza entera (`SubidaRechazada`) antes de guardar nada.

Cada XML se lee con `cfdi.lector` y, si es un comprobante nuevo, se guarda con todo lo que trae
(`compras.models.Comprobante`) y su XML original en el bucket, en la empresa de su RFC receptor.
Solo entra si cumple la regla del ADR 0033 (`proveedores.permite`): su emisor es un proveedor
validado al que esa empresa le emitió algún pedido. Se pregunta antes de tocar el bucket, con el
RFC del receptor y el del emisor; lo que no la cumple no se guarda: a mano se rechaza y en una
subida del script queda «por reintentar», con el mismo motivo, sin RFC (`NO_CUMPLE_LA_REGLA`).
Una factura nueva queda por ligar. Una factura nueva que sustituye (04) a una ya
ligada, si el SAT no la reporta cancelada, se liga sola al mismo pedido, y lo dice, con las
mismas reglas que a mano (que otra guardada no la sustituya ya, empresa, proveedor y estado del
pedido); si la sustituida no está
ligada, queda por ligar como cualquiera, y la sustituida ya no se liga: se liga la nueva. Uno ya
subido (el mismo UUID) es «repetido» y no se vuelve a guardar, pero la subida que lo guardó pudo
cortarse antes de terminar: si nunca se
consultó en el SAT, se consulta, y si es una factura por ligar que sustituye a una ligada, se liga
sola como una nueva. Lo que no se lee, lo que no es una factura, un egreso ni un complemento de
pago (un traslado, una nómina), lo que va a otro receptor y lo que trae un dato que no cabe en su
campo se rechazan con su motivo, sin guardar nada ni tirar el resto; la regla se pregunta antes
que lo que no cabe. Si el almacenamiento falla al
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
                                                # marcadas de la pantalla de ligar, sus cadenas y
                                                # los egresos que empezarían a restar

Ya guardados los nuevos de una subida, se consulta su estatus en el SAT (`cfdi.estatus`), y el de
los repetidos que nunca se consultaron, con un tiempo límite por consulta y otro para todas: lo
que no alcanza, o por lo que el SAT no responde, queda «sin consultar» y cuenta como vigente. Al
revisarlo a mano, lo que no responde se queda con el que tenía. Una factura cancelada o
sustituida (`cuadre.ya_no_cuenta`) sigue donde estaba, pero no cuenta en el cuadre ni se liga.

    propuestos(quien, factura) -> Propuestos    # los pedidos a los que se liga, del más parecido
                                                # al menos, y cuántos más hay donde no liga
    candidatas(quien, pedido, marcadas=()) -> [Comprobante]  # las facturas que se le pueden
                                                # ligar, de la más antigua a la más reciente, con
                                                # sus conceptos (y las marcadas que ya no cuentan)
    cuantas_candidatas(quien, pedido) -> int    # cuántas son, sin leerlas: el atajo del cuadre
    ligadas_a_otros_pedidos(pedido) -> [Comprobante]  # las de su proveedor a su empresa
                                                # ligadas a otro pedido
    con_cada_una(pedido, candidatas) -> {pk: ConEstaFactura}  # cómo quedaría el pedido con
                                                # cada candidata en pesos sola («Con esta
                                                # factura»)
    en_tres_tramos(pedido, candidatas, con_la_falta=) -> EnTresTramos  # las que se parecen a
                                                # alguna línea, las que no y las de otra moneda,
                                                # cada tramo en su orden
    clave_de_orden(pesos, cercania) -> (-pesos, cercanía)  # lo bien que le queda al pedido;
                                                # la de la pantalla y la de «También encaja en…»
    tambien_encaja(quien, pedido, candidatas, con_cada_una) -> {pk: TambienEncaja}  # el otro
                                                # pedido que le queda mejor a cada candidata
    ya_no_se_liga(factura) -> str               # por qué ya no se liga (cancelada o sustituida),
                                                # o ""
    ligar(quien, factura, pedido)               # `FacturaRechazada` si no se puede
    ligar_varias(quien, pedido, facturas, huella, *, token=None) -> Ligadas  # todas o ninguna:
                                                # `NoSeLigoNinguna`, con el motivo de cada una
    huella(cuadre) -> str                       # lo que se leyó de las cifras del pedido al pintar
    formulario_de_ligar(pedido) -> doble_envio.Formulario  # el de «Ligar facturas al pedido»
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
(`acceso.LIGAN_FACTURAS`). De cada uno se compara su importe con IVA con lo que al pedido le falta
facturar: su total menos lo ya facturado, el de su cuadre (`cuadre.facturado`). Es la tabla
«Pedidos a {proveedor}» del detalle de la factura en la bandeja, que ya no liga: cada pedido enlaza
a su pantalla «Ligar facturas al pedido», donde se liga.

Desde un pedido, cada candidata en pesos se compara también contra esos otros pedidos de su
proveedor, en las obras donde quien mira liga: si alguno tiene una clave de orden
(`clave_de_orden`: los pesos emparejados y luego la distancia a su falta por facturar)
estrictamente mejor que el pedido abierto, se nombra el mejor (`tambien_encaja`).

Cada acción parte de una situación (marcar, de por ligar; regresar, de «no es de pedido»;
desligar, de ligada) y, si la factura ya no está ahí, se rechaza con `FacturaRechazada` sin
cambiar nada. Si salió de la app (su proveedor perdió la validación: `proveedores`) mientras la
acción esperaba su candado, ligar, marcar, regresar y desligar lanzan `Comprobante.DoesNotExist`
sin cambiar nada. Ligar y marcar guardan quién y cuándo; regresar y desligar la dejan por ligar, sin
pedido ni decisión. Todas quedan en el historial de cambios. Desliga solo quien liga en la obra
del pedido, desde su pantalla: desligar recibe ese pedido y rechaza la que ya no está ligada a él
(el segundo envío, o la que se ligó a otro), sin nombrar el otro; quién marca y regresa (quien
liga en alguna obra) lo decide la vista.

Ligar varias (`ligar_varias`) liga de un golpe las marcadas en la pantalla «Ligar facturas al
pedido», todas o ninguna, en una transacción: toma el pedido una vez, aparta el token de su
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
from django.utils import timezone

import archivos
from archivos import turno
from cfdi import estatus, lector
from compras import (
    acceso,
    bandeja,
    comparacion_por_linea,
    cuadre,
    lo_marcado,
    pedidos,
    por_pagar,
    proveedores,
    rfc,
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

# Dónde quedan los XML originales en el bucket.
PREFIJO = "facturas/"

# Lo que basta leer de cada archivo subido: con un byte más del tope, el lector ya lo rechaza por
# pesado sin que el servidor cargue el resto.
BYTES_POR_ARCHIVO = lector.TAMANO_MAXIMO + 1

# A lo más tantos comprobantes por subida, para que quepa en el tiempo del servidor.
COMPROBANTES_POR_SUBIDA = 20

# Lo más que puede pesar un ZIP descomprimido: lo que pesarían sus comprobantes, todos del tamaño
# más grande que lee el lector.
TOPE_DE_UN_ZIP = COMPROBANTES_POR_SUBIDA * lector.TAMANO_MAXIMO


class QuePaso(models.TextChoices):
    """Lo que pasó con un archivo de la subida."""

    NUEVA = "nueva", "Nueva"
    REPETIDA = "repetida", "Repetida"
    RECHAZADA = "rechazada", "Rechazada"
    # Solo por el script: el receptor no es empresa de la app (casi siempre un alta que falta) o
    # el emisor no cumple la regla del ADR 0033 (`proveedores.permite`). No se guarda nada y el
    # script no la da por entregada; a mano, sale rechazada con el mismo motivo.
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
    motivo: str = ""  # por qué se rechazó o quedó por reintentar, o a qué pedido se ligó sola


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


def subir(quien, archivos, *, por_el_script: bool = False) -> list[Resultado]:
    """Guarda los comprobantes nuevos de `archivos` (pares de nombre y contenido: los bytes o el
    archivo abierto de un XML o de un ZIP de XML) y dice qué pasó con cada XML, en su orden.
    `SubidaRechazada` si trae más de `COMPROBANTES_POR_SUBIDA`. `por_el_script`: los subió el
    script de descarga a nombre de `quien`, y así lo dice el historial; si el almacenamiento falla
    al guardar un XML, `SubidaInterrumpida` sin guardar ninguno. A mano, ese XML sale rechazado
    con el motivo y el resto sigue (los que también habría que guardar, sin volver a pedírselo al
    almacenamiento). `turno.Ocupado` si otro trabajo pesado no le deja turno.

    Ya guardados, consulta su estatus en el SAT (`revisar_estatus`), y el de los repetidos que
    nunca se consultaron, fuera de la transacción: la espera no detiene a nadie más. Luego liga
    sola cada factura nueva, o repetida por ligar, que sustituye a una ligada y que el SAT no
    reporta cancelada."""
    with turno.de_uno_en_uno():  # leer y guardar la subida pesa; esperar al SAT, no
        resultados = _guardar(quien, archivos, por_el_script)
    revisar_estatus(r.comprobante for r in resultados if _por_consultar(r))
    return [_si_sustituye(quien, resultado) for resultado in resultados]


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
        leidas = [_leer(pieza) for pieza in piezas]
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
        zip_ = zips_abiertos.enter_context(zipfile.ZipFile(contenido))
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


def _leer(pieza: _PorLeer | Resultado) -> _Leida | Resultado:
    """Lee el XML de `pieza`: el comprobante, o por qué se rechaza (no se lee, o no es una
    factura, un egreso ni un complemento de pago)."""
    if isinstance(pieza, Resultado):  # rechazada sin abrirse
        return pieza
    try:
        contenido = pieza.leer()
        leido = lector.leer(contenido)
    except (_EntradaDanada, lector.CfdiRechazado) as error:
        return _rechazado(pieza.archivo, str(error))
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
    return Resultado(nombre, QuePaso.NUEVA, comprobante)


def _si_sustituye(quien, resultado: Resultado) -> Resultado:
    """El resultado de una factura nueva o repetida, ya consultada en el SAT, que se liga sola si
    sustituye a una ligada (`_ligar_si_sustituye`): con el pedido en su motivo. La repetida, si
    sigue por ligar: la subida que la guardó pudo cortarse antes de ligarla, o llegó cuando la
    sustituida aún no estaba ligada. Una que el SAT reporta cancelada no sustituye a nadie: no se
    liga sola."""
    if (
        resultado.que_paso not in (QuePaso.NUEVA, QuePaso.REPETIDA)
        or resultado.comprobante.cancelado
    ):
        return resultado
    with transaction.atomic():
        motivo = _ligar_si_sustituye(quien, resultado.comprobante)
    return replace(resultado, motivo=motivo)


def _ligar_si_sustituye(quien, factura: Comprobante) -> str:
    """Una factura por ligar que sustituye (`cuadre.SUSTITUCION`) a facturas ligadas a un mismo
    pedido se liga sola a ese pedido, si a mano se ligaría (ninguna otra guardada la sustituye, y
    `_por_que_no_se_liga_a`: su misma empresa, su mismo proveedor, emitido o cerrado), a nombre de
    quien la subió y en el historial
    de cambios. Dice a cuál se ligó y a qué sustituye; "" si no se ligó, o si alguien más ya la
    decidió mientras se consultaba el SAT.

    Como `ligar`, bloquea el pedido (primero, ADR 0010) y luego la factura, y ya con los dos
    vuelve a leer a qué sustituye: lo pudieron desligar mientras tanto."""
    if factura.tipo != TipoDeComprobante.FACTURA:
        return ""
    sustituidas = _sustituidas_ligadas(factura)
    pedidos_de_las_sustituidas = {f.pedido for f in sustituidas}
    if len(pedidos_de_las_sustituidas) != 1:
        return ""
    (pedido,) = pedidos_de_las_sustituidas
    pedidos.bloquear(pedido)
    factura = _bloquear(factura)
    sustituidas = _sustituidas_ligadas(factura)
    (factura,) = cuadre.con_sustituta([factura])
    if (
        factura.situacion != SituacionDeLaFactura.POR_LIGAR
        or factura.sustituida
        or {f.pedido for f in sustituidas} != {pedido}
        or _por_que_no_se_liga_a(factura, pedido)
    ):
        return ""
    _ligada(quien, factura, pedido, timezone.now())
    sustituye = f"sustituye a {', '.join(f.folio_mostrado for f in sustituidas)}"
    historial.registrar(
        quien,
        f"La factura {factura.folio_mostrado} de {pedido.proveedor} se ligó sola "
        f"al {pedido} de {pedido.obra}: {sustituye}.",
        detalle={"factura": factura.pk, "uuid": factura.uuid, "pedido": pedido.pk},
    )
    return f"Se ligó sola al {pedido}: {sustituye}."


def _sustituidas_ligadas(factura: Comprobante) -> list[Comprobante]:
    """Las facturas ligadas que `factura` sustituye, con su pedido."""
    return list(
        Comprobante.objects.filter(
            uuid__in=factura.relacionados.filter(tipo_relacion=cuadre.SUSTITUCION).values("uuid"),
            situacion=SituacionDeLaFactura.LIGADA,
        ).select_related("pedido__empresa", "pedido__obra", "pedido__proveedor")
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
                try:
                    campo.run_validators(getattr(fila, campo.attname))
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
    tanto no se le guarda nada."""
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
    # Alguno de los revisados pasó a cancelado o dejó de estarlo: las cifras de la pantalla de
    # ligar cambiaron. De «sin consultar» a «Vigente» no cambia ninguna.
    cambiaron_las_cifras: bool


def revisar_estatus_de_las_marcadas(
    pedido: Pedido, marcadas: list[Comprobante]
) -> RevisionDeLasMarcadas:
    """`revisar_estatus`, para «Revisar estatus de las marcadas» de la pantalla de ligar de
    `pedido`: primero las `marcadas` con sus cadenas de sustituciones (`cuadre.cadenas`); después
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
    antes = [c.cancelado for c in comprobantes]
    revision = revisar_estatus(comprobantes)
    return RevisionDeLasMarcadas(
        revision.comprobantes,
        revision.respondidos,
        cambiaron_las_cifras=antes != [c.cancelado for c in comprobantes],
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

# La clase de «Ligar facturas al pedido» en el registro común del doble envío: con el pk del
# pedido, es su formulario (`formulario_de_ligar`).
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
    facturar con que quedó el pedido (`cuadre.Cuadre.falta_por_facturar`)."""

    facturas: list[Comprobante]
    falta_por_facturar: Decimal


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
    _ligar(quien, factura, pedido, timezone.now())


@transaction.atomic
def ligar_varias(
    quien, pedido: Pedido, facturas: Iterable[int], huella_vista: str | None, *, token=None
) -> Ligadas:
    """Liga a `pedido` las facturas de `facturas` (sus pk, como llegaron), todas o ninguna, con
    las reglas de `ligar`, si sus cifras siguen como las dice `huella_vista` (`huella`, leída
    al pintar la pantalla): todas a la misma hora, en el orden de su fecha de emisión, su fecha de
    subida y su pk, cada una con su renglón en el historial de cambios. Devuelve lo que ligó y la
    falta por facturar con que quedó el pedido.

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
    tomadas = _bloquear_varias(pks)
    que_ve = set(
        bandeja.visibles(quien).filter(pk__in=[f.pk for f in tomadas]).values_list("pk", flat=True)
    )
    ligadas = _ligar_las_tomadas(
        quien,
        pedido,
        [f for f in tomadas if f.pk in que_ve],
        no_disponibles=len(pks) - len(que_ve),
        cifras_cambiaron=cifras_cambiaron,
    )
    return Ligadas(ligadas, cuadre.de(pedido).falta_por_facturar)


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
    """«Ligar facturas al pedido» de `pedido`, como formulario del registro común del doble
    envío."""
    return doble_envio.Formulario(LIGAR_FACTURAS, pedido.pk)


def _bloquear_varias(pks: list[int]) -> list[Comprobante]:
    """Las facturas de `pks` que siguen en la app, con su candado, en una sola consulta y en el
    orden de su pk: solo sus filas (ADR 0010). La que salió de la app mientras se esperaba su
    candado ya no viene. Su pedido y su obra se leen después, ya con el candado: con la fila que
    otro acaba de ligar, un `select_related` en la consulta del candado traería el pedido de
    antes (ninguno)."""
    tomadas = list(
        Comprobante.objects.select_for_update(of=("self",)).filter(pk__in=pks).order_by("pk")
    )
    prefetch_related_objects(tomadas, "pedido__obra")
    return tomadas


def _por_que_no_se_liga(quien, factura: Comprobante, pedido: Pedido) -> str:
    """Por qué `factura` (con `sustituida`, `cuadre.con_sustituta`) no se liga a `pedido`,
    al que `quien` ya puede ligar (`_tomar_el_pedido` en `ligar_varias`, `_sin_permiso` en
    `ligar`); "" si sí. Una ligada a un pedido de una obra que `quien` no abre no nombra ese
    pedido, como en la bandeja."""
    if motivo := _por_su_tipo(factura):
        return motivo
    folio = factura.folio_mostrado
    if factura.situacion == SituacionDeLaFactura.LIGADA:
        if not acceso.PEDIDOS.abre(quien, factura.pedido.obra):
            return f"La factura {folio} ya está ligada a un pedido de otra obra."
        return f"La factura {folio} ya está ligada al {factura.pedido}."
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
    """Por qué una factura por ligar ya no se liga a ningún pedido: el SAT la reporta cancelada, u
    otra la sustituye (con `sustituida_por`, de `cuadre.con_sustituta`): se liga esa. "" si
    nada de eso. Es el motivo con que se rechaza ligarla, y el que la pantalla de ligar pone junto a
    la marcada que ya no se liga."""
    folio = factura.folio_mostrado
    if factura.cancelado:
        return f"La factura {folio} está cancelada en el SAT: ya no se liga."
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
    _exigir_que_este(factura, SituacionDeLaFactura.POR_LIGAR)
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
    _exigir_que_este(factura, SituacionDeLaFactura.NO_ES_DE_PEDIDO)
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
        """«CV-1105», o «Lo por facturar ($40,159.20)»."""
        factura = self.documento.factura
        if factura is None:
            return f"Lo por facturar ({pesos(self.documento.cobra)})"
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
    # Lo pagado, aplicado otra vez de la más antigua a la más nueva (ADR 0029): cada factura que
    # seguiría ligada y contaría, y lo por facturar.
    pagado: list[LoPagado]
    a_favor: Decimal

    @property
    def las_fechas(self) -> str:
        """«el vencimiento 15 Ene 2027 y la fecha programada 22 Ene 2027»: las de `fechas`, como
        las dice el aviso."""
        return en_lista([f"{cual} {date(dia, 'j M Y')}" for cual, dia in self.fechas])


def al_desligar(pedido: Pedido, ligadas: list[Comprobante]) -> dict[int, AlDesligar]:
    """Lo que movería desligar cada una de `ligadas` (las de `pedido`), por su pk, sin escribir
    nada: cómo quedaría el pedido sin ella (`cuadre.como_quedarian`, en un solo lote) y lo por
    pagar de lo que contaría entonces (`por_pagar.de_supuestos`), contra lo por pagar de hoy.
    También de las que ya no cuentan: su aviso no mueve lo pagado. Un número fijo de consultas,
    sean cuantas sean."""
    if not ligadas:
        return {}
    supuestos = {f.pk: cuadre.Supuesto(pedido, menos=[f]) for f in ligadas}
    quedarian = cuadre.como_quedarian(supuestos.values())
    despues = por_pagar.de_supuestos(
        pedido, {pk: quedarian[s].que_cuentan for pk, s in supuestos.items()}
    )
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
        )
        for f in ligadas
    }


def lo_que_quedo(pedido: Pedido) -> str:
    """Cómo quedó lo pagado de `pedido` tras desligarle una factura, para el mensaje: los
    documentos pagados en parte y el saldo a favor («CV-1105 quedó pagada en parte por $3,119.40;
    saldo a favor $0.00»). Lo lee de la base: es lo que pasó de verdad."""
    suyo = por_pagar.de(pedido)
    en_parte = [
        f"{'lo por facturar' if d.factura is None else d.factura.folio_mostrado} quedó {como_va(d)}"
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
    Pagos: desligada (a mano o al cancelar su pedido), vuelve a vencer en su fecha calculada."""
    factura.situacion = SituacionDeLaFactura.POR_LIGAR
    factura.pedido = factura.decidida_por = factura.decidida_en = None
    for campo in _FECHAS_PUESTAS:
        setattr(factura, campo, None)
    factura.save(
        update_fields=["situacion", "pedido", "decidida_por", "decidida_en", *_FECHAS_PUESTAS]
    )


def _exigir_que_este(factura: Comprobante, situacion: SituacionDeLaFactura) -> None:
    """`FacturaRechazada` si `factura` no está en `situacion`, con la que tiene: otro ya la
    decidió, o no es una factura."""
    if factura.situacion == situacion:
        return
    folio = factura.folio_mostrado
    match factura.situacion:
        case SituacionDeLaFactura.POR_LIGAR:
            esta = "ya está por ligar"
        case SituacionDeLaFactura.LIGADA:
            esta = f"ya está ligada al {factura.pedido}"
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


class Ajuste(models.TextChoices):
    """Cómo quedaría un pedido con la factura, de lo que le falta facturar: cómo quedaría su falta
    por facturar (`cuadre.como_queda`), salvo en otra moneda."""

    IGUAL = "igual", "Igual"  # lo cubre, a un peso hacia los dos lados
    PARCIAL = "parcial", "Parcial"  # aún faltaría
    REBASA = "rebasa", "Rebasa"
    OTRA_MONEDA = "otra_moneda", "En otra moneda"  # no es en pesos: no se compara


# Cómo quedaría la falta por facturar (`cuadre.como_queda`), en la tabla «Pedidos a {proveedor}» y
# en la leyenda «Con esta factura».
_AJUSTE = {
    cuadre.Queda.IGUAL: Ajuste.IGUAL,
    cuadre.Queda.FALTA: Ajuste.PARCIAL,
    cuadre.Queda.REBASA: Ajuste.REBASA,
}


@dataclass(frozen=True)
class Propuesto:
    """Un pedido al que se puede ligar la factura y cómo quedaría con ella sola (`con_esta`, sin
    los egresos que empezarían a restar: la tabla no los cuenta); una factura que no es en pesos
    no se compara: sin `con_esta`."""

    pedido: Pedido
    total: Decimal  # con IVA, de lo que sigue pedido
    ya_facturado: Decimal
    con_esta: "ConEstaFactura | None"

    @property
    def falta_facturar(self) -> Decimal:
        return self.total - self.ya_facturado

    @property
    def como(self) -> Ajuste:
        return Ajuste.OTRA_MONEDA if self.con_esta is None else self.con_esta.como

    @property
    def diferencia(self) -> Decimal | None:
        """El importe con IVA de la factura menos lo que falta facturar: la falta que quedaría, con
        el signo al revés."""
        return None if self.con_esta is None else -self.con_esta.falta_por_facturar

    @property
    def cuanto(self) -> Decimal | None:
        """La diferencia sin signo: lo que aún faltaría facturar, o en cuánto rebasa."""
        return None if self.con_esta is None else self.con_esta.cuanto


@dataclass(frozen=True)
class Propuestos:
    pedidos: list[Propuesto]
    otros: int  # los que se propondrían en obras donde quien mira no liga


def propuestos(quien, factura: Comprobante) -> Propuestos:
    """Los pedidos a los que `quien` puede ligar `factura`, del más parecido al menos (por la
    diferencia, sin signo); entre los que dan lo mismo y entre los que no se comparan, el más
    antiguo primero, como en la pantalla de ligar. La tabla «Pedidos a {proveedor}» del detalle de
    una factura en «Por ligar»: cada uno enlaza a esa pantalla, donde se liga."""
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
        .order_by("creado_en", "pk")
    )
    ya_facturado = cuadre.facturado(suyos)
    lista = [
        _propuesto(factura, pedido, ya_facturado.get(pedido.pk, Decimal(0))) for pedido in suyos
    ]
    lista.sort(key=lambda p: Decimal("Infinity") if p.cuanto is None else p.cuanto)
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
    conceptos: para quien no los pinta, y solo las nombra (la dirección de la pantalla de ligar con
    la selección) o revisa su estatus. Dos consultas."""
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


@dataclass(frozen=True)
class ConEstaFactura:
    """Cómo quedaría un pedido si se le ligara una candidata en pesos sola, con sus ligadas de hoy
    (`cuadre.como_quedarian`): la leyenda «Con esta factura» de su fila y su cercanía."""

    falta_por_facturar: Decimal  # la que quedaría; negativa, si lo facturado rebasaría
    # Los egresos que empezarían a restar con ella sola: ya cuentan en la falta.
    empiezan_a_restar: list[cuadre.EgresoQueCambia]
    # Los que la acreditan y no restarían porque también acreditan otras facturas que podrían
    # ligarse al pedido (`le_faltan`): no cuentan en la falta.
    incompletos: list[cuadre.EgresoQueCambia]

    @classmethod
    def de(cls, quedaria: cuadre.ComoQuedaria) -> "ConEstaFactura":
        return cls(quedaria.falta_por_facturar, quedaria.empiezan_a_restar, quedaria.incompletos)

    @property
    def como(self) -> Ajuste:
        """Igual si la falta que quedaría está a un peso o menos de cero, hacia arriba o hacia abajo
        (`cuadre.como_queda`); si no, parcial si aún faltaría y rebasa si sobraría."""
        return _AJUSTE[cuadre.como_queda(self.falta_por_facturar)]

    @property
    def cuanto(self) -> Decimal:
        """La falta que quedaría, sin signo: lo que aún faltaría o en cuánto rebasaría. Es su
        cercanía: lo cerca que deja la falta por facturar de cero."""
        return abs(self.falta_por_facturar)

    @property
    def leyenda(self) -> str:
        """«igual», «parcial: faltarían $X» o «rebasa por $X»: lo que dicen su fila y «También
        encaja en…»."""
        return self._leyenda(de_la_tabla=False)

    @property
    def leyenda_de_la_tabla(self) -> str:
        """«igual a lo que falta por facturar», «parcial: faltarían $X por facturar» o «rebasa por
        $X»: la de la tabla «Pedidos a {proveedor}» del detalle de una factura, que dice contra qué
        y conserva la de antes de la pantalla de ligar (#146)."""
        return self._leyenda(de_la_tabla=True)

    @property
    def con_los_egresos(self) -> str:
        """«con el egreso NC-9 de -$1,160.00», o los varios: los que empezarían a restar con ella
        sola, como los dice la suma (`lo_marcado.con_los_egresos`)."""
        return lo_marcado.con_los_egresos(self.empiezan_a_restar)

    @property
    def si_se_ligan_tambien(self) -> list[str]:
        """De cada uno de `incompletos`, «NC-9 de -$1,160.00 empezaría a restar si se liga también
        FM-0202» (`lo_marcado.si_se_ligan_tambien`)."""
        return [lo_marcado.si_se_ligan_tambien(e) for e in self.incompletos]

    def _leyenda(self, *, de_la_tabla: bool) -> str:
        """Las dos leyendas, de una sola regla."""
        match self.como:
            case Ajuste.IGUAL:
                return "igual a lo que falta por facturar" if de_la_tabla else "igual"
            case Ajuste.PARCIAL:
                por_facturar = " por facturar" if de_la_tabla else ""
                return f"parcial: faltarían {pesos(self.cuanto)}{por_facturar}"
            case _:
                return f"rebasa por {pesos(self.cuanto)}"


def con_cada_una(pedido: Pedido, candidatas: list[Comprobante]) -> dict[int, ConEstaFactura]:
    """De cada una de `candidatas` en pesos, por su pk, cómo quedaría `pedido` si se le ligara
    sola, con sus ligadas de hoy: la forma por lotes de `cuadre.como_quedarian`, «cada candidata
    sola contra las ligadas». Cuenta los egresos que empezarían a restar con ella; uno que también
    acredita otra candidata no cuenta en ninguna sola. Las de otra moneda no vienen: no se
    comparan. Las consultas de `cuadre.como_quedarian`, sean cuantas sean las candidatas."""
    supuestos = {
        f.pk: cuadre.Supuesto(pedido, mas=(f,)) for f in candidatas if f.moneda == cuadre.PESOS
    }
    if not supuestos:
        return {}
    quedarian = cuadre.como_quedarian(supuestos.values())
    return {pk: ConEstaFactura.de(quedarian[s]) for pk, s in supuestos.items()}


@dataclass(frozen=True)
class EnSuTramo:
    """Una candidata en su lugar: su comparación sola contra las ligadas
    (`comparacion_por_linea.FacturaComparada`, con su resumen y su cifra de orden) y su leyenda
    «Con esta factura» (`ConEstaFactura`). Las dos son None en otra moneda, que no se compara; la
    leyenda también, a quien no ve la falta por facturar."""

    factura: Comprobante
    comparada: comparacion_por_linea.FacturaComparada | None
    con_esta: ConEstaFactura | None


@dataclass(frozen=True)
class EnTresTramos:
    """Las candidatas de un pedido en sus tres tramos, cada uno en su orden: las en pesos que se
    parecen a alguna línea (con una pareja, un empate o un anticipo del proveedor, aunque sumen $0,
    como la factura repetida), las en pesos que no se parecen a ninguna (el grupo «No se parecen a
    ninguna línea») y las de otra moneda."""

    se_parecen: list[EnSuTramo]
    no_se_parecen: list[EnSuTramo]
    otra_moneda: list[EnSuTramo]

    @property
    def todas(self) -> list[EnSuTramo]:
        return self.se_parecen + self.no_se_parecen + self.otra_moneda


def en_tres_tramos(
    pedido: Pedido, candidatas: list[Comprobante], *, con_la_falta: bool
) -> EnTresTramos:
    """`candidatas` de `pedido` en sus tres tramos (`EnTresTramos`). Cada una en pesos se compara
    sola contra las ligadas, nunca contra otras candidatas (`comparacion_por_linea.de_varios`), y
    las de pesos van por `clave_de_orden` (sus pesos emparejados y su cercanía) y luego de la más
    antigua a la más reciente, por fecha de emisión, de subida y pk. Con `con_la_falta` (quien ve
    costos en la obra del pedido), cada una lleva su leyenda (`con_cada_una`) y su cercanía entra
    al orden; sin ella, a los mismos pesos emparejados va primero la más antigua. Las de otra
    moneda, de la más antigua a la más reciente. Consultas fijas, sean cuantas sean las candidatas:
    las de la comparación y, con la falta, las de `con_cada_una`."""
    en_pesos = [f for f in candidatas if f.moneda == cuadre.PESOS]
    comparaciones = comparacion_por_linea.de_varios([(pedido, [f]) for f in en_pesos])
    con_cada = con_cada_una(pedido, en_pesos) if con_la_falta else {}
    en_su_tramo = [
        EnSuTramo(f, comparacion.factura(f.pk), con_cada.get(f.pk))
        for f, comparacion in zip(en_pesos, comparaciones, strict=True)
    ]
    en_su_tramo.sort(key=lambda c: (*_clave_en_el_pedido(c), *c.factura.antiguedad))
    otra_moneda = [EnSuTramo(f, None, None) for f in candidatas if f.moneda != cuadre.PESOS]
    return EnTresTramos(
        se_parecen=[c for c in en_su_tramo if c.comparada.se_parece],
        no_se_parecen=[c for c in en_su_tramo if not c.comparada.se_parece],
        otra_moneda=sorted(otra_moneda, key=lambda c: c.factura.antiguedad),
    )


def _clave_en_el_pedido(candidata: EnSuTramo) -> tuple[Decimal, Decimal]:
    """Su `clave_de_orden` en el pedido: sin leyenda (a quien no ve la falta por facturar), con
    la misma cercanía para todas, así que a los mismos pesos decide la antigüedad."""
    con_esta = candidata.con_esta
    return clave_de_orden(
        candidata.comparada.cifra_de_orden, con_esta.cuanto if con_esta else Decimal(0)
    )


def clave_de_orden(pesos: Decimal, cercania: Decimal) -> tuple[Decimal, Decimal]:
    """La clave de orden de una candidata en un pedido: primero la que empareja más pesos (la
    cifra de orden de `comparacion_por_linea`) y, con los mismos, la que deja su falta por
    facturar más cerca de cero (`ConEstaFactura.cuanto`). La menor es la mejor."""
    return (-pesos, cercania)


@dataclass(frozen=True)
class TambienEncaja:
    """«También encaja en…»: otro pedido del proveedor que le queda mejor a una candidata, el
    mejor de los que le quedan mejor (`tambien_encaja`)."""

    pedido: Pedido
    con_esta: ConEstaFactura  # cómo quedaría ese pedido con ella sola
    con_pareja: int  # cuántos de sus conceptos tienen pareja en ese pedido
    conceptos: int  # de cuántos trae
    mas: int  # cuántos otros pedidos también le quedan mejor: «y N más»


def tambien_encaja(
    quien, pedido: Pedido, candidatas: list[Comprobante], con_cada_una: dict[int, ConEstaFactura]
) -> dict[int, TambienEncaja]:
    """De cada una de `candidatas` en pesos (las de `con_cada_una`, cómo queda `pedido` con
    ella sola), por su pk, el otro pedido que le queda mejor, si hay alguno: uno con una clave de
    orden (`clave_de_orden`) estrictamente menor que la suya en `pedido`. Cuentan los pedidos
    emitidos o cerrados del mismo proveedor (por su RFC) y la misma empresa, en las obras donde
    `quien` liga (`acceso.LIGAN_FACTURAS`, la regla de `propuestos`); los demás ni se nombran ni
    se cuentan, y quien no liga en ninguna obra no recibe ninguno. De varios mejores, el mejor
    por esa clave y, si empatan, el más antiguo.

    Cada otro pedido se compara contra cada candidata sola con sus ligadas en su orden
    (`comparacion_por_linea.de_varios`) y sus egresos (`cuadre.como_quedarian`): una consulta
    más las de esas dos, sean cuantos sean los pedidos y las candidatas."""
    en_pesos = [f for f in candidatas if f.pk in con_cada_una]
    if not en_pesos:
        return {}
    otros = list(
        Pedido.objects.filter(
            empresa=pedido.empresa_id,
            proveedor__rfc=pedido.proveedor.rfc,
            estado__in=PEDIDOS_QUE_SE_LIGAN,
            obra__in=acceso.LIGAN_FACTURAS.obras(quien),
        )
        .exclude(pk=pedido.pk)
        .select_related("obra", "empresa")
        .order_by("creado_en", "pk")
    )
    if not otros:
        return {}
    pares = [(p, f) for p in (pedido, *otros) for f in en_pesos]
    comparaciones = comparacion_por_linea.de_varios([(p, [f]) for p, f in pares])
    comparadas = {
        (p.pk, f.pk): comparacion.factura(f.pk)
        for (p, f), comparacion in zip(pares, comparaciones, strict=True)
    }
    supuestos = {(p.pk, f.pk): cuadre.Supuesto(p, mas=(f,)) for p in otros for f in en_pesos}
    quedarian = cuadre.como_quedarian(supuestos.values())
    avisos = {}
    for f in en_pesos:
        suya = clave_de_orden(comparadas[pedido.pk, f.pk].cifra_de_orden, con_cada_una[f.pk].cuanto)
        mejores = []
        for otro in otros:  # del más antiguo al más reciente
            con_esta = ConEstaFactura.de(quedarian[supuestos[otro.pk, f.pk]])
            comparada = comparadas[otro.pk, f.pk]
            clave = clave_de_orden(comparada.cifra_de_orden, con_esta.cuanto)
            if clave < suya:
                mejores.append((clave, otro, con_esta, comparada))
        if mejores:
            # `min` da el primero de los que empatan: el más antiguo.
            _, otro, con_esta, comparada = min(mejores, key=lambda m: m[0])
            avisos[f.pk] = TambienEncaja(
                otro, con_esta, comparada.con_pareja, len(comparada.conceptos), len(mejores) - 1
            )
    return avisos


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


def _propuesto(factura: Comprobante, pedido: Pedido, ya_facturado: Decimal) -> Propuesto:
    total = pedido.total
    if factura.moneda != cuadre.PESOS:
        return Propuesto(pedido, total, ya_facturado, None)
    quedaria = total - ya_facturado - factura.importe_con_iva
    return Propuesto(pedido, total, ya_facturado, ConEstaFactura(quedaria, [], []))
