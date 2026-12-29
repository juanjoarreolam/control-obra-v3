"""Cada pantalla de un registro marca la liga que nombran sus migas y abre su módulo (spec #819,
H1): en el menú (`#menu`) y en la barra de abajo, que son las mismas ligas.

La obra es Bosques Arboleda con los registros de `de_todo` y lo que el ticket suma (una
recepción, una salida, una compra previa, un artículo de la bolsa y un borrador del residente que
pide motivo al enviarse). Se arma una sola vez para el archivo, el martes 20/10/2026, dentro de
una transacción que se deshace al final. «Marcada» es la liga con `aria-current` en `#menu`;
«abierto», el `<details>` del módulo con `open`.

Los casos que necesitan otra obra (el saldo inicial abierto y «Generar de nuevo», que no caben
en la misma, spec E6) arman la suya con otro nombre y otros usuarios.
"""

import datetime
import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
import time_machine
from django.db import transaction
from django.test import override_settings
from django.urls import reverse

import archivos
from almacen import almacenes, conteos, salidas
from almacen.models import Traspaso
from archivos.memoria import EnMemoria
from avance import saldo_inicial
from cobro import borradores
from cobro import contratos as contratos_con_el_cliente
from cobro.tests.utiles import a_mano, emitir
from cobro.tests.utiles import contrato as contrato_con_el_cliente
from compras import bolsa, empresas, requisiciones
from compras.models import CompraPrevia, Cotizacion, EstadoDePedido, Pedido, Requisicion
from compras.tests.utiles import arboleda
from config.tests.menu import (
    abierto,
    destinos_marcados,
    marcadas,
    obra_de_la_barra,
    obra_del_menu,
)
from config.tests.utiles import (
    compra_previa_de_cemento,
    contrato_por_autorizar,
    control_de_obra,
    de_todo,
    recepcion_con_foto,
)
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from programa.tests.utiles import programar, semana
from subcontratos import contratos as subcontratos
from subcontratos import estimaciones as estimaciones_de_subcontrato
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Hoy es el martes 20/10/2026 a las 9 h en México: la semana en curso es la del 19/10.
_MARTES = datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC)


@dataclass
class Mundo:
    g: object
    alameda: object
    real_de_minas: object
    almacenista: object  # en Bosques Arboleda y en Alameda
    almacen_bg: object  # solo en Bosques Arboleda
    contabilidad: object
    recursos_humanos: object
    admin: object
    emitido: Pedido
    recepcion: object
    salida: object
    previa: CompraPrevia
    cotizacion: Cotizacion
    articulo: object  # B-1, los guantes de carnaza
    enviada: Requisicion  # del residente
    borrador: Requisicion  # del residente: pide motivo al enviarse
    traspaso: Traspaso  # de Bosques Arboleda a Alameda, en tránsito
    conteo: object  # físico, en captura
    inventario_inicial: object  # el de Alameda, en captura
    con_contratista: object
    de_subcontrato: object  # su estimación enviada
    del_cliente: object
    banqueta: object  # su único concepto, que se estima a mano
    emitida: object
    siguiente: object  # el borrador de la estimación siguiente

    @property
    def control(self):
        return control_de_obra(self.g)

    @property
    def lote(self):
        """Entrega de Edificio 1."""
        return self.g.muros(1).lote


@pytest.fixture(scope="module")
def mundo(django_db_setup, django_db_blocker):
    memoria = EnMemoria()
    with django_db_blocker.unblock():
        anterior = archivos.usar(memoria)
        try:
            with (
                override_settings(PASSWORD_HASHERS=_HASHER_RAPIDO),
                time_machine.travel(_MARTES, tick=False),
                transaction.atomic(),
            ):
                yield _armar(memoria)
                transaction.set_rollback(True)
        finally:
            archivos.usar(anterior)


def _armar(memoria) -> Mundo:
    admin = crear_administrador()
    g = arboleda()
    robledo = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    alameda = de_todo(g, robledo, almacenista, contabilidad, memoria)
    real_de_minas = crear_obra("Real de Minas")
    asignar(g.residente, "residente", real_de_minas)
    almacen_bg = crear_usuario("almacen-bg")
    asignar(almacen_bg, "almacenista", g.obra)
    recursos_humanos = crear_usuario("recursos-humanos")
    asignar(recursos_humanos, "recursos-humanos", g.obra)

    cemento = g.insumo("MAT-CEM")
    emitido = Pedido.objects.get(obra=g.obra, estado=EstadoDePedido.EMITIDO)
    recepcion = recepcion_con_foto(memoria, almacenista, emitido)
    salida = salidas.registrar(almacenista, cemento, g.muros(1), D("1"), recibe="Juan Pérez")
    previa = compra_previa_de_cemento(g)
    articulo = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))

    # Muros pide 4 bultos por lote: el borrador lleva 3 en el Edificio 2 sin rebasar; después
    # otro-residente envía 2 y se lleva el saldo, así que al enviarlo pide motivo.
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("3"))
    del_otro = Requisicion.objects.get(pedida_por__username="otro-residente")
    requisiciones.agregar(del_otro, [g.muros(2)], cemento, D("2"))
    requisiciones.enviar(del_otro.pedida_por, del_otro)

    control = control_de_obra(g)
    del_cliente = contrato_con_el_cliente(g.obra, quien=control)
    contratos_con_el_cliente.agregar_lotes(del_cliente, vigente.lotes(g.presupuesto))
    banqueta = a_mano(del_cliente, control)
    emitida = borradores.crear(control, del_cliente)
    borradores.a_mano(emitida, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    emitir(emitida, control)
    siguiente = borradores.crear(control, del_cliente)

    con_contratista = contrato_por_autorizar(g, control, posicion="Cimentación", edificios=(1,))
    subcontratos.autorizar(g.direccion, con_contratista)
    capturar_con_foto(memoria, g.residente, g.obra, [g.cimentacion(1)], 100)
    hoy = _MARTES.date()
    estimaciones_de_subcontrato.cambiar_periodo(
        con_contratista.creado_por, con_contratista, inicio=hoy, fin=hoy
    )
    de_subcontrato = estimaciones_de_subcontrato.enviar(control, con_contratista)

    return Mundo(
        g=g,
        alameda=alameda,
        real_de_minas=real_de_minas,
        almacenista=almacenista,
        almacen_bg=almacen_bg,
        contabilidad=contabilidad,
        recursos_humanos=recursos_humanos,
        admin=admin,
        emitido=emitido,
        recepcion=recepcion,
        salida=salida,
        previa=previa,
        cotizacion=Cotizacion.objects.filter(obra=g.obra).first(),
        articulo=articulo,
        enviada=Requisicion.objects.filter(pedida_por=g.residente, obra=g.obra)
        .exclude(pk=borrador.pk)
        .first(),
        borrador=borrador,
        traspaso=Traspaso.objects.get(origen=almacenes.de(g.obra), destino=almacenes.de(alameda)),
        conteo=conteos.crear(almacenista, g.obra),
        inventario_inicial=conteos.crear_inventario_inicial(almacenista, alameda),
        con_contratista=con_contratista,
        de_subcontrato=de_subcontrato,
        del_cliente=del_cliente,
        banqueta=banqueta,
        emitida=emitida,
        siguiente=siguiente,
    )


def _pantalla(client, usuario, url: str) -> str:
    client.force_login(usuario)
    respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.text


def _menu(html: str) -> str:
    return elemento(html, "#menu")


def _barra(html: str) -> str:
    return elemento(html, "[data-navegacion-inferior]")


def _modulo(menu: str, titulo: str) -> str:
    return elemento(menu, f'[data-modulo="{titulo}"]')


def _textos(html: str) -> list[str]:
    """Cómo se lee cada liga de `html`."""
    return [texto(liga) for liga in re.findall(r"<a\b[^>]*>.*?</a>", html, re.DOTALL)]


# En Compras.


def test_el_pedido_marca_pedidos_y_abre_compras(client, mundo):
    menu = _menu(
        _pantalla(client, mundo.g.compras, reverse("compras:pedido", args=[mundo.emitido.pk]))
    )

    compras = _modulo(menu, "Compras")
    assert marcadas(menu) == ["Pedidos"]
    assert abierto(compras)
    # «Cotizaciones» abre con la misma regla y está en el mismo módulo, sin marca.
    assert "Cotizaciones" in _textos(compras)


def test_ligar_facturas_al_pedido_lleva_a_general_facturas(client, mundo):
    """Desde el ticket #161, la dirección de «Ligar facturas al pedido» (spec #129) lleva a la
    pestaña «Pedidos por facturar» con el pedido elegido: el menú marca Facturas (con su cuenta),
    no Pedidos."""
    url = reverse("compras:ligar_facturas", args=[mundo.emitido.pk])
    client.force_login(mundo.g.compras)

    respuesta = client.get(url, follow=True)

    assert [codigo for _, codigo in respuesta.redirect_chain] == [302]
    assert respuesta.status_code == 200
    menu = _menu(respuesta.text)
    assert [m.split()[0] for m in marcadas(menu)] == ["Facturas"]
    assert "Pedidos" not in marcadas(menu)


@pytest.mark.parametrize("pantalla", ["cotizacion", "comparativo_del_cemento", "comparativo_de_b1"])
def test_la_cotizacion_y_los_comparativos_marcan_cotizaciones(client, mundo, pantalla):
    url = {
        "cotizacion": reverse("compras:cotizacion", args=[mundo.cotizacion.pk]),
        "comparativo_del_cemento": reverse(
            "compras:comparativo_de_insumo", args=[mundo.g.insumo("MAT-CEM").pk]
        ),
        "comparativo_de_b1": reverse("compras:comparativo_de_articulo", args=[mundo.articulo.pk]),
    }[pantalla]

    menu = _menu(_pantalla(client, mundo.g.compras, url))

    assert marcadas(menu) == ["Cotizaciones"]
    assert abierto(_modulo(menu, "Compras"))
    assert "Pedidos" in _textos(_modulo(menu, "Compras"))


def test_la_compra_previa_marca_compras_previas(client, mundo):
    url = reverse("compras:compra_previa", args=[mundo.previa.pk])

    menu = _menu(_pantalla(client, mundo.g.compras, url))

    assert marcadas(menu) == ["Compras previas"]
    assert abierto(_modulo(menu, "Compras"))
    assert "Cotizaciones" in _textos(_modulo(menu, "Compras"))


def test_los_pagos_del_pedido_marcan_pagos(client, mundo):
    """Sus migas vuelven a Pagos, de General (spec #35): marcan esa liga, no la de Compras."""
    url = reverse("compras:pagos_del_pedido", args=[mundo.emitido.pk])

    menu = _menu(_pantalla(client, mundo.contabilidad, url))

    assert marcadas(menu) == ["Pagos"]
    assert abierto(_modulo(menu, "General"))
    assert "Cuadre de los pedidos" in _textos(_modulo(menu, "Compras"))


@pytest.mark.parametrize("ruta", ["requisicion", "agregar", "agregar_por_insumo"])
def test_la_requisicion_y_sus_pasos_marcan_requisiciones_y_su_atajo(client, mundo, ruta):
    requisicion = mundo.enviada if ruta == "requisicion" else mundo.borrador

    html = _pantalla(client, mundo.g.residente, reverse(f"compras:{ruta}", args=[requisicion.pk]))

    assert marcadas(_menu(html)) == ["Requisiciones"]
    assert abierto(_modulo(_menu(html), "Compras"))
    assert marcadas(_barra(html)) == ["Requis."]
    assert "Bolsa" in _textos(_barra(html))  # el otro atajo, sin marca


def _enviar_el_borrador(client, mundo):
    client.force_login(mundo.g.residente)
    respuesta = client.post(reverse("compras:enviar", args=[mundo.borrador.pk]))
    assert respuesta.status_code == 200
    assert "compras/motivos.html" in [t.name for t in respuesta.templates]  # «Antes de enviar»
    return respuesta.text


def test_antes_de_enviar_marca_requisiciones_y_su_atajo(client, mundo):
    html = _enviar_el_borrador(client, mundo)

    assert marcadas(_menu(html)) == ["Requisiciones"]
    assert abierto(_modulo(_menu(html), "Compras"))
    assert marcadas(_barra(html)) == ["Requis."]
    assert "Bolsa" in _textos(_barra(html))


def test_antes_de_enviar_dice_su_obra_con_la_sesion_en_otra(client, mundo):
    client.force_login(mundo.g.residente)
    casa = reverse("obras:obra", args=[mundo.real_de_minas.pk])
    assert client.get(casa).status_code == 200  # la sesión queda en Real de Minas

    html = _enviar_el_borrador(client, mundo)

    assert obra_del_menu(html) == "Bosques Arboleda"
    assert obra_de_la_barra(html) == "Bosques Arboleda"
    requisiciones_de_arboleda = reverse("compras:requisiciones", args=[mundo.g.obra.pk])
    assert destinos_marcados(_menu(html)) == [requisiciones_de_arboleda]


def test_la_lista_de_pedidos_marca_pedidos_y_la_casa_ninguna(client, mundo):
    lista = _menu(
        _pantalla(client, mundo.g.compras, reverse("compras:pedidos", args=[mundo.g.obra.pk]))
    )
    casa = _menu(_pantalla(client, mundo.g.compras, reverse("obras:obra", args=[mundo.g.obra.pk])))

    assert marcadas(lista) == ["Pedidos"]
    assert abierto(_modulo(lista, "Compras"))
    # En la casa solo sale marcada la obra, que no es liga de ningún módulo.
    assert marcadas(casa) == ["Bosques Arboleda"]
    plegables = [m for m in elementos(casa, "[data-modulo]") if m.startswith("<details")]
    assert len(plegables) > 1  # control: hay módulos que abrir
    assert not any(abierto(m) for m in plegables)


# En Almacén.


@pytest.mark.parametrize("ruta", ["recibir", "recepcion"])
def test_recibir_y_la_recepcion_marcan_recepciones_y_su_atajo(client, mundo, ruta):
    pk = mundo.emitido.pk if ruta == "recibir" else mundo.recepcion.pk

    html = _pantalla(client, mundo.almacenista, reverse(f"compras:{ruta}", args=[pk]))

    menu = _menu(html)
    assert marcadas(menu) == ["Recepciones"]
    assert abierto(_modulo(menu, "Almacén"))
    assert not abierto(_modulo(menu, "Compras"))
    assert "Pedidos" in _textos(_modulo(menu, "Compras"))  # sí la ve, sin marca
    assert marcadas(_barra(html)) == ["Recibir"]
    assert "Salidas" in _textos(_barra(html))


@pytest.mark.parametrize("ruta", ["devolver", "entregas_directas"])
def test_devolver_y_las_entregas_directas_marcan_recepciones(client, mundo, ruta):
    pk = mundo.recepcion.pk if ruta == "devolver" else mundo.g.obra.pk

    menu = _menu(_pantalla(client, mundo.almacenista, reverse(f"compras:{ruta}", args=[pk])))

    assert marcadas(menu) == ["Recepciones"]
    assert abierto(_modulo(menu, "Almacén"))


def test_la_salida_marca_salidas_y_su_atajo(client, mundo):
    html = _pantalla(client, mundo.almacenista, reverse("almacen:salida", args=[mundo.salida.pk]))

    assert marcadas(_menu(html)) == ["Salidas"]
    assert abierto(_modulo(_menu(html), "Almacén"))
    assert marcadas(_barra(html)) == ["Salidas"]
    assert "Recibir" in _textos(_barra(html))


def test_el_traspaso_marca_traspasos_de_la_obra_que_se_ve(client, mundo):
    traspaso = reverse("almacen:traspaso", args=[mundo.traspaso.pk])
    recibir = reverse("almacen:recibir_traspaso", args=[mundo.traspaso.pk])

    de_arboleda = _pantalla(client, mundo.almacen_bg, traspaso)
    de_alameda = _pantalla(client, mundo.almacenista, recibir)

    assert marcadas(_menu(de_arboleda)) == ["Traspasos"]
    assert destinos_marcados(_menu(de_arboleda)) == [
        reverse("almacen:traspasos", args=[mundo.g.obra.pk])
    ]
    assert abierto(_modulo(_menu(de_arboleda), "Almacén"))
    assert obra_del_menu(de_alameda) == "Alameda"
    assert destinos_marcados(_menu(de_alameda)) == [
        reverse("almacen:traspasos", args=[mundo.alameda.pk])
    ]
    assert abierto(_modulo(_menu(de_alameda), "Almacén"))


def test_la_solicitud_de_un_ajuste_de_inventario_marca_ajustes_y_conteos(client, mundo):
    url = reverse("almacen:solicitar_ajuste", args=[mundo.g.insumo("MAT-CEM").pk])

    menu = _menu(_pantalla(client, mundo.almacenista, url))

    assert marcadas(menu) == ["Ajustes y conteos"]
    assert abierto(_modulo(menu, "Almacén"))


def test_la_lista_de_recepciones_marca_recepciones_y_su_atajo(client, mundo):
    url = reverse("compras:recepciones", args=[mundo.g.obra.pk])

    html = _pantalla(client, mundo.almacenista, url)

    assert marcadas(_menu(html)) == ["Recepciones"]
    assert marcadas(_barra(html)) == ["Recibir"]


# En Avance, Programa, Mano de obra y Contratos.


def test_cada_hoja_de_avance_marca_avance(client, mundo):
    g = mundo.g
    hojas = [
        reverse("avance:presupuesto", args=[g.presupuesto.pk]),
        reverse("avance:lote", args=[g.presupuesto.pk, mundo.lote.pk]),
        reverse("avance:partida", args=[g.muros(1).pk]),
        reverse("avance:posicion", args=[g.muros(1).pk]),
        reverse("avance:posiciones", args=[g.presupuesto.pk]),
    ]

    for hoja in hojas:
        menu = _menu(_pantalla(client, g.residente, hoja))

        assert marcadas(menu) == ["Avance"], hoja
        assert "Programa" in [m for m in re.findall(r'data-modulo="([^"]*)"', menu)]  # control


@pytest.mark.parametrize("ruta", ["lote", "en_masa"])
def test_la_hoja_del_programa_marca_programa_semanal(client, mundo, ruta):
    g = mundo.g
    args = [g.presupuesto.pk, mundo.lote.pk] if ruta == "lote" else [g.presupuesto.pk]

    menu = _menu(_pantalla(client, g.residente, reverse(f"programa:{ruta}", args=args)))

    assert marcadas(menu) == ["Programa semanal"]
    assert abierto(_modulo(menu, "Programa"))
    assert "Cumplimiento semanal" in _textos(_modulo(menu, "Programa"))


def test_el_cumplimiento_de_un_lote_marca_cumplimiento_semanal(client, mundo):
    g = mundo.g
    url = reverse("programa:cumplimiento_del_lote", args=[g.presupuesto.pk, mundo.lote.pk])

    menu = _menu(_pantalla(client, g.residente, url))

    assert marcadas(menu) == ["Cumplimiento semanal"]
    assert "Programa semanal" in _textos(_modulo(menu, "Programa"))


def test_la_nomina_previa_marca_nomina_semanal(client, mundo):
    url = reverse("nomina:previa", args=[mundo.g.obra.pk])

    menu = _menu(_pantalla(client, mundo.recursos_humanos, url))

    assert marcadas(menu) == ["Nómina semanal"]
    assert abierto(_modulo(menu, "Mano de obra"))
    assert "Pagado contra ganado" in _textos(_modulo(menu, "Mano de obra"))  # sin marca


def test_el_contrato_con_contratista_y_sus_pantallas_marcan_contratos(client, mundo):
    contrato = mundo.con_contratista.pk
    cimentacion = next(
        p for p in vigente.posiciones(mundo.g.presupuesto) if p.nombre == "Cimentación"
    )
    pantallas = [
        reverse("subcontratos:contratos", args=[mundo.g.obra.pk]),
        reverse("subcontratos:contrato", args=[contrato]),
        reverse("subcontratos:alcance", args=[contrato]),
        reverse("subcontratos:renglon", args=[contrato, cimentacion.clave]),
        reverse("subcontratos:estimaciones", args=[contrato]),
        reverse("subcontratos:estimacion", args=[mundo.de_subcontrato.pk]),
        reverse("subcontratos:pagos", args=[contrato]),
    ]

    for url in pantallas:
        html = _pantalla(client, mundo.control, url)

        # Sin «Lo retenido», que pasó a Pagos (#43), la liga es la única del módulo y se llama
        # como él. «Contratistas» es solo el catálogo de Administración.
        assert marcadas(_menu(html)) == ["Contratos"], url
        assert "Contratistas" not in elemento(html, "[data-migas]"), url

    lista = _pantalla(client, mundo.control, pantallas[0])
    assert texto(elemento(lista, "[data-migas]")) == f"{mundo.g.obra.nombre} Contratos"


# Con el cobro al cliente.


def _del_cobro(mundo) -> list[str]:
    contrato = mundo.del_cliente.pk
    return [
        reverse("cobro:contrato", args=[contrato]),
        reverse("cobro:catalogo", args=[contrato]),
        reverse("cobro:estimacion", args=[mundo.emitida.pk]),
        reverse("cobro:borrador", args=[mundo.siguiente.pk]),
    ]


def _las_demas_del_cobro(mundo) -> list[str]:
    """Las pantallas del contrato con el cliente cuyas migas llevan a su registro (el catálogo,
    la estimación, el borrador) y no a la liga: la guarda del recorrido no las alcanza."""
    banqueta, emitida, borrador = mundo.banqueta.pk, mundo.emitida.pk, mundo.siguiente.pk
    return [
        reverse("cobro:unidades", args=[mundo.del_cliente.pk]),
        reverse("cobro:concepto", args=[banqueta]),
        reverse("cobro:cancelar", args=[emitida]),
        reverse("cobro:a_mano", args=[borrador, banqueta]),
        reverse("cobro:fotos", args=[borrador, banqueta]),
        reverse("cobro:caratula", args=[borrador]),
    ]


def _de_las_entregas(mundo) -> list[str]:
    contrato = mundo.del_cliente.pk
    return [
        reverse("programa:entregas", args=[contrato]),
        reverse("programa:entrega_del_lote", args=[contrato, mundo.lote.pk]),
    ]


def _firmantes(mundo) -> str:
    return reverse("cobro:firmantes", args=[mundo.del_cliente.pk])


def test_el_contrato_con_el_cliente_y_sus_estimaciones_marcan_cobro_al_cliente(client, mundo):
    for url in _del_cobro(mundo):
        menu = _menu(_pantalla(client, mundo.control, url))

        assert marcadas(menu) == ["Cobro al cliente"], url


def test_las_pantallas_del_catalogo_y_de_una_estimacion_marcan_cobro_al_cliente(client, mundo):
    por_pantalla = {
        url: marcadas(_menu(_pantalla(client, mundo.control, url)))
        for url in _las_demas_del_cobro(mundo)
    }

    assert por_pantalla == {url: ["Cobro al cliente"] for url in por_pantalla}
    assert len(por_pantalla) == 6  # control: una pantalla por ruta


def test_las_entregas_de_un_contrato_marcan_programa_de_entregas(client, mundo):
    for url in _de_las_entregas(mundo):
        menu = _menu(_pantalla(client, mundo.control, url))

        assert marcadas(menu) == ["Programa de entregas"], url
        assert abierto(_modulo(menu, "Programa"))
        assert "Programa semanal" in _textos(_modulo(menu, "Programa"))


def test_los_firmantes_de_un_contrato_marcan_firmantes_de_administracion(client, mundo):
    menu = _menu(_pantalla(client, mundo.admin, _firmantes(mundo)))

    assert marcadas(menu) == ["Firmantes"]
    assert abierto(_modulo(menu, "Administración"))


def test_la_firma_de_autorizacion_de_una_obra_marca_firmas_de_autorizacion(client, mundo):
    url = reverse("compras:firma_de_autorizacion", args=[mundo.g.obra.pk])

    menu = _menu(_pantalla(client, mundo.admin, url))

    assert marcadas(menu) == ["Firmas de autorización"]
    assert abierto(_modulo(menu, "Administración"))


def test_con_el_cobro_apagado_sus_pantallas_no_abren_y_el_menu_no_las_trae(client, mundo, settings):
    settings.COBRO_AL_CLIENTE = False
    casa = reverse("obras:obra", args=[mundo.g.obra.pk])

    client.force_login(mundo.control)
    for url in _del_cobro(mundo) + _las_demas_del_cobro(mundo) + _de_las_entregas(mundo):
        assert client.get(url).status_code == 404, url
    de_control = _menu(_pantalla(client, mundo.control, casa))
    client.force_login(mundo.admin)
    assert client.get(_firmantes(mundo)).status_code == 404
    del_admin = _menu(_pantalla(client, mundo.admin, reverse("compras:empresas")))

    modulos = re.findall(r'data-modulo="([^"]*)"', de_control)
    assert "Cobro al cliente" not in modulos
    assert "Programa de entregas" not in _textos(de_control)
    assert "Programa" in modulos  # control: el resto del módulo sigue
    assert "Firmantes" not in _textos(del_admin)
    assert "Empresas" in _textos(_modulo(del_admin, "Administración"))  # control


# Sin marca, a propósito.


def test_el_conteo_y_agregar_al_conteo_no_marcan_ninguna(client, mundo):
    for url in [
        reverse("almacen:conteo", args=[mundo.conteo.pk]),
        reverse("almacen:agregar_al_conteo", args=[mundo.conteo.pk]),
        reverse("almacen:conteo", args=[mundo.inventario_inicial.pk]),
    ]:
        assert marcadas(_menu(_pantalla(client, mundo.almacenista, url))) == [], url

    # Control: sus listas sí salen marcadas.
    ajustes = reverse("almacen:ajustes", args=[mundo.g.obra.pk])
    existencias = reverse("almacen:existencias", args=[mundo.g.obra.pk])
    assert marcadas(_menu(_pantalla(client, mundo.almacenista, ajustes))) == ["Ajustes y conteos"]
    assert marcadas(_menu(_pantalla(client, mundo.almacenista, existencias))) == ["Existencias"]


def test_el_lote_del_presupuesto_no_marca_ninguna(client, mundo):
    url = reverse("presupuesto:lote", args=[mundo.lote.pk])

    assert marcadas(_menu(_pantalla(client, mundo.control, url))) == []

    # Control: el presupuesto al que vuelve sí marca su liga.
    visor = reverse("presupuesto:presupuesto", args=[mundo.g.presupuesto.pk])
    assert marcadas(_menu(_pantalla(client, mundo.control, visor))) == ["Ver presupuesto"]


# Con otra obra: el saldo inicial abierto y «Generar de nuevo» (spec E6) no caben juntos.


@pytest.fixture
def lomas(time_machine):
    time_machine.move_to(_MARTES, tick=False)
    return arboleda(obra="Las Lomas", sufijo="-lomas")


def test_el_saldo_inicial_de_un_presupuesto_y_de_un_lote_marcan_avance(client, lomas):
    control = control_de_obra(lomas, "-lomas")
    # El saldo de un presupuesto es el de uno sin lotes, junto al de Arboleda.
    sin_lotes = publicar_sintetico(
        lomas.obra, de_otro_archivo(), nivel_de_lotificacion=None
    ).presupuesto
    saldo_inicial.abrir(control, lomas.obra)
    lote = lomas.muros(1).lote

    for url in [
        reverse("avance:saldo_del_presupuesto", args=[sin_lotes.pk]),
        reverse("avance:saldo_del_lote", args=[lomas.presupuesto.pk, lote.pk]),
    ]:
        assert marcadas(_menu(_pantalla(client, control, url))) == ["Avance"], url


def test_generar_de_nuevo_marca_suministros_y_no_programa_semanal(client, lomas):
    programar(lomas.residente, lomas.obra, lomas.muros(1), 1, 100)
    client.force_login(lomas.residente)
    url = reverse("programa:generar_propuesta", args=[lomas.obra.pk])
    assert client.post(url, {"semana": semana(1).isoformat()}).status_code == 302

    confirmacion = client.post(url, {"semana": semana(1).isoformat()})

    assert confirmacion.status_code == 200
    assert "Descartarla y generar otra" in texto(elemento(confirmacion.text, "#contenido"))
    menu = _menu(confirmacion.text)
    assert marcadas(menu) == ["Suministros"]
    assert abierto(_modulo(menu, "Programa"))
    assert "Programa semanal" in _textos(_modulo(menu, "Programa"))
