"""G-B: próximo intento de cada correo en la cola de sincronización de Gmail.

Aditiva: agrega la columna nullable next_attempt_at a email_sync_items (y un índice para buscar los correos que ya
corresponde reintentar). No modifica filas existentes: NULL significa «disponible ahora», que es exactamente como G-A
trataba cada pendiente, así que las filas previas conservan su comportamiento.

Reversible: el downgrade quita el índice y la columna. Solo se pierde la hora programada de reintento (no correos
ni intentos): con el código de G-A los pendientes simplemente se reintentarían en la pasada siguiente.
"""
from alembic import op
import sqlalchemy as sa


revision = "0020_email_sync_next_attempt"
down_revision = "0019_email_sync_items"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("email_sync_items", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_email_sync_items_due", "email_sync_items", ["integration_id", "state", "next_attempt_at"])


def downgrade():
    op.drop_index("ix_email_sync_items_due", table_name="email_sync_items")
    op.drop_column("email_sync_items", "next_attempt_at")
