"""Quien captura en una pantalla de montos de la nómina (la semanal o las cuotas), con su navegador:
la abre, la deja abierta y la manda después, para las pruebas de lo que no tocó (spec #186)."""

from django.test import Client
from django.urls import reverse

from obras.tests.utiles import asignar, crear_usuario
from tests.envio import envio_al_abrir


class Persona:
    """Alguien de recursos humanos en una pantalla de montos de la obra. Cada pantalla dice su
    `DIRECCION`, su `FORMULARIO`, el `campo` de cada monto y con qué operación se `captura`."""

    DIRECCION: str
    FORMULARIO: str

    def __init__(self, nombre, obra):
        self.usuario = crear_usuario(nombre)
        asignar(self.usuario, "recursos-humanos", obra)
        self.obra = obra
        self.url = reverse(self.DIRECCION, args=[obra.pk])
        self.cliente = Client()
        self.cliente.force_login(self.usuario)

    @staticmethod
    def campo(clave) -> str:
        """El nombre de la casilla del monto de `clave` (un maistro, un tipo de cuota)."""
        raise NotImplementedError

    def abre(self) -> dict:
        return envio_al_abrir(self.cliente, self.url, self.FORMULARIO)

    def manda(self, envio, montos=None) -> str:
        """Escribe `montos` ({clave: texto}) en lo que tenía abierto y guarda; la página que ve
        después."""
        escrito = {self.campo(clave): monto for clave, monto in (montos or {}).items()}
        return self.cliente.post(self.url, {**envio, **escrito}, follow=True).text

    def captura(self, montos) -> None:
        """Guarda por la operación, sin pantalla: {clave: monto o None}."""
        raise NotImplementedError
