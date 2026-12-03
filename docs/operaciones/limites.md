# Límites medidos (fase 10.3)

Medido el 2026-11-30 con `./scripts/Test-Acceptance.ps1` en un entorno aislado (`ajh-accept`): base propia, datos sintéticos y el mismo hardware y las mismas imágenes del sistema en uso. Los resultados completos de cada ejecución quedan en `logs/aceptacion-*.json`. Repite la medición después de cambios grandes.

## Tiempos

| Operación | Volumen | Resultado | Lectura |
|---|---|---|---|
| Evaluar ofertas (reglas locales) | 5.000 ofertas | 7–9 s (≈1,4–1,8 ms por oferta) | holgado según el volumen de uso |
| Listar ofertas (`/api/offers`, 500) | 5.000 en la base | **0,07 s** (antes 2,3 s) | se pasó el filtro, el orden y la paginación a SQL |
| Métricas del Resumen | 5.000 ofertas | 0,5 s | |
| Generar el reporte diario | 5.000 ofertas | 0,4–0,6 s | |
| Procesar correos (clasificar y vincular) | 500 correos | 1,0 s (≈2 ms por correo) | Gmail limita antes: 300 correos por sincronización, cada 5 min |
| Extraer un CV DOCX | 120 párrafos | 0,02 s | |
| Extraer un CV PDF escaneado (OCR) | 3 páginas | ≈3 s (≈1 s por página) | tope: 12 páginas con OCR y 15 s por página (≈3 min en el peor caso), fuera del hilo principal |
| Búsqueda real en Get on Board | ejecuciones reales registradas | media 42 s, máx. 114 s por ejecución; ≈17 consultas por ejecución | cada 12 h, 1 consulta por segundo |
| Flujo completo de aceptación | 10 pasos | < 2 s en total (sin la espera de la «respuesta perdida» del piloto) | |

## Tamaños

| Límite | Valor | Comprobado |
|---|---|---|
| Petición a la API | 11 MB | 12 MB → rechazada (413) |
| CV (PDF o DOCX) | 10 MB | 10,5 MB → rechazado (413) |
| CV: páginas leídas / páginas con OCR | 40 / 12 | resolución 150 ppp, máx. 24 MP por página |
| CV DOCX descomprimido | 50 MB y 2.000 entradas | protege contra «bombas zip» |
| Comprobante de envío asistido | 5 MB (PNG, JPG o PDF verificados por su firma) | |
| Adjuntos en el ATS piloto | 5 MB | |
| Respuestas de APIs externas | 1 MB (ATS piloto) y 5 MB (Gmail) | |

## Volumen y ritmo

| Concepto | Límite |
|---|---|
| Postulaciones por día | 10 en total (tope global, incluye las que están en curso); la política autónoma puede fijar menos |
| Envíos automáticos | máx. 1 por pasada (cada 10 min), por hora y con minutos mínimos entre envíos, según la política |
| Reintentos de un envío | 3, con espera exponencial; un resultado incierto se consulta antes de reintentar |
| Sincronización de Gmail | cada 5 min, máx. 300 correos nuevos por pasada; primera pasada: 30 días |
| Sesiones del panel | 20 simultáneas; 8 h de duración y 1 h sin actividad |
| Conexiones de la API a la base | máx. 30 (rol `jobhunter_app`); consultas de máx. 120 s; transacción inactiva máx. 5 min |
| Respaldos | 14 en `backups/` (y 14 en la copia externa) |

## Lo que no hace el sistema

- **No opera con el equipo apagado.**
  - No hay componentes en la nube: búsqueda, Gmail, política, reporte y respaldos corren en los contenedores locales.
  - Con el equipo apagado no se buscan ofertas, no se envía nada y no se lee el correo.
  - Al encender, el sistema no arranca solo: la persona abre Docker Desktop y ejecuta `./scripts/Start-Local.ps1`. Si la tarea opcional *Respaldo diario* quedó pendiente, Windows la ejecuta al encender gracias a la opción de ejecutar lo que no se pudo a su hora (necesita Docker Desktop abierto).
  - Las tareas por intervalo (búsqueda, Gmail, política) retoman su ciclo normal; no se acumulan ejecuciones atrasadas.
- No postula de forma automática en portales reales: el único canal automático es el ATS piloto. Los demás son envío asistido (ver `docs/integrations/source-access.md`).
