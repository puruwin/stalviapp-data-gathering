"""Tests del backup: retención local y aviso cuando falla un paso."""
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup  # noqa: E402


def test_prune_local_keeps_latest(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, 'BACKUPS', tmp_path)
    for day in ('2026-12-01', '2026-12-02', '2026-12-03'):
        (tmp_path / f'stalvi-{day}.dump').write_text('x')
    (tmp_path / 'otra-cosa.dump').write_text('x')
    assert backup.prune_local(2) == ['stalvi-2026-12-01.dump']
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        'otra-cosa.dump', 'stalvi-2026-12-02.dump', 'stalvi-2026-12-03.dump']


def test_run_reports_tool_error_without_command_line():
    with pytest.raises(RuntimeError) as error:
        backup.run([sys.executable, '-c', 'import sys; sys.stderr.write("conexión rechazada\\n"); sys.exit(2)'])
    assert 'salió con 2' in str(error.value) and 'conexión rechazada' in str(error.value)


def test_dump_keeps_partial_out_of_place_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, 'BACKUPS', tmp_path)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd[0])
        if cmd[0] == 'pg_restore':
            raise RuntimeError('dump truncado')

    monkeypatch.setattr(backup, 'run', fake_run)
    with pytest.raises(RuntimeError):
        backup.dump('postgresql://x', datetime(2026, 12, 6, 6, 30))
    assert calls == ['pg_dump', 'pg_restore']
    assert not (tmp_path / 'stalvi-2026-12-06.dump').exists()


def test_restore_filters_settings_unknown_to_older_server(tmp_path, monkeypatch):
    # pg_restore falso que emite el SET de Postgres 18; psql falso que falla si lo recibe.
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'pg_restore').write_text('#!/bin/sh\nprintf "SET transaction_timeout = 0;\\nCREATE TABLE t();\\n"\n')
    (bin_dir / 'psql').write_text(f'#!/bin/sh\ncat > {tmp_path}/applied.sql\n'
                                  f'grep -q transaction_timeout {tmp_path}/applied.sql && exit 3\nexit 0\n')
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)
    monkeypatch.setenv('PATH', f"{bin_dir}:{__import__('os').environ['PATH']}")
    backup.restore(tmp_path / 'x.dump', 'postgresql://x')
    assert (tmp_path / 'applied.sql').read_text() == 'CREATE TABLE t();\n'
