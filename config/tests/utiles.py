"""Lo que arman las pruebas de Pendientes, la prueba genérica de la navegación y las del menú:
un pendiente de cada clase (`de_todo`), las piezas con que se arma y lo que las del menú le
suman (`recepcion_con_foto`, `compra_previa_de_cemento`)."""

import datetime
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.utils import timezone

import archivos
from almacen import ajustes, conteos, libro, traspasos, unidades
from almacen.models import MotivoDeAjuste
from almacen.unidades import Cantidad
from compras import cotizaciones, pedidos, previas, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import arboleda
from cuentas.models import Contratista
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from subcontratos import contratos as subcontratos
from subcontratos import estimaciones as estimaciones_de_subcontrato
from subcontratos.tests.utiles import empresa, en_lotes
from tests.fotos_de_avance import capturar_con_foto

HOY = datetime.date(2026, 10, 15)
# El de los pedidos que rebasan el umbral de la obra (spec #2): aquí no es lo que se prueba.
MOTIVO_DE_AUTORIZACION = "Urgente para el colado"
_FOTO_DE_REMISION = b"\xff\xd8\xff remision"


def requisitar(g, bultos="3"):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(bultos), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    return requisicion


def pedido(g, empresa, quien=None, bultos="3"):
    """Requisita `bultos` de cemento y `quien` (compras) se los pide a Cemex a 195, con motivo
    por si rebasa el umbral (`por_autorizar`)."""
    quien = quien or g.compras
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisitar(g, bultos)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(
        quien,
        g.obra,
        cemex,
        empresa,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def por_autorizar(g):
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()


def con_existencia(g, quien, cantidad="10"):
    cemento = g.insumo("MAT-CEM")
    libro.registrar_entrada(
        cemento, Cantidad(D(cantidad)), costo_unitario=D("190"), origen=g.obra, quien=quien
    )
    return cemento


def conteo_enviado(quien, obra):
    """`quien` abre un conteo de lo que hay (un solo insumo), lo cuenta en 8 y lo envía."""
    conteo = conteos.crear(quien, obra, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("8"))
    conteos.terminar(quien, conteo)
    return conteo


def contrato_por_autorizar(
    g,
    quien,
    *,
    iva=D("0"),
    retencion=D("0"),
    anticipo=None,
    del_anticipo=HOY,
    ya_estimado=D("0"),
    anticipo_por_amortizar=D("0"),
    posicion="Muros",
    edificios=(1, 2),
    de="Block y Acabados del Norte",
    envia=None,
):
    """Un destajo de Muros (o de la `posicion` con ese nombre) en los edificios 1 y 2 (o en
    `edificios`) a 1,500 cada uno (sin IVA, retención, anticipo ni saldos a la fecha de alta
    salvo que se diga otra cosa; el anticipo, del día `del_anticipo`), del contratista `de`,
    capturado por `quien` y enviado por `envia` (sin él, por `quien`)."""
    posicion = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == posicion)
    elegido = subcontratos.dar_de_alta(
        quien,
        g.obra,
        tipo="destajo",
        contratista=Contratista.objects.get_or_create(nombre=de)[0],
        empresa=empresa(),
        dias_de_credito=0,
        iva=iva,
        retenciones=(
            [subcontratos.RetencionDelAlta(subcontratos.RETENCION, retencion)] if retencion else []
        ),
        ya_estimado=ya_estimado,
        anticipo_por_amortizar=anticipo_por_amortizar,
    )
    subcontratos.editar(
        elegido.creado_por,
        elegido,
        subcontratos.Entra(posicion.clave, en_lotes(posicion, *edificios), D("1500")),
    )
    if anticipo:
        subcontratos.editar(
            elegido.creado_por, elegido, subcontratos.Anticipo(anticipo, del_anticipo)
        )
    subcontratos.enviar(envia or quien, elegido)
    return elegido


def control_de_obra(g, sufijo=""):
    """Control de obra de `arboleda(sufijo=...)`."""
    return get_user_model().objects.get(username=f"control{sufijo}")


def por_autorizar_en_otra_obra(archivos_en_memoria, nombre: str, sufijo: str):
    """Otra obra sintética con un conteo físico, un contrato, un cambio al contrato y una
    estimación de subcontrato por autorizar: lo que espera a dirección. El avance que la
    estimación cobra se captura con su foto en `archivos_en_memoria`."""
    otra = arboleda(obra=nombre, sufijo=sufijo)
    control = control_de_obra(otra, sufijo)
    almacenista = crear_usuario(f"almacenista{sufijo}")
    asignar(almacenista, "almacenista", otra.obra)
    con_existencia(otra, almacenista)
    conteo_enviado(almacenista, otra.obra)
    contrato_por_autorizar(otra, control, edificios=(1,))
    con_cambio = contrato_por_autorizar(otra, control, edificios=(2,))
    subcontratos.autorizar(otra.direccion, con_cambio)
    subcontratos.proponer_cambio(
        control,
        con_cambio,
        "Sube la retención",
        subcontratos.RetencionNueva("Fondo de garantía", D("5")),
    )
    con_estimacion = contrato_por_autorizar(otra, control, posicion="Cimentación", edificios=(1,))
    subcontratos.autorizar(otra.direccion, con_estimacion)
    capturar_con_foto(archivos_en_memoria, otra.residente, otra.obra, [otra.cimentacion(1)], 100)
    hoy = timezone.localdate()
    estimaciones_de_subcontrato.cambiar_periodo(
        con_estimacion.creado_por, con_estimacion, inicio=hoy, fin=hoy
    )
    estimaciones_de_subcontrato.enviar(control, con_estimacion)


def de_todo(g, robledo, almacenista, contabilidad, archivos_en_memoria):
    """Un pendiente de cada tipo que espera a alguien más que a quien lo hizo (el conteo en
    captura solo le espera a quien lo abrió): en Arboleda, lo de compras, almacén, pagos y
    unidades de compra (al administrador); en Alameda, el traspaso; en Real del Valle, lo de
    conteos y subcontratos. Y, sin obra, un proveedor por validar (al administrador)."""
    jornada = unidades.definir(g.compras, g.insumo("EQ-REV"), "jornada", D("8"))  # por revisar
    unidades.proponer(g.compras, jornada, D("9"), "La jornada es de 9 horas.", obra=g.obra)
    unidades.agregar_nombre(g.compras, "Cubeta", obra=g.obra)  # a mano: el nombre, por revisar
    por_autorizar(g)
    pedido(g, robledo)  # por autorizar
    g.obra.umbral_de_autorizacion = D("50000")
    g.obra.save()
    pedido(g, robledo)  # emitido: por recibir y por pagar
    requisitar(g)  # por pedir
    otro_residente = crear_usuario("otro-residente")
    asignar(otro_residente, "residente", g.obra)
    requisiciones.crear(otro_residente, g.obra)  # borrador
    cemento = con_existencia(g, almacenista)
    ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA)
    alameda = crear_obra("Alameda")
    asignar(almacenista, "almacenista", alameda)
    otro = g.insumo("MAT-ARE")
    libro.registrar_entrada(
        otro, Cantidad(D("3")), costo_unitario=D("300"), origen=g.obra, quien=almacenista
    )
    traspasos.enviar(almacenista, g.obra, alameda, [traspasos.PorEnviar(otro, D("1"))])
    por_autorizar_en_otra_obra(archivos_en_memoria, "Real del Valle", "-valle")
    # Con RFC y un pedido emitido (cancelado después, para que no cuente en lo demás), sin validar.
    aceros = proveedores.dar_de_alta(g.compras, "Aceros del Norte", rfc="ANO200610CD2")
    Pedido.objects.create(
        obra=g.obra,
        proveedor=aceros,
        empresa=robledo,
        estado=EstadoDePedido.CANCELADO,
        emitido_en=timezone.now(),
        creado_por=g.compras,
    )
    return alameda


def recepcion_con_foto(archivos_en_memoria, quien, pedido):
    """`quien` recibe 1 de cada renglón del `pedido`, con la foto de su remisión subida a
    `archivos_en_memoria`."""
    subida = archivos.subida(
        recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(_FOTO_DE_REMISION)
    )
    archivos_en_memoria.subir(subida.url, _FOTO_DE_REMISION, subida.cabeceras)
    return recepciones.recibir(
        quien,
        pedido,
        {renglon: D("1") for renglon in pedido.renglones.all()},
        ficha_de_la_foto=subida.ficha,
    )


def compra_previa_de_cemento(g):
    """Compras captura 10 bultos de cemento a 210.50, comprados el 14/08/2026."""
    return previas.guardar(
        g.compras,
        g.obra,
        {"clave": "MAT-CEM", "cantidad": 10, "unidad": "bulto", "precio": 210.5,
         "fecha": datetime.date(2026, 8, 14)},
    )  # fmt: skip
