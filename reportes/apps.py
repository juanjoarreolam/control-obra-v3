from django.apps import AppConfig


class ReportesConfig(AppConfig):
    name = "reportes"
    verbose_name = "Reportes"

    def ready(self):
        # `compras` no conoce los reportes: su pantalla de la bolsa liga al reporte a quien lo abre.
        from compras.bolsa import OTRAS_LIGAS
        from reportes import acceso

        OTRAS_LIGAS["Reporte de la bolsa"] = acceso.liga_al_reporte_de_la_bolsa

        # Ni `pagos`: el aviso de rebase de la bolsa de indirectos liga a su consulta, que vive
        # aquí, a quien la abre (quien abre el reporte de costo de la obra).
        from pagos import bolsa_de_indirectos

        bolsa_de_indirectos.registrar_la_consulta(
            acceso.a_la_consulta_de_indirectos, acceso.REPORTE_DE_COSTO.abre
        )
