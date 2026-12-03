# Registro de despliegues en producción

Historial breve y verificable de los despliegues reales. El procedimiento está en [despliegue.md](despliegue.md); el registro técnico detallado de cada intento queda solo en el equipo (`logs/despliegues.jsonl`, `.deploy/current.json` y los registros del respaldo), fuera del repositorio.

## OPS.10-M3-D — 2026-12-03

| Dato | Valor |
|---|---|
| Commit | `1c432e7` del historial de desarrollo previo a la publicación (ese historial no se incluye en este repositorio) |
| Comando | `./scripts/Deploy-Local.ps1 -Ref <rama> -Commit <sha>` con la rama y el commit indicados |
| Duración | unos 40 s |
| Resultado | satisfactorio; sin rollback y sin migraciones (la base ya estaba en la cabeza) |
| Momento | justo después de una sincronización programada de Gmail terminada `ok` |

**Respaldo y verificación.** El paso 4 creó un respaldo cifrado nuevo y lo verificó antes de construir: SHA-256, restauración de prueba con los conteos del manifiesto coincidentes y el ATS piloto íntegro. En `backup_runs` quedaron las dos filas esperadas (`backup ok` y `verify ok`) del mismo archivo y no aparecieron carpetas temporales nuevas.

**PostgreSQL y datos.** La base se conservó: el mismo contenedor, sin reinicios, sano, con el mismo volumen de datos y Alembic en `0021_gmail_history_audit`. Los conteos de datos no cambiaron respecto de la fotografía previa al despliegue.

**Permisos del rol de la API.** El paso 7 vuelve a aplicar el rol de la API. Después del despliegue, los permisos comparados (tablas y secuencias, base, esquema, privilegios por defecto y atributos del rol) coincidieron exactamente con la línea base tomada antes, sin diferencias.

**Servicios.** Se recrearon con la imagen del commit:

- **API:** sana; `/api/health` informa `1c432e7` y la base `ok`; hay un solo contenedor de API y el registro no tiene errores.
- **ATS piloto:** sano; `/health` responde `ok`, con su volumen de datos montado.
- **Panel web:** en marcha; `/version.json` informa `1c432e7`, sirve la aplicación y llega a la API.

**Política y actividad.** La política de postulaciones sigue en modo supervisado y la parada de emergencia está desactivada. No hubo envíos nuevos.

**Gmail y búsquedas.** La primera sincronización programada después del despliegue terminó `ok` y el checkpoint no retrocedió. Poco después del arranque de la API, el programador ejecutó un ciclo de búsquedas automáticas: todas las fuentes completadas correctamente y sin envíos. Es el comportamiento normal tras cada arranque de la API, no una acción del despliegue.

**Registro.** El registro local de despliegues anota el intento con resultado `ok` y la versión vigente apunta a `1c432e7`. Las imágenes de la versión anterior siguen disponibles (también como `:previous`).

**Corte de servicio (estimación).** Se estimó con las horas de creación e inicio de los contenedores, no con los eventos de Docker, que ya no estaban disponibles: la API y el ATS piloto, unos segundos; el panel, alrededor de 1 s.

### Observaciones y tareas pendientes

- **Recreación pendiente de PostgreSQL.** El contenedor se conservó deliberadamente con `--no-recreate`, así que todavía conserva la configuración con la que fue creado, anterior al cambio de `restart` en Compose (OPS.7). Su política de reinicio efectiva ya es `no` por el `docker update` de OPS.6. La configuración actual de Compose se aplicará por completo cuando se recree en un próximo arranque en frío. Esto no invalida el despliegue ni requiere una corrección inmediata. Es una tarea operativa independiente, pendiente de planificación y autorización.
- **Rollback automático.** Sigue sin probarse en producción; solo está cubierto por `Test-Deploy.ps1`.
