"""Fixtures de las pruebas de `cuentas`."""

import pytest
from django.contrib.auth import get_user_model


@pytest.fixture
def como_admin(client):
    """El cliente con un administrador ya dentro. Los archivos que además necesitan al
    administrador declaran el suyo, que tapa a este."""
    admin = get_user_model().objects.create_user("admin", password="x", es_administrador=True)
    client.force_login(admin)
    return client
