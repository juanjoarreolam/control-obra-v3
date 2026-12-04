from django.apps import AppConfig


class NominaConfig(AppConfig):
    name = "nomina"
    verbose_name = "Nómina"

    def ready(self):
        # `obras` no conoce la nómina: una obra con nóminas semanales ya no cambia los días de su
        # semana, que dicen a qué semana pertenece cada una. La nómina previa no la fija.
        from nomina import semanal
        from obras.ficha import registrar_usos_de_la_semana

        registrar_usos_de_la_semana("nóminas semanales", semanal.con_nominas)
