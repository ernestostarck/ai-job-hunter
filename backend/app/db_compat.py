"""G-F: compatibilidad entre las migraciones de esta imagen y la revisión actual de la base.

Se ejecuta antes de `alembic upgrade head` (servicio migrate) y desde Deploy-Local.ps1 / Start-Local.ps1:

- la base sin tabla alembic_version (instalación nueva) es compatible: se migrará desde cero;
- la revisión de la base debe existir en las migraciones de la imagen; si no existe, la base está por delante (o en
  otra rama) y NO se continúa: nunca se hace downgrade ni se recrean tablas;
- la imagen debe tener una sola cabeza; con --expect-head se exige además que esa cabeza sea la esperada.

Solo lee (SELECT version_num). Imprime un JSON y sale con 0 (compatible) o 2 (incompatible).
Uso: python -m app.db_compat [--expect-head REVISION]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parent.parent


def image_script() -> ScriptDirectory:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return ScriptDirectory.from_config(config)


def current_revision(url) -> str | None:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            if not inspect(connection).has_table("alembic_version"):
                return None
            return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    finally:
        engine.dispose()


def evaluate(script: ScriptDirectory, current: str | None, expect_head: str | None = None) -> dict:
    """Decide sin tocar la base. Devuelve {"compatible", "current", "head", "pending", "reason"}."""
    heads = script.get_heads()
    result = {"compatible": False, "current": current, "head": heads[0] if len(heads) == 1 else None, "pending": [], "reason": None}
    if len(heads) != 1:
        result["reason"] = f"La imagen tiene {len(heads)} cabezas de migración ({', '.join(heads)}); debe tener exactamente una"
        return result
    head = heads[0]
    if expect_head and head != expect_head:
        result["reason"] = f"La imagen llega a {head}, pero se esperaba {expect_head}"
        return result
    if current is not None:
        try:
            known = script.get_revision(current)
        except CommandError:
            known = None
        if known is None:
            result["reason"] = (f"La base está en {current}, una revisión que esta imagen no conoce (base por delante o en otra rama). "
                                "No se migra ni se hace downgrade: despliega una imagen que incluya esa migración.")
            return result
    pending = [rev.revision for rev in script.iterate_revisions(head, current or "base")]
    pending.reverse()
    if current is not None and current not in {rev.revision for rev in script.iterate_revisions(head, "base")}:
        result["reason"] = f"La base está en {current}, que no es antecesora de la cabeza {head} de esta imagen"
        return result
    result.update(compatible=True, pending=pending)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--expect-head", default=None)
    args = parser.parse_args(argv)
    from .core.config import settings
    result = evaluate(image_script(), current_revision(settings.database_url), args.expect_head)
    print(json.dumps(result, ensure_ascii=False))
    if not result["compatible"]:
        print(f"Incompatible: {result['reason']}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
