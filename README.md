# AI Job Hunter

Asistente local de búsqueda laboral definido en [AI-JOB-HUNTER.md](AI-JOB-HUNTER.md). Lee tus CV, construye un perfil verificado, descubre ofertas en fuentes autorizadas y evalúa la compatibilidad de cada una. También prepara postulaciones para tu aprobación, registra cada envío con un comprobante, sigue las respuestas en Gmail y te envía un reporte diario.

La búsqueda se organiza en tres **áreas**:
- **Desarrollo de Software** (frontend y backend);
- **Data Analyst** (análisis, KPIs, BI);
- **IA** (machine learning, LLM, IA generativa).

Todo corre en tu equipo. Los CV y el perfil no se envían a servicios externos.

## Estado

| Fase | Estado |
|---|---|
| 1. Fundamentos y ejecución local | ✅ Lista |
| 2. Perfil profesional y CV | ✅ Lista (español; inglés pendiente) |
| 3. Descubrimiento de ofertas | ✅ Lista (Get on Board, tableros ATS de empresas seguidas, ofertas manuales) |
| 4. Evaluación de compatibilidad | ✅ Lista (reglas locales) |
| 5. Preparación de postulaciones | ✅ Lista |
| 6. Integraciones y envío asistido | ✅ Lista (ATS piloto + envío asistido) |
| 7. Políticas y autonomía controlada | ✅ Lista |
| 8. Dashboard, seguimiento y reportes | ✅ Lista (incluye indicadores por área) |
| 9. Seguridad, privacidad y recuperación | ✅ Lista |
| 10. Validación y puesta en servicio | ✅ Lista (10.5, inicio automático con Windows, descartada por alcance) |
| Panel: diseño, tema claro/oscuro e idioma ES/EN | ✅ Lista |
| IA generativa con Claude (API de Anthropic) | ⏸️ Pospuesta (ver [Próximos pasos](#próximos-pasos)) |

El producto se considera completo cuando el flujo de búsqueda, evaluación, preparación, postulación autorizada, seguimiento, reporte, respaldo y recuperación esté implementado y verificado (detalle en el roadmap de [AI-JOB-HUNTER.md](AI-JOB-HUNTER.md)).

## Arquitectura

| Servicio | Tecnología | Dirección | Notas |
|---|---|---|---|
| `db` | PostgreSQL 17 + pgvector | sin puerto al host | volumen `postgres_data` |
| `migrate` | misma imagen que la API | sin puertos; termina al acabar | único servicio con la clave del dueño de la base: migraciones + rol `jobhunter_app` de privilegios mínimos |
| `api` | Python 3.12, FastAPI, SQLAlchemy, Alembic, APScheduler | `http://127.0.0.1:8000` | se conecta como `jobhunter_app`; OCR con Tesseract; tareas programadas |
| `web` | React 19 + TypeScript (Vite), servido por nginx | `http://127.0.0.1:3000` | nginx reenvía `/api` al servicio `api` |
| `pilot-ats` | FastAPI + SQLite (misma imagen) | solo red interna | ATS sandbox para probar el envío automático; volumen `pilot_data`; sin internet ni puerto al host |

Código:
- [backend/app/](backend/app/): API, modelos y servicios (CV, descubrimiento, evaluación, paquetes, envíos, correo, autonomía, métricas, privacidad).
- [frontend/src/](frontend/src/): el panel.
- Migraciones: [backend/migrations/versions/](backend/migrations/versions/) (0001–0018).
- Scripts de operación: [scripts/](scripts/).

### Tareas programadas (API)

| Tarea | Frecuencia |
|---|---|
| Búsqueda de ofertas y reevaluación | cada `DISCOVERY_INTERVAL_HOURS` (12 h); la primera, 1 minuto después de iniciar |
| Envíos: recuperar, conciliar y reintentar | cada minuto |
| Lectura de Gmail | cada 5 minutos (sin efecto si no está conectado) |
| Pasada de la política de autonomía | cada 10 minutos (sin efecto en modo manual o con la parada activa) |
| Reporte diario | a la hora de `REPORT_TIME` (20:00) |
| Retención de datos | 03:30 (si el equipo estaba apagado, al iniciar) |

`SCHEDULER_ENABLED=false` desactiva todas las tareas.

## Requisitos

- Windows con **Docker Desktop** actualizado (motor Linux).
- **PowerShell** (los scripts están en [scripts/](scripts/)).
- **Node.js 22** y npm, solo para el modo de desarrollo del frontend.
- Recomendado: BitLocker activo en el disco del proyecto.

## Primera instalación (una sola vez)

Desde la carpeta raíz del proyecto, en PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
./scripts/Initialize-Local.ps1
```

El script:
- crea `.env` a partir de [.env.example](.env.example);
- genera en `secrets/` las contraseñas de PostgreSQL (dueño y rol de la API), el token del panel y la clave de cifrado de Gmail;
- no muestra los valores y restringe los permisos de la carpeta a tu usuario y a SYSTEM.

Después:

1. Despliega la versión elegida: `./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha>` (en una instalación nueva crea la base y aplica todas las migraciones; ver [despliegue.md](docs/operaciones/despliegue.md)). Abre `http://localhost:3000` e inicia sesión con el contenido de `secrets/api_token.txt`.
2. En **Perfil › Perfil y CV**, sube tus CV (PDF o DOCX, uno por área). El primero crea el perfil y la extracción completa los datos.
3. Opcional:
   - conectar Gmail (**Perfil › Correo**) y autorizar el envío del reporte (**Resumen › Reporte diario**);
   - `./scripts/Register-Tasks.ps1` (respaldo diario y simulacro semanal; requieren que Docker Desktop y el sistema estén abiertos a esa hora).
4. **Guarda una copia de `secrets/backup_passphrase.txt` fuera del equipo** (se crea con el primer respaldo). Sin ella los respaldos no se pueden descifrar.
5. Comprueba la instalación con `./scripts/Test-Local.ps1` (tests) y `./scripts/Test-Acceptance.ps1` (flujo completo en un entorno aislado).

## Inicializar el backend

El backend (base de datos y API) corre en Docker. Desde G-F hay dos operaciones distintas (detalle en [despliegue.md](docs/operaciones/despliegue.md)):

```powershell
./scripts/Start-Local.ps1                                    # encender la versión ya desplegada (no construye ni migra)
./scripts/Deploy-Local.ps1 -Ref <rama|tag> -Commit <sha>     # desplegar una versión nueva desde un commit explícito
```

`Start-Local.ps1` inicia `db`, `api`, `pilot-ats` y `web` con las imágenes registradas en `.deploy/current.json`, después de comprobar que son compatibles con la revisión de la base y que no hay migraciones pendientes. `Deploy-Local.ps1` exige el árbol de Git limpio, construye desde `git archive` del commit, hace un respaldo verificado, migra, arranca y comprueba que la API (`/api/health`) y el panel (`/version.json`) informan ese commit.

Comprobar que está sana:

```powershell
./scripts/Compose-Local.ps1 ps
$apiToken = (Get-Content -Raw .\secrets\api_token.txt).Trim()
Invoke-RestMethod http://127.0.0.1:8000/api/health -Headers @{ Authorization = "Bearer $apiToken" }
```

La documentación interactiva está en `http://127.0.0.1:8000/docs`: pulsa **Authorize** e ingresa el token de `secrets/api_token.txt`.

Después de cambiar código del backend: confírmalo en un commit y despliégalo con `Deploy-Local.ps1` (primero puedes comprobarlo con `-PlanOnly`). Para iterar sin desplegar, usa el modo desarrollo del frontend y los tests (`Test-Local.ps1`, `Test-Deploy.ps1`).

Ejecutar tareas a mano dentro del contenedor:

```powershell
"from app.services.discovery import run_getonbrd`nprint(run_getonbrd())" | docker exec -i ai-job-hunter-api-1 python -
"from app.services.evaluation_runner import run_evaluations`nprint(run_evaluations())" | docker exec -i ai-job-hunter-api-1 python -
```

Ver registros: `./scripts/Compose-Local.ps1 logs api`.

## Inicializar el frontend

### Modo normal (Docker)

El panel se sirve en **`http://localhost:3000`** con la imagen del último despliegue (`/version.json` muestra su commit). Los cambios del frontend llegan ahí desplegando un commit con `Deploy-Local.ps1`; mientras los desarrollas, usa el modo de recarga en caliente.

### Modo desarrollo (recarga en caliente)

Requiere que el backend esté corriendo (paso anterior).

```powershell
cd frontend
npm ci          # primera vez o cuando cambie package-lock.json
npm run dev     # http://127.0.0.1:5173
```

Vite reenvía `/api` a `http://127.0.0.1:8000` ([frontend/vite.config.ts](frontend/vite.config.ts)), así que el inicio de sesión y las cookies funcionan igual que en Docker.

Comprobaciones: `npm run typecheck` (TypeScript estricto) y `npm run build`.

### Estructura del panel

| Archivo | Contenido |
|---|---|
| [main.tsx](frontend/src/main.tsx) | punto de entrada: aplica el tema y monta la aplicación |
| [App.tsx](frontend/src/App.tsx) | inicio de sesión, menú lateral, pestañas de Perfil y barra superior (tema e idioma) |
| [panels/](frontend/src/panels/) | una sección por archivo: `dashboard`, `offers`, `packages`, `submissions`, `applications`, `profile`, `mail`, `autonomy`, `security` |
| [ui.tsx](frontend/src/ui.tsx) | íconos, avisos (`Alert`), estados vacíos, encabezados y selectores |
| [shared.tsx](frontend/src/shared.tsx) | tipos, etiquetas (áreas, estados, decisiones) y utilidades |
| [theme.ts](frontend/src/theme.ts) | tema claro u oscuro |
| [i18n.tsx](frontend/src/i18n.tsx) + [locales/en.ts](frontend/src/locales/en.ts) | idioma |
| [style.css](frontend/src/style.css) | sistema de diseño (variables para modo claro y oscuro) |

**Tema:** al entrar se usa el modo del sistema operativo (☀️ claro o 🌙 oscuro), que aparece marcado en la barra superior. Si eliges el otro modo, se recuerda. Si vuelves a elegir el del sistema, el panel lo sigue de nuevo, incluso si el sistema cambia con el panel abierto.

**Idioma:** al entrar se usa el idioma del navegador (ES si es cualquier variante de español; si no, EN). Funciona igual que el tema: lo elegido se recuerda y elegir el idioma del navegador vuelve a seguirlo. Fechas y números siguen el idioma.

**Cómo traducir:**
- Los textos se escriben en español con `t('…')` o, si llevan valores, con `tf('… {0} …', valor)`.
- La traducción va en `locales/en.ts`. Si falta una clave, se muestra el texto en español.
- Los mensajes generados por el servidor (detalles de reglas, validaciones, respaldos) llegan en español. Se traducen solo los que están en el diccionario, como los nombres de reglas y los errores frecuentes.

### Iniciar sesión

Ingresa el contenido de `secrets/api_token.txt`. El backend lo cambia por una cookie HttpOnly de ocho horas; el navegador no guarda el token.

## Uso del panel

El menú lateral tiene seis secciones. Cada una muestra con un número lo que espera tu acción.

### 1. Resumen (pantalla inicial)

- **Indicadores:**
  - enviadas en 7 días;
  - tasa de respuesta;
  - entrevista o prueba;
  - mediana de días hasta la respuesta;
  - aptas vigentes.
- **Áreas de búsqueda:** una tarjeta por área (Desarrollo de Software, Data Analyst, IA) con:
  - las ofertas vigentes del área;
  - las etapas aptas, preparadas, enviadas y respuestas;
  - el puntaje medio y la tasa de respuesta;
  - las tecnologías más pedidas, con el número de ofertas que las piden;
  - las **brechas**: tecnologías que te piden en ofertas a tu alcance y que no acreditas en tu perfil.

  Una oferta vigente cuenta en cada área que le corresponde. Las evaluadas, preparadas y enviadas cuentan solo en el área con la que se evaluaron o prepararon.
- **Espera tu acción:** acceso directo a cada pendiente.
- **Estado del sistema:** búsqueda, Gmail, autonomía, respaldos y reporte diario.
- **Embudo de postulación** y actividad semanal (enviadas y respuestas), también en tabla.
- **Desglose por fuente.**
- **Reporte diario:** vista previa, descarga `.eml`, envío manual, verificación de recepción e historial.

Las postulaciones del ATS piloto se excluyen de las métricas salvo que marques «Incluir el ATS piloto».

### 2. Ofertas

Muestra las ofertas vigentes, de Trainee a Senior. De cada una se ve:
- modalidad real, tecnologías, salario, vencimiento y enlace;
- áreas de la oferta;
- puntaje en 6 dimensiones (RF-004);
- decisión: **Apta** (≥ 85 y sin bloqueos), **Revisar** o **No cumple**;
- requisitos excluyentes, con la cita del aviso;
- área sugerida.

Puedes filtrar por área y decisión, y marcar cada oferta como **Relevante** o **Falso positivo** para revisar el criterio. **Buscar ahora** y **Reevaluar** las ejecutan a pedido. En **Fuentes y oferta manual** gestionas las empresas seguidas y registras ofertas de otros portales.

### 3. Bandeja

Al pulsar **Preparar postulación** en una oferta se crea un paquete con:
- el CV adaptado: solo hechos verificados, con primero lo que la oferta pide;
- una carta de presentación;
- las respuestas a preguntas típicas; las que tu perfil no respalda quedan marcadas como **pendientes**;
- la validación factual, que avisa si la carta menciona tecnologías, años, certificaciones u organizaciones fuera de tu perfil.

Puedes editar, descargar el CV y la carta en DOCX, regenerar, **Aprobar** o **Descartar**. Un paquete con errores o pendientes no se puede aprobar, y aprobar **no envía nada**.

**Enviar…** (en un paquete aprobado) muestra:
- cada campo del formulario, con su valor y origen;
- lo que bloquea el envío;
- los consentimientos que pide la plataforma (nunca se marcan solos).

Para enviar hay que marcar «Revisé cada dato y autorizo este envío». Si el formulario trae preguntas que el paquete no respondía, se agregan como pendientes y hay que volver a aprobar.

### 4. Envíos

Estado, intentos, historial y comprobante de cada envío. Dos canales:
- **ATS piloto** (ofertas «(piloto)», sandbox):
  - envío automático con clave de idempotencia y reintentos controlados;
  - comprobante verificado contra la plataforma: clave y huellas SHA-256 de los adjuntos.
- **Envío asistido** (todas las ofertas reales):
  - se congelan el CV y la carta;
  - copias los datos en el formulario del empleador y registras el comprobante (texto del correo, captura o PDF);
  - sin comprobante no cuenta como enviada.

### 5. Postulaciones

Registro y estado de cada postulación. El estado es editable y cada cambio queda en el **Historial**. Los envíos confirmados se agregan solos. Las postulaciones sin respuesta tras `FOLLOWUP_DAYS` (10) días aparecen como seguimiento pendiente.

### 6. Perfil

Agrupa la configuración personal en cuatro pestañas.

**Perfil y CV**

Sube un CV PDF o DOCX por área. Se extraen y guardan solos:
- título y contacto;
- experiencias (empresa, cargo, fechas y logros);
- competencias por categoría;
- proyectos, educación, certificaciones e idiomas.

Si un dato aparece en varios CV se guarda una sola vez y se asocia a cada área donde aparece. Las evidencias quedan verificadas desde el CV (`cv_auto`) y puedes rechazar cualquiera. Desde aquí se genera el CV DOCX de cada área.

**Correo**

Conexión con Gmail (solo lectura). Cada 5 minutos se leen los correos nuevos y se clasifican: postulación recibida, entrevista, prueba técnica, solicitud de información, rechazo, oferta o seguimiento.
- Un correo cambia el estado de una postulación solo si identifica con certeza la empresa y el cargo (o el código de comprobante).
- El estado nunca retrocede, y los estados finales (rechazada, oferta) no se cambian solos.
- Lo dudoso queda en **Por revisar** para vincularlo o descartarlo.
- Las solicitudes de información y entrevistas aparecen en **Alertas**.
- Un envío asistido pendiente se confirma solo cuando llega el correo de la empresa.

**Autonomía**

Política versionada que decide qué hace el sistema sin ti.
- **Modos:**
  - *Manual*: no actúa solo.
  - *Supervisado*: prepara y valida lo que cumple la política y lo deja en tu cola.
  - *Autónomo*: además aprueba y envía, solo por canales que lo permiten (hoy, el ATS piloto). Activarlo pide confirmación.
- **Reglas:**
  - puntaje y decisión mínimos;
  - áreas, seniority, modalidades, países y ciudades;
  - renta mínima, y qué hacer si la oferta no la informa;
  - empresas y palabras excluidas.
- **Decisión humana obligatoria** cuando:
  - falta evidencia;
  - hay preguntas sin respuesta aprobada;
  - el formulario pide un consentimiento que no autorizaste de antemano. Los autorizados de antemano son los *consentimientos permanentes* y las *respuestas estándar*, por coincidencia exacta del texto.
- **Límites:** máximo diario (bajo el tope global de 10), por hora, minutos entre envíos, días y horario.
- **Parada:** **Detener todos los envíos** bloquea los envíos manuales, automáticos y reintentos hasta que pulses **Reanudar**. Se activa sola tras varios fallos seguidos o ante un error inesperado.
- **Trazabilidad:** cada evaluación queda registrada con todas sus reglas y la versión de la política, y no se puede modificar ni borrar.

**Seguridad**

- Estado de los respaldos (último respaldo, verificación y simulacro).
- Inventario de datos personales y retención.
- Exportación de tus datos.

## Endpoints

Todos bajo `/api` y protegidos con el token (`Authorization: Bearer <token>`) o la cookie de sesión, salvo el callback de OAuth de Gmail.

| Área | Endpoints |
|---|---|
| Salud | `GET /health` |
| Sesión | `GET`/`POST`/`DELETE /auth/session` |
| Perfil | `GET`/`PUT /profile`; `GET /profile/readiness`; `GET /profile/verified-facts` |
| Experiencias y competencias | `GET`/`POST`/`PUT`/`DELETE /profile/experiences` y `/profile/skills`; `POST /profile/{experiences,skills}/{id}/evidence` |
| Evidencias | `GET /profile/evidence`; `PATCH /profile/evidence/{id}` |
| CV | `GET`/`POST /cvs` (al subir se incorpora al perfil); `GET /cvs/{id}/download`; `GET /cvs/{id}/extraction`; `POST /cvs/{id}/apply-extraction` (revisión manual); `POST /profile/cvs/generate` |
| Ofertas | `GET /offers?profile_type=software_developer\|data_analyst\|ai_engineer&status=active\|stale\|all&decision=apta\|revisar\|no_cumple`; `POST /offers/discover`; `GET /offers/runs` |
| Fuentes | `GET`/`POST /sources`; `PATCH`/`DELETE /sources/{id}`; `POST /offers/manual` |
| Evaluación | `POST /evaluations/run`; `PATCH /evaluations/{offer_id}/review` |
| Auditoría | `GET /audit` |
| Paquetes de postulación | `POST /packages/prepare/{offer_id}?force=&regenerate=`; `GET /packages?status=draft\|approved\|discarded`; `GET`/`PATCH /packages/{id}`; `GET /packages/{id}/cv`; `GET /packages/{id}/letter` |
| Envíos | `GET /submissions/usage`; `GET /submissions?state=`; `GET /submissions/{id}`; `POST /submissions/preview/{package_id}`; `POST /submissions` (`confirm: true`, `consents`); `POST /submissions/{id}/retry`; `POST /submissions/{id}/cancel`; `POST /submissions/{id}/evidence`; `GET /submissions/{id}/documents/{cv\|letter\|evidence}` |
| Postulaciones | `GET`/`POST /applications`; `PATCH /applications/{id}`; `GET /applications/{id}/events` |
| Métricas | `GET /metrics?include_sandbox=&weeks=` (indicadores, embudo, semanas, por fuente, `by_area`, pendientes y estado del sistema) |
| Reporte diario | `GET /reports/preview`; `GET /reports/preview.eml`; `POST /reports/send-now`; `POST /reports/{id}/verify`; `GET /reports/history` |
| Autonomía | `GET /autonomy`; `PUT /autonomy/policy` (`confirm_autonomous` para activar el modo autónomo); `GET /autonomy/policy/versions`; `POST /autonomy/pause`; `POST /autonomy/resume`; `POST /autonomy/run`; `GET /autonomy/decisions?outcome=`; `GET /autonomy/queue` |
| Gmail | `GET /gmail/status`; `POST /gmail/connect?purpose=read\|send`; `GET /gmail/oauth/callback` (lo llama Google; protegido por `state` de un solo uso + PKCE); `POST /gmail/sync`; `POST /gmail/disconnect?purpose=`; `GET /gmail/messages?state=pending\|alerts\|linked\|dismissed`; `PATCH /gmail/messages/{id}` |
| Privacidad y respaldos | `GET /privacy/inventory`; `GET /privacy/backups`; `POST /privacy/retention/run`; `GET /privacy/export` |

## Descubrimiento y evaluación

- **Fuentes:** el detalle de acceso y condiciones de cada una está en [docs/integrations/source-access.md](docs/integrations/source-access.md).
  1. **Get on Board:** feed público más sus listados por categoría, que aportan la modalidad y las tecnologías.
  2. **Empresas seguidas:** sus tableros públicos de Greenhouse, Lever o Ashby. Las 7 iniciales son Fintual, Xepelin, Toptal, Toku, Nubank, Cabify y Wizeline, y se gestionan desde **Ofertas › Fuentes y oferta manual**.
  3. **Ofertas manuales:** de LinkedIn, Laborum, Computrabajo u otros portales sin acceso autorizado. Pegas el enlace y el texto, y el sistema nunca visita el enlace.
- **Áreas:**
  - cada oferta se clasifica en una o más áreas según su categoría, cargo y tecnologías: `software_developer` (Desarrollo de Software), `data_analyst` (Data Analyst) y `ai_engineer` (IA);
  - las experiencias y competencias del perfil también llevan sus áreas;
  - así cada oferta se evalúa contra lo que acreditas en esa área.
- **Filtros:** solo Trainee a Senior (sin Expert), solo categorías y cargos de tus tres áreas, sin avisos vencidos. Se marcan los duplicados y los campos faltantes, y se guarda la procedencia (`raw`, `discovery_runs`).
- **Evaluación:** se hace con reglas locales en [backend/app/services/evaluator.py](backend/app/services/evaluator.py), sin enviar tu perfil fuera.
  - Considera las competencias verificadas del área, la experiencia acreditada (la docencia cuenta al 50%), el título, el inglés declarado y Chile como país de residencia.
  - Si una oferta corresponde a varias áreas, se evalúa en cada una y se queda la mejor.

Configuración en `.env`:

| Variable | Valor por defecto | Uso |
|---|---|---|
| `DISCOVERY_ENABLED` | `true` | `false` desactiva la búsqueda programada |
| `DISCOVERY_INTERVAL_HOURS` | `12` | Frecuencia de búsqueda (1–168) |
| `DAILY_APPLICATION_LIMIT` | `10` | Límite diario de postulaciones |
| `REPORT_TIME` | `20:00` | Hora del reporte diario |
| `FOLLOWUP_DAYS` | `10` | Días sin respuesta para sugerir un seguimiento |
| `SCHEDULER_ENABLED` | `true` | `false` desactiva todas las tareas programadas |

## Operación, respaldos y recuperación

| Script | Uso |
|---|---|
| `Initialize-Local.ps1` | primera instalación: `.env` y secretos (no toca los existentes) |
| `Start-Local.ps1` | enciende la versión desplegada sin construir ni migrar (`-Revision <sha12>` para volver a otra versión ya construida y compatible) |
| `Deploy-Local.ps1` | despliegue desde un commit explícito: `-Ref <rama\|tag> -Commit <sha>` (`-PlanOnly` verifica en solo lectura: no construye, no etiqueta, no arranca ni escribe nada); ver [despliegue.md](docs/operaciones/despliegue.md) |
| `Test-Deploy.ps1` | prueba el mecanismo de despliegue en un entorno desechable (clon temporal y proyecto `ajh-deploytest`) |
| `Compose-Local.ps1` | `docker compose` con la configuración del proyecto (`ps`, `logs`, `up`, `down`…) |
| `Register-Tasks.ps1` | tareas de Windows: respaldo diario verificado y simulacro semanal (`-Status`, `-Remove`) |
| `Backup-Local.ps1 -Verify` | respaldo cifrado de la base, los archivos y el ATS piloto, con manifiesto verificable + restauración de prueba (`-CopyTo` o `BACKUP_COPY_TO` para una copia externa) |
| `Restore-Local.ps1 -Latest -VerifyOnly` / `-Drill` | verificación (revisión y conteos del manifiesto, ATS piloto) / simulacro de recuperación completa en un entorno aislado |
| `Test-Restore.ps1` | restauración integral aislada: revisión, estructura frente a las migraciones, datos, triggers, compatibilidad, API y ATS piloto; ver [respaldos.md](docs/operaciones/respaldos.md) |
| `Update-Local.ps1` | equivalente a `Deploy-Local.ps1 -Ref … -Commit … -Log` (ya no reconstruye desde el árbol de trabajo ni restaura la base sola) |
| `Rotate-Secrets.ps1` | rotación del token del panel y de las contraseñas de la base |
| `Audit-Dependencies.ps1` | vulnerabilidades en Python, npm e imágenes (Trivy) |
| `Test-Local.ps1` | suite de tests (unidad + integración contra la API en uso) |
| `Test-Acceptance.ps1` | flujo completo con datos controlados y medición de límites en un entorno aislado (`logs/aceptacion-*.json`) |

Más documentación:
- Despliegue controlado, versión desplegada y recuperación sin downgrade: [docs/operaciones/despliegue.md](docs/operaciones/despliegue.md).
- Procedimientos comprobados de recuperación, rotación de secretos y respuesta a incidentes: [docs/operaciones/recuperacion.md](docs/operaciones/recuperacion.md).
- Formato de los respaldos, verificaciones, ATS piloto y qué está probado: [docs/operaciones/respaldos.md](docs/operaciones/respaldos.md).
- Sincronización de Gmail, cortes y diagnóstico de pasadas omitidas: [docs/operaciones/gmail.md](docs/operaciones/gmail.md).
- Límites medidos: [docs/operaciones/limites.md](docs/operaciones/limites.md).
- Estado de cada fuente y función, y cómo activarla: [docs/operaciones/habilitacion.md](docs/operaciones/habilitacion.md).
- Estado de respaldos, inventario de datos, retención y exportación: **Perfil › Seguridad**.

### Inicio manual

El sistema **no** se inicia solo con Windows (la fase 10.5 se descartó por alcance). Para usarlo, abre Docker Desktop y ejecuta `./scripts/Start-Local.ps1` (enciende la versión desplegada; nunca construye ni migra). Mientras está apagado no busca ofertas, no lee Gmail ni envía postulaciones; al volver a iniciarlo retoma desde donde quedó.

## Apagar y respaldar

```powershell
./scripts/Compose-Local.ps1 down     # detiene los contenedores y conserva los datos
```

- **No uses `docker compose down -v`**: borra los volúmenes con la base de datos y los CV.

### Respaldos cifrados

```powershell
./scripts/Backup-Local.ps1                                   # crea backups\ai-job-hunter-AAAAMMDD-HHMMSS.ajhbak
./scripts/Backup-Local.ps1 -Destination E:\respaldos -Keep 30
./scripts/Restore-Local.ps1 -File backups\<archivo>.ajhbak -VerifyOnly   # prueba en un PostgreSQL temporal
./scripts/Restore-Local.ps1 -File backups\<archivo>.ajhbak               # reemplaza los datos actuales (pide escribir RESTAURAR)
```

- **Qué incluye:** el volcado de PostgreSQL (`pg_dump`), los archivos del volumen `app_data` (CV y paquetes), la copia en línea del ATS piloto (`pilot_data`) y un manifiesto con el hash SHA-256 de cada parte, la revisión Alembic y los conteos de la misma instantánea del volcado (formato 2, ver [respaldos.md](docs/operaciones/respaldos.md)). Junto al archivo queda `<archivo>.sha256`.
- **Cifrado:**
  - AES-256-CBC con HMAC-SHA256 (cifrar y luego autenticar);
  - las claves salen de la frase de paso mediante PBKDF2-SHA256 con 600 000 iteraciones;
  - un archivo alterado o una frase incorrecta hacen fallar la restauración antes de tocar ningún dato.
- **Frase de paso:** se genera en `secrets/backup_passphrase.txt` la primera vez. **Guárdala también en tu gestor de contraseñas**: sin ella los respaldos no se pueden recuperar. Guarda copias de los `.ajhbak` fuera del equipo, por ejemplo en un disco externo.
- **Retención:** se conservan los últimos 14 respaldos.
- **Verificación:** `-VerifyOnly` restaura el respaldo en un contenedor PostgreSQL desechable, cuenta los registros y no modifica tus datos.
- **Registro:** cada respaldo, verificación y simulacro queda en la tabla `backup_runs`, que la API solo puede leer. Su resultado se muestra en **Perfil › Seguridad** y en el reporte diario.

## Reporte diario por correo

El reporte se genera cada día a la hora de `REPORT_TIME` (20:00) y se envía a `REPORT_TO`. Incluye:
- las postulaciones del día y los cambios de estado;
- correos y alertas;
- las ofertas aptas nuevas;
- las postulaciones sin respuesta tras `FOLLOWUP_DAYS` (10) días;
- pendientes, indicadores y estado del sistema.

**Canal recomendado: Gmail con permiso de solo envío.**
- Se activa en **Resumen › Reporte diario › Autorizar envío con Gmail**. Es una autorización aparte (`gmail.send`), que no puede leer ni modificar el buzón y que el sistema usa solo para enviar el reporte a `REPORT_TO`.
- Tras cada envío, la sincronización de Gmail usa el permiso de lectura para comprobar que el mensaje está en tu bandeja de entrada, y lo marca **Recibido**. Por la API de Gmail se busca por el id que devuelve Gmail, porque Gmail reemplaza el `Message-ID`; con SMTP se busca por `Message-ID`.
- Los reportes propios nunca se procesan como correos de postulaciones.

**Alternativa: SMTP** (tiene prioridad si está configurado). Con Gmail:

1. Activa la **verificación en 2 pasos** en la cuenta que enviará el reporte.
2. Crea una **contraseña de aplicación** en [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) y guárdala tú en `secrets/smtp_password.txt` (no la pegues en chats).
3. En `.env`: `SMTP_USER=` y `SMTP_FROM=` con esa cuenta.
4. Aplica la configuración con la misma imagen (sin construir): `./scripts/Compose-Local.ps1 up -d --no-build --no-deps --force-recreate api`, y en **Resumen › Reporte diario › Enviar ahora**.

Sin un canal configurado el reporte igual se genera: se ve en la vista previa, se descarga como `.eml` y cada intento queda en el historial como fallido. El envío programado no se repite si ya salió ese día.

## Conectar Gmail (solo lectura)

1. En [Google Cloud Console](https://console.cloud.google.com/), crea o elige un proyecto y habilita **Gmail API**.
2. En la **pantalla de consentimiento OAuth**, elige el tipo *Externo*, agrega tu cuenta como **usuario de prueba** y agrega los permisos `.../auth/gmail.readonly` y, para el reporte, `.../auth/gmail.send`.
3. En **Credenciales › Crear ID de cliente OAuth**, elige el tipo **Aplicación web**, con el URI de redirección autorizado `http://127.0.0.1:8000/api/gmail/oauth/callback`.
4. **Descarga el JSON** del cliente y guárdalo como `secrets/gmail_client.json`. No lo pegues en chats ni lo subas a Git.
5. Si `secrets/gmail_token_key.txt` no existe, ejecuta `./scripts/Initialize-Local.ps1`. Crea la clave de cifrado y no toca los secretos existentes.
6. Aplica el secreto con la misma imagen (sin construir): `./scripts/Compose-Local.ps1 up -d --no-build --no-deps --force-recreate api`, y en el panel, **Perfil › Correo › Conectar Gmail**.

Mientras la app esté en modo *Prueba* en Google, el refresh token vence a los 7 días y el panel mostrará **Reconectar Gmail**. Para revocar el acceso, pulsa **Desconectar** en el panel o ve a [myaccount.google.com/permissions](https://myaccount.google.com/permissions).

## Seguridad

- **Red:** la API y el panel solo escuchan en `127.0.0.1`. PostgreSQL no publica ningún puerto y vive en una red interna.
- **Base de datos:**
  - la API se conecta con el rol `jobhunter_app`, de privilegios mínimos;
  - solo el servicio `migrate` tiene la clave del dueño;
  - las tablas de auditoría y de respaldos no se pueden modificar desde la API.
- **Secretos:** van como secretos de Docker en `/run/secrets`, nunca como variables de entorno, en una carpeta restringida a tu usuario y a SYSTEM.
- **Autenticación:** todo `/api` exige el token (Bearer) o una sesión de navegador.
- **Sesiones:**
  - la cookie es HttpOnly, `SameSite=Strict` y lleva un identificador aleatorio;
  - el servidor solo guarda el hash del identificador;
  - expiran a las 8 horas, o tras 1 hora sin actividad;
  - cerrar sesión las revoca, y reiniciar la API las invalida todas.
- **Login:** máximo 5 intentos fallidos cada 5 minutos.
- **Protección CSRF:** las acciones con sesión solo se aceptan desde los orígenes del panel (`localhost`/`127.0.0.1` en los puertos 3000 y 5173).
- **Cabeceras:**
  - la CSP del panel solo permite scripts propios;
  - la API responde con `default-src 'none'`;
  - también se envían `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` y COOP/CORP;
  - se valida el `Host` y el tamaño máximo de solicitud es 11 MB.
- **Contenido externo:**
  - el XML del feed se rechaza si trae `DOCTYPE` o `ENTITY`;
  - solo se aceptan enlaces `https` de las fuentes autorizadas, y el panel nunca abre enlaces que no sean `http(s)`;
  - un feed anómalo (menos de la mitad de las ofertas habituales) no marca ofertas como vencidas.
- **Correos entrantes:** se tratan como contenido no confiable y se clasifican con reglas locales; nunca pueden dar instrucciones al sistema.
- **CV:**
  - la extracción y el OCR son locales;
  - se procesa un CV a la vez, fuera del hilo principal, para que la API siga respondiendo;
  - se comprueba que el contenido corresponda al tipo de archivo y se limita el tamaño del DOCX descomprimido.
- **Integridad:**
  - cada acción que modifica datos queda en `audit_events` (`GET /api/audit`), un registro solo de anexado que la base de datos no deja modificar ni borrar;
  - al aprobar un paquete se revalida contra el perfil actual;
  - las evaluaciones se recalculan cuando cambia el perfil.
- **Envíos:** ninguno sale sin tu autorización explícita o sin cumplir la política de autonomía. La parada de emergencia los bloquea todos.
- **Correo saliente:** se envía por TLS con verificación de certificado.
- **Contenedores:** corren sin root, con sistema de archivos de solo lectura (API y panel), sin capacidades Linux y con `no-new-privileges`.
- **Conectores:** solo leen fuentes públicas autorizadas: sin scraping, sin cookies de sesión de portales y sin evadir controles.

Estos controles reducen el riesgo, pero ningún software es invulnerable. Mantén Windows, Docker Desktop y las dependencias actualizados.

## Tests

```powershell
./scripts/Test-Local.ps1
```

Ejecuta la suite de [backend/tests/](backend/tests/) (121 tests) dentro del contenedor de la API. Los tests no forman parte de la imagen de producción. Cubre:

- **Sesiones:** son opacas, revocables, con límite e intentos de login restringidos.
- **Orígenes permitidos.**
- **Extracción de CV:** experiencias, fechas, competencias, proyectos e idiomas.
- **Conectores:** URLs seguras, rechazo de DTD y lectura de salario y fechas.
- **Evaluador:** años, inglés, visa, excluyentes y pesos.
- **Validación factual de cartas.**
- **Envíos:** idempotencia, reintentos y comprobantes.
- **Clasificación de correos.**
- **Política de autonomía.**
- **Pruebas en vivo contra la API:**
  - ninguna ruta `/api` responde sin credenciales;
  - cabeceras de seguridad;
  - límite de 11 MB;
  - rechazo de `Host` y de orígenes ajenos;
  - errores sin trazas internas.

Frontend: `cd frontend; npm run typecheck; npm run build`.

Flujo completo: `./scripts/Test-Acceptance.ps1`. Recorre de punta a punta, con datos controlados y en un entorno aislado, la subida de CV, la evaluación, la preparación, el envío al ATS piloto, el seguimiento y el reporte.

## Solución de problemas

| Síntoma | Causa y solución |
|---|---|
| `Error response from daemon: Access is denied` al crear `db`/`api` | Docker no puede leer `secrets/`. Los archivos deben heredar los permisos de la carpeta: `icacls secrets\* /reset`. Si su propietario es otra cuenta, en PowerShell como administrador: `takeown /f secrets /r /d S`. |
| `Bind for 127.0.0.1:8000 failed: port is already allocated` | Otro contenedor o programa usa el puerto 8000. Encuéntralo con `docker ps` y detenlo con `docker stop <nombre>`. |
| `"vite" no se reconoce como un comando` | Faltan dependencias del frontend: `cd frontend; npm ci`. |
| Vite muestra `http proxy error … ECONNREFUSED` o `socket hang up` durante unos segundos | La API se estaba reiniciando (por ejemplo, durante un despliegue). Espera a que `./scripts/Compose-Local.ps1 ps` la muestre `healthy` y recarga. |
| El proxy de Vite sigue respondiendo 500 (`ECONNREFUSED 127.0.0.1:8000`) | La API no está publicada en el puerto 8000. Revisa con `docker ps -a` y `docker port ai-job-hunter-api-1`. Si la API aparece como `Created`, o `docker port` no muestra `8000/tcp -> 127.0.0.1:8000` (suele pasar tras reiniciar Windows o Docker Desktop), recréala con `./scripts/Compose-Local.ps1 up -d --force-recreate api`. Si el backend no está corriendo: `./scripts/Start-Local.ps1`. |
| El panel no muestra cambios | Recarga con Ctrl+F5. Comprueba la versión servida en `http://localhost:3000/version.json`; los cambios nuevos llegan desplegando su commit con `Deploy-Local.ps1`. |
| El panel está en otro tema o idioma del que quieres | Elige ☀️/🌙 o ES/EN en la barra superior; queda guardado en el navegador. |
| La API no arranca y `migrate` aparece como `Exited (1)` | Falló una migración o la creación del rol. Revisa `./scripts/Compose-Local.ps1 logs migrate`. Si falta `secrets/postgres_app_password.txt`, ejecuta `./scripts/Initialize-Local.ps1`. |
| El panel no responde después de encender el equipo | El sistema no se inicia solo con Windows. Abre Docker Desktop y ejecuta `./scripts/Start-Local.ps1`. |
| **Perfil › Seguridad** o el reporte marcan «Respaldos: Revisar» | El equipo o Docker estaban apagados a las 21:30, o el respaldo falló. Revisa `logs/respaldo-*.log` y ejecuta `./scripts/Backup-Local.ps1 -Verify`. |
| Gmail pide «Reconectar» | En modo *Prueba* Google vence la autorización a los 7 días. Pulsa **Reconectar Gmail** (y vuelve a autorizar el envío del reporte si corresponde). |
| Un envío quedó «Resultado incierto» | Pulsa **Consultar estado** en **Envíos**: nunca se reenvía sin consultar primero. |
| Se detuvieron todos los envíos | Se activó la parada de emergencia (por ti, por fallos seguidos o por un error). El motivo está en **Perfil › Autonomía**; pulsa **Reanudar** cuando esté resuelto. |
| Los scripts muestran caracteres raros (`Ã³`) | La consola no está en UTF-8; es solo visual. Los archivos y la base guardan bien los acentos. |

## Próximos pasos

- **IA generativa con Claude (pospuesta por costo).** Hoy la evaluación, las cartas y las respuestas usan reglas locales, sin un modelo de lenguaje. La integración propuesta con la API de Anthropic agrega tres funciones:
  1. una segunda opinión sobre la evaluación de cada oferta, con su justificación. La decisión final y la política de autonomía siguen siendo reglas fijas;
  2. la redacción de cartas y respuestas solo con hechos verificados, más una validación de que no inventa nada. La aprobación sigue siendo tuya en la Bandeja;
  3. un plan de brechas por área: qué aprender o acreditar primero, según las ofertas.

  Condiciones previstas:
  - desactivada por defecto;
  - límite de gasto diario;
  - registro de cada llamada;
  - la clave la guardas tú en `secrets/anthropic_api_key.txt`.

  Implica enviar a Anthropic el texto de las ofertas y datos de tu perfil.
- **Perfil en inglés (fase 2):** completar la versión en inglés del perfil y de los CV generados.
- **Mensajes del servidor en inglés:** traducir los textos que genera el backend (detalles de reglas, validaciones y respaldos).
