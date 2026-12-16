# WebAgent

WebAgent es un sistema multiagente en desarrollo que transforma la información de un pequeño negocio en una web profesional, funcional y validada con la mínima intervención manual posible.

El proyecto nació con un objetivo didáctico muy concreto: **entender y construir desde cero los mecanismos que hacen funcionar un sistema agentic** —structured outputs, tools, tool calling, estado compartido, validación, repair loops y coordinación entre agentes— antes de delegar esas decisiones a frameworks de alto nivel.

Actualmente WebAgent ya genera webs completas mediante un pipeline multiagente, valida automáticamente el resultado e integra **capabilities reutilizables** para resolver funcionalidades conocidas mediante código determinista en lugar de regenerarlas con un LLM en cada ejecución.

> **Estado:** desarrollo activo. El proyecto todavía no está planteado como producto estable para producción.

---

## Qué hace WebAgent

A partir de una descripción inicial de un negocio, WebAgent puede:

- Extraer un perfil estructurado del negocio.
- Conservar datos de contacto e intenciones explícitas del usuario sin perder información entre etapas.
- Diseñar la arquitectura UX de la web.
- Seleccionar las funcionalidades necesarias para cumplir el objetivo del negocio.
- Resolver automáticamente inputs de capabilities a partir de datos ya conocidos del negocio.
- Generar el copy de cada sección.
- Definir dirección visual, layout y requisitos de assets.
- Consolidar toda la información en un `WebsiteSpec` estructurado.
- Generar `HTML`, `CSS` y `JavaScript` mediante un DeveloperAgent con acceso controlado al filesystem.
- Validar de forma determinista la web generada.
- Reparar automáticamente errores detectados por el Validator.
- Integrar capabilities funcionales reutilizables sin regenerar su lógica desde cero.

---

## Arquitectura actual

```mermaid
flowchart TD
    A[User Input] --> B[BusinessAgent]
    B --> C[BusinessProfile]

    C --> D[UXAgent]
    D --> E[WebsiteStructure]
    D --> F[CapabilityPlan]

    C --> G[Capability Input Resolver]
    G --> H[CapabilityInputs]

    C --> I[CopyAgent]
    E --> I
    I --> J[WebsiteCopy]

    C --> K[DesignAgent]
    E --> K
    K --> L[DesignSpec]

    F --> M[Capability Registry]
    H --> N[Readiness Evaluation]
    M --> N
    N --> O[Capability Implementations]

    C --> P[WebsiteSpec Builder]
    E --> P
    J --> P
    L --> P
    F --> P
    H --> P

    P --> Q[WebsiteSpec]
    O --> R[Developer Context]
    Q --> R

    R --> S[DeveloperAgent]
    S --> T[Generated Website]

    T --> U[Deterministic Validator]
    U -->|valid| V[Final Website]
    U -->|errors| W[Developer Repair]
    W --> U
```

La arquitectura intenta mantener responsabilidades muy claras:

- **Los agentes** toman decisiones que requieren razonamiento o generación.
- **Python** ejecuta acciones, mantiene estado, resuelve lógica conocida y aplica guardrails.
- **Pydantic** define contratos entre etapas.
- **El Validator** comprueba errores técnicos sin utilizar un LLM.
- **Las capabilities** encapsulan funcionalidades reutilizables que WebAgent ya sabe implementar.

---

## Agentes

### BusinessAgent

Analiza la descripción inicial del negocio y devuelve un `BusinessProfile` estructurado.

Además de los datos básicos del negocio, actualmente conserva:

- `requested_features`: funcionalidades, canales o características solicitadas explícitamente por el usuario;
- `contact`: teléfono, WhatsApp, email y dirección cuando están disponibles.

Esto evita pérdida de información entre etapas. El BusinessAgent no selecciona capabilities ni toma decisiones técnicas: preserva la intención y los datos factuales.

Actualmente puede utilizar tools mediante un agent loop genérico y un sistema de permisos por agente.

### UXAgent

Convierte el perfil del negocio en una estructura de navegación y secciones, y selecciona las capabilities necesarias mediante un `CapabilityPlan`.

### CopyAgent

Genera el contenido textual de cada sección sin inventar datos factuales. Cuando falta información necesaria, lo refleja explícitamente en su salida estructurada.

### DesignAgent

Define dirección visual, paleta, tipografía, layouts y requisitos de assets sin modificar el contenido factual del negocio.

### DeveloperAgent

Transforma el `WebsiteSpec` en una implementación web real utilizando tools de filesystem.

Dispone actualmente de dos modos:

- `generate`: genera la primera versión de la web.
- `repair`: corrige exclusivamente los errores detectados por el Validator.

El DeveloperAgent también recibe las `PREBUILT_CAPABILITY_IMPLEMENTATIONS` disponibles para integrar funcionalidades ya resueltas por WebAgent sin volver a generar su lógica.

---

## Shared State y WebsiteSpec

El workflow se coordina mediante un `ProjectState` que almacena progresivamente los resultados de cada fase:

```text
ProjectState
├── business
├── ux
├── capability_plan
├── capability_inputs
├── website_copy
├── design
├── website_spec
├── development
└── validation
```

Antes del desarrollo, WebAgent consolida la información necesaria en un `WebsiteSpec`.

Esto evita que el DeveloperAgent tenga que reconstruir decisiones tomadas anteriormente y reduce el acoplamiento entre agentes.

---

## Preservación y resolución de información

Durante el desarrollo se detectó un problema importante: si el schema de salida de un agente no representa una información necesaria para etapas posteriores, esa información desaparece del pipeline.

Para evitarlo, `BusinessProfile` conserva ahora tanto los datos factuales relevantes como las funcionalidades solicitadas explícitamente.

Ejemplo:

```text
"Quiero una galería"
        ↓
BusinessProfile.requested_features
        ↓
UXAgent
        ↓
CapabilityPlan: gallery
```

Mientras que los datos concretos utilizados por una capability siguen una ruta separada:

```text
BusinessProfile.contact.whatsapp
        ↓
Capability Input Resolver
        ↓
CapabilityInputs.whatsapp_number
```

El `Capability Input Resolver` traduce actualmente datos conocidos del negocio a inputs reutilizables:

- `contact.whatsapp` → `whatsapp_number`
- `contact.email` → `contact_destination`
- `contact.address` → `business_address`

Además conserva inputs ya existentes, permitiendo que en el futuro otras fuentes —por ejemplo un Media Collector o un Information Collector— completen `CapabilityInputs` sin perder datos previos.

---

## Sistema de Capabilities

Una capability representa una funcionalidad reutilizable que una web puede necesitar: WhatsApp, mapas, reservas, formularios, galerías, reseñas, analítica, etc.

La arquitectura separa varios conceptos:

```text
CapabilityPlan
      ↓
CapabilityDefinition
      ↓
CapabilityInputs
      ↓
CapabilityReadiness
      ↓
CapabilityImplementation
```

### CapabilityDefinition

Describe:

- qué hace la capability;
- qué inputs necesita;
- qué requisitos debe respetar el DeveloperAgent.

### CapabilityInputs

Contiene únicamente los datos reales disponibles para activar funcionalidades concretas.

Los inputs evolucionan hacia modelos tipados cuando la complejidad de la capability lo requiere. Actualmente existen modelos específicos como `ReviewData` y `BookingConfiguration`.

### CapabilityReadiness

Comprueba si WebAgent dispone de los datos necesarios para activar una capability.

Ejemplo:

```text
whatsapp
required_inputs = ["whatsapp_number"]

whatsapp_number disponible
        ↓
ready = true
```

Si faltan datos, la capability se mantiene como `ready=false` y WebAgent no simula una funcionalidad que realmente no puede ejecutar.

### CapabilityImplementation

Contiene código funcional reutilizable:

```python
class CapabilityImplementation(BaseModel):
    type: CapabilityType
    html: str
    css: str
    javascript: str
    implementation_notes: list[str]
```

El DeveloperAgent recibe estas implementaciones ya construidas y se encarga de **integrarlas visualmente**, no de reinventar su comportamiento.

### Implementaciones actuales integradas en el pipeline

- [x] WhatsApp (`wa.me`)
- [x] Google Maps
- [x] Contact form
- [x] Gallery
- [x] Reviews
- [ ] Booking — motor V1 funcional; pendiente integrarlo en el registry/pipeline
- [ ] Analytics

Las cinco primeras capabilities han sido probadas simultáneamente en una generación end-to-end y se integran correctamente en la misma web final.

### Capabilities ya validadas

#### WhatsApp

Normaliza el número recibido y genera un enlace funcional mediante `wa.me`.

#### Google Maps

Construye una URL de Google Maps a partir de una dirección real del negocio.

#### Contact form

Genera una estructura de formulario funcional usando un destino de contacto real. Actualmente utiliza `mailto:` como primera implementación determinista, sin simular un backend inexistente.

#### Gallery

Recibe una colección de assets y genera HTML repetible para mostrarlos sin inventar fotografías del negocio.

#### Reviews

Utiliza `ReviewData` tipado con Pydantic y valida autor, texto y rating. Las valoraciones están restringidas al rango 1–5 y el contenido se escapa antes de insertarse en HTML.

---

## Booking V1

Durante el Día 13 se construyó el motor funcional de reservas de WebAgent como subsistema desacoplado del pipeline principal de capabilities.

### Formulario de encargos — Día 15

Ejecuta estos comandos desde la raíz del repositorio con las dependencias instaladas.

### Abrir el formulario

```bash
.venv/bin/python -m uvicorn intake.api:app --app-dir src --reload --port 8001
```

- Formulario: http://127.0.0.1:8001/
- Documentación interactiva: http://127.0.0.1:8001/docs

Esta aplicación es independiente de Booking y no necesita iniciar Google Calendar para recibir encargos. Mantén este proceso abierto mientras utilizas el formulario. Para detenerlo, pulsa `Ctrl+C`.

`POST /intake` valida el JSON con `ProjectInput`. Una petición válida se guarda y devuelve `201 Created`, un `submission_id` y `status: received`; una entrada incompatible con el modelo devuelve `422`. Si falla el guardado, devuelve `500`.

Cada envío se guarda por separado en:

```text
data/intake/<submission_id>/project_input.json
```

`data/intake/` está excluido de Git. El formulario recoge negocio, servicios con descripción y precio opcionales, contacto público, horario comercial, objetivo, estilo, referencias, funcionalidades y notas. Si se solicita Booking, pregunta por las opciones de cita, la duración cuando se conoce, el modo de las opciones sin duración, la zona horaria y el horario semanal. Admite la subida de un logo y fotos. Enviar el formulario guarda el encargo; la generación de la web se ejecuta después con su referencia.

### Generar la web de un encargo

En otra terminal, sustituye `REFERENCIA` por el identificador recibido:

```bash
.venv/bin/python src/main.py --input data/intake/REFERENCIA/project_input.json
```

Sin `--input`, se carga `config/project_input.json`:

```bash
.venv/bin/python src/main.py
```

La generación requiere `OPENAI_API_KEY`. El encargo original se conserva en `ProjectState.project_input`; BusinessAgent analiza su contenido y el adaptador conserva los campos explícitos del cliente.

**Límites actuales:** cada generación sobrescribe `output/website` y el archivo local `config/booking.json`. La configuración de Booking se construye a partir del encargo. Esta versión utiliza una sola configuración activa por servidor; para alojar varios negocios a la vez habrá que separar sus salidas, configuraciones y credenciales. Las galerías y reseñas de ejemplo se han retirado de `main.py` y faltan recursos reales.

### Ver la web generada y las reservas

Con credenciales locales de Google Calendar y OAuth configurado:

```bash
.venv/bin/python -m uvicorn api.main:app --app-dir src --reload --port 8000
```

- Web generada: http://127.0.0.1:8000/
- Reservas: http://127.0.0.1:8000/reservar

El servidor del formulario (`8001`) y el de Booking/web generada (`8000`) tienen responsabilidades distintas. Reinicia el segundo si necesitas que vuelva a cargar la configuración de Booking recién generada.

### Validación al cierre del día 15

```bash
.venv/bin/python -m pytest src/tests -q
```

Resultado observado el 22/10/2026: **112 tests correctos**. El formulario, la validación HTTP, los envíos independientes y la generación desde un encargo se comprobaron también manualmente. No hay todavía tests dedicados para API/persistencia del intake.

---

## Principios de diseño

Booking V1 sigue estas decisiones:

- el **calendario externo es la fuente de verdad** de disponibilidad y reservas;
- no existe una base de datos propia de reservas en V1;
- no existe un panel administrativo propio en V1;
- una reserva válida se confirma automáticamente, sin estado `pending` ni confirmación manual del negocio;
- antes de crear el evento se vuelve a consultar la disponibilidad para reducir dobles reservas;
- las credenciales OAuth nunca forman parte de `CapabilityInputs`, `WebsiteSpec` ni del contexto enviado a un LLM;
- la integración con calendarios se realiza mediante una abstracción `CalendarProvider`, evitando acoplar el dominio a Google Calendar.

Arquitectura actual:

```text
Frontend /reservar
        ↓
Booking API
        ↓
BookingManager
        ↓
Availability Engine
        ↓
CalendarProvider
        ↓
GoogleCalendarProvider
        ↓
Google Calendar
```

### Dominio y configuración

`BookingConfiguration` representa la configuración de reservas de un negocio:

```text
BookingConfiguration
├── timezone
├── services[]
│   ├── id
│   ├── name
│   └── duration_minutes
├── pending_arrival_types[]
├── inquiry_types[]
├── weekly_schedule[]
│   ├── weekday
│   └── ranges[]
└── slot_interval_minutes
```

WebAgent genera `config/booking.json` a partir del encargo y `config_loader.py` lo carga al arrancar la API. Es un archivo local generado que no se versiona en Git. Las opciones con duración crean reservas confirmadas; las llegadas propuestas y las consultas sin hora se registran como pendientes para que el negocio las atienda.

Los `service_id` se generan de forma determinista a partir del nombre de la opción y se guardan en la configuración; el negocio no tiene que introducir identificadores técnicos.

### Availability Engine

El motor de disponibilidad combina:

- horario semanal del negocio;
- duración del servicio;
- intervalo de slots;
- zona horaria;
- intervalos ocupados del calendario externo.

Utiliza intervalos semiabiertos para permitir, por ejemplo, una nueva reserva exactamente cuando termina el evento anterior.

### CalendarProvider

El dominio depende de la interfaz `CalendarProvider`, no de Google directamente.

Implementaciones actuales:

- `FakeCalendarProvider`: tests automatizados sin servicios externos;
- `GoogleCalendarProvider`: consulta `freeBusy`, crea eventos y permite cancelarlos mediante Google Calendar API.

Esto deja abierta la incorporación futura de otros proveedores, por ejemplo Microsoft Calendar, sin modificar `BookingManager`.

### BookingManager

`BookingManager` coordina el caso de uso:

```text
BookingRequest
      ↓
resolver servicio
      ↓
consultar disponibilidad actual
      ↓
¿slot todavía disponible?
   ├── no → BookingSlotUnavailableError
   └── sí
        ↓
crear evento
        ↓
BookingConfirmation
```

La API traduce un slot ocupado a `409 Conflict`.

### API HTTP

Booking dispone de una API FastAPI mínima:

```text
GET  /booking/services
GET  /booking/availability
POST /booking
GET  /health
```

`GET /booking/services` permite que el frontend descubra dinámicamente los servicios del negocio sin hardcodear nombres o IDs.

### Frontend de referencia

Existe una interfaz funcional en:

```text
/reservar
```

El frontend:

1. carga servicios desde la API;
2. consulta disponibilidad al elegir servicio y fecha;
3. solicita nombre, contacto y notas;
4. crea la reserva mediante `POST /booking`;
5. vuelve a consultar disponibilidad tras confirmar la reserva.

Se ha validado manualmente el flujo completo navegador → API → Google Calendar real → disponibilidad actualizada.

### OAuth y seguridad

La integración local con Google Calendar utiliza OAuth 2.0.

Los archivos:

```text
credentials.json
token.json
```

están excluidos del repositorio mediante `.gitignore`.

Scopes utilizados:

```text
https://www.googleapis.com/auth/calendar.events
https://www.googleapis.com/auth/calendar.freebusy
```

### Estado de Booking

```text
Modelos de dominio             ✅
Availability Engine            ✅
BookingManager                 ✅
CalendarProvider               ✅
FakeCalendarProvider           ✅
GoogleCalendarProvider         ✅
OAuth Google                   ✅
API HTTP                       ✅
Configuración externa          ✅
Frontend /reservar             ✅
Reserva real navegador → GCal  ✅
Integración Capability Registry ✅
Generación automática config   ✅
Information Collector          ⏳
```

Booking V1 está integrada en la generación de webs: el formulario de encargo aporta la configuración, la web enlaza con `/reservar` y las reservas o solicitudes se registran en Google Calendar. La recogida automática de información faltante y el despliegue independiente de varios negocios siguen pendientes.

### Flujo actual de Booking

```text
ProjectInput (formulario)
      ↓
BookingConfigurationDraft
      ↓
ConfigurationReadiness / Finalizer
      ↓
BookingConfiguration
      ↓
CapabilityInputs
      ↓
CapabilityReadiness
      ↓
BookingImplementation
      ↓
Implementation Registry
      ↓
DeveloperAgent
```

Más adelante podrán añadirse sin bloquear V1:

- emails de confirmación/cancelación;
- webhooks o push notifications del proveedor de calendario para detectar cambios externos;
- WhatsApp como canal opcional de notificación;
- Microsoft Calendar u otros providers;
- reglas adicionales como antelación mínima, horizonte máximo o buffers entre reservas;
- protección más fuerte frente a concurrencia real en despliegues distribuidos.

No forman parte del alcance actual: base de datos propia de reservas, panel administrativo completo o sistema multi-tenant.

---

## Tools y Agent Loop

Los agentes no ejecutan funciones directamente. Solicitan tools y Python decide si están permitidas y cómo ejecutarlas.

Cada tool tiene:

- una `definition` visible para el modelo;
- un `handler` Python que realiza la acción real.

Ambas caras se unen en `TOOL_SPECS`, del que se deriva el `TOOL_REGISTRY`.

```text
Agent
  ↓
function_call
  ↓
Tool Executor
  ↓
Tool Registry
  ↓
Python handler
  ↓
function_call_output
  ↓
Agent
```

El `AgentRunner` es genérico y no conoce tools concretas. Cada `AgentConfig` define su modelo, instrucciones, tools permitidas y schema de salida.

---

## Validator determinista

Después de generar la web, WebAgent ejecuta un Validator escrito en Python.

Actualmente comprueba, entre otros aspectos:

- existencia y contenido de archivos requeridos;
- estructura HTML;
- referencias a stylesheets;
- IDs HTML duplicados;
- enlaces internos rotos;
- errores básicos de CSS;
- errores básicos de JavaScript.

Si la web no es válida:

```text
Validator
   ↓
ValidationResult
   ↓
DeveloperAgent / MODE: repair
   ↓
Validator
```

El número de intentos de reparación está limitado para evitar loops infinitos.

---

## Estructura del proyecto

```text
config/
└── booking.json              # generado localmente; ignorado por Git

scripts/
└── test_manual_google_calendar.py

src/
├── agents/
│   ├── agent_config.py
│   ├── agent_runner.py
│   ├── business_agent.py
│   ├── ux_agent.py
│   ├── copy_agent.py
│   ├── design_agent.py
│   └── developer_agent.py
│
├── api/
│   ├── main.py
│   ├── booking_api.py
│   └── static/
│       └── booking.html
│
├── capabilities/
│   ├── booking/
│   │   ├── availability.py
│   │   ├── booking_manager.py
│   │   ├── calendar_provider.py
│   │   ├── config_loader.py
│   │   ├── fake_calendar_provider.py
│   │   └── google_calendar_provider.py
│   ├── capability_input_resolver.py
│   ├── capability_inputs.py
│   ├── capability_readiness.py
│   ├── capability_registry.py
│   ├── capability_implementation.py
│   ├── capability_resolver.py
│   ├── implementation_registry.py
│   ├── models/
│   │   ├── booking.py
│   │   └── review.py
│   └── implementations/
│       ├── whatsapp.py
│       ├── maps.py
│       ├── contact_form.py
│       ├── gallery.py
│       └── reviews.py
│
├── integrations/
│   └── google_calendar_auth.py
│
├── context/
├── specs/
├── state/
├── tools/
├── validation/
├── tests/
└── main.py
```

---

## Instalación

### 1. Clonar el repositorio

```bash
git clone https://github.com/manumnzz/WebAgent.git
cd WebAgent
```

### 2. Crear y activar un entorno virtual

```bash
python3 -m venv .venv
source .venv/bin/activate
```

En Windows:

```bash
.venv\Scripts\activate
```

### 3. Instalar dependencias

```bash
pip install -r requirements.txt
```

### 4. Configurar OpenAI

Crear un archivo `.env` en la raíz del proyecto:

```env
OPENAI_API_KEY=tu_api_key
```

`.env` no debe subirse al repositorio.

### 5. Ejecutar WebAgent

```bash
python src/main.py
```

### 6. Ejecutar los tests

```bash
pytest
```

### 7. Ejecutar Booking API en desarrollo

Para utilizar la integración real con Google Calendar es necesario disponer localmente de `credentials.json` y completar el flujo OAuth para generar `token.json`.

```bash
uvicorn api.main:app --reload --app-dir src
```

Después se puede abrir:

```text
http://127.0.0.1:8000/reservar
http://127.0.0.1:8000/docs
```

---

## Principios de diseño

WebAgent sigue varias reglas arquitectónicas que guían su evolución:

1. **No utilizar un LLM para resolver lógica que puede ser determinista.**
2. **Mantener contratos estructurados entre componentes.**
3. **Separar decisión, ejecución y validación.**
4. **Evitar lógica específica distribuida mediante registries y resolvers genéricos.**
5. **No inventar información del negocio cuando faltan datos.**
6. **Preservar la información necesaria entre etapas mediante schemas explícitos.**
7. **Separar intención del usuario de los datos técnicos necesarios para ejecutar una capability.**
8. **Limitar explícitamente loops y procesos de reparación.**
9. **Añadir abstracciones solo cuando resuelven un problema real.**
10. **Medir coste y calidad antes de optimizar modelos.**
11. **Mantener credenciales y secretos fuera del contexto de los modelos.**
12. **Usar proveedores externos detrás de interfaces cuando el dominio no deba depender de una implementación concreta.**

---

## Roadmap

El backlog activo se gestiona mediante GitHub Issues.

### Completado

- [#2 — Núcleo de seis capabilities reutilizables](https://github.com/manumnzz/WebAgent/issues/2): WhatsApp, Maps, Contact form, Gallery, Reviews y Booking V1 integrado.
- [#7 — Formulario de encargos V1 e integración con el pipeline](https://github.com/manumnzz/WebAgent/issues/7): entrada estructurada, validación, almacenamiento por UUID y generación mediante `--input`.
- [#8 — Configuración de Booking en el formulario](https://github.com/manumnzz/WebAgent/issues/8): opciones, duraciones y horarios recogidos en el encargo; configuración generada sin datos temporales en `main.py`.

### En progreso y siguiente paso

- [#4 — Recolección de información faltante](https://github.com/manumnzz/WebAgent/issues/4): existe la infraestructura de borradores y detección; falta la recogida real.

### Pendiente

- [#5 — Recolección y gestión de multimedia](https://github.com/manumnzz/WebAgent/issues/5).
- [#9 — Recuperación OAuth ante errores de refresh](https://github.com/manumnzz/WebAgent/issues/9).
- [#10 — Normalización de entradas y resolución de contradicciones](https://github.com/manumnzz/WebAgent/issues/10).
- [#11 — Salidas y configuración independientes por encargo](https://github.com/manumnzz/WebAgent/issues/11).
- [#12 — Capability de Analytics](https://github.com/manumnzz/WebAgent/issues/12).
- [#6 — Revisión humana y modo revise](https://github.com/manumnzz/WebAgent/issues/6).
- [#3 — Medición de costes y selección de modelos](https://github.com/manumnzz/WebAgent/issues/3).
- [#13 — Integración del scraper y seguimiento de captación](https://github.com/manumnzz/WebAgent/issues/13).
- [#1 — Placement y duplicación de capabilities](https://github.com/manumnzz/WebAgent/issues/1).

---

## Dirección técnica

Las siguientes líneas de evolución están previstas para las próximas iteraciones:

- terminar la integración de Booking y completar Analytics;
- generar configuraciones de capabilities a partir de información real del negocio;
- obtener automáticamente información pública que falte en el input inicial;
- recolectar y gestionar fotografías, logos y otros assets del negocio;
- incorporar una fase de revisión humana posterior a la validación técnica;
- medir tokens, latencia y coste por agente;
- asignar modelos más pequeños a tareas simples y reservar modelos más potentes para desarrollo y reparación compleja;
- mantener el máximo número posible de tareas en código determinista.

---

## Filosofía del proyecto

WebAgent se construye de forma incremental y deliberada.

El objetivo no es acumular agentes, prompts o frameworks, sino crear un sistema donde cada componente tenga:

- una responsabilidad concreta;
- un contrato explícito;
- una razón clara para existir;
- un comportamiento observable y testeable.

La prioridad es entender la arquitectura y poder justificar cada decisión técnica antes de abstraerla.

## Comandos de desarrollo y reparación

Desde la raíz del repositorio, `make` muestra los comandos disponibles:

- `make formulario`: iniciar el formulario de encargos en el puerto 8001.
- `make generar`: elegir un encargo y generar una web con los agentes originales, sin skills ni revisión visual automática.
- `make web`: elegir una web y servirla en el puerto 8002.
- `make reparar`: validar y reparar una copia de una generación con contrato guardado; no repite Business, UX, Copy ni Design. Si la validación ya pasa, no llama al modelo.
- `make test`: ejecutar la suite de pruebas.

Cada nueva generación conserva su contrato en `config/website_spec.json`, fuera del directorio público `website/`. La reparación conserva el proyecto original y guarda su informe en `config/repair_report.json` de la copia. Los contratos guardados durante el experimento visual siguen cargándose: los campos exclusivos de ese experimento se ignoran al recuperar el contrato clásico y no se vuelven a enviar al modelo. Los archivos de las webs ya generadas no se modifican al actualizar el código.

La generación vuelve a usar el modelo declarado en cada `AgentConfig`. Se han retirado los perfiles automáticos de calidad, la inyección de skills y los comandos `capturas` y `mejorar`. Las variables `WEBAGENT_QUALITY_PROFILE` y los overrides de modelo del experimento ya no se consultan. Se conservan el aislamiento por proyecto, multimedia, Booking/OAuth, las reglas de placement y la detección de notas internas en el contenido público.


## Edición de webs (pendiente de rediseño)

Esta rama experimental genera webs estáticas sin el sistema de edición anterior.
La edición posterior mediante EditorAgent y un panel compartido se diseñará en las issues #16 y #24.
Las webs antiguas conservan sus archivos, pero esta rama no mantiene su flujo de edición.

## Reseñas destacadas de Google Maps

La opción **Opiniones de clientes** del formulario habilita la capability de reseñas.
WebAgent admite una consulta privada del perfil y una fuente autorizada para la web pública.

### Evaluar el conjunto completo de una ficha

La API de Google Business Profile permite recorrer todas las páginas de una ficha
verificada que administras. Necesitas un proyecto de Google Cloud con
[acceso a la API](https://developers.google.com/my-business/content/prereqs),
un cliente OAuth de escritorio y el recurso de la ficha, con formato
`accounts/ID/locations/ID`. El comando abre la autorización en el navegador y
muestra la distribución de estrellas y el ranking de las candidatas en la terminal.
Trabaja en memoria y muestra los IDs y las puntuaciones de las candidatas.

```bash
PYTHONPATH=src .venv/bin/python -m capabilities.reviews \
  --location accounts/123/locations/456 \
  --client-secrets /ruta/privada/cliente-google-business.json
```

Google limita el almacenamiento del contenido de su API para uso fuera del
proyecto de Business Profile. La consulta anterior es para auditoría privada.
[Política de almacenamiento de Google](https://developers.google.com/my-business/content/policies#content-storage).

### Publicar la selección en la web

Marca **Opiniones de clientes** al crear el encargo. Guarda el conjunto de reseñas
que tienes autorización para volver a publicar en un archivo `google_reviews.json`
junto al `project_input.json` del encargo. Usa el enlace de la ficha del negocio.

```json
{
  "google_maps_url": "https://www.google.com/maps/search/?api=1&query=Taller+Ejemplo",
  "reviews": [
    {
      "author": "Cliente de ejemplo",
      "text": "Me explicaron la reparación y me avisaron cuando estuvo lista.",
      "rating": 5,
      "published_at": "2026-10-20T12:00:00Z"
    }
  ]
}
```

Ejecuta `make generar` como con cualquier encargo. WebAgent evalúa todo el archivo
y muestra hasta tres comentarios de cuatro o cinco estrellas. Prioriza las estrellas,
luego el detalle del comentario y, en caso de empate, la fecha si está disponible.
El bloque conserva el texto, el autor y las estrellas, indica que son reseñas destacadas
y enlaza al conjunto completo en Google Maps. La web publica solo las reseñas seleccionadas.

## Refinar una web generada

Ejecuta `make refinar`, selecciona una web estática con su WebsiteSpec,
elige un identificador nuevo y describe los cambios en lenguaje natural.
El DeveloperAgent modifica una copia, incluso si la web original ya es válida.
El validador comprueba el resultado y se permiten hasta dos reparaciones.
La web original no se modifica. La copia puede seleccionarse después con
`make web` o refinarse otra vez. El feedback y resultado quedan en
`config/refinement_request.json` y `config/refinement_report.json` de la copia;
`make coste` consulta sus nuevas métricas, sin duplicar las del original.
Los proyectos con el runtime antiguo de edición no se admiten en este modo.
La V1 conserva los datos y capabilities existentes: no permite cambiar
configuración de Booking ni añadir capabilities nuevas mediante feedback.
La calidad visual debe revisarse manualmente.

## WebAgent Studio

### Reservas de los proyectos nuevos

Las webs nuevas que incluyen Booking se generan con `backend: "studio"` en `config/booking.json`. Prepara su copia editable con `make editable` e impórtala con `PYTHONPATH=src .venv/bin/python -m studio --import-project RUTA --site ID --name NOMBRE --email CORREO`. La importación registra horarios y servicios en Studio y guarda el vínculo en `config/studio.json`. Si quieres servir la salida original, vincúlala al mismo sitio con `PYTHONPATH=src .venv/bin/python -m studio --connect-booking RUTA_DEL_PROYECTO --site ID`.

El cliente entra en `/reservar` y guarda el enlace de gestión que aparece al confirmar. Puede abrirlo para ver, modificar o cancelar su cita. El dueño puede crear, consultar, editar y cancelar reservas desde **Calendario**. Ambos usan la misma base de Studio. Las citas confirmadas ocupan el horario, y las consultas y propuestas conservan su modalidad.

Las páginas de reserva y gestión se exportan como HTML estático. Para alojar una web estática en otro servidor, dirige `/booking` y `/booking/*` del mismo dominio al gateway de WebAgent de ese proyecto. Configura `WEBAGENT_STUDIO_URL` en WebAgent y `STUDIO_ORIGIN` en Studio si se sirven en otros orígenes. La base y la clave de conexión son datos del servidor y se guardan fuera de `website/`. El enlace de gestión lleva un código privado y se entrega en la confirmación de la web.

### Correos de reservas

Studio guarda la confirmación en una cola al crear una reserva con correo electrónico. El mensaje resume la cita e incluye el enlace privado de modificación y cancelación. La persona que cancela desde Studio debe indicar un motivo. Studio lo guarda y lo envía al correo de la reserva. Las citas que solo tienen teléfono se pueden gestionar desde el calendario.

Configura el origen de la web que se incluirá en los enlaces de cada negocio:

```bash
PYTHONPATH=src .venv/bin/python -m studio --site ID --booking-url https://negocio.example
```

Configura un SMTP autorizado para el remitente de WebAgent en el entorno de Studio o en su `.env` y reinicia el servicio. Usa `STUDIO_SMTP_HOST`, `STUDIO_SMTP_FROM` y las credenciales `STUDIO_SMTP_USER` y `STUDIO_SMTP_PASSWORD` si las pide el proveedor. `STUDIO_SMTP_SECURITY` acepta `starttls` (por defecto) o `tls`. `STUDIO_SMTP_PORT` permite cambiar el puerto por defecto (587 o 465). Para un relay de pruebas sin autenticación se admite `none`.

Si el remitente de WebAgent es Gmail, genera una contraseña de aplicación para esa cuenta y ejecuta `PYTHONPATH=src .venv/bin/python -m studio --configure-gmail`. El comando te pide el correo, oculta la contraseña al escribirla, comprueba la autenticación SMTP y guarda la configuración en el `.env` privado. Reinicia Studio después para activar el envío.

Por defecto, los avisos salen como **Nombre del negocio vía WebAgent**. Las respuestas llegan al correo de contacto del negocio o, si falta, al correo de su cuenta vinculada. Al importar un sitio con reservas, se vincula su cuenta inicial. Consulta las cuentas y sus sitios con `PYTHONPATH=src .venv/bin/python -m studio --list-accounts`. Puedes vincular otro miembro con `--site ID --mail-account CORREO`.

Los negocios que quieran enviar desde su propia cuenta pueden configurar un SMTP autorizado en `STUDIO_SMTP_ACCOUNTS_FILE`. Este JSON privado, fuera de la web, usa como clave el correo vinculado al sitio y contiene `host`, `port`, `security`, `username` y `password` para esa cuenta. El inicio de sesión de Studio sigue usando su propia contraseña.

La cola conserva los mensajes mientras falta la configuración y reintenta los errores de envío. En el calendario puedes ver el estado del correo y activar **Mostrar reservas canceladas** para consultar sus avisos. La disponibilidad se actualiza al guardar y es independiente del envío. Los correos de confirmación requieren el origen de la web configurado para incluir un enlace que el cliente pueda abrir.

### Importación y publicación

Ejecuta desde la raíz con el entorno de WebAgent instalado. Importa una copia aprobada por sitio. Asigna un identificador de 6 a 20 dígitos y un correo de acceso. El comando pide la contraseña en la terminal. Si ya existe la cuenta, le concede acceso al sitio importado.

```bash
PYTHONPATH=src .venv/bin/python -m studio --import-project output/projects/apex-demo --site 439213812831 --name "APEX Motorsport" --email demo@example.test
make studio
```

Si existe la copia local de ejemplo en `output/projects/apex-demo` y la base está vacía, basta con `make studio`. Abre http://127.0.0.1:8010/439213812831. El administrador puede añadir o retirar accesos desde la terminal con `PYTHONPATH=src .venv/bin/python -m studio --grant --site 439213812831 --email otra@example.test` o sustituir `--grant` por `--revoke`.

En **Calendario**, selecciona un día para consultar sus eventos o crear uno. Cada evento admite título, descripción y fechas, con horario de Madrid o como evento de día completo. La fecha de fin es inclusiva para los eventos de día completo. Desde la agenda del día puedes editar o eliminar eventos. Studio guarda los cambios de inmediato en SQLite por sitio y restringe el acceso a sus miembros. Google Calendar se usa desde el flujo de Booking.

Cada cambio parte del HTML importado. Guarda antes de previsualizar. Publicar hace accesible la versión estática y sus recursos desde `/web/439213812831/` a cualquier usuario del equipo. Las analíticas cuentan peticiones al documento publicado por día UTC, incluidas recargas. Recuperar una publicación sustituye el borrador. Vuelve a publicar para hacer efectivo ese cambio.

Para vincular una web de WebAgent con un sitio de Studio, crea `config/studio.json` dentro del proyecto generado de WebAgent. Usa `site` para el identificador de Studio y `database` para la ruta a `studio.sqlite` relativa a la carpeta del proyecto. Por ejemplo, APEX V3 Ultimate se vincula al sitio `439213812831`. Al servir ese proyecto desde WebAgent, la portada usa la última publicación de Studio. Los recursos y las reservas se sirven desde WebAgent.

Los proyectos previos con Booking de Google conservan su integración. Si ya tienes configurada su agenda en Studio, las citas de ese proveedor aparecen en modo lectura.

### Límites del entorno

Usa proyectos de demostración revisados. La importación incluye los recursos gráficos, fuentes y CSS locales admitidos bajo website. Las vistas estáticas restringen scripts, formularios y recursos externos. La base SQLite y los recursos se guardan bajo output/studio. Protege esa carpeta y sus copias como datos privados.

El servicio escucha en loopback con HTTP y cookies de sesión locales. Antes de abrirlo a clientes hay que configurar orígenes separados para sitios y panel, HTTPS y cookies Secure, gestión de identidades con recuperación y MFA, almacenamiento y copias protegidas, límites en el servidor de entrada, supervisión y revisión de seguridad. La publicación local sirve para pruebas en el equipo.
