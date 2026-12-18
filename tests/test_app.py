"""Pruebas aisladas: no requieren Docker ni un Keycloak externo."""
import json
import os
import time
import unittest
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

os.environ.setdefault("OIDC_CLIENT_SECRET", "test-only-secret")
from app.auth import OIDC, digest
from app.config import Settings
from app.main import ADMIN_ID, OTHER_ID, USER_ID, create_app
from app.models import LoginAttempt, Task, WebSession


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(client_secret="test-only-secret")
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.app = create_app(self.settings, engine)
        self.client = TestClient(self.app, follow_redirects=False)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)

    def login_as(self, user_id=USER_ID, roles="usuario", expires=None):
        with self.app.state.sessions() as db:
            db.add(WebSession(token_hash=digest("opaque-session"), user_id=user_id, roles=roles,
                              csrf="csrf-test", id_token="id-token-test", expires_at=expires or int(time.time()) + 600))
            db.commit()
        self.client.cookies.set("gestor_session", "opaque-session")

    def test_public_home_and_health(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_anonymous_cannot_read_or_write_protected_resources(self):
        for method, path in [("get", "/tasks"), ("get", "/admin"), ("post", "/admin/tasks"), ("post", "/tasks/1/status"), ("post", "/logout")]:
            with self.subTest(path=path):
                response = getattr(self.client, method)(path, **({"data": {"title": "x", "assignee_id": USER_ID, "csrf": "x", "status": "completada"}} if method == "post" else {}))
                self.assertEqual(response.status_code, 401)

    def test_cookie_cannot_forge_roles(self):
        self.client.cookies.set("gestor_session", '{"roles":"administrador"}')
        self.assertEqual(self.client.get("/admin").status_code, 401)

    def test_user_sees_own_tasks_only(self):
        self.login_as()
        response = self.client.get("/tasks")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Documentar el flujo", response.text)
        self.assertNotIn("Revisar las evidencias", response.text)
        self.assertNotIn('href="/admin"', response.text)

    def test_user_cannot_visit_admin_or_create_tasks(self):
        self.login_as()
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.post("/admin/tasks", data={"title": "Prohibido", "assignee_id": USER_ID, "csrf": "csrf-test"}).status_code, 403)

    def test_user_cannot_modify_someone_elses_task(self):
        self.login_as()
        response = self.client.post("/tasks/3/status", data={"status": "pendiente", "csrf": "csrf-test"})
        self.assertEqual(response.status_code, 403)
        with self.app.state.sessions() as db:
            self.assertEqual(db.get(Task, 3).status, "completada")

    def test_valid_update_persists_and_unknown_status_is_rejected(self):
        self.login_as()
        self.assertEqual(self.client.post("/tasks/1/status", data={"status": "completada", "csrf": "csrf-test"}).status_code, 303)
        self.assertEqual(self.client.post("/tasks/1/status", data={"status": "inventado", "csrf": "csrf-test"}).status_code, 400)
        with self.app.state.sessions() as db:
            self.assertEqual(db.get(Task, 1).status, "completada")

    def test_csrf_blocks_mutation_and_logout(self):
        self.login_as()
        self.assertEqual(self.client.post("/tasks/1/status", data={"status": "completada", "csrf": "incorrecto"}).status_code, 403)
        self.assertEqual(self.client.post("/logout", data={"csrf": "incorrecto"}).status_code, 403)

    def test_admin_creates_task_and_html_is_escaped(self):
        self.login_as(ADMIN_ID, "administrador")
        self.assertEqual(self.client.get("/admin").status_code, 200)
        response = self.client.post("/admin/tasks", data={"title": "<script>alert(1)</script>", "description": "Prueba", "assignee_id": USER_ID, "csrf": "csrf-test"})
        self.assertEqual(response.status_code, 303)
        page = self.client.get("/tasks").text
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>", page)
        self.assertIn("Revisar las evidencias", page)

    def test_admin_rejects_blank_title_and_nonassignable_account(self):
        self.login_as(ADMIN_ID, "administrador")
        for title, assignee in [("   ", USER_ID), ("Tarea", ADMIN_ID), ("Tarea", "inexistente")]:
            self.assertEqual(self.client.post("/admin/tasks", data={"title": title, "assignee_id": assignee, "csrf": "csrf-test"}).status_code, 400)

    def test_session_expiry(self):
        self.login_as(expires=int(time.time()) - 1)
        self.assertEqual(self.client.get("/tasks").status_code, 401)

    def test_logout_revokes_session_before_redirect_to_keycloak(self):
        self.login_as()
        response = self.client.post("/logout", data={"csrf": "csrf-test"})
        self.assertEqual(response.status_code, 303)
        self.assertIn("/protocol/openid-connect/logout?", response.headers["location"])
        self.assertEqual(self.client.get("/tasks").status_code, 401)
        # Reutilizar una cookie anterior tampoco recupera la sesión.
        self.client.cookies.set("gestor_session", "opaque-session")
        self.assertEqual(self.client.get("/tasks").status_code, 401)

    def prepare_callback(self, nonce_override=None, roles=None):
        response = self.client.get("/login")
        query = parse_qs(urlparse(response.headers["location"]).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        state = query["state"][0]
        with self.app.state.sessions() as db:
            attempt = db.get(LoginAttempt, digest(state))
            claims = {"sub": USER_ID, "preferred_username": "usuario", "name": "Ariel Usuario",
                      "exp": int(time.time()) + 900, "nonce": nonce_override or attempt.nonce,
                      "realm_access": {"roles": ["usuario"] if roles is None else roles}}
        self.app.state.oidc.exchange = AsyncMock(return_value=("verified-id-token", claims))
        return state

    def test_oidc_callback_creates_session_and_cannot_be_replayed(self):
        state = self.prepare_callback()
        response = self.client.get("/auth/callback", params={"state": state, "code": "one-use-code"})
        self.assertEqual(response.status_code, 303)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertEqual(self.client.get("/tasks").status_code, 200)
        self.client.cookies.set("gestor_login", state, path="/auth")
        self.assertEqual(self.client.get("/auth/callback", params={"state": state, "code": "one-use-code"}).status_code, 400)

    def test_oidc_callback_rejects_wrong_state_nonce_or_missing_role(self):
        state = self.prepare_callback(nonce_override="attacker")
        self.assertEqual(self.client.get("/auth/callback", params={"state": "forged", "code": "x"}).status_code, 400)
        self.assertEqual(self.client.get("/auth/callback", params={"state": state, "code": "x"}).status_code, 502)
        state = self.prepare_callback(roles=[])
        self.assertEqual(self.client.get("/auth/callback", params={"state": state, "code": "x"}).status_code, 403)


class TokenValidationTests(unittest.TestCase):
    def test_signed_token_requires_correct_signature_issuer_audience_and_expiry(self):
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
        public_jwk["kid"] = "test-key"
        jwks = {"keys": [public_jwk]}
        settings = Settings(client_secret="test-only-secret")
        oidc = OIDC(settings)
        claims = {"sub": USER_ID, "aud": settings.client_id, "iss": settings.issuer,
                  "iat": int(time.time()), "exp": int(time.time()) + 60, "nonce": "n"}
        encode = lambda payload, key=private_key: jwt.encode(payload, key, algorithm="RS256", headers={"kid": "test-key"})
        self.assertEqual(oidc.validate(encode(claims), jwks)["sub"], USER_ID)
        for change in [{"aud": "another-client"}, {"iss": "https://attacker.test"}, {"exp": int(time.time()) - 5}]:
            with self.subTest(change=change), self.assertRaises(jwt.PyJWTError):
                oidc.validate(encode({**claims, **change}), jwks)
        with self.assertRaises(jwt.PyJWTError):
            oidc.validate(encode(claims, rsa.generate_private_key(public_exponent=65537, key_size=2048)), jwks)


if __name__ == "__main__":
    unittest.main()
