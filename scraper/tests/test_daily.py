"""Tests del orquestador diario: aislamiento por cadena, cobertura, alertas y retención."""
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily  # noqa: E402
from daily import Chain  # noqa: E402

# Conector falso: se comporta según el nombre de la cadena.
FAKE = r'''
import json, sys, time
args = sys.argv[1:]
market = args[1]
report = args[args.index("--report") + 1]
if market == "ok":
    json.dump({"status": "ok", "unique_products": 900, "persistence": {"new": 1}}, open(report, "w"))
elif market == "blocked":
    json.dump({"status": "failed", "unique_products": 0, "blocked": True, "error": "Akamai 403"}, open(report, "w"))
    sys.exit(1)
elif market == "lies":
    json.dump({"status": "failed", "unique_products": 10}, open(report, "w"))
elif market == "crash":
    raise SystemExit(3)
elif market == "slow":
    time.sleep(30)
'''


@pytest.fixture
def fake(tmp_path):
    script = tmp_path / 'fake_main.py'
    script.write_text(FAKE)
    return [sys.executable, str(script)]


def chain(name, timeout=1):
    return Chain(name, lambda d, prov, w: ['scrape', name], timeout)


def test_chain_ok(tmp_path, fake):
    r = daily.run_chain(chain('ok'), tmp_path, '03', 1, False, fake)
    assert r['status'] == 'ok' and r['unique_products'] == 900 and r['persistence'] == {'new': 1}


@pytest.mark.parametrize('name, fragment', [
    ('blocked', 'Akamai'), ('lies', "status='failed'"), ('crash', 'código de salida 3')])
def test_chain_failures_are_isolated(tmp_path, fake, name, fragment):
    r = daily.run_chain(chain(name), tmp_path, '03', 1, False, fake)
    assert r['status'] == 'failed' and fragment in r['error']


def test_chain_timeout(tmp_path, fake):
    r = daily.run_chain(chain('slow', timeout=0.02), tmp_path, '03', 1, False, fake)
    assert r['status'] == 'failed' and 'tiempo máximo' in r['error']


def test_stale_report_is_not_reused(tmp_path, fake):
    (tmp_path / 'crash').mkdir()
    (tmp_path / 'crash' / 'report.json').write_text(json.dumps({'status': 'ok', 'unique_products': 5}))
    assert daily.run_chain(chain('crash'), tmp_path, '03', 1, False, fake)['status'] == 'failed'


def write_summary(root, day, chains, dry_run=False):
    (root / day).mkdir(parents=True)
    (root / day / 'summary.json').write_text(json.dumps({'dry_run': dry_run, 'chains': chains}))


def test_previous_counts_uses_last_good_run(tmp_path):
    write_summary(tmp_path, '2026-12-01', [{'chain': 'consum', 'status': 'ok', 'unique_products': 9000},
                                           {'chain': 'dia', 'status': 'ok', 'unique_products': 7000}])
    write_summary(tmp_path, '2026-12-02', [{'chain': 'consum', 'status': 'ok', 'unique_products': 9100},
                                           {'chain': 'dia', 'status': 'failed', 'unique_products': 0}])
    write_summary(tmp_path, '2026-12-03', [{'chain': 'consum', 'status': 'ok', 'unique_products': 1}], dry_run=True)
    write_summary(tmp_path, '2026-12-04', [{'chain': 'consum', 'status': 'ok', 'unique_products': 2}])
    assert daily.previous_counts(tmp_path, '2026-12-04') == {'consum': 9100, 'dia': 7000}


def test_coverage_drop_degrades():
    rows = [{'chain': 'consum', 'status': 'ok', 'unique_products': 8000},
            {'chain': 'aldi', 'status': 'ok', 'unique_products': 2850}]
    daily.check_coverage(rows, {'consum': 9100, 'aldi': 2900}, 0.10)
    assert rows[0]['status'] == 'degraded' and '-12%' in rows[0]['error']
    assert rows[1]['status'] == 'ok'


def test_alert_text():
    summary = {'date': '2026-12-04', 'province': '03', 'run_dir': '/r', 'chains': [
        {'chain': 'mercadona', 'status': 'ok', 'unique_products': 4800},
        {'chain': 'dia', 'status': 'failed', 'blocked': True, 'error': 'Akamai 403'}]}
    text = daily.format_alert(summary)
    assert '❌ dia: bloqueado (antibot) · Akamai 403' in text and '✅ mercadona: 4800' in text
    summary['chains'].pop()
    assert daily.format_alert(summary) is None


def test_prune_runs(tmp_path):
    for day in ('2026-11-20', '2026-11-27', '2026-11-28', '2026-12-04', 'notas'):
        (tmp_path / day).mkdir()
    removed = daily.prune_runs(tmp_path, 7, datetime(2026, 12, 4, 5))
    assert removed == ['2026-11-20', '2026-11-27']
    assert sorted(p.name for p in tmp_path.iterdir()) == ['2026-11-28', '2026-12-04', 'notas']


def test_main_runs_every_chain_and_fails_on_any_failure(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(daily, 'MAIN', fake)
    monkeypatch.setattr(daily.run_chain, '__defaults__', (fake,))
    monkeypatch.setattr(daily, 'CHAINS', {n: chain(n) for n in ('blocked', 'ok')})
    sent = []
    monkeypatch.setattr(daily, 'send_alert', lambda text: sent.append(text) or True)
    code = daily.main(['--chains', 'blocked,ok', '--runs-dir', str(tmp_path), '--dry-run'])
    summary = json.loads(next(tmp_path.glob('*/summary.json')).read_text())
    assert code == 1 and [r['status'] for r in summary['chains']] == ['failed', 'ok']
    assert 'embeddings' not in summary and len(sent) == 1 and sent[0].startswith('⚠️')


def test_main_rejects_unknown_chain(tmp_path):
    with pytest.raises(SystemExit):
        daily.main(['--chains', 'carrefour', '--runs-dir', str(tmp_path)])


def test_second_run_same_day_keeps_previous_summary(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(daily.run_chain, '__defaults__', (fake,))
    monkeypatch.setattr(daily, 'CHAINS', {'ok': chain('ok')})
    runs = tmp_path / 'runs'
    for _ in range(2):
        assert daily.main(['--chains', 'ok', '--runs-dir', str(runs), '--dry-run']) == 0
    files = sorted(p.name for p in next(runs.iterdir()).glob('summary*.json'))
    assert len(files) == 2 and 'summary.json' in files


def test_report_lists_changes_per_chain():
    summary = {'date': '2026-12-05', 'province': '03', 'run_dir': '/r', 'chains': [
        {'chain': 'mercadona', 'status': 'ok', 'unique_products': 4696, 'duration_s': 62,
         'persistence': {'new': 4, 'price_changed': 31, 'history_added': 47, 'no_longer_available': 6}},
        {'chain': 'consum', 'status': 'ok', 'unique_products': 10588, 'duration_s': 1563,
         'persistence': {'new': 0, 'price_changed': 0}, 'availability': {'history_added': 0}}]}
    text = daily.format_report(summary)
    assert text.startswith('🛒')
    assert '✅ mercadona (1 min): 4696 productos · 4 nuevos, 31 precios cambiados, 47 cambios por zona, 6 retirados' in text
    assert '✅ consum (26 min): 10588 productos · 0 nuevos, 0 precios cambiados, 0 cambios por zona' in text
    assert 'Informe' not in text


def test_daily_postal_codes_limit_zoned_and_regional_chains(monkeypatch, tmp_path):
    monkeypatch.setenv('DAILY_POSTAL_CODES', '03530,03501')
    assert daily.CHAINS['masymas'].args(tmp_path, '03', 2)[-2:] == ['--postal-codes', '03530,03501']
    assert '--postal-codes' in daily.CHAINS['consum'].args(tmp_path, '03', 2)
    assert '--postal-codes' not in daily.CHAINS['aldi'].args(tmp_path, '03', 2)
    monkeypatch.delenv('DAILY_POSTAL_CODES')
    assert '--postal-codes' not in daily.CHAINS['masymas'].args(tmp_path, '03', 2)


def test_partial_failure_reports_saved_data():
    summary = {'date': '2026-12-06', 'province': '03', 'run_dir': '/r', 'chains': [
        {'chain': 'dia', 'status': 'failed', 'duration_s': 900, 'unique_products': 7600,
         'error': '3 categorías fallidas (tolerado)', 'persistence': {'new': 10, 'price_changed': 5}}]}
    text = daily.format_report(summary)
    assert text.startswith('⚠️')
    assert '❌ dia (15 min): 3 categorías fallidas (tolerado) · guardados 7600 productos (10 nuevos, 5 precios cambiados)' in text
    assert daily.persisted(summary['chains'][0]) and not daily.persisted({'persistence': 'skipped'})


def test_fresh_archives_todays_checkpoints(tmp_path):
    (tmp_path / 'consum' / 'data').mkdir(parents=True)
    (tmp_path / 'consum' / 'data' / 'zones.json').write_text('[]')
    moved = daily.archive_checkpoints(tmp_path, ['consum', 'aldi'], datetime(2026, 12, 5, 20, 55, 39))
    assert moved == ['consum']
    assert not (tmp_path / 'consum' / 'data').exists()
    assert (tmp_path / 'consum' / 'data-prev-205539' / 'zones.json').exists()


def test_informe_con_emparejado():
    import daily
    summary = {'date': '2026-12-07', 'province': '03', 'run_dir': '/tmp/x',
               'chains': [{'chain': 'consum', 'status': 'ok', 'unique_products': 10, 'duration_s': 60}],
               'embeddings': {'status': 'ok'},
               'matching': {'status': 'ok', 'groups': {'identico': 5400, 'equivalente': 6500}, 'duration_s': 120}}
    text = daily.format_report(summary)
    assert '5400 idénticos' in text and '6500 equivalentes' in text
    assert daily.format_alert(summary) is None
    summary['matching'] = {'status': 'failed', 'exit_code': 1}
    assert 'emparejado' in daily.format_alert(summary)
