// La barra desplegada de «Pedidos por facturar» (ticket #157 de la spec #150;
// compras/templates/compras/_barra_de_comparacion.html). «Ver comparación» es un <details>: abre y
// cierra solo, también sin JavaScript. Este script solo conserva su estado: al abrirlo o cerrarlo,
// lo pone en el campo «barra» de la barra (plegada o desplegada, ticket #156), que viaja con el formulario de las casillas y que htmx manda al repintar la barra
// (hx-params), en la dirección (?barra=desplegada), para que una recarga la deje igual, y en la
// de cada «Ver sus conceptos» (data-desplegar), para que desplegar una factura no la pliegue. El
// servidor la pinta abierta o cerrada con eso, y manda esas ligas ya con su estado. No calcula nada.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("[data-casillas]");
  if (!formulario) {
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
      var campo = barra.closest("[data-barra]").querySelector("[data-estado-de-la-barra]");
      if (campo) {
        campo.value = barra.open ? "desplegada" : "plegada";
      }
      var direccion = new URL(window.location.href);
      if (barra.open) {
        direccion.searchParams.set("barra", "desplegada");
      } else {
        direccion.searchParams.delete("barra");
      }
      window.history.replaceState(window.history.state, "", direccion.toString());
      formulario.querySelectorAll("a[data-desplegar]").forEach(function (liga) {
        var destino = new URL(liga.href);
        if (barra.open) {
          destino.searchParams.set("barra", "desplegada");
        } else {
          destino.searchParams.delete("barra");
        }
        liga.setAttribute("href", destino.pathname + destino.search + destino.hash);
      });
    },
    true
  );
})();
