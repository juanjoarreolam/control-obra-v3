// Subir una foto directo al bucket con una URL firmada: lo comparten la foto de la remisión
// (remision.js) y las fotos de una captura de avance (fotos-de-avance.js).
//
//   subirFoto(formulario, archivo) -> Promise de la subida ({ficha, ver, …})
//   subirArchivo(formulario, archivo) -> igual, pero tal cual, sin reducirlo (planos y firmas,
//                                        adjunto.js)
//
// 1. Se reduce a JPEG de 2000 px como máximo si el navegador puede (menos datos en la obra).
// 2. Se pide a la app la subida (POST a data-subida del formulario, con tipo y tamaño).
// 3. Se hace el PUT al bucket. La ficha firmada de la subida va en el formulario; al guardar, la
//    app confirma que el archivo llegó.
//
// Si algo falla, la promesa se rechaza con el mensaje de la app (ya dice qué hacer) o uno propio.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var LADO_MAXIMO = 2000;
  var CALIDAD = 0.85;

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

  function pedirSubida(formulario, archivo) {
    var csrf = formulario.querySelector("input[name=csrfmiddlewaretoken]").value;
    var datos = new FormData();
    datos.append("tipo", archivo.type || "image/jpeg");
    datos.append("tamano", String(archivo.size));
    return fetch(formulario.dataset.subida, {
      method: "POST",
      body: datos,
      headers: { "X-CSRFToken": csrf },
      credentials: "same-origin",
    }).then(function (respuesta) {
      return respuesta.json().then(function (subida) {
        if (!respuesta.ok) {
          throw new Error(subida.error || "No se pudo preparar la subida. Vuelve a intentarlo.");
        }
        return subida;
      });
    });
  }

  function subir(archivo, subida) {
    return fetch(subida.url, { method: "PUT", body: archivo, headers: subida.cabeceras })
      .catch(function () {
        throw new Error("No hay conexión con el almacenamiento. Vuelve a intentarlo.");
      })
      .then(function (respuesta) {
        if (!respuesta.ok) {
          throw new Error("El almacenamiento rechazó el archivo. Vuelve a intentarlo.");
        }
        return subida;
      });
  }

  window.subirArchivo = function (formulario, archivo) {
    return pedirSubida(formulario, archivo).then(function (subida) {
      return subir(archivo, subida);
    });
  };

  window.subirFoto = function (formulario, archivo) {
    return reducir(archivo).then(function (reducido) {
      return pedirSubida(formulario, reducido).then(function (subida) {
        return subir(reducido, subida);
      });
    });
  };
})();
