"""Publicar versiones de presupuesto con herencia por ID de Opus (ADR 0005)."""

from decimal import Decimal as D

import pytest

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto import versiones, vigente
from presupuesto.models import Insumo, Renglon, RenglonDeVersion
from presupuesto.opus.archivo import leer
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    modificado_en_opus,
    muros_dentro_de_la_cimentacion,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db


def _arbol(presupuesto):
    return versiones.arbol_de(versiones.vigente_de(presupuesto))


def _retirados(presupuesto):
    """Lo que la versión vigente retiró: lo que traía la anterior y ella ya no."""
    return versiones.retirados_en(versiones.vigente_de(presupuesto))


def test_la_primera_version_es_la_base_y_queda_vigente():
    obra = crear_obra()

    version = publicar_sintetico(obra)

    presupuesto = version.presupuesto
    assert version.es_base
    assert presupuesto.vigente == version
    assert presupuesto.nombre == "Arboleda sintético"
    assert list(vigente.presupuestos(obra)) == [presupuesto]
    arbol = _arbol(presupuesto)
    vivienda = renglon_de_opus(presupuesto, 3)
    assert [n.descripcion for n in arbol.hijos(vivienda)] == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    assert len(arbol) == 18
    assert arbol.pendientes() == []


def test_publicar_dos_veces_el_mismo_respaldo_da_una_version_nueva_sin_pendientes_ni_retirados():
    obra = crear_obra()
    base = publicar_sintetico(obra)
    edificio_1 = renglon_de_opus(base.presupuesto, 20)

    segunda = publicar_sintetico(obra)

    presupuesto = segunda.presupuesto
    assert presupuesto == base.presupuesto
    assert (segunda.numero, segunda.es_base) == (2, False)
    assert versiones.vigente_de(presupuesto) == segunda  # la de la base, no la de memoria
    assert _arbol(presupuesto).pendientes() == []
    assert list(_retirados(presupuesto)) == []
    assert renglon_de_opus(presupuesto, 20) == edificio_1
    assert _arbol(presupuesto).nodo(edificio_1).descripcion == "Entrega de Edificio 1"


def test_lo_que_desaparece_queda_retirado_y_lo_nuevo_pendiente():
    obra = crear_obra()
    base = publicar_sintetico(obra)
    presupuesto = base.presupuesto

    segunda = publicar_sintetico(obra, modificado_en_opus())

    assert presupuesto.versiones.count() == 2
    assert [n.opus_id for n in _arbol(presupuesto).pendientes()] == [40]
    retirados = _retirados(presupuesto)
    assert sorted(r.opus_id for r in retirados) == [31, 32]
    assert "Muros" in {r.descripcion for r in retirados}
    assert segunda.numero == 2


def test_lo_retirado_que_regresa_vuelve_como_pendiente():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())

    publicar_sintetico(obra)

    assert sorted(n.opus_id for n in _arbol(presupuesto).pendientes()) == [31, 32]
    assert [r.opus_id for r in _retirados(presupuesto)] == [40]


def _insumo(presupuesto, clave):
    explosion = vigente.explosion_del_presupuesto(presupuesto)
    return next(i.insumo for i in explosion if i.insumo.clave == clave)


def test_un_insumo_con_la_misma_clave_es_el_mismo_en_toda_la_obra():
    obra = crear_obra()
    vivienda = publicar_sintetico(obra).presupuesto

    urbanizacion = publicar_sintetico(obra, de_otro_archivo()).presupuesto

    assert vivienda != urbanizacion
    assert urbanizacion.nombre == "Urbanización sintética"
    assert _insumo(vivienda, "MAT-CEM") == _insumo(urbanizacion, "MAT-CEM")


@pytest.fixture
def cemento_en_saco():
    """Archivo de otro presupuesto con MAT-CEM en otra unidad y con otra descripción."""
    recursos = recursos_con("MAT-CEM", UnidadMedida="saco", Descripcion="Cemento CPC 30R")
    return de_otro_archivo(recursos=recursos)


@pytest.mark.parametrize(
    ("cambio", "en_el_archivo"),
    [
        ({"UnidadMedida": "saco"}, ("saco", "Cemento gris")),
        ({"Descripcion": "Cemento CPC 30R"}, ("bulto", "Cemento CPC 30R")),
    ],
    ids=["otra-unidad", "otra-descripcion"],
)
def test_misma_clave_con_otra_unidad_o_descripcion_en_otro_presupuesto_avisa_al_publicar(
    cambio, en_el_archivo
):
    obra = crear_obra()
    publicar_sintetico(obra)
    admin = crear_administrador()
    contenido = de_otro_archivo(recursos=recursos_con("MAT-CEM", **cambio))
    archivo = subir(admin, obra, "urbanizacion.json.gz", contenido)

    [conflicto] = revisar(archivo).conflictos

    assert conflicto.clave == "MAT-CEM"
    assert (conflicto.insumo.unidad, conflicto.insumo.descripcion) == ("bulto", "Cemento gris")
    assert (conflicto.unidad, conflicto.descripcion) == en_el_archivo
    assert conflicto.presupuestos == ["Arboleda sintético"]
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(admin, archivo)


@pytest.mark.parametrize(
    ("resolucion", "queda"),
    [("obra", ("bulto", "Cemento gris")), ("archivo", ("saco", "Cemento CPC 30R"))],
)
def test_el_administrador_resuelve_la_clave_que_no_coincide(cemento_en_saco, resolucion, queda):
    obra = crear_obra()
    vivienda = publicar_sintetico(obra).presupuesto

    version = publicar_sintetico(obra, cemento_en_saco, resoluciones={"MAT-CEM": resolucion})

    cemento = _insumo(version.presupuesto, "MAT-CEM")
    assert cemento == _insumo(vivienda, "MAT-CEM")
    assert (cemento.unidad, cemento.descripcion) == queda
    assert version.resoluciones == {"MAT-CEM": resolucion}


def test_en_el_mismo_presupuesto_otra_descripcion_es_una_modificacion_y_no_avisa():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    recursos = recursos_con("MAT-CEM", Descripcion="Cemento gris CPC 30R")
    archivo = subir(crear_administrador(), obra, "v2.json.gz", archivo_sintetico(recursos=recursos))

    assert revisar(archivo).conflictos == []
    publicar(archivo.subido_por, archivo)

    assert _insumo(presupuesto, "MAT-CEM").descripcion == "Cemento gris CPC 30R"


def test_la_revision_dice_cuanto_queda_pendiente_y_retirado_antes_de_publicar():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    archivo = subir(crear_administrador(), obra, "v2.json.gz", modificado_en_opus())

    revision = revisar(archivo)

    assert (revision.presupuesto, revision.numero) == (presupuesto, 2)
    assert (revision.nuevos, revision.retirados) == (1, 2)
    assert presupuesto.versiones.count() == 1


def test_otro_archivo_de_opus_que_conserva_los_ids_sigue_al_presupuesto_con_aviso():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    archivo = subir(crear_administrador(), obra, "restaurado.json.gz", de_otro_archivo())

    revision = revisar(archivo, presupuesto)
    version = publicar(archivo.subido_por, archivo, presupuesto=presupuesto).version

    assert revision.cambio_de_archivo
    assert (version.numero, version.cambio_de_archivo) == (2, True)
    assert _arbol(presupuesto).pendientes() == []
    # Desde ahí, ese archivo es el origen: sus respaldos siguientes van solos a este presupuesto.
    assert publicar_sintetico(obra, de_otro_archivo()).presupuesto == presupuesto


def _con_ids_rehechos() -> bytes:
    """El sintético rehecho en otro archivo: mismos renglones con otros IDs."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        renglon["RenglonDePresupuestoId"] += 1000
        if renglon["RenglonPadreId"] is not None:
            renglon["RenglonPadreId"] += 1000
    proyecto = {**opus_sintetico.tablas().proyecto, "RenglonRaizId": 1001}
    return de_otro_archivo(renglones=renglones, proyecto=proyecto)


def test_otro_archivo_de_opus_donde_casan_menos_de_la_mitad_de_los_ids_se_rechaza():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    archivo = subir(crear_administrador(), obra, "rehecho.json.gz", _con_ids_rehechos())

    with pytest.raises(PublicacionRechazada, match="0 % de los renglones"):
        publicar(archivo.subido_por, archivo, presupuesto=presupuesto)
    assert presupuesto.versiones.count() == 1


def test_un_presupuesto_nuevo_no_repite_el_nombre_de_otro_de_la_obra():
    obra = crear_obra()
    publicar_sintetico(obra)

    with pytest.raises(PublicacionRechazada, match="Ya hay un presupuesto «Arboleda sintético»"):
        publicar_sintetico(obra, de_otro_archivo(nombre="Arboleda sintético"))


def test_un_renglon_que_cambia_en_opus_conserva_su_identidad():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    muros = renglon_de_opus(presupuesto, 21)
    renglones = opus_sintetico.renglones()
    next(r for r in renglones if r["RenglonDePresupuestoId"] == 21)["Descripcion"] = (
        "Muros de block"
    )

    publicar_sintetico(obra, archivo_sintetico(renglones=renglones))

    muros.refresh_from_db()
    assert renglon_de_opus(presupuesto, 21) == muros
    assert muros.descripcion == "Muros de block"
    assert _arbol(presupuesto).nodo(muros).descripcion == "Muros de block"
    assert _arbol(presupuesto).pendientes() == []


def test_dos_insumos_hoja_con_la_misma_clave_se_rechazan_con_un_mensaje_que_la_nombra():
    obra = crear_obra()
    contenido = archivo_sintetico(recursos=recursos_con("MAT-ARE", Clave="MAT-CEM"))
    archivo = subir(crear_administrador(), obra, "repetida.json.gz", contenido)

    revision = revisar(archivo)
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(archivo.subido_por, archivo)

    assert any("MAT-CEM" in error for error in revision.errores)
    assert not obra.presupuestos.exists()


def test_dos_insumos_hoja_con_la_misma_clave_y_otra_unidad_se_rechazan():
    obra = crear_obra()
    contenido = archivo_sintetico(
        recursos=recursos_con("MAT-ARE", Clave="MAT-CEM", Descripcion="Cemento gris")
    )
    archivo = subir(crear_administrador(), obra, "repetida.json.gz", contenido)

    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(archivo.subido_por, archivo)
    assert not obra.presupuestos.exists()


def test_dos_insumos_hoja_identicos_con_la_misma_clave_se_publican_como_uno_solo():
    obra = crear_obra()
    repetido = {"Clave": "MAT-CEM", "Descripcion": "Cemento gris", "UnidadMedida": "bulto"}
    contenido = archivo_sintetico(recursos=recursos_con("MAT-ARE", **repetido))
    archivo = subir(crear_administrador(), obra, "repetida.json.gz", contenido)

    assert revisar(archivo).errores == []
    version = publicar(archivo.subido_por, archivo).version

    (cemento,) = Insumo.objects.filter(obra=obra, clave="MAT-CEM")
    explosion = {
        i.insumo: (i.cantidad, i.importe)
        for i in vigente.explosion_del_presupuesto(version.presupuesto)
    }
    # Lo del cemento y lo de la arena (con la clave del cemento) llegan al insumo único:
    # 3 edificios × (65.20204 + 1.040008) y × (13,040.408 + 312.0024).
    assert explosion[cemento] == (D("198.726144"), D("40057.2312"))


LARGO = "Fraccionamiento " * 20  # 320 caracteres; el nombre del presupuesto admite 200


def test_un_proyecto_de_opus_con_nombre_muy_largo_se_publica_recortado_y_conserva_el_original():
    obra = crear_obra()

    version = publicar_sintetico(obra, de_otro_archivo(nombre=LARGO))

    nombre = version.presupuesto.nombre
    assert len(nombre) == 200
    assert LARGO.startswith(nombre.removesuffix("…"))
    assert version.origen["proyecto"] == LARGO


def test_un_nombre_de_presupuesto_mas_largo_de_lo_admitido_se_rechaza_con_mensaje():
    obra = crear_obra()

    with pytest.raises(PublicacionRechazada, match="200 caracteres"):
        publicar_sintetico(obra, nombre=LARGO)
    assert not obra.presupuestos.exists()


def test_el_lugar_de_cada_renglon_del_archivo_es_el_que_guarda_la_version():
    """La revisión le da a cada partida el lugar que tendrá al publicar (`Arbol.lugar` sobre el
    árbol del archivo): el `orden` y el `fin` que la versión guarda de cada renglón."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    contenido = muros_dentro_de_la_cimentacion()  # «Muros» del Edificio 1, en su «Cimentación»
    publicados = dict(Renglon.objects.filter(presupuesto=presupuesto).values_list("opus_id", "pk"))
    del_archivo = versiones.arbol_del_archivo(leer(contenido), publicados)

    version = publicar_sintetico(obra, contenido)

    guardados = {
        renglon: (orden, fin)
        for renglon, orden, fin in RenglonDeVersion.objects.filter(version=version).values_list(
            "renglon", "orden", "fin"
        )
    }
    assert {nodo.renglon_id: del_archivo.lugar(nodo) for nodo in del_archivo} == guardados
    # Control: la «Cimentación» del 1 contiene ahora su Firme, los Muros y el muro de ellos.
    orden, fin = guardados[renglon_de_opus(presupuesto, 23).pk]
    assert fin - orden == 3
