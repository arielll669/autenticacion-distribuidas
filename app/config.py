import os
from dataclasses import dataclass, field

from sqlalchemy import URL


def database_url():
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    return URL.create(
        "postgresql+psycopg", username=os.getenv("DB_USER", "gestor"),
        password=os.getenv("DB_PASSWORD", ""), host=os.getenv("DB_HOST", "postgres"),
        port=5432, database=os.getenv("DB_NAME", "gestor"),
    )


@dataclass(frozen=True)
class Settings:
    database_url: object = field(default_factory=database_url)
    app_url: str = field(default_factory=lambda: os.getenv("APP_URL", "http://localhost:8000").rstrip("/"))
    public_url: str = field(default_factory=lambda: os.getenv("OIDC_PUBLIC_URL", "http://localhost:8180").rstrip("/"))
    internal_url: str = field(default_factory=lambda: os.getenv("OIDC_INTERNAL_URL", "http://keycloak:8080").rstrip("/"))
    realm: str = field(default_factory=lambda: os.getenv("OIDC_REALM", "gestor-tareas"))
    client_id: str = field(default_factory=lambda: os.getenv("OIDC_CLIENT_ID", "gestor-web"))
    client_secret: str = field(default_factory=lambda: os.getenv("OIDC_CLIENT_SECRET", ""))
    cookie_secure: bool = field(default_factory=lambda: os.getenv("COOKIE_SECURE", "false").lower() == "true")

    @property
    def issuer(self):
        return f"{self.public_url}/realms/{self.realm}"

    @property
    def internal_issuer(self):
        return f"{self.internal_url}/realms/{self.realm}"

    @property
    def callback_url(self):
        return f"{self.app_url}/auth/callback"
