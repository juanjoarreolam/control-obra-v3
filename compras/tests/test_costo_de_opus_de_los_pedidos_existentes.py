"""El costo de Opus de los pedidos que ya existían (spec #2, ticket #8): una migración les da a sus
renglones el de su insumo en la versión de su presupuesto que estaba vigente al crearse el pedido,
la última publicada hasta ese instante. Lo que no tiene costo queda vacío y no cuenta en el ahorro
de compra; lo que ya lo tiene, lo conserva.

En este archivo el sintético trae la arena (MAT-ARE) como **varilla** en TON: $18,000.00 en la
versión 1, publicada el 15 de octubre de 2026 a mediodía, y $20,000.00 en la 2, publicada el 10 de
noviembre a las 18:00, que trae además la grava (MAT-GRA) en el firme. Los pedidos se crean hoy
con los servicios y se dejan como los de antes: sin costo de Opus y con la fecha de creación que
dice cada prueba. Media TON de varilla a 17,000.00 son 8,500.00 pedidos.
"""

import functools
import gzip
import importlib
import json
from datetime import datetime
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.db.migrations.loader import MigrationLoader

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Pedido, RenglonDePedido
from compras.tests.utiles import arboleda, requisitar
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.models import Insumo, Version
from presupuesto.publicacion import publicar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    elegir_las_de_su_tipo,
    publicar_sintetico,
    recursos_con,
)

pytestmark = pytest.mark.django_db

migracion = importlib.import_module(
    "compras.migrations.0025_costo_de_opus_de_los_pedidos_existentes"
)

VARILLA = "MAT-ARE"
GRAVA = "MAT-GRA"
_HORA_DE_LA_OBRA = ZoneInfo("America/Mexico_City")


def _el(dia: int, mes: int, hora: int = 12, minuto: int = 0) -> datetime:
    """Ese día de 2026, a esa hora de la obra."""
    return datetime(2026, mes, dia, hora, minuto, tzinfo=_HORA_DE_LA_OBRA)


VERSION_1 = _el(15, 10)
VERSION_2 = _el(10, 11, 18)


def _recursos(costo_de_la_varilla: str, *, con_grava: bool = False) -> list[dict]:
    recursos = recursos_con(
        VARILLA,
        Descripcion="Varilla corrugada",
        UnidadMedida="TON",
        CostoUnitario=D(costo_de_la_varilla),
    )
    if con_grava:
        recursos.append(opus_sintetico.recurso(103, GRAVA, "Grava", "m3", 1, "350"))
    return recursos


def _sintetico(costo_de_la_varilla: str, *, con_grava: bool = False) -> bytes:
    """El sintético con la varilla en TON a `costo_de_la_varilla`. Con grava, el firme la lleva en
    lugar de su cemento directo (0.5 m3 por m2, al mismo importe)."""
    cambios = {"recursos": _recursos(costo_de_la_varilla, con_grava=con_grava)}
    if con_grava:
        cambios["componentes"] = [
            c
            for c in opus_sintetico.componentes()
            if (c["MatrizDeRecursosId"], c["RecursoId"]) != (702, 101)
        ] + [opus_sintetico.linea(702, 103, "0.5", "100")]
    return archivo_sintetico(**cambios)


def _publicada_el(presupuesto, numero: int, cuando: datetime) -> None:
    Version.objects.filter(presupuesto=presupuesto, numero=numero).update(publicada_en=cuando)


@functools.cache
def _modelos_de_la_migracion():
    """Los modelos como los ve la migración al correr: los de las apps justo antes de ella, sin
    los métodos ni las propiedades de los de hoy ni los campos que llegaron después."""
    return (
        MigrationLoader(None)
        .project_state(("compras", "0025_costo_de_opus_de_los_pedidos_existentes"), at_end=False)
        .apps
    )


def _migrar() -> None:
    """La migración, sobre la base de la prueba y con sus modelos, no con los de hoy: la base de
    pruebas la corre vacía, así que lo que solo truena con datos se vería hasta producción."""
    migracion.llenar(_modelos_de_la_migracion(), None)


def _como_los_de_antes(pedido, creado_en: datetime):
    """Deja el pedido como los que había antes de que su renglón guardara el costo de Opus: sin él
    y creado en `creado_en`."""
    RenglonDePedido.objects.filter(pedido=pedido).update(costo_de_opus=None)
    Pedido.objects.filter(pk=pedido.pk).update(creado_en=creado_en)
    return Pedido.objects.get(pk=pedido.pk)


def _costo(pedido, clave: str) -> D | None:
    (renglon,) = RenglonDePedido.objects.filter(
        pedido=pedido, renglon_de_requisicion__insumo__clave=clave
    )
    return renglon.costo_de_opus


@pytest.fixture
def g():
    """Arboleda con la versión 1 del 15 de octubre y la 2 del 10 de noviembre a las 18:00."""
    g = arboleda(contenido=_sintetico("18000"))
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    admin = crear_administrador("admin-de-la-version-2")
    publicar(admin, subir(admin, g.obra, "v2.json.gz", _sintetico("20000", con_grava=True)))
    _publicada_el(g.presupuesto, 1, VERSION_1)
    _publicada_el(g.presupuesto, 2, VERSION_2)
    return g


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def aceros(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Aceros del Norte")


def _pedido(g, proveedor, empresa, creado_en: datetime, *, grava=False, guantes=False):
    """Requisita media TON de varilla para los muros del Edificio 1 (con grava, además 2 m3 para
    su cimentación, a 380.00) y la pide a `proveedor` (con guantes, además 10 par de la bolsa a
    150.00). Deja el pedido como los de antes, creado en `creado_en`."""
    renglones = [(g.muros(1), VARILLA, "0.5")]
    precios = [Precio(g.insumo(VARILLA), D("17000"))]
    if grava:
        renglones.append((g.cimentacion(1), GRAVA, "2"))
        precios.append(Precio(g.insumo(GRAVA), D("380")))
    requisitar(g, *renglones)
    if guantes:
        articulo = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("10"))
        precios.append(Precio(articulo, D("150")))
    cotizaciones.capturar(g.compras, g.obra, proveedor, precios)
    pedido = pedidos.crear(
        g.compras, g.obra, proveedor, empresa, pedidos.propuesta(g.obra, proveedor)
    )
    return _como_los_de_antes(pedido, creado_en)


@pytest.mark.parametrize(
    ("creado_en", "costo"),
    [
        (_el(1, 11), "18000"),
        (_el(12, 11), "20000"),
        (VERSION_2, "20000"),
        # El mismo día, antes de publicarse la 2: cuenta la hora, no solo el día.
        (_el(10, 11, 17, 59), "18000"),
    ],
    ids=["1-de-noviembre", "12-de-noviembre", "al-publicarse-la-2", "el-10-antes-de-la-2"],
)
def test_usa_la_version_vigente_al_crearse_el_pedido(g, aceros, robledo, creado_en, costo):
    pedido = _pedido(g, aceros, robledo, creado_en)

    _migrar()

    assert _costo(pedido, VARILLA) == D(costo)


def test_el_insumo_que_no_venia_en_esa_version_queda_vacio_y_no_cuenta(g, aceros, robledo):
    # La grava llegó con la versión 2; el pedido es del 1 de noviembre, con la 1 vigente.
    pedido = _pedido(g, aceros, robledo, _el(1, 11), grava=True)

    _migrar()

    assert (_costo(pedido, VARILLA), _costo(pedido, GRAVA)) == (D("18000"), None)
    # Solo la varilla: 9,000.00 de Opus contra 8,500.00; la grava (760.00) no cuenta.
    assert Pedido.objects.get(pk=pedido.pk).ahorro_de_compra == D("500.00")


def test_el_renglon_de_la_bolsa_queda_vacio(g, aceros, robledo):
    pedido = _pedido(g, aceros, robledo, _el(12, 11), guantes=True)

    _migrar()

    (guantes,) = RenglonDePedido.objects.filter(pedido=pedido, articulo__isnull=False)
    assert guantes.costo_de_opus is None
    assert _costo(pedido, VARILLA) == D("20000")  # control: el de la varilla sí lo toma


def test_sin_version_publicada_al_crearse_queda_vacio(g, aceros, robledo):
    antes = _pedido(g, aceros, robledo, _el(15, 10, 11, 59))
    al_publicarse = _pedido(g, aceros, robledo, VERSION_1)  # control

    _migrar()

    assert (_costo(antes, VARILLA), _costo(al_publicarse, VARILLA)) == (None, D("18000"))


def test_no_toca_lo_ya_congelado(g, aceros, robledo):
    congelado = _pedido(g, aceros, robledo, _el(1, 11))
    RenglonDePedido.objects.filter(pedido=congelado).update(costo_de_opus=D("19500"))
    sin_costo = _pedido(g, aceros, robledo, _el(1, 11))  # control: el mismo día, sin costo

    _migrar()

    assert (_costo(congelado, VARILLA), _costo(sin_costo, VARILLA)) == (D("19500"), D("18000"))


def _cambiar_el_archivo_de_la_version_1(g, cambiar) -> None:
    """Le aplica `cambiar` a los datos del archivo del importador con que se publicó la versión
    1, como quedó guardado."""
    archivo = Version.objects.get(presupuesto=g.presupuesto, numero=1).archivo
    datos = json.loads(gzip.decompress(bytes(archivo.contenido)))
    cambiar(datos)
    archivo.contenido = gzip.compress(json.dumps(datos).encode())
    archivo.save()


def _recurso_del_archivo(datos: dict, clave: str) -> dict:
    (recurso,) = [r for r in datos["recursos"] if r["clave"] == clave]
    return recurso


def test_lee_el_archivo_publicado_con_el_formato_anterior(g, aceros, robledo):
    # Las versiones publicadas antes de que el importador leyera salarios traen el formato 1,
    # sin salario base ni FSR, que el lector de hoy ya no acepta.
    def al_formato_1(datos):
        datos["version"] = 1
        for recurso in datos["recursos"]:
            del recurso["salario_base"], recurso["fsr"]

    _cambiar_el_archivo_de_la_version_1(g, al_formato_1)
    pedido = _pedido(g, aceros, robledo, _el(1, 11))

    _migrar()

    assert _costo(pedido, VARILLA) == D("18000")


def test_el_recurso_que_no_llega_a_la_explosion_no_es_insumo_de_la_version(g, aceros, robledo):
    # El archivo de la versión 1 trae la grava entre sus recursos, a 350.00, pero ninguna línea
    # de su explosión la lleva: no es recurso hoja, así que en esa versión no venía.
    def con_la_grava_sin_explosion(datos):
        varilla = _recurso_del_archivo(datos, VARILLA)
        datos["recursos"].append({**varilla, "id": 9001, "clave": GRAVA, "costo": "350.000000"})

    _cambiar_el_archivo_de_la_version_1(g, con_la_grava_sin_explosion)
    pedido = _pedido(g, aceros, robledo, _el(1, 11), grava=True)

    _migrar()

    assert (_costo(pedido, VARILLA), _costo(pedido, GRAVA)) == (D("18000"), None)


def test_de_dos_recursos_hoja_con_la_misma_clave_toma_el_primero_por_id(g, aceros, robledo):
    # Como al publicar (`PresupuestoOpus.hojas_por_clave`): la varilla viene dos veces en la
    # explosión de la versión 1, y el recurso de id mayor, a 19,000.00, no cuenta.
    def con_otra_varilla(datos):
        varilla = _recurso_del_archivo(datos, VARILLA)
        otra = {**varilla, "id": int(varilla["id"]) + 9000, "costo": "19000.000000"}
        datos["recursos"].append(otra)
        (con_varilla, *_) = [
            fila
            for fila in datos["explosion_por_unidad"]
            if any(int(linea[0]) == int(varilla["id"]) for linea in fila["insumos"])
        ]
        con_varilla["insumos"].append([otra["id"], "1", "1"])

    _cambiar_el_archivo_de_la_version_1(g, con_otra_varilla)
    pedido = _pedido(g, aceros, robledo, _el(1, 11))

    _migrar()

    assert _costo(pedido, VARILLA) == D("18000")


def _partida(presupuesto, nombre: str, lote: str | None = None):
    """La partida vigente `nombre` del presupuesto en ese lote (sin lote, en la urbanización)."""
    return next(
        p
        for p in vigente.partidas(presupuesto)
        if p.renglon.descripcion == nombre and (p.lote.nombre if p.lote else None) == lote
    )


@pytest.fixture
def encinos():
    """Una obra con «Edificios» (vivienda: varilla a 18,000.00 el 15 de octubre, a 20,000.00 el
    10 de noviembre a las 18:00) y «Urbanización sintética» (15,000.00 el 1 de octubre, 22,000.00
    el 20 de noviembre), con sus partidas de control, un residente y compras."""
    obra = crear_obra("Los Encinos")
    obra.umbral_de_autorizacion = D("1000000")
    obra.save()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    vivienda = publicar_sintetico(
        obra, _sintetico("18000"), nivel_de_lotificacion=2, nombre="Edificios"
    ).presupuesto
    urbanizacion = publicar_sintetico(
        obra, de_otro_archivo(recursos=_recursos("15000"))
    ).presupuesto
    for presupuesto in (vivienda, urbanizacion):
        elegir_las_de_su_tipo(control, presupuesto)
    publicar_sintetico(obra, _sintetico("20000"))
    publicar_sintetico(obra, de_otro_archivo(recursos=_recursos("22000")))
    _publicada_el(vivienda, 1, VERSION_1)
    _publicada_el(vivienda, 2, VERSION_2)
    _publicada_el(urbanizacion, 1, _el(1, 10))
    _publicada_el(urbanizacion, 2, _el(20, 11))
    usuarios = {}
    for rol in ("residente", "compras"):
        usuarios[rol] = crear_usuario(rol)
        asignar(usuarios[rol], rol, obra)
    return obra, vivienda, urbanizacion, usuarios["residente"], usuarios["compras"]


def test_cada_renglon_usa_la_version_de_su_presupuesto(encinos, robledo):
    obra, vivienda, urbanizacion, residente, compras = encinos
    varilla = Insumo.objects.get(obra=obra, clave=VARILLA)
    requisicion = requisiciones.crear(residente, obra)
    for partida, cantidad in (
        (_partida(vivienda, "Muros", "Entrega de Edificio 1"), "0.5"),
        (_partida(urbanizacion, "Entrega de Edificio 1"), "0.25"),
    ):
        requisiciones.agregar(requisicion, [partida], varilla, D(cantidad), motivo="Prueba")
    requisiciones.enviar(residente, requisicion)
    aceros = proveedores.obtener_o_dar_de_alta(compras, "Aceros del Norte")
    cotizaciones.capturar(compras, obra, aceros, [Precio(varilla, D("17000"))])
    pedido = pedidos.crear(compras, obra, aceros, robledo, pedidos.propuesta(obra, aceros))
    _como_los_de_antes(pedido, _el(12, 11))

    _migrar()

    # El 12 de noviembre la vivienda ya tenía su versión 2; la urbanización, aún su 1.
    assert {
        r.renglon_de_requisicion.partida.presupuesto.nombre: r.costo_de_opus
        for r in RenglonDePedido.objects.filter(pedido=pedido)
    } == {"Edificios": D("20000"), "Urbanización sintética": D("15000")}
