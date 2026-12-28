"""Conteo físico: lo que de verdad hay en el almacén, de algunos o de todos los insumos. Cada
diferencia contra la existencia se vuelve un ajuste de inventario y el conteo se autoriza
completo, una sola vez."""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from almacen import acceso, ajustes, conteos, libro, unidades
from almacen.models import Conteo, EstadoDeAjuste, EstadoDeConteo, MotivoDeAjuste
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from almacen.tests.test_ajustes import ARENA, _con_existencia
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras import avisos
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_obra,
    crear_usuario,
    enlaces_de_la_bandeja,
    le_cambian_el_rol,
)
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def direccion(arboleda):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", arboleda)
    return usuario


def _contar(conteo, cantidades: dict):
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    for insumo, cantidad in cantidades.items():
        conteos.contar(renglones[insumo.pk].conteo.creado_por, renglones[insumo.pk], D(cantidad))


def test_un_conteo_con_tres_diferencias_genera_tres_ajustes_que_se_autorizan_juntos(
    arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    varilla = _con_existencia(arboleda, almacenista, "2", clave="MAT-VAR")
    grava = _con_existencia(arboleda, almacenista, "8", clave="MAT-GRA")

    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "9", arena: "7.5", varilla: "0", grava: "8"})
    conteos.terminar(almacenista, conteo)

    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    hechos = {a.insumo_id: (a.en_mas, a.cantidad_en_opus) for a in conteo.ajustes.all()}
    assert hechos == {
        cemento.pk: (False, D("1")),
        arena.pk: (True, D("1.5")),
        varilla.pk: (False, D("2")),
    }
    assert all(a.motivo == MotivoDeAjuste.CONTEO_FISICO for a in conteo.ajustes.all())
    assert libro.existencias(arboleda) == {
        cemento.pk: D("10"),
        arena.pk: D("6"),
        varilla.pk: D("2"),
        grava.pk: D("8"),
    }

    conteos.autorizar(direccion, conteo)

    assert conteo.estado == EstadoDeConteo.AUTORIZADO
    assert {a.estado for a in conteo.ajustes.all()} == {EstadoDeAjuste.AUTORIZADO}
    assert libro.existencias(arboleda) == {cemento.pk: D("9"), arena.pk: D("7.5"), grava.pk: D("8")}


def test_la_diferencia_es_contra_la_existencia_al_contar(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "9"})
    libro.registrar_salida(cemento, Cantidad(D("3")), origen=arboleda, quien=almacenista)

    conteos.terminar(almacenista, conteo)
    conteos.autorizar(direccion, conteo)

    assert libro.existencia(cemento) == D("6")  # 10, menos 1 de diferencia y 3 que salieron después


def test_si_un_ajuste_del_conteo_no_alcanza_no_se_aplica_ninguno(arboleda, almacenista, direccion):
    """El de la arena (en más) se aplica primero y sí alcanza; el del cemento (9 en menos) ya
    no, porque salieron 5: la arena regresa a lo que había."""
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "1", arena: "7"})
    conteos.terminar(almacenista, conteo)
    libro.registrar_salida(cemento, Cantidad(D("5")), origen=arboleda, quien=almacenista)
    assert [a.insumo for a in conteo.ajustes.order_by("pk")] == [arena, cemento]

    with pytest.raises(libro.MovimientoRechazado, match=r"Insumo MAT-CEM.*hay 5 ton"):
        conteos.autorizar(direccion, conteo)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert libro.existencias(arboleda) == {cemento.pk: D("5"), arena.pk: D("6")}


def test_no_se_envia_con_renglones_vacios(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "10"})

    with pytest.raises(conteos.ConteoRechazado, match="Falta contar: Insumo MAT-ARE"):
        conteos.terminar(almacenista, conteo)

    assert conteo.estado == EstadoDeConteo.CAPTURANDO


def test_un_conteo_sin_diferencias_se_cierra_sin_autorizacion(arboleda, almacenista, direccion):
    """Sin diferencias no hay nada que autorizar: ni ajustes ni aviso. Control: el siguiente
    conteo, con una diferencia, sí avisa a quien autoriza."""
    from obras import avisos

    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "10", arena: "6"})

    conteos.terminar(almacenista, conteo)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.CERRADO
    assert not conteo.ajustes.exists()
    assert conteos.abierto(arboleda) is None
    assert list(avisos.bandeja(direccion)) == []

    otro = conteos.crear(almacenista, arboleda, todos=True)
    _contar(otro, {cemento: "9", arena: "6"})
    conteos.terminar(almacenista, otro)
    assert otro.estado == EstadoDeConteo.POR_AUTORIZAR
    assert len(avisos.bandeja(direccion)) == 1


def test_un_ajuste_del_conteo_no_se_autoriza_suelto(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "9"})
    conteos.terminar(almacenista, conteo)

    with pytest.raises(ajustes.AjusteRechazado, match="con su conteo"):
        ajustes.autorizar(direccion, conteo.ajustes.get())

    assert libro.existencia(cemento) == D("10")


def test_nadie_autoriza_el_conteo_que_envio(arboleda, almacenista):
    from cuentas.models import Rol

    cemento = _con_existencia(arboleda, almacenista, "10")
    jefe = crear_usuario("jefe-de-almacen")
    Rol.objects.create(
        clave="jefe-de-almacen", nombre="Jefe", permisos=["ajustes.solicitar", "ajustes.autorizar"]
    )
    asignar(jefe, "jefe-de-almacen", arboleda)
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "9"})
    conteos.terminar(jefe, conteo)

    with pytest.raises(conteos.ConteoRechazado, match="nadie autoriza lo que creó, llenó o envió"):
        conteos.autorizar(jefe, conteo)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("10")


def test_el_conteo_rechazado_no_mueve_existencias_y_avisa_a_quien_lo_envio(
    arboleda, almacenista, direccion
):
    from obras import avisos

    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "9"})
    conteos.terminar(almacenista, conteo)

    conteos.rechazar(direccion, conteo, "Cuenten de nuevo el cemento")

    assert conteo.estado == EstadoDeConteo.RECHAZADO
    assert conteo.ajustes.get().estado == EstadoDeAjuste.RECHAZADO
    assert libro.existencia(cemento) == D("10")
    assert "Cuenten de nuevo" in avisos.bandeja(almacenista).first().aviso.texto
    assert conteos.abierto(arboleda) is None


@pytest.mark.parametrize(
    "abrir_primero, nombre",
    [
        (conteos.crear, "conteo físico"),
        (conteos.crear_inventario_inicial, "inventario inicial"),
    ],
    ids=["conteo-fisico", "inventario-inicial"],
)
def test_hay_un_solo_conteo_abierto_por_obra_y_el_mensaje_dice_cual(
    arboleda, almacenista, abrir_primero, nombre
):
    abrir_primero(almacenista, arboleda)

    for abrir_otro in (conteos.crear, conteos.crear_inventario_inicial):
        with pytest.raises(conteos.ConteoRechazado, match=f"Ya hay un {nombre} abierto"):
            abrir_otro(almacenista, arboleda)

    conteos.crear(almacenista, crear_obra("Alameda"))


def test_se_cuentan_algunos_insumos_y_se_agregan_otros_en_unidad_de_compra(
    arboleda, almacenista, direccion
):

    _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    malla = _insumo(arboleda, "MAT-MAL", "m2")  # nunca ha entrado
    rollo = unidades.definir(almacenista, malla, "rollo", D("6.072"))
    conteo = conteos.crear(almacenista, arboleda)

    renglon = conteos.agregar(conteo.creado_por, conteo, malla)
    conteos.contar(renglon.conteo.creado_por, renglon, D("2"), unidad=rollo)
    conteos.terminar(almacenista, conteo)
    conteos.autorizar(direccion, conteo)

    ajuste = conteo.ajustes.get()
    assert (ajuste.en_mas, ajuste.cantidad, ajuste.unidad) == (True, D("2"), "rollo")
    assert libro.existencia(malla) == D("12.144")
    assert libro.costo_promedio(malla) == D("4000")  # costo de Opus: nunca había entrado


def test_no_se_agrega_un_insumo_de_otra_obra(arboleda, almacenista):
    conteo = conteos.crear(almacenista, arboleda)

    with pytest.raises(conteos.ConteoRechazado):
        conteos.agregar(conteo.creado_por, conteo, _insumo(crear_obra("Alameda")))


def test_no_se_cuenta_un_insumo_con_un_ajuste_por_autorizar(arboleda, almacenista, direccion):
    """Lo contado ya refleja ese ajuste: si se autorizara después, se descontaría dos veces."""
    cemento = _con_existencia(arboleda, almacenista, "10")
    pendiente = ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")
    conteo = conteos.crear(almacenista, arboleda, todos=True)

    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        _contar(conteo, {cemento: "8"})

    ajustes.autorizar(direccion, pendiente)
    _contar(conteo, {cemento: "8"})
    conteos.terminar(almacenista, conteo)
    conteos.autorizar(direccion, conteo)
    assert libro.existencia(cemento) == D("8")


def test_no_se_solicita_un_ajuste_suelto_de_un_insumo_en_un_conteo_abierto(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteos.crear(almacenista, arboleda, todos=True)

    with pytest.raises(ajustes.AjusteRechazado, match="conteo físico abierto"):
        ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")


def test_con_un_ajuste_pendiente_y_un_conteo_abierto_se_dice_primero_el_ajuste(
    arboleda, almacenista
):
    """Como antes de #167: lo que hay que resolver primero es el ajuste pendiente (mientras siga,
    el conteo no lo cuenta)."""
    cemento = _con_existencia(arboleda, almacenista, "10")
    ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")
    conteos.crear(almacenista, arboleda, todos=True)

    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")


@pytest.mark.parametrize("inicial", [False, True], ids=["fisico", "inicial"])
def test_terminar_hace_lo_mismo_con_las_dos_clases(arboleda, almacenista, direccion, inicial):
    """Con la misma captura (3 de menos de cemento y 4 de más de arena), el conteo físico y el
    inventario inicial quedan por autorizar con aviso a quien autoriza ajustes y sin mover
    existencias."""
    from obras import avisos

    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = _abrir(almacenista, arboleda, inicial=inicial)
    _contar(conteo, {cemento: "7", arena: "10"})

    assert conteos.terminar(almacenista, conteo) == conteo

    conteo.refresh_from_db()
    hechos = {a.insumo_id: (a.en_mas, a.cantidad_en_opus) for a in conteo.ajustes.all()}
    assert hechos == {cemento.pk: (False, D("3")), arena.pk: (True, D("4"))}
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert libro.existencias(arboleda) == {cemento.pk: D("10"), arena.pk: D("6")}
    (recibido,) = avisos.bandeja(direccion)
    assert f"{conteo} con 2 diferencias por autorizar" in recibido.aviso.texto


def test_autorizar_el_inventario_inicial_fija_las_existencias(arboleda, almacenista):
    """50 recibidos y 30 contados registran 20 de consumo previo sin partida; el sobrante entra
    al precio de las compras previas (la arena, 350) o, sin ellas, al costo de Opus (la grava,
    4000), no al costo promedio (300 y 250)."""
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", "300", clave="MAT-ARE")
    grava = _con_existencia(arboleda, almacenista, "2", "250", clave="MAT-GRA")
    anterior = conteos.registrar_precios_previos(lambda obra: {arena.pk: D("350")})
    try:
        conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
        _contar(conteo, {cemento: "30", arena: "10", grava: "3"})

        hacer_inventario_inicial(almacenista, conteo)
    finally:
        conteos.registrar_precios_previos(anterior)

    assert conteo.estado == EstadoDeConteo.AUTORIZADO and conteo.resuelto_en
    assert libro.existencias(arboleda) == {cemento.pk: D("30"), arena.pk: D("10"), grava.pk: D("3")}
    faltante = conteo.ajustes.get(insumo=cemento)
    assert faltante.estado == EstadoDeAjuste.AUTORIZADO
    (salida,) = libro.del_origen(faltante)
    assert (salida.cantidad, salida.partida) == (D("20"), None)
    (entrada,) = libro.del_origen(conteo.ajustes.get(insumo=arena))
    assert (entrada.cantidad, entrada.costo_unitario) == (D("4"), D("350"))
    (entrada,) = libro.del_origen(conteo.ajustes.get(insumo=grava))
    assert (entrada.cantidad, entrada.costo_unitario) == (D("1"), D("4000"))


def test_capturar_de_nuevo_lo_mismo_conserva_lo_registrado_y_lo_que_cambio_toma_la_existencia(
    arboleda, almacenista
):
    """El cemento se vuelve a capturar igual (2 costales): conserva los 10 registrados aunque
    entraron 5. La arena cambia de 7 a 8: toma los 9 que hay ahora (6 y 3 que entraron)."""
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    costal = unidades.definir(almacenista, cemento, "costal", D("0.05"))
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    primera = conteos.capturar(
        conteo.creado_por,
        conteo,
        {renglones[cemento.pk]: (D("2"), costal), renglones[arena.pk]: (D("7"), None)},
    )
    for insumo, cantidad in ((cemento, "5"), (arena, "3")):
        libro.registrar_entrada(
            insumo,
            Cantidad(D(cantidad)),
            costo_unitario=D("4000"),
            origen=arboleda,
            quien=almacenista,
        )
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}

    segunda = conteos.capturar(
        conteo.creado_por,
        conteo,
        {renglones[cemento.pk]: (D("2"), costal), renglones[arena.pk]: (D("8"), None)},
    )

    assert primera.errores == segunda.errores == []
    hechos = {
        r.insumo_id: (r.contado, r.unidad_de_compra_id, r.registrado)
        for r in conteo.renglones.all()
    }
    assert hechos == {
        cemento.pk: (D("2"), costal.pk, D("10")),
        arena.pk: (D("8"), None, D("9")),
    }


def test_la_misma_cantidad_en_otra_unidad_si_se_captura(arboleda, almacenista):
    """4 ton de cemento y 4 costales de 0.05 ton: misma cantidad, otra unidad. La arena va
    igual las dos veces y no se toca."""
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    costal = unidades.definir(almacenista, cemento, "costal", D("0.05"))
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    conteos.capturar(
        conteo.creado_por,
        conteo,
        {renglones[cemento.pk]: (D("4"), None), renglones[arena.pk]: (D("7"), None)},
    )
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}

    conteos.capturar(
        conteo.creado_por,
        conteo,
        {renglones[cemento.pk]: (D("4"), costal), renglones[arena.pk]: (D("7"), None)},
    )

    hechos = {
        r.insumo_id: (r.contado, r.unidad_de_compra_id, r.contado_en_opus)
        for r in conteo.renglones.all()
    }
    assert hechos == {
        cemento.pk: (D("4"), costal.pk, D("0.2")),
        arena.pk: (D("7"), None, D("7")),
    }


def test_los_importes_del_conteo_no_cuentan_los_ajustes_sueltos_de_la_obra(arboleda, almacenista):
    """En el conteo faltan 3 de cemento a $1,234.57 ($3,703.71); la arena tiene un ajuste suelto
    en menos de 2 a $2,345.67, que no es del conteo."""
    cemento = _con_existencia(arboleda, almacenista, "10", "1234.57", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", "2345.67", clave="MAT-ARE")
    suelto = ajustes.solicitar(almacenista, arena, D("2"), en_mas=False, motivo="merma")
    conteo = conteos.crear(almacenista, arboleda)
    conteos.agregar(conteo.creado_por, conteo, cemento)
    _contar(conteo, {cemento: "7"})
    conteos.terminar(almacenista, conteo)

    importes = conteos.importes(conteo)

    del_conteo = conteo.ajustes.get()
    assert importes.por_ajuste == {del_conteo.pk: D("3703.71")}
    assert suelto.pk not in importes.por_ajuste
    assert importes.neto == D("-3703.71")


@pytest.mark.parametrize(
    "cemento_contado, mensaje",
    [
        (D("9"), "Insumo MAT-CEM ya tiene un ajuste por autorizar"),
        (D("-1"), "Insumo MAT-CEM: Lo contado no puede ser negativo"),
    ],
    ids=["ajuste-por-autorizar", "negativo"],
)
def test_un_renglon_rechazado_no_impide_capturar_el_otro_y_su_mensaje_lleva_el_insumo(
    arboleda, almacenista, cemento_contado, mensaje
):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    if cemento_contado > 0:
        ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}

    errores = conteos.capturar(
        conteo.creado_por,
        conteo,
        {renglones[cemento.pk]: (cemento_contado, None), renglones[arena.pk]: (D("7"), None)},
    ).errores

    assert len(errores) == 1 and errores[0].startswith(mensaje)
    hechos = {r.insumo_id: (r.contado, r.registrado) for r in conteo.renglones.all()}
    assert hechos == {cemento.pk: (None, None), arena.pk: (D("7"), D("6"))}


def test_no_se_captura_un_renglon_de_otro_conteo(arboleda, almacenista):
    alameda = crear_obra("Alameda")
    _con_existencia(arboleda, almacenista, "10")
    _con_existencia(alameda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    propio = conteo.renglones.get()
    ajeno = conteos.crear(almacenista, alameda, todos=True).renglones.get()

    with pytest.raises(conteos.ConteoRechazado, match="no es de este conteo"):
        conteos.capturar(conteo.creado_por, conteo, {propio: (D("5"), None), ajeno: (D("9"), None)})
    propio.refresh_from_db()
    assert propio.contado is None  # con uno ajeno no se guarda ninguno

    assert conteos.capturar(conteo.creado_por, conteo, {propio: (D("9"), None)}).errores == []
    ajeno.refresh_from_db()
    propio.refresh_from_db()
    assert (ajeno.contado, propio.contado) == (None, D("9"))


def _abrir(quien, obra, *, inicial: bool):
    """El conteo de la clase pedida: `terminar` envía a autorizar las dos."""
    if inicial:
        return conteos.crear_inventario_inicial(quien, obra)
    return conteos.crear(quien, obra, todos=True)


def _candados(consultas) -> list[str]:
    return [c["sql"] for c in consultas.captured_queries if "FOR NO KEY UPDATE" in c["sql"]]


def test_autorizar_el_inventario_inicial_bloquea_sus_insumos_una_sola_vez(
    arboleda, almacenista, direccion
):
    """Sus ajustes se aplican en una sola unidad de trabajo: un solo candado de todos sus
    insumos, que los ajustes no vuelven a pedir."""
    cemento = _con_existencia(arboleda, almacenista, "50", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    _contar(conteo, {cemento: "30", arena: "10"})
    conteos.terminar(almacenista, conteo)

    with CaptureQueriesContext(connection) as consultas:
        conteos.autorizar(direccion, conteo)

    assert len(_candados(consultas)) == 1
    assert libro.existencias(arboleda) == {cemento.pk: D("30"), arena.pk: D("10")}


def test_autorizar_un_conteo_bloquea_sus_insumos_una_sola_vez(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "9", arena: "7"})
    conteos.terminar(almacenista, conteo)

    with CaptureQueriesContext(connection) as consultas:
        conteos.autorizar(direccion, conteo)

    assert len(_candados(consultas)) == 1
    assert libro.existencias(arboleda) == {cemento.pk: D("9"), arena.pk: D("7")}


@pytest.mark.parametrize("inicial", [False, True], ids=["fisico", "inicial"])
def test_una_diferencia_de_menos_de_una_milmillonesima_de_unidad_de_opus_no_es_diferencia(
    arboleda, almacenista, inicial
):
    """10 ton registradas y 10 000.0000002 kilos contados = 10.0000000002 ton: la diferencia,
    2E-10 ton, es residuo en la unidad de Opus (menos de una milmillonésima), aunque en kilos,
    donde se contó, sean 2E-7; no da ajuste."""

    cemento = _con_existencia(arboleda, almacenista, "10")
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.001"))
    conteo = _abrir(almacenista, arboleda, inicial=inicial)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("10000.0000002"), unidad=kilo)

    conteos.terminar(almacenista, conteo)

    assert conteo.estado == EstadoDeConteo.CERRADO
    assert not conteo.ajustes.exists()
    assert libro.existencia(cemento) == D("10")


def test_el_ajuste_de_un_conteo_deja_la_existencia_en_lo_contado(arboleda, almacenista, direccion):
    """10 ton y 1 «caja» de 7 contada: el ajuste dice 0.4285714286 cajas, pero al libro van
    las 3 ton de la diferencia (0.4285714286 × 7 serían 3.0000000002)."""

    cemento = _con_existencia(arboleda, almacenista, "10")
    caja = unidades.definir(almacenista, cemento, "caja", D("7"))
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("1"), unidad=caja)

    conteos.terminar(almacenista, conteo)
    conteos.autorizar(direccion, conteo)

    ajuste = conteo.ajustes.get()
    assert (ajuste.cantidad, ajuste.unidad, ajuste.cantidad_en_opus) == (
        D("0.4285714286"),
        "caja",
        D("3"),
    )
    assert libro.existencia(cemento) == D("7")


@pytest.mark.parametrize("inicial", [False, True], ids=["fisico", "inicial"])
def test_una_diferencia_que_se_lee_0_en_la_unidad_de_opus_no_se_ajusta(
    arboleda, almacenista, inicial
):
    """9.999999998 ton registradas y 0.1 «caja» de 100 ton contada: la diferencia, 2E-9 ton, no es
    residuo de la existencia (el umbral es una milmillonésima), pero en pantalla se lee 0."""

    cemento = _con_existencia(arboleda, almacenista, "10")
    libro.registrar_salida(
        cemento, unidades.Cantidad(D("0.000000002")), origen=arboleda, quien=almacenista
    )
    caja = unidades.definir(almacenista, cemento, "caja", D("100"))
    conteo = _abrir(almacenista, arboleda, inicial=inicial)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("0.1"), unidad=caja)

    conteos.terminar(almacenista, conteo)

    assert conteo.estado == EstadoDeConteo.CERRADO
    assert not conteo.ajustes.exists()
    assert libro.existencia(cemento) == D("9.999999998")


def _varilla(obra, quien):
    """5 TON de varilla y su PZA: 1 TON = 148.8 PZA, así que 744 PZA son 4.9999999944 TON."""
    varilla = _con_existencia(obra, quien, "5", "18000", "MAT-VAR", "TON", "Varilla")
    return varilla, unidades.definir(quien, varilla, "PZA", unidades.al_reves(D("148.8")))


@pytest.mark.parametrize(
    ("inicial", "mensaje"),
    [
        (False, "El conteo no tuvo diferencias: se cerró sin ajustes."),
        (True, "El inventario inicial no tuvo diferencias: se cerró sin ajustes."),
    ],
    ids=["fisico", "inicial"],
)
def test_el_resto_de_convertir_lo_contado_no_se_ajusta_y_el_conteo_se_cierra(
    client, arboleda, almacenista, inicial, mensaje
):
    varilla, pza = _varilla(arboleda, almacenista)
    conteo = _abrir(almacenista, arboleda, inicial=inicial)
    conteos.contar(almacenista, conteo.renglones.get(), D("744"), unidad=pza)
    client.force_login(almacenista)

    respuesta = client.post(conteos.enlace(conteo), {"accion": "terminar"}, follow=True)

    assert mensajes(respuesta.text) == [mensaje]
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.CERRADO
    assert not conteo.ajustes.exists()
    assert libro.existencia(varilla) == D("5")


@pytest.mark.parametrize("inicial", [False, True], ids=["fisico", "inicial"])
@pytest.mark.parametrize(
    ("registrado", "contado", "unidad", "diferencia"),
    [
        ("5", "5.00005", None, None),
        ("5", "4.99995", None, None),
        ("5", "5.0001", None, (True, "0.0001")),
        ("5", "4.99994", None, (False, "0.00006")),
        # El límite va en la de Opus: 0.05 KILO son 0.00005 TON.
        ("10", "10000.05", "KILO", None),
        ("10", "10000.06", "KILO", (True, "0.00006")),
    ],
)
def test_hasta_media_diezmilesima_de_la_unidad_de_opus_no_es_diferencia(
    arboleda, almacenista, inicial, registrado, contado, unidad, diferencia
):
    varilla = _con_existencia(arboleda, almacenista, registrado, unidad="TON")
    kilo = unidades.definir(almacenista, varilla, "KILO", D("0.001"))
    conteo = _abrir(almacenista, arboleda, inicial=inicial)
    conteos.contar(almacenista, conteo.renglones.get(), D(contado), unidad=kilo if unidad else None)

    conteos.terminar(almacenista, conteo)

    hechos = [(a.en_mas, a.cantidad_en_opus) for a in conteo.ajustes.all()]
    if diferencia is None:
        assert hechos == []
        assert conteo.estado == EstadoDeConteo.CERRADO
    else:
        en_mas, cuanto = diferencia
        assert hechos == [(en_mas, D(cuanto))]
        assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert libro.existencia(varilla) == D(registrado)


def test_la_menor_diferencia_que_se_lee_se_dice_en_la_pantalla(client, arboleda, almacenista):
    varilla = _con_existencia(arboleda, almacenista, "5", unidad="TON")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {varilla: "5.0001"})
    conteos.terminar(almacenista, conteo)
    client.force_login(almacenista)

    html = client.get(conteos.enlace(conteo)).text

    assert "En más 0.0001 TON" in texto(elemento(html, f"#insumo-{varilla.pk}"))


def test_el_resto_de_convertir_no_estorba_a_las_diferencias_que_si_se_leen(
    client, arboleda, almacenista, direccion
):
    varilla, pza = _varilla(arboleda, almacenista)
    arena = _con_existencia(arboleda, almacenista, "30", "300", "MAT-ARE", "m3", "Arena")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(almacenista, conteo.renglones.get(insumo=varilla), D("744"), unidad=pza)
    conteos.contar(almacenista, conteo.renglones.get(insumo=arena), D("28"))
    conteos.terminar(almacenista, conteo)
    client.force_login(almacenista)

    html = client.get(conteos.enlace(conteo)).text

    assert texto(elemento(html, "#diferencias")) == "1 diferencia contra lo registrado al contar"
    de_la_varilla = texto(elemento(html, f"#insumo-{varilla.pk}"))
    assert "Sin diferencia" in de_la_varilla
    assert "En menos 2 m3" in texto(elemento(html, f"#insumo-{arena.pk}"))
    conteos.autorizar(direccion, conteo)
    assert libro.existencias(arboleda) == {varilla.pk: D("5"), arena.pk: D("28")}


def test_un_conteo_ya_enviado_con_un_ajuste_que_se_lee_0_se_resuelve_como_esta(
    arboleda, almacenista, direccion
):
    """Lo envió la regla de antes, que ajustaba 2E-9 ton: se escribe directo, ya no se arma."""
    cemento = _con_existencia(arboleda, almacenista, "10", unidad="TON")
    libro.registrar_salida(
        cemento, unidades.Cantidad(D("0.000000002")), origen=arboleda, quien=almacenista
    )
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "10"})
    conteo.ajustes.create(
        insumo=cemento,
        en_mas=True,
        unidad="TON",
        cantidad=D("0.000000002"),
        cantidad_en_opus=D("0.000000002"),
        motivo=MotivoDeAjuste.CONTEO_FISICO,
        solicitado_por=almacenista,
    )
    Conteo.objects.filter(pk=conteo.pk).update(
        estado=EstadoDeConteo.POR_AUTORIZAR, enviado_por=almacenista, enviado_en=timezone.now()
    )
    conteo.refresh_from_db()
    assert libro.existencia(cemento) == D("9.999999998")

    conteos.autorizar(direccion, conteo)

    assert conteo.estado == EstadoDeConteo.AUTORIZADO
    assert conteo.ajustes.get().estado == EstadoDeAjuste.AUTORIZADO
    assert libro.existencia(cemento) == D("10")


@pytest.mark.parametrize("inicial", [False, True], ids=["fisico", "inicial"])
def test_una_diferencia_que_no_cabe_en_la_unidad_del_renglon_se_ajusta_en_la_de_opus(
    arboleda, almacenista, direccion, inicial
):
    """10.0001 kg registrados y 0.000001 «vagón» de 10 000 000 kg contado: la diferencia, 0.0001
    kg, sí se lee, aunque en vagones redondee a 0."""
    cemento = _con_existencia(arboleda, almacenista, "10.0001", unidad="kg")
    vagon = unidades.definir(almacenista, cemento, "vagón", D("10000000"))
    conteo = _abrir(almacenista, arboleda, inicial=inicial)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("0.000001"), unidad=vagon)

    conteos.terminar(almacenista, conteo)
    conteos.autorizar(direccion, conteo)

    ajuste = conteo.ajustes.get()
    assert (ajuste.en_mas, ajuste.cantidad, ajuste.unidad, ajuste.factor) == (
        False,
        D("0.0001"),
        "kg",
        D("1"),
    )
    assert ajuste.unidad_de_compra is None
    assert libro.existencia(cemento) == D("10")


def test_descartar_un_conteo_que_ya_tiene_ajustes_se_rechaza_con_un_mensaje(arboleda, almacenista):
    """Quien lo descarta lo vio capturándose, pero otro ya lo envió y tiene ajustes."""
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    visto = Conteo.objects.get(pk=conteo.pk)
    _contar(conteo, {cemento: "9"})
    conteos.terminar(almacenista, conteo)

    with pytest.raises(conteos.ConteoRechazado, match="ya no se captura"):
        conteos.descartar(visto)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert conteo.ajustes.count() == 1


def test_descartar_un_conteo_que_ya_se_descarto_se_rechaza_con_un_mensaje(arboleda, almacenista):
    conteo = conteos.crear(almacenista, arboleda)
    visto = Conteo.objects.get(pk=conteo.pk)
    conteos.descartar(conteo)

    with pytest.raises(conteos.ConteoRechazado, match="ya se descartó"):
        conteos.descartar(visto)


# 23:30 del 15 de octubre en la Ciudad de México: en UTC ya es el 16.
ANTES_DE_MEDIANOCHE = datetime(2026, 10, 16, 5, 30, tzinfo=UTC)


def test_un_conteo_hecho_antes_de_la_medianoche_lleva_la_fecha_local_en_su_nombre_y_el_historial(
    arboleda, almacenista, direccion, time_machine
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    time_machine.move_to(ANTES_DE_MEDIANOCHE, tick=False)

    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {cemento: "9"})
    conteos.terminar(almacenista, conteo)
    conteos.autorizar(direccion, conteo)

    assert str(conteo) == "conteo físico del 15/10/2026"
    cambio = Cambio.objects.get(quien=direccion)
    assert cambio.descripcion.startswith("Autorizó el conteo físico del 15/10/2026 de ")


def _por_autorizar_con_sobrante_y_faltante(obra, almacenista):
    """Cemento: 10 a $150, faltan 3 ($450). Arena: 6 a $250, sobran 2 ($500). Neto: $50. Los
    costos promedio son distintos del costo de Opus ($4,000)."""
    cemento = _con_existencia(obra, almacenista, "10", "150", clave="MAT-CEM")
    arena = _con_existencia(obra, almacenista, "6", "250", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, obra, todos=True)
    _contar(conteo, {cemento: "7", arena: "8"})
    conteos.terminar(almacenista, conteo)
    return conteo, conteo.ajustes.get(insumo=cemento), conteo.ajustes.get(insumo=arena)


def test_el_importe_del_conteo_por_autorizar_es_a_costo_promedio(arboleda, almacenista):
    conteo, faltante, sobrante = _por_autorizar_con_sobrante_y_faltante(arboleda, almacenista)

    importes = conteos.importes(conteo)

    assert importes.por_ajuste == {faltante.pk: D("450.00"), sobrante.pk: D("500.00")}
    assert importes.neto == D("50.00")


def test_el_importe_del_conteo_autorizado_es_el_de_sus_movimientos(
    arboleda, almacenista, direccion
):
    conteo, faltante, sobrante = _por_autorizar_con_sobrante_y_faltante(arboleda, almacenista)
    conteos.autorizar(direccion, conteo)
    # Entra una recepción a otro precio: mueve el costo promedio de los dos insumos.
    for ajuste in (faltante, sobrante):
        libro.registrar_entrada(
            ajuste.insumo,
            Cantidad(D("10")),
            costo_unitario=D("1000"),
            origen=arboleda,
            quien=almacenista,
        )

    importes = conteos.importes(conteo)

    assert importes.por_ajuste == {faltante.pk: D("450.00"), sobrante.pk: D("500.00")}
    assert importes.neto == D("50.00")


def test_el_conteo_autorizado_queda_en_el_historial_con_su_importe_neto(
    arboleda, almacenista, direccion
):
    conteo, _, _ = _por_autorizar_con_sobrante_y_faltante(arboleda, almacenista)

    conteos.autorizar(direccion, conteo)

    cambio = Cambio.objects.get(quien=direccion)
    assert f"Autorizó el {conteo} de {arboleda} (2 diferencias)" in cambio.descripcion
    assert cambio.detalle["importe"] == "50.00"


# El aviso al autor del conteo físico autorizado o rechazado (#822): la liga, solo a quien abre la
# pantalla de la clase del conteo (la del físico es Ajustes y conteos). El almacenista cuenta 2 m3
# de arena donde el almacén dice 3 y lo envía.

RESOLVER_CONTEO = {
    "autorizar": (conteos.autorizar, "direccion autorizó el {}."),
    "rechazar": (
        lambda quien, conteo: conteos.rechazar(quien, conteo, "Falta contar la bodega"),
        "direccion rechazó el {}: Falta contar la bodega",
    ),
}


@pytest.mark.parametrize("resolver", RESOLVER_CONTEO)
@pytest.mark.parametrize(
    "le_dejan, con_liga",
    [
        (Accion.VER_PAGOS, False),
        # Abre el inventario inicial y no los ajustes: la pregunta es la de la clase del conteo.
        (Accion.VER_ALMACEN, False),
        (None, True),  # control: con su rol intacto
    ],
)
def test_el_conteo_resuelto_liga_solo_a_quien_abre_la_pantalla_de_su_clase(
    client, arboleda, almacenista, direccion, resolver, le_dejan, con_liga
):
    arena = _con_existencia(arboleda, almacenista, "3", **ARENA)
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {arena: "2"})
    conteos.terminar(almacenista, conteo)
    if le_dejan:
        admin = crear_administrador()
        le_cambian_el_rol(admin, almacenista, arboleda, "almacenista", le_dejan)
    resolver_conteo, texto = RESOLVER_CONTEO[resolver]

    resolver_conteo(direccion, conteo)

    assert [r.aviso.texto for r in avisos.bandeja(almacenista)] == [texto.format(conteo)]
    liga = reverse("almacen:conteo", args=[conteo.pk])
    assert enlaces_de_la_bandeja(almacenista) == [liga if con_liga else ""]
    assert acceso.INVENTARIO_INICIAL.abre(almacenista, arboleda) == (le_dejan != Accion.VER_PAGOS)
    client.force_login(almacenista)
    assert client.get(liga).status_code == (200 if con_liga else 403)


# El aviso a quienes autorizan ajustes de inventario del conteo enviado (#823) pasa la pregunta de
# la clase del conteo: con los roles de serie, quien autoriza la abre y lo recibe con su liga, como
# hoy.


def test_el_conteo_enviado_llega_a_direccion_con_la_liga_al_conteo(
    client, arboleda, almacenista, direccion
):
    arena = _con_existencia(arboleda, almacenista, "3", **ARENA)
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {arena: "2"})

    conteos.terminar(almacenista, conteo)

    liga = reverse("almacen:conteo", args=[conteo.pk])
    assert [(r.aviso.texto, r.aviso.enlace) for r in avisos.bandeja(direccion)] == [
        (f"almacenista envió un {conteo} con 1 diferencia por autorizar.", liga)
    ]
    client.force_login(direccion)
    assert client.get(liga).status_code == 200


def test_el_conteo_enviado_liga_a_quien_solo_autoriza_ajustes_de_inventario(
    client, arboleda, almacenista
):
    """La pregunta es la de la clase del conteo (Ajustes y conteos) y no la del almacén:
    dirección abre las dos y no las distingue; un rol a la medida que solo autoriza ajustes de
    inventario abre el conteo y no las existencias."""
    admin = crear_administrador()
    autoriza = con_rol(admin, crear_usuario("autoriza"), arboleda, Accion.AUTORIZAR_AJUSTES)
    arena = _con_existencia(arboleda, almacenista, "3", **ARENA)
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    _contar(conteo, {arena: "2"})

    conteos.terminar(almacenista, conteo)

    liga = reverse("almacen:conteo", args=[conteo.pk])
    assert [(r.aviso.texto, r.aviso.enlace) for r in avisos.bandeja(autoriza)] == [
        (f"almacenista envió un {conteo} con 1 diferencia por autorizar.", liga)
    ]
    client.force_login(autoriza)
    assert client.get(liga).status_code == 200
    assert client.get(reverse("almacen:existencias", args=[arboleda.pk])).status_code == 403
