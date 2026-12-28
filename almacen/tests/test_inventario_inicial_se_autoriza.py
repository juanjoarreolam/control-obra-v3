"""El inventario inicial queda por autorizar, como el conteo físico: es una sola autorización por
obra. Sin diferencias se cierra solo. Al autorizarse fija las existencias: el faltante es consumo
previo al conteo y el sobrante entra al precio de las compras previas o al costo de Opus; su fecha
es la de la autorización. Uno rechazado no cuenta como el de la obra y se puede abrir otro.

El precio de las compras previas lo da `compras` (arriba): aquí se sustituye con
`precios_previos`.
"""

from decimal import Decimal as D

import pytest
from django.template.defaultfilters import date
from django.urls import reverse
from django.utils import timezone

from almacen import ajustes, conteos, libro
from almacen.models import (
    Ajuste,
    EstadoDeAjuste,
    EstadoDeConteo,
    MotivoDeAjuste,
    Movimiento,
    ParteDeAjuste,
)
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from config import pendientes
from cuentas.acciones import Accion
from cuentas.models import Cambio
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, avisos_de, con_rol, crear_obra, crear_usuario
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


@pytest.fixture
def precios_previos():
    """Doble del precio de las compras previas por insumo ({pk del insumo: precio})."""
    precios = {}
    anterior = conteos.registrar_precios_previos(lambda obra: precios)
    yield precios
    conteos.registrar_precios_previos(anterior)


def _existencias(client, usuario, obra) -> str:
    client.force_login(usuario)
    return client.get(reverse("almacen:existencias", args=[obra.pk])).content.decode()


def _enviado(almacenista, obra, cantidades: dict):
    """El inventario inicial de `obra`, con lo contado de cada insumo, ya terminado."""
    conteo = conteos.crear_inventario_inicial(almacenista, obra)
    for insumo, cantidad in cantidades.items():
        if not conteo.renglones.filter(insumo=insumo).exists():
            conteos.agregar(conteo.creado_por, conteo, insumo)
        conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=insumo), D(cantidad))
    conteos.terminar(almacenista, conteo)
    return conteo


def _consumo_previo(obra) -> D:
    """El consumo previo al conteo (el faltante del inventario inicial) que suma el reporte de
    costo de la obra."""
    return libro.consumo(obra).get((None, None), D(0))


def test_contado_en_cero_espera_autorizacion_y_al_autorizarse_es_consumo_previo(
    arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")

    conteo = _enviado(almacenista, arboleda, {cemento: "0"})

    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("50")
    assert not libro.de_los_origenes(list(conteo.ajustes.all())).exists()
    assert _consumo_previo(arboleda) == 0
    ((aviso, enlace),) = avisos_de(direccion)
    assert aviso.startswith(f"{almacenista} envió un inventario inicial del ")
    assert enlace == reverse("almacen:conteo", args=[conteo.pk])

    conteos.autorizar(direccion, conteo)

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.AUTORIZADO
    assert conteo.ajustes.get().estado == EstadoDeAjuste.AUTORIZADO
    assert libro.existencia(cemento) == D("0")
    assert _consumo_previo(arboleda) == D("205000.00")
    cambio = Cambio.objects.get(quien=direccion)
    assert cambio.descripcion == f"Autorizó el {conteo} de {arboleda} (1 diferencia)."
    assert cambio.detalle["importe"] == "-205000.00"


def test_rechazado_no_cuenta_como_el_de_la_obra_y_se_abre_otro(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteo = _enviado(almacenista, arboleda, {cemento: "0"})

    conteos.rechazar(direccion, conteo, "Faltó contar la bodega 2")

    assert libro.existencia(cemento) == D("50")
    assert avisos_de(almacenista)[0][0] == (
        f"{direccion} rechazó el {conteo}: Faltó contar la bodega 2"
    )
    assert conteos.inventario_inicial(arboleda) is None
    pantalla = _existencias(client, almacenista, arboleda)
    assert "Hacer el inventario inicial" in elemento(pantalla, "[data-abrir-inventario]")
    assert "Seguir el inventario inicial" not in pantalla
    otro = conteos.crear_inventario_inicial(almacenista, arboleda)
    assert otro.inicial and otro.pk != conteo.pk
    assert conteos.inventario_inicial(arboleda) == otro


def test_con_uno_autorizado_no_se_abre_otro(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteos.autorizar(direccion, _enviado(almacenista, arboleda, {cemento: "0"}))

    with pytest.raises(conteos.ConteoRechazado, match="ya tiene su inventario inicial"):
        conteos.crear_inventario_inicial(almacenista, arboleda)


def _cerrado_antes_del_cambio(almacenista, obra, cantidades: dict):
    """Un inventario inicial cerrado como se cerraban antes de que se autorizaran: el conteo
    «cerrado» y sus ajustes «aplicado», con el sobrante al precio de las compras previas, y la parte
    de su obra que les puso la migración 0028."""
    conteo = conteos.crear_inventario_inicial(almacenista, obra)
    for insumo, cantidad in cantidades.items():
        if not conteo.renglones.filter(insumo=insumo).exists():
            conteos.agregar(conteo.creado_por, conteo, insumo)
        conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=insumo), D(cantidad))
    renglones = conteos._con_diferencia(conteo)
    costo = conteos._precio_de_sobrante(obra)
    with libro.unidad_de_trabajo([r.insumo for r in renglones]) as trabajo:
        for ajuste in conteos._armar_ajustes(trabajo, almacenista, conteo, renglones):
            movido = ajustes.aplicar(almacenista, ajuste, costo_de_sobrante=costo)
            ParteDeAjuste.objects.create(
                ajuste=ajuste,
                obra=obra,
                cantidad=movido.cantidad,
                importe=movido.cantidad * movido.costo_unitario,
            )
            ajustes.resolver(almacenista, ajuste, EstadoDeAjuste.APLICADO)
    conteos._cerrar(almacenista, conteo)
    return conteo


def test_uno_cerrado_antes_del_cambio_sigue_siendo_el_de_la_obra(
    client, arboleda, almacenista, precios_previos
):
    arena = _insumo(arboleda, "MAT-ARE", unidad="m3")
    precios_previos[arena.pk] = D("300")
    conteo = _cerrado_antes_del_cambio(almacenista, arboleda, {arena: "4"})

    assert conteos.inventario_inicial(arboleda) == conteo
    pantalla = _existencias(client, almacenista, arboleda)
    hecho = texto(elemento(pantalla, "[data-inventario-hecho]"))
    assert (
        f"Inventario inicial del {date(timezone.localtime(conteo.resuelto_en), 'j M Y')}" in hecho
    )
    assert "Hacer el inventario inicial" not in pantalla
    (sobrante,) = conteos.sobrante_del_inventario_inicial(arboleda).values()
    assert sobrante.importe == D("1200")
    with pytest.raises(conteos.ConteoRechazado, match="ya tiene su inventario inicial"):
        conteos.crear_inventario_inicial(almacenista, arboleda)


def test_el_sobrante_por_autorizar_se_valua_al_precio_de_las_compras_previas(
    client, arboleda, almacenista, direccion, precios_previos
):
    arena = _con_existencia(arboleda, almacenista, "10", "70", clave="MAT-ARE", unidad="m3")
    arena.costo = D("80")
    arena.save()
    precios_previos[arena.pk] = D("90")

    conteo = _enviado(almacenista, arboleda, {arena: "12"})

    (ajuste,) = conteo.ajustes.all()
    assert conteos.importes(conteo).por_ajuste[ajuste.pk] == D("180.00")
    client.force_login(direccion)
    pantalla = client.get(reverse("almacen:conteo", args=[conteo.pk])).content.decode()
    assert "$180.00" in elemento(pantalla, f"#insumo-{arena.pk}")
    client.force_login(almacenista)
    assert not muestra_monto(client.get(reverse("almacen:conteo", args=[conteo.pk])), D("180"))

    conteos.autorizar(direccion, conteo)

    (entrada,) = libro.del_origen(ajuste)
    assert (entrada.cantidad, entrada.costo_unitario) == (D("2"), D("90"))


def test_el_sobrante_sin_compras_previas_se_valua_al_costo_de_opus(
    arboleda, almacenista, precios_previos
):
    arena = _con_existencia(arboleda, almacenista, "10", "70", clave="MAT-ARE", unidad="m3")
    arena.costo = D("80")
    arena.save()

    conteo = _enviado(almacenista, arboleda, {arena: "12"})

    assert conteos.importes(conteo).neto == D("160.00")


def test_sin_diferencias_se_cierra_solo_sin_aviso(client, arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")

    conteo = _enviado(almacenista, arboleda, {cemento: "50"})

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.CERRADO
    assert not conteo.ajustes.exists()
    assert avisos_de(direccion) == []
    assert conteos.inventario_inicial(arboleda) == conteo
    pantalla = _existencias(client, almacenista, arboleda)
    hecho = texto(elemento(pantalla, "[data-inventario-hecho]"))
    assert (
        f"Inventario inicial del {date(timezone.localtime(conteo.resuelto_en), 'j M Y')}" in hecho
    )
    assert "Hacer el inventario inicial" not in pantalla


def test_lo_que_sale_mientras_espera_se_descuenta_aparte(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteo = _enviado(almacenista, arboleda, {cemento: "40"})
    libro.registrar_salida(cemento, Cantidad(D("5")), origen=arboleda, quien=almacenista)

    conteos.autorizar(direccion, conteo)

    assert libro.existencia(cemento) == D("35")


def test_si_ya_no_alcanza_no_se_autoriza_nada_y_la_pantalla_dice_cuanto_hay(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    arena = _con_existencia(arboleda, almacenista, "6", "300", clave="MAT-ARE", unidad="m3")
    conteo = _enviado(almacenista, arboleda, {cemento: "40", arena: "8"})
    libro.registrar_salida(cemento, Cantidad(D("45")), origen=arboleda, quien=almacenista)
    client.force_login(direccion)

    respuesta = client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]), follow=True)

    assert mensajes(respuesta.content.decode()) == [
        "Insumo MAT-CEM: Sale más de la existencia: hay 5 bulto."
    ]
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert (libro.existencia(cemento), libro.existencia(arena)) == (D("5"), D("6"))
    assert not libro.de_los_origenes(list(conteo.ajustes.all())).exists()


def test_mientras_espera_no_se_abre_otro_conteo_ni_se_ajusta_lo_contado(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    arena = _con_existencia(arboleda, almacenista, "6", "300", clave="MAT-ARE", unidad="m3")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.quitar(conteo.creado_por, conteo.renglones.get(insumo=arena))
    conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=cemento), D("40"))
    conteos.terminar(almacenista, conteo)

    with pytest.raises(conteos.ConteoRechazado, match="inventario inicial por autorizar"):
        conteos.crear(almacenista, arboleda)
    with pytest.raises(conteos.ConteoRechazado, match="inventario inicial por autorizar"):
        conteos.crear_inventario_inicial(almacenista, arboleda)
    with pytest.raises(ajustes.AjusteRechazado):
        ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA)
    # Control: el insumo que no está en el conteo sí se ajusta.
    ajuste = ajustes.solicitar(
        almacenista, arena, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR


def test_quien_solo_autoriza_ajustes_lo_autoriza_desde_el_aviso_y_regresa_a_ajustes(
    client, arboleda, almacenista, direccion
):
    admin = crear_usuario("admin-q8", es_administrador=True)
    autoriza = con_rol(admin, crear_usuario("autoriza"), arboleda, Accion.AUTORIZAR_AJUSTES)
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteo = _enviado(almacenista, arboleda, {cemento: "0"})
    ((_, enlace),) = avisos_de(autoriza)
    client.force_login(autoriza)

    pantalla = client.get(enlace)
    respuesta = client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]), follow=True)

    assert pantalla.status_code == 200
    ajustes_de_la_obra = reverse("almacen:ajustes", args=[arboleda.pk])
    assert f'href="{ajustes_de_la_obra}"' in elemento(pantalla.content.decode(), "[data-volver]")
    assert respuesta.status_code == 200
    assert f'href="{ajustes_de_la_obra}"' in elemento(respuesta.content.decode(), "[data-volver]")
    assert client.get(ajustes_de_la_obra).status_code == 200
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.AUTORIZADO
    # Control: quien abre el almacén regresa a Existencias.
    client.force_login(direccion)
    existencias = reverse("almacen:existencias", args=[arboleda.pk])
    assert f'href="{existencias}"' in elemento(client.get(enlace).content.decode(), "[data-volver]")


def test_autorizarlo_dos_veces_mueve_una_sola_vez(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteo = _enviado(almacenista, arboleda, {cemento: "0"})
    conteos.autorizar(direccion, conteo)

    with pytest.raises(conteos.ConteoRechazado, match="no está por autorizar"):
        conteos.autorizar(direccion, conteo)

    assert Movimiento.objects.filter(origen_id__in=conteo.ajustes.values("pk")).count() == 1
    assert Ajuste.objects.filter(conteo=conteo).count() == 1


def test_existencias_dice_que_espera_autorizacion_sin_ofrecer_seguirlo(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteo = _enviado(almacenista, arboleda, {cemento: "0"})

    client.force_login(almacenista)
    html = client.get(reverse("almacen:existencias", args=[arboleda.pk])).content.decode()

    linea = elemento(html, "[data-inventario-inicial]")
    assert "El inventario inicial espera autorización" in linea
    assert f'href="{reverse("almacen:conteo", args=[conteo.pk])}"' in linea
    assert reverse("almacen:inventario_inicial", args=[arboleda.pk]) not in html
    assert "Seguir el inventario inicial" not in html


def test_el_boton_de_abrir_lleva_al_que_espera_autorizacion(client, arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteo = _enviado(almacenista, arboleda, {cemento: "0"})
    client.force_login(almacenista)

    respuesta = client.post(reverse("almacen:inventario_inicial", args=[arboleda.pk]))

    assert respuesta.url == reverse("almacen:conteo", args=[conteo.pk])


def test_en_pendientes_es_inventario_inicial_por_autorizar(arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    _enviado(almacenista, arboleda, {cemento: "0"})
    fisico_en = crear_obra("Alameda")
    asignar(almacenista, "almacenista", fisico_en)
    asignar(direccion, "direccion", fisico_en)
    otro = _con_existencia(fisico_en, almacenista, "5", "100")
    fisico = conteos.crear(almacenista, fisico_en, todos=True)
    conteos.contar(fisico.creado_por, fisico.renglones.get(insumo=otro), D("4"))
    conteos.terminar(almacenista, fisico)

    ques = {p.obra.nombre: p.que for p in pendientes.de(direccion) if "autorizar" in p.que}

    assert ques == {
        arboleda.nombre: "Inventario inicial por autorizar",
        "Alameda": "Conteo por autorizar",
    }


def test_la_pantalla_lo_envia_a_autorizar_y_lo_autoriza_direccion(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "50", "4100", unidad="bulto")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    url = reverse("almacen:conteo", args=[conteo.pk])
    client.force_login(almacenista)

    captura = client.get(url).content.decode()
    enviado = client.post(
        url,
        {f"c-{conteo.renglones.get().pk}": "0", "accion": "terminar"},
        follow=True,
    )
    client.force_login(direccion)
    por_autorizar = client.get(url).content.decode()

    assert "Enviar a autorizar" in elemento(captura, "[data-terminar]")
    assert [str(m) for m in enviado.context["messages"]] == [
        "Se envió el inventario inicial. Falta que lo autoricen."
    ]
    assert "Autorizar el inventario inicial" in elemento(por_autorizar, "[data-autorizar-conteo]")
    assert "Rechazar el inventario inicial" in elemento(por_autorizar, "#rechazar-conteo")
    assert "Envió" in elemento(por_autorizar, "[data-firmas]")
    assert "Cerró" not in elemento(por_autorizar, "[data-firmas]")
    client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]))
    autorizado = client.get(url).content.decode()
    assert "Autorizó" in elemento(autorizado, "[data-firmas]")
    assert "Cerró" not in elemento(autorizado, "[data-firmas]")
    assert libro.existencia(cemento) == 0
