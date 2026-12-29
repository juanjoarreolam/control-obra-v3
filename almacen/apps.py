from django.apps import AppConfig


class AlmacenConfig(AppConfig):
    name = "almacen"
    verbose_name = "Almacén"

    def ready(self):
        # Una obra nace con su almacén y, mientras surta solo a ella y se llame como ella, el
        # almacén se renombra con ella (ADR 0038): `obras` no lo conoce.
        from django.db import transaction
        from django.db.models.signals import post_save

        from almacen import almacenes
        from obras.models import Obra
        from obras.parametros import renombrada

        def dar_su_almacen(sender, instance, created, raw=False, **_):
            if created and not raw:
                almacenes.nace_con(instance)

        def renombrar_su_almacen(sender, obra, antes, **_):
            # Al confirmarse, en su propia transacción: nadie toma un almacén con la obra tomada
            # (ADR 0010). La obra ya se renombró: si esto falla, queda en el registro de errores.
            transaction.on_commit(
                lambda: almacenes.renombrar_con_la_obra(obra.pk, antes), robust=True
            )

        post_save.connect(
            dar_su_almacen, sender=Obra, weak=False, dispatch_uid="almacen_dar_su_almacen"
        )
        renombrada.connect(
            renombrar_su_almacen, weak=False, dispatch_uid="almacen_renombrar_su_almacen"
        )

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

        # Ni qué obras comparten almacén: al publicar, le dice qué claves chocan con las de las
        # demás, y que nadie más cambie las de ese almacén mientras tanto.
        from almacen import libro
        from presupuesto.publicacion import FuenteDeChoques, registrar_choques_entre_obras

        registrar_choques_entre_obras(
            FuenteDeChoques(bloquear=libro.bloquear_para_publicar, choques=almacenes.choques)
        )
