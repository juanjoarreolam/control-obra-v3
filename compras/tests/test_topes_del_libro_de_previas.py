"""Los topes del libro de compras previas (`compras.libro_de_previas.leer`): 30 MB descomprimido,
un millón de etiquetas, 600 mil atributos, 50 mil etiquetas en las partes que no son la hoja ni
los textos compartidos, mil formatos de número propios, mil letras en la dirección de un espacio
de nombres, 5000 filas, 32,767 caracteres por celda de texto y 30 millones entre todas; que solo
lee la hoja de las compras y lo que dice cómo leerla, cada parte una vez y sin guardar nada por
etiqueta ni el texto que no cabe en una celda; que lo demás que traiga el libro no estorba y que
un libro dañado, guardado como Open XML estricto o con partes en otra compresión da su mensaje. Y
que `compras.previas.cargar` lo lee antes de bloquear la obra y en su turno
(`archivos.turno`)."""

import collections
import datetime
import io
import re
import tracemalloc
import zipfile
from xml.etree import ElementTree

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from almacen import unidades
from almacen.models import TipoDeDocumento
from archivos import turno, xlsx
from compras import libro_de_previas, previas
from compras.tests.libros import llenar
from compras.tests.utiles import arboleda
from tests.elementos import elementos

CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": 210.5,
    "fecha": datetime.date(2026, 8, 14),
}
LA_HOJA = "xl/worksheets/sheet2.xml"  # la de «Compras previas», después de LEEME


def _libro(*filas) -> bytes:
    """La plantilla de una obra cualquiera, con `filas`."""
    vacia = libro_de_previas.escribir("Bosques Arboleda", datetime.date(2026, 9, 1), [], [])
    return llenar(vacia, *filas)


def _partes(libro: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(libro)) as zip_:
        return {nombre: zip_.read(nombre) for nombre in zip_.namelist()}


def _armado(partes: dict[str, bytes]) -> io.BytesIO:
    libro = io.BytesIO()
    with zipfile.ZipFile(libro, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zip_:
        for nombre, contenido in partes.items():
            zip_.writestr(nombre, contenido)
    libro.seek(0)
    return libro


def _con_la_fila(numero: int, celda: str) -> io.BytesIO:
    """El libro con el cemento en la fila 2 y, al final, la fila `numero` con esa `celda`."""
    partes = _partes(_libro(CEMENTO))
    fila = f'<row r="{numero}">{celda}</row></sheetData>'.encode()
    assert partes[LA_HOJA].count(b"</sheetData>") == 1
    partes[LA_HOJA] = partes[LA_HOJA].replace(b"</sheetData>", fila)
    return _armado(partes)


def _clave(numero: int) -> str:
    return f'<c r="A{numero}" t="inlineStr"><is><t>MAT-ARE</t></is></c>'


def _claves(filas) -> list[tuple[int, str]]:
    return [(numero, fila["clave"]) for numero, fila in filas]


def test_se_lee_hasta_la_fila_5001_y_con_datos_en_la_5002_se_rechaza():
    justo = libro_de_previas.leer(_con_la_fila(5001, _clave(5001)))

    assert _claves(justo) == [(2, "MAT-CEM"), (5001, "MAT-ARE")]
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_con_la_fila(5002, _clave(5002)))
    assert str(rechazo.value) == (
        "La hoja «Compras previas» trae datos después de la fila 5001: se leen a lo más 5000 "
        "compras. Carga aquí las primeras 5000 y captura las demás en pantalla."
    )


@pytest.fixture
def recorridas(monkeypatch):
    """Los números de las filas que se recorren de la hoja."""
    numeros = []
    original = xlsx.filas

    def anotar(*args, **opciones):
        for numero, valores in original(*args, **opciones):
            numeros.append(numero)
            yield numero, valores

    monkeypatch.setattr(xlsx, "filas", anotar)
    return numeros


def test_una_fila_mas_alla_de_la_ultima_de_excel_se_rechaza_sin_recorrer_hasta_ella(recorridas):
    with pytest.raises(libro_de_previas.LibroIlegible, match="después de la fila 5001"):
        libro_de_previas.leer(_con_la_fila(3_000_000, _clave(3_000_000)))

    # Las que la hoja trae escritas: las de en medio no se recorren.
    assert recorridas == [1, 2, 3_000_000]


def test_una_fila_lejana_sin_datos_no_estorba():
    # La última de Excel, que algunos programas escriben con puro formato.
    filas = libro_de_previas.leer(_con_la_fila(1_048_576, '<c r="A1048576"/>'))

    assert _claves(filas) == [(2, "MAT-CEM")]
    # Pasada la última de Excel no hay fila, ni con puro formato.
    with pytest.raises(libro_de_previas.LibroIlegible, match="después de la fila 5001"):
        libro_de_previas.leer(_con_la_fila(1_048_577, '<c r="A1048577"/>'))


def test_un_libro_de_30_mb_descomprimido_se_lee_y_con_un_byte_mas_se_rechaza():
    partes = _partes(_libro(CEMENTO))
    falta = 30 * 2**20 - sum(len(contenido) for contenido in partes.values())

    justo = libro_de_previas.leer(_armado({**partes, "xl/media/relleno.bin": bytes(falta)}))

    assert _claves(justo) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_armado({**partes, "xl/media/relleno.bin": bytes(falta + 1)}))
    assert str(rechazo.value) == (
        "El archivo descomprimido pesa más de 30 MB: ¿es la plantilla? Quizá trae formato en "
        "miles de filas vacías: descarga la plantilla otra vez, copia ahí tus compras y súbela."
    )


def test_un_libro_con_un_millon_de_etiquetas_se_lee_y_con_una_mas_se_rechaza():
    # Cada etiqueta de 4 bytes ocupa cientos en memoria: el peso solo no basta.
    partes = _partes(_libro(CEMENTO))
    faltan = 1_000_000 - sum(contenido.count(b"<") for contenido in partes.values())

    justo = libro_de_previas.leer(_armado({**partes, "xl/media/relleno.bin": b"<" * faltan}))

    assert _claves(justo) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_armado({**partes, "xl/media/relleno.bin": b"<" * (faltan + 1)}))
    assert str(rechazo.value) == _DEMASIADO_CONTENIDO


_DEMASIADO_CONTENIDO = (
    "El archivo trae demasiado contenido: ¿es la plantilla? Quizá trae formato en miles de filas "
    "vacías: descarga la plantilla otra vez, copia ahí tus compras y súbela."
)


def test_un_libro_con_600_mil_atributos_se_lee_y_con_uno_mas_se_rechaza():
    # Una sola etiqueta puede traer muchos, y cada uno ocupa cientos de bytes al leerse.
    partes = _partes(_libro(CEMENTO))
    faltan = 600_000 - sum(contenido.count(b"=") for contenido in partes.values())

    justo = libro_de_previas.leer(_armado({**partes, "xl/media/relleno.bin": b"=" * faltan}))

    assert _claves(justo) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_armado({**partes, "xl/media/relleno.bin": b"=" * (faltan + 1)}))
    assert str(rechazo.value) == _DEMASIADO_CONTENIDO


def test_la_plantilla_llena_cabe_en_los_topes_con_holgura():
    # 5000 compras con todas sus columnas, 3000 insumos y 1900 partidas: lo más que se espera.
    insumos = [(f"MAT-{i:05d}", f"Insumo número {i}", "pza", "SACO, TON") for i in range(3000)]
    partidas = [("Vivienda tipo", f"Lote {i % 40}", f"Partida {i}") for i in range(1900)]
    vacia = libro_de_previas.escribir("Arboleda", datetime.date(2026, 9, 1), insumos, partidas)
    compra = {
        **CEMENTO,
        "descripcion": "Cemento gris",
        "factor": 0.05,
        "proveedor": "Materiales del Norte",
        "referencia": "F-123",
        "presupuesto": "Vivienda tipo",
        "lote": "Lote 3",
        "partida": "Partida 12",
    }
    partes = _partes(llenar(vacia, *([compra] * 5000)))

    def cuantos(signo: bytes) -> int:
        return sum(contenido.count(signo) for contenido in partes.values())

    # Menos de la mitad de cada tope.
    assert 2 * cuantos(b"<") < libro_de_previas.ETIQUETAS_MAXIMAS
    assert 2 * cuantos(b"=") < libro_de_previas.ATRIBUTOS_MAXIMOS
    assert 2 * sum(map(len, partes.values())) < libro_de_previas.DESCOMPRIMIDO_MAXIMO
    filas = libro_de_previas.leer(_armado(partes))
    assert len(filas) == 5000
    # Cada compra cita aquí 78 letras. Con mil por compra, más de lo que la app guarda de una
    # (clave, unidad, proveedor, referencia y los nombres de su partida), serían 5 millones: la
    # sexta parte del tope.
    letras = sum(len(v) for _, fila in filas for v in fila.values() if isinstance(v, str))
    assert letras == 5000 * 78
    assert libro_de_previas.LETRAS_MAXIMAS >= 6 * 5000 * 1000


# Solo se abre la hoja de las compras.


@pytest.fixture
def abiertas(monkeypatch):
    """El nombre de cada parte del libro que se abre para leerla, en orden."""
    nombres = []
    abrir = zipfile.ZipFile.open

    def anotar(self, name, *args, **opciones):
        nombres.append(getattr(name, "filename", name))
        return abrir(self, name, *args, **opciones)

    monkeypatch.setattr(zipfile.ZipFile, "open", anotar)
    return nombres


def test_solo_se_abre_la_hoja_de_las_compras_por_mas_hojas_que_declare_el_libro(abiertas):
    # Cien hojas más en el libro, todas con la parte de la hoja Insumos.
    partes = _partes(_libro(CEMENTO))
    insumos = re.search(rb'<sheet [^>]*name="Insumos"[^>]*/>', partes["xl/workbook.xml"]).group()
    (relacion,) = re.findall(rb'r:id="(\w+)"', insumos)
    de_insumos = re.search(
        rb'<Relationship [^>]*Id="%s"[^>]*/>' % relacion, partes["xl/_rels/workbook.xml.rels"]
    ).group()
    (parte,) = re.findall(rb'Target="/?([^"]+)"', de_insumos)
    la_de_insumos = parte.decode() if parte.startswith(b"xl/") else f"xl/{parte.decode()}"
    de_mas = b"".join(
        re.sub(rb'sheetId="\d+"', b'sheetId="%d"' % (100 + i), insumos).replace(
            b'name="Insumos"', b'name="De mas %d"' % i
        )
        for i in range(100)
    )
    partes["xl/workbook.xml"] = partes["xl/workbook.xml"].replace(
        b"</sheets>", de_mas + b"</sheets>"
    )
    assert partes["xl/workbook.xml"].count(b"<sheet ") == 104
    libro = _armado(partes)
    abiertas.clear()  # lo de armarlo no cuenta

    filas = libro_de_previas.leer(libro)

    assert _claves(filas) == [(2, "MAT-CEM")]
    # La de insumos, una vez: al contar lo que trae. La de las compras, además, al leerla.
    assert abiertas.count(la_de_insumos) == 1
    assert abiertas.count(LA_HOJA) == 2


_DE_RELACIONES = b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
_VINCULO = "xl/externalLinks/externalLink1.xml"


def test_cada_parte_se_abre_una_vez_para_leerla_por_mas_veces_que_el_libro_la_cite(abiertas):
    # El libro dice cien veces que se vincula con otro, y las cien con la misma parte.
    partes = _partes(_libro(CEMENTO))
    citas = b'<externalReference r:id="rId99"/>' * 100
    partes["xl/workbook.xml"] = _despues_de(
        partes["xl/workbook.xml"],
        b"</sheets>",
        b"<externalReferences %s>%s</externalReferences>" % (_DE_RELACIONES, citas),
    )
    partes["xl/_rels/workbook.xml.rels"] = _antes_de(
        partes["xl/_rels/workbook.xml.rels"],
        b"</Relationships>",
        b'<Relationship Id="rId99" Target="/%s" Type="http://schemas.openxmlformats.org/'
        b'officeDocument/2006/relationships/externalLink"/>' % _VINCULO.encode(),
    )
    partes[_VINCULO] = (
        b'<externalLink xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<externalBook %s r:id="rId1"><sheetNames><sheetName val="Otra"/></sheetNames>'
        b"</externalBook></externalLink>" % _DE_RELACIONES
    )
    partes["xl/externalLinks/_rels/externalLink1.xml.rels"] = (
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rId1" Target="otro.xlsx" TargetMode="External" Type="http://schemas.'
        b'openxmlformats.org/officeDocument/2006/relationships/externalLinkPath"/></Relationships>'
    )
    libro = _armado(partes)
    abiertas.clear()  # lo de armarlo no cuenta

    filas = libro_de_previas.leer(libro)

    assert _claves(filas) == [(2, "MAT-CEM")]
    veces = collections.Counter(abiertas)
    # El vínculo, solo al contar lo que trae el libro; ninguna parte, más de dos veces.
    assert veces[_VINCULO] == 1
    assert veces[LA_HOJA] == 2
    assert max(veces.values()) == 2


def _antes_de(parte: bytes, marca: bytes, de_mas: bytes) -> bytes:
    assert parte.count(marca) == 1
    return parte.replace(marca, de_mas + marca)


def _despues_de(parte: bytes, marca: bytes, de_mas: bytes) -> bytes:
    assert parte.count(marca) == 1
    return parte.replace(marca, marca + de_mas)


# Las partes que no son la hoja ni los textos compartidos tienen su propio tope.

_LO_DEMAS = {
    "[Content_Types].xml": b"</Types>",
    "xl/workbook.xml": b"</workbook>",
    "xl/_rels/workbook.xml.rels": b"</Relationships>",
    "xl/styles.xml": b"</styleSheet>",
}


@pytest.mark.parametrize("parte", _LO_DEMAS)
def test_lo_que_no_es_la_hoja_ni_sus_textos_trae_50_mil_etiquetas_y_con_una_mas_se_rechaza(parte):
    partes = _partes(_libro(CEMENTO))
    ya_trae = sum(
        sum(1 for _ in ElementTree.fromstring(partes[nombre]).iter()) for nombre in _LO_DEMAS
    )
    faltan = 50_000 - ya_trae

    def con(etiquetas: int) -> io.BytesIO:
        relleno = b"<a/>" * etiquetas
        return _armado({**partes, parte: _antes_de(partes[parte], _LO_DEMAS[parte], relleno)})

    justo = libro_de_previas.leer(con(faltan))

    assert 100 < ya_trae < 500  # las de la plantilla: el tope les deja lugar de sobra
    assert _claves(justo) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(con(faltan + 1))
    assert str(rechazo.value) == _DEMASIADO_CONTENIDO


def test_la_hoja_y_los_textos_compartidos_no_cuentan_en_ese_tope():
    # La clave de la fila 3 es el último de 60,001 textos compartidos.
    partes = _partes(_con_la_fila(3, '<c r="A3" t="s"><v>60000</v></c>').getvalue())
    partes[LA_HOJA] = _despues_de(partes[LA_HOJA], b"</sheetData>", b"<a/>" * 60_000)
    partes["xl/sharedStrings.xml"] = (
        b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + b"<si><t>x</t></si>" * 60_000
        + b"<si><t>MAT-ARE</t></si></sst>"
    )
    partes["[Content_Types].xml"] = _antes_de(
        partes["[Content_Types].xml"],
        b"</Types>",
        b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.'
        b'openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>',
    )

    assert _claves(libro_de_previas.leer(_armado(partes))) == [(2, "MAT-CEM"), (3, "MAT-ARE")]


# Lo que el libro trae y no hace falta para leer la hoja se pasa de largo.


def _en_la_hoja(de_mas: str) -> io.BytesIO:
    """El libro con el cemento en la fila 2 y `de_mas` después de las filas de la hoja."""
    partes = _partes(_libro(CEMENTO))
    partes[LA_HOJA] = _despues_de(partes[LA_HOJA], b"</sheetData>", de_mas.encode())
    return _armado(partes)


def _en_el_libro(marca: bytes, de_mas: bytes) -> io.BytesIO:
    partes = _partes(_libro(CEMENTO))
    partes["xl/workbook.xml"] = _antes_de(partes["xl/workbook.xml"], marca, de_mas)
    return _armado(partes)


def _con_el_libro_marcado() -> io.BytesIO:
    partes = _partes(_libro(CEMENTO))
    libro = partes["xl/workbook.xml"]
    assert libro.count(b"<workbook ") == 1
    partes["xl/workbook.xml"] = libro.replace(b"<workbook ", b'<workbook otro="1" ')
    return _armado(partes)


@pytest.mark.parametrize(
    "con_algo_de_mas",
    [
        _con_el_libro_marcado,
        lambda: _en_el_libro(b"</sheets>", b"<sheet/>"),
        lambda: _en_el_libro(b"</workbook>", b"<definedNames><definedName/></definedNames>"),
        lambda: _en_la_hoja("<hyperlinks><hyperlink/></hyperlinks>"),
        lambda: _en_la_hoja("<extLst><ext/></extLst>"),
        lambda: _en_la_hoja('<mergeCells><mergeCell ref="no es un rango"/></mergeCells>'),
    ],
    ids=["atributo", "hoja-sin-nombre", "nombre-definido", "liga", "extension", "combinadas"],
)
def test_lo_que_no_hace_falta_para_leer_la_hoja_no_estorba_venga_como_venga(con_algo_de_mas):
    assert _claves(libro_de_previas.leer(con_algo_de_mas())) == [(2, "MAT-CEM")]


@pytest.mark.parametrize(
    "de_mas",
    [
        lambda n: _con_la_fila(3, _clave(3) + "<c/>" * n),
        lambda n: _con_la_fila(
            3, f'{_clave(3)}<c r="B3" t="inlineStr"><is>{"<r/>" * n}<t>x</t></is></c>'
        ),
        lambda n: _en_la_hoja_con_la_fila_3("<a/>" * n),
        lambda n: _en_la_hoja_con_la_fila_3(
            f"<dataValidations>{'<dataValidation/>' * n}</dataValidations>"
        ),
    ],
    ids=["celdas", "corridas", "sueltas", "validaciones"],
)
def test_leer_no_guarda_nada_por_cada_etiqueta_que_pasa_de_largo(de_mas):
    libro = de_mas(100_000)

    tracemalloc.start()
    try:
        filas = libro_de_previas.leer(libro)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert _claves(filas) == [(2, "MAT-CEM"), (3, "MAT-ARE")]
    # Lo que ocupa leerlo por trozos; con un objeto por etiqueta serían decenas de MB.
    assert pico < 6 * 2**20, f"{pico / 2**20:.1f} MB"


def _en_la_hoja_con_la_fila_3(de_mas: str) -> io.BytesIO:
    partes = _partes(_con_la_fila(3, _clave(3)).getvalue())
    partes[LA_HOJA] = _despues_de(partes[LA_HOJA], b"</sheetData>", de_mas.encode())
    return _armado(partes)


# Una parte trae a lo más 5000 nombres distintos de etiqueta, de atributo y de prefijo.


def _con_nombres_distintos(cuantos: int, de_mas) -> io.BytesIO:
    """El libro con el cemento en la fila 2 y, en su hoja, `cuantos` nombres distintos entre
    etiquetas, atributos y prefijos de espacio de nombres."""
    partes = _partes(_libro(CEMENTO))
    hoja = ElementTree.fromstring(partes[LA_HOJA])
    ya_trae = {e.tag for e in hoja.iter()} | {a for e in hoja.iter() for a in e.attrib}
    ya_trae |= {(prefijo,) for prefijo in re.findall(rb"xmlns(:\w+)?=", partes[LA_HOJA])}
    assert 10 < len(ya_trae) < 100
    relleno = "".join(de_mas(i) for i in range(cuantos - len(ya_trae)))
    partes[LA_HOJA] = _despues_de(partes[LA_HOJA], b"</sheetData>", relleno.encode())
    return _armado(partes)


@pytest.mark.parametrize(
    ("de_mas", "comparten"),
    # Las etiquetas que llevan los atributos o los prefijos comparten nombre: es uno más.
    [
        (lambda i: f"<a{i}/>", 0),
        (lambda i: f'<a b{i}=""/>', 1),
        (lambda i: f'<a xmlns:p{i}="u"/>', 1),
    ],
    ids=["etiquetas", "atributos", "prefijos"],
)
def test_una_parte_con_5000_nombres_distintos_se_lee_y_con_uno_mas_no_es_un_libro(
    de_mas, comparten
):
    justo = libro_de_previas.leer(_con_nombres_distintos(5000 - comparten, de_mas))

    assert _claves(justo) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible, match="no es un libro de Excel"):
        libro_de_previas.leer(_con_nombres_distintos(5001 - comparten, de_mas))


# El formato de número dice qué celdas son fechas: mide a lo más lo que admite Excel.


def _con_el_formato_de_fecha_de(largo: int) -> io.BytesIO:
    """El libro con el formato de la columna de la fecha alargado hasta `largo` caracteres."""
    partes = _partes(_libro(CEMENTO))
    de_fecha = b'formatCode="yyyy-mm-dd"'
    relleno = b'"' + b"-" * (largo - len("yyyy-mm-dd") - 2) + b'"'  # un texto fijo, entre comillas
    assert partes["xl/styles.xml"].count(de_fecha) == 1
    partes["xl/styles.xml"] = partes["xl/styles.xml"].replace(
        de_fecha, b'formatCode="yyyy-mm-dd%s"' % relleno.replace(b'"', b"&quot;")
    )
    return _armado(partes)


def test_un_formato_de_numero_de_255_caracteres_se_lee_y_con_uno_mas_no_es_un_libro():
    justo = libro_de_previas.leer(_con_el_formato_de_fecha_de(255))

    assert [fila["fecha"] for _, fila in justo] == [datetime.datetime(2026, 8, 14)]
    with pytest.raises(libro_de_previas.LibroIlegible, match="no es un libro de Excel"):
        libro_de_previas.leer(_con_el_formato_de_fecha_de(256))


def _con_formatos_propios(cuantos: int) -> io.BytesIO:
    """El libro con formatos de número propios hasta sumar `cuantos`; la plantilla trae 2."""
    de_mas = b"".join(
        b'<numFmt numFmtId="%d" formatCode="0.0"/>' % (200 + i) for i in range(cuantos - 2)
    )
    return _con_otra("xl/styles.xml", lambda estilos: _antes_de(estilos, b"</numFmts>", de_mas))


def test_un_libro_con_mil_formatos_de_numero_propios_se_lee_y_con_uno_mas_se_rechaza():
    justo = libro_de_previas.leer(_con_formatos_propios(1000))

    assert [fila["fecha"] for _, fila in justo] == [datetime.datetime(2026, 8, 14)]
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_con_formatos_propios(1001))
    assert str(rechazo.value) == _DEMASIADO_CONTENIDO


# Cada nombre de etiqueta lleva adelante la dirección de su espacio de nombres: mide a lo más 255
# letras.


def test_un_espacio_de_nombres_con_direccion_de_255_letras_se_lee_y_con_una_mas_no_es_un_libro():
    def con(largo: int) -> io.BytesIO:
        return _en_la_hoja(f'<p:a xmlns:p="{"u" * largo}"/>')

    assert _claves(libro_de_previas.leer(con(255))) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible, match="no es un libro de Excel"):
        libro_de_previas.leer(con(256))


# Una etiqueta, con sus atributos, pesa a lo más 1 MB. La de medio millón de bytes se lee siempre,
# venga lo que venga después, y la de 1.2 millones, nunca.


def test_una_etiqueta_de_medio_millon_de_bytes_se_lee_y_la_de_un_millon_200_mil_no_es_de_un_libro():
    def con(peso: int) -> io.BytesIO:
        relleno = "<a/>" * 300_000  # 1.2 MB antes y después: el lector no la intenta cada vez
        return _en_la_hoja(f'{relleno}<a b="{"u" * (peso - 9)}"/>{relleno}')

    assert _claves(libro_de_previas.leer(con(500_000))) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible, match="no es un libro de Excel"):
        libro_de_previas.leer(con(1_200_000))


# Una celda de texto trae a lo más lo que cabe en una de Excel.


def _con_texto_de(largo: int) -> io.BytesIO:
    texto = "x" * largo
    return _con_la_fila(3, f'{_clave(3)}<c r="B3" t="inlineStr"><is><t>{texto}</t></is></c>')


def test_una_celda_de_texto_de_32767_caracteres_se_lee_y_con_uno_mas_se_rechaza():
    justo = libro_de_previas.leer(_con_texto_de(32_767))

    assert [(numero, len(fila["descripcion"] or "")) for numero, fila in justo] == [
        (2, 0),
        (3, 32_767),
    ]
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_con_texto_de(32_768))
    assert str(rechazo.value) == (
        "La celda B3 de la hoja «Compras previas» trae un texto de más de 32,767 caracteres, lo "
        "más que cabe en una celda de Excel."
    )


def test_el_texto_largo_tambien_se_rechaza_en_una_columna_que_no_es_de_la_plantilla():
    celda = f'<c r="N3" t="inlineStr"><is><t>{"x" * 32_768}</t></is></c>'

    with pytest.raises(libro_de_previas.LibroIlegible, match="La celda N3 de la hoja"):
        libro_de_previas.leer(_con_la_fila(3, _clave(3) + celda))


def test_un_encabezado_tambien_trae_a_lo_mas_lo_que_cabe_en_una_celda():
    def con(largo: int) -> io.BytesIO:
        celda = f'<c r="N1" t="inlineStr"><is><t>{"x" * largo}</t></is></c>'
        return _con_otra(
            LA_HOJA, lambda hoja: _antes_de(hoja, b'</row><row r="2">', celda.encode())
        )

    assert _claves(libro_de_previas.leer(con(32_767))) == [(2, "MAT-CEM")]
    with pytest.raises(libro_de_previas.LibroIlegible, match="La celda N1 de la hoja"):
        libro_de_previas.leer(con(32_768))


_LOS_TEXTOS = "xl/sharedStrings.xml"


def _con_textos_compartidos(partes: dict[str, bytes], textos: str) -> None:
    """Le pone al libro esos textos compartidos (las etiquetas `<si>`): la plantilla no trae."""
    assert _LOS_TEXTOS not in partes
    partes[_LOS_TEXTOS] = (
        f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{textos}</sst>'
    ).encode()
    partes["[Content_Types].xml"] = _antes_de(
        partes["[Content_Types].xml"],
        b"</Types>",
        b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.'
        b'openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>',
    )


def _con_un_texto_enorme(compartido: bool) -> io.BytesIO:
    """El libro con el cemento y, en B3, un texto de 6 millones de letras: uno de 3 millones y
    cien corridas de 30 mil. Una de sus letras es de las que hacen que cada una ocupe 4 bytes en
    memoria."""
    corridas = f"<t>{chr(0x1F600)}{'x' * 2_999_999}</t>" + f"<r><t>{'y' * 30_000}</t></r>" * 100
    if not compartido:
        return _con_la_fila(3, f'{_clave(3)}<c r="B3" t="inlineStr"><is>{corridas}</is></c>')
    partes = _partes(_con_la_fila(3, f'{_clave(3)}<c r="B3" t="s"><v>0</v></c>').getvalue())
    _con_textos_compartidos(partes, f"<si>{corridas}</si>")
    return _armado(partes)


@pytest.mark.parametrize("compartido", [True, False], ids=["compartido", "en-linea"])
def test_del_texto_que_no_cabe_en_una_celda_no_se_guarda_mas_que_lo_que_cabe(compartido):
    libro = _con_un_texto_enorme(compartido)

    tracemalloc.start()
    try:
        with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
            libro_de_previas.leer(libro)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert str(rechazo.value).startswith("La celda B3 de la hoja «Compras previas» trae un texto")
    # Entero ocuparía 24 MB, y varias veces eso al juntar sus corridas.
    assert pico < 6 * 2**20, f"{pico / 2**20:.1f} MB"


# Entre todas las celdas de la hoja citan a lo más 30 millones de letras: un texto compartido
# puede estar en miles de celdas sin pesar más en el archivo.


def _que_cita(letras: int, letra: str, columna: str) -> io.BytesIO:
    """El libro con el cemento en la fila 2 y, desde la 3, una celda por fila en `columna` con un
    texto compartido de 32,767 veces `letra`, hasta que la hoja cita `letras` letras entre el
    encabezado y sus filas; la última fila trae en línea las que falten."""
    ya_cita = sum(len(c.encabezado) for c in libro_de_previas.COLUMNAS) + len("MAT-CEM" + "bulto")
    enteras, resto = divmod(letras - ya_cita, 32_767)
    ultima = 3 + enteras
    filas = "".join(
        f'<row r="{n}"><c r="{columna}{n}" t="s"><v>0</v></c></row>' for n in range(3, ultima)
    )
    filas += (
        f'<row r="{ultima}"><c r="{columna}{ultima}" t="inlineStr"><is><t>{letra * resto}</t></is>'
        "</c></row>"
    )
    partes = _partes(_libro(CEMENTO))
    partes[LA_HOJA] = _antes_de(partes[LA_HOJA], b"</sheetData>", filas.encode())
    _con_textos_compartidos(partes, f"<si><t>{letra * 32_767}</t></si>")
    return _armado(partes)


@pytest.mark.parametrize(
    ("letra", "columna", "se_leen"),
    # Cuentan también las filas que después se saltan: las que solo traen espacios y las que solo
    # traen algo en una columna que no es de la plantilla.
    [("x", "B", 917), (" ", "B", 1), ("\N{NO-BREAK SPACE}", "L", 1), ("x", "N", 1)],
    ids=["descripciones", "espacios", "espacios-duros", "otra-columna"],
)
def test_la_hoja_cita_30_millones_de_letras_y_con_una_mas_se_rechaza(letra, columna, se_leen):
    justo = libro_de_previas.leer(_que_cita(30_000_000, letra, columna))

    assert _claves(justo)[0] == (2, "MAT-CEM")
    assert len(justo) == se_leen
    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_que_cita(30_000_001, letra, columna))
    assert str(rechazo.value) == _DEMASIADO_CONTENIDO


# Los encabezados van en la fila 1: sin ella, el libro no es la plantilla.

_FALTA_LA_CLAVE = (
    "Falta la columna «Clave del insumo» en la hoja «Compras previas»: usa la plantilla."
)


def _con_los_encabezados_en_la_fila_3() -> io.BytesIO:
    libro = load_workbook(io.BytesIO(_libro(CEMENTO)))
    libro[libro_de_previas.HOJA].insert_rows(1, 2)
    recorrido = io.BytesIO()
    libro.save(recorrido)
    recorrido.seek(0)
    return recorrido


def _sin_filas() -> io.BytesIO:
    return _con_otra(
        LA_HOJA, lambda hoja: re.sub(rb"<sheetData>.*</sheetData>", b"<sheetData/>", hoja)
    )


@pytest.mark.parametrize(
    "sin_la_fila_1", [_con_los_encabezados_en_la_fila_3, _sin_filas], ids=["mas-abajo", "sin-filas"]
)
def test_sin_encabezados_en_la_fila_1_dice_que_columna_falta(sin_la_fila_1):
    de_la_plantilla = libro_de_previas.leer(io.BytesIO(_libro(CEMENTO)))
    assert _claves(de_la_plantilla) == [(2, "MAT-CEM")]  # control: con ellos en la fila 1

    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(sin_la_fila_1())
    assert str(rechazo.value) == _FALTA_LA_CLAVE


# El libro guardado como «Libro Open XML estricto» usa otros espacios de nombres: no se lee.

_ESPACIOS_ESTRICTOS = {
    b"http://schemas.openxmlformats.org/spreadsheetml/2006/main": (
        b"http://purl.oclc.org/ooxml/spreadsheetml/main"
    ),
    b"http://schemas.openxmlformats.org/officeDocument/2006/relationships": (
        b"http://purl.oclc.org/ooxml/officeDocument/relationships"
    ),
}


def _guardado_como_estricto() -> io.BytesIO:
    partes = _partes(_libro(CEMENTO))
    for nombre, contenido in partes.items():
        for de_siempre, estricto in _ESPACIOS_ESTRICTOS.items():
            contenido = contenido.replace(de_siempre, estricto)
        partes[nombre] = contenido.replace(b"<workbook ", b'<workbook conformance="strict" ')
    assert partes["xl/workbook.xml"].count(b'conformance="strict"') == 1
    return _armado(partes)


def test_el_libro_guardado_como_open_xml_estricto_lo_dice_y_como_guardarlo():
    de_siempre = libro_de_previas.leer(io.BytesIO(_libro(CEMENTO)))
    assert _claves(de_siempre) == [(2, "MAT-CEM")]  # control: el mismo, guardado como siempre

    with pytest.raises(libro_de_previas.LibroIlegible) as rechazo:
        libro_de_previas.leer(_guardado_como_estricto())
    assert str(rechazo.value) == (
        "El libro está guardado como «Libro Open XML estricto», que no se lee: guárdalo como "
        "«Libro de Excel (.xlsx)» y súbelo otra vez."
    )


# Un libro dañado da su mensaje, se dañe donde se dañe.


def _con_otra(parte: str, cambiar) -> io.BytesIO:
    partes = _partes(_libro(CEMENTO))
    cambiada = cambiar(partes[parte])
    assert cambiada != partes[parte]
    return _armado({**partes, parte: cambiada})


def _con_una_parte_de_mas_en(compresion: int) -> io.BytesIO:
    """El libro con el cemento, como lo guarda Excel, y al final una parte comprimida así."""
    libro = _armado(_partes(_libro(CEMENTO)))
    with zipfile.ZipFile(libro, "a") as zip_:
        zip_.writestr("xl/media/de-mas.bin", b"de mas" * 100, compress_type=compresion)
    libro.seek(0)
    return libro


@pytest.mark.parametrize("compresion", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA], ids=["bzip2", "lzma"])
def test_un_libro_con_una_parte_que_no_viene_sin_comprimir_ni_con_deflate_no_es_de_excel(
    compresion,
):
    for como_excel in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        de_excel = libro_de_previas.leer(_con_una_parte_de_mas_en(como_excel))
        assert _claves(de_excel) == [(2, "MAT-CEM")]

    with pytest.raises(libro_de_previas.LibroIlegible, match="no es un libro de Excel"):
        libro_de_previas.leer(_con_una_parte_de_mas_en(compresion))


def _con_la_codificacion(parte: str, codificacion: bytes) -> io.BytesIO:
    """El libro con esa parte declarando la codificación `codificacion`."""

    def declarada(contenido: bytes) -> bytes:
        if contenido.startswith(b"<?xml"):
            contenido = contenido[contenido.index(b"?>") + 2 :]
        return b'<?xml version="1.0" encoding="%s"?>%s' % (codificacion, contenido)

    return _con_otra(parte, declarada)


def _con_un_byte_cambiado_en_la_hoja() -> io.BytesIO:
    libro = _armado(_partes(_libro(CEMENTO))).getvalue()
    # Un byte de los datos comprimidos de la hoja: ya no cuadran.
    en_la_hoja = libro.index(LA_HOJA.encode()) + len(LA_HOJA) + 40
    return io.BytesIO(
        libro[:en_la_hoja] + bytes([libro[en_la_hoja] ^ 0xFF]) + libro[en_la_hoja + 1 :]
    )


@pytest.mark.parametrize(
    "danado",
    [
        _con_un_byte_cambiado_en_la_hoja,
        lambda: _con_otra(LA_HOJA, lambda hoja: hoja[:-30]),  # la hoja, cortada
        lambda: _con_otra("xl/workbook.xml", lambda libro: libro[:-30]),
        lambda: _con_la_fila(3, f'{_clave(3)}<c r="C3"><v>{"9" * 5000}</v></c>'),
        lambda: _con_la_fila(3, f'{_clave(3)}<c r="C3"><v>abc</v></c>'),
        lambda: _con_la_fila(3, f'{_clave(3)}<c r="G3" t="d"><v>xx</v></c>'),
        # Un texto compartido que el libro no trae.
        lambda: _con_la_fila(3, f'{_clave(3)}<c r="D3" t="s"><v>999999</v></c>'),
        # Una codificación que no existe, en la hoja y en lo que dice cómo leerla.
        lambda: _con_la_codificacion(LA_HOJA, b"no-existe"),
        lambda: _con_la_codificacion("xl/styles.xml", b"no-existe"),
        # Una duración que no cabe en una fecha.
        lambda: _con_la_fila(3, f'{_clave(3)}<c r="G3" t="d"><v>PT99999999999999H</v></c>'),
    ],
    ids=[
        "byte",
        "hoja",
        "libro",
        "cifras",
        "letras",
        "fecha",
        "texto",
        "codificacion-de-la-hoja",
        "codificacion-de-los-estilos",
        "duracion",
    ],
)
def test_un_libro_danado_no_es_un_libro_de_excel(danado):
    assert _claves(libro_de_previas.leer(_con_la_fila(3, _clave(3)))) == [
        (2, "MAT-CEM"),
        (3, "MAT-ARE"),
    ]  # control: sin el daño, la misma fila se lee

    with pytest.raises(libro_de_previas.LibroIlegible, match="no es un libro de Excel"):
        libro_de_previas.leer(danado())


# La carga: primero el archivo, después la obra.


@pytest.fixture
def g(db):
    return arboleda()


def _de_la_obra(g) -> io.BytesIO:
    return io.BytesIO(llenar(previas.plantilla(g.obra), CEMENTO))


def _candados_de_la_obra(consultas) -> int:
    return sum(
        "FOR UPDATE" in consulta["sql"] and "obras_obra" in consulta["sql"]
        for consulta in consultas
    )


def test_el_archivo_se_lee_antes_de_bloquear_la_obra(g, monkeypatch):
    al_leer = []
    leer = libro_de_previas.leer
    archivo = _de_la_obra(g)

    with CaptureQueriesContext(connection) as consultas:

        def anotar(libro):
            al_leer.append(_candados_de_la_obra(consultas.captured_queries))
            return leer(libro)

        monkeypatch.setattr(libro_de_previas, "leer", anotar)
        previas.cargar(g.compras, g.obra, archivo)

    assert al_leer == [0]
    assert _candados_de_la_obra(consultas.captured_queries) == 1


def test_la_carga_guarda_sus_compras_juntas_por_mas_filas_que_traiga(g):
    # 300 compras de dos insumos y tres proveedores. El cemento va en una unidad nueva y su
    # última fila en la de Opus; la arena, al revés.
    def fila(i: int) -> dict:
        ultimas = i >= 298
        if i % 2 == 0:
            unidad = {"clave": "MAT-CEM", "unidad": "bulto"} if ultimas else _EN_SACO
        else:
            unidad = _EN_CARRETILLA if ultimas else {"clave": "MAT-ARE", "unidad": "m3"}
        return {**CEMENTO, **unidad, "cantidad": i + 1, "proveedor": f"Proveedor {i % 3}"}

    archivo = io.BytesIO(llenar(previas.plantilla(g.obra), *[fila(i) for i in range(300)]))

    with CaptureQueriesContext(connection) as consultas:
        cargadas = previas.cargar(g.compras, g.obra, archivo)

    def cuantas(tabla: str) -> int:
        return sum(f'INSERT INTO "{tabla}"' in c["sql"] for c in consultas.captured_queries)

    # Lo que se le pide a la base con la obra tomada no crece con las filas.
    assert cuantas("compras_compraprevia") == 1
    assert cuantas("almacen_unidadporomision") == 1
    assert cuantas("compras_proveedor") == 1  # los tres, juntos
    assert len(consultas) < 120
    # Y queda lo mismo que al guardarlas una por una.
    guardadas = list(previas.de(g.obra).select_related("insumo", "proveedor").order_by("fila"))
    assert [c.pk for c in cargadas] == [c.pk for c in guardadas]
    assert [c.fila for c in guardadas] == list(range(2, 302))
    assert [(c.insumo.clave, c.unidad, c.cantidad, c.cantidad_en_opus) for c in guardadas] == [
        ("MAT-CEM", "saco", i + 1, 2 * (i + 1))
        if i % 2 == 0 and i < 298
        else ("MAT-CEM", "bulto", i + 1, i + 1)
        if i % 2 == 0
        else ("MAT-ARE", "m3", i + 1, i + 1)
        if i < 298
        else ("MAT-ARE", "carretilla", 300, 30)
        for i in range(300)
    ]
    assert [c.proveedor.nombre for c in guardadas] == [f"Proveedor {i % 3}" for i in range(300)]
    assert {(c.capturada_por, c.capturada_en is not None) for c in guardadas} == {(g.compras, True)}
    # La captura que sigue de cada insumo arranca en la unidad de su última fila.
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    por_omision = unidades.por_omision([cemento, arena], TipoDeDocumento.COMPRA_PREVIA)
    assert {pk: unidad.nombre for pk, unidad in por_omision.items()} == {arena.pk: "carretilla"}


_EN_SACO = {"clave": "MAT-CEM", "unidad": "saco", "factor": 2}
_EN_CARRETILLA = {"clave": "MAT-ARE", "unidad": "carretilla", "factor": 0.1}


def test_si_otra_carga_termina_mientras_se_lee_esta_no_carga_nada(g, monkeypatch):
    leer = libro_de_previas.leer
    primera, segunda = _de_la_obra(g), _de_la_obra(g)

    def mientras_otra_termina(libro):
        monkeypatch.setattr(libro_de_previas, "leer", leer)
        leido = leer(libro)
        previas.cargar(g.compras, g.obra, primera)
        return leido

    monkeypatch.setattr(libro_de_previas, "leer", mientras_otra_termina)
    monkeypatch.setattr(turno, "_turno", turno.threading.RLock())  # las dos van en este hilo

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, segunda)

    assert [str(e) for e in rechazo.value.errores] == [
        "Las compras previas de la obra ya se cargaron: corrígelas en pantalla."
    ]
    assert previas.de(g.obra).count() == 1


def test_con_las_compras_ya_cargadas_lo_dice_sin_leer_el_archivo(g):
    previas.cargar(g.compras, g.obra, _de_la_obra(g))

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, io.BytesIO(b"esto no es un libro"))

    assert [str(e) for e in rechazo.value.errores] == [
        "Las compras previas de la obra ya se cargaron: corrígelas en pantalla."
    ]


def test_cargar_las_compras_previas_va_de_uno_en_uno_con_lo_demas_pesado(client, g, monkeypatch):
    client.force_login(g.compras)
    url = reverse("compras:previas", args=[g.obra.pk])
    contenido = _de_la_obra(g).getvalue()
    monkeypatch.setattr(turno, "ESPERA", 0.05)

    def subir():
        return client.post(url, {"archivo": SimpleUploadedFile("previas.xlsx", contenido)})

    with turno.de_uno_en_uno():
        ocupado = subir()
        pantalla = client.get(url)

    assert ocupado.status_code == 503
    assert pantalla.status_code == 200  # sin archivo que leer no espera turno
    assert not previas.de(g.obra).exists()
    assert subir().status_code == 302
    assert previas.de(g.obra).count() == 1


def test_la_pantalla_dice_que_el_libro_trae_datos_de_mas(client, g):
    client.force_login(g.compras)
    libro = SimpleUploadedFile("previas.xlsx", _con_la_fila(5002, _clave(5002)).getvalue())

    respuesta = client.post(reverse("compras:previas", args=[g.obra.pk]), {"archivo": libro})

    (error,) = elementos(respuesta.text, "[data-error]")
    assert "trae datos después de la fila 5001" in error
    assert not previas.de(g.obra).exists()
