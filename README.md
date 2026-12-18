# Nexo · Gestor de tareas con Keycloak

Proyecto de **Aplicaciones Distribuidas**: una aplicación web que delega el inicio y cierre de sesión en **Keycloak** y aplica permisos en el servidor según los roles **administrador** y **usuario**. Los administradores crean y asignan tareas; los usuarios consultan y actualizan únicamente sus propias tareas.

## Tecnologías y arquitectura

| Componente | Tecnología | Responsabilidad |
|---|---|---|
| Aplicación | Python 3.12, FastAPI, Uvicorn | Rutas, permisos, sesiones y tareas |
| Interfaz | Jinja2, HTML y CSS adaptable | Vistas de bienvenida, usuario y administrador |
| Identidad | Keycloak 26.8.3 | Autenticación OIDC, credenciales, roles y cierre de sesión |
| Persistencia | PostgreSQL 17.7 y SQLAlchemy | Tareas, perfiles y sesiones de la aplicación |
| Cliente OIDC | HTTPX y PyJWT con criptografía RSA | Intercambio del código y validación del token de identidad |
| Ejecución | Docker y Docker Compose | Construcción, red, healthchecks y volumen persistente |
| Pruebas | unittest, TestClient y SQLite en memoria | Aislamiento de datos y comprobación de permisos |

```mermaid
flowchart LR
    B[Navegador] -->|localhost:8000| A[FastAPI + Jinja2]
    B -->|Inicio / cierre de sesión<br>localhost:8180| K[Keycloak]
    A -->|Código + PKCE / claves públicas<br>red interna Docker| K
    A -->|Base gestor| P[(PostgreSQL)]
    K -->|Base keycloak| P
```

Los tres servicios se ejecutan en contenedores. PostgreSQL contiene **dos bases separadas**, `gestor` y `keycloak`, y no expone un puerto al host. La interfaz no depende de fuentes, scripts o estilos alojados en un CDN.

## Funcionalidades y roles

| Acción | Visitante | Usuario | Administrador |
|---|:---:|:---:|:---:|
| Ver la bienvenida e iniciar sesión | Sí | Sí | Sí |
| Consultar tareas asignadas a su cuenta | No | Sí | Sí |
| Consultar todas las tareas del equipo | No | No | Sí |
| Crear y asignar tareas | No | No | Sí |
| Actualizar tareas propias | No | Sí | Sí |
| Actualizar tareas de otras personas | No | No | Sí |
| Cerrar sesión local y en Keycloak | No | Sí | Sí |

Los estados son **pendiente**, **en progreso** y **completada**. Los permisos se comprueban en FastAPI, aunque se escriba una URL directamente o se envíe una petición POST fuera de la interfaz. El usuario recibe un **403** al intentar entrar a `/admin`; una persona sin sesión recibe un **401** al visitar `/tasks`.

## Requisitos previos

- Docker Desktop en Windows/macOS, o Docker Engine con el complemento Compose en Linux.
- En Windows: Docker Desktop iniciado, con el motor de **contenedores Linux** operativo.
- Git para clonar el repositorio, o descargar y extraer el ZIP desde GitHub.
- Puertos locales **8000** y **8180** disponibles, conexión a Internet para la primera construcción y memoria suficiente para Docker y Keycloak (se recomienda asignar al menos 4 GB a Docker).

No es necesario instalar Python, Java, PostgreSQL ni Keycloak en el equipo.

## Configuración y ejecución con Docker

### 1. Obtener el proyecto

Descarga el repositorio mediante **Code → Download ZIP** y extrae sus archivos, o copia su URL HTTPS desde **Code** y clónalo con Git. Abre una terminal dentro de la carpeta que contiene `compose.yaml`.

### 2. Preparar las variables de entorno

En **PowerShell**:

```powershell
Copy-Item .env.example .env
```

En **Linux/macOS**:

```bash
cp .env.example .env
```

El archivo `.env.example` incluye una configuración local de demostración que permite ejecutar el proyecto sin editar otros archivos. `.env` está excluido de Git.

| Variable | Uso |
|---|---|
| `POSTGRES_PASSWORD` | Contraseña de la cuenta de base de datos de la demostración |
| `KEYCLOAK_ADMIN` | Usuario técnico de la consola de Keycloak; por defecto `kcadmin` |
| `KEYCLOAK_ADMIN_PASSWORD` | Contraseña de la consola de Keycloak |
| `OIDC_CLIENT_SECRET` | Secreto del cliente confidencial `gestor-web` |
| `COOKIE_SECURE` | `false` para HTTP local; `true` requiere HTTPS |

Keycloak sustituye `${OIDC_CLIENT_SECRET}` durante la importación del realm, por lo que el secreto se configura desde el mismo `.env` en ambos servicios. La importación ocurre **solo cuando el realm todavía no existe**. Si después cambias ese secreto, actualiza también **Clients → gestor-web → Credentials** en Keycloak; reinicia la aplicación con `docker compose up -d --force-recreate app keycloak`. Cambiar solo el archivo no modifica un realm que ya existe.

### 3. Construir y levantar los servicios

```bash
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

La primera ejecución descarga las imágenes e instala las dependencias. Keycloak puede tardar varios minutos. Compose espera a que PostgreSQL y Keycloak estén listos antes de iniciar FastAPI.

Consulta el avance y los errores con:

```bash
docker compose logs -f keycloak app
```

Pulsa `Ctrl+C` para salir de los logs; los contenedores seguirán funcionando.

### 4. Abrir la aplicación

- **Gestor de tareas:** [http://localhost:8000](http://localhost:8000).
- **Consola de Keycloak:** [http://localhost:8180/admin](http://localhost:8180/admin).
- **Comprobación de la aplicación:** [http://localhost:8000/health](http://localhost:8000/health).

Utiliza **`localhost`**, no `127.0.0.1` ni la IP de la máquina: las URL de retorno OIDC están registradas para `localhost`.

### 5. Cuentas de demostración

| Usuario | Contraseña | Rol | Vista inicial |
|---|---|---|---|
| `admin` | `Admin123!` | `administrador` | Todas las tareas y opción para crear |
| `usuario` | `Usuario123!` | `usuario` | Dos tareas propias |
| `ana` | `Ana12345!` | `usuario` | Una tarea propia |

Estas son cuentas **ficticias para la actividad**, importadas desde `keycloak/realm-gestor.json`. El usuario `admin` de la aplicación es diferente de `kcadmin`, que administra el servidor de Keycloak. No utilices estas credenciales en un despliegue público.

### 6. Detener y volver a iniciar

```bash
docker compose down
docker compose up -d
```

El volumen `postgres_data` conserva los datos. Detener o reconstruir los contenedores no elimina las tareas ni el realm. Para un cambio en el código ejecuta `docker compose up --build -d`.

**Reiniciar toda la demostración desde cero:** `docker compose down -v` elimina las dos bases de datos y todas las tareas. Úsalo únicamente si quieres descartar los datos; después ejecuta `docker compose up --build -d`.

## Guion de comprobación de la actividad

1. Sin iniciar sesión, abre `/tasks`: debe aparecer **401**.
2. Desde la bienvenida pulsa **Iniciar sesión**. Se abre la pantalla de **Keycloak**.
3. Accede con `admin`. Verás las tareas del equipo y el rol **Administrador** en el encabezado.
4. Pulsa **Crear tarea**, introduce un título y una descripción, selecciona `usuario` y guarda. La tarea aparecerá como **Pendiente**.
5. Pulsa **Cerrar sesión**. La sesión de la aplicación se invalida y se cierra la sesión en Keycloak. Al volver a iniciar sesión debe solicitar credenciales.
6. Entra con `usuario`. Verás las tareas asignadas a esa cuenta y no las de `ana`.
7. Cambia una tarea a **En progreso** o **Completada** y pulsa **Guardar cambio**. Recarga para comprobar que el estado persiste.
8. Escribe `http://localhost:8000/admin` en la barra del navegador: debe aparecer **403**, aunque la cuenta esté autenticada.
9. Cierra sesión y entra con `ana`: su vista contiene únicamente las tareas que tiene asignadas.

## Capturas de la ejecución

Las siguientes evidencias corresponden a la aplicación ejecutada con Docker y a la autenticación real en Keycloak. Las tarjetas de la bienvenida son ilustrativas; los paneles autenticados muestran datos de PostgreSQL.

### Bienvenida

![Página pública de bienvenida](docs/capturas/01-inicio.jpg)

### Inicio de sesión en Keycloak

![Formulario de autenticación de Keycloak](docs/capturas/02-keycloak.jpg)

### Vista del administrador

![Panel del administrador con tareas del equipo](docs/capturas/03-administrador.jpg)

### Creación y asignación de tareas

![Formulario exclusivo del administrador](docs/capturas/04-crear-tarea.jpg)

### Vista del usuario y actualización de estado

![Tareas propias del usuario autenticado](docs/capturas/05-usuario.jpg)

### Restricción mediante roles

![Respuesta 403 al acceder a administración con rol usuario](docs/capturas/06-acceso-denegado.jpg)

### Cierre de sesión

![Acceso 401 a una ruta protegida después del cierre de sesión](docs/capturas/07-sesion-cerrada.jpg)

## Cómo funciona la autenticación

1. `/login` crea un intento de autenticación con `state`, `nonce` y un verificador **PKCE**. Su duración máxima es de cinco minutos. Se guarda en el servidor y el navegador recibe una cookie temporal `HttpOnly` para vincular el intento al navegador que lo inició.
2. La aplicación redirige al endpoint de autorización de Keycloak con **Authorization Code + PKCE S256**. Las contraseñas se introducen en Keycloak.
3. Keycloak devuelve un código de un solo uso a `/auth/callback`. FastAPI comprueba `state`, consume el intento una sola vez y canjea el código mediante la red interna de Docker.
4. FastAPI obtiene las claves públicas de Keycloak y valida la **firma RS256**, el **emisor**, la **audiencia**, la **expiración**, los campos obligatorios y el **nonce** del token de identidad. Lee los roles del claim `realm_access.roles`, incorporado mediante un mapper del cliente.
5. Se crea una sesión en PostgreSQL con los roles verificados. El navegador recibe solo un identificador aleatorio en una cookie `HttpOnly`, `SameSite=Lax`; en la base se almacena el hash de ese identificador. Los tokens permanecen en el servidor.
6. Las rutas protegidas consultan esa sesión. Las operaciones POST comprueban un token **CSRF**, y las actualizaciones verifican además el propietario de la tarea o el rol administrador.
7. `/logout` invalida primero la sesión de la aplicación, elimina la cookie y redirige al cierre de sesión OIDC de Keycloak con el token de identidad como `id_token_hint`.

La sesión web dura como máximo **15 minutos** y nunca más que el token de identidad. No hay renovación automática. Los cambios de roles o una revocación realizada exclusivamente en la consola de Keycloak se reflejan al volver a iniciar sesión o al vencer la sesión local; no se implementa back-channel logout. El botón de cierre de sesión de la aplicación sí invalida inmediatamente la sesión local.

`OIDC_PUBLIC_URL` corresponde a la dirección que usa el navegador (`localhost:8180`); `OIDC_INTERNAL_URL`, al nombre del servicio dentro de Docker (`keycloak:8080`). La firma se verifica contra las claves internas, pero el emisor exigido sigue siendo el público. Esto evita intentar conectar con `localhost` desde el contenedor de FastAPI.

## Administración de identidades

En la consola de Keycloak, entra con `KEYCLOAK_ADMIN` y `KEYCLOAK_ADMIN_PASSWORD`, selecciona el realm **gestor-tareas** y consulta:

- **Realm roles:** `administrador` y `usuario`.
- **Users → cuenta → Role mapping:** asignación de roles.
- **Clients → gestor-web:** cliente confidencial, URL de retorno y mapper de roles.

Para añadir una persona, crea su cuenta, completa nombre, apellido y correo, configura una contraseña y asigna `usuario`. Su perfil aparecerá en la aplicación después de su primer inicio de sesión válido, y entonces podrá recibir tareas. Los tres perfiles de demostración se crean inicialmente con identificadores estables que coinciden con el realm importado.

## Pruebas automatizadas

Con los servicios levantados:

```bash
docker compose exec app python -m unittest discover -s tests -v
```

Las pruebas utilizan una base **SQLite en memoria** independiente de PostgreSQL. No modifican las tareas de la demostración. Comprueban acceso anónimo, separación de roles, propiedad de tareas, persistencia de cambios, CSRF, escape de HTML, caducidad, invalidación de sesión, `state`, `nonce`, reutilización del callback y verificación criptográfica de tokens con claves RSA de prueba. El intercambio OIDC se simula únicamente en las pruebas aisladas; la ejecución normal usa Keycloak.

## Organización del código

```text
app/
  auth.py              # OIDC, PKCE y validación de JWT
  config.py            # Variables de entorno
  main.py              # Rutas, sesiones y comprobación de permisos
  models.py            # Tablas SQLAlchemy
  templates/           # Interfaz Jinja2
  static/styles.css    # Estilos adaptables
docker/init.sql        # Segunda base de datos para Keycloak
keycloak/realm-gestor.json
tests/test_app.py
docs/capturas/
compose.yaml
Dockerfile
requirements.txt
.env.example
```

## Solución de problemas

| Síntoma | Comprobación |
|---|---|
| Docker no conecta o indica `pipe ... not found` | Inicia Docker Desktop y espera a que el motor Linux esté listo; ejecuta `docker info`. |
| Puerto ocupado | Detén el servicio que ya usa 8000/8180. Cambiar solo el mapeo de puertos rompe las URL OIDC; también habría que actualizar cliente, hostname y `APP_URL`. |
| La aplicación aún no abre | Revisa `docker compose ps` y los logs de Keycloak; la primera ejecución tarda más. |
| `invalid_client` al regresar del login | El secreto del cliente en Keycloak debe coincidir con `OIDC_CLIENT_SECRET` del contenedor de la aplicación. |
| `Invalid redirect_uri` | Abre la aplicación mediante `http://localhost:8000` y comprueba el callback registrado. |
| No aparecen cambios en `realm-gestor.json` | Un realm existente no se sobrescribe al arrancar. Modifica la configuración en la consola o reinicia los datos de demostración de forma deliberada. |
| 401 tras un tiempo sin usar la aplicación | La sesión caducó; vuelve a iniciar sesión. |
| 403 al enviar un formulario antiguo | Recarga la página para obtener el CSRF de la sesión actual. |

Este despliegue está preparado para **desarrollo local y demostración académica**: usa `start-dev`, HTTP local y cuentas ficticias conocidas. Para producción se necesitan HTTPS, secretos propios, configuración de Keycloak para producción, copias de seguridad y un esquema de migraciones; `create_all` inicializa las tablas, pero no sustituye una herramienta de migración.

## Referencias oficiales

- [Keycloak: ejecución en contenedores](https://www.keycloak.org/server/containers).
- [Keycloak: importación y exportación; variables de entorno en archivos de realm](https://www.keycloak.org/server/importExport).
- [Keycloak: OpenID Connect y endpoints](https://www.keycloak.org/securing-apps/oidc-layers).
- [Keycloak: administración de usuarios y roles](https://www.keycloak.org/docs/latest/server_admin/index.html).
- [FastAPI: plantillas Jinja2](https://fastapi.tiangolo.com/advanced/templates/).
- [Docker Compose: inicio de servicios](https://docs.docker.com/compose/gettingstarted/).
