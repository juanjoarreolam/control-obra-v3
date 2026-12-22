from django.apps import AppConfig


class PagosConfig(AppConfig):
    name = "pagos"
    verbose_name = "Pagos"

    def ready(self):
        # `compras` y `subcontratos` no conocen Pagos: sus páginas para registrar un pago le
        # piden su liga de regreso, a quien abre Pagos en la obra.
        from compras.pagos import LIGA_A_PAGOS
        from pagos import acceso

        LIGA_A_PAGOS["Pagos"] = acceso.liga

        # Ni «Registrar pago»: la página de pagos de un pedido, ya de consulta, le pide su enlace
        # con los documentos del pedido marcados.
        from compras.pagos import REGISTRAR_PAGO_EN
        from pagos import registrar_pago

        REGISTRAR_PAGO_EN["Registrar pago"] = registrar_pago.direccion

        # Tampoco conoce la bolsa de indirectos: después de cada recepción, Pagos revisa si lo
        # recibido de sus artículos la dejó rebasada, y avisa.
        from compras.recepciones import TRAS_RECIBIR
        from pagos import bolsa_de_indirectos

        TRAS_RECIBIR["Bolsa de indirectos"] = bolsa_de_indirectos.revisar_la_recepcion
