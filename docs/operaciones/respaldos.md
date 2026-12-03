# Respaldos verificables y restauración (G-F.1)

Cómo se respalda AI Job Hunter, qué contiene cada respaldo, cómo se verifica y qué está probado de verdad. Los comandos se ejecutan en PowerShell desde la carpeta del proyecto.

## Qué contiene un respaldo (formato `ai-job-hunter-backup/2`)

`backups/ai-job-hunter-AAAAMMDD-HHMMSS.ajhbak`, cifrado con AES-256-CBC y autenticado con HMAC-SHA256 (PBKDF2, 600.000 iteraciones). Junto a él, `…ajhbak.sha256` guarda el SHA-256 del archivo cifrado.

| Parte | Contenido |
|---|---|
| `database.dump` | `pg_dump -Fc` de la base |
| `app_data.tgz` | CV, paquetes, envíos y comprobantes (volumen `app_data`) |
| `pilot.db` + `pilot_files.tgz` | ATS piloto: copia en línea de su SQLite y sus adjuntos (volumen `pilot_data`) |
| `manifest.json` | metadatos para validar la restauración (abajo) |

**Manifiesto:** formato, identificador del respaldo, fecha, revisión Alembic, SHA-256 de cada parte y:

- `database.tables`: filas de **cada** tabla;
- `database.email_sync_items_by_state`, `email_sync_runs_by_status`, `email_messages_by_state`: cola, pasadas y correos de Gmail por estado;
- `database.integrations`: estado de cada integración (`gmail`, `gmail_send`), sin direcciones ni tokens;
- `database.gmail_checkpoint` (fecha UTC) y `database.audit_max_id`;
- `pilot`: integridad, filas por tabla, huellas SHA-256 del contenido (sin el contenido), número y tamaño de adjuntos.

No contiene contraseñas, tokens, claves, contenido de correos ni direcciones. Una tabla que no existe en la revisión respaldada aparece como `null` (no aplica).

**Consistencia de los conteos:** el volcado y los conteos salen de la **misma instantánea**. Una sesión abre una transacción `REPEATABLE READ, READ ONLY`, exporta su instantánea (`pg_export_snapshot()`) y calcula los conteos; `pg_dump --snapshot` usa esa misma instantánea mientras la sesión sigue abierta. Lo que la API escriba durante el respaldo no entra ni en el volcado ni en los conteos, así que un conteo distinto al restaurar es siempre una discrepancia real. `Test-Restore.ps1` lo comprueba escribiendo en la base y en el ATS piloto durante el respaldo.

Los respaldos de formato 1 (anteriores a G-F.1) se siguen restaurando, pero no tienen conteos ni ATS piloto: su integridad de datos no se puede comparar.

## Verificaciones disponibles

| Comando | Qué prueba | Qué no prueba |
|---|---|---|
| `Backup-Local.ps1 -Verify` (tarea diaria, y paso 4 del despliegue) | HMAC y SHA-256; `pg_restore --exit-on-error` en un PostgreSQL temporal; **revisión y todos los conteos del manifiesto**; ATS piloto restaurado en un volumen temporal con integridad y conteos | estructura frente a las migraciones, triggers, uso por la aplicación |
| `Restore-Local.ps1 -Latest -Drill` (simulacro semanal) | lo anterior para la base (antes de migrar), archivos, `migrate`, API aislada, rol de privilegios mínimos, CV y paquetes presentes | estructura, triggers, endpoints de Gmail; **sí migra** después de comparar (reproduce una reinstalación) |
| `Test-Restore.ps1` | la restauración integral (abajo) | — |

### `Test-Restore.ps1`: restauración integral aislada

```powershell
./scripts/Test-Restore.ps1                         # autoprueba con datos sintéticos (no necesita respaldos reales)
./scripts/Test-Restore.ps1 -File backups\x.ajhbak  # un respaldo real (requiere autorización: descifra datos reales en una carpeta temporal)
```

Entorno: proyectos Compose `ajh-restoretest` (y `ajh-restoresrc` en la autoprueba) con base, volúmenes, redes y secretos aleatorios propios; sin puertos; sin tareas programadas; la API solo en redes internas; clave Gmail aleatoria, así que el token del respaldo no se puede descifrar (no hay acceso a Gmail). Imagen: la del commit actual (`git archive HEAD`) o `-Image`. Al terminar elimina contenedores, redes, volúmenes, etiquetas y archivos temporales, también si algo falla, y deja el informe JSON.

| Paso | Comprobación |
|---|---|
| Archivo | SHA-256 del `.ajhbak` frente a `.sha256`; descifrado autenticado; SHA-256 de cada parte |
| Restauración | `pg_restore --exit-on-error --single-transaction` con dueños y permisos |
| Revisión | la revisión restaurada debe ser **la del manifiesto**; si no, se detiene. Nunca migra para «arreglarla» |
| Estructura | frente a una base de referencia creada con las migraciones hasta la **misma** revisión (y el rol de la API), que además pasa por el mismo ciclo `pg_dump`/`pg_restore`: tablas, columnas y tipos, restricciones (PK, FK, CHECK, UNIQUE), índices, triggers, funciones, secuencias, propietarios, permisos, ACL del esquema, extensiones y privilegios por defecto deben ser **idénticos**. Frente a la referencia directa (sin ciclo) solo se admite la diferencia que el propio ciclo produce en la referencia (ver abajo) |
| Datos | todos los conteos del manifiesto, con detalle de postulaciones, correos, cola y pasadas de Gmail por estado, auditoría, `application_events`, integraciones, checkpoint y último evento de auditoría |
| Triggers | en cada tabla de solo inserción con filas: `UPDATE` y `DELETE` rechazados como dueño, también rechazados para el rol de la API, fila intacta y ningún cambio persistente (huella de toda la base antes y después) |
| Compatibilidad | `python -m app.db_compat` con la imagen: compatible y sin migraciones pendientes |
| API aislada | `/api/health` (revisión de la imagen), `/api/gmail/status`, `/api/gmail/queue` (pending, failed, dismissed), `/api/gmail/runs`, `/api/audit`: código 200, campos esperados y totales iguales a los de la base; la huella de la base no cambia; no se crea ninguna pasada de Gmail |
| ATS piloto | restauración en un volumen nuevo, integridad, conteos, huellas y adjuntos; el servicio arranca con esos datos |

**Expresiones reescritas por `pg_dump`:** al volcar, PostgreSQL vuelve a escribir algunas expresiones con otra forma equivalente; por ejemplo, `status = ANY ((ARRAY['ok', 'failed'])::text[])` pasa a `status = ANY (ARRAY[('ok')::text, ('failed')::text])`. En 0021 afecta a 11 restricciones CHECK de listas de valores (`ck_backup_run_kind`, `ck_backup_run_status`, `ck_email_integration_status`, `ck_email_message_state`, `ck_email_sync_item_state`, `ck_email_sync_run_status`, `ck_policy_decision_outcome`, `ck_evidence_status`, `ck_report_run_status`, `ck_submission_channel`, `ck_submission_state`) y al índice parcial `uq_submission_live_offer`. Son semánticamente iguales y no es una pérdida del respaldo: la misma diferencia aparece al pasar la referencia por el ciclo. Por eso la comparación exacta se hace contra la referencia con ciclo, y la prueba exige que las diferencias con la referencia directa sean exactamente esas.

**Limitación conocida:** los permisos a nivel de base de datos (`REVOKE ALL ON DATABASE … FROM PUBLIC`, `GRANT CONNECT`) no viajan en `pg_dump` sin `--create`; en una restauración real los vuelve a aplicar `migrate` (`app.db_roles`). La prueba lo informa sin darlo por fallo.

## ATS piloto (`pilot_data`)

| Aspecto | Detalle |
|---|---|
| Qué guarda | `pilot.db` (SQLite): tablas `applications` (recibo, clave de idempotencia, oferta, huella del contenido, fecha, recibo JSON) y `attempts` (intentos por clave, para la falla transitoria simulada); adjuntos en `files/<recibo>/` |
| Escrituras | el servidor (`app/pilot_ats/server.py`) escribe en autocommit, con modo WAL (`pilot.db-wal`, `pilot.db-shm`); guarda los adjuntos **antes** de insertar la fila |
| Apagado | con SIGTERM uvicorn termina limpio; en WAL, un corte brusco tampoco corrompe la base (SQLite recupera desde el WAL al abrir) |
| Por qué conservar el volumen no basta | recrear el contenedor conserva el volumen, pero eso no protege contra borrado, corrupción o pérdida del equipo |

**Respaldo** (incluido en `Backup-Local.ps1`; script `scripts/pilot_data.py`, en un contenedor auxiliar sin red, de solo lectura y sin capacidades):

1. abre `pilot.db` en modo solo lectura y usa la **API de copia en línea de SQLite** (`Connection.backup`): copia consistente aunque el servidor siga escribiendo, incluidas las páginas que estén en el WAL;
2. deja la copia autónoma (`journal_mode=DELETE`, sin `-wal` ni `-shm`) y ejecuta `PRAGMA integrity_check`;
3. después empaqueta los adjuntos: por el orden de escritura del servidor, toda postulación de la copia tiene sus archivos;
4. registra integridad, filas, huellas, número y tamaño de adjuntos y SHA-256 en el manifiesto.

El volumen se monta en lectura y escritura solo porque SQLite en WAL necesita el archivo `-shm` para leer; el script no escribe en él. Si el volumen no existe o la copia falla, el respaldo de la base sigue adelante y el manifiesto y `backup_runs` dicen «ATS piloto NO incluido» con el motivo.

**Restauración:**

- verificación: `Backup-Local.ps1 -Verify`, `Restore-Local.ps1 -VerifyOnly` y `Test-Restore.ps1` lo restauran en un volumen **temporal**;
- restauración real: `Restore-Local.ps1 -File …` vacía el volumen `pilot_data` (con el servicio detenido), restaura, deja los archivos del usuario del servicio y verifica integridad, conteos y huellas antes de seguir. **Esta ruta no se ha ejecutado sobre producción**; su lógica es la misma función que prueba `Test-Restore.ps1`.

`pilot_data.py restore` se niega a escribir en un destino que no esté vacío.

## Procedimientos

- **Verificar el último respaldo sin tocar los datos:** `./scripts/Restore-Local.ps1 -Latest -VerifyOnly`.
- **Prueba integral del mecanismo:** `./scripts/Test-Restore.ps1`.
- **Prueba integral de un respaldo real:** `./scripts/Test-Restore.ps1 -File backups\<archivo>.ajhbak` (con autorización).
- **Restaurar los datos en uso:** ver [recuperacion.md](recuperacion.md). Restaurar borra lo ocurrido después del respaldo.

## Carpetas temporales privadas (G-F.3)

La ACL de `%TEMP%` no garantiza que solo el usuario pueda leer lo que se escribe ahí: según el equipo, puede conceder permisos a otras cuentas o grupos locales (por ejemplo, los que crean herramientas de aislamiento o de desarrollo), y una carpeta creada con los valores por defecto los hereda. Por eso ninguna operación escribe datos sin cifrar en carpetas que hereden la ACL de `%TEMP%`. El mecanismo está en `scripts/PrivateTemp.ps1`:

- **Creación protegida desde el inicio:** `Directory.CreateDirectory(ruta, DirectorySecurity)` aplica el descriptor de seguridad en la misma llamada que crea la carpeta. No hay un intervalo con la ACL heredada de `%TEMP%`.
- **Descriptor:** propietario = usuario efectivo; DACL protegida (sin herencia) con Control total solo para ese usuario y SYSTEM, heredable a archivos y subcarpetas. No se concede a Administradores, Users, Authenticated Users, Everyone ni a ninguna otra cuenta o grupo local.
- **Validación antes de usarla:** ubicación (`%TEMP%`), nombre `ajh-<propósito>-<128 bits aleatorios>`, que no sea un reparse point, propietario, DACL exacta y que un archivo y una subcarpeta de prueba hereden exactamente lo mismo. Si algo falla, borra lo creado y **la operación se detiene antes de generar datos** (fail closed).
- **Limpieza:** en `finally`, sin seguir junctions ni enlaces y solo sobre carpetas propias. Si no puede borrar, advierte con la ruta, indica si puede contener datos sin cifrar y la operación termina con error.
- **Residuos de interrupciones** (proceso cerrado, apagado): cada carpeta lleva un marcador con el PID y el inicio del proceso. Antes de cada respaldo, restauración, prueba de restauración o despliegue se eliminan solo los residuos propios, verificados e inactivos. Las carpetas desconocidas, antiguas, alteradas o los enlaces se informan y no se tocan.
- **Extracción:** el tar descifrado solo se extrae si contiene exclusivamente los miembros esperados (`manifest.json`, `database.dump`, `app_data.tgz`, `pilot.db`, `pilot_files.tgz`), sin rutas, y se borra apenas se extraen las partes.
- **`DOCKER_CONFIG`:** la CLI de Docker carga plugins y configuración desde esa carpeta, así que también es privada y se crea por ejecución (antes era `%TEMP%\ai-job-hunter-docker-cli`).

| Operación | Carpeta | Contenido sin cifrar |
|---|---|---|
| `Backup-Local.ps1` | `ajh-backup-*` | volcado, archivos, ATS piloto, manifiesto y tar previo al cifrado |
| `Restore-Local.ps1` (verificación, simulacro y restauración) | `ajh-restore-*` | tar descifrado y sus partes |
| `Test-Restore.ps1` | `ajh-restoretest-*` | código, secretos de prueba, respaldo y partes descifradas (con `-File`, datos reales) |
| `Deploy-Local.ps1` | `ajh-deploy-*` | código fuente que se compila (protección de integridad) |
| `Test-Deploy.ps1` | `ajh-deploytest-*` | clon de prueba (se conserva al terminar) |

Pruebas: `./scripts/Test-PrivateTemp.ps1` (creación, fallo cerrado, limpieza, residuos y acceso efectivo con AuthZ para las identidades ajenas que detecta en el equipo: demás cuentas locales, SID con permisos en `%TEMP%` y SID genéricos; lo que no puede comprobar en un equipo queda como OMITIDA, nunca como OK) y `Test-Restore.ps1`, que vigila la ACL de las carpetas de trabajo del respaldo en el momento en que aparecen.

## Estado de validación (G-F.1)

- **Todavía no existe un respaldo real de producción en formato 2 y revisión 0021.** Los respaldos de producción existentes son de formato 1 y revisión 0018.
- **La restauración integral se probó solo con datos sintéticos**, en entornos aislados (`Test-Restore.ps1` en modo autoprueba), nunca con datos de producción.
- **La recuperación real de producción todavía no se ha validado.** Ni `Test-Restore.ps1 -File` con un respaldo real ni `Restore-Local.ps1 -File` se han ejecutado.
- **El primer respaldo real en formato 2 debe verificarse con `./scripts/Test-Restore.ps1 -File backups\<archivo>.ajhbak`**, en una operación aparte que requiere su propia autorización.

## Qué está probado y qué no

| Afirmación | Estado |
|---|---|
| Un respaldo de formato 2 de una base en 0021 se restaura con su revisión, estructura, datos, triggers y API intactos | probado con datos sintéticos (`Test-Restore.ps1`), incluidas escrituras concurrentes durante el respaldo |
| Lo mismo con el respaldo real de producción | **no probado todavía**: el primer respaldo de formato 2 en 0021 lo creará la próxima tarea diaria; después hay que ejecutar `Test-Restore.ps1 -File` con autorización |
| El ATS piloto se respalda y restaura de forma consistente | probado con datos sintéticos y escrituras concurrentes |
| La restauración real sobre producción (`Restore-Local.ps1 -File`) | no ejecutada (requiere autorización y borra lo posterior al respaldo) |
