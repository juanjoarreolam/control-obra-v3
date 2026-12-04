# Avisos por WhatsApp desde la app: qué hace falta y cuánto cuesta

Investigación del issue #211 (hijo del mapa #1), salida del grilling del corte 5 (#210). Fuentes primarias (Meta, Twilio, 360dialog, Render) verificadas el **2026-10-19**. Caso: la app (Django en Render) manda avisos salientes de notificación, p. ej. «La obra X no tiene programa semanal para las 2 semanas siguientes», a unos 10-15 empleados en México. No hace falta chat de entrada. Tope de hosting: 50 USD al mes con IVA, de los que ya se gastan ≈ 33.

## Resumen

| Opción | Requisitos | Costo fijo/mes | Costo por mensaje | ≈ 330 mensajes/mes | Tiempo de alta |
|---|---|---|---|---|---|
| **Meta Cloud API directa** | Meta Business + app en developers.facebook.com + número propio libre de WhatsApp + nombre para mostrar + tarjeta en Meta + plantilla utility aprobada + opt-in | 0 USD (+1 USD si el envío va en un cron de Render) | 0.0085 USD (0.1565 MXN) | **≈ 2.8 USD** (+ IVA si Meta lo aplica, sin confirmar) | 1-3 días hábiles |
| Twilio (BSP) | Cuenta Twilio con saldo + los mismos trámites de Meta vía Embedded Signup | 0 USD declarados | 0.0085 + 0.005 = 0.0135 USD | ≈ 4.5 USD | 1-3 días |
| 360dialog (BSP) | Como Meta directa | 49 EUR | 0.0085 USD, sin recargo | ≈ 60 USD | 1-3 días |
| App WhatsApp Business sin API | — | 0 | 0 | No automatiza; las herramientas no oficiales llevan a baneo | — |
| Grupo de WhatsApp vía API | Cuenta oficial verificada (palomita verde) y grupos creados por la empresa | — | por mensaje | No aplica | — |

**Recomendación:** Meta Cloud API directa con `requests`. Cabe de sobra: ≈ 3 USD más 1 USD de cron. Twilio solo si no se quiere tocar el panel de desarrolladores de Meta.

## 1. Meta Cloud API directa, sin intermediario

- **Se puede usar sin BSP.** La guía «Get started» describe el alta en el App Dashboard sin socio. <https://developers.facebook.com/docs/whatsapp/cloud-api/get-started>
- **Requisitos:** cuenta de Facebook/Meta registrada como desarrollador, un *business portfolio* y una app con el producto WhatsApp.
- **Número de teléfono propio** que reciba SMS o llamada de verificación y **que no esté en uso en WhatsApp**: «Numbers already in use with WhatsApp cannot be registered unless they are deleted first»; registrado en la API, «cannot be used with WhatsApp Messenger». Se registra un nombre para mostrar. <https://developers.facebook.com/docs/whatsapp/cloud-api/phone-numbers>
- **La verificación de negocio no es obligatoria para empezar.** Un portfolio nuevo tiene límite de 250 destinatarios únicos por 24 h; la verificación es una de las vías para subir a 2 000, no un requisito. Sin verificar, 250 plantillas como máximo. <https://developers.facebook.com/docs/whatsapp/messaging-limits> y <https://developers.facebook.com/docs/whatsapp/overview/business-accounts>
- **Método de pago en Meta** (tarjeta) ligado a la cuenta: desde el 2026-09-30, sin método de pago se puede perder la entrega.
- **Plantillas aprobadas** por categoría (utility, marketing, authentication). Revisión automática, «up to 24 hours». <https://developers.facebook.com/docs/whatsapp/business-management-api/message-templates>
- **Utility vs marketing:** utility = no promocional y específico para el usuario (alertas, recordatorios, actualizaciones de estado). Si Meta juzga que una plantilla marcada utility es marketing, la aprueba como marketing y la cobra como tal (× 4.7 en México). Un aviso operativo como «la obra X no tiene programa» encaja como utility, pero la documentación solo da ejemplos con clientes: **sin confirmar** que un aviso interno a empleados se trate siempre así. Redactar sin nada promocional. <https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization>

### Precio vigente en México

Tarjeta de tarifas de Meta «effective October 1, 2026» (archivo del propio developers.facebook.com, modificado el 2026-09-30). Cobro **por mensaje entregado** desde el 2025-07-01. <https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing>

| Categoría | USD | MXN |
|---|---|---|
| Utility | 0.0085 | 0.1565 |
| Marketing | 0.0397 | 0.7298 |
| Authentication | 0.0085 | — |
| Service | 0.0085 | — |

Sin niveles por volumen en México por debajo de 1 000 000 de mensajes utility al mes. Facturación en MXN disponible desde el 2026-01-01.

### Cuota gratuita (lo que aplica hoy)

- 1 000 mensajes de **servicio** gratis al mes por número desde el 2026-10-01 (antes ilimitados), no acumulables. Son texto libre **solo dentro de la ventana de 24 h** que abre el usuario al escribir.
- Las plantillas utility dentro de la ventana de 24 h **dejaron de ser gratis el 2026-10-01**.
- **No hay cuota gratuita para plantillas utility que inicia la empresa**, que es este caso. Los mensajes del usuario hacia la empresa son gratis.
- El «free entry point» de 7 días solo aplica a conversaciones iniciadas por anuncios: no aplica.

### Ventana de 24 h y límites

- La ventana se abre cuando el usuario escribe o llama al número y se reinicia con cada mensaje suyo; cerrada, «you can only send pre-approved template messages». Como los avisos los inicia el sistema, **siempre irán como plantilla utility de pago**. <https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages.md>
- Números nuevos: 250 destinatarios únicos por 24 h rodantes a nivel portfolio; sube a 2 000 con verificación de negocio o con 2 000 mensajes entregados de calidad en 30 días, y después escala sola. Con 15 empleados no se roza.

## 2. Vía un BSP

- **Twilio:** «Twilio's per-message fee for WhatsApp is $0.005, inbound or outbound», más la tarifa de Meta que traslada al cliente; sin cuota mensual por número en esa página (precios de septiembre de 2026). <https://www.twilio.com/en-us/messaging/channels/whatsapp/pricing>. **Sin confirmar:** que su calculadora ya refleje el 0.0085 USD de octubre de 2026, si exige verificación de negocio para activar el número y el mínimo de recarga.
- **360dialog:** licencia de 49 EUR por número al mes (plan Regular), más las tarifas de Meta sin recargo. Fuera de presupuesto. <https://www.360dialog.com/pricing>
- **Gupshup:** solo un changelog (diciembre de 2025) con 6 % de recargo sobre marketing desde 2026-01-01; cuota mensual y tarifa en México **sin confirmar**.
- Otros con presencia en México (Wati, Aurora Inbox…) cobran suscripciones de decenas de USD al mes; descartados (solo fuentes secundarias).

## 3. Alternativas y reglas

- **Opt-in obligatorio.** «Businesses are required to obtain opt-in before messaging people on WhatsApp.» El método lo elige la empresa (web, en persona, en papel); debe decir claramente que la persona acepta recibir mensajes y el **nombre de la empresa**, y conviene explicar cómo darse de baja. <https://developers.facebook.com/docs/whatsapp/overview/getting-opt-in> y <https://whatsappbusiness.com/es-la/policy/>. Para empleados basta una casilla en su perfil de la app con fecha y texto del consentimiento guardados.
- **Grupos:** la API de mensajes es 1 a 1. Existe una Groups API nueva, pero exige cuenta oficial verificada (palomita verde), los grupos los crea la empresa por API y son solo por invitación; no cubre grupos existentes. No sirve. <https://developers.facebook.com/documentation/business-messaging/whatsapp/groups/get-started/>
- **App WhatsApp Business sin API:** no tiene API ni envíos programados. Un número que ya está en la app solo entra a la Cloud API por «Coexistence», que exige pasar por un socio con Embedded Signup. Automatizar la app con herramientas no oficiales viola las condiciones y lleva a suspensión. No vale. <https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users.md> y <https://faq.whatsapp.com/824303528016260/?locale=es_LA>
- **Vía «gratis» teórica:** si cada empleado escribiera al número a diario, se le podría contestar con texto libre dentro de los 1 000 gratis. Impracticable para avisos automáticos.

## 4. Librería en Python

- **No hay SDK oficial de Meta para Python**; el único SDK oficial (Node.js) está archivado desde el 2023-06-07. <https://github.com/WhatsApp/WhatsApp-Nodejs-SDK>
- **Basta `requests`.** Endpoint: `POST https://graph.facebook.com/v26.0/<PHONE_NUMBER_ID>/messages` con `Authorization: Bearer <token de usuario de sistema>`. <https://developers.facebook.com/docs/whatsapp/cloud-api/reference/messages>
- Si se quiere una librería: `pywa` (comunidad, MIT, 4.5.0 del 2026-09-24, Graph API 26.0). <https://pywa.readthedocs.io/en/latest/>

Ejemplo mínimo de envío de plantilla (cuerpo según <https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview/>):

```python
import requests
from django.conf import settings


def enviar_aviso(telefono_e164: str, obra: str, texto: str) -> dict:
    url = f"https://graph.facebook.com/v26.0/{settings.WA_PHONE_NUMBER_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": telefono_e164,  # "5255..." sin el signo +
        "type": "template",
        "template": {
            "name": "aviso_de_control_de_obra",  # plantilla utility aprobada, es_MX
            "language": {"code": "es_MX"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "parameter_name": "obra", "text": obra},
                        {"type": "text", "parameter_name": "texto", "text": texto},
                    ],
                }
            ],
        },
    }
    r = requests.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {settings.WA_ACCESS_TOKEN}"},
        timeout=15,
    )
    r.raise_for_status()
    return r.json()
```

`parameter_name` requiere crear la plantilla con `parameter_format: NAMED`; con parámetros posicionales se omite. El disparo diario cabe en un cron de Render (mínimo 1 USD al mes, prorrateado por segundo: <https://render.com/docs/cronjobs>) o en el web service ya pagado.

## 5. Lo que solo el usuario puede hacer

1. Conseguir un **número de la empresa** (SIM o línea fija/VoIP que reciba SMS o llamada) **que no esté en WhatsApp ni WhatsApp Business**; si hoy está en la app, borrar esa cuenta primero o usar otro número.
2. Crear o usar un **Meta Business Portfolio** (business.facebook.com) con una cuenta de Facebook como administrador; registrarse en developers.facebook.com y crear la app con el producto WhatsApp.
3. Añadir el número, verificarlo por SMS o llamada y registrar el **nombre para mostrar** (razón social o nombre comercial).
4. Agregar **método de pago** (tarjeta) a la cuenta de WhatsApp en WhatsApp Manager y elegir moneda (USD o MXN).
5. Crear un **usuario de sistema** y generar el **token permanente** con permiso `whatsapp_business_messaging` (variable de entorno en Render).
6. Crear y mandar a revisión la **plantilla utility en es_MX** (texto no promocional, con variables de obra y texto del aviso).
7. Recabar el **opt-in de cada empleado** (casilla en su perfil de la app con nombre de la empresa, qué recibirá, cómo darse de baja y fecha).
8. Opcional: **verificación de negocio** en Meta Business Suite si algún día se rebasan 250 destinatarios por día o se quiere la cuenta oficial; hoy no hace falta.

## Sin confirmar

- Si Meta añade **IVA del 16 %** a la factura de una empresa mexicana (no aparece en la tarjeta de tarifas).
- Si Twilio ya aplica el 0.0085 USD de octubre de 2026 y si exige verificación de negocio o recarga mínima para activar un número.
- Cuota mensual y tarifa en México de Gupshup.
- Documentos exactos de la verificación de negocio de Meta (centro de ayuda inaccesible sin sesión).
- Que Meta clasifique un aviso interno a empleados como utility en todos los casos.
- Tiempo real de aprobación del nombre para mostrar.
