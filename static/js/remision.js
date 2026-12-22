// Foto de la remisión (compras/recibir.html): se sube directo al bucket con una URL firmada
// (subir-foto.js, que va antes).
//
// 1. El almacenista toma la foto (o la elige de la galería) en <input type="file" data-foto>.
// 2. Se reduce, se pide la subida a data-subida y se sube al bucket (subirFoto).
// 3. La ficha firmada que da la app va en el campo oculto «foto»; al guardar, la app confirma
//    que el archivo llegó. Sin JavaScript no hay foto, y sin foto la app no registra nada.
//    La ficha solo sirve para este pedido y para una sola recepción.
//
// Mientras sube, ni el selector ni el botón de enviar se pueden usar (mientrasSube): al retomar la
// foto queda la última que se tomó.
//
// Si algo falla, se muestra el mensaje de la app (ya dice qué hacer) o uno propio.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var entrada = document.querySelector("[data-foto]");
  if (!entrada) {
    return;
  }
  var formulario = entrada.form;
  var ficha = formulario.querySelector("input[name=foto]");
  var estado = formulario.querySelector("[data-estado-foto]");
  var vista = formulario.querySelector("[data-vista-previa]");
  var boton = formulario.querySelector("button[type=submit]");

  entrada.addEventListener("change", function () {
    var original = entrada.files && entrada.files[0];
    if (!original) {
      return;
    }
    ficha.value = "";
    vista.hidden = true;
    var yaSubio = window.mientrasSube(entrada, boton);
    estado.textContent = "Subiendo la foto…";
    window
      .subirFoto(formulario, original)
      .then(function (subida) {
        ficha.value = subida.ficha;
        vista.src = subida.ver;
        vista.hidden = false;
        estado.textContent = "Foto lista.";
      })
      .catch(function (error) {
        entrada.value = "";
        estado.textContent = error.message;
      })
      .then(yaSubio);
  });
})();
