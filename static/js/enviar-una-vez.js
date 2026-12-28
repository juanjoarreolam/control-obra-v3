// Formularios con data-enviar-una-vez: al enviarlos se deshabilita su botón, para que un doble
// clic no los mande dos veces. Solo si el envío salió: si otro manejador lo canceló (la espera de
// la conversión de una unidad, por ejemplo), el botón se queda habilitado y se vuelve a tocar.
// Si el navegador regresa a la página desde su caché («Atrás»), el botón vuelve a quedar
// habilitado.
//
// Sin conexión (navigator.onLine) el envío no sale: el navegador cambiaría la pantalla por su
// página de error y lo escrito se perdería. Lo dice junto al botón y lo escrito sigue en la
// pantalla; no se guarda nada en el teléfono. Una señal débil que falla a medio envío no la cubre.
//
// Es solo una ayuda: la garantía contra el doble envío la da el registro común (ADR 0032), y sin
// JavaScript decide el servidor. Qué pantallas llevan la marca lo lista la guarda
// tests/test_un_solo_registro_del_doble_envio.py, que junta las que cada app declara en
// <app>/tests/pantallas_protegidas.py y las pide con el campo del registro.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formularios = document.querySelectorAll("form[data-enviar-una-vez]");

  function botones(formulario) {
    return formulario.querySelectorAll("button[type=submit], input[type=submit]");
  }

  // El aviso de que no hay conexión, junto al botón: uno por formulario.
  function decirSinConexion(formulario, boton) {
    quitarSinConexion(formulario);
    var aviso = document.createElement("p");
    aviso.className = "errores sin-conexion";
    aviso.setAttribute("role", "alert");
    aviso.dataset.sinConexion = "";
    aviso.textContent =
      "Sin conexión: no se registró nada. Lo que escribiste sigue aquí; " +
      "vuelve a intentarlo cuando tengas señal.";
    boton.parentNode.insertBefore(aviso, boton);
    aviso.scrollIntoView({ block: "nearest" });
  }

  function quitarSinConexion(formulario) {
    var aviso = formulario.querySelector("[data-sin-conexion]");
    if (aviso) {
      aviso.remove();
    }
  }

  formularios.forEach(function (formulario) {
    formulario.addEventListener("submit", function (evento) {
      if (!evento.defaultPrevented && navigator.onLine === false) {
        evento.preventDefault();
        decirSinConexion(formulario, evento.submitter || botones(formulario)[0]);
        return;
      }
      quitarSinConexion(formulario);
      // Después del evento: para entonces ya lo atendieron todos sus manejadores, los que corren
      // antes que este y los que corren después (desde el documento), y el navegador alcanzó a
      // mandar el botón pulsado.
      window.setTimeout(function () {
        if (evento.defaultPrevented) {
          return;
        }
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
