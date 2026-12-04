"""Ajustes de inventario: el almacenista los solicita en más o en menos con motivo y surten
efecto al autorizarse, valuados al costo promedio. Nadie autoriza el suyo, salvo dirección."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import ajustes, libro, unidades
from almacen.models import Ajuste, EstadoDeAjuste, MotivoDeAjuste
from almacen.tests.test_libro import _insumo, _ultimo
from almacen.unidades import Cantidad
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.roles import cambiar_rol
from cuentas.tests.montos import muestra_monto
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


def _con_existencia(
    obra, quien, cantidad="10", costo="4000", clave="MAT-CEM", unidad="ton", descripcion=""
):
    insumo = _insumo(obra, clave, unidad, descripcion)
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D(costo), origen=obra, quien=quien
    )
    return insumo


def test_un_ajuste_sin_autorizar_no_cambia_las_existencias(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista)

    ajuste = ajustes.solicitar(
        almacenista, cemento, D("2"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )

    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("10")

    ajustes.autorizar(direccion, ajuste)

    assert ajuste.estado == EstadoDeAjuste.AUTORIZADO
    assert libro.existencia(cemento) == D("8")


def test_el_ajuste_en_mas_entra_al_costo_promedio(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10", "4000")
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("4200"), origen=arboleda, quien=almacenista
    )

    ajuste = ajustes.solicitar(
        almacenista, cemento, D("5"), en_mas=True, motivo=MotivoDeAjuste.ERROR_DE_CAPTURA
    )
    ajustes.autorizar(direccion, ajuste)

    (entrada,) = libro.del_origen(ajuste)
    assert entrada.costo_unitario == D("4100")
    assert libro.existencia(cemento) == D("25")
    assert libro.costo_promedio(cemento) == D("4100")


def test_el_ajuste_en_mas_tras_un_residuo_de_redondeo_entra_al_ultimo_promedio(
    arboleda, almacenista, direccion
):
    """1000 a 1, 1000 a 2 y 1000 a 2, y sale 2999.9999999999: el promedio no queda negativo y
    el ajuste en más no se rechaza por costo negativo."""
    cemento = _con_existencia(arboleda, almacenista, "1000", "1")
    for _ in range(2):
        libro.registrar_entrada(
            cemento, Cantidad(D("1000")), costo_unitario=D("2"), origen=arboleda, quien=almacenista
        )
    libro.registrar_salida(
        cemento, Cantidad(D("2999.9999999999")), origen=arboleda, quien=almacenista
    )

    ajuste = ajustes.solicitar(
        almacenista, cemento, D("5"), en_mas=True, motivo=MotivoDeAjuste.ERROR_DE_CAPTURA
    )
    ajustes.autorizar(direccion, ajuste)

    (entrada,) = libro.del_origen(ajuste)
    assert entrada.costo_unitario == D("1.6666666667")
    assert libro.existencia(cemento) == D("5.0000000001")
    assert libro.costo_promedio(cemento) == D("1.6666666667")


def test_el_ajuste_en_mas_de_un_insumo_que_nunca_entro_va_al_costo_de_opus(
    arboleda, almacenista, direccion
):
    arena = _insumo(arboleda, "MAT-ARE")  # costo de Opus: 4000

    ajuste = ajustes.solicitar(
        almacenista, arena, D("3"), en_mas=True, motivo=MotivoDeAjuste.ERROR_DE_CAPTURA
    )
    ajustes.autorizar(direccion, ajuste)

    assert libro.existencia(arena) == D("3")
    assert libro.costo_promedio(arena) == D("4000")


def test_el_ajuste_en_menos_sale_al_costo_promedio_sin_partida(arboleda, almacenista, direccion):
    """Entró a 4000 (también su costo de Opus) y a 4200: sale a 4100, el promedio."""
    cemento = _con_existencia(arboleda, almacenista, "10", "4000")
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("4200"), origen=arboleda, quien=almacenista
    )

    ajuste = ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="robo")
    ajustes.autorizar(direccion, ajuste)

    (salida,) = libro.del_origen(ajuste)
    assert (salida.costo_unitario, salida.partida) == (D("4100"), None)


def test_el_ajuste_se_captura_en_cualquier_unidad_de_compra(arboleda, almacenista, direccion):
    from almacen import unidades

    cemento = _con_existencia(arboleda, almacenista, "10")
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))

    ajuste = ajustes.solicitar(
        almacenista, cemento, D("4"), en_mas=False, motivo="merma", unidad=saco
    )
    ajustes.autorizar(direccion, ajuste)

    assert (ajuste.cantidad, ajuste.unidad, ajuste.cantidad_en_opus) == (D("4"), "saco", D("0.2"))
    assert libro.existencia(cemento) == D("9.8")


def test_el_ajuste_en_unidad_de_compra_se_convierte_con_el_redondeo_del_libro(
    arboleda, almacenista, direccion
):
    """2.5 sacos a 0.3333333333 son 0.83333333325 bultos: el libro los guarda como
    0.8333333333 (half-up) y el ajuste también, así que sacar con él lo que entró deja 0."""
    from almacen import unidades

    cemento = _insumo(arboleda, "MAT-CEM")
    saco = unidades.definir(almacenista, cemento, "saco", D("0.3333333333"))
    libro.registrar_entrada(
        cemento,
        unidades.Cantidad.en(D("2.5"), saco),
        costo_unitario=D("4000"),
        origen=arboleda,
        quien=almacenista,
    )

    ajuste = ajustes.solicitar(
        almacenista, cemento, D("2.5"), en_mas=False, motivo="merma", unidad=saco
    )
    ajustes.autorizar(direccion, ajuste)

    assert ajuste.cantidad_en_opus == D("0.8333333333")
    assert libro.existencia(cemento) == 0


def test_nadie_autoriza_su_propio_ajuste(arboleda, almacenista):
    from cuentas.models import Rol

    cemento = _con_existencia(arboleda, almacenista)
    arena = _con_existencia(arboleda, almacenista, clave="MAT-ARE")
    jefe = crear_usuario("jefe-de-almacen")
    Rol.objects.create(
        clave="jefe-de-almacen",
        nombre="Jefe de almacén",
        permisos=["ajustes.ver", "ajustes.solicitar", "ajustes.autorizar"],
    )
    asignar(jefe, "jefe-de-almacen", arboleda)
    suyo = ajustes.solicitar(jefe, cemento, D("1"), en_mas=False, motivo="merma")
    del_almacenista = ajustes.solicitar(almacenista, arena, D("1"), en_mas=False, motivo="robo")

    with pytest.raises(ajustes.AjusteRechazado, match="nadie autoriza lo que"):
        ajustes.autorizar(jefe, suyo)
    ajustes.autorizar(jefe, del_almacenista)

    assert (libro.existencia(cemento), libro.existencia(arena)) == (D("10"), D("9"))


def test_direccion_autoriza_su_propio_ajuste(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista)
    ajuste = ajustes.solicitar(direccion, cemento, D("1"), en_mas=False, motivo="merma")

    ajustes.autorizar(direccion, ajuste)

    assert libro.existencia(cemento) == D("9")


def test_quien_no_autoriza_ajustes_no_lo_autoriza(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista)
    otro = crear_usuario("otro-almacenista")
    asignar(otro, "almacenista", arboleda)
    ajuste = ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")

    with pytest.raises(ajustes.AjusteRechazado):
        ajustes.autorizar(otro, ajuste)

    assert libro.existencia(cemento) == D("10")


def test_un_ajuste_se_autoriza_una_sola_vez(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista)
    ajuste = ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")
    ajustes.autorizar(direccion, ajuste)

    with pytest.raises(ajustes.AjusteRechazado, match="no está por autorizar"):
        ajustes.autorizar(direccion, ajuste)

    assert libro.existencia(cemento) == D("9")


def test_el_ajuste_rechazado_no_cambia_nada_y_avisa_a_quien_lo_solicito(
    arboleda, almacenista, direccion
):
    from obras import avisos

    cemento = _con_existencia(arboleda, almacenista)
    ajuste = ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")

    ajustes.rechazar(direccion, ajuste, "Vuelve a contar")

    assert ajuste.estado == EstadoDeAjuste.RECHAZADO
    assert ajuste.motivo_de_rechazo == "Vuelve a contar"
    assert libro.existencia(cemento) == D("10")
    (recibido,) = avisos.bandeja(almacenista)
    assert "rechazó" in recibido.aviso.texto and "Vuelve a contar" in recibido.aviso.texto
    with pytest.raises(ajustes.AjusteRechazado):
        ajustes.autorizar(direccion, ajuste)


def test_rechazar_pide_motivo(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista)
    ajuste = ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")

    with pytest.raises(ajustes.AjusteRechazado, match="motivo"):
        ajustes.rechazar(direccion, ajuste, "  ")


def test_al_solicitarlo_avisa_a_quien_autoriza_ajustes_sin_montos(arboleda, almacenista, direccion):
    from obras import avisos

    cemento = _con_existencia(arboleda, almacenista, costo="98765.43")

    ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")

    (recibido,) = avisos.bandeja(direccion)
    texto = recibido.aviso.texto
    assert "ajuste" in texto and "Insumo MAT-CEM" in texto
    # Ni el costo ni el importe (2 × 98,765.43), con el formato que sea.
    assert "$" not in texto
    assert not muestra_monto(texto, D("98765.43")) and not muestra_monto(texto, D("197530.86"))
    assert list(avisos.bandeja(almacenista)) == []


def test_al_autorizarlo_queda_en_el_historial_y_avisa_a_quien_lo_solicito(
    arboleda, almacenista, direccion
):
    from cuentas.models import Cambio
    from obras import avisos

    cemento = _con_existencia(arboleda, almacenista)
    ajuste = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")

    ajustes.autorizar(direccion, ajuste)

    cambio = Cambio.objects.get(quien=direccion)
    assert "Autorizó el ajuste en menos de 2 ton de Insumo MAT-CEM" in cambio.descripcion
    assert cambio.detalle["importe"] == "8000.00"
    (recibido,) = avisos.bandeja(almacenista)
    assert "autorizó" in recibido.aviso.texto


@pytest.mark.parametrize("cantidad", ["0", "-1"])
def test_la_cantidad_del_ajuste_es_positiva(arboleda, almacenista, cantidad):
    cemento = _con_existencia(arboleda, almacenista)

    with pytest.raises(ajustes.AjusteRechazado, match="mayor que cero"):
        ajustes.solicitar(almacenista, cemento, D(cantidad), en_mas=True, motivo="merma")


def test_el_ajuste_en_menos_no_rebasa_la_existencia(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "10")

    with pytest.raises(ajustes.AjusteRechazado, match="hay 10 ton"):
        ajustes.solicitar(almacenista, cemento, D("11"), en_mas=False, motivo="robo")


def test_si_al_autorizar_ya_no_alcanza_la_existencia_no_se_autoriza(
    arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    ajuste = ajustes.solicitar(almacenista, cemento, D("8"), en_mas=False, motivo="robo")
    libro.registrar_salida(cemento, Cantidad(D("5")), origen=arboleda, quien=almacenista)

    with pytest.raises(libro.MovimientoRechazado, match="hay 5 ton"):
        ajustes.autorizar(direccion, ajuste)

    ajuste.refresh_from_db()
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR


def test_un_insumo_no_tiene_dos_ajustes_por_autorizar(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista)
    ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")

    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        ajustes.solicitar(almacenista, cemento, D("1"), en_mas=True, motivo="error_de_captura")


# Los avisos al autor de que se autorizó o rechazó su ajuste de inventario (#822): la liga, solo
# a quien abre Ajustes y conteos. Caso base: en Bosques Arboleda hay 10 bultos de cemento gris y
# 3 m3 de arena; el almacenista pide uno en menos de 1 bulto de cemento y almacenista-2, uno en
# menos de 1 m3 de arena (un insumo no tiene dos ajustes de inventario por autorizar).

CEMENTO_GRIS = {"clave": "MAT-CEM", "descripcion": "Cemento gris", "unidad": "bulto"}
ARENA = {"clave": "MAT-ARE", "descripcion": "Arena", "unidad": "m3"}


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def almacenista_2(arboleda):
    usuario = crear_usuario("almacenista-2")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def de_cemento_y_de_arena(arboleda, almacenista, almacenista_2):
    cemento = _con_existencia(arboleda, almacenista, "10", **CEMENTO_GRIS)
    arena = _con_existencia(arboleda, almacenista, "3", **ARENA)
    return (
        ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA),
        ajustes.solicitar(almacenista_2, arena, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA),
    )


def _liga(ajuste):
    return f"{reverse('almacen:ajustes', args=[ajuste.insumo.obra_id])}#ajuste-{ajuste.pk}"


def _textos(usuario):
    return [recibido.aviso.texto for recibido in avisos.bandeja(usuario)]


RESOLVER = {
    "autorizar": (ajustes.autorizar, "autorizó tu {}."),
    "rechazar": (
        lambda quien, ajuste: ajustes.rechazar(quien, ajuste, "No cuadra"),
        "rechazó tu {}: No cuadra",
    ),
}


@pytest.mark.parametrize("resolver", RESOLVER)
def test_el_ajuste_de_inventario_resuelto_llega_sin_liga_a_quien_ya_no_abre_ajustes_y_conteos(
    client, arboleda, admin, almacenista, almacenista_2, direccion, de_cemento_y_de_arena, resolver
):
    de_cemento, de_arena = de_cemento_y_de_arena
    le_cambian_el_rol(admin, almacenista, arboleda, "almacenista", Accion.VER_PAGOS)
    resolver_ajuste, texto = RESOLVER[resolver]

    for ajuste in (de_cemento, de_arena):
        resolver_ajuste(direccion, ajuste)

    assert _textos(almacenista) == [
        "direccion " + texto.format("ajuste en menos de 1 bulto de Cemento gris")
    ]
    assert enlaces_de_la_bandeja(almacenista) == [""]
    client.force_login(almacenista)
    assert client.get(_liga(de_cemento)).status_code == 403  # la liga que hoy le llegaba
    # Control: almacenista-2 sigue con su rol y recibe el suyo con la liga, que abre.
    assert _textos(almacenista_2) == [
        "direccion " + texto.format("ajuste en menos de 1 m3 de Arena")
    ]
    assert enlaces_de_la_bandeja(almacenista_2) == [_liga(de_arena)]
    client.force_login(almacenista_2)
    assert client.get(_liga(de_arena)).status_code == 200


@pytest.mark.parametrize("resolver", RESOLVER)
@pytest.mark.parametrize(
    "le_dejan, con_liga", [(Accion.VER_PAGOS, False), (Accion.VER_AJUSTES, True)]
)
def test_al_que_le_queda_un_rol_que_ve_los_ajustes_de_inventario_le_llega_con_liga(
    client,
    arboleda,
    admin,
    almacenista,
    direccion,
    de_cemento_y_de_arena,
    resolver,
    le_dejan,
    con_liga,
):
    de_cemento, _ = de_cemento_y_de_arena
    le_cambian_el_rol(admin, almacenista, arboleda, "almacenista", le_dejan)
    resolver_ajuste, _ = RESOLVER[resolver]

    resolver_ajuste(direccion, de_cemento)

    assert enlaces_de_la_bandeja(almacenista) == [_liga(de_cemento) if con_liga else ""]
    client.force_login(almacenista)
    assert client.get(_liga(de_cemento)).status_code == (200 if con_liga else 403)


@pytest.mark.parametrize("resolver", RESOLVER)
@pytest.mark.parametrize("le_quitan_los_ajustes", [True, False])
def test_quitarle_al_rol_los_ajustes_de_inventario_tiene_el_efecto_de_cambiarle_el_rol(
    arboleda,
    admin,
    almacenista,
    almacenista_2,
    direccion,
    de_cemento_y_de_arena,
    resolver,
    le_quitan_los_ajustes,
):
    resolver_ajuste, _ = RESOLVER[resolver]
    if le_quitan_los_ajustes:
        rol = Rol.objects.get(clave="almacenista")
        quitar = {str(Accion.VER_AJUSTES), str(Accion.SOLICITAR_AJUSTES)}
        cambiar_rol(
            admin, rol, nombre=rol.nombre, permisos=[p for p in rol.permisos if p not in quitar]
        )

    for ajuste in de_cemento_y_de_arena:
        resolver_ajuste(direccion, ajuste)

    for autor, ajuste in zip((almacenista, almacenista_2), de_cemento_y_de_arena, strict=True):
        assert enlaces_de_la_bandeja(autor) == ["" if le_quitan_los_ajustes else _liga(ajuste)]


def test_la_liga_se_decide_al_emitir_y_el_aviso_que_ya_llego_la_conserva(
    arboleda, admin, almacenista, direccion, de_cemento_y_de_arena
):
    de_1, _ = de_cemento_y_de_arena
    ajustes.autorizar(direccion, de_1)
    de_3 = ajustes.solicitar(
        almacenista, de_1.insumo, D("3"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    le_cambian_el_rol(admin, almacenista, arboleda, "almacenista", Accion.VER_PAGOS)

    assert enlaces_de_la_bandeja(almacenista) == [_liga(de_1)]  # el que ya llegó no cambia

    ajustes.autorizar(direccion, de_3)

    assert (
        _textos(almacenista)[0]
        == "direccion autorizó tu ajuste en menos de 3 bulto de Cemento gris."
    )
    assert enlaces_de_la_bandeja(almacenista) == ["", _liga(de_1)]


# El aviso a quienes autorizan ajustes de inventario (#823) pasa la pregunta de Ajustes y conteos:
# con los roles de serie, quien autoriza la abre y lo recibe con su liga, como hoy.


def test_el_ajuste_de_inventario_solicitado_llega_a_direccion_con_la_liga_a_ajustes_y_conteos(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10", **CEMENTO_GRIS)

    ajuste = ajustes.solicitar(
        almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )

    assert [(r.aviso.texto, r.aviso.enlace) for r in avisos.bandeja(direccion)] == [
        (
            "almacenista solicitó un ajuste en menos de 1 bulto de Cemento gris (merma).",
            _liga(ajuste),
        )
    ]
    client.force_login(direccion)
    assert client.get(_liga(ajuste)).status_code == 200


def test_el_ajuste_de_inventario_solicitado_liga_a_quien_solo_los_autoriza(
    client, arboleda, admin, almacenista
):
    """La pregunta es la de Ajustes y conteos y no la del almacén: dirección abre las dos y no
    las distingue; un rol a la medida que solo autoriza ajustes de inventario abre la primera y
    no la otra."""
    autoriza = con_rol(admin, crear_usuario("autoriza"), arboleda, Accion.AUTORIZAR_AJUSTES)
    cemento = _con_existencia(arboleda, almacenista, "10", **CEMENTO_GRIS)

    ajuste = ajustes.solicitar(
        almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )

    assert [(r.aviso.texto, r.aviso.enlace) for r in avisos.bandeja(autoriza)] == [
        (
            "almacenista solicitó un ajuste en menos de 1 bulto de Cemento gris (merma).",
            _liga(ajuste),
        )
    ]
    client.force_login(autoriza)
    assert client.get(_liga(ajuste)).status_code == 200
    assert client.get(reverse("almacen:existencias", args=[arboleda.pk])).status_code == 403


def test_el_ajuste_en_menos_de_60_piezas_se_lleva_los_10_m2(arboleda, almacenista, direccion):
    """60 PZA de 0.1666666667 M2 son 10.000000002 M2: el ajuste se decide al solicitarse y
    guarda lo que va a mover, los 10 M2. 61 PZA de verdad rebasan."""
    piso = _insumo(arboleda, "MAT-PIS", "M2")
    libro.registrar_entrada(
        piso, Cantidad(D("10")), costo_unitario=D("300"), origen=arboleda, quien=almacenista
    )
    pza = unidades.definir(almacenista, piso, "PZA", D("0.1666666667"))

    def en_menos(piezas):
        return ajustes.solicitar(
            almacenista, piso, D(piezas), en_mas=False, motivo=MotivoDeAjuste.MERMA, unidad=pza
        )

    with pytest.raises(ajustes.AjusteRechazado) as rechazo:
        en_menos("61")
    ajuste = en_menos("60")
    ajustes.autorizar(direccion, ajuste)

    assert str(rechazo.value) == "El ajuste en menos no puede rebasar la existencia: hay 10 M2."
    assert (ajuste.cantidad, ajuste.cantidad_en_opus) == (D("60"), D("10"))
    assert _ultimo(piso).saldo == D("0")


@pytest.mark.parametrize(
    "de_mas", ["9000000000", "5000000000.0001"], ids=["9-ton", "redondeado-da-la-existencia"]
)
def test_con_un_factor_minimo_el_ajuste_en_menos_no_rebasa_la_existencia(
    arboleda, almacenista, de_mas
):
    """«1 mg = 0.000000001 TON», un error de dedo: con 5 TON, 9,000,000,000 mg son 9 TON y se
    rechazan; no queda solicitado. También 5,000,000,000.0001 mg, que HALF_UP a diez decimales
    dan los 5 TON justos, pero difieren de la existencia en 0.0001 mg, el tope o más. Control:
    5,000,000,000 mg se solicitan, por los 5 TON."""
    varilla = _con_existencia(arboleda, almacenista, "5", clave="MAT-VAR", unidad="TON")
    mg = unidades.definir(almacenista, varilla, "mg", D("0.000000001"))

    def en_menos(miligramos):
        return ajustes.solicitar(
            almacenista,
            varilla,
            D(miligramos),
            en_mas=False,
            motivo=MotivoDeAjuste.MERMA,
            unidad=mg,
        )

    with pytest.raises(ajustes.AjusteRechazado) as rechazo:
        en_menos(de_mas)
    assert str(rechazo.value) == "El ajuste en menos no puede rebasar la existencia: hay 5 TON."
    assert not Ajuste.objects.filter(insumo=varilla).exists()
    ajuste = en_menos("5000000000")

    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR
    assert (ajuste.cantidad, ajuste.cantidad_en_opus) == (D("5000000000"), D("5"))


@pytest.mark.parametrize("saldo", ["0", "0.0000000001"], ids=["en-cero", "con-un-residuo"])
def test_sin_existencia_un_ajuste_en_menos_de_menos_del_tope_tambien_la_rebasa(
    arboleda, almacenista, saldo
):
    """Cemento sin existencia (el saldo se lee 0) y «1 kilo = 0.02 bulto»: un ajuste en menos de
    0.00004 kilo son 0.0000008 bulto. No llegan a 0.00005 kilo, pero no hay existencia que cubrir:
    se rechaza y no queda solicitado (quedaba por 0 bulto, y no se podía autorizar). Control: el
    mismo ajuste en más sí se solicita, por 0.0000008 bulto."""
    cemento = _con_existencia(arboleda, almacenista, "15", unidad="bulto")
    libro.registrar_salida(
        cemento, Cantidad(D("15") - D(saldo)), origen=arboleda, quien=almacenista
    )
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.02"))
    assert libro.existencia(cemento) == 0

    def ajuste(*, en_mas):
        return ajustes.solicitar(
            almacenista,
            cemento,
            D("0.00004"),
            en_mas=en_mas,
            motivo=MotivoDeAjuste.MERMA,
            unidad=kilo,
        )

    with pytest.raises(ajustes.AjusteRechazado) as rechazo:
        ajuste(en_mas=False)
    assert str(rechazo.value) == "El ajuste en menos no puede rebasar la existencia: hay 0 bulto."
    assert not Ajuste.objects.filter(insumo=cemento).exists()
    en_mas = ajuste(en_mas=True)

    assert (en_mas.cantidad, en_mas.cantidad_en_opus) == (D("0.00004"), D("0.0000008"))
