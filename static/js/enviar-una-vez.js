// Formularios con data-enviar-una-vez (compras/nuevo_pedido.html y compras/devolver.html): al
// enviarlos se deshabilita su botón, para que un doble clic no los mande dos veces.
//
// Es solo una ayuda: la garantía es el token de un solo uso del formulario, que la app revisa
// (un segundo envío con el mismo token lleva al pedido ya emitido, o a la recepción de la
// devolución ya registrada). Si el navegador regresa a la página desde su caché, el botón vuelve
// a quedar habilitado.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formularios = document.querySelectorAll("form[data-enviar-una-vez]");

  function botones(formulario) {
    return formulario.querySelectorAll("button[type=submit], input[type=submit]");
  }

  formularios.forEach(function (formulario) {
    formulario.addEventListener("submit", function () {
      // Después del evento, para que el navegador alcance a mandar el botón pulsado.
      window.setTimeout(function () {
        botones(formulario).forEach(function (boton) {
          boton.disabled = true;
        });
      }, 0);
    });
  });

  window.addEventListener("pageshow", function (evento) {
    if (!evento.persisted) {
      return;
    }
    formularios.forEach(function (formulario) {
      botones(formulario).forEach(function (boton) {
        boton.disabled = false;
      });
    });
  });
})();
