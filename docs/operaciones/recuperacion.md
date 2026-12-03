# Operación, recuperación y respuesta a incidentes

Procedimientos de AI Job Hunter. Cada uno indica cuándo se comprobó por última vez. Todos los comandos se ejecutan en PowerShell desde la carpeta raíz del proyecto.

## Qué se necesita para recuperar todo

| Elemento | Dónde está | Sin él… |
|---|---|---|
| Respaldo cifrado `.ajhbak` (base, archivos y, desde G-F.1, el ATS piloto; formato en [respaldos.md](respaldos.md)) | `backups/`; con `BACKUP_COPY_TO` en `.env`, también una copia fuera del equipo | no hay datos que restaurar |
| Frase de paso de los respaldos | `secrets/backup_passphrase.txt` | **los respaldos no se pueden descifrar** |
| Cliente OAuth de Google | `secrets/gmail_client.json` (o se descarga de nuevo en Google Cloud) | Gmail no se puede volver a conectar |
| Código del proyecto | esta carpeta | se reinstala |

> Guarda una copia de `secrets/backup_passphrase.txt` en un gestor de contraseñas o en papel, **fuera de este equipo**. Es lo único que no se puede regenerar.

Los demás secretos (token del panel y contraseñas de la base) se regeneran con `Initialize-Local.ps1` o `Rotate-Secrets.ps1`.

## Operación diaria (automática)

| Tarea de Windows | Cuándo | Qué hace |
|---|---|---|
| `\AI Job Hunter\Respaldo diario` | 21:30 (o al encender si el equipo estaba apagado) | respaldo cifrado y restauración de prueba en un PostgreSQL temporal |
| `\AI Job Hunter\Simulacro semanal` | domingo 12:00 | recuperación completa del último respaldo en un entorno aislado |

- **Instalar o actualizar las tareas:** `./scripts/Register-Tasks.ps1`
- **Ver su estado:** `-Status`
- **Eliminarlas:** `-Remove`
- **Requisito:** Docker Desktop y el sistema deben estar abiertos y el equipo **despierto** a la hora de cada tarea. El inicio automático con Windows se descartó por alcance (fase 10.5): no hay tarea de inicio; el sistema se inicia a mano abriendo Docker Desktop y ejecutando `./scripts/Start-Local.ps1`. Si Docker Desktop no está abierto, el respaldo diario falla; si el equipo entra en espera, las tareas y las pasadas de Gmail de ese momento se pierden (ver [gmail.md](gmail.md)).
- **Registros:** `logs/`.
- **Resultados:** pestaña **Seguridad** del panel y sección *Estado del sistema* del reporte diario.
- **Apagado:** al apagar Windows, Docker Desktop detiene los contenedores con SIGTERM; la base tiene 60 s de gracia y la API 30 s. Después de un apagado, normal o brusco, los servicios no vuelven solos: al encender, abre Docker Desktop, revisa el estado y ejecuta `./scripts/Start-Local.ps1` (ver *Caída*).

## Procedimientos comprobados

### Verificar un respaldo sin tocar los datos
Comprobado el 2026-11-30.
```powershell
./scripts/Restore-Local.ps1 -Latest -VerifyOnly
```
Valida en orden:
1. el SHA-256 del archivo (`.sha256`), su autenticidad (HMAC) y el SHA-256 de cada parte;
2. la restauración de la base en un PostgreSQL temporal sin red, contando los registros;
3. con respaldos de formato 2 (G-F.1): que la revisión Alembic y **todos** los conteos del manifiesto coincidan, y que el ATS piloto se restaure íntegro en un volumen temporal;
4. la integridad de los archivos.

La restauración integral (estructura frente a las migraciones, triggers, compatibilidad y API aislada) es `./scripts/Test-Restore.ps1`: ver [respaldos.md](respaldos.md).

### Simulacro de recuperación completa
Comprobado el 2026-11-30.
```powershell
./scripts/Restore-Local.ps1 -Latest -Drill
```
Reproduce una reinstalación en un proyecto Docker aislado (`ajh-drill`, con volúmenes y redes propios):
1. base vacía;
2. restauración de la base y los archivos;
3. migraciones y rol de la API (servicio `migrate`);
4. API sin puertos publicados, sin tareas programadas y sin ATS piloto;
5. comprobaciones: salud de la API, conexión con el rol de privilegios mínimos, métricas y que todos los CV y paquetes referenciados existan.

Al terminar destruye el entorno. En el simulacro del 2026-11-30 los conteos restaurados coincidieron con los del respaldo, todos los documentos referenciados estaban presentes y el rol `jobhunter_app` funcionó.

### Restaurar los datos en uso
```powershell
./scripts/Restore-Local.ps1 -File backups\ai-job-hunter-AAAAMMDD-HHMMSS.ajhbak
```
1. Pide escribir `RESTAURAR`.
2. Detiene la API y el ATS piloto.
3. Reemplaza la base (en una sola transacción) y los archivos; con respaldos de formato 2, también el ATS piloto, verificando su integridad y conteos (esta ruta no se ha ejecutado sobre producción).
4. Levanta los servicios; `migrate` vuelve a aplicar las migraciones y los permisos.
5. Verifica la salud de la API y registra el resultado.

Antes de restaurar, haz un respaldo del estado actual (`./scripts/Backup-Local.ps1`) por si necesitas volver a él.

### Recuperar en otro equipo (pérdida total)
1. Instala Docker Desktop y copia la carpeta del proyecto (o clónala).
2. Copia `secrets/backup_passphrase.txt` y `secrets/gmail_client.json` desde tu copia externa.
3. Ejecuta `./scripts/Initialize-Local.ps1`: crea `.env` y los secretos que falten, y restringe los permisos.
4. Despliega la versión que usabas: `./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha>` (en un equipo nuevo crea la base desde cero). Para recuperar los datos, la imagen debe incluir la revisión Alembic del respaldo o una posterior.
5. Copia el respaldo a `backups/` y ejecuta `./scripts/Restore-Local.ps1 -Latest`.
6. Ejecuta `./scripts/Register-Tasks.ps1`.
7. Vuelve a conectar Gmail en el panel (**Correo** y **Resumen › Reporte diario**). Los tokens de Google no viajan en los respaldos por diseño: están cifrados con una clave que vive en `secrets/`.

Los pasos 4 a 6 son los mismos que ejecuta el simulacro.

### Actualizar (despliegue controlado)
Desde G-F las actualizaciones se hacen con `./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha>` (`Update-Local.ps1` con los mismos parámetros es equivalente). El procedimiento completo, la verificación de la versión desplegada y la **recuperación sin downgrade** están en [despliegue.md](despliegue.md).

Cambio respecto del procedimiento anterior: si un despliegue falla **ya no se restaura el respaldo automáticamente**, porque eso borraría todo lo ocurrido después de él. Si no se aplicó ninguna migración, el despliegue vuelve solo a las imágenes anteriores; si ya se aplicaron, se sigue la sección *Recuperación* de despliegue.md.

### Caída de la base o de la API
- **Política actual:** todos los servicios usan `restart: "no"` en Compose. Docker **no** reinicia un contenedor que termina inesperadamente, ni tras un apagado brusco o una detención manual (`docker stop` o `docker kill`). La base y la API no se recuperan solas.
- **Qué hacer:** abre Docker Desktop si está cerrado, revisa el estado (`docker ps -a`) y ejecuta `./scripts/Start-Local.ps1`. Al volver a iniciarse, PostgreSQL aplica su registro de transacciones para dejar la base consistente.
- **Envíos en curso:** un envío interrumpido queda «incierto» y se concilia consultando su estado antes de cualquier reintento (fase 6).
- **Prueba histórica (2026-11-30, con la política anterior `unless-stopped`, ya no vigente):** se simuló un apagado inmediato de PostgreSQL sin checkpoint (SIGQUIT) y la detención de la API; con aquella política Docker los reinició y quedaron sanos en unos 6 s, sin pérdida de datos. No describe el comportamiento actual, y con `restart: "no"` no se ha repetido.

## Rotación de secretos
Comprobado el 2026-11-30 (contraseña del rol de la API).

| Comando | Efecto |
|---|---|
| `./scripts/Rotate-Secrets.ps1 -AppDbPassword` | contraseña del rol de la API; `migrate` la aplica al reiniciar |
| `./scripts/Rotate-Secrets.ps1 -ApiToken` | token del panel; cierra todas las sesiones. El nuevo está en `secrets/api_token.txt` |
| `./scripts/Rotate-Secrets.ps1 -OwnerDbPassword` | contraseña del dueño de la base (solo la usa `migrate`) |
| Gmail | **Desconectar** en el panel (revoca en Google) o [myaccount.google.com/permissions](https://myaccount.google.com/permissions) |
| Cliente OAuth | genera un secreto nuevo en Google Cloud, actualiza `secrets/gmail_client.json` y elimina el anterior |

## Respuesta a incidentes

| Situación | Acción inmediata | Después |
|---|---|---|
| Algo se envía o se comporta de forma inesperada | **Autonomía › Detener todos los envíos**: bloquea envíos manuales, automáticos y reintentos | revisar **Autonomía › Decisiones** y **Envíos › Historial**; reanudar cuando esté claro |
| Sospecha de que alguien obtuvo el token del panel | `Rotate-Secrets.ps1 -ApiToken` | revisar `GET /api/audit` (acciones con actor y hora) |
| Sospecha sobre la cuenta de Google | **Desconectar** Gmail (lectura y envío) | cambiar la contraseña de Google y rotar el secreto OAuth |
| Equipo perdido o robado | revocar Gmail en Google, rotar el secreto OAuth | recuperar en otro equipo desde la copia externa; la frase de paso protege los respaldos |
| Faltan pasadas de Gmail en el historial o hay pasadas `interrupted` | nada inmediato: la siguiente pasada parte del checkpoint y no se pierden correos | diagnosticar con [gmail.md](gmail.md) (registro de la API y eventos de energía) |
| Respaldo o simulacro fallido | ver la pestaña **Seguridad** y `logs/respaldo-*.log` / `logs/simulacro-*.log` | ejecutar `Backup-Local.ps1 -Verify` a mano |
| Vulnerabilidad publicada | `./scripts/Audit-Dependencies.ps1` | actualizar la versión fijada en un commit y desplegarlo con `Deploy-Local.ps1` |

## Controles de seguridad vigentes (resumen)

- **Red:**
  - puertos solo en `127.0.0.1`;
  - base y ATS piloto en redes internas sin salida a internet;
  - contenedores de solo lectura, sin capacidades y con `no-new-privileges`.
- **Base de datos:**
  - la API usa `jobhunter_app`, sin privilegios de esquema y con límites de conexiones y de tiempo;
  - la clave del dueño solo la tiene `migrate`;
  - las tablas de historial y auditoría son de solo inserción, con triggers y permisos;
  - `backup_runs` es de solo lectura para la API.
- **Acceso:**
  - token canjeado por una sesión del lado del servidor (cookie HttpOnly, SameSite Strict) con límite de intentos;
  - verificación de origen y CSP;
  - auditoría de cada cambio.
- **Secretos:**
  - viven en `secrets/` con permisos solo para tu usuario y SYSTEM, montados como Docker secrets y nunca en `.env`;
  - el refresh token de Gmail está cifrado con AES-256-GCM.
- **Respaldos:** AES-256-CBC + HMAC-SHA256, PBKDF2 con 600.000 iteraciones, manifiesto SHA-256, retención de 14, verificación diaria y simulacro semanal.
- **Privacidad:**
  - retención automática;
  - de los correos ajenos solo se guarda el identificador;
  - exportación completa en **Seguridad › Exportar mis datos**.
- **Dependencias:** auditoría de Python, npm e imágenes (`Audit-Dependencies.ps1`); el 2026-11-30 no había vulnerabilidades con arreglo disponible tras aplicar los parches del sistema base.
