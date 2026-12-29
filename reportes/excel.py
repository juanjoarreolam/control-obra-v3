"""El Excel de las vistas del reporte de costo, del reporte de la bolsa y del de ahorro de compra:
un libro de una hoja con las mismas columnas, filas, totales y filtros que la pantalla, armado
desde lo que devuelve `reportes.costo`, `reportes.de_la_bolsa` o `reportes.ahorro_de_compra`
(nunca desde la plantilla HTML) y con las notas de `reportes.notas`, para que pantalla y Excel no
se separen.

    de_la_obra(reporte: costo.DeLaObra) -> bytes
    por_partida(reporte: costo.PorPartida) -> bytes
    por_semana(reporte: costo.PorSemana) -> bytes
    de_la_bolsa(reporte: reportes.de_la_bolsa.DeLaBolsa) -> bytes
    de_ahorro_de_compra(reporte: reportes.ahorro_de_compra.AhorroDeCompra) -> bytes

Sin formato especial: el encabezado de la tabla principal en la primera fila, las otras tablas
debajo, cada una tras una fila vacía con su encabezado, y al final los datos del reporte (obra,
vista, el día del acumulado y filtros) y sus notas. Los importes van como números a centavos y los
porcentajes a un decimal, como en la pantalla; las fechas, como fechas; sin fórmulas. Todo sin
IVA salvo lo que dice «con IVA». Se arma en memoria; nada se guarda. La hoja es la común
(`presupuesto.hoja_de_excel`): un `Decimal` es un importe y un `PorCiento`, un porcentaje.
"""

from almacen import cifras
from almacen.entre_obras import DelInsumo
from presupuesto import partidas as de_partidas
from presupuesto import vigente
from presupuesto.hoja_de_excel import Hoja, PorCiento
from reportes import ahorro_de_compra, costo, notas
from reportes.de_la_bolsa import DeLaBolsa


def de_la_obra(reporte: costo.DeLaObra) -> bytes:
    hoja = Hoja("Obra")
    hoja.fila(
        "Tipo de insumo",
        "Presupuesto",
        "Ganado",
        "Real",
        "Real menos ganado",
        "Desviación %",
        "Nota",
    )
    for del_costo in (*reporte.renglones, reporte.total):
        hoja.fila(*_del_renglon(del_costo))

    de_la_obra = notas.de_la_obra(reporte)
    if de_la_obra.cuadre:
        _bloque(hoja, de_la_obra.cuadre)
    else:
        hoja.vacia()
    hoja.fila(*de_la_obra.pagado)
    if de_la_obra.entre_obras:
        _entre_obras(hoja, reporte.entre_obras, de_la_obra.entre_obras)
    if de_la_obra.bolsa:
        _bloque(hoja, de_la_obra.bolsa)

    al_pie = []
    hoja.vacia()
    if reporte.devengados:
        hoja.fila("Contrato", "Contratista", "Tipo", "Devengado", "Estimado", "Pagado con IVA")
        for del_contrato in reporte.devengados:
            contrato = del_contrato.contrato
            hoja.fila(
                contrato.folio,
                contrato.contratista.nombre,
                contrato.get_tipo_display(),
                del_contrato.devengado,
                del_contrato.estimado,
                del_contrato.pagado,
            )
        al_pie.append(de_la_obra.devengados)
    else:
        hoja.fila("Contrato")
        hoja.fila(de_la_obra.devengados)

    nomina = reporte.nomina
    hoja.vacia()
    hoja.fila("Nómina", "Importe")
    hoja.fila("Nómina previa", nomina.previa)
    hoja.fila("Semanales", nomina.semanales)
    hoja.fila("Cuotas de mano de obra", nomina.cuotas)
    hoja.fila("Total", nomina.total)
    hoja.fila("Hasta la semana del", nomina.hasta_la_semana.inicio)

    if de_la_obra.entre_obras:
        al_pie.append(de_la_obra.entre_obras.nota)
    _datos_del_reporte(hoja, reporte, "Obra", al_pie=[*al_pie, de_la_obra.redondeo_de_opus])
    return hoja.bytes()


def por_partida(reporte: costo.PorPartida) -> bytes:
    hoja = Hoja("Por partida")
    hoja.fila(
        "Partida de control",
        "Del presupuesto",
        "Presupuesto",
        "Avance %",
        "Ganado",
        "Real",
        "Real menos ganado",
        "Desviación %",
        "Mano de obra ganada",
        "Nota",
        # Después de las de antes, para no moverlas: las claves de la partida y su lote.
        "Lote",
        "Etiqueta de ubicación",
        "Manzana",
        "Etapa",
    )
    for fila in reporte.partidas:
        lote = fila.lote
        hoja.fila(
            fila.nombre,
            fila.partida.presupuesto.nombre,
            fila.presupuesto,
            None if fila.fuera_de_la_vigente else fila.paso,
            fila.ganado,
            fila.real,
            fila.diferencia,
            PorCiento(fila.desviacion),
            fila.mano_de_obra,
            fila.nota,
            _del_lote(fila),
            _etiqueta(fila),
            None if lote is None or lote.manzana is None else lote.manzana.nombre,
            None if lote is None or lote.etapa is None else lote.etapa.nombre,
        )
    total = reporte.total
    hoja.fila(
        total.nombre,
        None,
        total.presupuesto,
        None,
        total.ganado,
        total.real,
        total.diferencia,
        PorCiento(total.desviacion),
        reporte.mano_de_obra,
    )

    de_la_vista = notas.por_partida(reporte)
    # El tipo, solo si se filtró por él (como en la pantalla, que lo ofrece solo con los dos).
    filtros = [("Tipo de presupuesto", reporte.tipo.label)] if reporte.tipo else []
    filtros += [
        ("Presupuesto", reporte.presupuesto.nombre if reporte.presupuesto else "Todos"),
        ("Lote", reporte.lote.nombre if reporte.lote else "Todos"),
    ]
    al_pie = [
        de_la_vista.sin_partidas,
        de_la_vista.pendientes,
        de_la_vista.real,
        de_la_vista.mano_de_obra,
    ]
    _datos_del_reporte(
        hoja,
        reporte,
        "Por partida",
        filtros=filtros,
        al_pie=al_pie,
        de_toda_la_obra=not reporte.filtrado,
    )
    return hoja.bytes()


def _del_lote(fila: costo.DeLaPartida) -> str | None:
    """El nombre de su lote o, sin lote en un presupuesto con lotes, el rótulo con que la
    pantalla la agrupa: `FUERA_DE_LOS_LOTES`. Sin lotes, nada."""
    if fila.lote is not None:
        return fila.lote.nombre
    if fila.partida.presupuesto.nivel_de_lotificacion is not None:
        return de_partidas.FUERA_DE_LOS_LOTES
    return None


def _etiqueta(fila: costo.DeLaPartida) -> str | None:
    """Su etiqueta de ubicación o, sin ella, el rótulo de lo sin etiqueta
    (`etiqueta_o_rotulo`). La que una versión dejó fuera de los lotes no lo tiene, así que sin
    etiqueta la celda va vacía."""
    return fila.partida.etiqueta_o_rotulo or None


def por_semana(reporte: costo.PorSemana) -> bytes:
    de_la_vista = notas.por_semana(reporte)
    hoja = Hoja("Por semana")
    hoja.fila(
        "Semana del",
        "Al",
        "Ganado",
        "Real",
        "Real menos ganado",
        "Ganado acumulado",
        "Real acumulado",
        "% físico de la obra",
        "% de costo",
    )
    for fila in reporte.filas:
        hoja.fila(
            fila.semana.inicio if fila.semana else de_la_vista.antes_de_la_app,
            fila.semana.fin if fila.semana else None,
            fila.ganado,
            fila.real,
            fila.diferencia,
            fila.ganado_acumulado,
            fila.real_acumulado,
            PorCiento(fila.fisico),
            PorCiento(fila.de_costo),
        )

    antes = reporte.antes_de_la_app
    hoja.vacia()
    hoja.fila(de_la_vista.antes_de_la_app, "Importe")
    hoja.fila("Ganado del saldo inicial de avance", antes.ganado)
    hoja.fila("Compras previas", antes.compras_previas)
    hoja.fila("Menos lo que seguía en el almacén al hacer el inventario inicial", antes.descontado)
    hoja.fila("Nómina previa", antes.nomina_previa)
    hoja.fila("Cuotas de mano de obra", antes.cuotas)
    hoja.fila("Consumo previo del inventario inicial", antes.inventario_inicial)
    hoja.fila("Lo que los contratos ya traían estimado", antes.ya_estimado)
    hoja.fila("Gastos indirectos", antes.gastos_indirectos)

    filtros = [("Presupuesto total", reporte.presupuesto)]
    al_pie = [
        de_la_vista.sin_semanas,
        de_la_vista.no_entra,
        de_la_vista.semanas,
        de_la_vista.porcentajes,
    ]
    _datos_del_reporte(hoja, reporte, "Por semana", filtros=filtros, al_pie=al_pie)
    return hoja.bytes()


def de_la_bolsa(reporte: DeLaBolsa) -> bytes:
    de_la_vista = notas.de_la_bolsa(reporte)
    hoja = Hoja("Bolsa")
    hoja.fila("Presupuesto", "Insumo", "Importe")
    for grupo in reporte.por_presupuesto:
        for herramienta in grupo.filas:
            insumo = herramienta.insumo
            hoja.fila(
                grupo.clave.nombre, f"{insumo.clave} {insumo.descripcion}", herramienta.importe
            )
        hoja.fila(f"Subtotal de {grupo.clave.nombre}", None, grupo.subtotal)
    if reporte.por_presupuesto:
        hoja.fila(notas.TOTAL, None, reporte.bolsa.total)
    else:
        hoja.fila(de_la_vista.sin_insumos)

    _bloque(
        hoja,
        notas.Bloque(
            notas.BOLSA_DE_LA_OBRA,
            [
                notas.Cifra(notas.TOTAL, reporte.bolsa.total),
                notas.Cifra("Comprometido hoy", reporte.bolsa.comprometido),
                notas.Cifra("Disponible hoy", reporte.bolsa.disponible),
                notas.Cifra(de_la_vista.recibido_al, reporte.recibido),
            ],
        ),
    )

    hoja.vacia()
    hoja.fila("Semana del", "Al", "Recibido")
    for fila in reporte.semanas:
        hoja.fila(fila.semana.inicio, fila.semana.fin, fila.recibido)
    if reporte.semanas:
        hoja.fila(notas.TOTAL, None, reporte.recibido)
    else:
        hoja.fila(de_la_vista.sin_recibido)

    hoja.vacia()
    hoja.fila("Folio", "Artículo", "Pidió", "Estado", "Cantidad", "Unidad", "Pedido", "Recibido")
    for fila in reporte.articulos:
        articulo = fila.articulo
        hoja.fila(
            articulo.folio,
            articulo.descripcion,
            str(articulo.pedido_por),
            articulo.get_estado_display(),
            # Como en la pantalla; un `Decimal` sería un importe, a centavos.
            float(cifras.cifra(articulo.cantidad, miles=False)),
            articulo.unidad,
            fila.pedido,
            fila.recibido,
        )
    if reporte.articulos:
        hoja.fila(
            notas.TOTAL, None, None, None, None, None, reporte.bolsa.comprometido, reporte.recibido
        )
    else:
        hoja.fila(de_la_vista.sin_articulos)

    hoja.vacia()
    hoja.fila("Reporte de la bolsa", "Lo recibido a una fecha, con la versión vigente")
    hoja.fila("Obra", reporte.obra.nombre)
    hoja.fila("Recibido al", reporte.al)
    hoja.fila("Importes", "Sin IVA")
    for nota in (de_la_vista.redondeo, de_la_vista.semanas, de_la_vista.articulos):
        if nota:
            hoja.fila("Nota", nota)
    return hoja.bytes()


def de_ahorro_de_compra(reporte: ahorro_de_compra.AhorroDeCompra) -> bytes:
    textos = notas.de_ahorro_de_compra(reporte)
    hoja = Hoja("Ahorro de compra")
    hoja.fila("Folio", "Proveedor", "Fecha", "Importe", "Ahorro")
    for fila in reporte.pedidos:
        hoja.fila(
            fila.pedido.folio, fila.pedido.proveedor.nombre, fila.fecha, fila.importe, fila.ahorro
        )
    if reporte.pedidos:
        hoja.fila(notas.TOTAL, None, None, None, reporte.total)
    else:
        hoja.fila(textos.sin_pedidos)

    if reporte.insumos:
        hoja.vacia()
        hoja.fila("Insumo", "Unidad", "Cantidad", "Costo de Opus", "Precio promedio", "Ahorro")
        for fila in reporte.insumos:
            hoja.fila(
                str(fila.insumo),
                fila.insumo.unidad,
                # Como en la pantalla; un `Decimal` sería un importe, a centavos.
                float(cifras.cifra(fila.cantidad, miles=False)),
                fila.costo_de_opus,
                fila.precio_promedio,
                fila.ahorro,
            )
        hoja.fila(notas.TOTAL, None, None, None, None, reporte.total)

    hoja.vacia()
    hoja.fila("Reporte de ahorro de compra", textos.contra)
    hoja.fila("Obra", reporte.obra.nombre)
    hoja.fila("Importes", "Sin IVA")
    hoja.fila("Nota", textos.nota)
    return hoja.bytes()


def _entre_obras(hoja: Hoja, insumos: list[DelInsumo], textos: notas.EntreObras) -> None:
    """Tras una fila vacía, su título; luego, el encabezado y una fila por insumo y obra,
    cada una con la clave, la descripción y la unidad de su obra."""
    hoja.vacia()
    hoja.fila(textos.titulo)
    if textos.vacio:
        hoja.fila(textos.vacio)
        return
    hoja.fila(
        "Clave",
        "Insumo",
        "Unidad",
        "Obra",
        "Entró",
        "Importe de lo que entró",
        "Usó",
        "Importe de lo que usó",
        "Tomó",
        "Importe de lo que tomó",
    )
    for renglon in (r for del_insumo in insumos for r in del_insumo.renglones):
        hoja.fila(
            renglon.insumo.clave,
            renglon.insumo.descripcion,
            renglon.insumo.unidad,
            renglon.obra.nombre,
            # Las cantidades, como en la pantalla; un `Decimal` sería un importe, a centavos.
            float(cifras.cifra(renglon.entro, miles=False)),
            renglon.importe_de_lo_que_entro,
            float(cifras.cifra(renglon.uso, miles=False)),
            renglon.importe_de_lo_que_uso,
            float(cifras.cifra(renglon.tomo, miles=False)),
            renglon.importe_de_lo_que_tomo,
        )


def _bloque(hoja: Hoja, bloque: notas.Bloque) -> None:
    """Tras una fila vacía, su título con «Importe» (y de quién son, si lo dice) y una fila por
    cifra."""
    hoja.vacia()
    hoja.fila(bloque.titulo, "Importe", *([bloque.de] if bloque.de else []))
    for cifra in bloque.cifras:
        hoja.fila(cifra.rotulo, cifra.monto)


def _datos_del_reporte(
    hoja: Hoja, reporte, vista: str, *, filtros=(), al_pie=(), de_toda_la_obra: bool = True
) -> None:
    """Al pie: el título, el rótulo «De toda la obra» si la obra trae vivienda y urbanización
    (como bajo el título de la pantalla; sin `de_toda_la_obra`, no: la vista está filtrada), la
    obra, la vista, «Acumulado al» (una fecha), los filtros y las notas (las que son None no
    van)."""
    hoja.vacia()
    hoja.fila("Reporte de costo", "Costo real contra presupuesto ganado, con la versión vigente")
    if de_toda_la_obra and (rotulo := vigente.de_toda_la_obra(reporte.obra)):
        hoja.fila(rotulo)
    hoja.fila("Obra", reporte.obra.nombre)
    hoja.fila("Vista", vista)
    hoja.fila("Acumulado al", reporte.al)
    for nombre, valor in filtros:
        hoja.fila(nombre, valor)
    hoja.fila("Importes", "Sin IVA, salvo lo que dice «con IVA»")
    for nota in al_pie:
        if nota:
            hoja.fila("Nota", nota)


def _del_renglon(del_costo: costo.RenglonDelCosto) -> tuple:
    return (
        del_costo.nombre,
        del_costo.presupuesto,
        del_costo.ganado,
        del_costo.real,
        del_costo.diferencia,
        PorCiento(del_costo.desviacion),
        del_costo.nota,
    )
