"""Recepción: el almacenista registra lo que llegó de un pedido, con foto de la remisión, y lo
recibido entra a las existencias del almacén de la obra en unidad de Opus.

En el sintético el cemento gris (MAT-CEM) va en bulto; con «1 kilo = 0.02 bulto», 500 kilos son
10 bultos. La foto se sube al doble del bucket (`archivos_en_memoria`).
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import conteos, libro, unidades
from almacen.models import EstadoDeConteo
from compras import (
    bolsa,
    comprometido,
    cotizaciones,
    empresas,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, EstadoDeRenglon, EstadoDeRequisicion
from compras.tests.utiles import arboleda, pedido_de_cemento_en_kilos, requisitar
from cuentas.acciones import Accion
from obras import avisos
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 4471"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def foto(archivos_en_memoria):
    """Sube una foto de la remisión del pedido como lo haría el navegador y devuelve su ficha."""

    def subir(pedido):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        return subida.ficha

    return subir


def _avisos_de_recepcion(usuario) -> list[str]:
    return [r.aviso.texto for r in avisos.bandeja(usuario) if "recepción" in r.aviso.texto]


def test_dos_recepciones_parciales_suman_las_existencias_en_unidad_de_opus(
    g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(almacenista, pedido, {kilos: D("200")}, ficha_de_la_foto=foto(pedido))
    recepciones.recibir(almacenista, pedido, {kilos: D("150")}, ficha_de_la_foto=foto(pedido))

    assert libro.existencia(g.insumo("MAT-CEM")) == D("7")  # 350 kilos × 0.02
    assert recepciones.recibido(pedido) == {kilos.pk: D("350")}


def test_dos_recepciones_a_precios_distintos_dan_el_costo_promedio_ponderado(
    g, almacenista, cemex, robledo, foto
):
    primero = pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4.10")
    recepciones.recibir(
        almacenista, primero, {primero.renglones.get(): D("500")}, ficha_de_la_foto=foto(primero)
    )
    cemento = g.insumo("MAT-CEM")
    (kilo,) = unidades.de(cemento)
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(2)], cemento, D("6"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("4.30"), kilo)])
    segundo = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    recepciones.recibir(
        almacenista, segundo, {segundo.renglones.get(): D("300")}, ficha_de_la_foto=foto(segundo)
    )

    # 10 bultos a 205 (4.10 por kilo) y 6 a 215 (4.30): 3,340 entre 16 bultos.
    assert libro.existencia(cemento) == D("16")
    assert libro.costo_promedio(cemento) == D("208.75")


def test_un_pedido_con_recepciones_ya_no_se_cancela(g, almacenista, cemex, robledo, foto):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido))

    with pytest.raises(pedidos.PedidoRechazado, match="recepciones"):
        pedidos.cancelar(g.compras, pedido, "Ya no lo queremos")

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.EMITIDO


def test_sin_foto_de_la_remision_no_se_recibe_nada(g, almacenista, cemex, robledo, foto):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()
    no_subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO)).ficha

    for ficha in ("", no_subida):
        with pytest.raises(recepciones.RecepcionRechazada, match="foto"):
            recepciones.recibir(almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=ficha)

    assert libro.existencias(g.obra) == {}
    assert not pedido.recepciones.exists()


def test_la_recepcion_guarda_la_foto_y_la_entrada_su_costo_en_unidad_de_opus(
    g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4.10")
    (kilos,) = pedido.renglones.all()

    recepcion = recepciones.recibir(
        almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido), remision="4471"
    )

    assert recepcion.foto.startswith(recepciones.prefijo_de_fotos(pedido))
    assert (recepcion.remision, recepcion.recibida_por) == ("4471", almacenista)
    ((renglon, entrada),) = [(r, *libro.del_origen(r)) for r in recepcion.renglones.all()]
    assert (renglon.cantidad, entrada.cantidad) == (100, 2)  # kilos y bultos
    assert entrada.costo_unitario == D("205")  # 4.10 por kilo, sin IVA, por bulto


def test_recibir_mas_de_lo_pedido_se_permite_y_avisa_a_compras(
    g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(almacenista, pedido, {kilos: D("520")}, ficha_de_la_foto=foto(pedido))

    assert libro.existencia(g.insumo("MAT-CEM")) == D("10.4")
    (aviso,) = _avisos_de_recepcion(g.compras)
    assert "más de lo pedido" in aviso
    assert not _avisos_de_recepcion(almacenista)


def test_lo_que_llego_distinto_se_anota_y_avisa_a_compras(g, almacenista, cemex, robledo, foto):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("100")},
        ficha_de_la_foto=foto(pedido),
        nota="Llegó cemento blanco en lugar de gris",
    )

    (aviso,) = _avisos_de_recepcion(g.compras)
    assert "cemento blanco" in aviso


@pytest.mark.parametrize(
    "nota",
    [
        "Llegó cemento blanco; el gris llega la otra semana.",  # con su punto: no queda en «..»
        "Llegó cemento blanco en lugar de gris",  # sin punto: no recibe uno
    ],
)
def test_el_aviso_de_lo_que_llego_distinto_termina_con_la_nota_tal_como_se_escribio(
    g, almacenista, cemex, robledo, foto, nota
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(
        almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido), nota=nota
    )

    (aviso,) = _avisos_de_recepcion(g.compras)
    assert aviso.endswith(f"llegó distinto: {nota}")


def test_el_aviso_de_lo_que_llego_de_mas_y_distinto_termina_con_la_nota(
    g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(
        almacenista,
        pedido,
        {kilos: D("520")},
        ficha_de_la_foto=foto(pedido),
        nota="Sobraron 20 kilos, se quedan.",
    )

    (aviso,) = _avisos_de_recepcion(g.compras)
    assert "más de lo pedido de «" in aviso
    assert aviso.endswith("van 520); llegó distinto: Sobraron 20 kilos, se quedan.")


def test_el_aviso_de_lo_que_solo_llego_de_mas_termina_en_punto(
    g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(almacenista, pedido, {kilos: D("520")}, ficha_de_la_foto=foto(pedido))

    (aviso,) = _avisos_de_recepcion(g.compras)
    assert aviso.endswith(
        "llegó más de lo pedido de «Cemento gris» (se pidieron 500 kilo, van 520)."
    )


def test_cuando_llega_todo_el_pedido_queda_cerrado(g, almacenista, cemex, robledo, foto):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("3"))
    requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.5"))
    requisiciones.enviar(g.residente, requisicion)
    precios = [Precio(cemento, D("195")), Precio(arena, D("300"))]
    cotizaciones.capturar(g.compras, g.obra, cemex, precios)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    bultos = pedido.renglones.get(renglon_de_requisicion__insumo=cemento)
    metros = pedido.renglones.get(renglon_de_requisicion__insumo=arena)

    # Llega todo el cemento y parte de la arena: el pedido sigue esperando la arena.
    recepciones.recibir(
        almacenista,
        pedido,
        {bultos: D("3"), metros: D("0.2")},
        ficha_de_la_foto=foto(pedido),
    )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.EMITIDO

    recepciones.recibir(almacenista, pedido, {metros: D("0.3")}, ficha_de_la_foto=foto(pedido))
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    with pytest.raises(recepciones.RecepcionRechazada, match="cerrado"):
        recepciones.recibir(almacenista, pedido, {metros: D("1")}, ficha_de_la_foto=foto(pedido))
    with pytest.raises(pedidos.PedidoRechazado):
        pedidos.cancelar(g.compras, pedido, "Ya no")


def test_cerrar_con_faltante_regresa_lo_que_no_llego_a_por_pedir(
    g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {kilos: D("350")}, ficha_de_la_foto=foto(pedido))

    recepciones.cerrar_con_faltante(g.compras, pedido, "El proveedor ya no tiene")

    pedido.refresh_from_db()
    origen = kilos.renglon_de_requisicion
    origen.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    assert origen.por_pedir == D("3")  # 150 kilos que no llegaron, en bultos
    assert origen.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA
    assert pedido.total == D("1624.00")  # 350 kilos × 4 + IVA
    assert libro.existencia(g.insumo("MAT-CEM")) == D("7")


def test_cerrar_con_faltante_regresa_a_la_bolsa_lo_que_no_llego_de_un_articulo(
    g, almacenista, cemex, robledo, foto
):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("10"))])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    (pares,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {pares: D("5")}, ficha_de_la_foto=foto(pedido))

    recepciones.cerrar_con_faltante(g.compras, pedido, "El proveedor ya no tiene")

    guantes.refresh_from_db()
    assert guantes.estado == EstadoDeRenglon.POR_PEDIR
    assert guantes.por_pedir == D("7")
    pedido.refresh_from_db()
    assert pedido.total == D("58.00")  # 5 pares × 10 + IVA


def test_sin_recepciones_no_se_cierra_con_faltante(g, cemex, robledo):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)

    with pytest.raises(recepciones.RecepcionRechazada, match="cancélalo"):
        recepciones.cerrar_con_faltante(g.compras, pedido)


def test_lo_de_la_bolsa_se_recibe_pero_no_entra_al_almacen(g, almacenista, cemex, robledo, foto):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("10"))])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    (pares,) = pedido.renglones.all()

    recepciones.recibir(almacenista, pedido, {pares: D("12")}, ficha_de_la_foto=foto(pedido))

    assert libro.existencias(g.obra) == {}
    assert recepciones.recibido(pedido) == {pares.pk: D("12")}


def test_un_pedido_por_autorizar_no_se_recibe(g, almacenista, cemex, robledo, foto):
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    with pytest.raises(recepciones.RecepcionRechazada, match="por autorizar"):
        recepciones.recibir(almacenista, pedido, {kilos: D("100")}, ficha_de_la_foto=foto(pedido))


def test_hay_que_anotar_algo_recibido(g, almacenista, cemex, robledo, foto):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    with pytest.raises(recepciones.RecepcionRechazada, match="al menos un insumo"):
        recepciones.recibir(almacenista, pedido, {kilos: D("0")}, ficha_de_la_foto=foto(pedido))


def test_contar_exactamente_lo_que_se_recibio_no_genera_diferencia_ni_ajuste(
    g, almacenista, cemex, robledo, foto
):
    """2.5 sacos a 0.3333333333 son 0.83333333325 bultos: la recepción y el conteo los
    redondean igual que el libro (0.8333333333), así que no hay diferencia de 1E-10."""
    cemento = g.insumo("MAT-CEM")
    saco = unidades.definir(g.compras, cemento, "saco", D("0.3333333333"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("70"), saco)])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    recepciones.recibir(
        almacenista, pedido, {pedido.renglones.get(): D("2.5")}, ficha_de_la_foto=foto(pedido)
    )

    conteo = conteos.crear(almacenista, g.obra)
    renglon = conteos.agregar(conteo.creado_por, conteo, cemento)
    conteos.contar(renglon.conteo.creado_por, renglon, D("2.5"), unidad=saco)
    conteos.terminar(almacenista, conteo)

    renglon.refresh_from_db()
    assert renglon.diferencia == 0
    assert conteo.estado == EstadoDeConteo.CERRADO
    assert not conteo.ajustes.exists()


def test_lo_pedido_sin_recibir_es_lo_comprometido_que_no_ha_llegado_en_unidad_de_opus(
    g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)  # 500 kilos = 10 bultos
    (kilos,) = pedido.renglones.all()
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("10"))])
    pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    recepciones.recibir(almacenista, pedido, {kilos: D("200")}, ficha_de_la_foto=foto(pedido))
    comprometido.regresar([(kilos, D("100"))])  # vuelven a quedar por pedir

    # De los 400 kilos que siguen comprometidos llegaron 200: faltan 200, 4 bultos, y no los 6 de
    # lo pedido. Lo de la bolsa no es de ningún insumo.
    assert recepciones.sin_recibir(g.obra) == {g.insumo("MAT-CEM").pk: D("4")}


def test_lo_que_llego_de_mas_en_un_pedido_no_cubre_lo_que_falta_en_otro_del_mismo_insumo(
    g, almacenista, cemex, robledo, foto
):
    # 500 kilos (10 bultos) y 0.6 m3 de arena, que no llega: el pedido sigue abierto.
    primero = pedido_de_cemento_en_kilos(g, cemex, robledo, m3_de_arena="0.6")
    requisitar(g, (g.muros(1), "MAT-CEM", "4"))  # 200 kilos, con la misma cotización
    segundo = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    kilos = primero.renglones.get(renglon_de_requisicion__insumo__clave="MAT-CEM")
    otros_kilos = segundo.renglones.get()
    cemento, arena = g.insumo("MAT-CEM").pk, g.insumo("MAT-ARE").pk

    recepciones.recibir(
        almacenista, segundo, {otros_kilos: D("50")}, ficha_de_la_foto=foto(segundo)
    )
    # Control: antes de que llegue el del primero, faltan los de los dos, 500 y 150 kilos.
    assert recepciones.sin_recibir(g.obra) == {cemento: D("13"), arena: D("0.6")}
    recepciones.recibir(almacenista, primero, {kilos: D("520")}, ficha_de_la_foto=foto(primero))

    # Los 20 kilos de más del primero no son del segundo: le siguen faltando 150, 3 bultos.
    assert recepciones.sin_recibir(g.obra) == {cemento: D("3"), arena: D("0.6")}


def test_lo_pedido_sin_recibir_se_lee_en_tres_consultas_con_cualquier_numero_de_renglones(
    g, cemex, robledo, django_assert_num_queries
):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    pedido_de_cemento_en_kilos(g, cemex, robledo, bultos="1")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.5"))
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(arena, D("300"))])
    pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    with django_assert_num_queries(3):  # los renglones, lo llegado y lo devuelto
        faltan = recepciones.sin_recibir(g.obra)

    assert faltan == {cemento.pk: D("1"), arena.pk: D("0.5")}


def test_lo_por_autorizar_esta_sin_recibir_y_lo_cerrado_ya_no(g, almacenista, cemex, robledo, foto):
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo, bultos="4")
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    assert recepciones.sin_recibir(g.obra) == {g.insumo("MAT-CEM").pk: D("4")}

    pedidos.autorizar(g.direccion, pedido)
    (kilos,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {kilos: D("50")}, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido, "El proveedor ya no tiene")

    assert recepciones.sin_recibir(g.obra) == {}


# El aviso a quienes editan pedidos de la recepción distinta de lo pedido (#823) pasa la pregunta
# de Pedidos: con los roles de serie, compras la abre y lo recibe con la liga al pedido, como hoy.


def test_lo_que_llego_de_mas_llega_a_compras_con_la_liga_al_pedido(
    client, g, almacenista, cemex, robledo, foto
):
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(almacenista, pedido, {kilos: D("520")}, ficha_de_la_foto=foto(pedido))

    liga = reverse("compras:pedido", args=[pedido.pk])
    (aviso,) = [r.aviso for r in avisos.bandeja(g.compras) if "recepción" in r.aviso.texto]
    assert "llegó más de lo pedido de «" in aviso.texto
    assert aviso.enlace == liga
    client.force_login(g.compras)
    assert client.get(liga).status_code == 200


def test_lo_que_llego_de_mas_liga_a_quien_solo_edita_pedidos(
    client, g, almacenista, cemex, robledo, foto
):
    """La pregunta es la de Pedidos y no otra de Compras: compras las abre todas y no las
    distingue; un rol a la medida que solo edita pedidos abre el pedido y no las requisiciones."""
    admin = crear_administrador("admin-de-los-roles")
    solo_pedidos = con_rol(admin, crear_usuario("solo-pedidos"), g.obra, Accion.EDITAR_PEDIDOS)
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    (kilos,) = pedido.renglones.all()

    recepciones.recibir(almacenista, pedido, {kilos: D("520")}, ficha_de_la_foto=foto(pedido))

    liga = reverse("compras:pedido", args=[pedido.pk])
    (aviso,) = [r.aviso for r in avisos.bandeja(solo_pedidos) if "recepción" in r.aviso.texto]
    assert "llegó más de lo pedido de «" in aviso.texto
    assert aviso.enlace == liga
    client.force_login(solo_pedidos)
    assert client.get(liga).status_code == 200
    requisiciones_de_la_obra = reverse("compras:requisiciones", args=[g.obra.pk])
    assert client.get(requisiciones_de_la_obra).status_code == 403
