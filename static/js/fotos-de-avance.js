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
// 5. Cada foto lleva su botón «Quitar», también las que ya trae el servidor en un formulario que
//    volvió con errores: borra su renglón, con su ficha, y deja su lugar libre. Lo pone este
//    script: sin él no habría con qué quitarla.
//
// Al quedar lista una, el formulario recibe el evento «foto-lista» (lo escucha
// rejilla-de-avance.js).
//
// Las fotos agregadas no sobreviven a una página que se carga otra vez al volver con «Atrás» (la
// caché del navegador sí las conserva): si las había, el estado lo dice. Si ya se habían enviado,
// dice eso: quizá la captura ya quedó, y repetirla la duplicaría. Solo se anota cuántas eran y si
// se enviaron, en la pestaña (sessionStorage); las fotos no se guardan.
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
    renglon.appendChild(ficha);
    renglon.appendChild(vista);
    vistas.appendChild(renglon);
    conQuitar(renglon);
    numerar();
    anotarCuantas();
    formulario.dispatchEvent(new CustomEvent("foto-lista"));
  }

  function cuantasListas() {
    return listas() + " de " + maximo + " fotos listas.";
  }

  function conQuitar(renglon) {
    var quitar = document.createElement("button");
    quitar.type = "button";
    quitar.className = "boton boton--secundario";
    quitar.textContent = "Quitar";
    quitar.dataset.quitarFoto = "";
    quitar.addEventListener("click", function () {
      var vecina = renglon.nextElementSibling || renglon.previousElementSibling;
      renglon.remove();
      numerar();
      anotarCuantas();
      // Mientras suben otras, el estado dice eso; al terminar, da la cuenta.
      if (!entrada.disabled) {
        estado.textContent = cuantasListas();
      }
      (vecina ? vecina.querySelector("[data-quitar-foto]") : entrada).focus();
    });
    renglon.appendChild(quitar);
  }

  // «Foto 1», «Foto 2»… en el orden en que están, y el «Quitar» de cada una con su número.
  function numerar() {
    Array.prototype.forEach.call(vistas.children, function (renglon, i) {
      renglon.querySelector("img").alt = "Foto " + (i + 1);
      renglon.querySelector("[data-quitar-foto]").setAttribute("aria-label", "Quitar foto " + (i + 1));
    });
  }

  var LLAVE = "fotos-de-avance:" + location.pathname + location.search;
  var ENVIADAS = "enviadas";

  function anotar(valor) {
    try {
      window.sessionStorage.setItem(LLAVE, String(valor));
    } catch (error) {
      // Sin almacenamiento no se avisa al volver.
    }
  }

  function anotarCuantas() {
    anotar(listas());
  }

  function avisarSiNoSeConservaron() {
    var navegacion = window.performance.getEntriesByType("navigation")[0];
    var habia = "";
    try {
      habia = window.sessionStorage.getItem(LLAVE) || "";
    } catch (error) {
      return;
    }
    var deRegreso = navegacion && navegacion.type === "back_forward";
    if (deRegreso && habia === ENVIADAS && !listas()) {
      estado.textContent = "Ya enviaste esta captura con sus fotos: revisa si quedó antes de repetirla.";
    } else if (deRegreso && parseInt(habia, 10) > listas()) {
      estado.textContent = "Las fotos que agregaste no se conservaron: agrégalas otra vez.";
    } else {
      anotarCuantas();
    }
  }

  // Después del evento, como enviar-una-vez.js: si otro manejador lo canceló, no se envió.
  formulario.addEventListener("submit", function (evento) {
    window.setTimeout(function () {
      if (!evento.defaultPrevented && listas()) {
        anotar(ENVIADAS);
      }
    }, 0);
  });

  Array.prototype.forEach.call(vistas.children, conQuitar);
  numerar();
  avisarSiNoSeConservaron();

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
      if (fallo) {
        decir(eligioVarias ? fallo.message + " " + cuantasListas() : fallo.message);
      } else {
        decir(cuantasListas());
      }
    });
  });
})();
