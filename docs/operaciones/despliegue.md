# Despliegue controlado (G-F)

Desde G-F, una versión de AI Job Hunter siempre sale de **un commit explícito**: nunca del árbol de trabajo ni de la rama que esté abierta en ese momento. Todos los comandos se ejecutan en PowerShell, desde la carpeta del proyecto.

| Quiero… | Comando | ¿Construye? | ¿Migra? |
|---|---|---|---|
| Encender el sistema (después de reiniciar el equipo o Docker) | `./scripts/Start-Local.ps1` | no | no |
| Desplegar una versión nueva | `./scripts/Deploy-Local.ps1 -Ref <rama\|tag> -Commit <sha>` | sí, desde el commit | sí, si hay migraciones pendientes |
| Verificar un despliegue sin hacerlo (solo lectura) | `./scripts/Deploy-Local.ps1 -Ref <rama\|tag> -Commit <sha> -PlanOnly` | no | no |
| Volver a una versión ya construida | `./scripts/Start-Local.ps1 -Revision <sha12>` | no | no (si faltaran migraciones, se niega) |
| Probar el mecanismo de despliegue | `./scripts/Test-Deploy.ps1` | en un entorno desechable | en una base desechable |

`Update-Local.ps1 -Ref … -Commit …` sigue existiendo, pero solo llama a `Deploy-Local.ps1`.

## 1. Elegir el commit

1. Decide qué se despliega: una rama estable o, mejor, un **tag aprobado** (por ejemplo `v1.1.0`). `main` no se considera desplegable por defecto.
2. Obtén el SHA exacto: `git rev-parse <rama|tag>`.
3. Usa los dos datos en el comando. El despliegue se detiene si la referencia no apunta a ese SHA, así que un cambio inesperado en la rama no se cuela.

El árbol de trabajo debe estar **limpio**: sin cambios preparados, sin cambios sin preparar y sin archivos sin seguimiento (los ignorados por `.gitignore`, como `.env`, `secrets/`, `logs/` o `backups/`, no cuentan). Aunque se construye desde el commit y no desde la carpeta, esta regla evita desplegar mientras hay trabajo a medias.

## 2. Qué hace `Deploy-Local.ps1`

| Paso | Qué comprueba o hace | Si falla |
|---|---|---|
| 1. Git | árbol limpio; `-Ref` es una rama o un tag y apunta exactamente a `-Commit`; el commit trae migraciones | se detiene sin tocar nada |
| 2. Configuración | `.env` y todos los secretos existen; los obligatorios no están vacíos (nunca se muestran) | se detiene |
| 3. Base | el contenedor de la base **existe** (el despliegue no la crea ni la recrea) y no está «unhealthy»; `compose up -d --no-recreate db` (si estaba detenida, arranca el mismo contenedor); queda sana en 180 s y conserva su identidad; su revisión Alembic **existe en las migraciones del commit** | se detiene: base ausente o no sana, la base va por delante o el commit es de otra rama |
| 4. Respaldo | `Backup-Local.ps1 -Verify` crea un respaldo cifrado y lo restaura de prueba; después se verifica (ver abajo) | se detiene antes de construir |
| 5. Construcción | backend (api, migrate, pilot-ats) y web desde `git archive <commit>`, etiquetados `ai-job-hunter-backend:<sha12>` y `ai-job-hunter-web:<sha12>` | se detiene |
| 6. Verificación | las etiquetas OCI de las imágenes declaran el commit; las migraciones de la imagen son compatibles con la base y llegan a la misma cabeza que el commit | se detiene |
| 7. Migraciones | las imágenes en uso se marcan como `:previous` (recién aquí, G-F.1); contenedor efímero `migrate` con la imagen nueva: `app.db_compat` + `alembic upgrade head` + rol de la API | se detiene; los servicios en marcha **no se tocaron**; la migración fallida se revierte (PostgreSQL ejecuta las migraciones en una transacción) |
| 8. Arranque | api y pilot-ats; cuando la API está sana, web | ver Recuperación |
| 9. Verificación funcional | `/api/health` y `/version.json` informan el commit; los contenedores usan la imagen construida; hay **un solo** contenedor de API; la política de autonomía, su parada y el checkpoint de Gmail no cambiaron; la configuración de la sincronización programada es la misma | ver Recuperación |
| 10. Registro | `logs/despliegues.jsonl` (cada intento, también los fallidos), `.deploy/current.json` (la versión vigente) y los punteros `:local`/`:latest` | — |

Las imágenes anteriores **nunca se borran**: quedan con su etiqueta de commit y, la última en uso, también como `:previous` (desde G-F.1 la etiqueta `:previous` solo se mueve en un despliegue real, justo antes de migrar; nunca en un plan ni en un despliegue que se detiene antes).

El paso 4 crea un respaldo de formato 2 y lo verifica con `Restore-Local.ps1 -VerifyOnly`: revisión Alembic y todos los conteos del manifiesto, más el ATS piloto en un volumen temporal (ver [respaldos.md](respaldos.md)). No es una restauración integral: esa prueba es `Test-Restore.ps1`.

### La base no se recrea y el respaldo se verifica antes de construir (OPS.10-K)

- **Paso 3, `--no-recreate`:** el despliegue no recrea PostgreSQL aunque la configuración del contenedor difiera de la de Compose (por ejemplo, el cambio de `restart` de OPS.7). La base debe existir y estar sana; si el contenedor no existe, el despliegue se detiene (instalación nueva: créala antes con `Compose-Local.ps1 up -d db`). `--no-recreate` **no** es un mecanismo de recuperación: no repara una base ausente, defectuosa o con un volumen incorrecto.
- **Recreación pendiente:** la diferencia de configuración se aplica en el **siguiente arranque en frío**: `Compose-Local.ps1 stop` y después `Start-Local.ps1`, que recrea la base detenida conservando su volumen, con los servicios parados y con el respaldo del despliegue ya hecho.
- **Respaldo primero:** con la base sin recrear, el respaldo verificado del paso 4 es la primera operación antes de cualquier cambio de servicios.
- **Verificación del paso 4**, antes de crear la carpeta de construcción, construir, mover `:previous`, migrar o arrancar servicios. Se toma una fotografía de solo lectura antes del respaldo y se compara después:
  1. `Backup-Local.ps1 -Verify` devolvió 0;
  2. hay **exactamente un** `.ajhbak` nuevo (no existía antes y es posterior al inicio), no vacío, cuyo SHA-256 coincide con su `.sha256`;
  3. en `backup_runs` (filas posteriores a la fotografía, por `id`) están `backup ok` y `verify ok` de ese mismo `file_name`, y ninguna fila nueva es de otro archivo ni tiene otro estado;
  4. no quedan carpetas `ajh-backup-*` ni `ajh-restore-*` nuevas en la carpeta temporal, ni contenedores `ajh-restore-probe-*` ni volúmenes `ajh-verify-pilot-*` nuevos (necesario porque `Restore-Local.ps1 -VerifyOnly` puede no reflejar en su código de salida un fallo de limpieza).
  Lo que ya existía antes del respaldo se informa como aviso, no se borra ni se atribuye al despliegue. Si algo no se puede consultar (Docker o PostgreSQL) o no se puede atribuir con certeza, el despliegue se detiene.
- **Evidencia:** `Test-Deploy.ps1` comprueba en su entorno desechable la base ausente, la base no sana, la identidad del contenedor y del volumen con una configuración desfasada (con una simulación `--dry-run` que muestra que sin `--no-recreate` se recrearía) y, con datos sintéticos, cada condición de la verificación del paso 4. La verificación del paso 4 no se ejecuta de punta a punta en ese entorno, porque el respaldo automático solo existe para producción.
- **En producción (OPS.10-M3-D, ver [registro-despliegues.md](registro-despliegues.md)):** un despliegue real terminó bien, sin migraciones y sin rollback. Se comprobó que `--no-recreate` conservó el contenedor de PostgreSQL (mismo contenedor y volumen) y que la verificación del paso 4 se completó (SHA-256 del respaldo, filas `backup ok` y `verify ok` en `backup_runs`, sin residuos temporales nuevos). Eso cubre el camino sin fallos. **No se ha probado en producción** la vuelta automática a `:previous` (rollback) ni ningún camino de fallo de los pasos 3 y 4 (base ausente o no sana, respaldo que no verifica, residuos); esos casos solo los cubre `Test-Deploy.ps1` en su entorno desechable.

### Qué garantiza `-PlanOnly` (G-F.1)

`-PlanOnly` es **estrictamente de solo lectura**: sirve para comprobar que una versión es desplegable antes de pedir la autorización, sin cambiar nada del entorno.

| Comprueba | Cómo |
|---|---|
| Árbol de trabajo limpio, `-Ref` es rama o tag y apunta exactamente a `-Commit` | Git (lectura) |
| `.env` y secretos presentes y no vacíos (sin mostrarlos) | `docker compose config` (lectura) |
| Configuración Compose con los servicios `db`, `migrate`, `api`, `pilot-ats` y `web` | `docker compose config` |
| Revisión de la base y compatibilidad con las migraciones **del commit**; migraciones pendientes | `psql` de solo lectura sobre una base **que ya esté en marcha** |
| Los Dockerfile del commit declaran la etiqueta OCI de revisión; hay contexto de construcción para backend y frontend | Git (lectura) |
| Si las imágenes `:<sha12>` ya existen, que su etiqueta OCI declare el commit | `docker image inspect` |

| No hace (nunca) | Consecuencia |
|---|---|
| Construir, etiquetar ni borrar imágenes (tampoco `:previous`, `:local` ni `:latest`) | no comprueba que la construcción termine: eso lo hace el despliegue en el paso 5 |
| Crear, iniciar, detener ni recrear contenedores; `docker compose up` (ni siquiera de la base) | si la base no está en marcha, el plan **se niega** («-PlanOnly no la inicia») |
| Leer las migraciones desde dentro de una imagen (requeriría un contenedor) | compara con las migraciones del commit; el despliegue repite la comprobación con la imagen en el paso 6 |
| Migrar, respaldar o escribir en la base | — |
| Escribir archivos del proyecto: `logs/despliegues.jsonl`, `.deploy/`, transcripción (`-Log` se ignora con aviso) | el resultado del plan solo aparece en pantalla |

`Test-Deploy.ps1` lo comprueba comparando el estado completo antes y después de cada plan (etiquetas e identificadores de todas las imágenes, contenedores del proyecto, volúmenes, redes, archivos de `.deploy/`, `logs/` y `backups/`, Git y el contenido de cada tabla de la base) y revisando los eventos de Docker de ese intervalo: con imágenes existentes, con un commit sin imágenes, con la base detenida y con una migración pendiente.

## 3. Comprobar qué versión está desplegada

```powershell
Get-Content .deploy\current.json                       # lo que registró el último despliegue
docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' ai-job-hunter-api-1   # imagen de la API
docker inspect -f '{{.Config.Image}}' ai-job-hunter-api-1 ai-job-hunter-web-1
Invoke-RestMethod http://127.0.0.1:3000/version.json   # commit del panel
$token = (Get-Content -Raw .\secrets\api_token.txt).Trim()
(Invoke-RestMethod http://127.0.0.1:8000/api/health -Headers @{ Authorization = "Bearer $token" }).revision
Get-Content logs\despliegues.jsonl -Tail 5             # historial
```

## 4. Compatibilidad de migraciones

La regla es la misma en `Deploy-Local.ps1`, `Start-Local.ps1` y dentro de la imagen (`python -m app.db_compat`):

- la revisión de la base debe **existir** en las migraciones de la imagen y ser antecesora de su única cabeza;
- si la base está en una revisión que la imagen no conoce (por ejemplo, base en `0021` e imagen sin `0019`–`0021`), **no se continúa**;
- **nunca** se hace downgrade automático, ni se borran o recrean tablas para "arreglar" una diferencia;
- los errores de Alembic se muestran tal cual.

`Start-Local.ps1` además se niega a arrancar una imagen que tenga migraciones pendientes: aplicar migraciones es un despliegue.

## 5. Recuperación ante un despliegue fallido

Primero mira en qué paso falló (`logs/despliegues.jsonl`, campo `step`, y el mensaje en pantalla).

| Situación | Qué hacer |
|---|---|
| Falló en los pasos 1 a 6 | Nada cambió: corrige la causa (árbol sucio, commit equivocado, secreto faltante, base por delante…) y vuelve a ejecutar. |
| Falló la migración (paso 7) | La base queda en la revisión anterior y los servicios siguen con la versión anterior. Corrige la migración en un commit nuevo y vuelve a desplegar. |
| Falló el arranque o la verificación (pasos 8–9) **sin migraciones aplicadas** en ese despliegue | El script vuelve solo a las imágenes anteriores (`:previous`) y comprueba la salud (`rollback: previous_images` en el registro). |
| Falló el arranque o la verificación **con migraciones ya aplicadas** | **No hay vuelta automática.** Ver abajo. |

### Con migraciones ya aplicadas

Las migraciones de este proyecto son aditivas (agregan tablas o columnas), pero algunas guardan datos que el downgrade perdería, y por eso su `downgrade` se niega (por ejemplo, `0021` con eventos de auditoría). Por lo tanto:

1. **No ejecutes `alembic downgrade`** ni restaures un respaldo sin decidirlo: restaurar borra todo lo ocurrido después del respaldo (correos procesados, cambios de estado, decisiones).
2. Busca una imagen **compatible con la revisión actual de la base**: debe contener esa revisión entre sus migraciones. Las imágenes anteriores a la migración no lo son.
   ```powershell
   docker run --rm --network none --entrypoint sh ai-job-hunter-backend:<sha12> -c "grep -h '^revision' migrations/versions/*.py"
   ```
3. Si la causa está en el código nuevo, corrígela en un commit nuevo y despliégalo (es la vía normal: el mismo commit con migraciones ya aplicadas se puede volver a desplegar; `Deploy-Local` es idempotente).
4. Si necesitas volver a una versión anterior ya construida y **compatible**, usa `./scripts/Start-Local.ps1 -Revision <sha12>`: comprueba la compatibilidad, no migra y deja registrado el cambio.
5. Solo como último recurso, y con autorización explícita, restaura el respaldo previo al despliegue (`./scripts/Restore-Local.ps1 -File backups\<archivo>.ajhbak`), sabiendo que se pierde lo ocurrido después.

### Verificaciones obligatorias antes de volver a habilitar el servicio

- `./scripts/Compose-Local.ps1 ps`: api y db `healthy`, web arriba.
- Revisión de la API, del panel y de la base (sección 3) coherentes entre sí.
- **Perfil › Autonomía**: modo y parada como estaban.
- **Perfil › Correo › Historial**: la siguiente pasada termina `ok` o `partial` y la cola no crece de golpe (no se activó una recuperación histórica).

## 6. La recuperación histórica de Gmail es una operación aparte

Desplegar **no** amplía la ventana de Gmail: la sincronización cada 5 minutos parte del checkpoint guardado (menos un día). Recrear la API puede cortar una pasada en curso: queda «running», la siguiente la marca «interrupted», lo no procesado sigue en la cola y el checkpoint no avanza (detalle en [gmail.md](gmail.md)). El despliegue comprueba que el checkpoint no retroceda y que la configuración de la sincronización no cambie. Recuperar correos antiguos requerirá una operación explícita, auditable y con límites, que todavía no existe.

## 7. Qué requiere autorización explícita

- Desplegar en producción (`Deploy-Local.ps1` sin `-PlanOnly` sobre el proyecto `ai-job-hunter`).
- Cambiar de versión con `Start-Local.ps1 -Revision`.
- Restaurar un respaldo sobre la base en uso (incluye el volumen del ATS piloto).
- Crear un respaldo manual de producción fuera de la tarea programada.
- Ejecutar `Test-Restore.ps1 -File` con un respaldo real: es aislado, pero descifra datos reales en una carpeta temporal.
- Borrar imágenes, volúmenes o respaldos.
- Activar cualquier recuperación histórica de Gmail o cambiar su ventana, lotes o periodicidad.

## 8. Probar el mecanismo

```powershell
./scripts/Test-Deploy.ps1
```

Clona el repositorio en una carpeta temporal (los commits de prueba solo existen en ese clon) y usa un proyecto Compose propio (`ajh-deploytest`) con base, volúmenes, imágenes y secretos aleatorios propios, sin puertos, sin tareas programadas y sin Gmail. Cubre árbol sucio, referencias y commits equivocados, `-PlanOnly` sin efectos (cuatro escenarios), base en 0019/0020/0021, base por delante, imagen sin migraciones, migración fallida, reintento, API que no arranca (con vuelta a las imágenes anteriores), conservación de imágenes, política y checkpoint intactos y un solo contenedor de API. Al terminar elimina los contenedores, redes y volúmenes de ese proyecto.
