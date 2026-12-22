// Fotos de una captura de avance (avance/partida.html y la captura en masa de avance/hoja.html,
// en avance/_fotos.html) o las que se suben aparte para un concepto del borrador de estimación
// al cliente (cobro/fotos.html), y las de una salida del almacén o de un envío a varios conceptos
// (almacen/_fotos.html, opcionales): hasta data-maximo del formulario (o data-tope-de-fotos de la
// entrada, en el almacén, donde data-maximo es el botón «Máx» de capturas.js), cada una se sube
// directo al bucket con una URL firmada, como la foto de la remisión (subir-foto.js, que va antes).
//
// 1. Quien captura toma o elige una o varias fotos en <input type="file" multiple data-fotos>.
// 2. Las que no caben se quedan fuera, y el aviso (data-aviso-de-tope de la entrada; si no,
//    «Una captura lleva a lo más N fotos.») sigue a la vista mientras suben las demás y después.
// 3. Cada una se reduce, se pide su subida a data-subida y se sube al bucket (subirFoto).
// 4. La ficha firmada de cada una va en un campo oculto «foto» junto a su vista previa; al
//    guardar, la app confirma que llegó. Las fichas solo sirven para esta obra. Subir el paso del
//    avance pide al menos una (sin JavaScript solo se puede bajar) y cada ficha sirve para una
//    sola llamada de captura (en la hoja, quedan en cada partida registrada); en la salida son
//    opcionales.
//
// Mientras suben, ni el selector ni el botón de enviar se pueden usar (mientrasSube). La que pasa
// un minuto sin avanzar se da por perdida y las que faltaban ya no se intentan; si falla por otro
// motivo, sí. Si se eligieron varias, aunque solo quepa una, y alguna falló, el mensaje dice
// también cuántas quedaron listas.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var entrada = document.querySelector("[data-fotos]");
  if (!entrada) {
    return;
  }
  var formulario = entrada.form;
  var maximo = parseInt(entrada.dataset.topeDeFotos || formulario.dataset.maximo, 10) || 5;
  var estado = formulario.querySelector("[data-estado-fotos]");
  var vistas = formulario.querySelector("[data-vistas]");
  // En la hoja el formulario también tiene los botones de cada paso: se usa el de data-guardar.
  var boton =
    formulario.querySelector("[data-guardar]") || formulario.querySelector("button[type=submit]");

  function listas() {
    return vistas.querySelectorAll("input[name=foto]").length;
  }

  function agregar(subida) {
    var renglon = document.createElement("li");
    var ficha = document.createElement("input");
    ficha.type = "hidden";
    ficha.name = "foto";
    ficha.value = subida.ficha;
    var vista = document.createElement("img");
    vista.src = subida.ver;
    vista.alt = "Foto " + (listas() + 1);
    renglon.appendChild(ficha);
    renglon.appendChild(vista);
    vistas.appendChild(renglon);
  }

  entrada.addEventListener("change", function () {
    var archivos = Array.prototype.slice.call(entrada.files || []);
    var eligioVarias = archivos.length > 1;
    var lugar = maximo - listas();
    var aviso = "";
    if (!archivos.length) {
      return;
    }
    if (archivos.length > lugar) {
      archivos = archivos.slice(0, Math.max(lugar, 0));
      aviso = entrada.dataset.avisoDeTope || "Una captura lleva a lo más " + maximo + " fotos.";
      estado.textContent = aviso;
    }
    if (!archivos.length) {
      entrada.value = "";
      return;
    }

    // Lo que dice la pantalla, tras el aviso si algunas no cupieron.
    function decir(texto) {
      estado.textContent = aviso ? aviso + " " + texto : texto;
    }

    var yaSubio = window.mientrasSube(entrada, boton);
    decir("Subiendo " + archivos.length + " foto(s)…");
    var cadena = Promise.resolve();
    var fallo = null;
    archivos.forEach(function (archivo) {
      cadena = cadena.then(function () {
        if (fallo && fallo.perdida) {
          return undefined;
        }
        return window.subirFoto(formulario, archivo).then(agregar, function (error) {
          fallo = error;
        });
      });
    });
    cadena.then(function () {
      entrada.value = "";
      yaSubio();
      var cuantas = listas() + " de " + maximo + " fotos listas.";
      if (fallo) {
        decir(eligioVarias ? fallo.message + " " + cuantas : fallo.message);
      } else {
        decir(cuantas);
      }
    });
  });
})();
