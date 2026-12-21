"""Lo común de las pantallas que suben archivos directo al bucket (`archivos.pantallas`): la URL
firmada en JSON para static/js/subir-foto.js, las fotos de un formulario que vuelve con errores y
las URL para verlas. Con el doble en memoria (`archivos_en_memoria`, en el conftest raíz)."""

import json

import pytest
from django.test import RequestFactory

import archivos
from archivos import pantallas

PREFIJO = "fotos/pruebas/obra-7/"
FOTO = b"\xff\xd8\xff una foto del frente"
NO_RESPONDE = "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."


def _pedir(datos: dict, **opciones):
    """Lo que pide el navegador: la subida de un archivo de ese tipo y tamaño."""
    respuesta = pantallas.subida(RequestFactory().post("/subida/", datos), PREFIJO, **opciones)
    return respuesta.status_code, json.loads(respuesta.content)


def _subida(archivos_en_memoria, contenido: bytes = FOTO) -> str:
    """Una foto subida bajo el prefijo: su ficha."""
    hecha = archivos.subida(PREFIJO, "image/jpeg", len(contenido))
    archivos_en_memoria.subir(hecha.url, contenido, hecha.cabeceras)
    return hecha.ficha


def test_la_subida_da_la_url_firmada_la_ficha_y_la_vista(archivos_en_memoria):
    estado, subida = _pedir({"tipo": "image/jpeg", "tamano": len(FOTO)})

    assert estado == 200
    clave = archivos_en_memoria.subir(subida["url"], FOTO, subida["cabeceras"])
    assert clave.startswith(PREFIJO)
    assert archivos.confirmar(subida["ficha"], PREFIJO) == clave
    assert subida["ver"] == archivos.url(clave)
    # Sin vista (un plano en PDF no se pinta en un <img>): todo lo demás igual.
    estado, sin_vista = _pedir(
        {"tipo": "application/pdf", "tamano": 2048}, formato=archivos.PLANOS, con_vista=False
    )
    assert estado == 200 and sin_vista["ver"] == "" and sin_vista["ficha"]


def test_la_subida_dice_si_el_archivo_no_sirve_o_si_el_bucket_no_responde(archivos_en_memoria):
    no_es_foto = _pedir({"tipo": "application/pdf", "tamano": 2048})
    sin_tamano = _pedir({"tipo": "image/jpeg", "tamano": "mucho"})
    archivos_en_memoria.caido = True
    sin_bucket = _pedir({"tipo": "image/jpeg", "tamano": len(FOTO)})

    # 400: no tiene caso repetirlo. 503: vale la pena intentar de nuevo.
    assert no_es_foto == (400, {"error": archivos.FOTOS.rechazo})
    assert sin_tamano == (400, {"error": "La foto debe pesar menos de 10 MB."})
    assert sin_bucket == (503, {"error": NO_RESPONDE})


def test_las_ya_subidas_dejan_fuera_las_que_no_sirven(archivos_en_memoria):
    una, otra = _subida(archivos_en_memoria, b"una"), _subida(archivos_en_memoria, b"otra")
    de_otro_prefijo = archivos.subida("fotos/pruebas/obra-8/", "image/jpeg", 3).ficha

    subidas = pantallas.ya_subidas([una, "", de_otro_prefijo, otra], PREFIJO, maximo=3)

    claves = list(archivos_en_memoria.objetos)
    assert subidas == [(una, archivos.url(claves[0])), (otra, archivos.url(claves[1]))]


def test_las_ya_subidas_paran_en_la_primera_que_el_almacenamiento_no_contesta(
    archivos_en_memoria, monkeypatch
):
    fichas = [_subida(archivos_en_memoria, f"foto {i}".encode()) for i in range(3)]
    consultadas = []

    def caido(clave):
        consultadas.append(clave)
        raise ConnectionError("R2 no responde")

    monkeypatch.setattr(archivos_en_memoria, "existe", caido)

    assert pantallas.ya_subidas(fichas, PREFIJO, maximo=3) == []
    assert len(consultadas) == 1


def _consultas(archivos_en_memoria, monkeypatch) -> list[str]:
    """Las claves por las que se le pregunta al almacenamiento desde ahora, en su orden."""
    consultadas = []
    existe = archivos_en_memoria.existe

    def contada(clave):
        consultadas.append(clave)
        return existe(clave)

    monkeypatch.setattr(archivos_en_memoria, "existe", contada)
    return consultadas


def test_la_ficha_repetida_se_consulta_y_vuelve_una_vez(archivos_en_memoria, monkeypatch):
    una, otra = _subida(archivos_en_memoria, b"una"), _subida(archivos_en_memoria, b"otra")
    claves = list(archivos_en_memoria.objetos)
    consultadas = _consultas(archivos_en_memoria, monkeypatch)

    # Ni las repetidas ni los campos vacíos gastan el máximo: la otra también vuelve.
    subidas = pantallas.ya_subidas([una, "", una, "", una, otra, una], PREFIJO, maximo=2)

    assert [ficha for ficha, _ in subidas] == [una, otra]
    assert consultadas == claves


@pytest.mark.parametrize(("mandadas", "vuelven"), [(2, 2), (3, 3), (4, 3), (9, 3)])
def test_se_consultan_a_lo_mas_las_fotos_que_lleva_el_formulario(
    archivos_en_memoria, monkeypatch, mandadas, vuelven
):
    fichas = [_subida(archivos_en_memoria, f"foto {i}".encode()) for i in range(mandadas)]
    claves = list(archivos_en_memoria.objetos)
    consultadas = _consultas(archivos_en_memoria, monkeypatch)

    subidas = pantallas.ya_subidas(fichas, PREFIJO, maximo=3)

    assert [ficha for ficha, _ in subidas] == fichas[:vuelven]
    assert consultadas == claves[:vuelven]


def test_el_maximo_cuenta_tambien_las_que_el_almacenamiento_no_tiene(
    archivos_en_memoria, monkeypatch
):
    sin_llegar = [archivos.subida(PREFIJO, "image/jpeg", 100).ficha for _ in range(4)]  # sin el PUT
    consultadas = _consultas(archivos_en_memoria, monkeypatch)

    assert pantallas.ya_subidas(sin_llegar, PREFIJO, maximo=3) == []
    assert len(consultadas) == 3


def test_el_maximo_se_dice_siempre():
    with pytest.raises(TypeError, match="maximo"):
        pantallas.ya_subidas([], PREFIJO)


def test_para_ver_da_la_url_de_cada_una_o_por_que_no(archivos_en_memoria):
    claves = ["fotos/pruebas/obra-7/a.jpg", "fotos/pruebas/obra-7/b.jpg"]

    assert pantallas.para_ver(claves) == ([archivos.url(clave) for clave in claves], "")
    assert pantallas.para_ver([]) == ([], "")
    archivos_en_memoria.caido = True
    assert pantallas.para_ver(claves) == ([], NO_RESPONDE)
