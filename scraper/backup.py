#!/usr/bin/env python3
"""Backup diario de Postgres a Google Drive (F6).

1. `pg_dump -Fc` de DATABASE_URL a `backups/stalvi-<fecha>.dump` (comprimido).
2. Comprueba que el dump se puede leer (`pg_restore --list`).
3. Lo sube con rclone a BACKUP_REMOTE (p. ej. `gdrive:stalvi-backups`).
4. Borra en Drive los dumps de más de BACKUP_RETENTION_DAYS días y en local
   deja solo los BACKUP_LOCAL_KEEP más recientes.
5. Avisa por Telegram si algo falla (y, si DAILY_REPORT≠0, también si va bien).

Uso (desde la raíz del repo):
    python scraper/backup.py                  # backup completo
    python scraper/backup.py --no-upload      # solo dump local (sin rclone)
    python scraper/backup.py --restore-test   # restaura el último dump en una BD
                                              # temporal, compara conteos y la borra

Requisitos en la VPS: `postgresql-client` (pg_dump/pg_restore ≥ versión del
servidor) y `rclone` configurado con RCLONE_CONFIG=<repo>/.config/rclone.conf.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import logging
import os
from pathlib import Path
import subprocess
import sys
from typing import List

from dotenv import load_dotenv
import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from daily import REPO, TZ, send_alert  # noqa: E402

logger = logging.getLogger('backup')
BACKUPS = REPO / 'backups'
# Tablas cuyo conteo se compara al probar la restauración.
CHECK_TABLES = ['products', 'price_history', 'product_availability', 'regional_price_history', 'profiles',
                'shopping_lists']


def run(cmd: List[str], **kwargs) -> subprocess.CompletedProcess:
    """Ejecuta un comando y lanza RuntimeError con la cola de stderr si falla."""
    proc = subprocess.run(cmd, capture_output=True, text=True, **kwargs)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
        raise RuntimeError(f"{Path(cmd[0]).name} salió con {proc.returncode}: {' | '.join(tail)}")
    return proc


def dump(dsn: str, now: datetime) -> Path:
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / f"stalvi-{now.strftime('%Y-%m-%d')}.dump"
    partial = target.with_suffix('.dump.partial')
    run(['pg_dump', '--format=custom', '--compress=6', '--no-owner', '--file', str(partial), dsn])
    run(['pg_restore', '--list', str(partial)])  # un dump truncado no pasa de aquí
    partial.replace(target)
    return target


def upload(path: Path, remote: str, retention_days: int) -> None:
    run(['rclone', 'copy', str(path), remote, '--retries', '5', '--low-level-retries', '10'], timeout=3600)
    # Solo ficheros nuestros (stalvi-*.dump) y más viejos que la retención.
    run(['rclone', 'delete', remote, '--min-age', f'{retention_days}d', '--include', 'stalvi-*.dump'],
        timeout=600)


def prune_local(keep: int) -> List[str]:
    dumps = sorted(BACKUPS.glob('stalvi-*.dump'))
    old = dumps[:-keep] if keep > 0 else dumps
    for path in old:
        path.unlink()
    return [p.name for p in old]


def counts(dsn: str) -> dict:
    result = {}
    with psycopg.connect(dsn) as conn:
        for table in CHECK_TABLES:
            exists = conn.execute('SELECT to_regclass(%s)', (table,)).fetchone()[0]
            if exists:
                result[table] = conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
    return result


# Parámetros que emite pg_restore ≥17 y que un servidor 16 no reconoce.
NEWER_SETTINGS = ('SET transaction_timeout',)


def restore(dump_path: Path, target_dsn: str) -> None:
    """Restaura un dump en target_dsn aunque el cliente sea más nuevo que el servidor.

    La VPS tiene pg_dump/pg_restore 18 (Ubuntu) y el servidor es Postgres 16 (Docker):
    pg_restore directo falla con «unrecognized configuration parameter
    transaction_timeout». Se genera el SQL, se quitan esas líneas y se aplica con psql.
    """
    sql = subprocess.Popen(['pg_restore', '--no-owner', '--file', '-', str(dump_path)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    psql = subprocess.Popen(['psql', '--quiet', '--no-psqlrc', '-v', 'ON_ERROR_STOP=1', '--dbname', target_dsn],
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    for line in sql.stdout:
        if not line.startswith(NEWER_SETTINGS):
            psql.stdin.write(line)
    psql.stdin.close()
    psql_err, sql_err = psql.stderr.read(), sql.stderr.read()
    if sql.wait() != 0 or psql.wait() != 0:
        detail = (psql_err or sql_err).strip().splitlines()[-3:]
        raise RuntimeError(f"Restauración fallida: {' | '.join(detail)}")


def restore_test(dsn: str) -> dict:
    """Restaura el último dump en `stalvi_restore_test` y compara conteos con producción."""
    dumps = sorted(BACKUPS.glob('stalvi-*.dump'))
    if not dumps:
        raise RuntimeError('No hay dumps locales en backups/')
    latest = dumps[-1]
    params = conninfo_to_dict(dsn)
    scratch = 'stalvi_restore_test'
    admin = make_conninfo(**{**params, 'dbname': 'postgres'})
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS {scratch}')
        conn.execute(f'CREATE DATABASE {scratch}')
    try:
        target = make_conninfo(**{**params, 'dbname': scratch})
        restore(latest, target)
        restored, live = counts(target), counts(dsn)
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS {scratch}')
    # El dump es de antes; producción solo puede tener igual o más filas.
    behind = {t: (restored.get(t), n) for t, n in live.items() if restored.get(t) is None or restored[t] > n}
    if behind or not restored.get('products'):
        raise RuntimeError(f'Restauración incoherente: {behind or restored}')
    return {'dump': latest.name, 'restored': restored, 'live': live}


def main(argv=None) -> int:
    load_dotenv(REPO / '.env')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s', datefmt='%H:%M:%S')
    parser = argparse.ArgumentParser(description='Backup diario de Postgres a Google Drive')
    parser.add_argument('--no-upload', action='store_true', help='Solo dump local, sin rclone')
    parser.add_argument('--restore-test', action='store_true', help='Probar a restaurar el último dump y salir')
    args = parser.parse_args(argv)
    dsn = os.environ['DATABASE_URL']
    os.environ.setdefault('RCLONE_CONFIG', str(REPO / '.config' / 'rclone.conf'))
    now = datetime.now(TZ)

    if args.restore_test:
        result = restore_test(dsn)
        logger.info('Restauración correcta de %s: %s', result['dump'], result['restored'])
        return 0

    remote = os.getenv('BACKUP_REMOTE', 'gdrive:stalvi-backups')
    path = dump(dsn, now)
    size_mb = path.stat().st_size / 1e6
    logger.info('Dump %s (%.1f MB)', path.name, size_mb)
    if not args.no_upload:
        upload(path, remote, int(os.getenv('BACKUP_RETENTION_DAYS', '14')))
        logger.info('Subido a %s', remote)
    removed = prune_local(int(os.getenv('BACKUP_LOCAL_KEEP', '2')))
    if removed:
        logger.info('Borrados en local: %s', ', '.join(removed))
    if os.getenv('DAILY_REPORT', '1') != '0' and not args.no_upload:
        send_alert(f'💾 Stalvi · backup {now.date()} subido a {remote} ({size_mb:.0f} MB)')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:  # cualquier fallo: avisar y salir con error para systemd
        logger.exception('Backup fallido')
        send_alert(f'❌ Stalvi · backup fallido: {type(error).__name__}: {error}')
        sys.exit(1)
