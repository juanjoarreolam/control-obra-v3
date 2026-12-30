from django.apps import AppConfig


class AlmacenConfig(AppConfig):
    name = "almacen"
    verbose_name = "Almacén"

    def ready(self):
        # `presupuesto` no conoce el almacén: una partida de control (o un lote) con salidas,
        # devoluciones o entregas directas ya no se quita ni se rehace con otra lotificación.
        from almacen.models import Movimiento
        from presupuesto.lotificacion import registrar_usos_de_lotes
        from presupuesto.partidas import registrar_usos_de_partidas

        def lotes_con_movimientos(lotes):
            return Movimiento.objects.filter(lote__in=lotes).values_list("lote", flat=True)

        def partidas_con_movimientos(partidas):
            return Movimiento.objects.filter(partida__in=partidas).values_list("partida", flat=True)

        registrar_usos_de_lotes("almacén", lotes_con_movimientos)
        registrar_usos_de_partidas("almacén", partidas_con_movimientos)

        # Ni cambia en silencio la unidad de Opus de un insumo con historia en el almacén: lo
        # registrado está en esa unidad.
        from itertools import chain

        from almacen import unidades
        from almacen.models import Ajuste, RenglonDeConteo, RenglonDeTraspaso
        from presupuesto.publicacion import registrar_usos_de_insumos

        def insumos_con_historia(insumos):
            registros = [
                (Movimiento, "insumo"),
                (RenglonDeTraspaso, "insumo_destino"),  # lo que va en tránsito
                (RenglonDeConteo, "insumo"),
                (Ajuste, "insumo"),
            ]
            return chain(
                chain.from_iterable(
                    modelo.objects.filter(**{f"{campo}__in": insumos}).values_list(campo, flat=True)
                    for modelo, campo in registros
                ),
                # Los que tienen unidades de compra que les aplican: su factor va contra la
                # unidad de Opus de hoy.
                unidades.por_insumo(insumos),
            )

        registrar_usos_de_insumos("almacén", insumos_con_historia)

        # Y le dice qué unidades de compra dejarían de aplicar en la obra a un insumo que toma la
        # unidad de Opus del archivo, para que el administrador lo sepa al decidir.
        from presupuesto.publicacion import registrar_unidades_de_compra

        def unidades_que_dejan_de_aplicar(cambios):
            return {
                pk: [str(u) for u in perdidas]
                for pk, perdidas in unidades.dejan_de_aplicar(cambios).items()
            }

        registrar_unidades_de_compra(unidades_que_dejan_de_aplicar)

        # Y qué dicen de una clave las demás obras de su almacén, donde es una sola existencia, y
        # cómo tomarlo mientras publica.
        from almacen import almacenes
        from presupuesto.publicacion import registrar_fichas_del_almacen

        # Se busca al llamarla: las pruebas detienen `almacenes.tomar_el_de` a media publicación.
        def tomar(obra):
            almacenes.tomar_el_de(obra)

        registrar_fichas_del_almacen(almacenes.fichas_de_las_demas, tomar=tomar)

        # `obras` tampoco lo conoce: la obra nueva nace con su almacén.
        from django.db.models.signals import post_save

        from almacen.conexiones import al_dar_de_alta_la_obra, al_renombrar_la_obra
        from obras.models import Obra
        from obras.parametros import registrar_al_dar_de_alta, registrar_al_renombrar

        post_save.connect(
            almacenes.al_nacer_una_obra, sender=Obra, dispatch_uid="almacen_al_nacer_una_obra"
        )
        # …queda en el historial quién lo creó…
        registrar_al_dar_de_alta("almacén", al_dar_de_alta_la_obra)
        # …y mientras la surte solo a ella, se llama como ella.
        registrar_al_renombrar("almacén", almacenes.tomar_el_de, al_renombrar_la_obra)
