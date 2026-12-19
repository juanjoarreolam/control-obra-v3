"""Abrir un ZIP que alguien subió (`archivos.zips`): hasta tantas entradas, y las que declara su
final se revisan antes de abrirlo, porque abrirlo ya carga el directorio entero; y solo con
entradas sin comprimir o con deflate."""

import io
import struct
import zipfile

import pytest

from archivos import zips


def _con(entradas: int) -> bytes:
    """Un ZIP con tantas entradas vacías."""
    paquete = io.BytesIO()
    with zipfile.ZipFile(paquete, "w") as zip_:
        for numero in range(entradas):
            zip_.writestr(f"{numero}.txt", b"")
    return paquete.getvalue()


def _que_declara(entradas: int, paquete: bytes) -> bytes:
    """El mismo ZIP (sin comentario) con otra cuenta de entradas escrita en su final."""
    cuentas = struct.pack("<HH", entradas, entradas)
    return paquete[:-14] + cuentas + paquete[-10:]


@pytest.fixture
def abiertos(monkeypatch):
    """Los ZIP que se llegan a abrir."""
    lista = []
    abrir = zipfile.ZipFile

    def anotar(*args, **opciones):
        lista.append(args)
        return abrir(*args, **opciones)

    monkeypatch.setattr(zips.zipfile, "ZipFile", anotar)
    return lista


def test_con_1000_entradas_se_abre_y_con_1001_se_rechaza_sin_abrirlo(abiertos):
    justo, de_mas = _con(1000), _con(1001)
    abiertos.clear()

    with pytest.raises(zips.DemasiadasEntradas):
        zips.abrir(io.BytesIO(de_mas))

    assert abiertos == []
    with zips.abrir(io.BytesIO(justo)) as zip_:
        assert len(zip_.namelist()) == 1000
    assert len(abiertos) == 1


def test_el_que_declara_menos_de_las_que_trae_tambien_se_rechaza():
    with pytest.raises(zips.DemasiadasEntradas):
        zips.abrir(io.BytesIO(_que_declara(3, _con(1001))))
    # Control: con la misma cuenta cambiada, el que trae 1000 se abre con todas.
    with zips.abrir(io.BytesIO(_que_declara(3, _con(1000)))) as zip_:
        assert len(zip_.namelist()) == 1000


def test_el_que_declara_pocas_con_un_directorio_enorme_se_rechaza_sin_abrirlo(abiertos):
    paquete = _que_declara(3, _con(30_000))
    abiertos.clear()

    with pytest.raises(zips.DemasiadasEntradas):
        zips.abrir(io.BytesIO(paquete))

    assert abiertos == []


def test_el_de_mas_de_65535_entradas_que_las_declara_aparte_se_rechaza_sin_abrirlo(abiertos):
    # Con tantas, el final del ZIP ya no las cuenta: lo hace otro registro, el de ZIP64.
    paquete = _con(65_536)
    assert b"PK\x06\x06" in paquete[-100:]
    abiertos.clear()

    with pytest.raises(zips.DemasiadasEntradas):
        zips.abrir(io.BytesIO(paquete))

    assert abiertos == []


@pytest.mark.parametrize("contenido", [b"", b"no es un ZIP", b"PK\x03\x04 cortado"])
def test_lo_que_no_es_un_zip_lo_dice_como_zipfile(contenido):
    with pytest.raises(zipfile.BadZipFile) as error:
        zips.abrir(io.BytesIO(contenido))

    assert not isinstance(error.value, zips.DemasiadasEntradas)


def _con_la_ultima_en(compresion: int) -> bytes:
    """Un ZIP con una entrada sin comprimir, otra con deflate y la última comprimida así."""
    paquete = io.BytesIO()
    with zipfile.ZipFile(paquete, "w") as zip_:
        zip_.writestr("a.txt", b"sin comprimir", compress_type=zipfile.ZIP_STORED)
        zip_.writestr("b.txt", b"con deflate" * 50, compress_type=zipfile.ZIP_DEFLATED)
        zip_.writestr("c.txt", b"la ultima" * 50, compress_type=compresion)
    return paquete.getvalue()


@pytest.mark.parametrize("compresion", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA], ids=["bzip2", "lzma"])
def test_solo_se_abre_el_zip_con_entradas_sin_comprimir_o_con_deflate(compresion):
    with zips.abrir(io.BytesIO(_con_la_ultima_en(zipfile.ZIP_DEFLATED))) as zip_:
        assert zip_.read("a.txt") == b"sin comprimir"
        assert zip_.read("c.txt") == b"la ultima" * 50

    with pytest.raises(zipfile.BadZipFile, match=r"c\.txt") as error:
        zips.abrir(io.BytesIO(_con_la_ultima_en(compresion)))

    assert not isinstance(error.value, zips.DemasiadasEntradas)
