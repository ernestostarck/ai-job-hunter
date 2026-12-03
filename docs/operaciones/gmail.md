# Sincronización de Gmail: funcionamiento, cortes y diagnóstico

La sincronización solo **lee** el buzón conectado. Nunca envía correos ni cambia el estado de una postulación sin que las reglas de estado lo permitan.

## Cómo se ejecuta

| Aspecto | Valor actual | Dónde |
|---|---|---|
| Frecuencia | cada `GMAIL_POLL_MINUTES` minutos (5 por defecto; sin variable definida en producción) | `backend/app/main.py` |
| Mecanismo | APScheduler (`BackgroundScheduler`) dentro del proceso de la API; trabajo `gmail-sync` → `email_sync.scheduled_sync` | `main.py`, `services/email_sync.py` |
| Solape dentro del proceso | `max_instances=1` y además un candado (`_sync_lock`) en `sync()`: una segunda pasada simultánea termina como `skipped` sin tocar nada | `email_sync.sync` |
| Solape entre procesos | no hay candado en la base: por eso debe haber **un solo** contenedor de API (el despliegue lo verifica) | `Deploy-Local.ps1`, paso 9 |
| Pasadas vencidas | `coalesce=True`: varias vencidas se juntan en una | `main.py` |
| Tolerancia a retrasos | `misfire_grace_time` no se define: APScheduler usa **1 segundo** | valor por defecto de APScheduler |
| Ventana | desde el checkpoint guardado menos un día (o los últimos 30 días si no hay checkpoint) | `email_sync._run` |
| Primera pasada tras arrancar la API | unos 5 minutos después del arranque | intervalo del trabajo |
| Desactivación | `SCHEDULER_ENABLED=false` (simulacro, pruebas aisladas) | `config.py` |

Cada pasada deja una fila en `email_sync_runs` (**Perfil › Correo › Historial**) con su estado: `running`, `ok`, `partial`, `error`, `reauthorize` o `interrupted`.

## Qué pasa si una pasada se corta

| Corte | Qué queda | Qué hace la siguiente pasada |
|---|---|---|
| Error inesperado dentro de la pasada | la pasada se cierra como `interrupted` con la clase del error | sigue normalmente |
| Proceso terminado sin poder cerrar la pasada (contenedor recreado o detenido, equipo apagado) | la fila queda `running`; los correos ya procesados quedan `done`; el resto sigue `pending` en la cola; **el checkpoint no avanza** | al empezar, marca `interrupted` toda pasada `running` más antigua que el tiempo máximo de una pasada más el margen; procesa los pendientes y solo entonces el checkpoint puede avanzar |
| Pasada omitida (ver abajo) | nada: no se crea fila | parte del checkpoint menos un día, así que cubre lo que llegó mientras tanto |

Ningún caso pierde correos ni los procesa dos veces: la cola es única por correo y el checkpoint nunca pasa por encima de un pendiente o un fallido. Lo comprueban `backend/tests/test_email_sync.py` y `backend/tests/test_scheduler.py`.

## Pasadas omitidas: diagnóstico del 30-11-2026

Faltaban tres pasadas programadas del mismo día: dos consecutivas y una tercera poco después. Se descartó la hipótesis inicial (carga de CPU durante las pruebas) con evidencia:

| Evidencia | Resultado |
|---|---|
| Registro del contenedor de la API (APScheduler escribe en stderr) | `Run time of job "scheduled_sync …" was missed by 0:00:33` y, más tarde, `… missed by 0:00:23` (y lo mismo para los otros trabajos), cada uno justo al reanudarse el equipo |
| Healthchecks de Docker (cada 30 s) | sin ningún healthcheck durante los dos intervalos de las omisiones: estaba detenido todo, no solo el planificador |
| Eventos de energía de Windows (Kernel-Power 506/507) | el equipo estuvo en **espera moderna** en esos mismos dos intervalos (el primero con un despertar breve), y cada omisión coincide con el momento de reanudarse |
| Historial de pasadas | ninguna `running` ni `interrupted`; todas duraron ≤ 1 s; el ritmo de cada 5 minutos se mantuvo, así que no hubo reinicio |

**Causa:** con el equipo en espera, la máquina virtual de Docker queda congelada. Al despertar, APScheduler encontró la hora de la pasada vencida hace más de 1 s (`misfire_grace_time`) y la descartó como «missed»; con `coalesce`, las dos pasadas consecutivas se juntaron en una sola omisión. No fue un bloqueo por otra pasada, ni un reinicio, ni una excepción (esas dejan `Gmail sync failed` en el registro o una fila `interrupted`).

**Impacto:** ninguno en datos. La pasada siguiente partió del checkpoint menos un día y procesó lo pendiente; solo se atrasó el procesamiento.

**Recomendación (no aplicada):** definir `misfire_grace_time` para el trabajo de Gmail (por ejemplo, el intervalo completo) haría que la pasada vencida se ejecute una vez al despertar. Cambiar la configuración del planificador es una decisión aparte y requiere autorización; `test_scheduler.py` documenta el comportamiento actual y el alternativo.

## Cómo diagnosticar una omisión

1. **Perfil › Correo › Historial**: ¿hay filas `interrupted` o `running` antiguas?
2. Registro de la API (solo líneas del planificador, sin contenido de correos):
   ```powershell
   # Reemplaza <inicio> y <fin> por el intervalo a revisar, en UTC (por ejemplo, 2026-01-15T10:00:00Z).
   docker logs --timestamps --since <inicio> --until <fin> ai-job-hunter-api-1 2>&1 |
     Select-String 'was missed by|maximum number of running instances|Gmail sync failed|Shutting down'
   ```
   - `was missed by` → descartada por retraso (equipo en espera o proceso congelado).
   - `maximum number of running instances` → la anterior seguía corriendo.
   - `Gmail sync failed` → excepción antes de crear la fila de la pasada.
   - `Shutting down` → la API se detuvo (despliegue, reinicio de Docker).
3. Huecos en los healthchecks del mismo registro y eventos de energía de Windows (`Get-WinEvent` del registro System, proveedor Kernel-Power, eventos 506/507) para confirmar una espera.

Si el registro del contenedor ya no cubre ese momento (contenedor recreado), la causa **no se puede determinar**; hay que declararlo así.

## Qué no hace esta sincronización

- No recupera correos anteriores a la ventana: la recuperación histórica es una operación aparte, explícita, auditable y con límites, que todavía no existe.
- No cambia su frecuencia, ventana ni lotes por sí sola, y un despliegue tampoco (lo verifica `Deploy-Local.ps1`).
