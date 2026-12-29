from django.apps import AppConfig


class ComprasConfig(AppConfig):
    name = "compras"
    verbose_name = "Compras"

    def ready(self):
        # `presupuesto` no conoce las requisiciones: con estas fuentes sabe que un lote o una
        # partida de control con requisiciones (en cualquier estado, también en borrador) ya no
        # se quita ni se rehace con otro nivel de lotificación.
        from compras.models import RenglonDeRequisicion
        from presupuesto.lotificacion import registrar_usos_de_lotes
        from presupuesto.partidas import registrar_usos_de_partidas

        def lotes_requisitados(lotes):
            return RenglonDeRequisicion.objects.filter(lote__in=lotes).values_list(
                "lote", flat=True
            )

        def partidas_requisitadas(partidas):
            return RenglonDeRequisicion.objects.filter(partida__in=partidas).values_list(
                "partida", flat=True
            )

        # Lo pedido contra la bolsa la compromete.
        from compras import bolsa, comprometido

        bolsa.COMPROMETIDO["pedidos"] = comprometido.de_la_bolsa

        registrar_usos_de_lotes("requisiciones", lotes_requisitados)
        registrar_usos_de_partidas("requisiciones", partidas_requisitadas)

        # Tampoco los que tienen compras previas a la fecha de corte (#43).
        from compras.models import CompraPrevia

        def lotes_con_compras_previas(lotes):
            return CompraPrevia.objects.filter(lote__in=lotes).values_list("lote", flat=True)

        def partidas_con_compras_previas(partidas):
            return CompraPrevia.objects.filter(partida__in=partidas).values_list(
                "partida", flat=True
            )

        registrar_usos_de_lotes("compras previas", lotes_con_compras_previas)
        registrar_usos_de_partidas("compras previas", partidas_con_compras_previas)

        # Ni cambia en silencio la unidad de Opus de un insumo requisitado, cotizado o con
        # compras previas: sus cantidades y precios están en esa unidad.
        from itertools import chain

        from compras.models import Eleccion, RenglonDeCotizacion
        from presupuesto.publicacion import registrar_usos_de_insumos

        def insumos_con_historia(insumos):
            modelos = [RenglonDeRequisicion, RenglonDeCotizacion, Eleccion, CompraPrevia]
            return chain.from_iterable(
                modelo.objects.filter(insumo__in=insumos).values_list("insumo", flat=True)
                for modelo in modelos
            )

        registrar_usos_de_insumos("compras", insumos_con_historia)

        # La salida del almacén propone la partida de la requisición con que llegó el material
        # (#45), con lo recibido ahí de referencia (#677); `almacen` no conoce las requisiciones.
        from almacen.salidas import registrar_propuestas
        from compras.recepciones import partidas_de_lo_recibido, recibido_al_almacen

        registrar_propuestas("requisiciones", partidas_de_lo_recibido, recibido=recibido_al_almacen)

        # El sobrante del inventario inicial entra al precio de las compras previas (#49):
        # `almacen` está abajo y no las conoce. Entre varias obras se reparte por lo que cada una
        # compró antes (spec #210).
        from almacen import conteos
        from compras import previas

        conteos.registrar_precios_previos(previas.precio_por_insumo)
        conteos.registrar_compras_previas(previas.por_obra_y_clave)

        # `obras` no conoce las compras previas: una obra con compras previas ya no cambia su
        # fecha de corte, que dice que son las de antes de ella.
        from obras.ficha import registrar_usos_de_la_fecha_de_corte

        registrar_usos_de_la_fecha_de_corte("compras previas", previas.ya_se_cargaron)

        # Tampoco conoce la requisición propuesta: guarda el inicio de su semana, así que una obra
        # con una viva (ni enviada ni descartada) ya no cambia el día de inicio de su semana.
        from compras import propuestas
        from obras.ficha import registrar_usos_de_la_semana

        def con_propuesta_viva(obra):
            return propuestas.de_la_obra(obra).exists()

        registrar_usos_de_la_semana("una requisición propuesta", con_propuesta_viva)

        # «Otra unidad…» de las capturas del almacén lleva, sin JavaScript, a la página de
        # unidades del insumo: es de compras, y `almacen` no nombra sus rutas.
        from django.urls import reverse

        from almacen import otra_unidad

        def pagina_de_unidades(insumo):
            return reverse("compras:unidades", args=[insumo.pk])

        otra_unidad.registrar_pagina_de_unidades(pagina_de_unidades)

        # El SKU recordado reconoce la unidad por su nombre normalizado (spec #86): renombrar un
        # nombre del catálogo de unidades lo lleva al nombre nuevo (#91); `almacen` no lo conoce.
        from almacen.unidades import registrar_al_renombrar
        from compras import skus

        registrar_al_renombrar("SKU recordados", skus.al_renombrar_la_unidad)
