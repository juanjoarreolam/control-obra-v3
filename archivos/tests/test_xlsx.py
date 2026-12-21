"""Leer una hoja de un libro .xlsx sin armarlo (`archivos.xlsx.filas`): da los valores que da
openpyxl, cada fila con su número; halla las partes por lo que el libro declara; revisa cada
formato de número una vez y admite hasta mil propios; no lee lo que cae después de las columnas
pedidas; de cada texto guarda a lo más una letra más de las pedidas; rechaza el XML mal formado,
con DTD o con un espacio de nombres de dirección larga, y dice si el libro está guardado como
Open XML estricto."""

import datetime
import io
import warnings
import zipfile

import pytest
from openpyxl import load_workbook

from archivos import xlsx

_PRINCIPAL = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_DE_RELACIONES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_DEL_PAQUETE = "http://schemas.openxmlformats.org/package/2006"
_DE_LIBRO = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
_DE_TEXTOS = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
HOJA = "Datos"

# Los estilos de celda: 0 general, 1 fecha propia, 2 duración, 3 la fecha corta de Excel.
_ESTILOS = (
    f'<styleSheet xmlns="{_PRINCIPAL}"><numFmts count="2">'
    '<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>'
    '<numFmt numFmtId="165" formatCode="[h]:mm:ss"/></numFmts>'
    '<fonts count="1"><font/></fonts>'
    '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
    '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
    '<cellXfs count="4"><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/>'
    '<xf numFmtId="14"/></cellXfs></styleSheet>'
)


def _libro(
    filas: str,
    *,
    textos: str | None = None,
    estilos: str = _ESTILOS,
    del_libro: str = "",
    parte_del_libro: str = "xl/workbook.xml",
    destino: str = "worksheets/sheet1.xml",
    parte_de_la_hoja: str = "xl/worksheets/sheet1.xml",
    parte_de_los_textos: str = "xl/sharedStrings.xml",
    antes_de_la_hoja: str = "",
) -> bytes:
    """Un libro con la hoja «Datos», que trae `filas` (las etiquetas `<row>`), y `textos` (las
    etiquetas `<si>`) por textos compartidos."""
    carpeta, _, nombre = parte_del_libro.rpartition("/")
    partes = {
        "[Content_Types].xml": (
            f'<Types xmlns="{_DEL_PAQUETE}/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/{parte_del_libro}" ContentType="{_DE_LIBRO}"/>'
            + (
                f'<Override PartName="/{parte_de_los_textos}" ContentType="{_DE_TEXTOS}"/>'
                if textos is not None
                else ""
            )
            + "</Types>"
        ),
        parte_del_libro: (
            f'<workbook xmlns="{_PRINCIPAL}" xmlns:r="{_DE_RELACIONES}">{del_libro}<sheets>'
            '<sheet name="Otra" sheetId="1" r:id="rId7"/>'
            f'<sheet name="{HOJA}" sheetId="2" r:id="rId1"/></sheets></workbook>'
        ),
        f"{carpeta}/_rels/{nombre}.rels": (
            f'<Relationships xmlns="{_DEL_PAQUETE}/relationships">'
            f'<Relationship Id="rId1" Type="{_DE_RELACIONES}/worksheet" Target="{destino}"/>'
            f'<Relationship Id="rId7" Type="{_DE_RELACIONES}/worksheet" Target="otra.xml"/>'
            "</Relationships>"
        ),
        "xl/styles.xml": estilos,
        parte_de_la_hoja: (
            f'{antes_de_la_hoja}<worksheet xmlns="{_PRINCIPAL}"><sheetData>{filas}</sheetData>'
            "</worksheet>"
        ),
        f"{carpeta}/otra.xml": f'<worksheet xmlns="{_PRINCIPAL}"><sheetData/></worksheet>',
    }
    if textos is not None:
        partes[parte_de_los_textos] = f'<sst xmlns="{_PRINCIPAL}">{textos}</sst>'
    paquete = io.BytesIO()
    with zipfile.ZipFile(paquete, "w", zipfile.ZIP_DEFLATED) as zip_:
        for parte, contenido in partes.items():
            zip_.writestr(parte, contenido)
    return paquete.getvalue()


def _filas(
    libro: bytes, columnas: int = 20, hoja: str = HOJA, letras: int = 32_767
) -> list[tuple[int, tuple]]:
    with zipfile.ZipFile(io.BytesIO(libro)) as zip_:
        return list(xlsx.filas(zip_, hoja, columnas=columnas, letras=letras))


def _con_valores(libro: bytes, columnas: int = 20) -> dict[int, tuple]:
    """{número de fila: sus valores, sin los None del final} de las filas que traen alguno."""
    return {numero: _sin_cola(valores) for numero, valores in _filas(libro, columnas) if valores}


def _sin_cola(valores: tuple) -> tuple:
    ultimo = max(i for i, valor in enumerate(valores) if valor is not None)
    return valores[: ultimo + 1]


def _con_openpyxl(libro: bytes, columnas: int = 20) -> dict[int, tuple]:
    """Lo mismo que `_con_valores`, leído con openpyxl."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hoja = load_workbook(io.BytesIO(libro), read_only=True, data_only=True)[HOJA]
        hoja.reset_dimensions()
        filas = hoja.iter_rows(max_col=columnas, values_only=True)
        return {
            numero: _sin_cola(valores)
            for numero, valores in enumerate(filas, start=1)
            if valores.count(None) != len(valores)
        }


_TEXTOS = (
    "<si><t>Clave</t></si>"
    '<si><r><rPr><b/></rPr><t>MAT</t></r><r><t xml:space="preserve">-CEM </t></r></si>'
    "<si><t>a_x005F_x000D_b</t></si>"
    '<si><t>plano</t><r><t> y corrida</t></r><rPh sb="0" eb="2"><t>no cuenta</t></rPh></si>'
    "<si/>"
)

_DE_CADA_TIPO = (
    '<row r="1">'
    '<c r="A1" t="s"><v>0</v></c>'
    '<c r="B1" t="inlineStr"><is><t>Cantidad</t></is></c>'
    '<c r="C1" t="str"><f>A1&amp;"x"</f><v>Clavex</v></c>'
    "</row>"
    '<row r="2" spans="1:12" ht="15">'
    '<c r="A2" t="s"><v>1</v></c>'
    '<c r="B2"><v>10</v></c>'
    '<c r="C2" s="0"><v>210.5</v></c>'
    '<c r="D2"><v>1E3</v></c>'
    '<c r="E2" s="1"><v>46248</v></c>'
    '<c r="F2" s="3"><v>46248.75</v></c>'
    '<c r="G2" s="1"><v>0.25</v></c>'
    '<c r="H2" s="2"><v>1.5</v></c>'
    '<c r="I2" t="b"><v>1</v></c>'
    '<c r="J2" t="e"><v>#DIV/0!</v></c>'
    '<c r="K2" t="d"><v>2026-08-14T06:30:00Z</v></c>'
    '<c r="L2"><f>B2*2</f><v>20</v></c>'
    "</row>"
    '<row r="3">'
    '<c r="A3" t="s"><v>2</v></c>'
    '<c r="B3" t="s"><v>3</v></c>'
    '<c r="C3" t="s"><v>4</v></c>'
    '<c r="D3" t="inlineStr"><is><r><t>en </t></r><r><rPr><i/></rPr><t>línea</t></r></is></c>'
    '<c r="E3" s="1"><v>1e300</v></c>'
    '<c r="F3"><f>B3*2</f></c>'
    '<c r="G3" s="1"/>'
    '<c r="H3" t="b"><v>0</v></c>'
    '<c r="I3" t="inlineStr"/>'
    '<c r="J3" t="n" s="1"><v>-5</v></c>'
    '<c r="K3"><v></v></c>'
    '<c r="L3"><v>7</v></c>'
    "</row>"
)


def test_cada_tipo_de_celda_da_el_valor_que_da_openpyxl():
    libro = _libro(_DE_CADA_TIPO, textos=_TEXTOS)

    leidas = _con_valores(libro)

    assert leidas == {
        1: ("Clave", "Cantidad", "Clavex"),
        2: (
            "MAT-CEM ",
            10,
            210.5,
            1000.0,
            datetime.datetime(2026, 8, 14),
            datetime.datetime(2026, 8, 14, 18, 0),
            datetime.time(6, 0),
            datetime.timedelta(days=1, hours=12),
            True,
            "#DIV/0!",
            datetime.datetime(2026, 8, 14, 6, 30),
            20,
        ),
        3: (
            "a_x000D_b",
            "plano y corrida",
            "",
            "en línea",
            "#VALUE!",
            None,
            None,
            False,
            None,
            datetime.datetime(1899, 12, 25),
            None,
            7,
        ),
    }
    assert leidas == _con_openpyxl(libro)
    assert [type(valor) for valor in leidas[2][1:4]] == [int, float, float]


def test_las_fechas_de_un_libro_que_cuenta_desde_1904_salen_con_esa_cuenta():
    fila = '<row r="1"><c r="A1" s="1"><v>44786</v></c><c r="B1"><v>44786</v></c></row>'
    de_1900 = _libro(fila)
    de_1904 = _libro(fila, del_libro='<workbookPr date1904="1"/>')
    dice_que_no = _libro(fila, del_libro='<workbookPr date1904="false"/>')

    assert _con_valores(de_1900) == {1: (datetime.datetime(2022, 8, 13), 44786)}
    assert _con_valores(de_1904) == {1: (datetime.datetime(2026, 8, 14), 44786)}
    assert _con_valores(dice_que_no) == _con_valores(de_1900)
    for libro in (de_1900, de_1904, dice_que_no):
        assert _con_valores(libro) == _con_openpyxl(libro)


def _celda(valor: int, en: str = "") -> str:
    return f'<c r="{en}"><v>{valor}</v></c>' if en else f"<c><v>{valor}</v></c>"


def test_cada_fila_sale_con_su_numero_y_cada_celda_en_su_columna():
    filas = (
        f"<row>{_celda(1)}{_celda(2)}</row>"  # sin número: la 1; sin columna: A y B
        f'<row r="4">{_celda(3, "B4")}{_celda(4)}{_celda(5, "A4")}{_celda(6)}</row>'
        '<row r="5"/>'  # sin celdas
        f'<row r="5">{_celda(7, "A5")}</row>'  # repite número: no sale
        f'<row r="2">{_celda(8, "A2")}</row>'  # va hacia atrás: no sale
        f"<row>{_celda(9)}</row>"  # sin número: la que sigue a la última vista, la 3; tampoco
        f'<row r="7.0">{_celda(10, "C7")}{_celda(11, "c7")}<c r="C7"/></row>'
        f'<row r="9"><c r="A9"/>{_celda(12, "T9")}{_celda(13, "U9")}</row>'
        f'<row r="10">{_celda(14, "U10")}{_celda(15)}</row>'
    )
    libro = _libro(filas)

    leidas = _filas(libro)

    assert [numero for numero, _ in leidas] == [1, 4, 5, 7, 9, 10]
    assert {numero: len(valores) for numero, valores in leidas} == {
        1: 20,
        4: 20,
        5: 0,
        7: 0,  # la última celda de la columna C no trae valor: es la que queda
        9: 20,
        10: 0,  # sus celdas caen después de las 20 columnas que se piden
    }
    assert _con_valores(libro) == {1: (1, 2), 4: (5, 6, 4), 9: (*[None] * 19, 12)}
    assert _con_valores(libro) == _con_openpyxl(libro)


def test_lo_que_cae_despues_de_las_columnas_pedidas_no_se_lee():
    # Un valor que no se entiende: en una columna que se pide es un error.
    fila = f'<row r="1">{_celda(1, "A1")}<c r="C1"><v>abc</v></c></row>'

    assert _con_valores(_libro(fila), columnas=2) == {1: (1,)}
    with pytest.raises(ValueError, match="invalid literal"):
        _filas(_libro(fila), columnas=3)


@pytest.mark.parametrize(
    "donde",
    [
        {},
        {"parte_del_libro": "libro/el.xml", "parte_de_la_hoja": "libro/worksheets/sheet1.xml"},
        {"destino": "/hojas/datos.xml", "parte_de_la_hoja": "hojas/datos.xml"},
        {"destino": "../hojas/datos.xml", "parte_de_la_hoja": "hojas/datos.xml"},
        {"parte_de_los_textos": "xl/otros/textos.xml"},
    ],
    ids=["de-siempre", "libro", "absoluto", "relativo", "textos"],
)
def test_las_partes_se_hallan_por_lo_que_el_libro_declara(donde):
    libro = _libro(_DE_CADA_TIPO, textos=_TEXTOS, **donde)

    assert _con_valores(libro)[2][:2] == ("MAT-CEM ", 10)
    assert _con_valores(libro) == _con_openpyxl(libro)


def test_la_hoja_que_el_libro_dice_que_esta_fuera_de_el_no_se_busca_dentro():
    fila = f'<row r="1">{_celda(1, "A1")}</row>'
    adentro = "worksheets/sheet1.xml"

    assert _con_valores(_libro(fila, destino=adentro)) == {1: (1,)}
    with pytest.raises(KeyError):
        _filas(_libro(fila, destino=f'{adentro}" TargetMode="External'))


def _guardado_como_estricto(libro: bytes) -> bytes:
    """El mismo libro con los espacios de nombres con que Excel guarda un «Libro Open XML
    estricto»."""
    estricto = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(libro)) as de, zipfile.ZipFile(estricto, "w") as a:
        for parte in de.namelist():
            contenido = de.read(parte).decode()
            contenido = contenido.replace(
                _PRINCIPAL, "http://purl.oclc.org/ooxml/spreadsheetml/main"
            )
            contenido = contenido.replace(
                _DE_RELACIONES, "http://purl.oclc.org/ooxml/officeDocument/relationships"
            )
            a.writestr(parte, contenido.replace("<workbook ", '<workbook conformance="strict" '))
    return estricto.getvalue()


def test_el_libro_guardado_como_open_xml_estricto_lo_dice_y_no_que_le_falta_la_hoja():
    libro = _libro(f'<row r="1">{_celda(1, "A1")}</row>')

    assert _con_valores(libro) == {1: (1,)}  # control: el mismo, guardado como siempre
    with pytest.raises(xlsx.LibroEstricto):
        _filas(_guardado_como_estricto(libro))


def test_sin_la_hoja_pedida_lo_dice():
    libro = _libro(f'<row r="1">{_celda(1, "A1")}</row>')

    assert _con_valores(libro) == {1: (1,)}
    assert _filas(libro, hoja="Otra") == []  # control: otra que sí trae, sin filas
    with pytest.raises(xlsx.FaltaLaHoja):
        _filas(libro, hoja="datos")


def test_sin_estilos_ninguna_celda_es_fecha():
    fila = '<row r="1"><c r="A1" s="1"><v>46248</v></c></row>'

    assert _con_valores(_libro(fila)) == {1: (datetime.datetime(2026, 8, 14),)}
    assert _con_valores(_libro(fila, estilos=f'<styleSheet xmlns="{_PRINCIPAL}"/>')) == {
        1: (46248,)
    }


def test_cada_formato_de_numero_se_revisa_una_vez_lo_usen_los_estilos_que_lo_usen(monkeypatch):
    revisados = []
    es_de_fecha = xlsx.is_date_format

    def anotar(codigo):
        revisados.append(codigo)
        return es_de_fecha(codigo)

    monkeypatch.setattr(xlsx, "is_date_format", anotar)
    estilos = (
        f'<styleSheet xmlns="{_PRINCIPAL}"><numFmts>'
        '<numFmt numFmtId="164" formatCode="dd/mm/yyyy"/>'
        '<numFmt numFmtId="165" formatCode="0.000"/></numFmts>'
        f"<cellXfs>{'<xf numFmtId="165"/><xf numFmtId="164"/><xf/>' * 100}</cellXfs></styleSheet>"
    )
    fila = (
        '<row r="1"><c r="A1" s="298"><v>46248</v></c><c r="B1" s="297"><v>46248</v></c>'
        '<c r="C1" s="299"><v>46248</v></c></row>'
    )

    leidas = _con_valores(_libro(fila, estilos=estilos))

    assert leidas == {1: (datetime.datetime(2026, 8, 14), 46248, 46248)}
    assert revisados == ["0.000", "dd/mm/yyyy", "General"]


def _estilos_con_formato_de(largo: int) -> str:
    codigo = "yyyy-mm-dd" + "0" * (largo - len("yyyy-mm-dd"))
    return (
        f'<styleSheet xmlns="{_PRINCIPAL}"><numFmts>'
        f'<numFmt numFmtId="164" formatCode="{codigo}"/></numFmts>'
        '<cellXfs><xf/><xf numFmtId="164"/></cellXfs></styleSheet>'
    )


def test_un_formato_de_numero_mide_a_lo_mas_255_caracteres():
    fila = '<row r="1"><c r="A1" s="1"><v>46248</v></c></row>'

    justo = _con_valores(_libro(fila, estilos=_estilos_con_formato_de(255)))

    assert justo == {1: (datetime.datetime(2026, 8, 14),)}
    with pytest.raises(ValueError, match="formato de número"):
        _filas(_libro(fila, estilos=_estilos_con_formato_de(256)))


def _estilos_con_formatos_propios(cuantos: int) -> str:
    """Tantos formatos de número propios; el último es de fecha y lo usa el estilo 1."""
    formatos = "".join(
        f'<numFmt numFmtId="{164 + i}" formatCode="0.0{"0" * (i % 5)}"/>'
        for i in range(cuantos - 1)
    )
    return (
        f'<styleSheet xmlns="{_PRINCIPAL}"><numFmts>{formatos}'
        f'<numFmt numFmtId="{163 + cuantos}" formatCode="yyyy-mm-dd"/></numFmts>'
        f'<cellXfs><xf/><xf numFmtId="{163 + cuantos}"/></cellXfs></styleSheet>'
    )


def test_un_libro_trae_a_lo_mas_mil_formatos_de_numero_propios():
    fila = '<row r="1"><c r="A1" s="1"><v>46248</v></c></row>'

    justo = _con_valores(_libro(fila, estilos=_estilos_con_formatos_propios(1000)))

    assert justo == {1: (datetime.datetime(2026, 8, 14),)}
    with pytest.raises(xlsx.DemasiadoContenido):
        _filas(_libro(fila, estilos=_estilos_con_formatos_propios(1001)))


def test_lo_que_no_es_la_hoja_ni_los_textos_trae_hasta_su_tope_de_etiquetas(monkeypatch):
    # Tipos de contenido 4, libro 4, relaciones 3 y estilos 18: 29 etiquetas.
    libro = _libro(f'<row r="1">{_celda(1, "A1")}</row>', textos=_TEXTOS)

    monkeypatch.setattr(xlsx, "ETIQUETAS_DE_LO_DEMAS", 29)
    assert _con_valores(libro) == {1: (1,)}
    monkeypatch.setattr(xlsx, "ETIQUETAS_DE_LO_DEMAS", 28)
    with pytest.raises(xlsx.DemasiadoContenido):
        _filas(libro)


@pytest.mark.parametrize(
    "mal",
    [
        {"antes_de_la_hoja": "<!DOCTYPE worksheet>"},
        {"antes_de_la_hoja": '<!DOCTYPE worksheet [<!ENTITY a "aaaa">]>'},
        {"textos": "<si><t>sin cerrar</si>"},
        {"del_libro": "<sin-cerrar>"},
        {"estilos": "esto no es XML"},
    ],
    ids=["dtd", "entidad", "textos", "libro", "estilos"],
)
def test_el_xml_mal_formado_o_con_dtd_no_se_lee(mal):
    fila = f'<row r="1">{_celda(1, "A1")}</row>'

    assert _con_valores(_libro(fila, textos=_TEXTOS)) == {1: (1,)}  # control: sin el daño
    with pytest.raises(xlsx.XmlIlegible):
        _filas(_libro(fila, **{"textos": _TEXTOS, **mal}))


@pytest.mark.parametrize("donde", ["filas", "textos", "del_libro", "estilos"])
def test_la_direccion_de_un_espacio_de_nombres_mide_a_lo_mas_255_letras(donde):
    def con(largo: int) -> bytes:
        partes = {
            "filas": f'<row r="1">{_celda(1, "A1")}</row>',
            "textos": _TEXTOS,
            "del_libro": "",
            "estilos": _ESTILOS.replace("</styleSheet>", ""),
        }
        partes[donde] += f'<p:a xmlns:p="{"u" * largo}"/>'
        partes["estilos"] += "</styleSheet>"
        return _libro(**partes)

    assert _con_valores(con(255)) == {1: (1,)}
    with pytest.raises(xlsx.XmlIlegible, match="espacio de nombres"):
        _filas(con(256))


# Leer y poner los atributos de quien recorre la hoja se hace en cada etiqueta: van en casillas
# fijas, porque en diccionario CPython tarda un 10% más en leer el libro cuando pasan de 29.


def test_quien_recorre_la_hoja_o_los_textos_guarda_sus_atributos_en_casillas_fijas():
    hoja = xlsx._Hoja([], set(), set(), None, columnas=20, letras=32_767)
    textos = xlsx._Textos(32_767)

    assert not hasattr(hoja, "__dict__")
    assert not hasattr(textos, "__dict__")
    assert hoja.terminadas == [] and textos.textos == []  # control: sí guardan los suyos


# Una etiqueta se guarda entera, con sus atributos, mientras se lee: pesa a lo más 1 MB. Se mide al
# terminar cada trozo de 64 KB de la parte: la de un millón de bytes con la que termina la parte
# se lee, y la de 1.2 millones, nunca.


@pytest.mark.parametrize("donde", ["filas", "textos", "del_libro", "estilos"])
def test_una_etiqueta_pesa_a_lo_mas_1_mb(donde):
    def con(peso: int) -> bytes:
        partes = {
            "filas": f'<row r="1">{_celda(1, "A1")}</row>',
            "textos": _TEXTOS,
            "del_libro": "",
            "estilos": _ESTILOS.replace("</styleSheet>", ""),
        }
        etiqueta = f'<a b="{"u" * (peso - 9)}"/>'
        assert len(etiqueta) == peso
        partes[donde] += etiqueta
        partes["estilos"] += "</styleSheet>"
        return _libro(**partes)

    assert _con_valores(con(1_000_000)) == {1: (1,)}
    with pytest.raises(xlsx.XmlIlegible, match="una etiqueta de más de 1 MB"):
        _filas(con(1_200_000))


# De cada texto se guarda a lo más una letra más de las pedidas: así quien lo recibe sabe que se
# pasa sin que el texto entero llegue a la memoria.

_CINCO = "abcde"


def _en_cada_lugar(texto: str) -> bytes:
    """Un libro con `texto` en cada lugar donde una celda trae uno: compartido, compartido en dos
    corridas, en línea, en línea en dos corridas y como resultado de una fórmula."""
    mitad = len(texto) // 2
    corridas = f"<r><t>{texto[:mitad]}</t></r><r><t>{texto[mitad:]}</t></r>"
    return _libro(
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
        f'<c r="C1" t="inlineStr"><is><t>{texto}</t></is></c>'
        f'<c r="D1" t="inlineStr"><is>{corridas}</is></c>'
        f'<c r="E1" t="str"><v>{texto}</v></c></row>',
        textos=f"<si><t>{texto}</t></si><si>{corridas}</si>",
    )


def test_un_texto_con_las_letras_pedidas_sale_entero_y_el_que_trae_mas_cortado_a_una_mas():
    justo, uno_mas = _CINCO * 2, _CINCO * 2 + "f"
    muchas_mas = uno_mas + "g" * 989

    assert _con_valores(_en_cada_lugar(justo), 5)[1] == (justo,) * 5
    assert [
        _filas(_en_cada_lugar(texto), 5, letras=10)[0][1] for texto in (justo, uno_mas, muchas_mas)
    ] == [(justo,) * 5, (uno_mas,) * 5, (uno_mas,) * 5]
    # El texto y su corrida pasan juntos de las pedidas, aunque ninguno pase solo.
    en_dos = _libro(
        '<row r="1"><c r="A1" t="inlineStr"><is><t>abcdef</t><r><t>ghijkl</t></r></is></c></row>'
    )
    assert _filas(en_dos, letras=10)[0][1][0] == "abcdefghijk"


def test_un_texto_compartido_se_mide_sin_los_escapes_de_guion_si_no_pasa_del_doble():
    # Excel escribe `_x005F_` por el guion que va antes de algo como `x000D_`: con sus escapes
    # un texto mide menos del doble de lo que mide sin ellos.
    def leido(texto: str) -> str:
        libro = _libro('<row r="1"><c r="A1" t="s"><v>0</v></c></row>', textos=f"<si>{texto}</si>")
        return _filas(libro, letras=10)[0][1][0]

    assert leido("<t>abc_x005F_x000D_</t>") == "abc_x000D_"  # 16 escritas y 10 sin el escape
    assert leido("<t>abcd_x005F_x000D_</t>") == "abcd_x000D_"  # 11 sin él: una más de las pedidas
    assert leido("<r><t>abc_x005</t></r><r><t>F_x000D_</t></r>") == "abc_x000D_"
    assert leido(f"<t>{'x005F_' * 2}abcdefgh</t>") == "abcdefgh"  # 20 escritas: el doble justo
    # Con una más que el doble ya no se le quitan: sale con una letra más de las pedidas.
    assert len(leido(f"<t>{'x005F_' * 2}abcdefghi</t>")) == 11


def test_un_valor_que_no_es_texto_y_mide_mas_que_las_letras_pedidas_no_se_lee_a_medias():
    def con(valor: str, tipo: str = "n") -> bytes:
        return _libro(f'<row r="1"><c r="A1" t="{tipo}"><v>{valor}</v></c></row>', textos=_TEXTOS)

    assert _filas(con("1.50000E+5"), letras=10)[0][1][0] == 150000.0
    assert _filas(con("0000000000", "s"), letras=10)[0][1][0] == "Clave"
    for valor, tipo in [("1.500000E+5", "n"), ("00000000000", "s"), ("00000000001", "b")]:
        with pytest.raises(ValueError, match="mide más"):
            _filas(con(valor, tipo), letras=10)
