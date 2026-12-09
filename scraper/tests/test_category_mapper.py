"""El mapper solo reescribe el JSON (y su `updated_at`) si cambian los mapeos."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scrapers.categories import mapper as mapper_mod
from scrapers.categories.mapper import CategoryMapper
from scrapers.models import Category


def _mapper(monkeypatch, tmp_path):
    monkeypatch.setattr(mapper_mod, "MAPPINGS_DIR", tmp_path)
    return CategoryMapper("prueba")


def test_no_reescribe_si_los_mapeos_no_cambian(monkeypatch, tmp_path):
    cat = Category(id="1", name="Leche", parent_name="Lácteos", link="")
    m = _mapper(monkeypatch, tmp_path)
    m._save_mapping(cat, "lacteos.leche", "auto", 0.8)
    m.save_mappings()
    path = tmp_path / "prueba.json"
    first = json.loads(path.read_text(encoding="utf-8"))["updated_at"]

    # Un run siguiente vuelve a inferir lo mismo y marca el mapper como sucio.
    m2 = _mapper(monkeypatch, tmp_path)
    m2._save_mapping(cat, "lacteos.leche", "auto", 0.8)
    m2.save_mappings()
    assert json.loads(path.read_text(encoding="utf-8"))["updated_at"] == first

    # Un cambio real sí se guarda.
    m3 = _mapper(monkeypatch, tmp_path)
    m3._save_mapping(cat, "lacteos.leche_sin_lactosa", "auto", 0.9)
    m3.save_mappings()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["mappings"][0]["master_id"] == "lacteos.leche_sin_lactosa"
    assert data["updated_at"] != first
