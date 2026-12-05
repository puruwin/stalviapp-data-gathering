"""Tests de la lógica pura de persistencia (sin BD)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from db import _price_eq


def test_price_eq_both_none():
    assert _price_eq(None, None) is True


def test_price_eq_one_none():
    assert _price_eq(None, 1.0) is False
    assert _price_eq(1.0, None) is False


def test_price_eq_equal_within_cents():
    assert _price_eq(1.20, 1.201) is True
    assert _price_eq(1.999, 2.0) is True


def test_price_eq_different():
    assert _price_eq(1.20, 1.25) is False


def test_price_eq_half_cent_matches_postgres_rounding():
    # Masymas: 7.39 €/kg × 0,5 kg = 3.695 → la BD guarda 3.70.
    from decimal import Decimal
    assert _price_eq(Decimal('3.70'), 7.39 * 0.5) is True
    assert _price_eq(Decimal('0.72'), 7.15 * 0.1) is True
    assert _price_eq(Decimal('16.13'), 10.75 * 1.5) is True
    assert _price_eq(Decimal('3.70'), 3.69) is False
