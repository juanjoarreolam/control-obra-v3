"""Planos de conjunto (de control de obra) y firmantes (del administrador) del contrato (#201)."""

import pytest

import archivos
from cobro import contratos, firmantes
from cobro.models import Papel
from cobro.tests.utiles import contrato
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_obra

pytestmark = pytest.mark.django_db

PLANO = b"%PDF-1.7 plano de conjunto inventado"
FIRMA = b"\x89PNG firma inventada"


def subir(doble, prefijo, datos, tipo, formato):
    subida = archivos.subida(prefijo, tipo, len(datos), formato=formato)
    doble.subir(subida.url, datos, subida.cabeceras)
    return subida.ficha


def test_un_plano_reemplazado_toma_el_archivo_nuevo_y_el_anterior_se_queda_en_el_bucket(
    archivos_en_memoria,
):
    del_valle = contrato(crear_obra())
    prefijo = contratos.prefijo_de_planos(del_valle)
    quien = del_valle.creado_por
    plano = contratos.subir_plano(
        quien,
        del_valle,
        nombre="Conjunto etapa 1",
        ficha=subir(archivos_en_memoria, prefijo, PLANO, "application/pdf", archivos.PLANOS),
    )
    anterior = plano.archivo

    contratos.reemplazar_plano(
        quien,
        plano,
        ficha=subir(archivos_en_memoria, prefijo, FIRMA, "image/png", archivos.PLANOS),
    )

    plano.refresh_from_db()
    assert plano.archivo.endswith(".png") and plano.archivo != anterior
    assert anterior in archivos_en_memoria.objetos


def test_un_plano_subido_para_otro_contrato_no_sirve(archivos_en_memoria):
    obra = crear_obra()
    uno, otro = contrato(obra, "INF-0001"), contrato(obra, "INF-0002")
    ficha = subir(
        archivos_en_memoria,
        contratos.prefijo_de_planos(otro),
        PLANO,
        "application/pdf",
        archivos.PLANOS,
    )

    with pytest.raises(contratos.ContratoRechazado, match="El plano no es válido"):
        contratos.subir_plano(uno.creado_por, uno, nombre="Conjunto", ficha=ficha)


def test_el_administrador_da_de_alta_un_firmante_con_su_firma_y_queda_en_el_historial(
    archivos_en_memoria,
):
    del_valle = contrato(crear_obra())
    admin = crear_administrador()
    ficha = subir(
        archivos_en_memoria,
        firmantes.prefijo_de_firmas(del_valle),
        FIRMA,
        "image/png",
        archivos.FIRMAS,
    )

    firmante = firmantes.guardar(
        admin,
        del_valle,
        Papel.REALIZO,
        nombre="Ing. Rosa Treviño",
        cargo="Superintendente",
        ficha=ficha,
    )

    assert firmante.firma.startswith(firmantes.prefijo_de_firmas(del_valle))
    cambio = Cambio.objects.get(descripcion__contains="firmante")
    assert cambio.quien == admin
    assert "Realizó" in cambio.descripcion and "INF-0001" in cambio.descripcion
    assert "imagen de firma" in cambio.descripcion


def test_cambiar_el_cargo_conserva_la_firma_y_tambien_queda_en_el_historial(archivos_en_memoria):
    del_valle = contrato(crear_obra())
    admin = crear_administrador()
    ficha = subir(
        archivos_en_memoria,
        firmantes.prefijo_de_firmas(del_valle),
        FIRMA,
        "image/png",
        archivos.FIRMAS,
    )
    primero = firmantes.guardar(
        admin,
        del_valle,
        Papel.AUTORIZO,
        nombre="Lic. Pablo Ibarra",
        cargo="Delegado",
        ficha=ficha,
    )

    despues = firmantes.guardar(
        admin, del_valle, Papel.AUTORIZO, nombre="Lic. Pablo Ibarra", cargo="Delegado regional"
    )

    assert despues.pk == primero.pk and despues.firma == primero.firma
    assert despues.cargo == "Delegado regional"
    assert Cambio.objects.filter(descripcion__contains="firmante").count() == 2


def test_un_firmante_nuevo_sin_imagen_de_firma_se_rechaza(archivos_en_memoria):
    del_valle = contrato(crear_obra())

    with pytest.raises(firmantes.FirmanteRechazado, match="imagen de firma"):
        firmantes.guardar(
            crear_administrador(), del_valle, Papel.REALIZO, nombre="Rosa", cargo="Super"
        )
