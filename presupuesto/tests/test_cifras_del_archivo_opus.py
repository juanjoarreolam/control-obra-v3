"""Las cifras del archivo del importador (`presupuesto.opus.archivo.leer`): finitas y que quepan
en la columna donde se guardan al publicar. Si no, el archivo no es válido."""

import gzip
import json

import pytest

from presupuesto.models import Insumo as InsumoDeLaObra
from presupuesto.models import InsumoPorUnidad, RenglonDeVersion, SalarioDeVersion
from presupuesto.opus import archivo
from presupuesto.opus.archivo import ArchivoInvalido, escribir, leer
from presupuesto.opus.armado import armar
from presupuesto.tests import opus_sintetico


@pytest.fixture
def contenido():
    return json.loads(gzip.decompress(escribir(armar(opus_sintetico.tablas()))))


def _leer(contenido):
    return leer(gzip.compress(json.dumps(contenido).encode()))


def _mano_de_obra(contenido):
    return next(r for r in contenido["recursos"] if r["clave"] == "MO-PEON")


# Cada cifra: su sección y cómo se escribe en el archivo.
DE_OPUS = {
    "cantidad": ("renglones", lambda c, v: c["renglones"][7].update(cantidad=v)),
    "precio": ("renglones", lambda c, v: c["renglones"][7].update(precio_unitario=v)),
    "total": ("renglones", lambda c, v: c["renglones"][7].update(total=v)),
    "costo": ("recursos", lambda c, v: _mano_de_obra(c).update(costo=v)),
    "salario": ("recursos", lambda c, v: _mano_de_obra(c).update(salario_base=v)),
    "fsr": ("recursos", lambda c, v: _mano_de_obra(c).update(fsr=v)),
}
POR_UNIDAD = {
    "cantidad-por-unidad": (
        "explosion_por_unidad",
        lambda c, v: c["explosion_por_unidad"][0]["insumos"][0].__setitem__(1, v),
    ),
    "importe-por-unidad": (
        "explosion_por_unidad",
        lambda c, v: c["explosion_por_unidad"][0]["insumos"][0].__setitem__(2, v),
    ),
}


def _cifras(cuales):
    return pytest.mark.parametrize(("seccion", "poner"), cuales.values(), ids=cuales)


@pytest.mark.parametrize(
    "valor", ["NaN", "sNaN", "Infinity", "-Infinity", float("nan"), "1E+999999"]
)
@_cifras(DE_OPUS | POR_UNIDAD)
def test_una_cifra_que_no_es_finita_o_no_cabe_no_es_valida(contenido, seccion, poner, valor):
    _leer(contenido)  # control: sin tocarlo, se lee
    poner(contenido, valor)

    with pytest.raises(ArchivoInvalido, match=f"La sección «{seccion}» no tiene el formato"):
        _leer(contenido)


# Postgres redondea a los decimales de la columna: cabe lo que redondeado no gana otro entero.
@_cifras(DE_OPUS)
def test_una_cifra_de_opus_lleva_hasta_18_enteros_y_6_decimales(contenido, seccion, poner):
    poner(contenido, "-999999999999999999.9999994")
    _leer(contenido)

    poner(contenido, "-999999999999999999.9999995")
    with pytest.raises(ArchivoInvalido, match=seccion):
        _leer(contenido)


@_cifras(POR_UNIDAD)
def test_una_cifra_por_unidad_lleva_hasta_20_enteros_y_30_decimales(contenido, seccion, poner):
    poner(contenido, "9" * 20 + "." + "9" * 30 + "4")
    _leer(contenido)

    poner(contenido, "9" * 20 + "." + "9" * 30 + "5")
    with pytest.raises(ArchivoInvalido, match=seccion):
        _leer(contenido)


def test_una_cifra_lleva_hasta_los_decimales_que_acepta_postgres(contenido):
    _, poner = DE_OPUS["cantidad"]
    poner(contenido, "1E-16383")
    _leer(contenido)

    poner(contenido, "1E-16384")
    with pytest.raises(ArchivoInvalido, match="renglones"):
        _leer(contenido)


def test_los_topes_son_los_de_las_columnas_donde_se_guardan():
    de_opus = [
        *(RenglonDeVersion._meta.get_field(c) for c in ("cantidad", "precio_unitario", "total")),
        *(SalarioDeVersion._meta.get_field(c) for c in ("salario_base", "fsr")),
        InsumoDeLaObra._meta.get_field("costo"),
    ]
    por_unidad = [InsumoPorUnidad._meta.get_field(c) for c in ("cantidad", "importe")]

    assert {(c.max_digits, c.decimal_places) for c in de_opus} == {archivo.DE_OPUS}
    assert {(c.max_digits, c.decimal_places) for c in por_unidad} == {archivo.POR_UNIDAD}


@pytest.mark.parametrize(
    ("campo", "cabe", "no_cabe"),
    [
        ("id", 2**63 - 1, 2**63),
        ("indice", 2**31 - 1, 2**31),
        ("id", 2**63 - 1, float("inf")),
    ],
)
def test_un_entero_del_renglon_cabe_en_su_columna(contenido, campo, cabe, no_cabe):
    ultimo = contenido["renglones"][-1]
    ultimo[campo] = cabe
    assert getattr(_leer(contenido).renglones[-1], campo) == cabe

    ultimo[campo] = no_cabe
    with pytest.raises(ArchivoInvalido, match="renglones"):
        _leer(contenido)


def test_el_nivel_del_arbol_cabe_en_su_columna(contenido):
    original = [r["nivel"] for r in contenido["renglones"]]

    def subirlo(cuanto):
        for renglon, nivel in zip(contenido["renglones"], original, strict=True):
            renglon["nivel"] = nivel + cuanto

    subirlo(2**15 - 1 - max(original))
    _leer(contenido)

    subirlo(2**15 - max(original))
    with pytest.raises(ArchivoInvalido, match="renglones"):
        _leer(contenido)


@pytest.mark.parametrize("campo", ["clave", "unidad"])
@pytest.mark.parametrize("valor", [["M-01"], {"a": 1}, 7])
def test_la_clave_y_la_unidad_del_renglon_son_texto_o_vienen_vacias(contenido, campo, valor):
    concepto = contenido["renglones"][7]
    concepto[campo] = None
    assert getattr(_leer(contenido).renglones[7], campo) is None

    concepto[campo] = valor
    with pytest.raises(ArchivoInvalido, match="renglones"):
        _leer(contenido)
