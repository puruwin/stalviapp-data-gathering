"""Persistencia del emparejado (F7): categorías por reglas, grupos y vetos."""

from __future__ import annotations

from typing import Dict, FrozenSet, Iterable, List, Set

from .matcher import Group, Item


def load_vetoes(conn) -> Set[FrozenSet[str]]:
    """Pares marcados como "no es equivalente". Vacío si la tabla aún no existe."""
    exists = conn.execute("SELECT to_regclass('match_feedback') IS NOT NULL").fetchone()[0]
    if not exists:
        return set()
    rows = conn.execute("SELECT product_a, product_b FROM match_feedback WHERE verdict = 'distinto'")
    return {frozenset(r) for r in rows}


def save_groups(conn, items: Dict[str, Item], groups: Dict[str, List[Group]]) -> None:
    """Sustituye categorías y grupos en una sola transacción (el llamador hace commit)."""
    with conn.cursor() as cur:
        cur.executemany("UPDATE products SET match_category = %s WHERE id = %s",
                        [(it.master_category, it.id) for it in items.values()])
        cur.execute("TRUNCATE product_group_members, product_groups RESTART IDENTITY")
        for tier, tier_groups in groups.items():
            for group in tier_groups:
                categories = {items[m].master_category for m in group.members}
                category = categories.pop() if len(categories) == 1 else None
                cur.execute("INSERT INTO product_groups (tier, master_category_id) VALUES (%s, %s) RETURNING id",
                            (tier, category))
                gid = cur.fetchone()[0]
                cur.executemany(
                    "INSERT INTO product_group_members (group_id, product_id, tier) VALUES (%s, %s, %s)",
                    [(gid, m, tier) for m in group.members])
