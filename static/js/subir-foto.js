// Subir una foto directo al bucket con una URL firmada: lo comparten la foto de la remisión
// (remision.js) y las fotos de una captura de avance (fotos-de-avance.js).
//
//   subirFoto(formulario, archivo) -> Promise de la subida ({ficha, ver, …})
//   subirArchivo(formulario, archivo) -> igual, pero tal cual, sin reducirlo (planos y firmas,
//                                        adjunto.js)
//   mientrasSube(entrada, boton) -> deshabilita el selector de archivo y el botón de enviar
//                                   (puede no haber) y devuelve la función que los regresa a como
//                                   estaban: el botón que otro motivo deshabilitó sigue así
//
// 1. Se reduce a JPEG de 2000 px como máximo si el navegador puede (menos datos en la obra).
// 2. Se pide a la app la subida (POST a data-subida del formulario, con tipo y tamaño).
// 3. Se hace el PUT al bucket. La ficha firmada de la subida va en el formulario; al guardar, la
//    app confirma que el archivo llegó.
//
// Si algo falla, la promesa se rechaza con el mensaje de la app (ya dice qué hacer) o uno propio.
// También si pasa un minuto sin avanzar (el tiempo sin avance, no el total): la subida se da por
// perdida (`error.perdida`) y lo que llegue de ella después no hace nada.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var LADO_MAXIMO = 2000;
  var CALIDAD = 0.85;
  var SIN_AVANZAR = 60 * 1000;
  // Lo que dice la pantalla cuando no sube, según lo que se eligió.
  var MENSAJES_DE_LA_FOTO = {
    sinConexion: "La foto no subió. Revisa tu conexión y vuelve a elegirla.",
    perdida: "La foto no subió: pasó un minuto sin avanzar. Vuelve a elegirla.",
    sinSesion: "Tu sesión terminó. Entra otra vez para subir la foto.",
  };
  var MENSAJES_DEL_ARCHIVO = {
    sinConexion: "El archivo no subió. Revisa tu conexión y vuelve a elegirlo.",
    perdida: "El archivo no subió: pasó un minuto sin avanzar. Vuelve a elegirlo.",
    sinSesion: "Tu sesión terminó. Entra otra vez para subir el archivo.",
  };

  function reducir(archivo) {
    if (!window.createImageBitmap || !window.HTMLCanvasElement) {
      return Promise.resolve(archivo);
    }
    return createImageBitmap(archivo, { imageOrientation: "from-image" })
      .then(function (imagen) {
        var escala = Math.min(1, LADO_MAXIMO / Math.max(imagen.width, imagen.height));
        var lienzo = document.createElement("canvas");
        lienzo.width = Math.round(imagen.width * escala);
        lienzo.height = Math.round(imagen.height * escala);
        lienzo.getContext("2d").drawImage(imagen, 0, 0, lienzo.width, lienzo.height);
        return new Promise(function (resolver) {
          lienzo.toBlob(resolver, "image/jpeg", CALIDAD);
        });
      })
      .then(function (reducida) {
        return reducida && reducida.size < archivo.size ? reducida : archivo;
      })
      .catch(function () {
        return archivo; // p. ej. HEIC en un navegador que no lo lee: va tal cual
      });
  }

  // Corre `pasos(intento)` y vigila que avance: cada paso llama a `intento.avanza()`, que vuelve
  // a contar el minuto, o que detiene los pasos si la subida ya se dio por perdida.
  function vigilar(mensajes, pasos) {
    return new Promise(function (resolver, rechazar) {
      var reloj = null;
      var perdida = null;
      var intento = {
        peticion: null, // el PUT en curso
        avanza: function () {
          if (perdida) {
            throw perdida;
          }
          window.clearTimeout(reloj);
          reloj = window.setTimeout(perder, SIN_AVANZAR);
        },
      };
      function perder() {
        perdida = new Error(mensajes.perdida);
        perdida.perdida = true;
        rechazar(perdida);
        if (intento.peticion) {
          intento.peticion.abort();
        }
      }
      intento.avanza();
      pasos(intento)
        .then(resolver, rechazar)
        .then(function () {
          window.clearTimeout(reloj);
        });
    });
  }

  function pedirSubida(formulario, archivo, mensajes) {
    var csrf = formulario.querySelector("input[name=csrfmiddlewaretoken]").value;
    var datos = new FormData();
    datos.append("tipo", archivo.type || "image/jpeg");
    datos.append("tamano", String(archivo.size));
    return fetch(formulario.dataset.subida, {
      method: "POST",
      body: datos,
      headers: { "X-CSRFToken": csrf },
      credentials: "same-origin",
    })
      .catch(function () {
        throw new Error(mensajes.sinConexion);
      })
      .then(function (respuesta) {
        // Sin sesión, la app manda a «Entrar» (LOGIN_URL), y fetch la siguió.
        if (respuesta.redirected && new URL(respuesta.url).pathname === "/entrar/") {
          throw new Error(mensajes.sinSesion);
        }
        return respuesta
          .json()
          .catch(function () {
            return null; // no contestó la app, sino p. ej. una página de error
          })
          .then(function (subida) {
            if (!respuesta.ok || !subida) {
              throw new Error(
                (subida && subida.error) || "No se pudo preparar la subida. Vuelve a intentarlo."
              );
            }
            return subida;
          });
      });
  }

  // Con XMLHttpRequest y no con fetch, que no avisa cuánto lleva enviado.
  function subir(archivo, subida, intento) {
    return new Promise(function (resolver, rechazar) {
      var peticion = new XMLHttpRequest();
      intento.peticion = peticion;
      peticion.open("PUT", subida.url);
      Object.keys(subida.cabeceras).forEach(function (nombre) {
        peticion.setRequestHeader(nombre, subida.cabeceras[nombre]);
      });
      peticion.upload.onprogress = intento.avanza;
      peticion.onerror = function () {
        rechazar(new Error("No hay conexión con el almacenamiento. Vuelve a intentarlo."));
      };
      peticion.onload = function () {
        if (peticion.status < 200 || peticion.status > 299) {
          rechazar(new Error("El almacenamiento rechazó el archivo. Vuelve a intentarlo."));
        } else {
          resolver(subida);
        }
      };
      peticion.send(archivo);
    });
  }

  function pedirYSubir(formulario, archivo, mensajes, intento) {
    intento.avanza();
    return pedirSubida(formulario, archivo, mensajes).then(function (subida) {
      intento.avanza();
      return subir(archivo, subida, intento);
    });
  }

  window.subirArchivo = function (formulario, archivo) {
    return vigilar(MENSAJES_DEL_ARCHIVO, function (intento) {
      return pedirYSubir(formulario, archivo, MENSAJES_DEL_ARCHIVO, intento);
    });
  };

  window.subirFoto = function (formulario, archivo) {
    return vigilar(MENSAJES_DE_LA_FOTO, function (intento) {
      return reducir(archivo).then(function (reducido) {
        return pedirYSubir(formulario, reducido, MENSAJES_DE_LA_FOTO, intento);
      });
    });
  };

  window.mientrasSube = function (entrada, boton) {
    var estaba = boton && boton.disabled;
    entrada.disabled = true;
    if (boton) {
      boton.disabled = true;
    }
    return function () {
      entrada.disabled = false;
      if (boton) {
        boton.disabled = estaba;
      }
    };
  };
})();
