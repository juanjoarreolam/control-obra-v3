from django.apps import AppConfig


class CobroConfig(AppConfig):
    name = "cobro"
    verbose_name = "Cobro al cliente"

    def ready(self):
        # `presupuesto` no conoce los contratos: un lote que ya cubre un contrato no se rehace con
        # otro nivel de lotificación, ni se quita una partida que identifica una posición ligada
        # a un concepto del contrato (serían un PROTECT y un error 500). Lo mismo un lote con
        # unidades en una estimación al cliente, aunque ya no esté en el contrato.
        from cobro.models import LoteDelContrato, PosicionLigada, UnidadEstimada, UnidadExcluida
        from presupuesto.lotificacion import registrar_usos_de_lotes
        from presupuesto.partidas import registrar_ligas_de_posicion, registrar_usos_de_partidas

        def lotes_en_contratos(lotes):
            return LoteDelContrato.objects.filter(lote__in=lotes).values_list("lote", flat=True)

        def lotes_estimados(lotes):
            return [
                *UnidadEstimada.objects.filter(lote__in=lotes).values_list("lote", flat=True),
                *UnidadExcluida.objects.filter(lote__in=lotes).values_list("lote", flat=True),
            ]

        def partidas_ligadas(partidas):
            return PosicionLigada.objects.filter(partida__in=partidas).values_list(
                "partida", flat=True
            )

        registrar_usos_de_lotes("contratos", lotes_en_contratos)
        registrar_usos_de_lotes("estimaciones al cliente", lotes_estimados)
        registrar_usos_de_partidas("un concepto del contrato", partidas_ligadas)
        # Y no se quita la partida del lote que sucedió a la rama modelo: la liga guarda la clave.
        registrar_ligas_de_posicion("a un concepto del contrato", partidas_ligadas)

        # Lo cobrado se queda en el contrato que lo cobró: un lote con unidades en una estimación
        # emitida no sale de él (ADR 0022). No es `lotes_estimados`, que cuenta canceladas y
        # excluidas: tras cancelar, el lote ya puede salir.
        from cobro import unidades
        from cobro.contratos import registrar_usos_de_lotes as registrar_usos_en_el_contrato

        def lotes_con_unidades_emitidas(lotes):
            return unidades.emitidas().filter(lote__in=lotes).values_list("lote", flat=True)

        registrar_usos_en_el_contrato(
            "unidades en una estimación emitida (para sacarlo, cancela desde la última estimación "
            "hacia atrás)",
            lotes_con_unidades_emitidas,
        )
