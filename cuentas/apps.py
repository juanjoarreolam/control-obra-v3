from django.apps import AppConfig


class CuentasConfig(AppConfig):
    name = "cuentas"
    verbose_name = "Cuentas"

    def ready(self):
        from django.db.models import fields

        from cuentas import signals  # noqa: F401

        # La opción vacía de toda lista desplegable de la app (#403), como pide Django 6.1 en el
        # aviso de deprecación de USE_BLANK_CHOICE_DASH. Un campo la copia al construirse: por
        # eso ningún módulo de formularios se importa mientras cargan las apps
        # (tests/test_listas_en_espanol.py).
        fields.BLANK_CHOICE_LABEL = "Elige una opción"
