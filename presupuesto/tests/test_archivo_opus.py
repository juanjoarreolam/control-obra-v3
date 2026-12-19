"""El archivo que genera el importador y que la app lee al publicar una versión."""

import gzip
import json
import tracemalloc
import zlib
from decimal import Decimal as D

import pytest

from presupuesto.models import Insumo, Presupuesto, Renglon, RenglonDeVersion
from presupuesto.opus import archivo
from presupuesto.opus.archivo import ArchivoInvalido, escribir, leer
from presupuesto.opus.armado import armar
from presupuesto.tests import opus_sintetico


def _contenido():
    return json.loads(gzip.decompress(escribir(armar(opus_sintetico.tablas()))))


def _archivo(contenido):
    return gzip.compress(json.dumps(contenido).encode())


def test_leer_lo_escrito_da_el_mismo_presupuesto():
    presupuesto = armar(opus_sintetico.tablas())

    leido = leer(escribir(presupuesto))

    assert leido == presupuesto
    assert leido.explosion(20) == presupuesto.explosion(20)
    assert sum(i.importe for i in leido.explosion(1)) == D("53691.73608")


def test_leer_lo_escrito_trae_los_salarios_de_la_mano_de_obra():
    leido = leer(escribir(armar(opus_sintetico.tablas())))

    salarios = {r.clave: (r.salario_base, r.fsr) for r in leido.recursos.values()}

    assert salarios["MO-ALB"] == (D("369.14"), D("1.3545"))
    assert salarios["MO-PEON"] == (D("218.45"), D("1.37332"))
    assert salarios["CU-ALB"] == (D("800"), D("1"))
    assert salarios["MAT-CEM"] == (None, None)


def test_el_archivo_dice_su_formato_y_version():
    contenido = _contenido()

    assert (contenido["formato"], contenido["version"]) == ("control-obra/presupuesto-opus", 2)


def test_el_archivo_lleva_salario_base_y_fsr_de_la_mano_de_obra_y_vacios_los_demas():
    recursos = {r["clave"]: r for r in _contenido()["recursos"]}

    assert (recursos["MO-PEON"]["salario_base"], recursos["MO-PEON"]["fsr"]) == (
        "218.45",
        "1.37332",
    )
    assert (recursos["CU-ALB"]["salario_base"], recursos["CU-ALB"]["fsr"]) == ("800", "1")
    for clave in ("MAT-CEM", "HE-MEN", "EQ-REV", "C-MURO"):
        assert (recursos[clave]["salario_base"], recursos[clave]["fsr"]) == (None, None), clave


def _de_la_version_1(contenido):
    """El archivo como lo escribía el importador antes: sin salarios en los recursos."""
    contenido["version"] = 1
    for recurso in contenido["recursos"]:
        del recurso["salario_base"], recurso["fsr"]


@pytest.mark.parametrize(
    ("cambio", "mensaje"),
    [
        (lambda c: c.update(formato="otra-cosa"), "no es un archivo del importador de Opus"),
        (_de_la_version_1, "versión 1 del archivo; esta app lee la 2. Genera el archivo"),
        (lambda c: c.update(version=3), "versión 3 del archivo; esta app lee la 2"),
        (lambda c: c["renglones"][5].update(padre_id=777), "su padre 777 no existe"),
        (lambda c: c["renglones"][5].update(nivel=9), "nivel 9"),
        (lambda c: c["renglones"][1].update(padre_id=None), "más de una raíz"),
        (lambda c: c["renglones"][5].update(recurso_id=999), "recurso 999 que no viene"),
        (lambda c: c["explosion_por_unidad"][0]["insumos"].append([998, "1", "1"]), "998"),
        (lambda c: c["renglones"][7].update(total="no-es-número"), "renglones"),
        (lambda c: c.pop("recursos"), "recursos"),
    ],
    ids=[
        "formato",
        "version-1",
        "version-3",
        "padre",
        "nivel",
        "dos-raices",
        "recurso-del-concepto",
        "insumo",
        "numero",
        "falta-seccion",
    ],
)
def test_rechaza_un_archivo_que_no_cumple_el_formato(cambio, mensaje):
    contenido = _contenido()
    cambio(contenido)

    with pytest.raises(ArchivoInvalido, match=mensaje):
        leer(_archivo(contenido))


def test_rechaza_lo_que_no_es_gzip_ni_json():
    with pytest.raises(ArchivoInvalido, match="no es un archivo del importador de Opus"):
        leer(b"PK\x03\x04 un zip cualquiera")


def _danado(como: str) -> bytes:
    """El archivo sintético con el gzip dañado de distintas formas."""
    datos = escribir(armar(opus_sintetico.tablas()))
    if como == "bloque":
        return datos[:10] + b"\xff" * 30 + datos[40:]
    if como == "cortado":
        return datos[: len(datos) // 2]
    return datos[:-8] + b"\0" * 8  # «crc»


@pytest.mark.parametrize("como", ["bloque", "cortado", "crc"])
def test_un_gzip_danado_no_es_un_archivo_valido(como):
    with pytest.raises(ArchivoInvalido, match="El archivo no es válido"):
        leer(_danado(como))


def _con_relleno(megas: int = 0, *, hasta: int | None = None) -> bytes:
    """El archivo sintético con espacios después del JSON, que lo dejan válido: `megas` MB de
    ellos o, con `hasta`, los que hagan falta para que descomprimido pese eso mismo."""
    texto = json.dumps(_contenido()).encode()
    compresor = zlib.compressobj(9, zlib.DEFLATED, 31)  # 31: con cabecera y cola de gzip
    partes = [compresor.compress(texto)]
    mega = b" " * 2**20
    partes += [compresor.compress(mega) for _ in range(megas)]
    if hasta is not None:
        partes.append(compresor.compress(b" " * (hasta - len(texto))))
    partes.append(compresor.flush())
    return b"".join(partes)


def test_un_archivo_desproporcionado_al_descomprimirse_se_rechaza_sin_descomprimirlo_todo():
    desproporcionado = _con_relleno(megas=300)

    tracemalloc.start()
    try:
        with pytest.raises(ArchivoInvalido, match=r"El archivo no es válido.*demasiado grande"):
            leer(desproporcionado)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(desproporcionado) < 2 * 2**20
    assert pico < 30 * 2**20  # La décima parte de lo que pesaría descomprimido.


def test_un_archivo_de_10_mb_descomprimido_se_lee_y_con_un_byte_mas_se_rechaza():
    tope = 10 * 2**20
    assert tope == archivo.TAMANO_DESCOMPRIMIDO_MAXIMO
    assert len(gzip.decompress(_con_relleno(hasta=tope))) == tope

    assert leer(_con_relleno(hasta=tope)) == armar(opus_sintetico.tablas())

    with pytest.raises(ArchivoInvalido) as rechazo:
        leer(_con_relleno(hasta=tope + 1))
    assert str(rechazo.value) == (
        "El archivo no es válido: descomprimido es demasiado grande para ser del importador "
        "(más de 10 MB)."
    )


def test_un_archivo_con_listas_dentro_de_listas_sin_fin_no_es_del_importador():
    hondo = b'{"formato":' + b"[" * 200_000 + b"]" * 200_000 + b"}"

    with pytest.raises(ArchivoInvalido, match="no es un archivo del importador de Opus"):
        leer(gzip.compress(hondo))
    # Control: el mismo archivo, sin lo hondo, llega a que no dice su formato.
    with pytest.raises(ArchivoInvalido, match="no es un archivo del importador de Opus"):
        leer(gzip.compress(b'{"formato":[[]]}'))
    assert leer(_archivo(_contenido())) == armar(opus_sintetico.tablas())


def _renglon(contenido):
    return contenido["renglones"][7]


def test_la_version_que_cita_un_rechazo_se_recorta_a_100_caracteres():
    # El archivo puede traer ahí cualquier cosa, del largo que sea: se cita solo su principio.
    cien = "9" * 100
    contenido = _contenido()
    resto = "del archivo; esta app lee la 2. Genera el archivo con el importador de esta versión"

    contenido["version"] = cien
    with pytest.raises(ArchivoInvalido) as justo:
        leer(_archivo(contenido))
    contenido["version"] = cien + "8" * 50
    with pytest.raises(ArchivoInvalido) as de_mas:
        leer(_archivo(contenido))

    assert str(justo.value) == f"El archivo es la versión {cien} {resto} de la app."
    assert str(de_mas.value) == f"El archivo es la versión {cien}… {resto} de la app."


def test_la_version_que_cita_un_rechazo_se_puede_escribir_traiga_lo_que_traiga():
    # Medio par suelto no se puede escribir en UTF-8: se cita con «?» en su lugar.
    contenido = _contenido()
    contenido["version"] = "7" + chr(0xD800) + "7"

    with pytest.raises(ArchivoInvalido) as rechazo:
        leer(_archivo(contenido))

    assert (
        str(rechazo.value).encode()
        == (
            "El archivo es la versión 7?7 del archivo; esta app lee la 2. Genera el archivo con el "
            "importador de esta versión de la app."
        ).encode()
    )


def _con_otro_tipo(contenido, valor):
    _renglon(contenido)["tipo"] = valor


def _con_otro_id(contenido, valor):
    _renglon(contenido)["id"] = valor


def _con_un_dato_de_mas(contenido, valor):
    contenido["origen"][valor] = "x"


@pytest.mark.parametrize(
    ("seccion", "cambiar", "principio"),
    [
        ("renglones", _con_otro_tipo, "ValueError(\"tipo de renglón '"),
        ("renglones", _con_otro_id, "ValueError(\"invalid literal for int() with base 10: '"),
        ("origen", _con_un_dato_de_mas, 'TypeError("Origen.__init__() got an unexpected keyword'),
    ],
    ids=["tipo", "id", "dato-de-mas"],
)
def test_lo_que_el_rechazo_de_una_seccion_cita_del_archivo_se_recorta_a_100_caracteres(
    seccion, cambiar, principio
):
    contenido = _contenido()
    cambiar(contenido, "ñ" * 5000)

    with pytest.raises(ArchivoInvalido) as rechazo:
        leer(_archivo(contenido))

    antes, citado = str(rechazo.value).split(" (", 1)
    assert antes == f"La sección «{seccion}» no tiene el formato esperado"
    assert citado.startswith(principio)
    assert citado.endswith("ñ…).")
    assert len(citado) == 100 + len("…).")


def test_el_rechazo_de_una_seccion_que_cabe_en_100_caracteres_se_dice_completo():
    contenido = _contenido()
    _renglon(contenido)["tipo"] = "partida"

    with pytest.raises(ArchivoInvalido) as rechazo:
        leer(_archivo(contenido))

    assert str(rechazo.value) == (
        "La sección «renglones» no tiene el formato esperado "
        "(ValueError(\"tipo de renglón 'partida'\"))."
    )


def _recurso(contenido):
    return contenido["recursos"][0]


def _origen(contenido):
    return contenido["origen"]


# Cada texto con tope: dónde va en el archivo, cómo se lee de lo leído y los caracteres que caben
# en su columna.
CON_TOPE = {
    "clave-del-renglon": ("renglones", _renglon, lambda p: p.renglones[7], "clave", 100),
    "unidad-del-renglon": ("renglones", _renglon, lambda p: p.renglones[7], "unidad", 40),
    "clave-del-recurso": ("recursos", _recurso, lambda p: p.recursos[101], "clave", 100),
    "unidad-del-recurso": ("recursos", _recurso, lambda p: p.recursos[101], "unidad", 40),
    "naturaleza": ("recursos", _recurso, lambda p: p.recursos[101], "naturaleza", 100),
    "archivo-de-opus": ("origen", _origen, lambda p: p.origen, "recovery_fork_id", 36),
    "familia-de-opus": ("origen", _origen, lambda p: p.origen, "family_guid", 36),
}


@pytest.mark.parametrize(
    ("seccion", "fila", "leida", "campo", "largo"), CON_TOPE.values(), ids=CON_TOPE
)
def test_un_texto_lleva_hasta_los_caracteres_de_su_columna(seccion, fila, leida, campo, largo):
    contenido = _contenido()
    assert _recurso(contenido)["id"] == 101
    fila(contenido)[campo] = "ñ" * largo

    assert getattr(leida(leer(_archivo(contenido))), campo) == "ñ" * largo

    fila(contenido)[campo] = "ñ" * (largo + 1)
    with pytest.raises(ArchivoInvalido) as rechazo:
        leer(_archivo(contenido))
    assert f"La sección «{seccion}» no tiene el formato esperado" in str(rechazo.value)
    assert f"«{campo}» lleva más de {largo} caracteres" in str(rechazo.value)


def test_los_topes_de_los_textos_son_los_de_las_columnas_donde_se_guardan():
    def largo(modelo, campo):
        return modelo._meta.get_field(campo).max_length

    claves = {largo(modelo, "clave") for modelo in (Insumo, Renglon, RenglonDeVersion)}
    unidades = {largo(modelo, "unidad") for modelo in (Insumo, RenglonDeVersion)}
    identificadores = {largo(Presupuesto, c) for c in ("archivo_de_opus", "familia_de_opus")}

    assert claves == {archivo.LARGO_DE_LA_CLAVE}
    assert unidades == {archivo.LARGO_DE_LA_UNIDAD}
    assert largo(Insumo, "naturaleza") == archivo.LARGO_DE_LA_NATURALEZA
    assert identificadores == {archivo.LARGO_DEL_IDENTIFICADOR}


# Cada texto del archivo: su sección y la fila donde va.
TEXTOS = {
    "clave-del-renglon": ("renglones", _renglon, "clave"),
    "descripcion-del-renglon": ("renglones", _renglon, "descripcion"),
    "unidad-del-renglon": ("renglones", _renglon, "unidad"),
    "clave-del-recurso": ("recursos", _recurso, "clave"),
    "descripcion-del-recurso": ("recursos", _recurso, "descripcion"),
    "unidad-del-recurso": ("recursos", _recurso, "unidad"),
    "naturaleza": ("recursos", _recurso, "naturaleza"),
    "proyecto": ("origen", _origen, "proyecto"),
    "respaldo": ("origen", _origen, "respaldo"),
    "archivo-de-opus": ("origen", _origen, "recovery_fork_id"),
}
# Lo que no se puede guardar como texto: con el carácter nulo, con medio par suelto, o que no es
# texto.
NO_ES_TEXTO = {
    "nulo": "a\0b",
    "medio-par": "a" + chr(0xD800) + "b",
    "lista": ["M-01"],
    "objeto": {"a": 1},
    "numero": 7,
}


@pytest.mark.parametrize("valor", NO_ES_TEXTO.values(), ids=NO_ES_TEXTO)
@pytest.mark.parametrize(("seccion", "fila", "campo"), TEXTOS.values(), ids=TEXTOS)
def test_un_texto_que_no_se_puede_guardar_no_es_valido(seccion, fila, campo, valor):
    contenido = _contenido()
    fila(contenido)[campo] = "Año 2 ½ «ok»"
    leer(_archivo(contenido))  # control: con un texto cualquiera, se lee

    fila(contenido)[campo] = valor
    with pytest.raises(ArchivoInvalido, match=f"La sección «{seccion}» no tiene el formato"):
        leer(_archivo(contenido))


@pytest.mark.parametrize("campo", ["clave", "naturaleza"])
def test_un_recurso_sin_clave_o_sin_naturaleza_en_opus_se_lee_como_antes(campo):
    contenido = _contenido()
    _recurso(contenido)[campo] = None

    assert getattr(leer(_archivo(contenido)).recursos[101], campo) == "None"


def test_una_descripcion_no_tiene_tope_de_caracteres():
    contenido = _contenido()
    _renglon(contenido)["descripcion"] = _recurso(contenido)["descripcion"] = "d" * 5000

    leido = leer(_archivo(contenido))

    assert leido.renglones[7].descripcion == leido.recursos[101].descripcion == "d" * 5000
