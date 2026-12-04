from django.apps import AppConfig


class AvanceConfig(AppConfig):
    name = "avance"
    verbose_name = "Avance"

    def ready(self):
        # `presupuesto` no conoce el avance: una partida de control (o un lote) con capturas ya
        # no se quita ni se rehace con otro nivel de lotificación.
        from avance.models import CapturaDeAvance
        from presupuesto.lotificacion import registrar_usos_de_lotes
        from presupuesto.partidas import registrar_usos_de_partidas

        def lotes_con_avance(lotes):
            return CapturaDeAvance.objects.filter(lote__in=lotes).values_list("lote", flat=True)

        def partidas_con_avance(partidas):
            return CapturaDeAvance.objects.filter(partida__in=partidas).values_list(
                "partida", flat=True
            )

        registrar_usos_de_lotes("avance", lotes_con_avance)
        registrar_usos_de_partidas("avance", partidas_con_avance)

        # `obras` no conoce el saldo inicial: una obra con saldo inicial de avance, abierto o
        # cerrado, ya no cambia su fecha de corte, que es la fecha de sus pasos.
        from avance import saldo_inicial
        from obras.ficha import registrar_usos_de_la_fecha_de_corte

        def con_saldo_inicial(obra):
            return saldo_inicial.de(obra) is not None

        registrar_usos_de_la_fecha_de_corte("saldo inicial de avance", con_saldo_inicial)

        # `presupuesto` no conoce el saldo inicial: la revisión antes de publicar avisa si la
        # partida de la rama modelo que la versión deja fuera de los lotes no lo dejará cerrar.
        from presupuesto.publicacion import registrar_saldo_inicial_abierto

        registrar_saldo_inicial_abierto(saldo_inicial.abierto)
