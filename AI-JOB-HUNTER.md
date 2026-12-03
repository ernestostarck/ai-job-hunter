> **Cómo leer este documento.** Reúne la propuesta inicial del proyecto (secciones 1 a 12, escritas como una conversación de diseño), la especificación de requisitos (SRS v1.0) y el backlog. Describe la visión completa, no solo lo implementado: el estado real de cada fase está en el *Roadmap de desarrollo* (fases 1 a 10) y en el [README](README.md). En esta versión las postulaciones a portales reales son asistidas (las envía la persona); el envío automático solo existe hacia el ATS piloto de pruebas y únicamente en modo autónomo, que debe activarse expresamente. El sistema se inicia a mano y no arranca con Windows. Los valores concretos (presupuesto de IA, prioridad geográfica, renta) son parámetros configurables del candidato.

Sí. De hecho, podrías desarrollar un **agente autónomo de búsqueda y postulación laboral con Inteligencia Artificial**, que funcione como un reclutador personal, pero trabajando a tu favor.

Y no me refiero solamente a un chatbot que te recomiende ofertas. Me refiero a un sistema capaz de encontrar oportunidades, evaluar si calificas, adaptar tu CV, responder preguntas y ejecutar postulaciones en plataformas laborales.

Técnicamente es viable con las herramientas actuales. Sin embargo, hay algunas decisiones importantes para que funcione correctamente y no termine postulando a trabajos que no te convienen.

# **1. ¿Cómo funcionaría el asistente?**

## **AI Job Hunter**

Flujo de trabajo propuesto

**1. Búsqueda automática**

ChileTrabajos, LinkedIn, Laborum, Indeed y portales de empresas.

**2. Análisis de compatibilidad**

Compara requisitos, experiencia, tecnologías, formación y condiciones laborales con tu perfil.

**3. Preparación de postulación**

Selecciona el CV adecuado, redacta respuestas y calcula expectativas de renta.

**4. Postulación automática**

Completa formularios, adjunta documentos y envía postulaciones en plataformas compatibles.

**5. Seguimiento**

Registra postulaciones, fechas, empresas, estados y respuestas recibidas.

# **2. Cómo se adapta al perfil del candidato**

El punto de partida es la información profesional ya disponible (CV y experiencia), que servirá para construir una base de conocimiento.

El asistente maneja tres tipos de perfil profesional (fijos en esta versión), cada uno con su propio CV:

**Software Developer**

Perfil 1

- Fullstack Developer.
- React, Angular, TypeScript y Node.js.
- APIs, bases de datos y automatización.

**Data Analyst / Data Scientist**

Perfil 2

- Python y SQL.
- Power BI y Excel.
- Análisis de datos y modelos predictivos.

**AI Engineer**

Perfil 3

- IA generativa y agentes.
- Anthropic API y Function Calling.
- MCP y automatización inteligente.

Por ejemplo, si encuentra una oferta de AI Engineer, utilizaría el CV del perfil de IA. Si encuentra una de Analista BI, utilizaría el CV del perfil de datos.

También tendría que considerar las condiciones laborales que el candidato configure: disponibilidad, renta mínima y lugares o modalidades de trabajo aceptables.

# **3. Tecnologías que utilizaría**

Propuesta de tecnologías para construirlo como un proyecto propio:

| Componente         | Tecnología         |
| ------------------ | ------------------ |
| Backend            | Python + FastAPI   |
| Agente IA          | Anthropic API      |
| Orquestación       | LangGraph          |
| Automatización web | Playwright         |
| Base de datos      | PostgreSQL         |
| Búsqueda semántica | pgvector           |
| Panel de control   | React + TypeScript |
| Automatización     | MCP                |
| Despliegue         | Docker             |

Una arquitectura posible:

**AI Job Hunter Agent**

Orquestador central

**Job Finder**

Encuentra ofertas

**Job Analyzer**

Evalúa compatibilidad

**CV Generator**

Adapta documentos

**Application Agent**

Completa formularios

**Job Tracker**

Registra postulaciones

**Follow-up Agent**

Gestiona seguimiento

**PostgreSQL + pgvector**

CV, historial, ofertas, documentos y conocimiento profesional

# **4. ¿Podría postular sin tu intervención?**

Sí, pero distinguiría tres niveles de autonomía:

| Nivel           | Funcionamiento                                                   |
| --------------- | ---------------------------------------------------------------- |
| 1. Asistido     | Encuentra ofertas y prepara postulaciones para que las apruebes. |
| 2. Semiautónomo | Postula automáticamente a ofertas previamente autorizadas.       |
| 3. Autónomo     | Busca, evalúa y postula sin intervención humana.                 |

Mi recomendación es implementar el nivel 2 como objetivo.

¿Por qué no comenzaría directamente con el nivel 3?

Porque hay riesgos importantes:

- Puede responder incorrectamente preguntas sobre tu experiencia.
- Puede aceptar condiciones salariales que no hayas autorizado.
- Puede postular a cargos incompatibles con tus expectativas.
- Puede enviar información personal a empresas sin que lo sepas.
- Algunas plataformas utilizan CAPTCHA, mecanismos antibots o restricciones en sus condiciones de uso.

Además, hay preguntas que requieren tu autorización expresa, especialmente declaraciones de veracidad, consentimiento sobre datos personales y condiciones contractuales.

La solución sería establecer reglas de autorización. Por ejemplo:

- Compatibilidad superior al 85%.
- Renta dentro del rango autorizado.
- Modalidad laboral compatible.
- Requisitos técnicos que realmente cumples.
- Sin requisitos excluyentes que no satisfagas.

Si cumple todas las condiciones, el agente puede enviar la postulación. Si hay incertidumbre, te solicita aprobación.

# **5. El panel de control que construiría**

Tendría un dashboard con:

- Ofertas encontradas.
- Ofertas compatibles.
- Postulaciones enviadas.
- Postulaciones pendientes de aprobación.
- Entrevistas conseguidas.
- Tasa de conversión de postulaciones.
- Historial de empresas y procesos.

Incluso podrías preguntarle:

> Busca ofertas de AI Engineer con modalidad híbrida o remota, con la renta mínima que definí y que se ajusten a mi experiencia. Postula automáticamente si cumplen mis criterios.

Y el agente ejecutaría el proceso.

# **6. Cómo lo desarrollaría por etapas**

1. **MVP:** cargar un CV por perfil, construir el perfil profesional y evaluar ofertas.
2. **Job Discovery:** buscar ofertas automáticamente en portales compatibles.
3. **Application Agent:** adaptar CV, generar respuestas y completar formularios.
4. **Autonomous Applications:** habilitar el envío automático bajo reglas de autorización.
5. **Dashboard:** incorporar seguimiento, métricas y notificaciones.

Una ventaja adicional es que podrías convertirlo en un proyecto de portafolio bastante interesante: un sistema multiagente que resuelve un problema real utilizando IA, MCP, automatización web y bases de datos vectoriales.

# **AI Job Hunter — Arquitectura técnica y plan de implementación**

Mi propuesta es desarrollar **AI Job Hunter como una plataforma multiagente de búsqueda y postulación laboral, ejecutada localmente y con autonomía operativa**.

No lo construiría como un chatbot que utiliza Playwright para hacer clic en páginas web. Lo diseñaría como un sistema de agentes especializados, con un motor de decisiones central, memoria persistente, automatización de navegadores y mecanismos de auditoría.

El objetivo será que puedas encender tu computador, iniciar AI Job Hunter y dejar que trabaje de forma autónoma:

1. Encuentra ofertas laborales en distintos países.
2. Analiza cada oferta y determina si realmente calificas.
3. Decide qué versión de tu CV utilizar.
4. Genera documentos y respuestas adaptadas al cargo.
5. Completa los formularios de postulación.
6. Envía las postulaciones que cumplen tus reglas.
7. Registra cada proceso y monitorea sus avances.
8. Te informa sobre entrevistas, respuestas y oportunidades relevantes.

Hay una condición que considero fundamental: **autonomía no significa libertad para inventar información o asumir compromisos en tu nombre**. El agente tendrá libertad operativa, pero deberá respetar un conjunto estricto de reglas.

# **1. Arquitectura general**

Arquitectura propuesta

Local-first

Multi-agent

**AI Job Hunter Dashboard**

React + TypeScript

Configuración · Métricas · Historial · Notificaciones

REST API / WebSocket

**Backend & Orchestrator**

Python · FastAPI · LangGraph

Planificación · Estados · Reglas · Ejecución

**Job Discovery**

Búsqueda de ofertas

**Job Analyzer**

Evaluación de compatibilidad

**Profile Manager**

Perfil y CV

**Application Agent**

Postulaciones

**Document Agent**

Documentos personalizados

**Follow-up Agent**

Seguimiento

**Execution Layer**

**Browser Automation**

Playwright

**Connectors**

APIs · RSS · ATS

**Persistent Data Layer**

&#x20;PostgreSQL

Datos y postulaciones

&#x20;pgvector

Búsqueda semántica

&#x20;Redis

Colas y caché

&#x20;File Storage

CV y documentos

La arquitectura separa tres responsabilidades:

- **Inteligencia:** los modelos de IA interpretan ofertas, comparan perfiles y generan contenido.
- **Orquestación:** LangGraph controla qué agente trabaja, en qué orden y bajo qué condiciones.
- **Ejecución:** Playwright y los conectores realizan las operaciones concretas.

Esta separación es importante porque no quiero que un modelo de lenguaje tenga control irrestricto sobre tus archivos, credenciales y postulaciones.

# **2. Stack tecnológico definitivo**

Elegiría tecnologías que te permitan desarrollar el proyecto sin introducir complejidad innecesaria.

| Componente                | Tecnología              | Responsabilidad             |
| ------------------------- | ----------------------- | --------------------------- |
| Frontend                  | React + TypeScript      | Dashboard                   |
| Backend                   | Python + FastAPI        | API principal               |
| Orquestación              | LangGraph               | Flujo multiagente           |
| LLM principal             | Anthropic API           | Razonamiento y generación   |
| LLM secundario            | OpenAI API (opcional)   | Evaluación y respaldo       |
| Automatización            | Playwright              | Navegación web              |
| Protocolo de herramientas | MCP                     | Integración de herramientas |
| Base de datos             | PostgreSQL 17+          | Persistencia                |
| Vector DB                 | pgvector                | Búsqueda semántica          |
| Colas                     | Redis                   | Tareas y coordinación       |
| ORM                       | SQLAlchemy              | Acceso a datos              |
| Migraciones               | Alembic                 | Versionamiento del esquema  |
| Documentos                | python-docx / ReportLab | CV y cartas                 |
| Contenedores              | Docker Compose          | Infraestructura local       |
| Testing                   | Pytest + Playwright     | Pruebas                     |

**Una decisión importante:** Anthropic sería el proveedor principal de IA por su API para Python y Node.js, con Function Calling y servidores MCP. OpenAI quedaría como proveedor opcional, no como dependencia obligatoria.

No incorporaría inicialmente frameworks adicionales como CrewAI o AutoGen. LangGraph será suficiente para coordinar los agentes y controlar sus estados.

# **3. Diseño de los agentes inteligentes**

Aquí está el núcleo del proyecto.

No crearía seis agentes independientes conversando libremente entre sí. Crearía agentes especializados, coordinados por un único orquestador que controle el flujo de trabajo.

## **3.1. Job Discovery Agent**

**Responsabilidad:** encontrar ofertas laborales internacionales.

Automático

Buscará ofertas en fuentes como:

| Plataforma       | Estrategia                                |
| ---------------- | ----------------------------------------- |
| LinkedIn         | Fuentes autorizadas y búsqueda compatible |
| Indeed           | Búsqueda y conectores disponibles         |
| Get on Board     | Ofertas tecnológicas                      |
| Wellfound        | Startups y tecnología                     |
| Remote OK        | Empleos remotos                           |
| We Work Remotely | Empleos remotos                           |
| ChileTrabajos    | Mercado chileno                           |
| Laborum          | Mercado chileno                           |

También agregaría integraciones con plataformas ATS utilizadas por empresas:

- Greenhouse.
- Lever.
- Ashby.
- Workday.
- SmartRecruiters.

No todas permiten búsquedas públicas mediante API. Por eso cada plataforma tendrá su propio conector y estrategia de adquisición de ofertas. Se priorizarán APIs, feeds, páginas públicas y automatización permitida, sin intentar evadir protecciones.

## **3.2. Job Analyzer Agent**

**Responsabilidad:** determinar si vale la pena postular.

Automático

Este agente comparará cada descripción laboral con tu perfil profesional.

Propongo un sistema de evaluación ponderado:

| Criterio                    | Peso     |
| --------------------------- | -------- |
| Competencias técnicas       | 30%      |
| Experiencia profesional     | 25%      |
| Formación académica         | 15%      |
| Responsabilidades del cargo | 15%      |
| Idioma requerido            | 5%       |
| Modalidad y condiciones     | 10%      |
| **Total**                   | **100%** |

No utilizaría únicamente el porcentaje de similitud semántica. El agente deberá identificar también requisitos excluyentes.

Por ejemplo:

- Requiere Python avanzado: cumple si el perfil lo acredita.
- Requiere SQL avanzado: cumple si el perfil lo acredita.
- Requiere React: cumple si el perfil lo acredita.
- Requiere 5 años de experiencia: no cumple si esa trayectoria no está acreditada.
- Requiere inglés C1: no cumple si el nivel declarado en el perfil es inferior.
- Requiere autorización de trabajo en Estados Unidos: debe comprobarse, no asumirse.

El resultado podría ser:

**AI Engineer — Remote**

Compatible

# **87/100**

Puntaje ilustrativo de compatibilidad

Competencias técnicas

**95%**

Experiencia

**80%**

Formación

**100%**

Idioma

**60%**

Condiciones

**90%**

**Decisión:** postulación permitida, siempre que no existan requisitos excluyentes pendientes.

Los porcentajes son ilustrativos, no resultados de una oferta real.

## **3.3. Profile Manager Agent**

Este agente administrará tu identidad profesional.

Tendrá un repositorio central de información verificada:

- Formación académica.
- Experiencia laboral.
- Proyectos.
- Tecnologías utilizadas.
- Certificaciones.
- Idiomas.
- Preferencias laborales.
- Expectativas salariales.
- Disponibilidad.
- Autorizaciones laborales por país.

Una característica fundamental será almacenar la procedencia de cada dato.

Por ejemplo:

| Información     | Fuente                   | Estado       |
| --------------- | ------------------------ | ------------ |
| Python avanzado | Perfil profesional       | Verificado   |
| SQL avanzado    | Perfil profesional       | Verificado   |
| React avanzado  | Perfil profesional       | Verificado   |
| Nivel de inglés | Información declarada    | Verificado   |
| Experiencia AWS | Sin evidencia suficiente | No declarado |

El agente no podrá transformar una experiencia académica en experiencia laboral ni atribuirte tecnologías que no has utilizado.

## **3.4. CV Generator Agent**

Este agente seleccionará y adaptará tu CV.

Tendría tres plantillas principales:

**Software Developer CV**

Fullstack, APIs, desarrollo y arquitectura de software.

**Data Analyst / Data Scientist CV**

Python, SQL, BI, analítica y modelos predictivos.

**AI Engineer CV**

LLM, agentes, MCP, Function Calling e integración de IA.

Además, podrá generar versiones en español e inglés.

Una recomendación: no modificaría indiscriminadamente el CV para cada oferta. Mantendría una estructura ATS-friendly, con hechos verificables y palabras clave relevantes para cada puesto.

## **3.5. Application Agent**

**Responsabilidad:** ejecutar las postulaciones.

Autónomo bajo políticas

Será el agente más delicado.

Su flujo de ejecución:

1. Identifica el formulario de postulación.
2. Determina los campos obligatorios.
3. Completa información personal.
4. Adjunta el CV correspondiente.
5. Redacta respuestas específicas.
6. Verifica la información introducida.
7. Comprueba que los documentos sean correctos.
8. Envía la postulación si las reglas lo permiten.
9. Captura la confirmación y registra el resultado.

Utilizará Playwright con navegadores Chromium.

**Importante:** no todos los sitios permitirán automatización. CAPTCHA, MFA, verificaciones de identidad y restricciones de plataforma deberán resolverse mediante intervención legítima cuando corresponda. El sistema no intentará saltarse esos mecanismos.

## **3.6. Follow-up Agent**

Este agente monitoreará los procesos.

Podrá:

- Identificar correos de confirmación.
- Detectar invitaciones a entrevistas.
- Identificar rechazos.
- Registrar cambios de estado.
- Preparar respuestas de seguimiento.
- Detectar ofertas duplicadas.
- Recordar entrevistas y fechas importantes.

Si conectamos tu correo, podrá analizar las comunicaciones laborales y asociarlas a cada postulación.

# **4. El motor de autonomía: reglas de decisión**

Esta es probablemente la parte más importante de toda la arquitectura.

No quiero que LangGraph ejecute un agente que tome decisiones ilimitadas. Necesitamos un motor determinista de políticas.

Propongo esta configuración inicial:

**Reglas iniciales de postulación**

Compatibilidad mínima\
**85/100**

CV obligatorio

Sí

Idioma del CV\
**Según oferta**

Duplicados

Bloqueados

Datos no verificados

Bloqueados

Expectativas salariales\
**Dentro del rango autorizado**

Declaraciones legales

Revisión requerida

**Regla de envío**

El sistema puede enviar una postulación cuando todos los requisitos obligatorios están satisfechos, el perfil es compatible y no existe ninguna restricción o dato pendiente de validación.

También incorporaría una lista de exclusiones:

- Cargos que exijan experiencia que no posees.
- Puestos que requieran tecnologías que no dominas.
- Ofertas con condiciones laborales incompatibles.
- Ofertas que requieran autorización de trabajo que no tienes.
- Puestos que exijan declaraciones de elegibilidad no verificadas.
- Ofertas sospechosas o con indicios de fraude.

**Una advertencia sobre la puntuación del 85%:** no significa que debas postular automáticamente a cualquier oferta que alcance esa cifra. Un solo requisito excluyente puede invalidar una postulación con un 95% de similitud.

# **5. Búsqueda internacional: una consideración especial**

Aquí debemos diseñar algo más sofisticado que una búsqueda por palabras clave.

Una oferta internacional puede ser remota, pero eso no significa necesariamente que puedas trabajar desde Chile.

Por eso, el Job Discovery Agent tendrá que identificar:

| Clasificación    | Significado                              |
| ---------------- | ---------------------------------------- |
| Remote Worldwide | Contratación internacional               |
| Remote LATAM     | Contratación en Latinoamérica            |
| Remote Chile     | Contratación desde Chile                 |
| Remote US Only   | Solo residentes o autorizados en EE. UU. |
| Hybrid           | Requiere presencia física                |
| On-site          | Presencial                               |

Además, deberá analizar:

- País de contratación.
- País de residencia permitido.
- Restricciones migratorias.
- Contrato como empleado o contractor.
- Zona horaria.
- Idioma.
- Moneda salarial.
- Banda de remuneración.
- Requisitos de facturación o tributación.

No asumiría que una oferta etiquetada como *Remote* es accesible desde cualquier país.

También implementaría una normalización salarial para comparar ofertas en CLP, USD y EUR, conservando siempre la moneda original y evitando confundir remuneraciones brutas con líquidas.

# **6. Base de datos y estructura del proyecto**

Propongo PostgreSQL 17+ con pgvector.

Las entidades principales serían:

| Tabla                   | Información                    |
| ----------------------- | ------------------------------ |
| `candidate_profiles`    | Perfil profesional             |
| `experiences`           | Experiencia laboral            |
| `skills`                | Competencias técnicas          |
| `projects`              | Proyectos                      |
| `certifications`        | Certificaciones                |
| `cv_versions`           | Versiones de CV                |
| `job_sources`           | Portales y conectores          |
| `job_offers`            | Ofertas encontradas            |
| `job_requirements`      | Requisitos extraídos           |
| `job_evaluations`       | Evaluaciones de compatibilidad |
| `applications`          | Postulaciones                  |
| `application_answers`   | Respuestas enviadas            |
| `application_documents` | Documentos adjuntos            |
| `agent_executions`      | Ejecuciones de agentes         |
| `audit_logs`            | Historial de acciones          |
| `notifications`         | Notificaciones                 |

Utilizaría pgvector para representar semánticamente:

- Tu experiencia profesional.
- Tus proyectos.
- Tus competencias.
- Los requisitos de las ofertas.

Así podríamos realizar búsquedas semánticas sin depender exclusivamente de coincidencias exactas de palabras.

## **Estructura de carpetas**

```
ai-job-hunter/
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── features/
│   │   ├── hooks/
│   │   └── services/
│   │
│   └── package.json
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── agents/
│   │   ├── orchestrator/
│   │   ├── workflows/
│   │   ├── services/
│   │   ├── repositories/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── policies/
│   │   ├── connectors/
│   │   ├── browser/
│   │   ├── documents/
│   │   └── core/
│   │
│   └── tests/
│
├── mcp-servers/
│   ├── job-search/
│   ├── profile-manager/
│   └── browser-automation/
│
├── storage/
│   ├── cvs/
│   ├── generated/
│   └── screenshots/
│
├── infrastructure/
│   ├── docker/
│   └── database/
│
├── docs/
│   ├── architecture/
│   ├── api/
│   └── decisions/
│
├── docker-compose.yml
└── README.md
```

Esta estructura permite que el proyecto crezca sin convertir el backend en un único archivo con toda la lógica.

# **7. Ejecución local y funcionamiento 24/7**

Como elegiste ejecución local, utilizaría Docker Compose para levantar toda la infraestructura.

**Entorno local**

**Docker Compose**

**Frontend**

React + Vite

3000

**Backend**

FastAPI

8000

**Worker**

LangGraph + Python

Interno

**Database**

PostgreSQL + pgvector

5432

**Cache**

Redis

6379

**Tu computador ejecuta todo el sistema.**

Hay una distinción importante: ejecución local no equivale automáticamente a disponibilidad 24/7.

Si apagas el computador, suspendes el sistema o pierdes conexión, el agente dejará de trabajar.

Para resolverlo:

- ~~Configurar inicio automático del sistema.~~ Descartado por alcance (fase 10.5): el sistema se inicia manualmente.
- Ejecutar contenedores con políticas de reinicio.
- Crear un scheduler que ejecute búsquedas periódicas.
- Persistir las tareas pendientes.
- Recuperar las ejecuciones interrumpidas.
- Registrar los resultados antes de pasar a la siguiente tarea.

Utilizaría un scheduler basado en APScheduler inicialmente. No incorporaría Celery salvo que la cantidad de tareas realmente lo justifique.

Los modelos de IA sí requerirán conexión a Internet, porque utilizaríamos APIs externas. Por tanto, el procesamiento y almacenamiento serán locales, pero la inteligencia principal estará respaldada por servicios remotos.

# **8. Seguridad y privacidad**

Este proyecto manejará tu CV, información personal, historial laboral y credenciales de plataformas.

Implementaría desde el comienzo:

1. Cifrado de credenciales y variables sensibles.
2. Archivo `.env` excluido de Git.
3. Credenciales de navegador almacenadas en un perfil local protegido.
4. Separación entre lectura y ejecución de acciones.
5. Registro de cada postulación enviada.
6. Protección contra envíos duplicados.
7. Límites diarios y pausas configurables.
8. Backups de PostgreSQL.
9. Control de acceso al dashboard.
10. Protección frente a instrucciones maliciosas incluidas en las ofertas laborales.

Este último punto es importante: las descripciones de ofertas serán consideradas contenido no confiable. Una oferta no podrá ordenar al agente que revele tus datos, cambie las reglas de autorización o ejecute comandos.

También evitaría almacenar información sensible innecesaria.

# **9. Plan de implementación**

El desarrollo se organiza en diez fases, con subfases y entregables verificables.

## **Roadmap de desarrollo**

Plan de trabajo dividido en 10 fases. Los estados reflejan el código que existe hoy; una función implementada pero aún no ejecutada se indica como pendiente de verificación.

**Estados:** ✅ Lista · 🟡 En progreso · ⬜ Pendiente
**Qué significa “sistema completo”:** las diez fases forman el producto final; completar las fases 1 o 2 por separado no equivale a tener el agente laboral terminado. El cierre exige ejecutar y verificar el flujo completo en este equipo: descubrir ofertas vigentes de fuentes habilitadas, explicar su compatibilidad, preparar documentos y respuestas basados en datos revisados, aplicar según las reglas y autorizaciones configuradas, registrar el resultado, actualizar el seguimiento y enviar el reporte diario. También exige respaldar/restaurar los datos y verificar inicio al encender Windows y parada al apagarlo. El agente se ejecuta localmente mientras el equipo está encendido; apagado el equipo, no realiza tareas.

Las integraciones se habilitan únicamente cuando el proveedor permite el acceso. Si una plataforma no ofrece una vía autorizada para consultar ofertas o postular, el sistema debe declararla no disponible y ofrecer el flujo manual compatible; no se saltarán controles del portal. Los controles de seguridad reducen riesgos, pero ningún software puede prometer riesgo cero.

**Criterio global de finalización:** todas las fases y criterios están completos; una prueba de aceptación local recorre búsqueda, evaluación, preparación, decisión/envío permitido, seguimiento y correo usando datos controlados; y los procedimientos de recuperación e inicio/parada están comprobados. Hasta entonces, el producto se considera en desarrollo, aunque algunas fases ya estén listas.

### **Fase 1 — Fundamentos y ejecución local** — ✅ Lista

- ✅ **1.1 Repositorio y estructura:** carpetas, documentación y exclusión de datos privados.
- ✅ **1.2 Backend base:** FastAPI, esquemas, modelos y migraciones Alembic.
- ✅ **1.3 Entorno Docker:** PostgreSQL con pgvector, redes y restricciones de contenedor; imagen del backend construida correctamente.
- ✅ **1.4 Puesta en marcha comprobada:** DB saludable, migraciones aplicadas, API saludable, escritura y lectura persistentes verificadas en un entorno local aislado.
- ✅ **1.5 Frontend base:** panel React/TypeScript compilado, inicio de sesión local y cookie HttpOnly; el token no se almacena en el bundle ni en almacenamiento del navegador.

**Criterio para cerrar la fase:** iniciar y detener el sistema localmente, comprobar persistencia y pasar una verificación de salud.

### **Fase 2 — Perfil profesional y CV** — ✅ Lista (español)

- ✅ **2.1 Carga de CV:** guardar archivos PDF y DOCX localmente con límite de tamaño y validación básica.
- ✅ **2.2 Extracción automática:** extracción estructurada local de contacto, título, experiencias (empresa, cargo, fechas mes/año, bullets), competencias por categoría, proyectos, educación, certificaciones e idiomas; al subir un CV se incorpora al perfil y fusiona duplicados entre CV, acumulando los perfiles laborales.
- ✅ **2.8 Perfiles por CV:** título, resumen y proyectos propios para cada perfil laboral (migración 0006); evidencias del CV verificadas automáticamente (`cv_auto`) y rechazables desde el panel.
- ✅ **2.3 Perfil estructurado:** administrar perfil, experiencias y competencias mediante la API.
- ✅ **2.4 Evidencias:** asociar fuentes y exigir revisión antes de considerar un antecedente verificado.
- ✅ **2.5 Generación de CV:** crear DOCX en español e inglés usando hechos verificados y campos bilingües proporcionados.
- ✅ **2.6 Revisión e incorporación de extracción:** el panel permite revisar/corregir candidatos; experiencias y competencias quedan pendientes hasta verificarlas.
- ✅ **2.7 OCR:** Tesseract local para páginas PDF sin texto suficiente, en español e inglés; límites de páginas, resolución y tiempo. Verificado con un PDF escaneado sintético sin acceso de red.

**Criterio para cerrar la fase:** cargar un CV por perfil, revisar los datos extraídos, completar el perfil y generar documentos correctos para cada perfil profesional.

**Cierre (2026-11-27):** CV de los tres perfiles cargados e incorporados (experiencias, competencias, proyectos y evidencias verificadas); CV DOCX en español generados para los tres perfiles. **Pendiente:** CV en inglés (requiere CV fuente en inglés o completar los campos `_en`), edición en el panel de título/resumen/proyectos por perfil.

### **Fase 3 — Descubrimiento de ofertas** — ✅ Lista (Get on Board)

- ✅ **3.1 Fuentes:**
  - Get on Board: feed público más listados por categoría (términos de uso por confirmar).
  - Tableros públicos de empresas en Greenhouse, Lever y Ashby: 7 iniciales y gestionables desde el panel (migración 0012).
  - Registro manual de ofertas de portales sin acceso autorizado; el sistema no visita el enlace.
  - Se descartó el scraping vía Apify por incompatible con la política del proyecto.
- ✅ **3.6 Enriquecimiento:** modalidad real (remoto global, remoto local, híbrido, presencial), idioma y tecnologías desde la API; tecnologías desde el texto con el vocabulario de etiquetas de Get on Board cuando la API no las trae. Se registra el origen de cada dato.
- ✅ **3.2 Conectores de lectura:** conector del feed público de Get on Board (`/jobs/feed.xml`, una consulta trae todas las ofertas); se conservan solo Trainee a Senior (sin Expert) y se asignan a los tres perfiles por categoría y palabras clave del cargo.
- ✅ **3.3 Normalización:** tabla `job_offers` (migración 0007) con cargo, empresa, países, modalidad, idioma, seniority, etiquetas, salario, requisitos, beneficios, fecha y datos originales.
- ✅ **3.4 Calidad de datos:** duplicados por empresa+cargo, campos faltantes y avisos vencidos (fecha `expire` del feed o ausencia en el feed; migración 0008 agrega vencimiento, moneda del salario, ciudad y jornada).
- ✅ **3.5 Ejecución local programada:** cada 12 horas y un minuto después de iniciar; una consulta por ejecución; registro en `discovery_runs`. Pestaña **Ofertas** en el panel con filtros por perfil, modalidad, seniority y texto.

**Criterio para cerrar la fase:** importar ofertas vigentes desde fuentes habilitadas y conservar su procedencia.

**Cierre (2026-11-27):** ofertas vigentes de Trainee a Senior importadas para los tres perfiles, todas con modalidad, tecnologías, vencimiento y enlace al aviso, sin errores. **Pendiente:** confirmar términos de uso de Get on Board y agregar más fuentes.

### **Fase 4 — Evaluación de compatibilidad** — ✅ Lista (reglas locales)

- ✅ **4.1 Extracción de requisitos:** años de experiencia (incluye rangos y "5+"), nivel de inglés (CEFR o descriptivo, distingue "deseable" y "excluyente"), título/posgrado, autorización de trabajo, modalidad, países y jornada.
- ✅ **4.2 Reglas excluyentes:** años explícitos mayores a los acreditados, inglés obligatorio superior al declarado, posgrado obligatorio y modalidad no accesible desde Chile. Bloquean la aprobación aunque el puntaje sea alto.
- ✅ **4.3 Puntaje explicable:** 6 dimensiones con los pesos de RF-004; razones, tecnologías cumplidas y faltantes, y cita del texto que origina cada excluyente. Umbral 85.
- ✅ **4.4 Clasificación:** se evalúa con las competencias de cada perfil y se sugiere el mejor; decisión Apta / Revisar / No cumple y nivel alto / medio / bajo.
- ✅ **4.5 Revisión de resultados:** marcar cada evaluación como Relevante o Falso positivo (`job_evaluations.user_verdict`); se reevalúa tras cada búsqueda o con "Reevaluar".

**Criterio para cerrar la fase:** cada oferta muestra su puntaje, razones y requisitos que no se cumplen.

**Cierre (2026-11-27):** ofertas reales evaluadas y clasificadas como aptas, por revisar o no cumplen, cada una con su puntaje, razones y requisitos no cumplidos. La experiencia acreditada se calcula desde el perfil (la experiencia docente cuenta al 50 %) y el nivel de inglés exigido se compara con el declarado en el perfil. Evaluador local `rules-2` (migración 0009); la API de Anthropic queda como mejora opcional para afinar responsabilidades.

### **Fase 5 — Preparación de postulaciones** — ✅ Lista

- ✅ **5.1 Selección del CV:** perfil sugerido por la evaluación; idioma de la oferta si el perfil tiene datos en ese idioma (si no, español con aviso).
- ✅ **5.2 Adaptación de documentos:** CV DOCX solo con hechos verificados, con las competencias que pide la oferta primero y las experiencias más afines arriba; las palabras clave no acreditadas se listan, nunca se agregan.
- ✅ **5.3 Respuestas y cartas:** carta por plantilla con título, formación, competencias, experiencia y proyecto afín; preguntas típicas respondidas desde el perfil y las no respaldadas (renta, motivación, requisitos excluyentes) marcadas como pendientes (RF-006).
- ✅ **5.4 Validación factual:** detecta tecnologías no verificadas, años de experiencia, certificaciones y organizaciones que no están en el perfil; se repite al editar.
- ✅ **5.5 Bandeja de revisión:** pestaña **Bandeja** para editar, descargar CV y carta, regenerar, aprobar o descartar. No se aprueba con errores o preguntas pendientes, y aprobar no envía nada (migración 0010).

**Criterio para cerrar la fase:** preparar un paquete de postulación revisable sin enviarlo automáticamente.

**Cierre (2026-11-29):** paquetes preparados para ofertas reales, tanto aptas como por revisar; la validación bloquea afirmaciones inventadas y las ofertas con excluyentes requieren confirmación explícita.

### **Fase 6 — Integraciones y envío asistido** — ✅ Lista (ATS piloto + envío asistido)

- ✅ **6.1 Plataforma piloto:** ninguna plataforma real autoriza postular por API con credenciales de candidato (Greenhouse, Lever y Ashby exigen claves del empleador; Get on Board y LinkedIn no ofrecen API de postulación). Se usa un **ATS piloto controlado** (`pilot-ats`, red interna, sin internet) con API de formulario, postulación, consulta por clave de idempotencia y comprobante; incluye avisos con falla transitoria y respuesta perdida. Para las ofertas reales, **envío asistido** en el formulario del propio empleador.
- ✅ **6.2 Adaptador de envío:** el esquema del formulario se valida y acota (contenido no confiable); cada campo se llena solo desde el perfil o respuestas aprobadas, con validación de obligatorios, largo, correo, teléfono, URL https y opciones. Los consentimientos nunca se marcan solos. Las preguntas sin respuesta vuelven al paquete como pendientes.
- ✅ **6.3 Documentos:** CV y carta se congelan al crear el envío (SHA-256); antes de cada intento se verifica que no cambiaron, que el CV es tuyo y que la carta menciona la empresa o el cargo. Solo se envía un paquete cuyo contenido coincide con la huella registrada al aprobarlo.
- ✅ **6.4 Confirmación verificable:** el comprobante del piloto se vuelve a consultar y se comparan clave, aviso y huellas de los adjuntos; el envío asistido exige texto, captura o PDF de la confirmación. Sin comprobante no hay estado «confirmado» (restricción en la base de datos). Historial de estados append-only (`submission_events`).
- ✅ **6.5 Duplicados y reintentos:** un envío vivo por oferta (índice único parcial), bloqueo por duplicados entre fuentes y por el registro manual; misma clave de idempotencia en cada intento; reintentos con espera exponencial (máx. 3); un resultado incierto se consulta antes de reintentar; un intento interrumpido por caída se recupera cada minuto. El límite diario (RF-008) cuenta confirmadas y en curso.

**Criterio para cerrar la fase:** completar un flujo autorizado en una plataforma piloto y guardar su comprobante. No evadir CAPTCHA ni controles del portal.

**Cierre (2026-11-29):** tres envíos confirmados en el ATS piloto con comprobante verificado: flujo normal, falla transitoria reintentada con la misma clave (2 intentos) y respuesta perdida conciliada sin reenviar (1 intento). Canal asistido probado contra la base de datos real (en transacción revertida). 61 tests (migración 0013).

### **Fase 7 — Políticas y autonomía controlada** — ✅ Lista

- ✅ **7.1 Reglas de autorización:** política versionada (`autonomy_policies`, solo inserción) con puntaje y decisión mínimos, perfiles, seniority, modalidades, países y ciudades, renta mínima con moneda y tratamiento de renta no informada, empresas y palabras excluidas, vigencia, duplicados y canal. Modos manual, supervisado y autónomo; el autónomo exige confirmación explícita y solo actúa por canales con envío autorizado (hoy, el ATS piloto).
- ✅ **7.2 Aprobación humana:** se pide tu decisión si falta un dato de la oferta, la carta tiene errores de validación, una pregunta no tiene respuesta aprobada o el formulario pide un consentimiento que no está en tu lista de consentimientos permanentes (coincidencia exacta del texto). Cola **Requiere tu decisión** en el panel.
- ✅ **7.3 Límites:** máximo diario (bajo el tope global), por hora, minutos entre envíos, días y ventana horaria; un envío como máximo por pasada (cada 10 minutos).
- ✅ **7.4 Auditoría:** cada evaluación queda en `policy_decisions` (solo inserción) con todas las reglas, el resultado, el modo y la versión de la política; el envío guarda la decisión que lo autorizó. Se suman el historial de envíos, el de postulaciones y la auditoría HTTP.
- ✅ **7.5 Recuperación y parada:** parada de emergencia que bloquea todo envío (manual, automático y reintentos) hasta reanudarla; se activa sola tras N fallos seguidos o ante un error inesperado. Los intentos interrumpidos se concilian al reiniciar.

**Criterio para cerrar la fase:** el sistema solo envía dentro de las reglas configuradas y deja trazabilidad de cada decisión.

**Cierre (2026-11-30):** prueba de aceptación en modo autónomo: la política aprobó y envió por sí sola la oferta del ATS piloto (comprobante verificado, consentimiento permanente registrado, decisión vinculada al envío) y derivó a tu cola la oferta real por no existir canal automático. La política quedó restaurada a modo manual. 89 tests (migración 0015).

### **Fase 8 — Dashboard, seguimiento y reportes** — ✅ Lista

- ✅ **8.1 Acceso seguro** al panel local (token canjeado por cookie HttpOnly, CSP, auditoría).
- ✅ **8.2 Gestión visual** de perfil, CV, ofertas, postulaciones (estado editable con historial), envíos, correo y autonomía; pestaña **Resumen** como pantalla inicial.
- ✅ **8.3 Bandeja de aprobación** para ofertas y documentos preparados, más la cola **Requiere tu decisión** de la política.
- ✅ **8.4 Seguimiento** de respuestas, entrevistas y estados (incluye sugerencias de seguimiento para postulaciones sin respuesta tras `FOLLOWUP_DAYS`): integración con Gmail (RF-009) implementada — OAuth 2.0 con PKCE y permiso `gmail.readonly`, refresh token cifrado (AES-256-GCM), consulta cada 5 minutos, clasificación local (recibida, entrevista, prueba técnica, solicitud de información, rechazo, oferta, seguimiento), vinculación solo con evidencia de empresa y cargo o código de comprobante, estados que solo avanzan, historial append-only (`application_events`, migración 0014) y confirmación de envíos asistidos con el correo de la empresa. De los correos ajenos solo se guarda el identificador. **Verificado con una cuenta real (2026-11-30):** se ajustó el filtro para descartar boletines y correos sin contexto de selección.
- ✅ **8.5 Reporte diario por correo:** reporte HTML + texto con postulaciones del día, cambios de estado, correos detectados y alertas, ofertas aptas nuevas, pendientes, indicadores y estado del sistema; texto externo escapado y enlaces solo https; registro de cada intento (`report_runs`, migración 0016) sin repetir el envío programado; vista previa y `.eml` sin canal configurado. Dos canales: SMTP o Gmail con un permiso aparte de solo envío (`gmail.send`, limitado a `REPORT_TO`); la recepción se verifica sola con el permiso de lectura (id de Gmail + etiqueta INBOX, o `Message-ID` con SMTP; migración 0017). Los reportes propios se reconocen por la cabecera `X-AI-Job-Hunter` y nunca se procesan como correos de postulaciones.
- ✅ **8.6 Métricas:** embudo (vigentes → aptas → preparadas → enviadas → con respuesta → entrevista/prueba → oferta), tasas de respuesta y de entrevista, mediana de días hasta la respuesta, actividad semanal, desglose por fuente y perfil, pendientes y salud de los procesos; el sandbox se excluye por defecto.

**Criterio para cerrar la fase:** operar el flujo habitual desde el panel y recibir reportes correctos.

**Cierre (2026-11-30):** reporte enviado por Gmail (permiso de solo envío) y recepción verificada automáticamente en la bandeja de entrada; se detectó y corrigió que Gmail reemplaza el `Message-ID` al enviar por API. Seguimiento verificado con una cuenta real (filtro de boletines y correos sin contexto de selección). 107 tests (migraciones 0016–0017).

### **Fase 9 — Seguridad, privacidad y recuperación** — ✅ Lista

- ✅ **9.1 Protección inicial:** token de API, secretos locales, puertos limitados a localhost y controles de contenedor.
- ✅ **9.2 Privacidad de CV:** almacenamiento local y extracción sin enviar el documento a servicios externos.
- ✅ **9.3 Copias cifradas:** `Backup-Local.ps1` / `Restore-Local.ps1` (AES-256 + HMAC-SHA256, PBKDF2 600k, manifiesto SHA-256, retención 14). Restauración comprobada en un PostgreSQL temporal (`-VerifyOnly`) y detección de manipulación verificada.
- 🟡 **9.4 Revisión de seguridad (2026-11-29):** sesiones del lado del servidor revocables, límite de intentos de login, CSRF por origen, CSP y cabeceras, XML sin DTD, URLs externas validadas, TLS verificado en SMTP, CV procesados fuera del hilo principal, auditoría solo de anexado (migración 0011) y 30 tests automatizados (`Test-Local.ps1`). Completado el 2026-11-30: rol `jobhunter_app` sin privilegios de esquema (servicio `migrate` con la clave del dueño; historial y auditoría de solo inserción también por permisos; límites de conexiones y tiempos) y auditoría de dependencias Python, npm e imágenes con Trivy (`Audit-Dependencies.ps1`; se corrigieron vulnerabilidades del sistema base aplicando parches al construir).
- ✅ **9.5 Operación segura:** tareas de Windows opcionales (respaldo diario verificado y simulacro semanal; no hay tarea de inicio, ver 10.5); `Update-Local.ps1` con respaldo previo, tests y reversión automática (ejecutado); recuperación ante caídas de la base y la API comprobada sin pérdida de datos el 2026-11-30, con la política de reinicio anterior (hoy Compose usa `restart: "no"`: tras una caída se revisa el estado y se ejecuta `Start-Local.ps1`, ver [recuperacion.md](docs/operaciones/recuperacion.md)); rotación de secretos (`Rotate-Secrets.ps1`, probada); privacidad: retención automática, inventario y exportación de datos; estado de respaldos en el panel y el reporte (`backup_runs`, migración 0018).

**Criterio para cerrar la fase:** restaurar una copia de respaldo y documentar un procedimiento de recuperación comprobado.

**Cierre (2026-11-30):** simulacro de recuperación completa en un entorno aislado (base + archivos + migraciones + rol + API: 11/11 documentos presentes) y procedimiento documentado en [docs/operaciones/recuperacion.md](docs/operaciones/recuperacion.md). 117 tests.

### **Fase 10 — Validación y puesta en servicio** — ✅ Lista (10.5 descartada por alcance)

- ✅ **10.1 Verificación automatizada:** 121 tests en `Test-Local.ps1` (unidades, integración contra la API en uso, privilegios de la base y flujo del piloto) más la aceptación en un entorno aislado.
- ✅ **10.2 Prueba de aceptación** (`Test-Acceptance.ps1`, entorno `ajh-accept` con datos controlados): CV en dos perfiles → extracción → búsqueda → evaluación → paquete → envío con consentimiento y comprobante → reintento → correo de la empresa que cambia el estado → política autónoma → parada de emergencia → métricas y reporte → privacidad y auditoría: 10/10. Corrigió cuatro fallas reales: el primer CV no creaba el perfil; la detección de tecnologías dependía de Get on Board; las respuestas libres a preguntas de opción múltiple bloqueaban el envío sin salida; las respuestas estándar no servían para preguntas con el nombre de la empresa (`{empresa}`). Pendiente: tu revisión del panel.
- ✅ **10.3 Medición de límites** ([docs/operaciones/limites.md](docs/operaciones/limites.md)): 5.000 ofertas evaluadas en 7–9 s; listar ofertas pasó de 2,3 s a 0,07 s (filtro, orden y paginación en SQL); 500 correos en 1 s; OCR ≈1 s por página; límites de tamaño rechazados con 413.
- ✅ **10.4 Guía de instalación, uso y solución de problemas** actualizada (README y `docs/operaciones/`).
- ⛔ **10.5 Inicio automático al encender el equipo** y parada efectiva cuando Windows se apaga — **Descartada (2026-11-30) por decisión de alcance.** El sistema se inicia manualmente con `Start-Local.ps1`; no se implementan el inicio de Docker Desktop con Windows, las pruebas de reinicio ni mecanismos adicionales de apagado. Se conservan los scripts de inicio manual: la persona abre Docker Desktop y ejecuta `Start-Local.ps1`. `Register-Tasks.ps1` no crea ninguna tarea de inicio al iniciar sesión ni recomienda que Docker Desktop arranque con Windows.
- ✅ **10.6 Habilitación gradual:** `DISCOVERY_SOURCES` por fuente, pausa por empresa, modos de política y estado de cada fuente o función en [docs/operaciones/habilitacion.md](docs/operaciones/habilitacion.md).

**Criterio para cerrar la fase:** ejecutar localmente el flujo aprobado, documentar sus límites y confirmar que no opera cuando el equipo está apagado.

---
# **10. Dashboard: diseño funcional**

El dashboard será el centro de control de AI Job Hunter.

Propongo estas secciones:

| Sección        | Funcionalidad               |
| -------------- | --------------------------- |
| Overview       | Resumen de actividad        |
| Job Discovery  | Ofertas encontradas         |
| Compatibility  | Ranking de ofertas          |
| Applications   | Postulaciones enviadas      |
| My Profile     | Perfil profesional          |
| CV Manager     | Gestión de documentos       |
| Agent Activity | Actividad de los agentes    |
| Analytics      | Estadísticas y conversiones |
| Settings       | Configuración y reglas      |

También incorporaría un indicador de actividad:

-

  Running

  &#x20;El agente está trabajando.

-

  Waiting

  &#x20;Esperando una condición externa.

-

  Error

  &#x20;Se produjo un error.

-

  Completed

  &#x20;Tarea finalizada.

# **11. Criterios para considerar terminado el MVP**

No consideraría terminado el proyecto simplemente porque los agentes respondan correctamente.

Necesitamos pruebas funcionales.

| Prueba                 | Resultado esperado                    |
| ---------------------- | ------------------------------------- |
| Detectar una oferta    | Extraer cargo, empresa y requisitos   |
| Detectar duplicados    | No procesar dos veces la misma oferta |
| Evaluar compatibilidad | Identificar fortalezas y brechas      |
| Seleccionar CV         | Escoger el perfil correcto            |
| Generar respuestas     | No inventar experiencia               |
| Completar formulario   | Rellenar campos correctamente         |
| Enviar postulación     | Registrar confirmación verificable    |
| Recuperar errores      | Reanudar tareas interrumpidas         |
| Detectar restricciones | No postular si no existe elegibilidad |
| Registrar actividad    | Mantener auditoría completa           |

Además, mediría cuatro indicadores:

- Porcentaje de ofertas relevantes.
- Porcentaje de postulaciones completadas correctamente.
- Tasa de entrevistas obtenidas.
- Tiempo ahorrado en búsqueda y postulación.

El objetivo no es maximizar el número de postulaciones, sino mejorar la calidad de las oportunidades a las que accedes.

# **12. Mi recomendación definitiva**

Hay tres decisiones adicionales que tomaría desde el principio:

**Primero: arquitectura modular, no microservicios.** Aunque utilizaremos agentes independientes, inicialmente todos vivirán dentro de una aplicación backend modular. Separarlos en múltiples servicios agregaría complejidad operativa sin aportar demasiado valor.

**Segundo: automatización progresiva.** Comenzaría con dos o tres plataformas que permitan una integración fiable. Después incorporaría más conectores. Intentar integrar diez portales simultáneamente sería una mala decisión de ingeniería.

**Tercero: el sistema debe ser capaz de justificar cada postulación.** Cada vez que envíe un CV, tendrá que guardar qué oferta evaluó, qué requisitos encontró, qué versión del CV utilizó y por qué tomó esa decisión.

He dejado congeladas las decisiones iniciales de AI Job Hunter. A partir de ahora las utilizaré como referencia para las siguientes etapas de desarrollo, salvo que decidamos modificarlas.

La especificación tendrá un enfoque de ingeniería de software: requisitos funcionales y no funcionales, arquitectura modular, contratos entre componentes, modelo relacional, políticas de autonomía y backlog priorizado.

Hay una decisión técnica que ajustaré respecto del diseño preliminar: para respetar un presupuesto de IA bajo (referencia de diseño: USD 10 mensuales, configurable), **no incorporaremos Redis en el MVP**. Utilizaremos PostgreSQL para persistencia y gestión de tareas, APScheduler para planificación y embeddings locales cuando sea conveniente. Redis podrá incorporarse posteriormente si las métricas justifican su necesidad.

También distinguiré entre autonomía operativa y acciones que requieren autorización personal. El sistema podrá enviar postulaciones ordinarias que cumplan las reglas predefinidas, pero no podrá inventar información, aceptar declaraciones legales en tu nombre ni evadir mecanismos de seguridad de las plataformas.

Especificación inicial congelada

SRS v1.0

# AI Job Hunter

## Software Requirements Specification (SRS)

**Versión:** 1.0.0\
**Estado:** Baseline inicial aprobada\
**Tipo de producto:** Plataforma local multiagente de búsqueda y postulación laboral\
**Modalidad:** Local-first\
**Idioma del sistema:** Español e inglés\
**Presupuesto objetivo de IA:** configurable (referencia de diseño: USD 10 mensuales)\
**Límite de postulaciones:** 10 diarias

---

# 1. Introducción

## 1.1. Propósito

AI Job Hunter es una plataforma de automatización inteligente diseñada para gestionar el proceso de búsqueda y postulación laboral de un candidato.

El sistema utilizará agentes de Inteligencia Artificial para identificar oportunidades laborales, evaluar compatibilidad profesional, generar documentos personalizados, completar formularios y ejecutar postulaciones automáticamente cuando se cumplan las políticas establecidas.

Su objetivo principal es reducir el trabajo manual asociado a la búsqueda de empleo y aumentar la calidad y relevancia de las postulaciones.

## 1.2. Objetivos generales

- Automatizar la búsqueda internacional de oportunidades laborales.
- Evaluar la compatibilidad entre ofertas y perfil profesional.
- Gestionar múltiples versiones de CV.
- Generar respuestas personalizadas para formularios.
- Ejecutar postulaciones automáticamente.
- Registrar y monitorear los procesos de selección.
- Integrar Gmail para el seguimiento de comunicaciones.
- Proporcionar estadísticas sobre el rendimiento de la búsqueda laboral.

## 1.3. Alcance

El sistema estará orientado inicialmente a oportunidades profesionales en:

- Desarrollo de software.
- Ingeniería de datos.
- Analítica de datos.
- Ciencia de datos.
- Inteligencia Artificial.
- Ingeniería de IA.
- Desarrollo Fullstack.
- Automatización de procesos tecnológicos.

La búsqueda será internacional, priorizando oportunidades remotas accesibles desde el país del candidato, sin excluir otras modalidades compatibles. Esta versión está orientada a Chile: fuentes chilenas, zona horaria por defecto y filtro de ofertas accesibles desde Chile.

## 1.4. Exclusiones del MVP

Quedan fuera de la primera versión:

- Aplicación móvil nativa.
- Servicio SaaS multiusuario.
- Publicación automática de contenido en redes sociales.
- Negociación salarial automatizada.
- Firma de contratos.
- Aceptación automática de ofertas laborales.
- Evasión de CAPTCHA, MFA o restricciones de plataformas.
- Automatización de entrevistas en tiempo real.

---

# 2. Parámetros de configuración congelados

| Parámetro               | Configuración                |
| ----------------------- | ---------------------------- |
| Nombre                  | AI Job Hunter                |
| Ejecución               | Local                        |
| Autonomía               | Autónoma bajo políticas      |
| Alcance geográfico      | Worldwide                    |
| Prioridad geográfica    | Configurable (esta versión: remoto accesible desde Chile) |
| Idiomas                 | Español e inglés             |
| Presupuesto API         | Configurable (referencia: USD 10 mensuales) |
| Límite de postulaciones | 10 diarias                   |
| Pretensión salarial     | Configurable por el candidato (renta mínima opcional) |
| Correo                  | Gmail                        |
| LLM principal           | Anthropic API                |
| Orquestación            | LangGraph                    |
| Automatización web      | Playwright                   |
| Backend                 | Python + FastAPI             |
| Frontend                | React + TypeScript           |
| Persistencia            | PostgreSQL + pgvector        |
| Infraestructura         | Docker Compose               |

### 2.1. Política presupuestaria

El presupuesto mensual configurado (referencia de diseño: USD 10) será un objetivo máximo de gasto para las llamadas de IA, no una garantía de que cualquier volumen de trabajo pueda completarse dentro de ese monto.

El sistema deberá:

- Controlar el consumo de tokens.
- Registrar el costo estimado por operación.
- Reutilizar resultados almacenados.
- Evitar llamadas redundantes.
- Priorizar modelos económicos.
- Utilizar procesamiento local cuando resulte viable.
- Detener las operaciones de IA cuando se alcance el presupuesto configurado.

La arquitectura deberá permitir incorporar otros proveedores de modelos sin modificar los agentes.

---

# 3. Usuarios y actores del sistema

## 3.1. Usuario principal: candidato

Responsabilidades:

- Configurar su perfil profesional.
- Proporcionar información verificable.
- Establecer preferencias laborales.
- Configurar restricciones.
- Consultar postulaciones.
- Supervisar el funcionamiento del sistema.
- Autorizar acciones que requieran consentimiento personal.

## 3.2. AI Job Hunter

Sistema autónomo responsable de:

- Buscar oportunidades.
- Analizar ofertas.
- Evaluar compatibilidad.
- Generar documentos.
- Completar postulaciones.
- Enviar solicitudes permitidas.
- Registrar resultados.
- Monitorear comunicaciones.

## 3.3. Plataformas externas

Sistemas que proporcionan ofertas laborales o reciben postulaciones.

Ejemplos:

- LinkedIn.
- Indeed.
- Get on Board.
- Wellfound.
- Remote OK.
- We Work Remotely.
- Greenhouse.
- Lever.
- Ashby.
- Workday.
- SmartRecruiters.
- ChileTrabajos.
- Laborum.

La disponibilidad de integración dependerá de las APIs, interfaces públicas, permisos y condiciones de uso de cada proveedor.

## 3.4. Gmail

Sistema externo encargado de proporcionar comunicaciones relacionadas con:

- Confirmaciones de postulaciones.
- Invitaciones a entrevistas.
- Rechazos.
- Solicitudes de información.
- Seguimientos de procesos.

---

# 4. Requisitos funcionales

## RF-001. Gestión del perfil profesional

El sistema deberá permitir registrar y mantener un perfil profesional estructurado.

Información requerida:

- Datos personales y profesionales.
- Formación académica.
- Experiencia laboral.
- Proyectos.
- Competencias técnicas.
- Certificaciones.
- Idiomas.
- Disponibilidad.
- Preferencias laborales.
- Expectativas salariales.

Cada dato relevante deberá incluir su procedencia y estado de verificación.

## RF-002. Gestión documental

El sistema deberá permitir:

- Cargar documentos PDF y DOCX.
- Registrar diferentes versiones de CV.
- Clasificar CV por especialidad.
- Gestionar documentos en español e inglés.
- Generar versiones personalizadas.
- Mantener versiones originales.
- Registrar qué documento se utilizó en cada postulación.

Perfiles iniciales:

1. Software Developer.
2. Data Analyst / Data Scientist.
3. AI Engineer.

## RF-003. Descubrimiento de ofertas

El Job Discovery Agent deberá:

- Buscar ofertas en fuentes configuradas.
- Extraer información de las publicaciones.
- Identificar cargo, empresa y ubicación.
- Extraer requisitos técnicos.
- Identificar modalidad laboral.
- Detectar requisitos de idioma.
- Identificar restricciones geográficas.
- Registrar remuneraciones cuando estén disponibles.
- Detectar ofertas duplicadas.

## RF-004. Evaluación de compatibilidad

El Job Analyzer Agent deberá evaluar cada oferta mediante un sistema ponderado.

Ponderaciones iniciales:

| Dimensión               | Peso |
| ----------------------- | ---- |
| Competencias técnicas   | 30%  |
| Experiencia profesional | 25%  |
| Formación académica     | 15%  |
| Responsabilidades       | 15%  |
| Idioma                  | 5%   |
| Condiciones laborales   | 10%  |

El sistema deberá identificar requisitos excluyentes independientemente de la puntuación obtenida.

La puntuación mínima inicial será 85/100.

Una oferta con requisitos excluyentes incumplidos no podrá aprobarse automáticamente.

## RF-005. Generación de documentos

El CV Generator Agent deberá:

- Seleccionar el CV más apropiado.
- Adaptar palabras clave.
- Reorganizar contenido relevante.
- Generar documentos en español e inglés.
- Generar cartas de presentación.
- Mantener la veracidad de los antecedentes.
- Evitar incorporar competencias no acreditadas.

## RF-006. Generación de respuestas

El sistema deberá responder preguntas de postulación utilizando exclusivamente información respaldada por el perfil profesional.

Si no dispone de información suficiente, deberá marcar la pregunta como pendiente.

No podrá inventar:

- Años de experiencia.
- Certificaciones.
- Conocimientos técnicos.
- Nivel de idioma.
- Experiencias laborales.
- Autorizaciones migratorias.
- Expectativas salariales declaradas.

## RF-007. Automatización de postulaciones

El Application Agent deberá:

1. Acceder a una plataforma compatible.
2. Identificar el formulario.
3. Extraer los campos obligatorios.
4. Completar información.
5. Adjuntar documentos.
6. Validar las respuestas.
7. Comprobar las políticas de autorización.
8. Enviar la postulación cuando corresponda.
9. Verificar la confirmación.
10. Registrar el resultado.

No deberá declarar una postulación como enviada si no existe evidencia de confirmación.

## RF-008. Control de postulaciones

El sistema deberá respetar un máximo de 10 postulaciones diarias.

Deberá implementar:

- Control de duplicados.
- Registro de intentos.
- Registro de postulaciones exitosas.
- Gestión de errores.
- Reintentos controlados.
- Identificación de envíos inciertos.

Si una operación falla después de hacer clic en enviar y no se puede confirmar su resultado, el sistema deberá consultar el estado antes de volver a intentarlo.

## RF-009. Integración con Gmail

El sistema deberá integrar Gmail mediante OAuth 2.0.

Funciones iniciales:

- Leer correos relacionados con procesos laborales.
- Identificar remitentes y empresas.
- Detectar confirmaciones.
- Detectar entrevistas.
- Detectar rechazos.
- Asociar comunicaciones a postulaciones.
- Actualizar estados de procesos.

El acceso inicial será de lectura. Los envíos de correo o respuestas automáticas requerirán una autorización adicional.

## RF-010. Seguimiento de procesos

El Follow-up Agent deberá gestionar los siguientes estados:

- Discovered.
- Evaluated.
- Rejected.
- Eligible.
- Prepared.
- Submitted.
- Confirmation Pending.
- In Review.
- Interview.
- Rejected by Company.
- Offer Received.
- Withdrawn.

## RF-011. Dashboard

El sistema deberá proporcionar:

- Resumen de ofertas.
- Ofertas compatibles.
- Postulaciones enviadas.
- Postulaciones pendientes.
- Entrevistas.
- Estados de los agentes.
- Costos de IA.
- Estadísticas.
- Historial de actividad.

## RF-012. Auditoría

Toda acción relevante deberá registrar:

- Fecha y hora.
- Agente responsable.
- Oferta relacionada.
- Acción ejecutada.
- Datos utilizados.
- Resultado.
- Errores.
- Evidencia disponible.

---

# 5. Requisitos no funcionales

| ID      | Requisito            | Descripción                                  |
| ------- | -------------------- | -------------------------------------------- |
| RNF-001 | Seguridad            | Proteger información personal y credenciales |
| RNF-002 | Privacidad           | Mantener los datos localmente                |
| RNF-003 | Disponibilidad       | Recuperar tareas tras interrupciones         |
| RNF-004 | Escalabilidad        | Permitir incorporar nuevos conectores        |
| RNF-005 | Mantenibilidad       | Mantener arquitectura modular                |
| RNF-006 | Usabilidad           | Dashboard intuitivo                          |
| RNF-007 | Trazabilidad         | Registrar acciones de agentes                |
| RNF-008 | Internacionalización | Soporte español e inglés                     |
| RNF-009 | Rendimiento          | Procesamiento asíncrono                      |
| RNF-010 | Compatibilidad       | Ejecución mediante Docker                    |
| RNF-011 | Presupuesto          | Controlar consumo de APIs                    |
| RNF-012 | Integridad           | Evitar postulaciones duplicadas              |

## 5.1. Seguridad

- Credenciales almacenadas fuera del repositorio.
- Variables sensibles protegidas.
- Tokens OAuth cifrados.
- Dashboard protegido mediante autenticación local.
- Separación entre permisos de lectura y escritura.
- Registro de operaciones.
- Protección frente a instrucciones maliciosas en contenido externo.
- Backups periódicos.

## 5.2. Recuperación

El sistema deberá poder:

- Detectar ejecuciones interrumpidas.
- Recuperar tareas pendientes.
- Evitar repetir acciones no idempotentes.
- Registrar errores.
- Reanudar operaciones seguras.

## 5.3. Restricciones de ejecución

El sistema dependerá de:

- Computador encendido.
- Conexión a Internet.
- APIs externas disponibles.
- Plataformas laborales accesibles.
- Credenciales válidas.

No se garantiza disponibilidad continua cuando el computador esté apagado.

---

# 6. Arquitectura de software

## 6.1. Estilo arquitectónico

Se utilizará una arquitectura modular monolítica con orquestación multiagente.

La aplicación tendrá módulos independientes, pero inicialmente se ejecutarán dentro de una misma solución backend.

Ventajas:

- Menor complejidad operativa.
- Menor consumo de recursos.
- Facilidad de desarrollo individual.
- Menor costo de mantenimiento.
- Posibilidad de separar servicios posteriormente.

## 6.2. Capas arquitectónicas

### Presentación

Tecnologías:

- React.
- TypeScript.
- Vite.
- Tailwind CSS.

Responsabilidades:

- Dashboard.
- Configuración.
- Gestión de perfil.
- Visualización de ofertas.
- Métricas.
- Supervisión de agentes.

### Aplicación

Tecnologías:

- Python.
- FastAPI.

Responsabilidades:

- API REST.
- Autenticación.
- Validación.
- Servicios de aplicación.
- Coordinación de operaciones.

### Orquestación

Tecnología:

- LangGraph.

Responsabilidades:

- Administrar estados.
- Coordinar agentes.
- Controlar transiciones.
- Gestionar errores.
- Ejecutar políticas.
- Recuperar procesos.

### Dominio

Responsabilidades:

- Perfil profesional.
- Reglas de compatibilidad.
- Elegibilidad.
- Políticas de autonomía.
- Gestión de postulaciones.
- Validaciones.

### Infraestructura

Tecnologías:

- PostgreSQL.
- pgvector.
- Playwright.
- APScheduler.
- Docker Compose.
- Gmail API.

Responsabilidades:

- Persistencia.
- Navegación.
- Programación de tareas.
- Integraciones.
- Almacenamiento documental.

---

# 7. Arquitectura de agentes

## 7.1. Job Discovery Agent

Entrada:

- Fuentes configuradas.
- Palabras clave.
- Países.
- Modalidad laboral.

Proceso:

- Buscar publicaciones.
- Extraer datos.
- Normalizar ofertas.
- Detectar duplicados.

Salida:

- Ofertas estructuradas.

## 7.2. Job Analyzer Agent

Entrada:

- Oferta estructurada.
- Perfil profesional.

Proceso:

- Identificar requisitos.
- Comparar competencias.
- Evaluar experiencia.
- Detectar restricciones.
- Calcular puntuación.

Salida:

- Evaluación de compatibilidad.

## 7.3. Profile Manager Agent

Entrada:

- Información profesional.
- Documentos.
- Evidencias.

Proceso:

- Estructurar información.
- Mantener antecedentes.
- Verificar procedencia.
- Recuperar información relevante.

Salida:

- Perfil profesional validado.

## 7.4. CV Generator Agent

Entrada:

- Oferta.
- Perfil profesional.
- Plantillas.

Proceso:

- Seleccionar CV.
- Adaptar contenido.
- Traducir cuando corresponda.
- Generar documentos.

Salida:

- CV personalizado.
- Carta de presentación.
- Metadatos de generación.

## 7.5. Application Agent

Entrada:

- Oferta aprobada.
- Documentos.
- Respuestas.
- Políticas.

Proceso:

- Navegar.
- Completar formulario.
- Validar campos.
- Ejecutar envío autorizado.
- Verificar confirmación.

Salida:

- Resultado de postulación.

## 7.6. Follow-up Agent

Entrada:

- Postulaciones.
- Correos Gmail.

Proceso:

- Clasificar comunicaciones.
- Asociar mensajes.
- Detectar eventos.
- Actualizar estados.

Salida:

- Historial actualizado.
- Notificaciones.

## 7.7. Orquestador central

LangGraph administrará el siguiente flujo:

Discovery → Normalization → Analysis → Eligibility → CV Generation → Application Preparation → Policy Validation → Submission → Verification → Follow-up.

Las decisiones de autorización deberán implementarse mediante código determinista, no exclusivamente mediante instrucciones al LLM.

---

# 8. Arquitectura de módulos

| Módulo         | Responsabilidad              |
| -------------- | ---------------------------- |
| `core`         | Configuración y dependencias |
| `api`          | Endpoints REST               |
| `agents`       | Agentes especializados       |
| `orchestrator` | Coordinación LangGraph       |
| `workflows`    | Flujos de trabajo            |
| `domain`       | Entidades y reglas           |
| `policies`     | Reglas de autonomía          |
| `services`     | Lógica de aplicación         |
| `repositories` | Acceso a datos               |
| `models`       | Modelos SQLAlchemy           |
| `schemas`      | Validaciones Pydantic        |
| `connectors`   | Integraciones externas       |
| `browser`      | Automatización Playwright    |
| `documents`    | Generación de documentos     |
| `integrations` | Gmail y proveedores IA       |
| `scheduler`    | Programación de tareas       |
| `monitoring`   | Métricas y auditoría         |

## 8.1. Contratos entre módulos

Los agentes no deberán acceder directamente a tablas de base de datos ni ejecutar acciones arbitrarias.

Utilizarán servicios y herramientas definidos.

Ejemplo conceptual:

`JobAnalyzer.evaluate(job_id, candidate_profile_id)`

Resultado:

- `score`
- `requirements`
- `missing_requirements`
- `eligibility`
- `recommendation`
- `explanation`

El resultado deberá ser estructurado y validado mediante Pydantic.

---

# 9. Modelo de datos

Motor: PostgreSQL 17+.

Extensión: pgvector.

## 9.1. Entidades principales

### candidate_profiles

- id: UUID.
- full_name: VARCHAR.
- professional_title: VARCHAR.
- professional_summary: TEXT.
- location_country: VARCHAR.
- preferred_languages: JSONB.
- salary_preferences: JSONB.
- availability: VARCHAR.
- created_at: TIMESTAMP.
- updated_at: TIMESTAMP.

### experiences

- id: UUID.
- candidate_id: UUID.
- company: VARCHAR.
- position: VARCHAR.
- description: TEXT.
- start_date: DATE.
- end_date: DATE.
- evidence_status: VARCHAR.

### skills

- id: UUID.
- candidate_id: UUID.
- name: VARCHAR.
- category: VARCHAR.
- proficiency: VARCHAR.
- evidence_status: VARCHAR.

### projects

- id: UUID.
- candidate_id: UUID.
- name: VARCHAR.
- description: TEXT.
- technologies: JSONB.
- repository_url: TEXT.
- evidence_status: VARCHAR.

### certifications

- id: UUID.
- candidate_id: UUID.
- name: VARCHAR.
- institution: VARCHAR.
- issue_date: DATE.
- credential_url: TEXT.

### cv_versions

- id: UUID.
- candidate_id: UUID.
- profile_type: VARCHAR.
- language: VARCHAR.
- version: VARCHAR.
- file_path: TEXT.
- checksum: VARCHAR.
- created_at: TIMESTAMP.

### job_sources

- id: UUID.
- name: VARCHAR.
- base_url: TEXT.
- connector_type: VARCHAR.
- enabled: BOOLEAN.
- configuration: JSONB.

### job_offers

- id: UUID.
- source_id: UUID.
- external_id: VARCHAR.
- title: VARCHAR.
- company: VARCHAR.
- description: TEXT.
- location: VARCHAR.
- country: VARCHAR.
- remote_type: VARCHAR.
- salary_min: NUMERIC.
- salary_max: NUMERIC.
- salary_currency: VARCHAR.
- employment_type: VARCHAR.
- application_url: TEXT.
- published_at: TIMESTAMP.
- discovered_at: TIMESTAMP.
- content_hash: VARCHAR.
- status: VARCHAR.

### job_requirements

- id: UUID.
- job_id: UUID.
- requirement: TEXT.
- category: VARCHAR.
- mandatory: BOOLEAN.
- normalized_skill: VARCHAR.

### job_evaluations

- id: UUID.
- job_id: UUID.
- candidate_id: UUID.
- score: NUMERIC.
- technical_score: NUMERIC.
- experience_score: NUMERIC.
- education_score: NUMERIC.
- responsibility_score: NUMERIC.
- language_score: NUMERIC.
- conditions_score: NUMERIC.
- eligibility_status: VARCHAR.
- explanation: JSONB.
- created_at: TIMESTAMP.

### applications

- id: UUID.
- job_id: UUID.
- candidate_id: UUID.
- cv_version_id: UUID.
- status: VARCHAR.
- submitted_at: TIMESTAMP.
- confirmation_reference: TEXT.
- application_url: TEXT.
- result_details: JSONB.

### application_answers

- id: UUID.
- application_id: UUID.
- question: TEXT.
- answer: TEXT.
- evidence_reference: JSONB.
- validation_status: VARCHAR.

### application_documents

- id: UUID.
- application_id: UUID.
- document_type: VARCHAR.
- file_path: TEXT.
- checksum: VARCHAR.

### agent_executions

- id: UUID.
- agent_name: VARCHAR.
- workflow_id: UUID.
- status: VARCHAR.
- input_data: JSONB.
- output_data: JSONB.
- token_usage: JSONB.
- estimated_cost: NUMERIC.
- started_at: TIMESTAMP.
- completed_at: TIMESTAMP.

### audit_logs

- id: UUID.
- actor: VARCHAR.
- action: VARCHAR.
- resource_type: VARCHAR.
- resource_id: UUID.
- details: JSONB.
- created_at: TIMESTAMP.

### notifications

- id: UUID.
- candidate_id: UUID.
- notification_type: VARCHAR.
- title: VARCHAR.
- message: TEXT.
- read_at: TIMESTAMP.
- created_at: TIMESTAMP.

### gmail_messages

- id: UUID.
- gmail_message_id: VARCHAR.
- thread_id: VARCHAR.
- sender: VARCHAR.
- subject: TEXT.
- received_at: TIMESTAMP.
- related_application_id: UUID.
- classification: VARCHAR.

## 9.2. Relaciones principales

- Un candidato tiene múltiples experiencias.
- Un candidato tiene múltiples habilidades.
- Un candidato tiene múltiples proyectos.
- Un candidato tiene múltiples CV.
- Una fuente contiene múltiples ofertas.
- Una oferta contiene múltiples requisitos.
- Una oferta puede tener múltiples evaluaciones.
- Una oferta puede generar como máximo una postulación activa por candidato.
- Una postulación puede contener múltiples respuestas.
- Una postulación puede tener múltiples documentos.
- Una postulación puede estar relacionada con múltiples correos.
- Una ejecución puede generar múltiples registros de auditoría.

## 9.3. Restricciones de integridad

- UUID como identificador principal.
- Claves foráneas.
- Índices por fecha y estado.
- Restricción de duplicidad de postulaciones.
- Identificación de ofertas mediante fuente e identificador externo.
- Registro de versiones de CV.
- Control de concurrencia.
- Historial de transiciones de estado.

## 9.4. Vectorización

La extensión pgvector se utilizará para almacenar embeddings de:

- Descripciones profesionales.
- Experiencias.
- Proyectos.
- Habilidades.
- Requisitos laborales.

Los embeddings podrán generarse localmente para evitar costos recurrentes.

---

# 10. Flujo de trabajo principal

## 10.1. Ciclo de búsqueda

1. Scheduler inicia una búsqueda.
2. Job Discovery consulta fuentes.
3. Las ofertas se normalizan.
4. Se eliminan duplicados.
5. Job Analyzer evalúa compatibilidad.
6. Se comprueban restricciones.
7. Se seleccionan ofertas elegibles.
8. CV Generator prepara documentos.
9. Application Agent completa formularios.
10. Policy Engine valida la operación.
11. Se ejecuta la postulación.
12. Se verifica el resultado.
13. Se registra la operación.
14. Follow-up monitorea comunicaciones.

## 10.2. Estados de ejecución

Cada flujo tendrá estados persistentes:

- PENDING.
- RUNNING.
- WAITING.
- COMPLETED.
- FAILED.
- CANCELLED.

Una ejecución interrumpida deberá poder recuperarse sin duplicar postulaciones.

---

# 11. Motor de políticas y autonomía

## 11.1. Reglas iniciales

| Política                  | Valor                      |
| ------------------------- | -------------------------- |
| Compatibilidad mínima     | 85/100                     |
| Máximo diario             | 10                         |
| Duplicados                | Bloqueados                 |
| Datos no verificados      | Bloqueados                 |
| CV personalizado          | Obligatorio                |
| Idiomas                   | Español e inglés           |
| Salario                   | Renta mínima configurable  |
| Restricciones geográficas | Evaluación obligatoria     |
| CAPTCHA/MFA               | Intervención legítima      |
| Declaraciones legales     | Autorización personal      |
| Envío de correos          | No automático inicialmente |

## 11.2. Requisitos excluyentes

La puntuación no podrá compensar:

- Falta de autorización laboral obligatoria.
- Idioma mínimo no alcanzado.
- Experiencia obligatoria inexistente.
- Certificaciones legalmente requeridas no acreditadas.
- Condiciones incompatibles con la disponibilidad.
- Información personal o legal no verificada.

## 11.3. Control de autonomía

El sistema distinguirá entre:

**Acciones autónomas permitidas**

- Buscar ofertas.
- Analizar requisitos.
- Comparar perfiles.
- Generar documentos.
- Preparar formularios.
- Enviar postulaciones ordinarias previamente autorizadas por políticas.
- Registrar resultados.

**Acciones que requieren intervención personal**

- Declaraciones legales.
- Confirmaciones de identidad.
- Consentimientos específicos.
- Aceptación de contratos.
- Negociación y aceptación salarial.
- Resolución de CAPTCHA y MFA.

---

# 12. Integraciones externas

## 12.1. Proveedor de IA

Principal: Anthropic API.

Se implementará una abstracción de proveedor para permitir cambiar de modelo.

Funciones:

- Análisis de ofertas.
- Extracción de requisitos.
- Generación de respuestas.
- Adaptación de CV.
- Clasificación de correos.

Se utilizarán límites de tokens, caché y control de costos.

## 12.2. Playwright

Se utilizará para automatización web compatible.

Cada conector deberá implementar:

- Detección de formularios.
- Identificación de campos.
- Completar información.
- Adjuntar documentos.
- Validar resultados.
- Capturar evidencias.
- Manejar errores.

## 12.3. Gmail API

Integración mediante OAuth 2.0.

Permisos iniciales mínimos, preferentemente de lectura.

El sistema deberá procesar los correos con protección frente a contenido malicioso y registrar el identificador original del mensaje.

## 12.4. MCP

Se utilizará MCP para exponer herramientas especializadas:

- `search_jobs`
- `get_job_details`
- `evaluate_job`
- `get_candidate_profile`
- `generate_cv`
- `prepare_application`
- `submit_application`
- `get_application_status`
- `search_gmail_messages`

Las herramientas deberán validar argumentos y permisos. La ejecución de `submit_application` estará protegida por el motor de políticas.

---

# 13. Infraestructura local

## 13.1. Docker Compose

Servicios iniciales:

- Frontend.
- Backend.
- Worker.
- PostgreSQL con pgvector.

Redis queda excluido del MVP.

APScheduler se ejecutará en el worker y las tareas se persistirán en PostgreSQL.

## 13.2. Puertos

| Servicio   | Puerto |
| ---------- | ------ |
| Frontend   | 3000   |
| Backend    | 8000   |
| PostgreSQL | 5432   |

Los puertos de base de datos y backend deberán restringirse al entorno local.

## 13.3. Persistencia

Volúmenes:

- PostgreSQL.
- Documentos.
- Archivos generados.
- Configuración local.
- Logs.

---

# 14. API REST inicial

| Método | Endpoint                            | Descripción               |
| ------ | ----------------------------------- | ------------------------- |
| GET    | `/api/v1/profile`                   | Obtener perfil            |
| PUT    | `/api/v1/profile`                   | Actualizar perfil         |
| GET    | `/api/v1/jobs`                      | Consultar ofertas         |
| GET    | `/api/v1/jobs/{id}`                 | Detalle de oferta         |
| POST   | `/api/v1/jobs/search`               | Ejecutar búsqueda         |
| POST   | `/api/v1/jobs/{id}/evaluate`        | Evaluar compatibilidad    |
| GET    | `/api/v1/applications`              | Consultar postulaciones   |
| GET    | `/api/v1/applications/{id}`         | Detalle de postulación    |
| POST   | `/api/v1/applications/{id}/prepare` | Preparar postulación      |
| POST   | `/api/v1/applications/{id}/submit`  | Ejecutar envío autorizado |
| GET    | `/api/v1/agents/status`             | Estado de agentes         |
| GET    | `/api/v1/analytics`                 | Métricas                  |
| GET    | `/api/v1/settings`                  | Configuración             |
| PUT    | `/api/v1/settings`                  | Actualizar configuración  |

---

# 15. Backlog de desarrollo priorizado

Se utilizará una metodología ágil con épicas, historias de usuario y criterios de aceptación.

## P0 — Fundamentos obligatorios

### HU-001: Inicializar repositorio

Como desarrollador, quiero disponer de una estructura modular para mantener el proyecto.

Criterios:

- Repositorio Git.
- Estructura de carpetas.
- README.
- Configuración de variables.
- `.gitignore`.

### HU-002: Configurar Docker

Criterios:

- Docker Compose funcional.
- Frontend ejecutable.
- Backend ejecutable.
- PostgreSQL operativo.
- Persistencia mediante volúmenes.

### HU-003: Configurar base de datos

Criterios:

- PostgreSQL.
- pgvector.
- SQLAlchemy.
- Alembic.
- Migraciones iniciales.

### HU-004: Crear API

Criterios:

- FastAPI.
- Documentación OpenAPI.
- Validaciones Pydantic.
- Manejo de excepciones.

### HU-005: Configurar presupuesto de IA

Criterios:

- Registro de tokens.
- Estimación de costos.
- Límite mensual.
- Bloqueo al alcanzar el presupuesto.

## P1 — Perfil profesional

### HU-006: Registrar perfil profesional

### HU-007: Administrar experiencias y habilidades

### HU-008: Cargar documentos

### HU-009: Crear versiones de CV

### HU-010: Incorporar evidencias de competencias

Criterios generales:

- Datos persistentes.
- Validación de información.
- Versionamiento.
- Trazabilidad.

## P2 — Descubrimiento y evaluación

### HU-011: Implementar Job Discovery Agent

### HU-012: Crear primer conector de ofertas

### HU-013: Normalizar ofertas

### HU-014: Detectar duplicados

### HU-015: Implementar Job Analyzer Agent

### HU-016: Calcular compatibilidad

### HU-017: Evaluar elegibilidad internacional

Criterios:

- Ofertas estructuradas.
- Evaluaciones reproducibles.
- Requisitos excluyentes identificados.
- País de contratación identificado cuando esté disponible.

## P3 — Preparación de postulaciones

### HU-018: Implementar CV Generator Agent

### HU-019: Generar CV en inglés

### HU-020: Generar cartas de presentación

### HU-021: Generar respuestas personalizadas

### HU-022: Validar información generada

Criterios:

- Documentos descargables.
- Contenido verificable.
- Idioma correcto.
- Selección adecuada del perfil profesional.

## P4 — Automatización

### HU-023: Implementar Playwright

### HU-024: Crear primer conector ATS

### HU-025: Identificar formularios

### HU-026: Completar formularios

### HU-027: Adjuntar documentos

### HU-028: Implementar Policy Engine

### HU-029: Enviar postulaciones permitidas

### HU-030: Verificar confirmaciones

Criterios:

- Formularios correctamente completados.
- Envíos no duplicados.
- Confirmación verificable.
- Registro de errores.
- Cumplimiento de límites diarios.

## P5 — Seguimiento

### HU-031: Integrar Gmail

### HU-032: Clasificar comunicaciones

### HU-033: Asociar correos a postulaciones

### HU-034: Actualizar estados

### HU-035: Implementar notificaciones

## P6 — Dashboard y optimización

### HU-036: Crear dashboard principal

### HU-037: Visualizar ofertas compatibles

### HU-038: Visualizar postulaciones

### HU-039: Crear estadísticas

### HU-040: Visualizar consumo de IA

### HU-041: Crear panel de actividad de agentes

---

# 16. Estrategia de pruebas

## 16.1. Unit Testing

Framework: Pytest.

Pruebas:

- Scoring.
- Reglas de elegibilidad.
- Validación de perfil.
- Control de postulaciones diarias.
- Detección de duplicados.
- Control de costos.

## 16.2. Integration Testing

Pruebas:

- PostgreSQL.
- API.
- LangGraph.
- Anthropic API.
- Gmail.
- MCP.

## 16.3. End-to-End Testing

Framework: Playwright.

Pruebas:

- Buscar oferta.
- Evaluar compatibilidad.
- Generar CV.
- Completar formulario de prueba.
- Verificar resultado.
- Registrar postulación.

Los primeros envíos se probarán exclusivamente en entornos de prueba o formularios controlados.

## 16.4. Pruebas de seguridad

- Protección de secretos.
- Validación de permisos.
- Inyección de instrucciones maliciosas.
- Acceso no autorizado.
- Manipulación de documentos.
- Duplicación de operaciones.
- Recuperación de procesos.

---

# 17. Criterios de aceptación del MVP

El MVP será considerado funcional cuando pueda:

1. Ejecutarse localmente mediante Docker Compose.
2. Gestionar un perfil profesional estructurado.
3. Cargar y administrar tres versiones de CV.
4. Buscar ofertas en al menos dos fuentes compatibles.
5. Normalizar y almacenar las ofertas.
6. Evaluar compatibilidad.
7. Detectar requisitos excluyentes.
8. Generar CV personalizados en español e inglés.
9. Preparar respuestas de postulación.
10. Automatizar formularios de una plataforma compatible.
11. Enviar postulaciones que cumplan las políticas.
12. Respetar el límite de diez postulaciones diarias.
13. Evitar duplicaciones.
14. Registrar todas las operaciones.
15. Monitorear Gmail en modo de lectura.
16. Mostrar resultados en el dashboard.
17. Controlar el presupuesto mensual de IA.

---

# 18. Decisiones arquitectónicas registradas

| Decisión         | Justificación                        |
| ---------------- | ------------------------------------ |
| Monolito modular | Reduce complejidad                   |
| LangGraph        | Control de flujos y estados          |
| Anthropic API    | Experiencia previa del desarrollador |
| PostgreSQL       | Persistencia estructurada            |
| pgvector         | Recuperación semántica               |
| Sin Redis en MVP | Control de costos y complejidad      |
| APScheduler      | Programación local                   |
| Playwright       | Automatización web                   |
| MCP              | Integración de herramientas          |
| Docker Compose   | Entorno reproducible                 |
| Gmail API        | Seguimiento de procesos              |

---

# 19. Evolución futura

Una vez consolidado el MVP se podrán incorporar:

- Nuevos portales laborales.
- Más conectores ATS.
- Modelos locales mediante Ollama.
- Integración con otros proveedores de IA.
- Análisis predictivo de probabilidades de entrevista.
- Recomendaciones de formación.
- Optimización de CV mediante experimentación.
- Seguimiento avanzado de entrevistas.
- Aplicación móvil.
- Arquitectura distribuida.
- Servicio SaaS multiusuario.

---

# 20. Conclusión

AI Job Hunter será una plataforma de ingeniería de software orientada a automatizar el ciclo completo de búsqueda y postulación laboral mediante agentes inteligentes.

Su arquitectura priorizará:

- Autonomía controlada.
- Información verificable.
- Modularidad.
- Bajo costo operacional.
- Seguridad.
- Trazabilidad.
- Capacidad de evolución.

La primera versión se enfocará en conseguir un flujo funcional completo antes de ampliar la cantidad de plataformas.

**Principio rector del proyecto:**

> Automatizar el trabajo operativo de buscar y postular, sin comprometer la veracidad, la seguridad ni el control del candidato sobre su identidad profesional.

## **1. Qué construir primero**

Aunque el documento contiene 41 historias de usuario, no conviene empezar por los agentes ni por Playwright. El primer hito debería ser una aplicación capaz de guardar tu perfil, almacenar ofertas y ejecutar evaluaciones reproducibles.

**Primer sprint recomendado**

P0 — Inicio del desarrollo

1. Crear repositorio `ai-job-hunter`.
2. Configurar Docker Compose y PostgreSQL.
3. Crear backend FastAPI.
4. Configurar SQLAlchemy y Alembic.
5. Implementar el modelo `candidate_profiles`.
6. Implementar carga y almacenamiento de CV.
7. Crear frontend React + TypeScript.

## **2. Dos observaciones importantes antes de programar**

**Presupuesto:** un presupuesto de referencia como USD 10 al mes es bastante ajustado para un agente que busca internacionalmente y genera documentos. Por eso, la búsqueda y extracción deben apoyarse principalmente en código determinista, y reservar las llamadas a Anthropic para análisis que realmente necesiten razonamiento. El sistema tendrá que priorizar tareas si alcanza el límite.

**Autonomía:** el objetivo de diez postulaciones diarias será un máximo, no una cuota que deba completar. Si encuentra solamente dos ofertas adecuadas, deberá enviar como máximo esas dos.

## **3. Próximo entregable de ingeniería**

El siguiente paso que recomiendo es convertir esta especificación en un proyecto ejecutable, comenzando por:

- Estructura real del repositorio.
- `docker-compose.yml`.
- Configuración de FastAPI.
- Modelos SQLAlchemy.
- Migración inicial de PostgreSQL.
- Configuración de React.
- Archivo `.env.example`.
- README de instalación y ejecución.

Esto nos permitirá pasar de la documentación a una primera versión funcional, sin implementar prematuramente agentes que todavía no tienen datos ni servicios sobre los cuales trabajar.
