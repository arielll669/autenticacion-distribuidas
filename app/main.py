import logging
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import jwt
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import Session, sessionmaker

from .auth import OIDC, digest, new_token
from .config import Settings
from .models import Base, LoginAttempt, Task, User, WebSession

ROOT = Path(__file__).parent
STATUSES = {"pendiente": "Pendiente", "en_progreso": "En progreso", "completada": "Completada"}
ADMIN_ID = "11111111-1111-4111-8111-111111111111"
USER_ID = "22222222-2222-4222-8222-222222222222"
OTHER_ID = "33333333-3333-4333-8333-333333333333"
logger = logging.getLogger(__name__)


def seed(db):
    # Las identidades coinciden con los ID estables del realm de demostración.
    if db.get(User, ADMIN_ID) is None:
        db.add_all([
            User(id=ADMIN_ID, username="admin", name="Administrador", assignable=False),
            User(id=USER_ID, username="usuario", name="Ariel Usuario", assignable=True),
            User(id=OTHER_ID, username="ana", name="Ana Torres", assignable=True),
        ])
        db.flush()
        db.add_all([
            Task(title="Documentar el flujo de autenticación", description="Explicar cómo Keycloak identifica al usuario y cómo se aplican los roles.", assignee_id=USER_ID, status="en_progreso", created_at=int(time.time())),
            Task(title="Preparar la demostración con Docker", description="Comprobar el inicio de sesión, el panel y los permisos de cada rol.", assignee_id=USER_ID, status="pendiente", created_at=int(time.time())),
            Task(title="Revisar las evidencias del proyecto", description="Verificar las capturas y las instrucciones del README.", assignee_id=OTHER_ID, status="completada", created_at=int(time.time())),
        ])
        db.commit()


def create_app(settings=None, engine=None):
    settings = settings or Settings()
    if not settings.client_secret:
        raise RuntimeError("Configura OIDC_CLIENT_SECRET antes de iniciar la aplicación")
    engine = engine or create_engine(settings.database_url, pool_pre_ping=True)
    sessions = sessionmaker(engine, expire_on_commit=False)
    templates = Jinja2Templates(directory=str(ROOT / "templates"))

    @asynccontextmanager
    async def lifespan(app):
        Base.metadata.create_all(engine)
        with sessions() as db:
            seed(db)
            db.execute(delete(WebSession).where(WebSession.expires_at <= int(time.time())))
            db.execute(delete(LoginAttempt).where(LoginAttempt.expires_at <= int(time.time())))
            db.commit()
        yield
        engine.dispose()

    app = FastAPI(title="Nexo · Gestor de tareas", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sessions = sessions
    app.state.oidc = OIDC(settings)
    app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")

    def database():
        with sessions() as db:
            yield db

    def optional_session(request: Request, db: Session):
        token = request.cookies.get("gestor_session", "")
        session = db.get(WebSession, digest(token)) if token else None
        if session and session.expires_at <= int(time.time()):
            db.delete(session)
            db.commit()
            return None
        return session

    def current_session(request: Request, db: Session = Depends(database)):
        session = optional_session(request, db)
        if session is None:
            raise HTTPException(status_code=401, detail="Inicia sesión para acceder a este recurso.")
        return session

    def administrator(session: WebSession = Depends(current_session)):
        if "administrador" not in session.roles.split(","):
            raise HTTPException(status_code=403, detail="Esta sección requiere el rol administrador.")
        return session

    def csrf_check(session, supplied):
        if not supplied or not secrets.compare_digest(session.csrf, supplied):
            raise HTTPException(status_code=403, detail="El formulario venció o no es válido. Recarga la página.")

    def render(request, template, session=None, db=None, status_code=200, **context):
        user = db.get(User, session.user_id) if session and db else None
        return templates.TemplateResponse(request=request, name=template, status_code=status_code, context={
            "session": session, "user": user, "is_admin": bool(session and "administrador" in session.roles.split(",")),
            "statuses": STATUSES, **context,
        })

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = f"default-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self' {settings.public_url}; frame-ancestors 'none'; base-uri 'self'"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        with sessions() as db:
            session = optional_session(request, db)
            return render(request, "error.html", session, db, status_code=exc.status_code, code=exc.status_code, message=exc.detail)

    @app.get("/health")
    def health(db: Session = Depends(database)):
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/")
    def home(request: Request, db: Session = Depends(database)):
        session = optional_session(request, db)
        return RedirectResponse("/tasks", 303) if session else render(request, "home.html")

    @app.get("/login")
    def login(request: Request, db: Session = Depends(database)):
        if optional_session(request, db):
            return RedirectResponse("/tasks", 303)
        state, nonce, verifier = new_token(), new_token(), new_token()
        db.execute(delete(LoginAttempt).where(LoginAttempt.expires_at <= int(time.time())))
        db.add(LoginAttempt(state_hash=digest(state), nonce=nonce, verifier=verifier, expires_at=int(time.time()) + 300))
        db.commit()
        response = RedirectResponse(app.state.oidc.authorize_url(state, nonce, verifier), 303)
        response.set_cookie("gestor_login", state, max_age=300, httponly=True, secure=settings.cookie_secure, samesite="lax", path="/auth")
        return response

    @app.get("/auth/callback")
    async def callback(request: Request, db: Session = Depends(database)):
        state = request.query_params.get("state", "")
        cookie = request.cookies.get("gestor_login", "")
        if not state or not cookie or not secrets.compare_digest(state, cookie):
            raise HTTPException(400, "No se pudo validar el estado del inicio de sesión.")
        # Borrado atómico: el intento de autenticación solo puede consumirse una vez.
        attempt = db.execute(delete(LoginAttempt).where(LoginAttempt.state_hash == digest(state)).returning(LoginAttempt)).scalar_one_or_none()
        db.commit()
        if attempt is None or attempt.expires_at <= int(time.time()):
            raise HTTPException(400, "El intento de inicio de sesión venció. Inténtalo nuevamente.")
        code = request.query_params.get("code")
        if not code or request.query_params.get("error"):
            raise HTTPException(400, "El proveedor no completó el inicio de sesión.")
        try:
            id_token, claims = await app.state.oidc.exchange(code, attempt.verifier)
            if not secrets.compare_digest(str(claims.get("nonce", "")), attempt.nonce):
                raise ValueError("Nonce no válido")
            roles = set(claims.get("realm_access", {}).get("roles", [])) & {"administrador", "usuario"}
            if not roles:
                raise HTTPException(403, "La cuenta no tiene un rol asignado para esta aplicación.")
            user = db.get(User, claims["sub"])
            if user is None:
                user = User(id=claims["sub"], username=claims["preferred_username"], name=claims.get("name") or claims["preferred_username"])
                db.add(user)
            else:
                user.name = claims.get("name") or user.username
            user.assignable = "usuario" in roles
            old_token = request.cookies.get("gestor_session")
            if old_token:
                db.execute(delete(WebSession).where(WebSession.token_hash == digest(old_token)))
            token = new_token()
            expires_at = min(int(claims["exp"]), int(time.time()) + 900)
            if expires_at <= int(time.time()):
                raise ValueError("Token vencido")
            db.add(WebSession(token_hash=digest(token), user_id=user.id, roles=",".join(sorted(roles)), csrf=new_token(), id_token=id_token, expires_at=expires_at))
            db.commit()
        except HTTPException:
            raise
        except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError, TypeError):
            logger.warning("No se pudo completar la autenticación OIDC")
            raise HTTPException(502, "No fue posible validar la respuesta de Keycloak. Inicia sesión nuevamente.")
        response = RedirectResponse("/tasks", 303)
        response.delete_cookie("gestor_login", path="/auth")
        response.set_cookie("gestor_session", token, max_age=expires_at - int(time.time()), httponly=True, secure=settings.cookie_secure, samesite="lax", path="/")
        return response

    @app.post("/logout")
    def logout(csrf: str = Form(...), session: WebSession = Depends(current_session), db: Session = Depends(database)):
        csrf_check(session, csrf)
        url = app.state.oidc.logout_url(session.id_token)
        db.delete(session)
        db.commit()
        response = RedirectResponse(url, 303)
        response.delete_cookie("gestor_session", path="/")
        return response

    @app.get("/tasks")
    def tasks(request: Request, session: WebSession = Depends(current_session), db: Session = Depends(database)):
        query = select(Task, User).join(User, Task.assignee_id == User.id)
        if "administrador" not in session.roles.split(","):
            query = query.where(Task.assignee_id == session.user_id)
        rows = db.execute(query.order_by(Task.created_at.desc(), Task.id.desc())).all()
        stats = {state: sum(task.status == state for task, _ in rows) for state in STATUSES}
        return render(request, "tasks.html", session, db, rows=rows, stats=stats, total=len(rows), page="tasks")

    @app.get("/admin")
    def admin(request: Request, session: WebSession = Depends(administrator), db: Session = Depends(database)):
        users = db.scalars(select(User).where(User.assignable.is_(True)).order_by(User.name)).all()
        return render(request, "admin.html", session, db, users=users, page="admin")

    @app.post("/admin/tasks")
    def create_task(title: str = Form(...), description: str = Form(""), assignee_id: str = Form(...), csrf: str = Form(...), session: WebSession = Depends(administrator), db: Session = Depends(database)):
        csrf_check(session, csrf)
        title, description = title.strip(), description.strip()
        if not 1 <= len(title) <= 120 or len(description) > 2000:
            raise HTTPException(400, "El título debe tener de 1 a 120 caracteres y la descripción hasta 2000.")
        assignee = db.get(User, assignee_id)
        if assignee is None or not assignee.assignable:
            raise HTTPException(400, "Selecciona un usuario válido para asignar la tarea.")
        db.add(Task(title=title, description=description, assignee_id=assignee_id, status="pendiente", created_at=int(time.time())))
        db.commit()
        return RedirectResponse("/tasks", 303)

    @app.post("/tasks/{task_id}/status")
    def update_status(task_id: int, status: str = Form(...), csrf: str = Form(...), session: WebSession = Depends(current_session), db: Session = Depends(database)):
        csrf_check(session, csrf)
        task = db.get(Task, task_id)
        if task is None:
            raise HTTPException(404, "La tarea no existe.")
        if "administrador" not in session.roles.split(",") and task.assignee_id != session.user_id:
            raise HTTPException(403, "Solo puedes modificar las tareas que tienes asignadas.")
        if status not in STATUSES:
            raise HTTPException(400, "El estado de la tarea no es válido.")
        task.status = status
        db.commit()
        return RedirectResponse("/tasks", 303)

    return app


# La fábrica permite usar una base aislada en las pruebas.
app = create_app()
