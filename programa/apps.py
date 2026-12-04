from django.apps import AppConfig


class ProgramaConfig(AppConfig):
    name = "programa"
    verbose_name = "Programa"

    def ready(self):
        # `presupuesto` no conoce el programa: una partida de control (o un lote) con actividades
        # programadas ya no se quita ni se rehace con otro nivel de lotificación. `obras` tampoco:
        # una obra con actividades ya no cambia los días de su semana.
        from obras.ficha import registrar_usos_de_la_semana
        from presupuesto.lotificacion import registrar_usos_de_lotes
        from presupuesto.partidas import registrar_usos_de_partidas
        from programa.models import ActividadProgramada

        def lotes_programados(lotes):
            return ActividadProgramada.objects.filter(lote__in=lotes).values_list("lote", flat=True)

        def partidas_programadas(partidas):
            return ActividadProgramada.objects.filter(partida__in=partidas).values_list(
                "partida", flat=True
            )

        def con_actividades(obra):
            return ActividadProgramada.objects.filter(obra=obra).exists()

        registrar_usos_de_lotes("programa", lotes_programados)
        registrar_usos_de_partidas("programa", partidas_programadas)
        registrar_usos_de_la_semana("actividades programadas", con_actividades)

        # Programa de entregas: `cobro` tampoco lo conoce. Un lote con fecha comprometida o con
        # entrega ya no sale de su contrato (se perdería su historial) ni se relotifica.
        from cobro.contratos import registrar_usos_de_lotes as registrar_usos_en_el_contrato
        from programa.models import Entrega, FechaComprometida

        def lotes_en_entregas(lotes):
            return [
                *FechaComprometida.objects.filter(lote__in=lotes).values_list("lote", flat=True),
                *Entrega.objects.filter(lote__in=lotes).values_list("lote", flat=True),
            ]

        registrar_usos_de_lotes("programa de entregas", lotes_en_entregas)
        registrar_usos_en_el_contrato("programa de entregas", lotes_en_entregas)

        # `subcontratos` tampoco conoce el programa: el periodo propuesto de la estimación de un
        # destajo es la última semana de la obra terminada, y las semanas se cuentan aquí.
        from programa import semanas
        from subcontratos.estimaciones import registrar_semana_terminada

        def semana_terminada(obra, hoy):
            terminada = semanas.en_curso(obra, hoy).anterior()
            return terminada.inicio, terminada.fin

        registrar_semana_terminada(semana_terminada)

        # `compras` tampoco: la pantalla de la requisición propuesta pregunta aquí si el programa
        # de su semana cambió desde que se generó (#217).
        from compras.propuestas import registrar_revision
        from programa import propuestas

        registrar_revision(propuestas.revisar)
