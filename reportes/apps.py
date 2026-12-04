from django.apps import AppConfig


class ReportesConfig(AppConfig):
    name = "reportes"
    verbose_name = "Reportes"

    def ready(self):
        # `compras` no conoce los reportes: su pantalla de la bolsa liga al reporte a quien lo abre.
        from compras.bolsa import OTRAS_LIGAS
        from reportes import acceso

        OTRAS_LIGAS["Reporte de la bolsa"] = acceso.liga_al_reporte_de_la_bolsa
