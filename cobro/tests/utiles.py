"""Contratos inventados para las pruebas de cobro (nunca datos reales del cliente)."""

import datetime
from decimal import Decimal

from django.utils import timezone

import archivos
from avance import capturas
from avance.tests.utiles import el_maistro
from cobro import catalogo, contratos, emision, estimaciones, firmantes
from cobro.models import Contrato, Firmante, FotoDeLaEstimacion, PlanoDeConjunto
from cobro.tests.imagenes import png
from compras.models import Empresa
from obras.tests.utiles import crear_usuario
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto


def ligado(elegido, quien, unidad_de_conteo, posiciones, *, clave="4.2.1", **datos):
    """Un concepto del contrato que cuenta por `unidad_de_conteo`, ligado a esas posiciones."""
    datos = {
        "grupo": "4.2 Obra civil",
        "descripcion": "Muros",
        "unidad": unidad_de_conteo.upper(),
        "cantidad": Decimal("100"),
        "precio_alzado": Decimal("1000"),
        **datos,
    }
    concepto = catalogo.agregar(
        quien, elegido, clave=clave, unidad_de_conteo=unidad_de_conteo, **datos
    )
    catalogo.ligar(concepto, [p.clave for p in posiciones])
    return concepto


def a_mano(elegido, quien, clave="9.1", precio=Decimal("350"), cantidad=Decimal("250")):
    """Un concepto del contrato sin unidad de conteo: se estima a mano."""
    return catalogo.agregar(
        quien,
        elegido,
        clave=clave,
        grupo="9 Urbanización",
        descripcion="Banqueta",
        unidad="M2",
        cantidad=cantidad,
        precio_alzado=precio,
    )


def capturar(archivos_en_memoria, obra, quien, lote, posiciones, paso=100, **opciones):
    """Lleva al `paso` las partidas de esas posiciones en el lote (con la fecha de hoy), con una
    foto de avance si alguna sube."""
    cargos = [p for posicion in posiciones for p in posicion.partidas if p.lote_id == lote.pk]
    opciones = {"motivo": "Corrección", **opciones, "maistro": el_maistro(obra)}
    if any(actual < paso for actual in capturas.pasos(cargos).values()):
        return capturar_con_foto(archivos_en_memoria, quien, obra, cargos, paso, **opciones)
    return capturas.capturar(quien, obra, cargos, paso, **opciones)


def firmantes_y_planos(estimacion):
    """Completa lo que pide emitir y la prueba no trae, menos las fotos: los dos firmantes y un
    plano en cada concepto estimado. Necesita el bucket en memoria."""
    contrato = estimacion.contrato
    for papel, firmante in firmantes.de(contrato):
        if firmante is None:
            Firmante.objects.create(
                contrato=contrato,
                papel=papel,
                nombre=f"Firmante {papel.label}",
                cargo="Firma",
                firma=archivos.guardar("firmas/", png(60, 20), "image/png"),
            )
    for c in estimaciones.de(estimacion).estimados:
        if c.sin_plano:
            plano = contrato.planos.first() or PlanoDeConjunto.objects.create(
                contrato=contrato,
                nombre="Conjunto",
                archivo=archivos.guardar("planos/", png(300, 200), "image/png"),
                subido_por=estimacion.creada_por,
                subido_en=timezone.now(),
            )
            c.concepto.planos.add(plano)


def emitir(estimacion, quien=None):
    """Emite la estimación con el servicio real (`cobro.emision`), completando antes lo que
    pide y la prueba no trae: los dos firmantes, y una foto y un plano en cada concepto
    estimado. Necesita el bucket en memoria (lo pone `cobro/tests/conftest.py`)."""
    firmantes_y_planos(estimacion)
    for c in estimaciones.de(estimacion).estimados:
        if c.sin_foto:
            FotoDeLaEstimacion.objects.create(
                estimacion=estimacion,
                concepto=c.concepto,
                clave=archivos.guardar("fotos/", png(80, 60), "image/png"),
            )
    return emision.emitir(quien or estimacion.creada_por, estimacion)


def banda_sin_cuenta(html: str, marca: str) -> str:
    """La etiqueta de la banda (`marca`: data-banda o data-sub-banda), sin su cuenta."""
    banda = elemento(html, marca)
    return texto(banda.replace(elemento(banda, "[data-cuenta]"), ""))


def arbol_de_ligadas(html: str) -> list:
    """[(prototipo, [(nivel, [partida])])] de un bloque de partidas ligadas
    (`cobro/_partidas_ligadas.html`): las bandas y el nombre de cada partida."""
    return [
        (
            banda_sin_cuenta(prototipo, "[data-banda]"),
            [
                (
                    banda_sin_cuenta(nivel, "[data-sub-banda]"),
                    [
                        texto(elemento(p, "[data-nombre-de-la-partida]"))
                        for p in elementos(nivel, "[data-partida-ligada]")
                    ],
                )
                for nivel in elementos(prototipo, "[data-nivel]")
            ],
        )
        for prototipo in elementos(html, "[data-prototipo]")
    ]


def en_la_estimacion(estimacion, concepto) -> estimaciones.EnLaEstimacion:
    """Lo que la estimación trae de ese concepto: sus unidades, su importe, sus fotos."""
    return next(c for c in estimaciones.de(estimacion).conceptos if c.concepto.pk == concepto.pk)


def empresa() -> Empresa:
    return Empresa.objects.get_or_create(
        clave="CVA", defaults={"nombre": "Constructora del Valle de Ayala", "rfc": "CVA100101XY9"}
    )[0]


def contrato(obra, numero: str = "INF-0001", *, quien=None, **datos) -> Contrato:
    """Un contrato de `obra` con datos redondos; `datos` cambia los que haga falta."""
    datos = {
        "empresa": empresa(),
        "inicio": datetime.date(2026, 10, 1),
        "fin": datetime.date(2027, 9, 30),
        "monto_original": Decimal("10000000.00"),
        "viviendas": 48,
        "retencion": Decimal("5"),
        **datos,
    }
    if quien is None:
        quien = crear_usuario(f"capturista-{numero}")
    return contratos.dar_de_alta(quien, obra, numero=numero, **datos)
