# Reglas de relevancia

El filtro es determinista y no usa IA. Implementación:
`src/mpmonitor/services/relevance.py`.

## Categorías

| Categoría | Ejemplos de términos |
|---|---|
| Desarrollo web | sitio web, página web, portal web, desarrollo web |
| Aplicaciones web | aplicación web, app web, sistema web |
| Software a medida | software, software a medida, desarrollo de software |
| Sistemas de gestión | sistema de gestión, gestión documental, workflow |
| Plataformas | plataforma, plataforma web |
| Automatización | automatización, RPA, robotización |
| Integraciones | integración, API, interoperabilidad, servicio web |
| Soporte informático | soporte informático, mantenimiento, mesa de ayuda |
| Hosting | hosting, cloud, servidor, certificado SSL |
| Consultoría informática | consultoría informática, arquitectura de software |
| UX/UI | UX, UI, usabilidad, accesibilidad web |

## Puntaje

- Título: 6 puntos por término.
- Ítems/productos: 5 puntos por término.
- Descripción: 5 puntos por término.
- Cada categoría adicional: +2.
- Región del Maule: +2.
- Ejecución remota explícita: +2.
- Término negativo: -3, con tope de -6.
- Puntaje máximo: 100.
- Umbral inicial: 5.

Los términos negativos no descartan por sí solos si no hay categorías
tecnológicas. Reducen el puntaje cuando hay coincidencias positivas.

## Modalidad de trabajo

- Remoto: remoto, teletrabajo, trabajo a distancia, en línea, online, virtual.
- Presencial: presencial, visita a terreno, en dependencias, en oficinas.
- Mixto: aparecen señales de ambas modalidades, o se indica mixto/híbrido.
- Desconocido: sin evidencia textual. No se asume remoto.

## Límites

- El listado de Licitaciones solo permite prefiltrar por título; la descripción
  y los ítems aparecen en el detalle.
- El listado de Compra Ágil entrega nombre, no descripción.
- Los requisitos, garantías y experiencia no están en las APIs.
- La detección de remoto/presencial es heurística textual y puede requerir
  revisión humana.
