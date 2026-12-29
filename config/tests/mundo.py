"""El mundo de las pruebas que recorren la app entera: la del menú
(`test_el_menu_sigue_las_ligas.py`) y el barrido de permisos (`barrido.py`).

Arboleda con un registro de cada clase, quien tiene el rol «Todo» en Arboleda y en Real de Minas
(una obra vacía), y lo que hace falta para que cada pantalla tenga algo que mostrar. Se arma el
martes 20/10/2026 (como en `programa/tests/conftest.py`: la semana pasada es la del 12/10),
con el bucket en memoria y dentro de una transacción que se deshace al final (`armado`).
"""

import datetime
from contextlib import contextmanager
from decimal import Decimal as D

import time_machine
from django.db import transaction
from django.test import override_settings

import archivos
from almacen import almacenes, conteos, salidas, traspasos
from almacen.models import Traspaso
from archivos.memoria import EnMemoria
from avance import saldo_inicial
from cfdi import estatus, sello
from cfdi.memoria import SatEnMemoria, SelloEnMemoria
from cobro import borradores
from cobro import contratos as contratos_con_el_cliente
from cobro.tests.utiles import a_mano, emitir, ligado
from cobro.tests.utiles import contrato as contrato_con_el_cliente
from compras import bolsa, empresas, requisiciones
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import arboleda
from config.tests.utiles import (
    HOY,
    compra_previa_de_cemento,
    contrato_por_autorizar,
    control_de_obra,
    de_todo,
    recepcion_con_foto,
)
from cuentas.acciones import ACCIONES_DE_ROL
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import Insumo
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from programa import actividades
from programa.reglas import Cambio
from subcontratos import contratos as subcontratos
from subcontratos import estimaciones as estimaciones_de_subcontrato
from subcontratos.tests.utiles import contratista, empresa, en_lotes
from tests.fotos_de_avance import capturar_con_foto

HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MARTES = datetime.date(2026, 10, 20)
DEL_12 = datetime.date(2026, 10, 12)  # el lunes de la semana pasada


@contextmanager
def armado(django_db_blocker, **ajustes):
    """Abre la base fuera de una prueba, con el bucket en memoria, el hasher rápido y `ajustes`,
    el martes 20/10/2026 y dentro de una transacción que se deshace al salir: para un fixture de
    módulo, que arma con `armar` una sola vez para todo su archivo. Da la memoria."""
    memoria = EnMemoria()
    with django_db_blocker.unblock():
        anterior = archivos.usar(memoria)
        # Como en cada prueba (`sello_en_memoria`, de conftest.py): los XML inventados no traen
        # un sello de verdad, y este fixture de módulo corre antes que los de cada prueba.
        sello_anterior = sello.usar(SelloEnMemoria())
        # Y la consulta al SAT (`sat_en_memoria`): responde «Vigente» a todo, sin tocar el SAT.
        sat_anterior = estatus.usar(SatEnMemoria())
        try:
            with (
                override_settings(PASSWORD_HASHERS=HASHER_RAPIDO, **ajustes),
                el_dia(MARTES),
                transaction.atomic(),
            ):
                yield memoria
                transaction.set_rollback(True)
        finally:
            estatus.usar(sat_anterior)
            sello.usar(sello_anterior)
            archivos.usar(anterior)


def el_dia(dia: datetime.date):
    """Hoy es `dia` a las 9 h en México."""
    instante = datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC)
    return time_machine.travel(instante, tick=False)


def armar(memoria):
    admin = crear_administrador()
    g = arboleda()
    _antes_del_avance(g)
    robledo = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    alameda = de_todo(g, robledo, almacenista, contabilidad, memoria)
    real_de_minas = crear_obra("Real de Minas")

    # En las dos obras, y solo en ellas: las otras de `de_todo` no se ven.
    con_todo = crear_usuario("todo-en-las-dos")
    rol = Rol.objects.create(nombre="Todo", permisos=[str(p) for p in ACCIONES_DE_ROL])
    for obra in (g.obra, real_de_minas):
        asignar_rol(admin, con_todo, rol, obra)
    _compras_y_almacen(g, con_todo, almacenista, alameda, memoria)
    del_cliente = _cobro(g)
    _subcontratos(g, con_todo, memoria)
    # Ya con avance de la Cimentación: el borrador la propone, con sus fotos.
    borradores.crear(control_de_obra(g), del_cliente)
    return con_todo, g.obra, real_de_minas


def _antes_del_avance(g):
    """Un presupuesto sin lotes junto al de Arboleda; lo no cumplido la semana pasada en los
    dos, que el programa sugiere reprogramar; y el saldo inicial de avance, que solo se abre en
    una obra sin avance."""
    control = control_de_obra(g)
    urbanizacion = publicar_sintetico(
        g.obra, de_otro_archivo(), nivel_de_lotificacion=None
    ).presupuesto
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, i) for i in (10, 20)])
    edificio = vigente.partidas(urbanizacion)[0]
    actividades.guardar(
        g.residente,
        g.obra,
        [Cambio(g.muros(3), g.muros(3).lote, DEL_12, 50), Cambio(edificio, None, DEL_12, 25)],
        hoy=DEL_12 - datetime.timedelta(days=6),
    )
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1).pk: 25})
    saldo_inicial.cerrar(control, g.obra)


def _compras_y_almacen(g, con_todo, almacenista, alameda, memoria):
    """Lo que `de_todo` no deja en Arboleda: un artículo de la bolsa, un borrador de requisición
    de quien recorre, una compra previa, una recepción, una salida, un conteo enviado y un
    traspaso por recibir."""
    bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    requisiciones.crear(con_todo, g.obra)
    compra_previa_de_cemento(g)

    emitido = Pedido.objects.filter(obra=g.obra, estado=EstadoDePedido.EMITIDO).first()
    recepcion_con_foto(memoria, almacenista, emitido)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(1), D("1"), recibe="Juan Pérez")

    conteo = conteos.crear(almacenista, g.obra)
    conteos.contar(
        conteo.creado_por, conteos.agregar(conteo.creado_por, conteo, g.insumo("MAT-ARE")), D("1")
    )
    conteos.terminar(almacenista, conteo)

    # El traspaso de `de_todo` llega a Alameda y Alameda le regresa a Arboleda una parte.
    ida = Traspaso.objects.get(origen=almacenes.de(g.obra), destino=almacenes.de(alameda))
    traspasos.recibir(almacenista, ida, {r: r.enviada for r in ida.renglones.all()})
    arena = Insumo.objects.get(obra=alameda, clave="MAT-ARE")
    traspasos.enviar(almacenista, alameda, g.obra, [traspasos.PorEnviar(arena, D("0.5"))])


def _subcontratos(g, con_todo, memoria):
    """Un contrato con contratista en cada estado: el borrador de quien recorre (con anticipo),
    uno por autorizar, uno con un cambio por autorizar, uno con su estimación por autorizar y
    uno con su estimación autorizada y el borrador de la siguiente, con avance, una deducción y
    una devolución de lo que retuvo la autorizada. Los dos estimados llevan retención: sin ella,
    el borrador no ofrece sobrescribirla ni devolverla."""
    control = control_de_obra(g)
    borrador = subcontratos.dar_de_alta(
        con_todo,
        g.obra,
        tipo="destajo",
        contratista=contratista(),
        empresa=empresa(),
        dias_de_credito=0,
        iva=D("16"),
        retenciones=[subcontratos.RetencionDelAlta(subcontratos.RETENCION, D("5"))],
    )
    muros = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Muros")
    subcontratos.editar(
        borrador.creado_por,
        borrador,
        subcontratos.Entra(muros.clave, en_lotes(muros, 3), D("1500")),
        subcontratos.Anticipo(D("500"), HOY),
    )
    contrato_por_autorizar(g, control, edificios=(1,))
    con_cambio = contrato_por_autorizar(g, control, edificios=(2,))
    subcontratos.autorizar(g.direccion, con_cambio)
    subcontratos.proponer_cambio(
        control,
        con_cambio,
        "Sube la retención",
        subcontratos.RetencionNueva("Fondo de garantía", D("5")),
    )
    # Un destajo se estima por semana terminada: lo estimado se autorizó y capturó antes, y el
    # borrador siguiente es el de la semana del 12/10, con lo capturado el 14.
    martes_13, martes_6, miercoles_14 = (DEL_12 + datetime.timedelta(days=d) for d in (1, -6, 2))
    for edificios, dia in (((1,), martes_13), ((2, 3), martes_6)):
        with el_dia(dia):
            elegido = contrato_por_autorizar(
                g, control, posicion="Cimentación", edificios=edificios, retencion=D("5")
            )
            subcontratos.autorizar(g.direccion, elegido)
            capturar_con_foto(memoria, g.residente, g.obra, [g.cimentacion(edificios[0])], 100)
        estimaciones_de_subcontrato.cambiar_periodo(
            elegido.creado_por, elegido, inicio=dia, fin=dia
        )
        enviada = estimaciones_de_subcontrato.enviar(control, elegido)
        if len(edificios) > 1:
            estimaciones_de_subcontrato.autorizar(g.direccion, enviada)
            with el_dia(miercoles_14):
                capturar_con_foto(memoria, g.residente, g.obra, [g.cimentacion(edificios[1])], 100)
            estimaciones_de_subcontrato.agregar_deduccion(
                elegido.creado_por, elegido, texto="Limpieza", monto=D("100")
            )
            estimaciones_de_subcontrato.agregar_devolucion(
                elegido.creado_por, elegido, elegido.retenciones.get(), monto=D("10")
            )


def _cobro(g):
    """Un contrato con el cliente, con todos los lotes, un concepto a mano y otro que cuenta por
    edificio (la Cimentación), y una estimación emitida, de lo a mano."""
    control = control_de_obra(g)
    elegido = contrato_con_el_cliente(g.obra, quien=control)
    contratos_con_el_cliente.agregar_lotes(elegido, vigente.lotes(g.presupuesto))
    cimentacion = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Cimentación")
    ligado(elegido, control, "edificio", [cimentacion])
    banqueta = a_mano(elegido, control)
    emitida = borradores.crear(control, elegido)
    borradores.a_mano(emitida, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    emitir(emitida, control)
    return elegido
