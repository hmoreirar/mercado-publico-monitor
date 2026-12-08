# Notas de las APIs oficiales

Documentación contrastada en diciembre de 2026. No se usaron endpoints ni
parámetros inventados.

## Licitaciones API v1

Base:

```text
https://api.mercadopublico.cl
```

Endpoint:

```text
GET /servicios/v1/publico/licitaciones.json
```

Autenticación: parámetro de query `ticket`.

Operaciones implementadas:

| Operación | Parámetros |
|---|---|
| Licitaciones por fecha | `fecha=ddmmaaaa`, `ticket` |
| Licitaciones activas | `estado=activas`, `ticket` |
| Detalle por código | `codigo=CODIGO`, `ticket` |

El listado entrega datos básicos. El detalle por código entrega comprador,
región, comuna, fechas, presupuesto, moneda, visibilidad del monto, tipo de
licitación e ítems.

Estados observados:

| Código | Estado |
|---|---|
| 5 | Publicada |
| 6 | Cerrada |
| 7 | Desierta |
| 8 | Adjudicada |
| 18 | Revocada |
| 19 | Suspendida |

Errores relevantes:

- Ticket inválido: HTTP 203 con cuerpo `{"Codigo": 203, "Mensaje": ...}`.
- Concurrencia: cuerpo con `Codigo: 10500`.
- Cuota: cuerpo o HTTP 429.
- Los errores de negocio pueden venir con HTTP 2xx; se revisa el cuerpo.

Particularidades:

- `FechaCierre` superior puede ser `null`; la fecha válida está en
  `Fechas.FechaCierre`.
- Las fechas del detalle no incluyen zona horaria. Se interpretan como
  `America/Santiago` y se convierten a UTC.
- No existe filtro por región. La región solo aparece en el detalle.
- No entrega bases, garantías, experiencia ni requisitos administrativos o
  técnicos.
- Cuota oficial: 10.000 solicitudes diarias por ticket.

## Compra Ágil API v2

Base:

```text
https://api2.mercadopublico.cl
```

Endpoints:

```text
GET /v2/compra-agil
GET /v2/compra-agil/{codigo}
```

Autenticación: header `ticket`.

Parámetros oficiales del listado:

- `publicado_desde`, `publicado_hasta`
- `cambio_desde`, `cambio_hasta`
- `ttl_cambio_ms`
- `estado`
- `region`
- `id` o `q`, mutuamente excluyentes
- `numero_pagina`
- `tamano_pagina` máximo 50
- `ordenar_por`

La API no documenta `page` ni `page_size`. El cliente recibe `page` y
`page_size` como nombres internos, pero envía `numero_pagina` y
`tamano_pagina`, que son los nombres oficiales.

Estados:

- `publicada`
- `cerrada`
- `desierta`
- `cancelada`
- `proveedor_seleccionado`
- `oc_emitida` (definido, pero no usado en la práctica)

Limitaciones:

- No existe filtro `codigo_organismo`; se filtra localmente por RUT u organismo.
- `oc_emitida` está definido pero no se usa en la práctica.
- Los documentos solo se entregan como `id` y `nombre`; no hay URL de descarga
  documentada.
- No entrega bases, garantías, experiencia ni requisitos.
- Cuota diaria por ticket. HTTP 429 al agotarse.
- Respuesta con `success: "OK"` o `success: "NOK"` y arreglo `errors`.

## Fechas

- Licitaciones: ISO-8601 sin offset. Se asume `America/Santiago`.
- Compra Ágil: ISO-8601 con `Z` normalmente. Si viene sin offset, se asume
  `America/Santiago`.
- El dominio recibe `datetime` con zona horaria, siempre convertido a UTC.
- No se asigna UTC directamente a una fecha ingenua.

## Estrategia de errores del cliente

| Situación | Excepción |
|---|---|
| Ticket ausente | `MissingTicketError` |
| HTTP 401/403 o código 203 | `AuthenticationError` |
| HTTP 429 o código 429 | `QuotaExhaustedError` |
| HTTP 5xx | `SourceHTTPError` |
| HTTP 4xx | `SourceHTTPError` |
| HTTP 404 | `SourceNotFoundError` |
| Timeout o conexión | `SourceConnectionError` |
| JSON inválido o estructura inesperada | `InvalidResponseError` |
| Código 10500 o mensaje de concurrencia | `APIConcurrencyError` |
| Tope local de solicitudes | `RequestBudgetExceeded` |

Reintentos:

- Conexión, timeout, HTTP 5xx y concurrencia 10500.
- Backoff exponencial configurable, con jitter opcional.
- No se reintentan autenticación, cuota agotada, respuestas inválidas ni 4xx.
- Las solicitudes se serializan con lock. No hay llamadas concurrentes.

## Verificación

Las pruebas usan `httpx.MockTransport` y fixtures locales. No realizan llamadas
reales ni requieren ticket.
