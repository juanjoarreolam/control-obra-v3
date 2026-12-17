// La barra desplegada de «Pedidos por facturar» (ticket #157 de la spec #150;
// compras/templates/compras/_barra_de_comparacion.html). «Ver comparación» es un <details>: abre y
// cierra solo, también sin JavaScript. Este script solo conserva su estado: al abrirlo o cerrarlo,
// lo pone en el campo «barra» del formulario de las casillas, que htmx manda al repintar la barra
// (hx-params), y en la dirección (?barra=desplegada), para que una recarga la deje igual. El
// servidor la pinta abierta o cerrada con eso. No calcula nada.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("[data-casillas]");
  var campo = document.querySelector("[data-barra-desplegada]");
  if (!formulario || !campo) {
    return;
  }

  // «toggle» no sube por el árbol: se escucha en la captura, porque htmx cambia la barra entera.
  formulario.addEventListener(
    "toggle",
    function (evento) {
      var barra = evento.target;
      if (!barra.matches || !barra.matches("[data-comparacion]")) {
        return;
      }
      campo.value = barra.open ? "desplegada" : "";
      var direccion = new URL(window.location.href);
      if (barra.open) {
        direccion.searchParams.set("barra", "desplegada");
      } else {
        direccion.searchParams.delete("barra");
      }
      window.history.replaceState(window.history.state, "", direccion.toString());
    },
    true
  );
})();
