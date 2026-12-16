"""Marca de ambito de la base de datos (SPEC-013, D-39)."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_storage_realm"
down_revision: str | None = "0004_event_processor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "TAMBITOALMACEN"


def upgrade() -> None:
    # La guarda de ambito crea la tabla antes de migrar; aqui solo si aun no existe.
    if sa.inspect(op.get_bind()).has_table(TABLE):
        return
    op.create_table(
        TABLE,
        sa.Column("CAMBITO", sa.Integer(), primary_key=True),
        sa.Column("IDENTIDAD", sa.String(200), nullable=False),
        sa.Column("FRECLAMO", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    # La marca de ambito se conserva: borrarla permitiria que otro ambito adoptara la
    # base (D-39, nunca se reasigna). La guarda y un upgrade posterior la reutilizan.
    pass
