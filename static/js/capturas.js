// Capturas de material con tope (requisición, pedido, recepción, salida, envío de traspaso,
// devolución al almacén y devolución a proveedor): el botón «Máx», las cifras que siguen a la
// unidad elegida y el aviso de que lo tecleado rebasa el tope. En las de sin tope (el ajuste y
// cada renglón del conteo), solo la conversión al cambiar de unidad.
//
// Cada captura va marcada con data-captura y trae, por cada unidad que ofrece, un elemento
// data-en-unidad (almacen/_en_unidad.html) con lo que el servidor ya convirtió: data-opcion (el
// valor en el selector), data-nombre, data-cifra, data-tope (lo más que se captura sin rechazo ni
// motivo; «0»: no hay máx), data-opus (la cifra en unidad de Opus) y data-aviso. La salida y el
// envío de traspaso traen además data-acepta (lo más que acepta el almacén en la unidad, que en
// una de otro factor pasa del tope por el residuo de convertir): su aviso compara contra él; las
// demás capturas, contra data-tope. La requisición trae además data-sin-motivo (lo más que se
// agrega sin motivo: lo por requisitar, que puede pasar del máx cuando el saldo de la obra es
// menor) y data-aviso-de-motivo, con «{exceso}» (lo tecleado menos lo que queda) y «{pides}» (lo
// tecleado) por llenar. Este script solo copia esos textos y valores según la unidad elegida y
// los compara con lo tecleado: nunca multiplica ni divide. Dentro de la captura:
//
//   input[name^=cantidad]                        el campo de la cantidad (o …-cantidad, con el
//                                                prefijo de su formulario, o input[data-cantidad])
//   select[name^=unidad]                         el selector de unidad, si hay (o …-unidad, o el
//                                                del componente, [data-selector-de-unidad] select)
//   [data-maximo]                                el botón «Máx» (llega oculto)
//   [data-muestra="clave"]                       toma el texto de data-<clave> de la unidad
//   meter[data-medida]                           toma data-medida-max y data-medida-valor
//   [data-equivalencias]                         la lista que se ve sin JavaScript (se oculta)
//   [data-aviso]                                 el aviso de que rebasa el tope (o lo por
//                                                requisitar: dice cuál)
//   [data-motivo]                                el campo de motivo (requisición): aparece al
//                                                rebasar lo por requisitar; dentro, lo que dijo
//                                                el servidor al faltar, [data-falta-motivo], se
//                                                oculta si el aviso ya lo dice o al escribirlo
//
// Un botón [data-todo] (la recepción: «Llegó todo») pulsa el «Máx» de cada captura de su
// formulario.
//
// Si el selector va en el componente de unidad (almacen/_selector_de_unidad.html, con
// data-convertir), al cambiar de unidad le pide al almacén lo escrito en la nueva y lo
// reemplaza: la cantidad, a los data-decimales de su campo y sin pasar del máx si no lo pasaba,
// y el precio (input[name^=precio], en la cotización: un renglón data-captura sin cantidad ni
// tope), el que vale lo mismo, a los data-decimales-del-precio del suyo. Si la captura aún no
// trae la unidad (la recién dada de alta en la ventana, static/js/otra-unidad.js), también sus
// cifras, desde las de Opus de su molde, template[data-molde-de-unidad] (data-en-opus): con ellas
// arma su data-en-unidad. Si no se puede convertir, regresa a la unidad de antes, sin aviso.
// Tampoco aquí se multiplica ni se divide.
//
// El precio que cambió lo dice: bajo su campo sale la frase del almacén («Convertimos $14,100.00
// por m3 a $14,100,000.00 por millar.», [data-precio-convertido], que pone este script) y un botón
// que regresa el que se escribió, ya en la unidad elegida: el papel del proveedor se copia en el
// orden de la pantalla, primero el precio y luego la unidad. Se quita al escribir otro precio o al
// volver a cambiar de unidad.
//
// La espera, como en las capturas de muchos campos (static/js/convertir-cantidades.js): desde el
// cambio hasta que llega o falla la conversión del último cambio de una captura, junto a su
// selector se lee «Convirtiendo las cantidades…» (un role="status" que pone este script, con
// data-convirtiendo-la-unidad) y su formulario no se envía, ni con su botón, ni con Enter, ni con
// uno de fuera que lo nombra con form= («Agregar insumo» del conteo). La espera es del
// formulario: dura mientras alguna de sus capturas espera la suya (el conteo y el envío de
// traspaso tienen varias), también la que pide las cifras de la unidad recién dada de alta,
// aunque no haya nada escrito. Una respuesta vieja no la termina; si el último cambio no pide
// nada (volver a la unidad de lo escrito, o a una que la página trae con todo vacío), no hay
// espera. Al terminar se envía al primer clic; no se envía solo. («Editar cantidades» de la requisición, con un selector para todos
// los campos de un insumo, convierte con static/js/unidad-al-editar.js.)
//
// Al volver con «Atrás», el navegador puede reponer lo escrito y la unidad con que se dejó la captura
// después de correr este script: al mostrarse la página se vuelve a leer en qué unidad va lo escrito,
// y sus cifras la siguen. Si el campo de la cantidad vuelve a lo del servidor (autocomplete="off", el
// conteo), su selector lo lleva también: vuelven juntos.
//
// Al reabrir algo capturado en una unidad que dejó de aplicar, el selector lleva su pk en
// data-ya-no-aplica (almacen.forms.selector_al_reabrir). Su factor va contra la unidad de Opus
// anterior y el almacén no la conoce, así que no se convierte: al dejarla, o al volver a ella, lo
// escrito (la cantidad y el precio) se vacía para escribirlo en la unidad elegida.
//
// Mejora progresiva: sin JavaScript la pantalla funciona igual, con las equivalencias como lista
// y sin máx. La validación que manda es la del servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  // En un formulario con prefijo (<prefijo>-cantidad), los mismos campos van tras el prefijo. En
  // el conteo (c-<renglón> y u-<renglón>), lo contado va marcado y el selector es el del
  // componente.
  function campoDe(captura) {
    return captura.querySelector(
      "input[name^=cantidad], input[name$='-cantidad'], input[data-cantidad]"
    );
  }

  function selectorDe(captura) {
    return captura.querySelector(
      "select[name^=unidad], select[name$='-unidad'], [data-selector-de-unidad] select"
    );
  }

  function enUnidad(captura, opcion) {
    var unidades = captura.querySelectorAll("[data-en-unidad]");
    for (var i = 0; i < unidades.length; i += 1) {
      if (unidades[i].dataset.opcion === opcion) {
        return unidades[i];
      }
    }
    return null;
  }

  function elegida(captura) {
    var selector = selectorDe(captura);
    return (
      enUnidad(captura, selector ? selector.value : "") ||
      captura.querySelector("[data-en-unidad]")
    );
  }

  // El data-en-unidad de la unidad `opcion`, del molde de la captura y lo que convirtió el
  // almacén: cada cifra y cada tope en su data-<clave> (el tope, como se escribe en el campo) y
  // en los «{clave}» de los textos, con «{nombre}».
  function armar(molde, opcion, convertido) {
    var nueva = molde.content.firstElementChild.cloneNode(true);
    var textos = { nombre: convertido.nombre };
    var cifras = convertido.cifras || {};
    var topes = convertido.topes || {};
    Object.keys(cifras).forEach(function (clave) {
      textos[clave] = cifras[clave];
      nueva.setAttribute("data-" + clave, cifras[clave]);
    });
    Object.keys(topes).forEach(function (clave) {
      textos[clave] = topes[clave].texto;
      nueva.setAttribute("data-" + clave, topes[clave].campo);
    });
    function llenar(texto) {
      return texto.replace(/\{([a-z-]+)\}/g, function (todo, clave) {
        return Object.prototype.hasOwnProperty.call(textos, clave) ? textos[clave] : todo;
      });
    }
    Array.prototype.forEach.call(nueva.attributes, function (atributo) {
      atributo.value = llenar(atributo.value);
    });
    nueva.textContent = llenar(nueva.textContent);
    nueva.dataset.enUnidad = "";
    nueva.dataset.opcion = opcion;
    molde.parentNode.insertBefore(nueva, molde);
    return nueva;
  }

  function hayMaximo(unidad) {
    return Number(unidad.dataset.tope) > 0;
  }

  // A 4 decimales a lo más, con separador de miles, como las cifras de la pantalla.
  function escribir(n) {
    return n.toLocaleString("en-US", { maximumFractionDigits: 4 });
  }

  function conLoTecleado(texto, tecleado, quedan) {
    return texto
      .replace("{exceso}", escribir(tecleado - quedan))
      .replace("{pides}", escribir(tecleado));
  }

  function revisar(captura) {
    var unidad = elegida(captura);
    var campo = campoDe(captura);
    // Cada unidad también trae su texto en data-aviso: el aviso es el que no es una unidad.
    var aviso = captura.querySelector("[data-aviso]:not([data-en-unidad])");
    var motivo = captura.querySelector("[data-motivo]");
    if (!unidad || !campo) {
      return;
    }
    var tecleado = Number(campo.value);
    var hay = campo.value !== "" && !isNaN(tecleado);
    var hasta = unidad.dataset.acepta !== undefined ? unidad.dataset.acepta : unidad.dataset.tope;
    var rebasa = hay && tecleado > Number(hasta);
    var sinMotivo = unidad.dataset.sinMotivo;
    var pideMotivo = hay && sinMotivo !== undefined && tecleado > Number(sinMotivo);
    if (aviso) {
      // Lo por requisitar puede pasar del máx (el saldo de la obra): si rebasa los dos, el aviso
      // dice el que pide motivo.
      var texto = "";
      if (pideMotivo) {
        texto = conLoTecleado(unidad.dataset.avisoDeMotivo, tecleado, Number(sinMotivo));
      } else if (rebasa) {
        texto = unidad.dataset.aviso;
      }
      aviso.textContent = texto;
      aviso.hidden = texto === "";
    }
    if (motivo && !motivo.dataset.pedido) {
      motivo.hidden = !pideMotivo;
    }
    var falta = motivo && motivo.querySelector("[data-falta-motivo]");
    if (falta) {
      falta.hidden = pideMotivo || motivo.querySelector("textarea").value.trim() !== "";
    }
  }

  function mostrar(captura) {
    var unidad = elegida(captura);
    if (!unidad) {
      return;
    }
    captura.querySelectorAll("[data-muestra]").forEach(function (elemento) {
      var texto = unidad.dataset[elemento.dataset.muestra];
      if (texto === undefined) {
        return;
      }
      elemento.textContent = texto;
      elemento.hidden = texto === "";
    });
    captura.querySelectorAll("meter[data-medida]").forEach(function (barra) {
      if (unidad.dataset.medidaMax !== undefined) {
        barra.max = unidad.dataset.medidaMax;
        barra.value = unidad.dataset.medidaValor;
      }
    });
    var boton = captura.querySelector("[data-maximo]");
    if (boton) {
      boton.hidden = !hayMaximo(unidad);
    }
    revisar(captura);
  }

  function preparar(captura) {
    var campo = campoDe(captura);
    var selector = selectorDe(captura);
    var boton = captura.querySelector("[data-maximo]");
    var lista = captura.querySelector("[data-equivalencias]");
    var motivo = captura.querySelector("[data-motivo]");
    if (lista) {
      lista.hidden = true;
    }
    if (motivo && !motivo.hidden) {
      motivo.dataset.pedido = "si"; // El servidor ya lo pidió: se queda a la vista.
    }
    if (boton && campo) {
      boton.addEventListener("click", function () {
        var unidad = elegida(captura);
        if (unidad && hayMaximo(unidad)) {
          campo.value = unidad.dataset.tope;
          campo.dispatchEvent(new Event("input", { bubbles: true }));
        }
      });
    }
    if (campo) {
      campo.addEventListener("input", function () {
        revisar(captura);
      });
    }
    if (motivo) {
      motivo.addEventListener("input", function () {
        revisar(captura);
      });
    }
    if (selector) {
      convertirAlCambiar(captura, selector, campo);
    }
    mostrar(captura);
  }

  // Cada formulario con capturas que convierten: cuántas esperan su conversión. Se escucha el
  // envío en captura, antes que los demás que lo atienden.
  var esperan = new WeakMap();

  function vigilarElEnvio(formulario) {
    if (esperan.has(formulario)) {
      return;
    }
    esperan.set(formulario, 0);
    formulario.addEventListener(
      "submit",
      function (evento) {
        if (esperan.get(formulario) > 0) {
          evento.preventDefault();
        }
      },
      true
    );
  }

  // La espera de una captura: su aviso, junto al selector, y la cuenta de su formulario.
  function esperaDe(captura, componente, selector) {
    var formulario = selector.form || captura.closest("form");
    var esperando = false;
    var aviso = document.createElement("span");
    aviso.className = "tenue";
    aviso.setAttribute("role", "status");
    aviso.dataset.convirtiendoLaUnidad = "";
    aviso.hidden = true;
    componente.appendChild(aviso);
    if (formulario) {
      vigilarElEnvio(formulario);
    }
    return function (si) {
      if (si === esperando) {
        return;
      }
      esperando = si;
      aviso.textContent = si ? "Convirtiendo las cantidades…" : "";
      aviso.hidden = !si;
      if (formulario) {
        esperan.set(formulario, esperan.get(formulario) + (si ? 1 : -1));
      }
    };
  }

  // El aviso de que se convirtió el precio, bajo su campo: `decir(convertido, escrito)`, con lo que
  // contestó el almacén y el que se escribió, y `quitar()`.
  function avisoDelPrecio(precio) {
    var aviso = document.createElement("p");
    aviso.className = "precio-convertido";
    aviso.setAttribute("role", "status");
    aviso.dataset.precioConvertido = "";
    aviso.hidden = true;
    (precio.closest(".en-linea") || precio).insertAdjacentElement("afterend", aviso);
    function quitar() {
      aviso.hidden = true;
      aviso.textContent = "";
    }
    precio.addEventListener("input", quitar);
    return {
      quitar: quitar,
      decir: function (convertido, escrito) {
        if (!convertido.se_convirtio) {
          return;
        }
        var dejar = document.createElement("button");
        dejar.type = "button";
        dejar.textContent = "Dejar " + convertido.el_precio_era;
        dejar.addEventListener("click", function () {
          precio.value = escrito;
          precio.dispatchEvent(new Event("input", { bubbles: true })); // Quita el aviso.
          precio.focus();
        });
        aviso.textContent = convertido.se_convirtio + " ";
        aviso.appendChild(dejar);
        aviso.hidden = false;
      },
    };
  }

  function vaciar(campo) {
    if (campo && campo.value !== "") {
      campo.value = "";
      campo.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }

  function convertirAlCambiar(captura, selector, campo) {
    var componente = selector.closest("[data-selector-de-unidad][data-convertir]");
    var precio =
      componente && componente.dataset.decimalesDelPrecio !== undefined
        ? captura.querySelector("input[name^=precio]")
        : null;
    var delPrecio = precio ? avisoDelPrecio(precio) : null;
    var yaNoAplica = selector.dataset.yaNoAplica; // la opción que no se convierte, si la hay
    var enLaUnidad = selector.value; // la unidad en que va lo escrito
    var pedida = 0; // la última conversión: una respuesta vieja no pisa a la nueva
    var esperar = componente ? esperaDe(captura, componente, selector) : function () {};
    window.addEventListener("pageshow", function () {
      if (pedida === 0) {
        enLaUnidad = selector.value;
        mostrar(captura);
      }
    });
    selector.addEventListener("change", function () {
      var de = enLaUnidad;
      var a = selector.value;
      if (delPrecio) {
        delPrecio.quitar();
      }
      if (de !== a && (de === yaNoAplica || a === yaNoAplica)) {
        vaciar(campo);
        vaciar(precio);
      }
      var destino = enUnidad(captura, a);
      var molde = destino ? null : captura.querySelector("template[data-molde-de-unidad]");
      var escrito = campo ? campo.value.trim() : "";
      var precioEscrito = precio ? precio.value.trim() : "";
      var esta = (pedida += 1);
      if (!componente || de === a || (escrito === "" && precioEscrito === "" && !molde)) {
        enLaUnidad = a;
        esperar(false);
        mostrar(captura);
        return;
      }
      esperar(true);
      var datos = new URLSearchParams(molde ? molde.dataset.enOpus : "");
      datos.set("a", a);
      if (componente.dataset.decimales !== undefined) {
        datos.set("decimales", componente.dataset.decimales);
      }
      if (precioEscrito !== "") {
        datos.set("de", de);
        datos.set("precio", precioEscrito);
        datos.set("decimales_del_precio", componente.dataset.decimalesDelPrecio);
      }
      if (escrito !== "") {
        var origen = enUnidad(captura, de);
        datos.set("de", de);
        datos.set("cantidad", escrito);
        if (origen) {
          datos.set("tope_de", origen.dataset.tope);
        }
        if (destino) {
          datos.set("tope_a", destino.dataset.tope);
        }
      }
      // La dirección puede traer ya lo suyo (el conteo, ?renglon=): lo escrito se le suma.
      var direccion = new URL(componente.dataset.convertir, window.location.href);
      datos.forEach(function (valor, clave) {
        direccion.searchParams.append(clave, valor);
      });
      fetch(direccion, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (respuesta) {
          if (!respuesta.ok) {
            throw new Error(String(respuesta.status));
          }
          return respuesta.json();
        })
        .then(function (convertido) {
          if (esta !== pedida) {
            return;
          }
          enLaUnidad = a;
          esperar(false);
          if (molde && !enUnidad(captura, a)) {
            armar(molde, a, convertido);
          }
          // Si mientras tanto se tecleó otra cantidad, ya va en la unidad nueva.
          var reemplaza = convertido.cantidad !== undefined && campo.value.trim() === escrito;
          if (reemplaza) {
            campo.value = convertido.cantidad;
          }
          // Igual el precio.
          var reemplazaElPrecio =
            convertido.precio !== undefined && precio.value.trim() === precioEscrito;
          if (reemplazaElPrecio) {
            precio.value = convertido.precio;
          }
          mostrar(captura);
          if (reemplaza) {
            campo.dispatchEvent(new Event("input", { bubbles: true }));
          }
          if (reemplazaElPrecio) {
            precio.dispatchEvent(new Event("input", { bubbles: true }));
            delPrecio.decir(convertido, precioEscrito);
          }
        })
        .catch(function () {
          if (esta !== pedida) {
            return;
          }
          // Lo escrito sigue en la de antes: el selector regresa a ella.
          esperar(false);
          selector.value = de;
          mostrar(captura);
        });
    });
  }

  document.querySelectorAll("[data-captura]").forEach(preparar);

  document.querySelectorAll("[data-todo]").forEach(function (todo) {
    var formulario = todo.form || todo.closest("form");
    if (!formulario) {
      return;
    }
    todo.hidden = false;
    todo.addEventListener("click", function () {
      formulario.querySelectorAll("[data-maximo]").forEach(function (boton) {
        if (!boton.hidden) {
          boton.click();
        }
      });
    });
  });
})();
