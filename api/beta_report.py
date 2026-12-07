"""
F9: métrica de la beta. ¿Cuántos amigos crean su propia lista y cuánto tardan?

Sale de las tablas que ya existen (profiles, shopping_lists, shopping_list_items);
la lista de ejemplo (is_example) no cuenta como propia, pero sí lo que el
usuario añada a ella después de registrarse.

    python -m api.beta_report            # desde la raíz del repo, con DATABASE_URL

Sirve para decidir si la búsqueda por producto concreto frena (y hace falta la
lista sin marcas) antes de construirla.
"""

from __future__ import annotations

from datetime import timedelta

from .db import close_pools, owner_conn

# Lo que entra en la lista de ejemplo al registrarse lleva la misma marca de tiempo.
_GRACE = timedelta(minutes=1)

_SQL = """
SELECT p.email, p.created_at AS registered,
       (SELECT min(l.created_at) FROM shopping_lists l
         WHERE l.user_id = p.id AND NOT l.is_example) AS first_list,
       (SELECT min(i.added_at) FROM shopping_list_items i JOIN shopping_lists l ON l.id = i.list_id
         WHERE l.user_id = p.id AND (NOT l.is_example OR i.added_at > p.created_at + %s)) AS first_item,
       (SELECT count(*) FROM shopping_list_items i JOIN shopping_lists l ON l.id = i.list_id
         WHERE l.user_id = p.id AND (NOT l.is_example OR i.added_at > p.created_at + %s)) AS items,
       (SELECT count(*) FROM match_feedback f WHERE f.user_id = p.id) AS votes
FROM profiles p
ORDER BY p.created_at
"""


def _ago(start, end) -> str:
    if end is None:
        return "—"
    minutes = (end - start).total_seconds() / 60
    return f"{minutes:.0f} min" if minutes < 120 else f"{minutes / 60:.1f} h"


def main() -> None:
    with owner_conn() as conn:
        rows = conn.execute(_SQL, (_GRACE, _GRACE)).fetchall()
    close_pools()
    print(f"{'usuario':32} {'registro':16} {'1.ª lista':>10} {'1.er producto':>13} {'productos':>9} {'votos':>5}")
    for r in rows:
        print(f"{r['email'][:32]:32} {r['registered']:%Y-%m-%d %H:%M} "
              f"{_ago(r['registered'], r['first_list']):>10} {_ago(r['registered'], r['first_item']):>13} "
              f"{r['items']:>9} {r['votes']:>5}")
    total = len(rows)
    active = sum(1 for r in rows if r["first_item"] is not None)
    print(f"\n{active} de {total} usuarios han añadido algún producto por su cuenta.")


if __name__ == "__main__":
    main()
