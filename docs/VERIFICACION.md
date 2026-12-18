# Registro de verificación

Comprobado el 17 de diciembre de 2026 en Windows con Docker Desktop y contenedores Linux.

## Ejecución

- Construcción de la imagen de FastAPI: correcta.
- PostgreSQL 17.7, Keycloak 26.8.3 y FastAPI: servicios iniciados mediante Compose.
- Importación del realm `gestor-tareas`: correcta, con los dos roles y las tres cuentas ficticias.
- Puerto del gestor: `http://localhost:8000`.
- Puerto público de Keycloak: `http://localhost:8180`. Se eligió este puerto porque Windows rechazó el enlace al 8080; la conexión interna entre contenedores conserva el 8080.

## Comprobaciones manuales en el navegador

| Comprobación | Resultado |
|---|---|
| Bienvenida pública y redirección al formulario de Keycloak | Correcto |
| Inicio de sesión con `admin` | Muestra el rol administrador y las tres tareas iniciales |
| Crear y asignar una tarea a `usuario` | La tarea aparece en el panel del equipo |
| Cerrar sesión y visitar `/tasks` | Respuesta 401 |
| Volver a iniciar sesión después del cierre | Keycloak solicita las credenciales |
| Inicio con `usuario` | Ve sus dos tareas iniciales y la tarea recién asignada, sin la tarea de Ana |
| Cambiar la nueva tarea a completada y recargar | El cambio persiste |
| Visitar `/admin` con `usuario` | Respuesta 403 |
| Inicio con `ana` | Ve únicamente su tarea inicial |

Las siete imágenes de `capturas/` se tomaron durante estas comprobaciones. El volumen local conserva la tarea creada como parte de la demostración. Un despliegue nuevo contiene solo las tres tareas iniciales.

## Pruebas aisladas

Comando ejecutado tanto en el host como dentro del contenedor:

```bash
python -m unittest discover -s tests -v
```

Resultado: **15 pruebas, todas correctas**. Incluyen comprobaciones de roles y propiedad, CSRF, sesiones, callback OIDC y firma RSA, emisor, audiencia y expiración de JWT. Las pruebas aisladas simulan el intercambio del código; la integración con el servidor Keycloak se verificó por separado mediante las sesiones reales descritas arriba.

El entorno emite una advertencia de deprecación sobre el uso de HTTPX en TestClient. No impide la ejecución ni afecta el flujo real de autenticación.
