"""Fase 9: rol de base de datos con privilegios mínimos para la API (idempotente; lo ejecuta el servicio migrate).

El rol de la API:
- no es dueño de nada: no puede crear, alterar ni borrar tablas, ni desactivar los triggers de solo inserción;
- solo lee/escribe datos (SELECT/INSERT/UPDATE/DELETE), y en las tablas de historial y auditoría solo SELECT/INSERT
  (doble barrera junto con los triggers);
- tiene límites de conexiones y tiempos de espera para que una consulta colgada no bloquee la base.
"""
from __future__ import annotations

import logging

import psycopg
from psycopg import sql

from .core.config import settings

logger = logging.getLogger(__name__)
APPEND_ONLY = ("audit_events", "submission_events", "application_events", "policy_decisions", "autonomy_policies")
READ_ONLY = ("alembic_version", "backup_runs")


def apply() -> list[str]:
    app = settings.postgres_app_user
    owner = settings.postgres_user
    if app == owner:
        raise SystemExit("POSTGRES_APP_USER debe ser distinto del dueño")
    url = settings.owner_database_url
    conninfo = psycopg.conninfo.make_conninfo(host=url.host, port=url.port, dbname=url.database, user=url.username,
                                              password=url.password)
    role, owner_id, db = sql.Identifier(app), sql.Identifier(owner), sql.Identifier(settings.postgres_db)
    password = sql.Literal(settings.postgres_app_password.get_secret_value())
    done = []
    with psycopg.connect(conninfo, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
            done.append("rol creado")
        statements = [
            sql.SQL("ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS "
                    "CONNECTION LIMIT 30 PASSWORD {}").format(role, password),
            sql.SQL("ALTER ROLE {} SET statement_timeout = '120s'").format(role),
            sql.SQL("ALTER ROLE {} SET lock_timeout = '15s'").format(role),
            sql.SQL("ALTER ROLE {} SET idle_in_transaction_session_timeout = '5min'").format(role),
            sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(db),
            sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(db, role),
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"),
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(role),
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role),
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(role),
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(role),
            sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(role),
            sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}")
            .format(owner_id, role),
            sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {}").format(owner_id, role),
        ]
        for table in APPEND_ONLY:
            statements.append(sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {} FROM {}").format(sql.Identifier(table), role))
        for table in READ_ONLY:
            statements.append(sql.SQL("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {} FROM {}").format(sql.Identifier(table), role))
        for statement in statements:
            conn.execute(statement)
        done.append(f"{len(statements)} permisos aplicados")
    return done


if __name__ == "__main__":
    print("Rol de la API:", ", ".join(apply()))
