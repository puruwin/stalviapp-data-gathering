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


def load_confirmed(conn) -> Dict[str, Set[FrozenSet[str]]]:
    """Pares que los usuarios marcaron como "es lo mismo", por nivel.

    Un par idéntico también vale para el nivel equivalente (que lo incluye).
    """
    confirmed: Dict[str, Set[FrozenSet[str]]] = {"identico": set(), "equivalente": set()}
    exists = conn.execute("SELECT to_regclass('match_feedback') IS NOT NULL").fetchone()[0]
    if not exists:
        return confirmed
    rows = conn.execute("SELECT product_a, product_b, verdict FROM match_feedback "
                        "WHERE verdict IN ('identico', 'equivalente')")
    for a, b, verdict in rows:
        pair = frozenset((a, b))
        confirmed["equivalente"].add(pair)
        if verdict == "identico":
            confirmed["identico"].add(pair)
    return confirmed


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


def feedback_report(conn) -> dict:
    """Cifras para medir si el feedback de usuarios mejora el emparejado (F8).

    - nuevos: "es lo mismo" sobre pares que el job no juntaba → recall que gana.
    - confirmados: "es lo mismo" sobre pares que ya juntaba.
    - errores: "no es equivalente" sobre pares que juntaba → precisión.
    - listas: de los productos que hay en listas, cuántos tienen pareja en otra
      cadena (cobertura donde importa; no es recall, que exige revisar a mano).
    """
    from psycopg.rows import dict_row
    cur = conn.cursor(row_factory=dict_row)
    weeks = cur.execute("""
        SELECT to_char(date_trunc('week', created_at), 'YYYY-MM-DD') AS semana,
               count(*) FILTER (WHERE verdict <> 'distinto' AND job_tier IS NULL) AS nuevos,
               count(*) FILTER (WHERE verdict <> 'distinto' AND job_tier IS NOT NULL) AS confirmados,
               count(*) FILTER (WHERE verdict = 'distinto' AND job_tier IS NOT NULL) AS errores,
               count(*) FILTER (WHERE verdict = 'distinto' AND job_tier IS NULL) AS vetos_sin_efecto,
               count(DISTINCT user_id) AS usuarios
        FROM match_feedback GROUP BY 1 ORDER BY 1""").fetchall()
    coverage = cur.execute("""
        WITH listed AS (SELECT DISTINCT i.product_id, p.supermarket
                        FROM shopping_list_items i JOIN products p ON p.id = i.product_id)
        SELECT count(*) AS productos,
               count(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM product_group_members m
                   JOIN product_group_members o ON o.group_id = m.group_id
                   JOIN products q ON q.id = o.product_id AND q.supermarket <> l.supermarket
                   WHERE m.product_id = l.product_id AND m.tier = 'identico')) AS con_identico,
               count(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM product_group_members m
                   JOIN product_group_members o ON o.group_id = m.group_id
                   JOIN products q ON q.id = o.product_id AND q.supermarket <> l.supermarket
                   WHERE m.product_id = l.product_id)) AS con_pareja
        FROM listed l""").fetchone()
    return {"semanas": weeks, "listas": coverage}
