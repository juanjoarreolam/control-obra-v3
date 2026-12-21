"""Leer una hoja de un libro de Excel (.xlsx) que alguien subió, sin armar el libro.

    filas(zip_, hoja, *, columnas, letras) -> (número de fila, valores) de cada fila de la hoja
        # FaltaLaHoja, LibroEstricto, DemasiadoContenido; ValueError, LookupError, ArithmeticError
        # u OSError (con los de `zipfile`) si el libro está dañado

Del libro se abre solo lo que dice cómo leer esa hoja, cada parte una vez: los tipos de contenido
(qué parte es el libro y cuál los textos compartidos), el libro (sus hojas y si sus fechas cuentan
desde 1904), sus relaciones (qué parte es la hoja), los estilos (cuáles son de fecha, por su
formato de número), los textos compartidos y la hoja. Lo demás que traiga no se abre, sea lo que
sea: otras hojas, vínculos a otros libros, tablas dinámicas, gráficas, imágenes, comentarios. Y de
las partes que sí se abren se pasa de largo lo que no hace falta: nombres definidos, vistas,
fuentes, bordes, anchos de columna, celdas combinadas, validaciones, formato condicional, ligas.

Cada parte se recorre conforme se descomprime, sin guardar nada por etiqueta: la memoria depende de
los valores que se entregan, no de cuántas etiquetas o atributos trae el XML. Tampoco de sus
nombres: una parte trae a lo más `NOMBRES_DISTINTOS`, y la dirección de un espacio de nombres,
que va adelante de cada nombre que se lee, mide a lo más `LARGO_DEL_ESPACIO_DE_NOMBRES`. Ni del
texto que no cabe en una celda: de cada texto se guarda a lo más una letra más de las que pide
quien lee (`letras`). Aun así, las partes que no son la hoja ni los textos compartidos traen entre
todas a lo más `ETIQUETAS_DE_LO_DEMAS`, y los estilos, `FORMATOS_PROPIOS`. Lo que pesa el libro,
y cuántas etiquetas y atributos trae en total, lo topa quien lo abre; mientras se lee una
etiqueta, sus atributos sí están enteros en memoria, y por eso una etiqueta pesa a lo más
`PESO_DE_UNA_ETIQUETA`.

El libro guardado como «Libro Open XML estricto» escribe sus partes en otros espacios de nombres:
no se lee, y se dice (`LibroEstricto`).

Los valores salen como los da `openpyxl.load_workbook(read_only=True, data_only=True)`, y con
sus mismas funciones: texto, entero o decimal, fecha u hora si el estilo de la celda es de fecha,
verdadero o falso, o None. El XML no lleva DTD: un libro de Excel nunca la trae.
"""

import posixpath
import zipfile
from collections.abc import Iterator
from xml.parsers import expat

from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format, is_timedelta_format
from openpyxl.utils import coordinate_to_tuple
from openpyxl.utils.datetime import (
    CALENDAR_MAC_1904,
    CALENDAR_WINDOWS_1900,
    from_excel,
    from_ISO8601,
)
from openpyxl.xml.constants import (
    ARC_CONTENT_TYPES,
    ARC_STYLE,
    ARC_WORKBOOK,
    REL_NS,
    SHARED_STRINGS,
    SHEET_MAIN_NS,
    XLSM,
    XLSX,
    XLTM,
    XLTX,
)

# Lo más que traen, entre todas, las partes que no son la hoja ni los textos compartidos: tipos de
# contenido, libro, sus relaciones y estilos. En la plantilla suman 155 etiquetas y en un libro
# guardado con Excel, entre 90 y 125; los estilos de un libro al que se le ha pegado formato de
# muchos otros llegan a unos miles.
ETIQUETAS_DE_LO_DEMAS = 50_000
# Lo más que mide el código de un formato de número en Excel.
LARGO_DEL_FORMATO = 255
# Los nombres distintos que trae una parte, a lo más, entre etiquetas, atributos y prefijos de
# espacio de nombres. El lector de XML guarda cada uno que ve mientras lee la parte; una hoja o
# los estilos de un libro guardado con Excel traen unos setenta.
NOMBRES_DISTINTOS = 5000
# Lo más que mide la dirección de un espacio de nombres. El lector de XML entrega cada nombre de
# etiqueta y de atributo con ella adelante, escrita de nuevo cada vez, aunque en el archivo vaya
# una sola, y leerlo tarda en proporción; las de un libro guardado con Excel miden menos de cien
# letras.
LARGO_DEL_ESPACIO_DE_NOMBRES = 255
# Lo más que pesa una etiqueta con sus atributos, o un comentario. El lector de XML la guarda
# entera, y más de una vez, hasta que termina; las de un libro guardado con Excel pesan unos
# cientos de bytes. Se mide al terminar cada trozo de la parte por lo que el lector lleva recibido
# sin avisar de nada, y el lector puede esperar a tener el doble antes de intentar otra vez: la de
# hasta la mitad se lee siempre, y la que pasa de este peso y un trozo más, nunca.
PESO_DE_UNA_ETIQUETA = 2**20
# Los formatos de número propios que trae un libro, a lo más. Excel admite unos cientos, y ver si
# uno es de fecha cuesta más mientras más largo es.
FORMATOS_PROPIOS = 1000

_TIPOS_DE_LIBRO = (XLTM, XLTX, XLSM, XLSX)  # en el orden en que se buscan
_FILA, _VALOR, _EN_LINEA, _COMPARTIDO = (
    f"{SHEET_MAIN_NS}}}{local}" for local in ("row", "v", "is", "si")
)
_ID_DE_RELACION = f"{REL_NS}}}id"
# Con lo que empiezan los espacios de nombres de un «Libro Open XML estricto».
_ESTRICTO = "http://purl.oclc.org/ooxml/"
# Los tipos de celda cuyo valor se convierte: de los demás sale el texto tal cual.
_NO_SON_TEXTO = ("n", "s", "b", "d")
_TROZO = 2**16


class FaltaLaHoja(Exception):
    """El libro no trae la hoja que se pidió."""


class DemasiadoContenido(Exception):
    """Las partes que no son la hoja ni los textos compartidos pasan de
    `ETIQUETAS_DE_LO_DEMAS`, o los formatos de número propios, de `FORMATOS_PROPIOS`."""


class LibroEstricto(Exception):
    """El libro está guardado como «Libro Open XML estricto»: sus partes van en otros espacios de
    nombres y no se leen."""


class XmlIlegible(ValueError):
    """Una parte del libro no es XML bien formado, trae DTD, pasa de `NOMBRES_DISTINTOS`,
    declara un espacio de nombres con una dirección de más de `LARGO_DEL_ESPACIO_DE_NOMBRES` o
    trae una etiqueta de más de `PESO_DE_UNA_ETIQUETA`."""


def filas(
    zip_: zipfile.ZipFile, hoja: str, *, columnas: int, letras: int
) -> Iterator[tuple[int, tuple]]:
    """Cada fila que trae la hoja `hoja`, en orden: (su número, sus valores en las primeras
    `columnas` columnas), o (su número, ()) si ahí no trae ninguno. Las filas que la hoja no
    escribe no salen; una que repite número o va hacia atrás tampoco.

    Un texto de hasta `letras` letras sale entero; el que trae más, cortado a `letras` + 1: con
    eso quien lo recibe sabe que se pasa, y no se guarda entero. Un valor que no es texto (número,
    fecha, verdadero o falso) y mide más no se lee a medias: es un `ValueError`."""
    tope = _Tope(ETIQUETAS_DE_LO_DEMAS)
    libro, compartidos = _partes(zip_, tope)
    relacion, epoca = _del_libro(zip_, libro, hoja, tope)
    parte = _destino(zip_, libro, relacion, tope)
    fechas, duraciones = _estilos_de_fecha(zip_, tope)
    textos = _textos(zip_, compartidos, letras) if compartidos else []
    recorrido = _Hoja(textos, fechas, duraciones, epoca, columnas, letras)
    for _ in recorrido.recorrer(zip_, parte):
        yield from recorrido.terminadas
        recorrido.terminadas.clear()


# Las partes chicas: de cada etiqueta se mira dónde está y sus atributos.


class _Tope:
    """Las etiquetas que aún caben entre las partes que no son la hoja ni los textos."""

    def __init__(self, etiquetas: int):
        self.quedan = etiquetas

    def gastar(self, etiquetas: int) -> None:
        self.quedan -= etiquetas
        if self.quedan < 0:
            raise DemasiadoContenido


def _etiquetas(zip_, nombre: str, tope: _Tope) -> Iterator[tuple[int, str, dict]]:
    """Cada etiqueta de la parte `nombre`, en orden: (qué tan adentro está, con la raíz en 1; su
    nombre sin el espacio de nombres; sus atributos). Las que trae se descuentan del tope.
    `LibroEstricto` si la raíz va en un espacio de nombres del Open XML estricto."""
    vistas = []
    hondo = 0

    def abre(etiqueta, atributos):
        nonlocal hondo
        hondo += 1
        espacio, _, local = etiqueta.rpartition("}")
        if hondo == 1 and espacio.startswith(_ESTRICTO):
            raise LibroEstricto
        vistas.append((hondo, local, atributos))

    def cierra(_):
        nonlocal hondo
        hondo -= 1

    for _ in _por_trozos(zip_, nombre, _lector(abre, cierra)):
        tope.gastar(len(vistas))
        yield from vistas
        vistas.clear()


def _partes(zip_, tope: _Tope) -> tuple[str, str | None]:
    """La parte del libro y la de los textos compartidos (None si no trae), según los tipos de
    contenido: la primera que se declara de cada tipo."""
    declaradas: dict[str, str] = {}
    por_omision = set()
    for hondo, etiqueta, atributos in _etiquetas(zip_, ARC_CONTENT_TYPES, tope):
        tipo = atributos.get("ContentType")
        if hondo != 2 or (tipo not in _TIPOS_DE_LIBRO and tipo != SHARED_STRINGS):
            continue
        if etiqueta == "Override":
            declaradas.setdefault(tipo, _exigido(atributos, "PartName")[1:])
        elif etiqueta == "Default":
            por_omision.add(tipo)
    libro = next((declaradas[tipo] for tipo in _TIPOS_DE_LIBRO if tipo in declaradas), None)
    if libro is None:
        if por_omision.isdisjoint(_TIPOS_DE_LIBRO):
            raise ValueError("El archivo no declara un libro.")
        libro = ARC_WORKBOOK
    return libro, declaradas.get(SHARED_STRINGS)


def _del_libro(zip_, libro: str, hoja: str, tope: _Tope):
    """La relación de la primera hoja del libro que se llama `hoja` y la fecha desde la que
    cuentan sus números de fecha. `FaltaLaHoja` si no hay tal hoja; `LibroEstricto` si el libro
    está guardado así, tenga o no la hoja."""
    relacion, de_1904, dentro_de = None, False, None
    for hondo, etiqueta, atributos in _etiquetas(zip_, libro, tope):
        if hondo == 2:
            dentro_de = etiqueta
            if etiqueta == "workbookPr":
                de_1904 = atributos.get("date1904", "") not in ("", "false", "f", "0")
            elif etiqueta == "sheets":
                relacion = None
        elif hondo == 3 and dentro_de == "sheets" and relacion is None:
            if atributos.get("name") == hoja:
                relacion = atributos.get(_ID_DE_RELACION) or atributos.get("id") or None
    if relacion is None:
        raise FaltaLaHoja(hoja)
    return relacion, CALENDAR_MAC_1904 if de_1904 else CALENDAR_WINDOWS_1900


def _destino(zip_, libro: str, relacion: str, tope: _Tope) -> str:
    """La parte a la que lleva esa relación del libro."""
    carpeta, nombre = posixpath.split(libro)
    relaciones = posixpath.join(carpeta, "_rels", f"{nombre}.rels")
    suya = None
    for hondo, etiqueta, atributos in _etiquetas(zip_, relaciones, tope):
        if hondo == 2 and etiqueta == "Relationship" and atributos.get("Id") == relacion:
            suya = atributos
    if suya is None:
        raise KeyError(relacion)
    destino = _exigido(suya, "Target")
    if suya.get("TargetMode") == "External":
        return destino
    if destino.startswith("/"):
        return destino[1:]
    return posixpath.normpath(posixpath.join(carpeta, destino))


def _estilos_de_fecha(zip_, tope: _Tope) -> tuple[set[int], set[int]]:
    """Los estilos de celda (por su lugar en la lista) cuyo formato de número es de fecha u hora,
    y de ellos los que son de duración. Cada formato se revisa una sola vez, lo usen los estilos
    que lo usen, y los propios del libro son a lo más `FORMATOS_PROPIOS`."""
    try:
        zip_.getinfo(ARC_STYLE)
    except KeyError:
        return set(), set()
    propios: dict[int, str] = {}
    de_cada_estilo: list[int] = []
    dentro_de = None
    for hondo, etiqueta, atributos in _etiquetas(zip_, ARC_STYLE, tope):
        if hondo == 2:
            dentro_de = etiqueta
            if etiqueta == "numFmts":
                propios = {}
            elif etiqueta == "cellXfs":
                de_cada_estilo = []
        elif hondo == 3 and dentro_de == "numFmts" and etiqueta == "numFmt":
            codigo = _exigido(atributos, "formatCode")
            if len(codigo) > LARGO_DEL_FORMATO:
                raise ValueError("Un formato de número es más largo de lo que admite Excel.")
            propios[int(_exigido(atributos, "numFmtId"))] = codigo
            if len(propios) > FORMATOS_PROPIOS:
                raise DemasiadoContenido
        elif hondo == 3 and dentro_de == "cellXfs" and etiqueta == "xf":
            de_cada_estilo.append(int(atributos.get("numFmtId", 0)))
    fechas, duraciones = set(), set()
    revisados: dict[int, tuple[bool, bool]] = {}
    for estilo, formato in enumerate(de_cada_estilo):
        if formato not in revisados:
            codigo = propios[formato] if formato in propios else BUILTIN_FORMATS.get(formato)
            revisados[formato] = (is_date_format(codigo), is_timedelta_format(codigo))
        es_fecha, es_duracion = revisados[formato]
        if es_fecha:
            fechas.add(estilo)
        if es_duracion:
            duraciones.add(estilo)
    return fechas, duraciones


def _exigido(atributos: dict, nombre: str) -> str:
    try:
        return atributos[nombre]
    except KeyError:
        raise ValueError(f"Falta el atributo {nombre}.") from None


# Los textos compartidos y la hoja: se recorren con el lector de XML avisando de cada etiqueta.


def _lector(abre, cierra):
    """Un lector de XML que avisa al abrir y al cerrar cada etiqueta, y rechaza la DTD, la parte
    con más de `NOMBRES_DISTINTOS` y el espacio de nombres con una dirección de más de
    `LARGO_DEL_ESPACIO_DE_NOMBRES`. Del lado de Python los nombres no se guardan otra vez
    (`intern=None`)."""
    nombres: set = set()  # los de etiqueta y de atributo y, aparte, los prefijos

    def abre_si_cabe(etiqueta, atributos):
        if etiqueta not in nombres:
            _otro_nombre(nombres, etiqueta)
        for atributo in atributos:
            if atributo not in nombres:
                _otro_nombre(nombres, atributo)
        abre(etiqueta, atributos)

    def declara(prefijo, direccion):
        # Avisa del espacio de nombres antes que de la etiqueta que lo declara.
        if direccion and len(direccion) > LARGO_DEL_ESPACIO_DE_NOMBRES:
            raise XmlIlegible("El XML declara un espacio de nombres con una dirección muy larga.")
        if (prefijo, None) not in nombres:
            _otro_nombre(nombres, (prefijo, None))

    lector = expat.ParserCreate(namespace_separator="}", intern=None)
    lector.buffer_text = True
    lector.StartElementHandler = abre_si_cabe
    lector.EndElementHandler = cierra
    lector.StartNamespaceDeclHandler = declara
    lector.StartDoctypeDeclHandler = _sin_dtd
    return lector


def _otro_nombre(nombres: set, nombre) -> None:
    nombres.add(nombre)
    if len(nombres) > NOMBRES_DISTINTOS:
        raise XmlIlegible("El XML trae demasiados nombres distintos.")


def _sin_dtd(*_):
    raise XmlIlegible("El XML trae una DTD.")


def _por_trozos(zip_, nombre: str, lector) -> Iterator[None]:
    """Le da la parte `nombre` al lector conforme se descomprime, y cede el paso después de cada
    trozo para que quien recorre recoja lo que el lector ya vio. `XmlIlegible` si lo que el
    lector lleva desde lo último de que avisó, que es una etiqueta o un comentario sin terminar,
    pasa de `PESO_DE_UNA_ETIQUETA`."""
    dado = avisado = 0
    try:
        with zip_.open(nombre) as parte:
            while trozo := parte.read(_TROZO):
                lector.Parse(trozo, False)
                dado += len(trozo)
                # Hasta dónde avisó el lector; da -1 mientras espera más para intentar otra vez.
                avisado = max(avisado, lector.CurrentByteIndex)
                if dado - avisado > PESO_DE_UNA_ETIQUETA:
                    raise XmlIlegible(
                        f"El XML de {nombre} trae una etiqueta de más de "
                        f"{PESO_DE_UNA_ETIQUETA // 2**20} MB."
                    )
                yield
        lector.Parse(b"", True)
    except expat.ExpatError as error:
        raise XmlIlegible(f"El XML de {nombre} está mal formado: {error}.") from None
    yield


class _Recorrido:
    """Lo común de recorrer los textos compartidos y la hoja: qué tan adentro va, recoger el texto
    de una etiqueta y armar el de una celda como lo hace openpyxl (`Text.content`): su `<t>` y
    luego el `<t>` de cada `<r>`, sin el formato.

    El texto de una etiqueta es el que trae antes de su primera hija; mientras se recoge, y solo
    entonces, el lector avisa también de los trozos de texto. De cada etiqueta se guardan a lo más
    `caben` letras, y de las corridas de una celda, hasta juntarlas: lo demás se pasa de largo.

    Sus atributos, y los de quien hereda, van en casillas fijas (`__slots__`): se leen y se ponen
    en cada etiqueta, y con diccionario CPython tarda más en eso cuando pasan de 29."""

    __slots__ = (
        "_al_recoger",
        "_caben",
        "_corrida_en",
        "_corridas",
        "_de_la_corrida",
        "_en_las_corridas",
        "_hondo",
        "_plano",
        "_se_recoge_en",
        "_texto_en",
        "_trozos",
        "lector",
    )

    def __init__(self, caben: int):
        self.lector = _lector(self._abre, self._cierra)
        self._caben = caben
        self._hondo = 0
        self._trozos: list[str] | None = None
        self._se_recoge_en = 0
        self._al_recoger = None
        self._texto_en = 0  # qué tan adentro está el <si> o el <is> que se arma; 0 si ninguno
        self._corrida_en = 0  # y su <r> abierto
        self._plano = self._de_la_corrida = ""
        self._corridas: list[str] = []
        self._en_las_corridas = 0  # las letras que suman

    def recorrer(self, zip_, nombre: str) -> Iterator[None]:
        """Recorre la parte `nombre` y cede el paso después de cada trozo. Entre uno y otro deja
        de recoger el texto que ya juntó las letras que caben: lo que le sigue no se guarda."""
        for _ in _por_trozos(zip_, nombre, self.lector):
            if self._trozos is not None and sum(map(len, self._trozos)) >= self._caben:
                self.lector.CharacterDataHandler = None
            yield

    def _recoger(self, al_recoger) -> None:
        """Recoge el texto de la etiqueta que se acaba de abrir y se lo da a `al_recoger`."""
        self._trozos = []
        self._se_recoge_en = self._hondo
        self._al_recoger = al_recoger
        self.lector.CharacterDataHandler = self._trozos.append

    def _entregar(self) -> None:
        self.lector.CharacterDataHandler = None  # antes le da al de ahora lo que tenga guardado
        texto = "".join(self._trozos)[: self._caben]
        self._trozos = None
        self._al_recoger(texto)

    def _empezar_texto(self) -> None:
        self._texto_en = self._hondo
        self._plano = ""
        self._corridas = []
        self._en_las_corridas = 0

    def _abre_en_el_texto(self, etiqueta: str) -> None:
        adentro = self._hondo - self._texto_en
        local = etiqueta.rpartition("}")[2]
        if adentro == 1 and local == "t":
            self._recoger(self._poner_plano)
        elif adentro == 1 and local == "r":
            self._corrida_en = self._hondo
            self._de_la_corrida = ""
        elif adentro == 2 and self._corrida_en and local == "t":
            self._recoger(self._poner_de_la_corrida)

    def _poner_plano(self, texto: str) -> None:
        self._plano = texto

    def _poner_de_la_corrida(self, texto: str) -> None:
        self._de_la_corrida = texto

    def _cerrar_corrida(self) -> None:
        self._corrida_en = 0
        if self._de_la_corrida and self._en_las_corridas < self._caben:
            self._corridas.append(self._de_la_corrida)
            self._en_las_corridas += len(self._de_la_corrida)

    def _terminar_texto(self) -> str:
        """El texto de la celda: entero si trae hasta `caben` letras; si trae más, cortado en
        algún lugar después de `caben`."""
        self._texto_en = 0
        return self._plano + "".join(self._corridas)


class _Textos(_Recorrido):
    """Los textos compartidos del libro, en su orden, cada uno con `letras` + 1 letras a lo más.

    Excel escribe `_x005F_` por el guion que va antes de algo como `x000D_`, y al leerlo se le
    quita `x005F_`. Con sus escapes un texto mide menos del doble de lo que mide sin ellos: por
    eso se recoge hasta el doble de `letras`, y el que escrito pasa de ahí sale cortado sin
    quitárselos."""

    __slots__ = ("_letras", "textos")

    def __init__(self, letras: int):
        super().__init__(2 * letras + 1)
        self._letras = letras
        self.textos: list[str] = []

    def _abre(self, etiqueta, atributos):
        self._hondo += 1
        if self._trozos is not None:
            self._entregar()
        if self._texto_en:
            self._abre_en_el_texto(etiqueta)
        elif etiqueta == _COMPARTIDO:
            self._empezar_texto()

    def _cierra(self, etiqueta):
        if self._trozos is not None and self._hondo == self._se_recoge_en:
            self._entregar()
        if self._hondo == self._texto_en:
            escrito = self._terminar_texto()
            if len(escrito) <= self._letras:  # casi todos
                self.textos.append(escrito.replace("x005F_", ""))
            else:
                if len(escrito) <= 2 * self._letras:
                    escrito = escrito.replace("x005F_", "")
                self.textos.append(escrito[: self._letras + 1])
        elif self._corrida_en == self._hondo:
            self._cerrar_corrida()
        self._hondo -= 1


def _textos(zip_, nombre: str, letras: int) -> list[str]:
    recorrido = _Textos(letras)
    for _ in recorrido.recorrer(zip_, nombre):
        pass
    return recorrido.textos


class _Hoja(_Recorrido):
    """Las filas de una hoja. Toda etiqueta dentro de una fila es una celda; va en la columna
    que dice su `r` o, si no lo dice, en la que sigue. De las celdas que caen después de
    `columnas` solo se lleva la cuenta: su valor no se lee. De cada valor se recogen a lo más
    `letras` + 1 letras, que es lo que `_caben`."""

    __slots__ = (
        "_columna",
        "_columnas",
        "_duraciones",
        "_en_linea",
        "_epoca",
        "_estilo",
        "_fechas",
        "_fila_en",
        "_numero",
        "_se_lee",
        "_sigue",
        "_textos",
        "_tipo",
        "_valor",
        "_valores",
        "_ya_trae_texto",
        "_ya_trae_valor",
        "terminadas",
    )

    def __init__(self, textos, fechas, duraciones, epoca, columnas: int, letras: int):
        super().__init__(letras + 1)
        self.terminadas: list[tuple[int, tuple]] = []
        self._textos, self._fechas, self._duraciones = textos, fechas, duraciones
        self._epoca, self._columnas = epoca, columnas
        self._fila_en = 0  # qué tan adentro está la fila abierta; 0 si ninguna
        self._numero = 0  # el de la última fila vista
        self._sigue = 1  # el menor número con que sale la fila que sigue
        self._valores: dict[int, object] = {}
        self._columna = 0
        self._se_lee = False
        self._tipo, self._estilo = "n", 0
        self._valor: str | None = None
        self._en_linea: str | None = None
        self._ya_trae_valor = self._ya_trae_texto = False

    def _abre(self, etiqueta, atributos):
        self._hondo += 1
        if not self._fila_en:
            if etiqueta == _FILA:
                self._empezar_fila(atributos)
            return
        if self._trozos is not None:
            self._entregar()
        adentro = self._hondo - self._fila_en
        if adentro == 1:
            self._empezar_celda(atributos)
        elif not self._se_lee:
            return
        elif self._texto_en:
            self._abre_en_el_texto(etiqueta)
        elif adentro == 2:
            if self._tipo == "inlineStr":
                if etiqueta == _EN_LINEA and not self._ya_trae_texto:
                    self._ya_trae_texto = True
                    self._empezar_texto()
            elif etiqueta == _VALOR and not self._ya_trae_valor:
                self._ya_trae_valor = True
                self._recoger(self._poner_valor)

    def _cierra(self, etiqueta):
        if self._fila_en:
            if self._trozos is not None and self._hondo == self._se_recoge_en:
                self._entregar()
            if self._hondo == self._fila_en:
                self._terminar_fila()
            elif self._hondo == self._fila_en + 1:
                if self._se_lee:
                    self._valores[self._columna] = self._leido()
            elif self._hondo == self._texto_en:
                self._en_linea = self._terminar_texto()[: self._caben]
            elif self._corrida_en == self._hondo:
                self._cerrar_corrida()
        self._hondo -= 1

    def _empezar_fila(self, atributos) -> None:
        self._fila_en = self._hondo
        if "r" in atributos:
            self._numero = _numero_de_fila(atributos["r"])
        else:
            self._numero += 1
        self._columna = 0
        self._valores = {}

    def _terminar_fila(self) -> None:
        self._fila_en = 0
        if self._numero < self._sigue:
            return
        self._sigue = self._numero + 1
        valores = self._valores
        if any(valor is not None for valor in valores.values()):
            fila = tuple(valores.get(columna) for columna in range(1, self._columnas + 1))
        else:
            fila = ()
        self.terminadas.append((self._numero, fila))

    def _empezar_celda(self, atributos) -> None:
        coordenada = atributos.get("r")
        if coordenada:
            self._columna = coordinate_to_tuple(coordenada)[1]
        else:
            self._columna += 1
        self._se_lee = self._columna <= self._columnas
        if self._se_lee:
            self._tipo = atributos.get("t", "n")
            estilo = atributos.get("s", 0)
            self._estilo = int(estilo) if estilo else estilo
            self._valor = self._en_linea = None
            self._ya_trae_valor = self._ya_trae_texto = False

    def _poner_valor(self, texto: str) -> None:
        if len(texto) >= self._caben and self._tipo in _NO_SON_TEXTO:
            raise ValueError("Un valor que no es texto mide más de lo que se lee de una celda.")
        self._valor = texto or None

    def _leido(self):
        """El valor de la celda que se cierra, según su tipo."""
        tipo, valor = self._tipo, self._valor
        if tipo == "inlineStr":
            return self._en_linea
        if valor is None:
            return None
        if tipo == "n":
            numero = float(valor) if "." in valor or "E" in valor or "e" in valor else int(valor)
            if self._estilo not in self._fechas:
                return numero
            try:
                return from_excel(numero, self._epoca, timedelta=self._estilo in self._duraciones)
            except (OverflowError, ValueError):
                return "#VALUE!"  # como muestra Excel la fecha que no cabe
        if tipo == "s":
            return self._textos[int(valor)]
        if tipo == "b":
            return bool(int(valor))
        if tipo == "d":
            return from_ISO8601(valor)
        return valor


def _numero_de_fila(escrito: str) -> int:
    try:
        return int(escrito)
    except ValueError:
        numero = float(escrito)
        if not numero.is_integer():
            raise ValueError(f"{escrito} no es un número de fila.") from None
        return int(numero)
