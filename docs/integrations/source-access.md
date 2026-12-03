# Estado de acceso a fuentes y APIs

Esta lista distingue la **búsqueda de ofertas públicas** de la **creación de una postulación**. Un endpoint de empleador no autoriza a un candidato a enviar solicitudes en nombre propio.

| Fuente | Búsqueda de ofertas | Envío por API | Siguiente paso |
|---|---|---|---|
| LinkedIn | No se encontró una API pública autoservicio de búsqueda de empleos. La mayoría de los permisos están restringidos a programas/productos aprobados. | Los productos de Talent Solutions requieren aprobación y un caso de uso admitido. | Solicitar acceso si LinkedIn confirma que el caso de búsqueda personal califica. Hasta entonces, enlazar a la publicación y no automatizar LinkedIn. |
| ChileTrabajos | Su web pública describe una integración API, pero no publica documentación técnica de acceso para postulantes. | La descripción de la integración habla de publicar ofertas y listar/exportar postulantes, funciones dirigidas a empleadores. | Contactar `info@chiletrabajos.cl` para solicitar documentación y confirmar por escrito permisos de lectura para postulantes y condiciones de uso. |
| Greenhouse Job Board | GET público JSON de ofertas por `board_token`; no requiere autenticación. | El POST de candidatura requiere Basic Auth/credenciales de la cuenta empleadora. No es una credencial de postulante. | Conector de lectura viable para boards públicos; abrir `applyUrl`/URL alojada para postular hasta contar con permiso explícito. |
| Lever Postings | GET público JSON de avisos publicados por site; no ofrece búsqueda global de texto. | POST de candidatura requiere una API key de un administrador del empleador y tiene rate limits. | Conector de lectura por empresa viable. Para aplicar, redirigir al formulario hospedado salvo autorización documentada. |
| Get on Board | **Habilitado vía feed.** `GET https://www.getonbrd.com/jobs/feed.xml` (XML público con todas las ofertas: cargo, empresa, ciudad, país, categoría, experiencia, jornada, salario con moneda, fecha y vencimiento `dd/mm/aaaa`). Para modalidad, idioma y tecnologías se leen `GET /api/v0/categories/{programming,data-science-analytics,machine-learning-ai,mobile-developer,sysadmin-devops-qa}/jobs?per_page=100&expand=["tags"]` y, para ofertas fuera de esas categorías, `GET /api/v0/search/jobs?query=<cargo>` (máx. 30). `GET /api/v0/jobs/{id}` requiere autenticación (401) y no se usa. `robots.txt`: `Allow: /`, `Content-Signal: search=yes,ai-train=no,use=reference`. | No evaluado (la API de postulaciones es autenticada, para empresas). | Confirmar los términos de uso en el enlace del pie de getonbrd.com (no accesibles sin JavaScript al 2026-11-27). No usar los datos para entrenar modelos. Límite propio: cada 12 h, 1 req/s, ~10–40 consultas por ejecución. |
| Ashby Job Board | GET público por nombre de job board. | La API de creación/ingreso de candidaturas está autenticada y dirigida a integraciones de empleadores. | Conector de lectura viable; aplicación mediante enlace del empleador mientras no exista autorización de API. |

## Tableros de empresas habilitados (2026-11-29)

Conector de lectura en [ats.py](../../backend/app/services/job_sources/ats.py). Solo usa endpoints GET públicos y documentados, a 1 req/s y una vez por ejecución (cada 12 h). Nunca usa credenciales de empleador.

| Empresa | ATS | Endpoint |
|---|---|---|
| Fintual, Xepelin, Toptal | Lever | `GET https://api.lever.co/v0/postings/{board}?mode=json` |
| Toku, Nubank | Ashby | `GET https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true` |
| Cabify, Wizeline | Greenhouse | `GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` |

Se sondearon unas 60 empresas chilenas y latinoamericanas en Greenhouse, Lever, Ashby y SmartRecruiters. Las de la tabla son las que tienen tablero público. SmartRecruiters no tenía ofertas en Chile para estas empresas.

Se agregan desde el panel en **Ofertas › Fuentes y oferta manual**, y el tablero se lee una vez antes de guardarse. Solo se conservan las ofertas en Chile o remotas para Latinoamérica o el mundo, de cargos de los tres perfiles y de Trainee a Senior.

## Portales sin acceso autorizado: registro manual

LinkedIn, Indeed, Laborum, Computrabajo, Trabajando.com, Glassdoor y similares no ofrecen API para candidatos y sus términos restringen el scraping. Para esos portales, la persona pega en **Registrar oferta manual** el enlace y el texto de la oferta (`POST /api/offers/manual`). El sistema **no visita el enlace**: clasifica, detecta tecnologías, evalúa y prepara la postulación con el texto recibido.

Se evaluó y se descartó el Actor de Apify "Job Scraper Chile" (2026-11-29). Hace scraping HTML de 10 portales, usa endpoints internos de LinkedIn y recurre a proxies residenciales para esquivar bloqueos, lo que es incompatible con la política de este proyecto.

## Envío de postulaciones (fase 6)

| Canal | Cuándo | Cómo |
|---|---|---|
| ATS piloto | Ofertas `source = pilot` (sandbox) | API propia en la red interna de Docker: formulario, postulación con `Idempotency-Key`, consulta por clave y comprobante. Envío automático tras la autorización explícita. |
| Envío asistido | Todas las ofertas reales | La persona postula en el formulario del empleador con los datos y documentos congelados, y registra la confirmación. El sistema no visita ni automatiza el portal. |

Habilitar un envío automático real exige una API de postulación que acepte credenciales del candidato, términos que lo permitan y un adaptador con la misma interfaz que el piloto (`form`, `submit`, `lookup`, `receipt` en [submission_adapters.py](../../backend/app/services/submission_adapters.py)).

## Fuentes oficiales consultadas

- [LinkedIn: acceso a sus APIs](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access): las únicas permisos abiertos son productos de identidad/compartir; los productos Talent se solicitan mediante programas de partners.
- [ChileTrabajos: integración API](https://www.chiletrabajos.cl/empleadores/): la página ofrece integración y solicita contactar al portal; no publica especificación API para candidatos.
- [Greenhouse Job Board API](https://docs.greenhouse.io/job-board): GET de publicaciones es público; el endpoint POST de candidatura requiere Basic Auth.
- [Lever Postings API](https://github.com/Lever/postings-api): GET de publicaciones públicas y POST de candidatura con API key administrada por el empleador.
- [Ashby Public Job Posting API](https://developers.ashbyhq.com/docs/public-job-posting-api) y [Application API](https://developers.ashbyhq.com/reference/applicationcreate): endpoint público de publicaciones y endpoints de candidaturas autenticados.

No se usarán cookies de sesión extraídas del navegador, endpoints internos, evasión de CAPTCHA, ni APIs de terceros que no tengan licencia/permisos adecuados. Antes de habilitar el envío automatizado se verificará autorización, términos vigentes, idempotencia y manejo de rate limits en cada proveedor.
