# Habilitación gradual de fuentes y funciones (fase 10.6)

Cada fuente o función se activa por separado, después de validar sus permisos y resultados. Estado al 2026-11-30:

| Fuente o función | Estado | Validación hecha | Condición pendiente | Cómo activarla o desactivarla |
|---|---|---|---|---|
| Get on Board (feed y API pública) | ✅ Activa | ejecuciones reales registradas; ofertas vigentes importadas con modalidad y tecnologías | confirmar sus términos de uso; no usar los datos para entrenar modelos | `DISCOVERY_SOURCES` en `.env` (quitar `getonbrd`) |
| Tableros de empresas (Greenhouse, Lever, Ashby) | ✅ Activa | 7 tableros públicos; solo endpoints GET documentados | — | `DISCOVERY_SOURCES` (`companies`) o pausar cada empresa en **Ofertas › Fuentes** |
| Registro manual de ofertas | ✅ Activa | el sistema no visita el enlace | — | uso a demanda |
| ATS piloto (sandbox) | ✅ Activa | flujo completo, reintentos y conciliación | solo para pruebas | `PILOT_ATS_URL=` vacío y quitar `pilot` de `DISCOVERY_SOURCES` |
| Evaluación (reglas locales) | ✅ Activa | 5.000 ofertas en 7–9 s; aceptación | — | siempre activa |
| Envío asistido (portales reales) | ✅ Activa | prueba en base real con transacción revertida | — | siempre bajo tu acción |
| Envío automático en portales reales | ⛔ No disponible | ninguna plataforma autoriza la API de postulación del candidato | una API con credenciales del candidato y términos que lo permitan | nuevo adaptador con la interfaz del piloto |
| Gmail, lectura (seguimiento) | ✅ Activa | lectura verificada con una cuenta real; filtro de boletines ajustado | autorización de Google en modo Prueba (vence a los 7 días) | **Correo › Desconectar** |
| Gmail, envío del reporte | ✅ Activa | recepción verificada en la bandeja de entrada | la misma | **Resumen › Revocar permiso de envío** |
| Política: modo supervisado | 🟡 Disponible, apagada | aceptación | revisar la cola unos días antes de pasar a autónomo | **Autonomía › Modo** |
| Política: modo autónomo | 🟡 Disponible, apagada | aceptación en el piloto; solo actúa por canales automáticos | de momento solo tiene efecto en el ATS piloto | **Autonomía › Modo** (pide confirmación) |
| Respaldos, verificación y simulacro | ✅ Activos | simulacro completo correcto | Docker Desktop y el sistema deben estar abiertos a la hora programada (21:30 y domingo 12:00) | `Register-Tasks.ps1` (`-Remove` para quitarlas) |
| Inicio automático con Windows | ⛔ Descartado por alcance (fase 10.5) | — | el sistema se inicia manualmente con `Start-Local.ps1` | — |

**Orden recomendado** para ampliar la autonomía:
1. Modo **supervisado** durante una o dos semanas, revisando las decisiones registradas.
2. Ajustar los umbrales, los consentimientos permanentes y las respuestas estándar (con `{empresa}`).
3. Si aparece un canal automático autorizado, habilitarlo primero con un límite diario bajo (2 o 3) y un horario acotado.

Cada cambio de política queda versionado y la **parada de emergencia** está siempre disponible.
