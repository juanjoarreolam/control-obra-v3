"""El archivo del importador de Opus: el contrato entre el importador local y la app.

El importador (`manage.py importar_opus`, en el equipo del administrador) lo escribe con
`escribir()`; la app lo lee con `leer()` al publicar una versión de presupuesto. Ninguno de los dos
lados arma ni interpreta el JSON por su cuenta.

Formato, versión 2
==================

JSON en UTF-8 comprimido con gzip (extensión `.json.gz`). Los importes y cantidades van como
texto decimal (`"13360.800000"`) para no perder precisión; los IDs son los enteros de Opus.

```
{
  "formato": "control-obra/presupuesto-opus",
  "version": 2,
  "origen": {                       # de qué archivo de Opus salió (herencia por ID, ADR 0005)
    "respaldo": "Arboleda.bak",     # nombre del .bak y su SHA-256
    "sha256": "…",
    "family_guid": "…",             # RESTORE HEADERONLY. Una copia del archivo conserva la familia
    "recovery_fork_id": "…",        # …pero no el fork: la identidad del archivo es el fork.
    "binding_id": "…",
    "nombre_base": "…",             # DatabaseName de LocalDB (cambia si se mueve el archivo)
    "fecha_creacion_base": "2025-01-10T09:00:00",
    "fecha_respaldo": "2026-09-24T18:30:00",
    "proyecto_id": 4001, "proyecto": "…", "hoja_id": 5001, "version_opus": "8.0.0.18"
  },
  "renglones": [                    # RenglonDePresupuesto, en preorden (padre antes que hijos,
    {                               # hermanos por Indice). El primero es la raíz.
      "id": 24, "padre_id": 23, "indice": 1,
      "nivel": 4,                   # Nivel de Opus: raíz -1, catálogo 0 (no es la profundidad)
      "tipo": "concepto",           # "raiz" | "agrupador" | "concepto"
      "clave": "C-FIRME", "descripcion": "…", "unidad": "m2",   # del recurso en los conceptos
      "recurso_id": 702,            # solo en conceptos
      "cantidad": "120.004000", "precio_unitario": "111.340000", "total": "13360.800000"
    }
  ],
  "recursos": [                     # Recurso alcanzable desde el árbol (no todo el catálogo)
    {"id": 101, "clave": "MAT-CEM", "descripcion": "…", "unidad": "bulto",
     "tipo": 1, "naturaleza": "Materiales", "costo": "200.000000",
     "salario_base": null, "fsr": null},
    {"id": 202, "clave": "MO-PEON", "descripcion": "…", "unidad": "jor",
     "tipo": 2, "naturaleza": "Mano de Obra", "costo": "300.000000",
     "salario_base": "218.450000", "fsr": "1.373320"}
  ],
  "explosion_por_unidad": [         # insumos por UNA unidad de cada concepto usado en el árbol
    {"concepto": 702, "insumos": [[101, "0.51", "102.00"], [301, null, "0.24"]]}
  ]
}
```

- `tipo` del recurso es `TipoRecurso` de Opus (1 material, 2 mano de obra, 3 herramienta,
  4 equipo, 5 equipo con costo horario, 6 auxiliar, 7 concepto, 8 trabajos, 10 flete).
- La explosión baja por las matrices hasta los insumos hoja y no entra al equipo con costo horario
  (tipo 5). Una cantidad `null` es un insumo en porcentaje (`(%)mo`): solo aporta importe.
- La explosión de un renglón es la de su recurso por su `cantidad` (tal cual, sin redondear);
  la de un agrupador, la suma de la de sus conceptos. Úsala con `PresupuestoOpus.explosion()`.
- `salario_base` y `fsr` son `SalarioBase` y `FactorDeSalarioReal` de la tabla `ManoDeObra`: lo
  que se paga por jornada y el factor de salario real; `costo` es su producto, a centavos. Los
  traen las categorías y las cuadrillas (con FSR 1); los demás recursos van con los dos en `null`.
  La versión 1 no los traía.
- Las claves se guardan tal como vienen de Opus (sin recortar espacios ni cambiar mayúsculas).
- Cada cifra es finita y cabe en la columna donde se guarda al publicar (`DE_OPUS`,
  `POR_UNIDAD`); con una que no, el archivo no es válido.
- Cada texto se puede guardar: es texto, sin el carácter nulo ni medio par suelto, y la clave, la
  unidad, la naturaleza y los dos identificadores del archivo de Opus caben en su columna
  (`LARGO_DE_LA_CLAVE` y los demás). Con uno que no, el archivo no es válido.
- Descomprimido pesa a lo más `TAMANO_DESCOMPRIMIDO_MAXIMO`.
- El rechazo que repite algo del archivo (su versión, o lo que una sección trae mal) cita solo su
  principio, hasta `LARGO_DE_LA_CITA` caracteres, y con «?» por lo que no se puede escribir.
- Un cambio que rompa a quien lee la versión de hoy sube `version`; `leer()` lee solo la de hoy.
"""

import gzip
import io
import json
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Literal

from cuentas import enviados

FORMATO = "control-obra/presupuesto-opus"
VERSION = 2

# Un archivo del importador pesa unos pocos MB descomprimido: esto deja margen de sobra y cuida la
# memoria del servidor, que al leerlo ocupa varias veces lo que pesa.
TAMANO_DESCOMPRIMIDO_MAXIMO = 10 * 1024 * 1024
_PARTE = 1024 * 1024  # Se descomprime de a poco para no pasar del máximo.

# Los dígitos y los decimales de las columnas donde quedan las cifras al publicar: las de Opus y
# las de la explosión por unidad (`presupuesto.models`, que este archivo no importa).
DE_OPUS = (24, 6)
POR_UNIDAD = (50, 30)
# Con más decimales, Postgres rechaza la cifra en lugar de redondearla.
_DECIMALES_DE_POSTGRES = 16383

# Los caracteres de las columnas donde quedan los textos con tope al publicar: la clave y la
# unidad de un renglón o de un insumo, la naturaleza del insumo y los dos identificadores del
# archivo de Opus en el presupuesto. La descripción no tiene tope.
LARGO_DE_LA_CLAVE = 100
LARGO_DE_LA_UNIDAD = 40
LARGO_DE_LA_NATURALEZA = 100
LARGO_DEL_IDENTIFICADOR = 36
# Lo más que un rechazo repite de lo que trae el archivo, que puede ser del largo que sea.
LARGO_DE_LA_CITA = 100

TipoRenglon = Literal["raiz", "agrupador", "concepto"]
_TIPOS_RENGLON = ("raiz", "agrupador", "concepto")


# El `TipoRecurso` de Opus de la mano de obra. `presupuesto.models.TipoRecurso.MANO_DE_OBRA` toma
# su valor de aquí: es el mismo número, escrito una vez.
TIPO_MANO_DE_OBRA = 2


def es_porcentaje(unidad: str) -> bool:
    """`(%)mo`: el insumo aporta importe, no cantidad."""
    return "%" in unidad


def es_mano_de_obra(tipo: int, unidad: str) -> bool:
    """Mano de obra de Opus (tipo 2) con jornales: la que se lee a salario base. Lo que va en
    porcentaje no lo es aunque Opus lo traiga de tipo 2. La única regla: la leen el archivo
    (`PresupuestoOpus.sin_salario_base`) y la versión (`InsumoExplotado.es_mano_de_obra` y
    `versiones.sin_salario_base`). Vive aquí porque el archivo no importa los modelos."""
    return tipo == TIPO_MANO_DE_OBRA and not es_porcentaje(unidad)


class ArchivoInvalido(Exception):
    """El archivo no es del importador de Opus o no cumple el formato."""


@dataclass(frozen=True)
class Origen:
    """De qué archivo de Opus y de qué respaldo salió el presupuesto."""

    respaldo: str
    sha256: str
    family_guid: str
    recovery_fork_id: str
    binding_id: str
    nombre_base: str
    fecha_creacion_base: str
    fecha_respaldo: str
    proyecto_id: int
    proyecto: str
    hoja_id: int
    version_opus: str


@dataclass(frozen=True)
class Renglon:
    id: int
    padre_id: int | None
    indice: int
    nivel: int
    tipo: TipoRenglon
    clave: str | None
    descripcion: str
    unidad: str | None
    recurso_id: int | None
    cantidad: Decimal
    precio_unitario: Decimal
    total: Decimal


@dataclass(frozen=True)
class Recurso:
    id: int
    clave: str
    descripcion: str
    unidad: str
    tipo: int
    naturaleza: str
    costo: Decimal
    # De la tabla `ManoDeObra` de Opus: lo que se paga por jornada y el factor de salario real, con
    # que `costo` es el salario base por el FSR, a centavos. None en lo que no es mano de obra.
    salario_base: Decimal | None
    fsr: Decimal | None

    @property
    def tiene_salario(self) -> bool:
        """Trae salario base y FSR: lo que publicar guarda como su salario en la versión."""
        return self.salario_base is not None and self.fsr is not None


@dataclass(frozen=True)
class LineaDeExplosion:
    """Un insumo por unidad de un concepto. `cantidad` es None si el insumo va en porcentaje."""

    recurso_id: int
    cantidad: Decimal | None
    importe: Decimal


@dataclass(frozen=True)
class Insumo:
    recurso: Recurso
    cantidad: Decimal | None
    importe: Decimal


@dataclass(frozen=True)
class VariosSalariosBase:
    """Una categoría de mano de obra cuyas copias en el archivo traen más de un salario base
    (`PresupuestoOpus.con_varios_salarios_base`)."""

    clave: str
    descripcion: str
    # Los distintos, en el orden de las copias: el primero es el de la primera copia.
    salarios_base: tuple[Decimal, ...]

    @property
    def se_publica_con(self) -> Decimal:
        """El de la primera copia: el que publicar guarda para la clave."""
        return self.salarios_base[0]


@dataclass(frozen=True)
class PresupuestoOpus:
    origen: Origen
    renglones: tuple[Renglon, ...]
    recursos: dict[int, Recurso]
    explosion_por_unidad: dict[int, tuple[LineaDeExplosion, ...]]
    _hijos: dict[int, list[Renglon]] = field(init=False, repr=False, compare=False)
    _por_id: dict[int, Renglon] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "_por_id", {r.id: r for r in self.renglones})
        hijos: dict[int, list[Renglon]] = {}
        for renglon in self.renglones:
            if renglon.padre_id is not None:
                hijos.setdefault(renglon.padre_id, []).append(renglon)
        object.__setattr__(self, "_hijos", hijos)

    @property
    def raiz(self) -> Renglon:
        return self.renglones[0]

    def renglon(self, renglon_id: int) -> Renglon:
        return self._por_id[renglon_id]

    def hijos(self, renglon_id: int) -> list[Renglon]:
        """Los hijos directos, en el orden de Opus (`Indice`)."""
        return list(self._hijos.get(renglon_id, []))

    def importe_conceptos(self) -> Decimal:
        return sum((r.total for r in self.renglones if r.tipo == "concepto"), Decimal(0))

    def explosion(self, renglon_id: int) -> list[Insumo]:
        """Insumos hoja de un concepto o de todo lo que cuelga de un agrupador, por recurso."""
        acumulado: dict[int, list] = {}
        for concepto in self._conceptos_bajo(renglon_id):
            for linea in self.explosion_por_unidad.get(concepto.recurso_id, ()):
                suma = acumulado.setdefault(linea.recurso_id, [Decimal(0), Decimal(0)])
                if linea.cantidad is None:
                    suma[0] = None
                else:
                    suma[0] += concepto.cantidad * linea.cantidad
                suma[1] += concepto.cantidad * linea.importe
        return [
            Insumo(self.recursos[rid], cantidad, importe)
            for rid, (cantidad, importe) in sorted(acumulado.items())
        ]

    def hojas(self) -> list[Recurso]:
        """Los insumos hoja de la explosión, por id. Puede traer dos con la misma clave (dos
        recursos de Opus idénticos): al publicar, los dos van al mismo insumo de la obra."""
        ids = {
            linea.recurso_id for lineas in self.explosion_por_unidad.values() for linea in lineas
        }
        return [self.recursos[rid] for rid in sorted(ids)]

    def hojas_por_clave(self) -> list[Recurso]:
        """`hojas` con una sola por clave (la primera): las demás son idénticas."""
        por_clave: dict[str, Recurso] = {}
        for recurso in self.hojas():
            por_clave.setdefault(recurso.clave, recurso)
        return list(por_clave.values())

    def sin_salario_base(self) -> list[Recurso]:
        """Las categorías de mano de obra (`es_mano_de_obra`) de la explosión que no traen
        salario base, por clave: las que publicar no guardará con salario. Las cuadrillas no
        llegan a la explosión y lo que va en porcentaje no es una categoría: no se nombran."""
        return sorted(
            (
                recurso
                for recurso in self.hojas_por_clave()
                if es_mano_de_obra(recurso.tipo, recurso.unidad) and not recurso.tiene_salario
            ),
            key=lambda recurso: recurso.clave,
        )

    def con_varios_salarios_base(self) -> list[VariosSalariosBase]:
        """Las categorías de mano de obra (`es_mano_de_obra`) de la explosión con copias (`hojas`
        con su clave, su descripción y su unidad) de otro salario base, por clave: publicar guarda
        uno por clave, la primera copia, y todos sus jornales se leen a su salario. Solo si la
        primera trae salario (`Recurso.tiene_salario`) y otra copia con salario trae otro salario
        base: el FSR no cuenta, y una copia sin salario, tampoco."""
        copias: dict[str, list[Recurso]] = {}
        for recurso in self.hojas():
            copias.setdefault(recurso.clave, []).append(recurso)
        varias = []
        for clave in sorted(copias):
            primera, *_ = suyas = copias[clave]
            if (
                not es_mano_de_obra(primera.tipo, primera.unidad)
                or not primera.tiene_salario
                or len({(r.descripcion, r.unidad) for r in suyas}) > 1
            ):
                continue
            # Distintos por su valor, en el orden de las copias: «218.45» y «218.450000» son uno.
            salarios = tuple(dict.fromkeys(r.salario_base for r in suyas if r.tiene_salario))
            if len(salarios) > 1:
                varias.append(VariosSalariosBase(clave, primera.descripcion, salarios))
        return varias

    def _conceptos_bajo(self, renglon_id: int):
        pendientes = [self.renglon(renglon_id)]
        while pendientes:
            renglon = pendientes.pop()
            if renglon.tipo == "concepto":
                yield renglon
            pendientes.extend(self._hijos.get(renglon.id, []))


def escribir(presupuesto: PresupuestoOpus) -> bytes:
    contenido = {
        "formato": FORMATO,
        "version": VERSION,
        "origen": asdict(presupuesto.origen),
        "renglones": [_a_json(asdict(r)) for r in presupuesto.renglones],
        "recursos": [_a_json(asdict(r)) for r in presupuesto.recursos.values()],
        "explosion_por_unidad": [
            {
                "concepto": concepto,
                "insumos": [
                    [linea.recurso_id, _texto(linea.cantidad), _texto(linea.importe)]
                    for linea in lineas
                ],
            }
            for concepto, lineas in presupuesto.explosion_por_unidad.items()
        ],
    }
    texto = json.dumps(contenido, ensure_ascii=False, separators=(",", ":"))
    return gzip.compress(texto.encode("utf-8"), mtime=0)


def leer(datos: bytes) -> PresupuestoOpus:
    """El presupuesto de un archivo del importador; `ArchivoInvalido` si no cumple el formato."""
    texto = _descomprimir(datos)
    try:
        contenido = json.loads(texto)
    except (ValueError, RecursionError) as error:  # el segundo, con listas dentro de listas sin fin
        raise ArchivoInvalido("El archivo no es un archivo del importador de Opus.") from error
    if not isinstance(contenido, dict) or contenido.get("formato") != FORMATO:
        raise ArchivoInvalido("El archivo no es un archivo del importador de Opus.")
    if contenido.get("version") != VERSION:
        raise ArchivoInvalido(
            f"El archivo es la versión {_citado(contenido.get('version'))} del archivo; esta app "
            f"lee la {VERSION}. Genera el archivo con el importador de esta versión de la app."
        )
    origen = _seccion(contenido, "origen", _origen)
    renglones = _seccion(contenido, "renglones", lambda filas: tuple(_renglon(f) for f in filas))
    recursos = _seccion(
        contenido, "recursos", lambda filas: {r.id: r for r in (_recurso(f) for f in filas)}
    )
    explosion = _seccion(
        contenido,
        "explosion_por_unidad",
        lambda filas: {_entero(f["concepto"]): _lineas(f["insumos"]) for f in filas},
    )
    _validar_arbol(renglones)
    _validar_referencias(renglones, recursos, explosion)
    return PresupuestoOpus(
        origen=origen, renglones=renglones, recursos=recursos, explosion_por_unidad=explosion
    )


def _descomprimir(datos: bytes) -> bytearray:
    """El gzip descomprimido por partes, sin pasar de `TAMANO_DESCOMPRIMIDO_MAXIMO`."""
    texto = bytearray()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(datos)) as archivo:
            while len(texto) <= TAMANO_DESCOMPRIMIDO_MAXIMO and (parte := archivo.read(_PARTE)):
                texto += parte
    except (OSError, EOFError, zlib.error) as error:
        raise ArchivoInvalido(
            "El archivo no es válido: no es un archivo del importador de Opus o está dañado."
        ) from error
    if len(texto) > TAMANO_DESCOMPRIMIDO_MAXIMO:
        raise ArchivoInvalido(
            "El archivo no es válido: descomprimido es demasiado grande para ser del importador "
            f"(más de {TAMANO_DESCOMPRIMIDO_MAXIMO // 2**20} MB)."
        )
    return texto


def _seccion[T](contenido: dict, nombre: str, convertir: Callable[..., T]) -> T:
    if nombre not in contenido:
        raise ArchivoInvalido(f"Al archivo le falta la sección «{nombre}».")
    try:
        return convertir(contenido[nombre])
    except (KeyError, TypeError, ValueError, ArithmeticError) as error:
        raise ArchivoInvalido(
            f"La sección «{nombre}» no tiene el formato esperado ({_citado(repr(error))})."
        ) from error


def _citado(valor) -> str:
    """`valor` como se cita en un rechazo: su principio, hasta `LARGO_DE_LA_CITA`, y «…» si se
    recortó. Lo que no se puede escribir en UTF-8 (medio par suelto) va como «?»: el rechazo se
    pinta en la página."""
    texto = str(valor).encode("utf-8", "replace").decode()
    if len(texto) <= LARGO_DE_LA_CITA:
        return texto
    return f"{texto[:LARGO_DE_LA_CITA]}…"


_ENTEROS_DEL_ORIGEN = ("proyecto_id", "hoja_id")
_LARGOS_DEL_ORIGEN = {
    "recovery_fork_id": LARGO_DEL_IDENTIFICADOR,
    "family_guid": LARGO_DEL_IDENTIFICADOR,
}
# Los que publicar guarda en una columna de texto: los demás pueden venir vacíos de Opus.
_TEXTOS_DEL_ORIGEN = (*_LARGOS_DEL_ORIGEN, "proyecto")


def _origen(datos: dict) -> Origen:
    origen = Origen(**datos)
    for campo in datos:
        if campo not in _ENTEROS_DEL_ORIGEN:
            _letras(
                datos,
                campo,
                largo=_LARGOS_DEL_ORIGEN.get(campo),
                o_nada=campo not in _TEXTOS_DEL_ORIGEN,
            )
    return origen


def _renglon(fila: dict) -> Renglon:
    if fila["tipo"] not in _TIPOS_RENGLON:
        raise ValueError(f"tipo de renglón {fila['tipo']!r}")
    return Renglon(
        id=_entero(fila["id"]),
        padre_id=None if fila["padre_id"] is None else _entero(fila["padre_id"]),
        indice=_entero(fila["indice"], bits=32),
        nivel=_entero(fila["nivel"], bits=16),
        tipo=fila["tipo"],
        clave=_letras(fila, "clave", largo=LARGO_DE_LA_CLAVE, o_nada=True),
        descripcion=_letras(fila, "descripcion"),
        unidad=_letras(fila, "unidad", largo=LARGO_DE_LA_UNIDAD, o_nada=True),
        recurso_id=None if fila["recurso_id"] is None else _entero(fila["recurso_id"]),
        cantidad=_numero(fila["cantidad"], DE_OPUS),
        precio_unitario=_numero(fila["precio_unitario"], DE_OPUS),
        total=_numero(fila["total"], DE_OPUS),
    )


def _recurso(fila: dict) -> Recurso:
    # Lo que Opus deja vacío en un recurso (su clave, su naturaleza) viene `null` y se lee «None»,
    # como siempre se ha guardado: leerlo de otro modo lo haría pasar por un insumo que cambió.
    return Recurso(
        id=_entero(fila["id"]),
        clave=str(_letras(fila, "clave", largo=LARGO_DE_LA_CLAVE, o_nada=True)),
        descripcion=_letras(fila, "descripcion"),
        unidad=_letras(fila, "unidad", largo=LARGO_DE_LA_UNIDAD),
        tipo=_entero(fila["tipo"], bits=16),
        naturaleza=str(_letras(fila, "naturaleza", largo=LARGO_DE_LA_NATURALEZA, o_nada=True)),
        costo=_numero(fila["costo"], DE_OPUS),
        salario_base=_numero_o_nada(fila["salario_base"], DE_OPUS),
        fsr=_numero_o_nada(fila["fsr"], DE_OPUS),
    )


def _numero(texto: str, columna: tuple[int, int]) -> Decimal:
    """La cifra tal cual viene, si es finita y cabe en su `columna` (dígitos, decimales) ya
    redondeada, como la redondea Postgres al guardarla (`enviados.en_su_columna`); si no,
    `ValueError` o `InvalidOperation`."""
    cifra = Decimal(texto)
    if enviados.en_su_columna(cifra, *columna) is None:
        raise ValueError("una cifra no es un número finito o no cabe en su columna")
    if cifra.as_tuple().exponent < -_DECIMALES_DE_POSTGRES:
        raise ValueError("una cifra trae demasiados decimales")
    return cifra


def _numero_o_nada(texto: str | None, columna: tuple[int, int]) -> Decimal | None:
    return None if texto is None else _numero(texto, columna)


def _entero(valor, *, bits: int = 64) -> int:
    """El entero, si cabe en una columna de `bits`; si no, `ValueError` u `OverflowError`."""
    entero = int(valor)
    if not -(2 ** (bits - 1)) <= entero < 2 ** (bits - 1):
        raise ValueError("un entero no cabe")
    return entero


def _letras(
    fila: dict, campo: str, *, largo: int | None = None, o_nada: bool = False
) -> str | None:
    """El texto de `campo` tal cual viene, si se puede guardar: es texto, sin el carácter nulo ni
    medio par suelto (que Postgres no guarda), y cabe en los `largo` caracteres de su columna.
    Con `o_nada` puede venir vacío (`null`). Si no, `TypeError` o `ValueError`. El único lector
    de un texto del archivo: del origen, de un renglón o de un recurso."""
    valor = fila[campo]
    if valor is None and o_nada:
        return None
    if not isinstance(valor, str):
        raise TypeError(f"«{campo}» no es texto")
    if "\0" in valor:
        raise ValueError(f"«{campo}» trae un carácter nulo")
    try:
        valor.encode()
    except UnicodeEncodeError:
        raise ValueError(f"«{campo}» trae un carácter que no se puede guardar") from None
    if largo is not None and len(valor) > largo:
        raise ValueError(f"«{campo}» lleva más de {largo} caracteres")
    return valor


def _lineas(insumos: list) -> tuple[LineaDeExplosion, ...]:
    return tuple(
        LineaDeExplosion(
            _entero(rid), _numero_o_nada(cantidad, POR_UNIDAD), _numero(importe, POR_UNIDAD)
        )
        for rid, cantidad, importe in insumos
    )


def _validar_arbol(renglones: tuple[Renglon, ...]) -> None:
    if not renglones or renglones[0].padre_id is not None or renglones[0].tipo != "raiz":
        raise ArchivoInvalido("El primer renglón tiene que ser la raíz del presupuesto.")
    vistos = {renglones[0].id: renglones[0]}
    for renglon in renglones[1:]:
        if renglon.padre_id is None:
            raise ArchivoInvalido("El archivo trae más de una raíz.")
        if renglon.id in vistos:
            raise ArchivoInvalido(f"El renglón {renglon.id} viene repetido.")
        padre = vistos.get(renglon.padre_id)
        if padre is None:
            raise ArchivoInvalido(
                f"El renglón {renglon.id}: su padre {renglon.padre_id} no existe "
                "(o viene después de él)."
            )
        if renglon.nivel != padre.nivel + 1:
            raise ArchivoInvalido(
                f"El renglón {renglon.id} tiene nivel {renglon.nivel} y su padre {padre.id}, "
                f"nivel {padre.nivel}."
            )
        if padre.tipo == "concepto":
            raise ArchivoInvalido(f"El renglón {renglon.id} cuelga de un concepto.")
        vistos[renglon.id] = renglon


def _validar_referencias(
    renglones: tuple[Renglon, ...],
    recursos: dict[int, Recurso],
    explosion: dict[int, tuple[LineaDeExplosion, ...]],
) -> None:
    for renglon in renglones:
        if renglon.tipo != "concepto":
            continue
        if renglon.recurso_id not in recursos or renglon.recurso_id not in explosion:
            raise ArchivoInvalido(
                f"El concepto {renglon.id} usa el recurso {renglon.recurso_id} que no viene en "
                "«recursos» o en «explosion_por_unidad»."
            )
    for concepto, lineas in explosion.items():
        for linea in lineas:
            if linea.recurso_id not in recursos:
                raise ArchivoInvalido(
                    f"La explosión del concepto {concepto} usa el recurso {linea.recurso_id} que "
                    "no viene en «recursos»."
                )


def _a_json(datos: dict) -> dict:
    return {k: _texto(v) if isinstance(v, Decimal) else v for k, v in datos.items()}


def _texto(valor: Decimal | None) -> str | None:
    return None if valor is None else str(valor)
