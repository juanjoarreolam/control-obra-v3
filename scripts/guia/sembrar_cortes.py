"""Completa la demo con lo que entró después del primer sembrado: el programa semanal, los
contratos con contratistas y su avance capturado, el cobro al cliente con el programa de entregas,
la nómina de la mano de obra propia, las unidades de compra compartidas por clave, lo comprado
contra la bolsa de la obra, una versión 2 del presupuesto subida y sin publicar y las facturas
de los proveedores (`sembrar_facturas.py`).

    uv run python scripts/guia/sembrar_cortes.py     # sobre una base ya sembrada por sembrar_demo

`sembrar_demo.py` la llama al terminar; correrla sola sirve para repetir solo esta parte. Igual que
aquella, usa los servicios de la app y viaja por el calendario: las actividades se programan en
las semanas en que eran editables, así que el cumplimiento, la reprogramación sugerida y las
estimaciones salen de lo que de verdad pasó. Todo es inventado.
"""

import datetime
import io
import sys
import urllib.request
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sembrar_demo as base
import sembrar_facturas
from PIL import Image, ImageDraw

import archivos
from almacen import unidades
from avance import capturas
from avance.models import CapturaDeAvance
from cobro import borradores, catalogo, emision, firmantes
from cobro import contratos as del_cobro
from cobro import estimaciones as estimaciones_al_cliente
from cobro.models import Papel
from compras import bolsa, pedidos, recepciones
from compras.models import Empresa, Proveedor
from cuentas.models import Contratista
from nomina import previa, semanal
from obras import maistros
from obras.asignaciones import asignar_rol
from obras.models import Maistro, Obra
from presupuesto import publicacion, vigente
from presupuesto.models import ArchivoSubido, Presupuesto
from presupuesto.opus.archivo import escribir
from presupuesto.opus.armado import armar
from programa import actividades, entregas, semanas
from programa import propuestas as del_programa
from programa.reglas import Cambio
from subcontratos import contratos, estimaciones, pagos
from subcontratos.models import TipoDeContrato

el_dia = base.el_dia
Usuario = base.Usuario


class Demo:
    """Lo ya sembrado, vuelto a encontrar en la base."""

    def __init__(self):
        self.fresnos = Obra.objects.get(nombre="Residencial Los Fresnos")
        self.mezquital = Obra.objects.get(nombre="Villas del Mezquital")
        self.p_fresnos = Presupuesto.objects.get(obra=self.fresnos)
        self.p_mezquital = Presupuesto.objects.get(obra=self.mezquital)
        for nombre in (
            "administrador",
            "direccion",
            "control",
            "residente",
            "residente2",
            "compras",
            "almacen",
            "contabilidad",
        ):
            setattr(self, nombre, Usuario.objects.get(username=nombre))
        self.reyes = Contratista.objects.get(nombre="Albañilería Hermanos Reyes")
        self.rocha = Contratista.objects.get(nombre="Instalaciones Eléctricas Rocha")

    def partida(self, nombre, lote, mezquital=False):
        return base.partida(self.p_mezquital if mezquital else self.p_fresnos, nombre, lote)

    def cambios(self, nombre, lote, semanas_y_pasos):
        partida = self.partida(nombre, lote)
        return [Cambio(partida, partida.lote, semana, paso) for semana, paso in semanas_y_pasos]


def lunes(mes, dia):
    return datetime.date(2026, mes, dia)


# ---------------------------------------------------------------------------------------------
# Usuarios nuevos
# ---------------------------------------------------------------------------------------------


def usuarios_nuevos(d: Demo):
    with el_dia(8, 28, 12):
        d.rrhh = base.usuario("recursoshumanos", "Gabriela", "Mendoza Aranda")
        asignar_rol(d.administrador, d.rrhh, base.rol("recursos-humanos"), None)


# ---------------------------------------------------------------------------------------------
# Programa semanal
# ---------------------------------------------------------------------------------------------


def programa(d: Demo):
    """Lo que el residente programó semana a semana, en las semanas en que podía."""
    obra = d.fresnos

    # Lunes 14 de septiembre: las semanas del 21/9 al 12/10 son las editables.
    with el_dia(9, 14, 9, 30):
        cambios = d.cambios(
            "Cimentación",
            3,
            [(lunes(9, 21), 50), (lunes(9, 28), 75), (lunes(10, 5), 75), (lunes(10, 12), 100)],
        )
        actividades.guardar(d.residente, obra, cambios)

    # Lunes 28 de septiembre: editables del 5/10 al 26/10.
    with el_dia(9, 28, 9, 30):
        cambios = (
            d.cambios("Muros", 1, [(lunes(10, 5), 50), (lunes(10, 12), 75), (lunes(10, 19), 100)])
            + d.cambios("Muros", 2, [(lunes(10, 5), 25), (lunes(10, 12), 50), (lunes(10, 19), 75)])
            + d.cambios(
                "Instalación hidrosanitaria",
                1,
                [(lunes(10, 5), 50), (lunes(10, 12), 75), (lunes(10, 19), 100)],
            )
            + d.cambios(
                "Instalación eléctrica",
                1,
                [(lunes(10, 12), 50)],
            )
        )
        actividades.guardar(d.residente, obra, cambios)

    # Martes 13 de octubre: editables del 19/10 al 9/11. Se suman lotes y la semana que sigue.
    with el_dia(10, 13, 9, 30):
        cambios = (
            d.cambios("Muros", 2, [(lunes(10, 26), 100)])
            + d.cambios("Muros", 3, [(lunes(10, 19), 25), (lunes(10, 26), 50), (lunes(11, 2), 75)])
            + d.cambios("Muros", 4, [(lunes(10, 26), 25), (lunes(11, 2), 50)])
            + d.cambios("Instalación hidrosanitaria", 1, [(lunes(10, 26), 100)])
            + d.cambios("Instalación hidrosanitaria", 2, [(lunes(10, 26), 50), (lunes(11, 2), 100)])
            + d.cambios("Instalación eléctrica", 2, [(lunes(10, 26), 25), (lunes(11, 2), 50)])
            + d.cambios("Losa de azotea", 1, [(lunes(10, 26), 50), (lunes(11, 2), 100)])
            + d.cambios("Cimentación", 4, [(lunes(10, 26), 50), (lunes(11, 2), 100)])
        )
        actividades.guardar(d.residente, obra, cambios)


def propuesta_de_requisicion(d: Demo):
    """El martes 20 el residente genera la requisición que propone el programa de la semana que
    sigue."""
    with el_dia(10, 20, 9, 15):
        siguiente = semanas.en_curso(d.fresnos).siguiente()
        d.propuesta = del_programa.generar(d.fresnos, siguiente)


# ---------------------------------------------------------------------------------------------
# Versión 2 de Los Fresnos, subida y sin publicar
# ---------------------------------------------------------------------------------------------

V2_DE_LOS_FRESNOS = "los-fresnos-v2.presupuesto.json.gz"


def version_2_por_revisar(d: Demo):
    """El 20/10 el administrador sube la versión 2 de Los Fresnos y la deja sin publicar, para
    revisarla: el Lote 07 se entrega sin piso y el piso de planta alta del Lote 08 pasa a otro
    agrupador. Así la revisión dice qué conceptos salen de la partida de varios conceptos. Nadie
    más la ve: no cambia la vigente ni da pendientes."""
    opus = base.tablas_opus("Los Fresnos 8 viviendas", 8, base.FORK_FRESNOS)
    filas = [dict(f) for f in opus.renglones if f["RenglonDePresupuestoId"] not in (7062, 7063)]
    por_id = {f["RenglonDePresupuestoId"]: f for f in filas}
    # El concepto movido conserva su ID: si no, contaría como retirado más uno nuevo.
    por_id[8063].update(RenglonPadreId=8070, Indice=1)
    filas.append(
        {
            **por_id[8060],
            "RenglonDePresupuestoId": 8070,
            "Indice": 7,
            "Descripcion": "Acabados planta alta",
        }
    )
    hijos: dict = {}
    for fila in filas:
        hijos.setdefault(fila["RenglonPadreId"], []).append(fila)

    def total(fila):
        """Un agrupador (o la raíz) suma lo de sus hijos."""
        if fila["TipoRenglonPresupuesto"] != 2:
            fila["Total"] = sum(
                (total(h) for h in hijos.get(fila["RenglonDePresupuestoId"], [])), D(0)
            )
        return fila["Total"]

    v2 = replace(
        opus,
        renglones=filas,
        proyecto={**opus.proyecto, "ImporteTotal": total(por_id[1])},
        respaldo={**opus.respaldo, "BackupFinishDate": "2026-10-19T17:45:00"},
    )
    with el_dia(10, 20, 11):
        if ArchivoSubido.objects.filter(obra=d.fresnos, nombre=V2_DE_LOS_FRESNOS).exists():
            return
        archivo = publicacion.subir(
            d.administrador, d.fresnos, V2_DE_LOS_FRESNOS, escribir(armar(v2))
        )
        revision = publicacion.revisar(archivo)
        assert not revision.errores, revision.errores
        assert len(revision.conceptos_que_salen) == 2, revision.conceptos_que_salen


# ---------------------------------------------------------------------------------------------
# Unidades de compra compartidas por clave (ADR 0019)
# ---------------------------------------------------------------------------------------------


def unidades_compartidas(d: Demo):
    """El administrador revisa en septiembre las cuatro unidades del arranque. En octubre Villas
    del Mezquital da de alta la pieza de varilla, que Los Fresnos ya ve; el almacenista da de alta
    la tonelada de cemento con un factor equivocado y compras propone corregirlo; el residente
    agrega «viaje» al catálogo, sin unidad todavía. Nada se captura en las unidades nuevas: cada
    captura cambia la unidad con que arranca la siguiente, y las tomas de la propuesta y de las
    existencias no deben moverse."""

    def unidad(obra, clave, nombre):
        return next(
            u
            for u in unidades.de(base.insumo(obra, clave))
            if unidades.mismo_nombre(u.nombre, nombre)
        )

    with el_dia(9, 2, 12):
        for clave, nombre in (
            ("MAT-VAR", "tonelada"),
            ("MAT-PIN", "cubeta 19 l"),
            ("MAT-CAB", "rollo 100 m"),
            ("MAT-PVC", "tramo 6 m"),
        ):
            unidades.revisar(d.administrador, unidad(d.fresnos, clave, nombre), obra=d.fresnos)
    with el_dia(10, 8, 9, 30):
        unidades.definir(d.residente2, base.insumo(d.mezquital, "MAT-VAR"), "pza", D("6.72"))
    with el_dia(10, 12, 11):
        tonelada = unidades.definir(
            d.almacen, base.insumo(d.fresnos, "MAT-CEM"), "tonelada", D("25")
        )
    with el_dia(10, 14, 17):
        unidades.agregar_nombre(d.residente, "viaje", obra=d.fresnos)
    with el_dia(10, 16, 10):
        unidades.proponer(
            d.compras,
            tonelada,
            D("20"),
            "El CPC 30R viene en bultos de 50 kg: una tonelada son 20 bultos, no 25.",
            obra=d.fresnos,
        )


# ---------------------------------------------------------------------------------------------
# Contratos con contratistas
# ---------------------------------------------------------------------------------------------


def posicion(presupuesto, nombre):
    return next(p for p in vigente.posiciones(presupuesto) if p.nombre == nombre)


def en_lotes(posicion_, *numeros):
    nombres = {f"Lote {n:02d}" for n in numeros}
    return [p for p in posicion_.partidas if p.lote.nombre in nombres]


def foto_de_avance(partida, titulo, paso):
    return base.subir_foto(
        capturas.prefijo_de_fotos(partida.presupuesto.obra), base._obra_en_foto(titulo, paso)
    )


def contratos_con_contratistas(d: Demo):
    """El destajo de muros con Hermanos Reyes (con cambios, avance, estimaciones y pagos) y un
    subcontrato eléctrico que aún espera autorización.

    El destajo se paga a 7 días de autorizada cada estimación: su estimación 2, autorizada el 13 de
    octubre, vence el 20 y sale vencida en Pagos el día de la guía (`servidor.HOY`)."""
    obra = d.fresnos
    muros = posicion(d.p_fresnos, "Muros")
    electrica = posicion(d.p_fresnos, "Instalación eléctrica")

    with el_dia(9, 25, 11):
        d.destajo = contratos.dar_de_alta(
            d.residente,
            obra,
            tipo=TipoDeContrato.DESTAJO,
            contratista=d.reyes,
            empresa=Empresa.objects.get(clave="CIMA"),
            dias_de_credito=7,
            iva=D("16"),
            retenciones=[contratos.RetencionDelAlta(contratos.RETENCION, D("5"))],
        )
        contratos.editar(
            d.residente,
            d.destajo,
            contratos.Entra(muros.clave, en_lotes(muros, 1, 2, 3, 4), D("21000")),
            contratos.Anticipo(D("15000"), lunes(9, 28)),
        )
        contratos.enviar(d.residente, d.destajo)
    with el_dia(9, 28, 9):
        contratos.autorizar(d.direccion, d.destajo)
        # Lo de Reyes ya no lleva maistro: era mano de obra del contratista, y lleva su marca
        # (sin ninguno de los dos, nómina lo contaría «sin maistro», como lo de antes del corte 7).
        CapturaDeAvance.objects.filter(
            partida__in=[p for p in muros.partidas], maistro__isnull=False
        ).update(maistro=None, de_contratista=True)

    # Un cambio ya autorizado: se suman dos viviendas.
    with el_dia(10, 8, 10):
        suman = contratos.proponer_cambio(
            d.residente,
            d.destajo,
            "Se suman las viviendas 5 y 6 al destajo de muros.",
            contratos.Entra(muros.clave, en_lotes(muros, 5, 6)),
        )
    with el_dia(10, 9, 9):
        contratos.autorizar_cambio(d.direccion, suman)

    # Las estimaciones semanales del destajo, con la semana terminada como periodo.
    with el_dia(10, 5, 10):
        d.estimacion_1 = estimaciones.enviar(d.residente, d.destajo)
    with el_dia(10, 6, 9):
        estimaciones.autorizar(d.direccion, d.estimacion_1)
    with el_dia(10, 7, 12):
        anticipo = pagos.saldo_por_pagar(d.destajo)
        pagos.registrar(
            d.contabilidad,
            d.destajo,
            fecha=lunes(10, 7),
            monto=anticipo,
            referencia="SPEI 1007-8841",
            folio_de_factura="F-2217",
        )
    with el_dia(10, 8, 12):
        pagos.registrar(
            d.contabilidad,
            d.destajo,
            estimacion=d.estimacion_1,
            fecha=lunes(10, 8),
            monto=pagos.saldo_por_pagar(d.destajo, d.estimacion_1),
            referencia="SPEI 1008-3350",
        )
    with el_dia(10, 12, 10):
        d.estimacion_2 = estimaciones.enviar(d.residente, d.destajo)
    with el_dia(10, 13, 9):
        estimaciones.autorizar(d.direccion, d.estimacion_2)

    # El residente captura el avance de Reyes: es del contratista, sin maistro.
    l4 = d.partida("Muros", 4)
    with el_dia(10, 16, 17):
        capturas.capturar(
            d.residente,
            obra,
            [l4],
            25,
            fotos=[foto_de_avance(l4, "Lote 04 · Muros", 25)],
            comentario="Arrancamos el desplante de la planta baja.",
        )

    # Un cambio de precio que propone control de obra y espera a dirección.
    with el_dia(10, 19, 9):
        d.cambio_pendiente = contratos.proponer_cambio(
            d.control,
            d.destajo,
            "Sube el precio por el alza del block: de $21,000 a $22,500 por vivienda.",
            contratos.Precio(muros.clave, D("22500")),
        )
    with el_dia(10, 19, 10):
        d.estimacion_3 = estimaciones.enviar(d.residente, d.destajo)

    # El subcontrato eléctrico, enviado y por autorizar.
    with el_dia(10, 19, 12):
        d.subcontrato = contratos.dar_de_alta(
            d.residente,
            obra,
            tipo=TipoDeContrato.SUBCONTRATO,
            contratista=d.rocha,
            empresa=Empresa.objects.get(clave="CIMA"),
            dias_de_credito=15,
            iva=D("16"),
            retenciones=[contratos.RetencionDelAlta(contratos.RETENCION, D("5"))],
        )
        contratos.editar(
            d.residente,
            d.subcontrato,
            contratos.Entra(
                electrica.clave, en_lotes(electrica, 1, 2, 3, 4, 5, 6, 7, 8), D("8500")
            ),
            contratos.Anticipo(D("20000"), lunes(10, 26)),
        )
        contratos.enviar(d.residente, d.subcontrato)


def subcontrato_del_mezquital(d: Demo):
    """El subcontrato hidrosanitario de Villas del Mezquital con Hidráulica Cumbres, autorizado,
    para que Pagos enseñe lo que se debe de otra obra: su anticipo va en dos exhibiciones y solo
    la primera está pagada, y su estimación 1 está autorizada y sin pagar.

    Al día de la guía (miércoles 4 de noviembre, `servidor.HOY`, semana del 2 al 8) la estimación
    vence el 5, a 15 días de autorizada: esta semana; la segunda exhibición, el 20 de noviembre:
    después. Fechas fijas, como el resto de la demo: no dependen del día en que se siembra. Va en
    otra obra para no mover los números ni los estados de los contratos de Los Fresnos, que
    `capturas.py` busca."""
    obra = d.mezquital
    hidro = posicion(d.p_mezquital, "Instalación hidrosanitaria")

    with el_dia(10, 12, 10):
        cumbres = Contratista.objects.create(
            nombre="Hidráulica y Gas Cumbres",
            contacto="Esteban Cumbres Villa",
            telefono="618 301 4417",
        )
        d.subcontrato_del_mezquital = contratos.dar_de_alta(
            d.residente2,
            obra,
            tipo=TipoDeContrato.SUBCONTRATO,
            contratista=cumbres,
            empresa=Empresa.objects.get(clave="CIMA"),
            dias_de_credito=15,
            iva=D("16"),
            retenciones=[contratos.RetencionDelAlta(contratos.RETENCION, D("5"))],
        )
        contratos.editar(
            d.residente2,
            d.subcontrato_del_mezquital,
            contratos.Entra(hidro.clave, en_lotes(hidro, 1, 2, 3, 4), D("9800")),
            contratos.Anticipo(D("8000"), lunes(10, 14)),
            contratos.Anticipo(D("8000"), lunes(11, 20)),
        )
        contratos.enviar(d.residente2, d.subcontrato_del_mezquital)
    with el_dia(10, 13, 9, 30):
        contratos.autorizar(d.direccion, d.subcontrato_del_mezquital)

    # Contabilidad paga la primera exhibición del anticipo; la segunda queda por pagar.
    with el_dia(10, 14, 12):
        pagos.registrar(
            d.contabilidad,
            d.subcontrato_del_mezquital,
            fecha=lunes(10, 14),
            monto=D("9280.00"),  # los 8,000 con IVA
            referencia="SPEI 1014-2206",
            folio_de_factura="HC-118",
        )

    l1, l2 = (d.partida("Instalación hidrosanitaria", n, mezquital=True) for n in (1, 2))
    with el_dia(10, 16, 17):
        capturas.capturar(
            d.residente2,
            obra,
            [l1, l2],
            50,
            fotos=[foto_de_avance(l1, "Lote 01 · Instalación hidrosanitaria", 50)],
            comentario="Ramaleo de agua fría y caliente en planta baja.",
        )
    with el_dia(10, 20, 10):
        d.estimacion_del_mezquital = estimaciones.enviar(d.residente2, d.subcontrato_del_mezquital)
    with el_dia(10, 21, 9):
        estimaciones.autorizar(d.direccion, d.estimacion_del_mezquital)


# ---------------------------------------------------------------------------------------------
# Archivos de ejemplo
# ---------------------------------------------------------------------------------------------


def _png(imagen) -> bytes:
    salida = io.BytesIO()
    imagen.save(salida, "PNG")
    return salida.getvalue()


def firma_de_ejemplo() -> bytes:
    imagen = Image.new("RGBA", (420, 140), (255, 255, 255, 0))
    dibujo = ImageDraw.Draw(imagen)
    trazo = [(20, 95), (60, 40), (85, 100), (110, 35), (140, 100), (190, 55), (230, 95), (300, 50)]
    dibujo.line(trazo, fill=(24, 36, 110, 255), width=4, joint="curve")
    dibujo.line([(20, 118), (330, 112)], fill=(24, 36, 110, 255), width=2)
    return _png(imagen)


def plano_de_ejemplo() -> bytes:
    letra = base.ImageFont.truetype(base.FUENTE, 34)
    imagen = Image.new("RGB", (1600, 1000), "#f4f1e8")
    dibujo = ImageDraw.Draw(imagen)
    dibujo.rectangle((40, 40, 1560, 960), outline="#2b2b2b", width=4)
    dibujo.rectangle((40, 440, 1560, 560), fill="#cfcabb")  # calle Fresno
    dibujo.text((660, 485), "CALLE FRESNO", fill="#2b2b2b", font=letra)
    for fila, y in enumerate((120, 600)):
        for col in range(4):
            x = 120 + col * 360
            dibujo.rectangle((x, y, x + 300, y + 280), fill="#e3dccb", outline="#2b2b2b", width=3)
            dibujo.rectangle((x + 60, y + 90, x + 240, y + 250), fill="#c9bfa5", outline="#2b2b2b")
            n = fila * 4 + col + 1
            dibujo.text((x + 80, y + 20), f"LOTE {n:02d}", fill="#2b2b2b", font=letra)
    dibujo.text(
        (60, 965), "Plano de conjunto, Residencial Los Fresnos (datos demo)", fill="#2b2b2b"
    )
    return _png(imagen)


def subir_archivo(prefijo: str, datos: bytes, tipo: str, formato) -> str:
    """Sube un archivo al bucket con una URL firmada, como lo haría el navegador."""
    subida = archivos.subida(prefijo, tipo, len(datos), formato=formato)
    peticion = urllib.request.Request(
        subida.url, data=datos, method="PUT", headers=subida.cabeceras
    )
    base._sin_proxy.open(peticion).read()
    return subida.ficha


# ---------------------------------------------------------------------------------------------
# Avance que faltaba
# ---------------------------------------------------------------------------------------------


def colado_del_lote_3(d: Demo):
    """La cimentación del lote 3 termina a media semana del 12 de octubre, como se programó."""
    rogelio = Maistro.objects.get(nombre="Rogelio Cárdenas Soto")
    partida = d.partida("Cimentación", 3)
    with el_dia(10, 15, 18):
        capturas.capturar(
            d.residente,
            d.fresnos,
            [partida],
            100,
            fotos=[foto_de_avance(partida, "Lote 03 · Cimentación", 100)],
            comentario="Colado de la última zapata.",
            maistro=rogelio,
        )


# ---------------------------------------------------------------------------------------------
# Cobro al cliente
# ---------------------------------------------------------------------------------------------

GRUPOS_DEL_CATALOGO = {"1": "1 Obra civil", "2": "2 Instalaciones", "3": "3 Acabados"}
# «Acabados» se cobra como uno, pero en la app son dos partidas: la pintura y el piso.
LIGADAS = {"Acabados": ("Acabados › Pintura", "Acabados › Piso cerámico")}


def cobro_al_cliente(d: Demo):
    """El contrato con el cliente, su catálogo, una estimación emitida y el borrador que sigue."""
    obra = d.fresnos
    posiciones = {p.nombre: p for p in vigente.posiciones(d.p_fresnos)}
    empresa = Empresa.objects.get(clave="CIMA")

    with el_dia(9, 2, 10):
        d.cliente = del_cobro.dar_de_alta(
            d.control,
            obra,
            numero="INF-2026-0418",
            empresa=empresa,
            inicio=lunes(9, 1),
            fin=datetime.date(2027, 3, 31),
            monto_original=D("2207500.00"),
            viviendas=8,
            retencion=D("5"),
        )
        del_cobro.agregar_lotes(d.cliente, vigente.lotes(d.p_fresnos))
        del_cobro.agregar_anticipo(d.cliente, numero="1", fecha=lunes(9, 4), monto=D("441500.00"))
    with el_dia(9, 3, 11):
        d.conceptos = {}
        for clave, nombre, precio in (
            ("1.1", "Cimentación", "38500"),
            ("1.2", "Muros", "78000"),
            ("1.3", "Losa de azotea", "41000"),
            ("2.1", "Instalación hidrosanitaria", "22500"),
            ("2.2", "Instalación eléctrica", "21000"),
            ("3.1", "Acabados", "64000"),
        ):
            concepto = catalogo.agregar(
                d.control,
                d.cliente,
                clave=clave,
                grupo=GRUPOS_DEL_CATALOGO[clave[0]],
                descripcion=nombre,
                unidad="VIV",
                cantidad=D("8"),
                precio_alzado=D(precio),
                unidad_de_conteo="edificio",
            )
            ligadas = LIGADAS.get(nombre, (nombre,))
            catalogo.ligar(concepto, [posiciones[n].clave for n in ligadas])
            d.conceptos[nombre] = concepto
        d.conceptos["Banquetas"] = catalogo.agregar(
            d.control,
            d.cliente,
            clave="9.1",
            grupo="9 Urbanización",
            descripcion="Banquetas de concreto",
            unidad="M2",
            cantidad=D("250"),
            precio_alzado=D("350"),
        )

    # El administrador da de alta a quienes firman, con la imagen de su firma.
    with el_dia(9, 3, 16):
        for papel, nombre, cargo in (
            (Papel.REALIZO, "Ing. Lucía Bermúdez Rivas", "Control de obra, CIMA"),
            (Papel.AUTORIZO, "Arq. Mauricio Fuentes Lara", "Supervisor del cliente"),
        ):
            ficha = subir_archivo(
                firmantes.prefijo_de_firmas(d.cliente),
                firma_de_ejemplo(),
                "image/png",
                archivos.FIRMAS,
            )
            firmantes.guardar(
                d.administrador, d.cliente, papel, nombre=nombre, cargo=cargo, ficha=ficha
            )
        ficha = subir_archivo(
            del_cobro.prefijo_de_planos(d.cliente),
            plano_de_ejemplo(),
            "image/png",
            archivos.PLANOS,
        )
        d.plano = del_cobro.subir_plano(
            d.control, d.cliente, nombre="Conjunto Los Fresnos", ficha=ficha
        )
        for concepto in d.conceptos.values():
            catalogo.asignar_planos(concepto, [d.plano])

    # Estimación 1: septiembre completo, emitida el 1 de octubre.
    with el_dia(10, 1, 10):
        e1 = borradores.crear(d.control, d.cliente)
        borradores.cambiar(e1, inicio=lunes(9, 1), fin=lunes(9, 30), viviendas=None)
        borradores.a_mano(
            e1,
            d.conceptos["Banquetas"],
            volumen=D("60"),
            renglones=[
                ("Frente de los lotes 1 a 4", D("36")),
                ("Calle Fresno, lado norte", D("24")),
            ],
        )
        for fila in estimaciones_al_cliente.de(e1).estimados:
            ficha = base.subir_foto(
                borradores.prefijo_de_fotos(e1),
                base._obra_en_foto(f"{fila.concepto.descripcion} · septiembre", 100),
            )
            borradores.subir_fotos(e1, fila.concepto, [ficha])
    with el_dia(10, 1, 12):
        d.estimacion_cliente_1 = emision.emitir(d.control, e1)

    # La que sigue queda en borrador, con lo terminado del 1 al 15 de octubre.
    with el_dia(10, 20, 9, 40):
        e2 = borradores.crear(d.control, d.cliente)
        borradores.cambiar(e2, inicio=lunes(10, 1), fin=lunes(10, 15), viviendas=None)
        borradores.a_mano(
            e2,
            d.conceptos["Banquetas"],
            volumen=D("48"),
            renglones=[
                ("Frente de los lotes 5 a 8", D("30")),
                ("Calle Fresno, lado sur", D("18")),
            ],
        )
        d.borrador_cliente = e2


# ---------------------------------------------------------------------------------------------
# Programa de entregas
# ---------------------------------------------------------------------------------------------


def programa_de_entregas(d: Demo):
    """Las fechas comprometidas con el cliente, con un cambio y dos viviendas ya vencidas."""
    lotes = {lote.nombre: lote for lote in vigente.lotes(d.p_fresnos)}
    nombres = [f"Lote {n:02d}" for n in range(1, 9)]
    with el_dia(9, 3, 17):
        entregas.comprometer(
            d.control, d.cliente, [lotes[n] for n in nombres[:2]], datetime.date(2026, 10, 16)
        )
        entregas.comprometer(
            d.control, d.cliente, [lotes[n] for n in nombres[2:4]], datetime.date(2026, 10, 30)
        )
        entregas.comprometer(
            d.control, d.cliente, [lotes[n] for n in nombres[4:]], datetime.date(2026, 11, 27)
        )
    with el_dia(10, 12, 12):
        entregas.comprometer(
            d.control,
            d.cliente,
            [lotes["Lote 03"], lotes["Lote 04"]],
            datetime.date(2026, 11, 13),
            "El cliente pidió mover la entrega por la lluvia de octubre.",
        )


# ---------------------------------------------------------------------------------------------
# Mano de obra propia
# ---------------------------------------------------------------------------------------------


def mano_de_obra_propia(d: Demo):
    """La nómina semanal por maistro mayor que captura recursos humanos."""
    obra = d.fresnos
    rogelio = Maistro.objects.get(nombre="Rogelio Cárdenas Soto")
    with el_dia(8, 29, 9):
        efrain = maistros.dar_de_alta(
            d.rrhh, "Efraín Lozano Pérez", categoria="Fierrero", obras=[obra, d.mezquital]
        )
    with el_dia(9, 1, 17):
        previa.guardar(d.rrhh, obra, datetime.date(2026, 8, 31), D("18500.00"))
    semanas_pagadas = [
        (9, 11, D("11800")),
        (9, 18, D("5100")),
        (9, 25, D("3500")),
        (10, 2, D("1900")),
        (10, 9, D("3000")),
        (10, 16, D("2200")),
    ]
    for mes, dia, monto in semanas_pagadas:
        with el_dia(mes, dia, 17):
            montos = {rogelio: monto}
            if (mes, dia) >= (10, 2):
                montos[efrain] = D("1450")
            semanal.guardar(d.rrhh, obra, semanas.en_curso(obra), montos)


def bolsa_de_la_obra(d: Demo):
    """Lo que compras compra contra la bolsa de Los Fresnos, para el reporte de la bolsa: cascos y
    lentes en un pedido a Ferretería que llega en dos entregas (el sábado 17 y el lunes 19, en dos
    semanas de la obra) y un arnés que el residente cancela. B-1 y B-2 (cinta y guantes) siguen por
    pedir. Todo queda recibido y el pedido cerrado, para no sumar pendientes de almacén ni cambiar
    el pedido emitido de las tomas; lo comprometido no rebasa la bolsa, que avisaría a compras y a
    dirección. Va después del 16/10 9:00, cuando se pidieron B-1 y B-2: el folio es consecutivo."""
    obra = d.fresnos
    if bolsa.articulos(obra).filter(descripcion="Casco de seguridad blanco").exists():
        return
    ferreteria = Proveedor.objects.get(nombre="Ferretería Industrial Durango")
    empresa = Empresa.objects.get(clave="CIMA")
    with el_dia(10, 16, 10, 30):
        cascos = bolsa.pedir(
            d.residente,
            obra,
            "Casco de seguridad blanco",
            "pieza",
            D("10"),
            nota="Para la cuadrilla que entra a muros del lote 4.",
        )
        lentes = bolsa.pedir(d.residente, obra, "Lentes de seguridad claros", "pieza", D("20"))
    with el_dia(10, 16, 12):
        pedido = pedidos.crear(
            d.compras,
            obra,
            ferreteria,
            empresa,
            [
                pedidos.Renglon(cascos, D("10"), D("145.00")),
                pedidos.Renglon(lentes, D("20"), D("38.50")),
            ],
            condiciones="Entrega en obra. Contado.",
        )
    de_cascos = pedido.renglones.get(articulo=cascos)
    de_lentes = pedido.renglones.get(articulo=lentes)
    with el_dia(10, 17, 9, 30):
        recepciones.recibir(
            d.almacen,
            pedido,
            {de_cascos: D("10"), de_lentes: D("12")},
            ficha_de_la_foto=base.remision(
                pedido, "FID-7781", ["Casco blanco 10 pzas", "Lentes claros 12 pzas"]
            ),
            remision="FID-7781",
            nota="Faltan 8 lentes; llegan el lunes.",
        )
    with el_dia(10, 19, 8, 30):
        arnes = bolsa.pedir(d.residente, obra, "Arnés de cuerpo completo", "pieza", D("2"))
    with el_dia(10, 19, 9, 30):
        recepciones.recibir(
            d.almacen,
            pedido,
            {de_lentes: D("8")},
            ficha_de_la_foto=base.remision(pedido, "FID-7809", ["Lentes claros 8 pzas"]),
            remision="FID-7809",
        )
    with el_dia(10, 19, 16):
        bolsa.cancelar(d.residente, arnes, "Lo trae Instalaciones Eléctricas Rocha para su gente.")


def sembrar():
    d = Demo()
    usuarios_nuevos(d)
    programa(d)
    contratos_con_contratistas(d)
    subcontrato_del_mezquital(d)
    colado_del_lote_3(d)
    cobro_al_cliente(d)
    programa_de_entregas(d)
    mano_de_obra_propia(d)
    propuesta_de_requisicion(d)
    unidades_compartidas(d)
    bolsa_de_la_obra(d)
    version_2_por_revisar(d)
    sembrar_facturas.sembrar_facturas(d)
    print(
        "Cortes sembrados: programa, contratistas, cobro, entregas, nómina, propuesta, "
        "unidades compartidas, bolsa de la obra, versión 2 por revisar y facturas de proveedores."
    )
    return d


if __name__ == "__main__":
    sembrar()
