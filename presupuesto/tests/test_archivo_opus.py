"""El archivo que genera el importador y que la app lee al publicar una versión."""

import gzip
import json
import tracemalloc
import zlib
from decimal import Decimal as D

import pytest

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


def _con_relleno(megas: int) -> bytes:
    """El archivo sintético con `megas` MB de espacios después del JSON: es válido, pero pesa
    unos cientos de KB comprimido y `megas` MB al descomprimirse."""
    compresor = zlib.compressobj(9, zlib.DEFLATED, 31)  # 31: con cabecera y cola de gzip
    partes = [compresor.compress(json.dumps(_contenido()).encode())]
    mega = b" " * 2**20
    partes += [compresor.compress(mega) for _ in range(megas)]
    partes.append(compresor.flush())
    return b"".join(partes)


def test_un_archivo_desproporcionado_al_descomprimirse_se_rechaza_sin_descomprimirlo_todo():
    bomba = _con_relleno(megas=300)

    tracemalloc.start()
    try:
        with pytest.raises(ArchivoInvalido, match=r"El archivo no es válido.*demasiado grande"):
            leer(bomba)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(bomba) < 2 * 2**20
    assert pico < 150 * 2**20  # Ni la mitad de lo que pesaría descomprimido.
