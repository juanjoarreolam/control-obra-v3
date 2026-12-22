"""Siembra una base de demostración para la guía visual de la app (capturas para dirección).

    uv run python scripts/guia/sembrar_demo.py          # en una base vacía y migrada

Arma dos obras ficticias con un presupuesto sintético de Opus (8 viviendas, 7 partidas de control
por vivienda, una de ellas de varios conceptos) y recorre un mes de obra con la misma lógica de la
app: requisiciones, bolsa, cotizaciones y comparativo, pedidos (uno por autorizar), recepciones con
foto, pagos, salidas, traspaso, ajuste y conteo por autorizar, y avance con foto. Todo es
inventado: nombres, montos y proveedores. Nada de esto toca la base real.

Se niega a correr si POSTGRES_DB no termina en «demo» o si la base ya tiene obras, para que nunca
siembre sobre datos de verdad. Necesita el S3 local para las fotos (README, «Fotos»).
"""

import datetime
import io
import os
import sys
import time
import urllib.request
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

import time_machine  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import archivos  # noqa: E402
from almacen import ajustes, conteos, libro, salidas, traspasos, unidades  # noqa: E402
from almacen.models import MotivoDeAjuste  # noqa: E402
from avance import capturas  # noqa: E402
from compras import (  # noqa: E402
    bolsa,
    comparativo,
    cotizaciones,
    empresas,
    pagos,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Condiciones, Precio  # noqa: E402
from compras.insumo_del_pedido import insumos_del_pedido  # noqa: E402
from compras.models import Flete, FormaDePago  # noqa: E402
from compras.requisiciones import PorAgregar  # noqa: E402
from cuentas.models import Contratista, Rol  # noqa: E402
from obras import maistros  # noqa: E402
from obras.asignaciones import asignar_rol  # noqa: E402
from obras.models import Obra  # noqa: E402
from presupuesto import ficha_del_lote, partidas, vigente  # noqa: E402
from presupuesto.models import Insumo, Renglon  # noqa: E402
from presupuesto.opus.archivo import escribir  # noqa: E402
from presupuesto.opus.armado import TablasOpus, armar  # noqa: E402
from presupuesto.publicacion import publicar, subir  # noqa: E402

CONTRASENA = "demo-obra-2026"
# El de Los Fresnos: su versión 2 (sembrar_cortes) trae el mismo, para casar con la obra.
FORK_FRESNOS = "9B7D3E1A-0000-4000-8000-0000000000F2"
ZONA = ZoneInfo("America/Mexico_City")
FUENTE = next(
    (
        ruta
        for ruta in (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
        )
        if Path(ruta).exists()
    ),
    "DejaVuSans.ttf",
)


# ---------------------------------------------------------------------------------------------
# Presupuesto sintético de Opus
# ---------------------------------------------------------------------------------------------

_NATURALEZAS = {
    1: "Materiales",
    2: "Mano de Obra",
    3: "Herramienta",
    5: "Equipo con costo horario",
    6: "Auxiliares",
    7: "Matrices",
}

# id: (clave, descripción, unidad, tipo, costo base). El costo de auxiliares y matrices sale de
# sus componentes.
RECURSOS = {
    101: ("MAT-CEM", "Cemento gris CPC 30R", "bulto", 1, "245"),
    102: ("MAT-ARE", "Arena de río cribada", "m3", 1, "420"),
    103: ("MAT-GRA", 'Grava de 3/4"', "m3", 1, "480"),
    104: ("MAT-VAR", 'Varilla corrugada de 3/8"', "kg", 1, "24.50"),
    105: ("MAT-BLK", "Block hueco de concreto 15x20x40", "pza", 1, "14.80"),
    106: ("MAT-PVC", 'Tubo de PVC sanitario de 4"', "m", 1, "68"),
    107: ("MAT-CAB", "Cable THW-LS cal. 12 AWG", "m", 1, "9.80"),
    108: ("MAT-PIN", "Pintura vinílica blanca", "l", 1, "68"),
    109: ("MAT-PISO", "Piso cerámico de 33x33 cm", "m2", 1, "185"),
    110: ("MAT-ADH", "Adhesivo para piso cerámico", "bulto", 1, "165"),
    201: ("MO-OFI", "Oficial albañil", "jor", 2, "650"),
    202: ("MO-PEON", "Peón", "jor", 2, "420"),
    210: ("CU-ALB", "Cuadrilla oficial + peón", "jor", 2, None),
    301: ("HE-MEN", "Herramienta menor", "(%)mo", 3, "0"),
    501: ("EQ-REV", "Revolvedora de un saco", "hora", 5, "95"),
    601: ("AUX-CON", "Concreto f'c=200 hecho en obra", "m3", 6, None),
    602: ("AUX-MOR", "Mortero cemento-arena 1:4", "m3", 6, None),
    701: ("C-ZAP", "Zapata corrida de concreto armado", "m3", 7, None),
    702: ("C-MURO", "Muro de block de 15 cm asentado con mortero", "m2", 7, None),
    703: ("C-LOSA", "Losa de concreto armado de 10 cm", "m2", 7, None),
    704: ("C-SAN", 'Salida sanitaria con PVC de 4"', "sal", 7, None),
    705: ("C-ELE", "Salida eléctrica con cable cal. 12", "sal", 7, None),
    706: ("C-PIN", "Pintura vinílica a dos manos", "m2", 7, None),
    707: ("C-PISO-PB", "Piso cerámico de 33x33 cm en planta baja", "m2", 7, None),
    708: ("C-PISO-PA", "Piso cerámico de 33x33 cm en planta alta", "m2", 7, None),
}

# dueño: [(componente, cantidad por unidad del dueño)], en orden; 301 va en % de la mano de obra.
MATRICES = {
    210: [(201, "1"), (202, "1")],
    601: [(101, "7"), (102, "0.55"), (103, "0.7")],
    602: [(101, "6.5"), (102, "1.1")],
    701: [(601, "1.05"), (104, "85"), (210, "0.9"), (301, "0.03"), (501, "0.6")],
    702: [(105, "12.5"), (602, "0.02"), (210, "0.12"), (301, "0.03")],
    703: [(601, "0.105"), (104, "9"), (210, "0.15"), (301, "0.03"), (501, "0.08")],
    704: [(106, "6"), (210, "0.5"), (301, "0.03")],
    705: [(107, "18"), (201, "0.15"), (301, "0.03")],
    706: [(108, "0.25"), (201, "0.04"), (301, "0.03")],
    707: [(109, "1.05"), (110, "0.2"), (210, "0.08"), (301, "0.03")],
    708: [(109, "1.05"), (110, "0.2"), (210, "0.08"), (301, "0.03")],
}

# La tabla `ManoDeObra`: categoría → (salario base, FSR); su producto, a centavos, es el costo. La
# cuadrilla va con su costo y FSR 1.
SALARIOS = {201: ("480", "1.354167"), 202: ("315.04", "1.333164")}

# Partidas de cada vivienda: (nombre, [(matriz, cantidad)]).
PARTIDAS = [
    ("Cimentación", [(701, "6.5")]),
    ("Muros", [(702, "145")]),
    ("Losa de azotea", [(703, "52")]),
    ("Instalación hidrosanitaria", [(704, "8")]),
    ("Instalación eléctrica", [(705, "22")]),
    # El piso, partido por planta: en la app se junta en una partida de varios conceptos.
    ("Acabados", [(706, "260"), (707, "24"), (708, "24")]),
]


def _costos() -> tuple[dict[int, D], list[dict]]:
    costos: dict[int, D] = {}
    lineas: list[dict] = []

    def costo(rid: int) -> D:
        if rid in costos:
            return costos[rid]
        base = RECURSOS[rid][4]
        if base is not None:
            costos[rid] = D(base)
            return costos[rid]
        total = D(0)
        mano_de_obra = D(0)
        for comp, cantidad in MATRICES[rid]:
            cantidad = D(cantidad)
            if comp == 301:
                importe = (cantidad * mano_de_obra).quantize(D("0.0001"))
            else:
                importe = cantidad * costo(comp)
                if RECURSOS[comp][3] == 2:
                    mano_de_obra += importe
            total += importe
            lineas.append(
                {
                    "MatrizDeRecursosId": rid,
                    "RecursoId": comp,
                    "Cantidad": cantidad,
                    "Total": importe,
                }
            )
        costos[rid] = total
        return total

    for rid in RECURSOS:
        costo(rid)
    return costos, lineas


def tablas_opus(nombre: str, lotes: int, fork: str) -> TablasOpus:
    costos, componentes = _costos()
    recursos = [
        {
            "RecursoId": rid,
            "Clave": clave,
            "Descripcion": descripcion,
            "UnidadMedida": unidad,
            "TipoRecurso": tipo,
            "Composicion": 2 if rid in MATRICES else 1,
            "CostoUnitario": costos[rid],
            "Naturaleza": _NATURALEZAS[tipo],
        }
        for rid, (clave, descripcion, unidad, tipo, _) in RECURSOS.items()
    ]

    def renglon(rid, padre, indice, nivel, tipo, descripcion=None, recurso=None, **n):
        return {
            "RenglonDePresupuestoId": rid,
            "RenglonPadreId": padre,
            "Indice": indice,
            "Nivel": nivel,
            "TipoRenglonPresupuesto": tipo,
            "ClaveDeRenglon": None,
            "Descripcion": descripcion,
            "UnidadMedida": None,
            "RecursoConceptoId": recurso,
            "Cantidad": D(n.get("cantidad", "0")),
            "PrecioUnitario": D(n.get("pu", "0")),
            "Total": n["total"],
        }

    filas = []
    total_obra = D(0)
    for lote in range(1, lotes + 1):
        base = 1000 * lote
        total_lote = D(0)
        hijos = []
        for i, (partida, conceptos) in enumerate(PARTIDAS, start=1):
            pid = base + 10 * i
            total_partida = D(0)
            for j, (matriz, cantidad) in enumerate(conceptos, start=1):
                importe = D(cantidad) * costos[matriz]
                total_partida += importe
                hijos.append(
                    renglon(
                        pid + j,
                        pid,
                        j,
                        4,
                        2,
                        recurso=matriz,
                        cantidad=cantidad,
                        pu=costos[matriz],
                        total=importe,
                    )
                )
            hijos.append(renglon(pid, base, i, 3, 1, partida, total=total_partida))
            total_lote += total_partida
        filas.append(renglon(base, 3, lote, 2, 1, f"Lote {lote:02d}", total=total_lote))
        filas += hijos
        total_obra += total_lote
    filas = [
        renglon(1, None, 0, -1, 3, nombre, total=total_obra),
        renglon(2, 1, 1, 0, 1, "Presupuesto", total=total_obra),
        renglon(3, 2, 1, 1, 1, "Vivienda horizontal", total=total_obra),
        *filas,
    ]
    return TablasOpus(
        respaldo={
            "Archivo": f"{nombre.lower().replace(' ', '-')}.bak",
            "Sha256": "0" * 64,
            "FamilyGUID": fork[:-1] + "1",
            "RecoveryForkID": fork,
            "BindingID": "1C0D2E3F-0000-4000-8000-000000000003",
            "DatabaseName": f"C:\\OPUS\\{nombre.upper()}.MDF",
            "DatabaseCreationDate": "2026-06-10T09:00:00",
            "BackupFinishDate": "2026-08-28T18:30:00",
        },
        proyecto={
            "ProyectoPropuestaId": 4001,
            "Nombre": nombre,
            "HojaDePresupuestoId": 5001,
            "RenglonRaizId": 1,
            "ImporteTotal": total_obra,
            "Version": "8.0.0.18",
        },
        renglones=filas,
        recursos=recursos,
        componentes=componentes,
        mano_de_obra=[
            *(
                {"RecursoId": rid, "SalarioBase": D(base), "FactorDeSalarioReal": D(fsr)}
                for rid, (base, fsr) in SALARIOS.items()
            ),
            {"RecursoId": 210, "SalarioBase": costos[210], "FactorDeSalarioReal": D(1)},
        ],
    )


# ---------------------------------------------------------------------------------------------
# Fotos de ejemplo (dibujadas: no hay fotos reales de obra en el repo)
# ---------------------------------------------------------------------------------------------


def _imagen(titulo: str, renglones: list[str], fondo: str) -> bytes:
    imagen = Image.new("RGB", (900, 1200), fondo)
    dibujo = ImageDraw.Draw(imagen)
    grande = ImageFont.truetype(FUENTE, 48)
    chica = ImageFont.truetype(FUENTE, 30)
    dibujo.rectangle((60, 60, 840, 1140), fill="#fbfaf6", outline="#5a5a5a", width=4)
    dibujo.text((110, 120), titulo, fill="#1d1d1d", font=grande)
    for i, texto in enumerate(renglones):
        dibujo.text((110, 230 + 70 * i), texto, fill="#333333", font=chica)
        dibujo.line((110, 275 + 70 * i, 790, 275 + 70 * i), fill="#c9c6bc", width=2)
    dibujo.text((110, 1060), "Foto de ejemplo (datos demo)", fill="#8a8578", font=chica)
    salida = io.BytesIO()
    imagen.save(salida, "JPEG", quality=80)
    return salida.getvalue()


def _obra_en_foto(titulo: str, avance: int) -> bytes:
    imagen = Image.new("RGB", (1200, 900), "#9fc3e0")
    dibujo = ImageDraw.Draw(imagen)
    dibujo.rectangle((0, 640, 1200, 900), fill="#b49a74")
    alto = int(420 * avance / 100)
    for fila in range(alto // 40):
        y = 640 - 40 * (fila + 1)
        desfase = 50 if fila % 2 else 0
        for x in range(150 - desfase, 1050, 100):
            dibujo.rectangle((max(x, 150), y, min(x + 96, 1050), y + 36), fill="#a8a7a2")
    dibujo.rectangle((0, 0, 1200, 80), fill="#1b3a2d")
    dibujo.text((30, 18), titulo, fill="white", font=ImageFont.truetype(FUENTE, 36))
    dibujo.text(
        (30, 840),
        "Foto de ejemplo (datos demo)",
        fill="#3b3226",
        font=ImageFont.truetype(FUENTE, 28),
    )
    salida = io.BytesIO()
    imagen.save(salida, "JPEG", quality=80)
    return salida.getvalue()


_sin_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))


_ARRANQUE = (time.time(), time.monotonic())


def _ahora_real() -> datetime.datetime:
    """La hora de verdad, aunque el reloj esté viajando por la historia de la demo."""
    segundos = _ARRANQUE[0] + (time.monotonic() - _ARRANQUE[1])
    return datetime.datetime.fromtimestamp(segundos, datetime.UTC)


class _AlTiempoReal:
    """El almacenamiento de fotos, que firma sus llamadas con la hora de verdad: el S3 rechaza una
    firma con fecha de septiembre aunque la demo esté viajando por ese mes."""

    def __init__(self, base):
        self._base = base

    def __getattr__(self, nombre):
        metodo = getattr(self._base, nombre)

        def llamar(*args, **kwargs):
            with time_machine.travel(_ahora_real(), tick=True):
                return metodo(*args, **kwargs)

        return llamar


if not getattr(archivos._almacenamiento, "al_tiempo_real", False):
    _almacenamiento_de_verdad = archivos._almacenamiento

    def _al_tiempo_real():
        return _AlTiempoReal(_almacenamiento_de_verdad())

    _al_tiempo_real.al_tiempo_real = True
    archivos._almacenamiento = _al_tiempo_real


def subir_foto(prefijo: str, datos: bytes) -> str:
    subida = archivos.subida(prefijo, "image/jpeg", len(datos))
    peticion = urllib.request.Request(
        subida.url, data=datos, method="PUT", headers=subida.cabeceras
    )
    _sin_proxy.open(peticion).read()
    return subida.ficha


def remision(pedido, numero: str, renglones: list[str]) -> str:
    datos = _imagen(f"Remisión {numero}", [str(pedido.proveedor), *renglones], "#e7e2d4")
    return subir_foto(recepciones.prefijo_de_fotos(pedido), datos)


# ---------------------------------------------------------------------------------------------
# La historia
# ---------------------------------------------------------------------------------------------

Usuario = get_user_model()


def el_dia(mes: int, dia: int, hora: int = 9, minuto: int = 0):
    return time_machine.travel(datetime.datetime(2026, mes, dia, hora, minuto, tzinfo=ZONA))


def usuario(username, nombre, apellidos, **campos):
    return Usuario.objects.create_user(
        username=username, password=CONTRASENA, first_name=nombre, last_name=apellidos, **campos
    )


def rol(clave):
    return Rol.objects.get(clave=clave)


def partida(presupuesto, nombre, lote):
    """Por su nombre en la app: «Muros», «Acabados › Pintura», «Acabados › Piso cerámico»."""
    return next(
        p
        for p in vigente.partidas(presupuesto)
        if p.nombre == nombre and p.lote.nombre == f"Lote {lote:02d}"
    )


def insumo(obra, clave):
    return Insumo.objects.get(obra=obra, clave=clave)


def nuevo_pedido(quien, obra, proveedor, empresa, condiciones=""):
    """Con motivo de autorización por si rebasa el umbral (bajo él no se guarda)."""
    return pedidos.crear(
        quien,
        obra,
        proveedor,
        empresa,
        pedidos.propuesta(obra, proveedor),
        condiciones=condiciones,
        motivo_de_autorizacion="Se pide completo para no detener el frente.",
    )


def todo(pedido):
    """Cada renglón del pedido (uno por insumo y lote) con todo lo pedido."""
    return {r: r.cantidad for r in pedido.renglones.all()}


def requisicion(quien, obra, cargos):
    """`cargos`: [(partidas, [PorAgregar])]. Crea, agrega y envía."""
    req = requisiciones.crear(quien, obra)
    for partidas_, por_agregar in cargos:
        requisiciones.agregar_varios(req, partidas_, por_agregar)
    return requisiciones.enviar(quien, req).requisicion


def sembrar():
    nombre_db = settings.DATABASES["default"]["NAME"]
    if not nombre_db.endswith("demo"):
        sys.exit(f"La base «{nombre_db}» no termina en «demo»: no siembro nada.")
    if Obra.objects.exists():
        sys.exit("La base ya tiene obras: la demo se siembra sobre una base vacía y migrada.")

    with el_dia(8, 28):
        admin = usuario("administrador", "Laura", "Robledo", es_administrador=True)
        direccion = usuario("direccion", "Ricardo", "Salazar Ortiz")
        control = usuario("control", "Lucía", "Bermúdez Rivas")
        residente = usuario("residente", "Héctor", "Ramírez Galindo")
        residente2 = usuario("residente2", "Ana Sofía", "Treviño Morales")
        compras_ = usuario("compras", "Mariana", "Quiñones Leal")
        almacen = usuario("almacen", "Jesús", "Solís Herrera")
        conta = usuario("contabilidad", "Paola", "Cárdenas Ibarra")
        cuadrilla = Contratista.objects.create(
            nombre="Albañilería Hermanos Reyes",
            contacto="Rubén Reyes Pacheco",
            telefono="618 145 2290",
        )
        electrico = Contratista.objects.create(
            nombre="Instalaciones Eléctricas Rocha",
            contacto="Arturo Rocha Medina",
            telefono="618 220 7413",
            rfc="IER190303EF4",
        )

        fresnos = Obra.objects.create(
            nombre="Residencial Los Fresnos",
            fecha_de_corte=datetime.date(2026, 9, 1),
            umbral_de_autorizacion=D("60000.00"),
            domicilio="Calle Fresno s/n, Fracc. Los Fresnos, Durango, Dgo.",
        )
        mezquital = Obra.objects.create(
            nombre="Villas del Mezquital",
            fecha_de_corte=datetime.date(2026, 9, 1),
            umbral_de_autorizacion=D("60000.00"),
            domicilio="Av. Mezquital 1200, Durango, Dgo.",
        )
        asignar_rol(admin, direccion, rol("direccion"), None)
        asignar_rol(admin, control, rol("control-de-obra"), None)
        asignar_rol(admin, compras_, rol("compras"), None)
        asignar_rol(admin, conta, rol("contabilidad"), None)
        asignar_rol(admin, almacen, rol("almacenista"), fresnos)
        asignar_rol(admin, almacen, rol("almacenista"), mezquital)
        asignar_rol(admin, residente, rol("residente"), fresnos)
        asignar_rol(admin, residente2, rol("residente"), mezquital)
        # La mano de obra propia que no es de un contratista se captura con su maistro mayor.
        maistro = maistros.dar_de_alta(
            control, "Rogelio Cárdenas Soto", categoria="Albañil", obras=[fresnos, mezquital]
        )

    with el_dia(8, 29, 10):
        publicados = []
        for obra, nombre, proyecto, viviendas, fork in (
            (fresnos, "los-fresnos", "Los Fresnos", 8, FORK_FRESNOS),
            (mezquital, "mezquital", "Mezquital", 4, "9B7D3E1A-0000-4000-8000-0000000000E2"),
        ):
            opus = tablas_opus(f"{proyecto} {viviendas} viviendas", viviendas, fork)
            archivo = subir(admin, obra, f"{nombre}.presupuesto.json.gz", escribir(armar(opus)))
            version = publicar(admin, archivo, nivel_de_lotificacion=2).version
            publicados.append(version.presupuesto)
        p_fresnos, p_mezquital = publicados

    with el_dia(8, 31, 11):
        # Rama modelo, Lote 01: cinco agrupadores y, de «Acabados», la pintura como concepto
        # (ADR 0018). En Los Fresnos los dos pisos se colocan y se pagan juntos: una partida de
        # varios conceptos (ADR 0020). En Villas del Mezquital quedan sin partida, por juntar.
        for presupuesto in (p_fresnos, p_mezquital):
            renglon = {
                r.opus_id: r
                for r in Renglon.objects.filter(
                    presupuesto=presupuesto, opus_id__in=[1010, 1020, 1030, 1040, 1050, 1061]
                )
            }
            partidas.elegir(
                control, presupuesto, list(renglon.values()), nombres={renglon[1061]: "Pintura"}
            )
        pisos = Renglon.objects.filter(presupuesto=p_fresnos, opus_id__in=[1062, 1063])
        juntada = partidas.juntar(
            control, p_fresnos, list(pisos.order_by("opus_id")), "Piso cerámico"
        )
        # La de la rama modelo y sus 7 réplicas, todas con sus dos pisos.
        assert len(juntada.creadas) == 8 and not juntada.sin_casar and not juntada.ya_ocupados
        # La ficha de los lotes de Los Fresnos: dos manzanas del plano y dos etapas de entrega,
        # para que los filtros y el «Agrupar por» tengan qué agrupar.
        manzanas = [ficha_del_lote.nueva_manzana(fresnos, f"Manzana {n}") for n in (1, 2)]
        etapas = [ficha_del_lote.nueva_etapa(fresnos, f"Etapa {n}") for n in (1, 2)]
        for lote in vigente.lotes(p_fresnos):
            n = int(lote.nombre.split()[-1])
            ficha_del_lote.cambiar(lote, manzana=manzanas[n > 4], etapa=etapas[n > 6])

    F = lambda clave: insumo(fresnos, clave)  # noqa: E731
    P = lambda nombre, *lotes: [partida(p_fresnos, nombre, n) for n in lotes]  # noqa: E731

    with el_dia(9, 1, 9):
        empresa = empresas.dar_de_alta(
            admin,
            "Inmobiliaria Zafiro SA de CV",
            clave="CIMA",
            rfc="IZA190202CD3",
            domicilio="Durango, Dgo.",
        )
        cementos = proveedores.dar_de_alta(compras_, "Aceros y Cementos del Norte")
        agregados = proveedores.dar_de_alta(compras_, "Materiales y Agregados La Laguna")
        ferre = proveedores.dar_de_alta(compras_, "Ferretería Industrial Durango")
        blockera = proveedores.dar_de_alta(compras_, "Blockera del Valle del Arboleda")
        pinturas = proveedores.dar_de_alta(compras_, "Pinturas y Recubrimientos Victoria")
        electricos = proveedores.dar_de_alta(compras_, "Material Eléctrico del Centro")
        ton = unidades.definir(compras_, F("MAT-VAR"), "tonelada", D("1000"))
        cubeta = unidades.definir(compras_, F("MAT-PIN"), "cubeta 19 l", D("19"))
        rollo = unidades.definir(compras_, F("MAT-CAB"), "rollo 100 m", D("100"))
        tramo = unidades.definir(compras_, F("MAT-PVC"), "tramo 6 m", D("6"))

    # R-1: cimentación de los lotes 1 a 4.
    with el_dia(9, 2, 8, 40):
        r1 = requisicion(
            residente,
            fresnos,
            [
                (
                    P("Cimentación", 1, 2, 3, 4),
                    [
                        PorAgregar(F("MAT-CEM"), D("188")),
                        PorAgregar(F("MAT-ARE"), D("14.8")),
                        PorAgregar(F("MAT-GRA"), D("18.8")),
                        PorAgregar(F("MAT-VAR"), D("2.20"), unidad=ton),
                    ],
                )
            ],
        )

    with el_dia(9, 3, 10):
        cotizaciones.capturar(
            compras_,
            fresnos,
            cementos,
            [Precio(F("MAT-CEM"), D("238")), Precio(F("MAT-VAR"), D("23900"), unidad=ton)],
            condiciones=Condiciones(
                dias_de_entrega=2,
                forma_de_pago=FormaDePago.CREDITO,
                dias_de_credito=30,
                vigencia=datetime.date(2026, 9, 30),
            ),
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            agregados,
            [
                Precio(F("MAT-ARE"), D("395")),
                Precio(F("MAT-GRA"), D("455")),
                Precio(F("MAT-CEM"), D("251")),
            ],
            condiciones=Condiciones(
                dias_de_entrega=1, flete=Flete.INCLUIDO, forma_de_pago=FormaDePago.CONTADO
            ),
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            ferre,
            [Precio(F("MAT-VAR"), D("24650"), unidad=ton), Precio(F("MAT-ARE"), D("430"))],
        )
        for item, proveedor in (
            (F("MAT-CEM"), cementos),
            (F("MAT-VAR"), cementos),
            (F("MAT-ARE"), agregados),
            (F("MAT-GRA"), agregados),
        ):
            comparativo.elegir(compras_, item, proveedor)
        pedido_cem = nuevo_pedido(
            compras_, fresnos, cementos, empresa, "Entrega en obra. Crédito a 30 días."
        )
        pedido_agr = nuevo_pedido(compras_, fresnos, agregados, empresa, "Flete incluido.")

    with el_dia(9, 3, 17, 20):
        pedidos.autorizar(direccion, pedido_cem)

    with el_dia(9, 5, 9, 15):
        recepciones.recibir(
            almacen,
            pedido_cem,
            todo(pedido_cem),
            ficha_de_la_foto=remision(
                pedido_cem, "A-4821", ["Cemento gris 188 bultos", 'Varilla 3/8" 2.2 ton']
            ),
            remision="A-4821",
        )
        recepciones.recibir(
            almacen,
            pedido_agr,
            todo(pedido_agr),
            ficha_de_la_foto=remision(pedido_agr, "1187", ["Arena 14.8 m3", "Grava 18.8 m3"]),
            remision="1187",
        )

    with el_dia(9, 12, 12):
        pagos.registrar(
            conta,
            pedido_agr,
            fecha=datetime.date(2026, 9, 12),
            monto=pedido_agr.total,
            referencia="SPEI 0912-4471",
            folio_de_factura="LL-20931",
        )
        pagos.registrar(
            conta,
            pedido_cem,
            fecha=datetime.date(2026, 9, 12),
            monto=(pedido_cem.total / 2).quantize(D("0.01")),
            referencia="SPEI 0912-4472",
            folio_de_factura="ACN-8812",
        )

    # Salidas a la cimentación y avance.
    salidas_cim = [
        (9, 6, 1, "MAT-CEM", "47"),
        (9, 6, 1, "MAT-ARE", "3.7"),
        (9, 6, 1, "MAT-GRA", "4.7"),
        (9, 6, 1, "MAT-VAR", "550"),
        (9, 9, 2, "MAT-CEM", "47"),
        (9, 9, 2, "MAT-ARE", "3.7"),
        (9, 9, 2, "MAT-GRA", "4.7"),
        (9, 9, 2, "MAT-VAR", "550"),
        # El lote 3 se pasa de su explosión de cemento: la salida queda «fuera de explosión».
        (9, 15, 3, "MAT-CEM", "50"),
        (9, 15, 3, "MAT-VAR", "540"),
        (9, 15, 3, "MAT-ARE", "3.7"),
    ]
    for mes, dia, lote, clave, cantidad in salidas_cim:
        with el_dia(mes, dia, 7, 30 + lote):
            salidas.registrar(
                almacen, F(clave), P("Cimentación", lote)[0], D(cantidad), recibe=cuadrilla
            )

    def avance(mes, dia, nombre, lotes, paso, foto=None, comentario=""):
        # Subir el paso pide foto: sin título, la de la partida en su primer lote.
        foto = foto or f"Lote {lotes[0]:02d} · {nombre}"
        with el_dia(mes, dia, 18):
            cargos = P(nombre, *lotes)
            fotos = [subir_foto(capturas.prefijo_de_fotos(fresnos), _obra_en_foto(foto, paso))]
            capturas.capturar(
                residente,
                fresnos,
                cargos,
                paso,
                fotos=fotos,
                comentario=comentario,
                maistro=maistro,
            )

    avance(9, 8, "Cimentación", [1], 50)
    avance(9, 11, "Cimentación", [1], 100, "Lote 01 · Cimentación", "Colado terminado.")
    avance(9, 12, "Cimentación", [2], 75)
    avance(9, 17, "Cimentación", [2], 100)
    avance(9, 19, "Cimentación", [3], 50)
    avance(10, 2, "Cimentación", [3], 75, comentario="Falta curar el último tramo.")

    # R-2: muros, instalaciones y acabados (con un renglón que rebasa el saldo).
    with el_dia(9, 22, 9):
        r2 = requisiciones.crear(residente, fresnos)
        requisiciones.agregar_varios(
            r2,
            P("Muros", 1, 2),
            [
                PorAgregar(F("MAT-BLK"), D("3600")),
                PorAgregar(F("MAT-CEM"), D("36")),
                PorAgregar(F("MAT-ARE"), D("6.2")),
            ],
        )
        requisiciones.agregar_varios(
            r2,
            P("Instalación hidrosanitaria", 1, 2),
            [
                PorAgregar(F("MAT-PVC"), D("16"), unidad=tramo),
            ],
        )
        requisiciones.agregar_varios(
            r2,
            P("Instalación eléctrica", 1, 2),
            [
                PorAgregar(
                    F("MAT-CAB"),
                    D("10"),
                    unidad=rollo,
                    motivo="Incluye las acometidas a los tableros, que no vienen en el proyecto.",
                ),
            ],
        )
        requisiciones.agregar_varios(
            r2, P("Acabados › Pintura", 1), [PorAgregar(F("MAT-PIN"), D("3"), unidad=cubeta)]
        )
        requisiciones.agregar_varios(
            r2, P("Acabados › Piso cerámico", 1), [PorAgregar(F("MAT-PISO"), D("50"))]
        )
        requisiciones.enviar(residente, r2)

    with el_dia(9, 23, 10, 30):
        piso = r2.renglones.get(insumo__clave="MAT-PISO")
        requisiciones.rechazar_renglon(
            compras_,
            piso,
            "Falta definir el modelo de piso con proyecto; requisítalo cuando esté definido.",
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            blockera,
            [Precio(F("MAT-BLK"), D("13.90"))],
            condiciones=Condiciones(
                dias_de_entrega=3, forma_de_pago=FormaDePago.CREDITO, dias_de_credito=15
            ),
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            agregados,
            [
                Precio(F("MAT-BLK"), D("14.60")),
                Precio(F("MAT-ARE"), D("395")),
                Precio(F("MAT-CEM"), D("249")),
            ],
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            cementos,
            [Precio(F("MAT-CEM"), D("238"))],
            # Los días de crédito con que vencen las facturas de su pedido (spec #35).
            condiciones=Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=30),
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            electricos,
            [
                Precio(F("MAT-CAB"), D("965"), unidad=rollo),
                Precio(F("MAT-PVC"), D("392"), unidad=tramo),
            ],
            condiciones=Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=15),
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            ferre,
            [
                Precio(F("MAT-CAB"), D("1010"), unidad=rollo),
                Precio(F("MAT-PVC"), D("405"), unidad=tramo),
            ],
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            pinturas,
            [Precio(F("MAT-PIN"), D("1180"), unidad=cubeta)],
            condiciones=Condiciones(
                dias_de_entrega=3,
                flete=Flete.INCLUIDO,
                forma_de_pago=FormaDePago.CREDITO,
                dias_de_credito=30,
                vigencia=datetime.date(2026, 11, 30),
                otras="Color blanco ostión.",
            ),
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            ferre,
            [Precio(F("MAT-PIN"), D("1250"), unidad=cubeta)],
        )
        for item, proveedor in (
            (F("MAT-BLK"), blockera),
            (F("MAT-ARE"), agregados),
            (F("MAT-CEM"), cementos),
            (F("MAT-CAB"), electricos),
            (F("MAT-PVC"), electricos),
        ):
            comparativo.elegir(compras_, item, proveedor)
        pedido_ele = nuevo_pedido(compras_, fresnos, electricos, empresa)
        pedido_are = nuevo_pedido(compras_, fresnos, agregados, empresa, "Flete incluido.")
        pedido_cem2 = nuevo_pedido(compras_, fresnos, cementos, empresa)

    with el_dia(9, 26, 9, 40):
        # Del cable llegan 6 de los 10 rollos y se reparten como en Recibir (ADR 0027,
        # `recepciones.repartir`): en el orden del insumo del pedido, sobre lo que le falta a cada
        # renglón. El lote 1 queda completo, el lote 2 con 1 de 5 y el pedido, por recibir.
        [cable] = [
            i for i in insumos_del_pedido(pedido_ele.renglones.all()) if i.insumo.clave == "MAT-CAB"
        ]
        llego = {r: r.cantidad for r in pedido_ele.renglones.all() if r.insumo.clave != "MAT-CAB"}
        ya = recepciones.recibido(pedido_ele)
        faltan = [(r, recepciones.por_recibir(r, ya.get(r.pk, D("0")))) for r in cable.renglones]
        llego |= recepciones.repartir(faltan, D("6"))
        recepciones.recibir(
            almacen,
            pedido_ele,
            llego,
            ficha_de_la_foto=remision(
                pedido_ele, "MEC-3302", ['Tubo PVC 4" 16 tramos', "Cable cal. 12 6 rollos"]
            ),
            remision="MEC-3302",
            nota="Faltan 4 rollos de cable; llegan la otra semana.",
        )
        recibido = recepciones.recibido(pedido_ele)
        # En el orden del árbol: el lote 1 y luego el lote 2.
        en_el_arbol = [r for lote in cable.lotes for r in lote.renglones]
        assert [recibido.get(r.pk) for r in en_el_arbol] == [D("5"), D("1")]
        recepciones.recibir(
            almacen,
            pedido_are,
            todo(pedido_are),
            ficha_de_la_foto=remision(pedido_are, "1240", ["Arena 6.2 m3"]),
            remision="1240",
        )
        recepciones.recibir(
            almacen,
            pedido_cem2,
            todo(pedido_cem2),
            ficha_de_la_foto=remision(pedido_cem2, "A-4950", ["Cemento gris 36 bultos"]),
            remision="A-4950",
        )

    with el_dia(10, 1, 13):
        pagos.registrar(
            conta,
            pedido_are,
            fecha=datetime.date(2026, 10, 1),
            monto=pedido_are.total,
            referencia="SPEI 1001-5102",
        )

    for mes, dia, lote, clave, cantidad in [
        (9, 29, 1, "MAT-CEM", "18"),
        (9, 29, 1, "MAT-ARE", "3.1"),
        (10, 5, 2, "MAT-CEM", "18"),
        (10, 5, 2, "MAT-ARE", "3"),
    ]:
        with el_dia(mes, dia, 7, 45):
            salidas.registrar(almacen, F(clave), P("Muros", lote)[0], D(cantidad), recibe=cuadrilla)
    with el_dia(9, 30, 8, 10):
        salidas.registrar(
            almacen,
            F("MAT-PVC"),
            P("Instalación hidrosanitaria", 1)[0],
            D("8"),
            recibe=residente,
            unidad=tramo,
        )
        salidas.registrar(
            almacen,
            F("MAT-CAB"),
            P("Instalación eléctrica", 1)[0],
            D("3"),
            recibe=electrico,
            unidad=rollo,
            nota="Para la acometida y los circuitos de planta baja.",
        )

    avance(9, 30, "Muros", [1], 25, "Lote 01 · Muros", "Arranque de muros en planta baja.")
    avance(10, 9, "Muros", [1], 50, "Lote 01 · Muros")
    avance(10, 14, "Muros", [1], 75, "Lote 01 · Muros", "Falta cerramiento y pretil.")
    avance(10, 9, "Muros", [2], 25)
    avance(10, 16, "Muros", [2], 50, "Lote 02 · Muros")
    avance(10, 6, "Instalación hidrosanitaria", [1], 50)
    avance(10, 12, "Instalación eléctrica", [1], 25)

    # Pendientes que la guía muestra: un pedido de block por autorizar, un ajuste y un conteo.
    with el_dia(10, 13, 10):
        r3 = requisicion(
            residente,
            fresnos,
            [
                (
                    P("Muros", 3, 4),
                    [PorAgregar(F("MAT-BLK"), D("3600"))],
                )
            ],
        )
        cotizaciones.capturar(
            compras_,
            fresnos,
            blockera,
            [Precio(F("MAT-BLK"), D("13.90"))],
            condiciones=Condiciones(
                dias_de_entrega=3, forma_de_pago=FormaDePago.CREDITO, dias_de_credito=15
            ),
        )
    with el_dia(10, 14, 11, 30):
        # Junta lo pendiente de R-2 y R-3: 7,200 piezas sobre el umbral.
        pedido_blk = nuevo_pedido(
            compras_, fresnos, blockera, empresa, "Entrega en dos exhibiciones. Crédito a 15 días."
        )

    with el_dia(10, 15, 16):
        ajustes.solicitar(
            almacen,
            F("MAT-ARE"),
            D("1.5"),
            en_mas=False,
            motivo=MotivoDeAjuste.MERMA,
            detalle="Arena arrastrada por la lluvia del 14 de octubre.",
        )

    with el_dia(10, 17, 8, 15):
        conteo = conteos.crear(almacen, fresnos)
        # Lo contado: el cemento y la grava cuadran y faltan 35 kg de varilla.
        for clave, diferencia in (("MAT-CEM", "0"), ("MAT-VAR", "35"), ("MAT-GRA", "0")):
            renglon = conteos.agregar(almacen, conteo, F(clave))
            conteos.contar(almacen, renglon, libro.existencia(F(clave)) - D(diferencia))
        conteos.terminar(almacen, conteo)

    # Bolsa de la obra y un traspaso en tránsito a Villas del Mezquital.
    with el_dia(10, 16, 9):
        bolsa.pedir(
            residente,
            fresnos,
            "Cinta de precaución amarilla",
            "rollo 300 m",
            D("4"),
            nota="Para delimitar la zona de colado.",
        )
        bolsa.pedir(residente, fresnos, "Guantes de carnaza", "par", D("24"))
    with el_dia(10, 17, 15):
        traspasos.enviar(
            almacen,
            fresnos,
            mezquital,
            [traspasos.PorEnviar(F("MAT-CEM"), D("20"))],
            nota="Préstamo para el arranque de cimentación en Mezquital.",
        )

    # Un borrador abierto del residente, para mostrar la captura.
    with el_dia(10, 19, 8):
        borrador = requisiciones.crear(residente, fresnos)
        requisiciones.agregar_varios(
            borrador,
            P("Losa de azotea", 1),
            [
                PorAgregar(F("MAT-CEM"), D("38")),
                PorAgregar(F("MAT-VAR"), D("460")),
            ],
        )

    import sembrar_cortes

    sembrar_cortes.sembrar()

    print("Demo sembrada.")
    print(f"  Obras: {fresnos} (pk {fresnos.pk}), {mezquital} (pk {mezquital.pk})")
    print(f"  Pedido por autorizar: {pedido_blk} (pk {pedido_blk.pk}) ${pedido_blk.total:,.2f}")
    print(f"  Requisiciones: {r1}, {r2}, {r3}; borrador {borrador.pk}")
    print(
        f"  Usuarios (contraseña «{CONTRASENA}»): administrador, direccion, control, "
        "residente, residente2, compras, almacen, contabilidad, recursoshumanos"
    )


if __name__ == "__main__":
    sembrar()
