from django.apps import AppConfig


class SubcontratosConfig(AppConfig):
    name = "subcontratos"
    verbose_name = "Subcontratos y destajos"

    def ready(self):
        # `avance` no conoce los contratos: pregunta por su fuente de alcance de qué contratista es
        # cada partida × lote.
        from subcontratos import alcance

        alcance.registrar()

        # `compras` tampoco: su pantalla de pagos de la obra lista lo de los contratos junto a
        # los pedidos.
        from compras.pagos import OTRAS_CUENTAS
        from subcontratos import pagos

        OTRAS_CUENTAS["Contratos con contratistas"] = pagos.para_la_obra

        # `presupuesto` no conoce los contratos: una partida de control (o un lote) en el
        # alcance de alguno, o en un cambio propuesto, ya no se quita.
        from presupuesto.lotificacion import registrar_usos_de_lotes
        from presupuesto.partidas import registrar_ligas_de_posicion, registrar_usos_de_partidas
        from subcontratos.models import ModificacionDelCambio, PartidaDelAlcance, RenglonDelAlcance

        def lotes_en_contratos(lotes):
            return [
                *PartidaDelAlcance.objects.filter(lote__in=lotes).values_list("lote", flat=True),
                *ModificacionDelCambio.objects.filter(lote__in=lotes).values_list(
                    "lote", flat=True
                ),
            ]

        def partidas_en_contratos(partidas):
            return [
                *PartidaDelAlcance.objects.filter(partida__in=partidas).values_list(
                    "partida", flat=True
                ),
                *RenglonDelAlcance.objects.filter(posicion__in=partidas).values_list(
                    "posicion", flat=True
                ),
                *ModificacionDelCambio.objects.filter(partida__in=partidas).values_list(
                    "partida", flat=True
                ),
                *ModificacionDelCambio.objects.filter(posicion__in=partidas).values_list(
                    "posicion", flat=True
                ),
            ]

        def posiciones_en_contratos(partidas):
            return [
                *RenglonDelAlcance.objects.filter(posicion__in=partidas).values_list(
                    "posicion", flat=True
                ),
                *ModificacionDelCambio.objects.filter(posicion__in=partidas).values_list(
                    "posicion", flat=True
                ),
            ]

        registrar_usos_de_lotes("contratos con contratistas", lotes_en_contratos)
        registrar_usos_de_partidas("contratos con contratistas", partidas_en_contratos)
        # Y no se quita la partida del lote que sucedió a la rama modelo: el alcance guarda la
        # clave.
        registrar_ligas_de_posicion("al alcance de un contratista", posiciones_en_contratos)
