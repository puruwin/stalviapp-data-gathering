#!/usr/bin/env python3
"""Recogida diaria de precios de Alicante (F6): `scrape-alicante`.

Ejecuta cada cadena en un proceso propio, en serie y con tiempo máximo, para que
un bloqueo o un fallo de una cadena nunca impida las demás. Al terminar:

1. calcula los embeddings de los productos nuevos (si alguna cadena persistió)
   y, con DAILY_MATCH=1, rehace los grupos de productos entre cadenas (F7);
2. compara la cobertura de cada cadena con su último run correcto;
3. escribe `runs/daily/<fecha>/summary.json` y alerta por Telegram si algo falla
   o la cobertura cae más del umbral;
4. borra las carpetas de runs más antiguas que la retención.

Contrato con los conectores: `python scraper/main.py scrape <market> ... --report R`.
Una cadena es correcta si sale con código 0 **y** su report trae `status: ok`.
Del report se leen `unique_products`, `failed_categories`, `persistence`, `error`
y `blocked` (opcional, p. ej. Dia ante Akamai).

Uso (desde la raíz del repo):
    python scraper/daily.py                       # cadenas de DAILY_CHAINS
    python scraper/daily.py --chains consum       # solo algunas
    python scraper/daily.py --dry-run             # sin persistir ni embeddings
    python scraper/daily.py --test-alert          # prueba el canal de alertas

Variables de entorno (en `.env`): DAILY_CHAINS, DAILY_PROVINCE, DAILY_RUNS_DIR,
DAILY_RETENTION_DAYS, DAILY_WORKERS, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
HEALTHCHECK_URL (opcional: ping a healthchecks.io o similar al terminar),
DAILY_MATCH (1 = emparejar tras los embeddings; requiere la migración 0007),
DAILY_MATCH_OPENAI (0 = sin OpenAI; por defecto se usa si hay OPENAI_API_KEY).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import logging
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys
import time
from typing import Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent
SCRAPER = REPO / 'scraper'
TZ = ZoneInfo('Europe/Madrid')

logger = logging.getLogger('daily')


@dataclass(frozen=True)
class Chain:
    """Cómo invocar una cadena. `args` recibe (carpeta del run, provincia, workers)."""
    name: str
    args: Callable[[Path, str, int], List[str]]
    timeout_min: float


def _scope():
    # DAILY_POSTAL_CODES (p. ej. "03530,03501") limita las cadenas con precio por
    # zona a las tiendas que sirven esos CP; si no, toda la provincia.
    codes = os.getenv('DAILY_POSTAL_CODES', '').strip()
    return ['--postal-codes', codes] if codes else []


def _regional(market):
    # Mercadona y Consum: zonas reales de la provincia, unificadas y reanudables.
    return lambda d, prov, w: ['scrape', market, '--all-zones', '--province', prov, *_scope(),
                               '--checkpoint-dir', str(d / 'data'), '--workers', str(w)]


def _zoned(market):
    # Conectores con precio por zona (Hiperber/Masymas): provincia o lista de CP.
    return lambda d, prov, w: ['scrape', market, '--province', prov, *_scope()]


def _national(market):
    # Precio único peninsular (Aldi, Dia): sin provincia.
    return lambda d, prov, w: ['scrape', market]


CHAINS: Dict[str, Chain] = {c.name: c for c in [
    Chain('mercadona', _regional('mercadona'), 120),
    Chain('consum', _regional('consum'), 180),
    Chain('hiperber', _zoned('hiperber'), 90),
    Chain('masymas', _zoned('masymas'), 90),
    Chain('aldi', _national('aldi'), 45),
    Chain('dia', _national('dia'), 90),
]}
# Las cadenas nuevas se activan en DAILY_CHAINS cuando su conector esté en master.
DEFAULT_CHAINS = 'mercadona,consum'


MAIN = [sys.executable, str(SCRAPER / 'main.py')]


def run_chain(chain: Chain, run_dir: Path, province: str, workers: int, dry_run: bool,
              base_cmd: List[str] = MAIN) -> dict:
    """Ejecuta una cadena en un subproceso y devuelve su resultado normalizado."""
    folder = run_dir / chain.name
    folder.mkdir(parents=True, exist_ok=True)
    report_path = folder / 'report.json'
    report_path.unlink(missing_ok=True)  # un report viejo no debe pasar por uno nuevo
    cmd = [*base_cmd, *chain.args(folder, province, workers),
           '--report', str(report_path)]
    if dry_run:
        cmd.append('--dry-run')
    logger.info('[%s] %s', chain.name, ' '.join(cmd[len(base_cmd):]))
    started = time.monotonic()
    result = {'chain': chain.name, 'started_at': datetime.now(TZ).isoformat()}
    with open(folder / 'run.log', 'ab') as log:
        try:
            proc = subprocess.run(cmd, cwd=REPO, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=chain.timeout_min * 60)
            result['exit_code'] = proc.returncode
        except subprocess.TimeoutExpired:
            result['exit_code'] = None
            result['error'] = f'superó el tiempo máximo de {chain.timeout_min} min'
        except OSError as error:
            result['exit_code'] = None
            result['error'] = f'no se pudo lanzar: {error}'
    result['duration_s'] = round(time.monotonic() - started)
    report = {}
    if report_path.exists():
        try:
            report = json.loads(report_path.read_text())
        except ValueError:
            result.setdefault('error', 'report ilegible')
    result['unique_products'] = report.get('unique_products')
    for key in ('failed_categories', 'persistence', 'availability', 'blocked'):
        if key in report:
            result[key] = report[key]
    if report.get('error'):
        result.setdefault('error', report['error'])
    ok = result['exit_code'] == 0 and report.get('status') == 'ok'
    result['status'] = 'ok' if ok else 'failed'
    if not ok and 'error' not in result:
        result['error'] = (f"código de salida {result['exit_code']}" if result['exit_code'] != 0
                           else f"report con status={report.get('status')!r}")
        result['error'] += f'; ver {folder / "run.log"}'
    logger.info('[%s] %s en %ss, %s productos%s', chain.name, result['status'], result['duration_s'],
                result['unique_products'], f" ({result['error']})" if not ok else '')
    return result


def archive_checkpoints(run_dir: Path, names: List[str], now: datetime) -> List[str]:
    """Aparta los checkpoints de hoy para que un relanzamiento descargue de cero.

    Sin esto, Mercadona y Consum reanudan la descarga previa del mismo día (con
    sus zonas y precios de entonces). Se renombra, no se borra.
    """
    moved = []
    for name in names:
        data = run_dir / name / 'data'
        if data.exists():
            data.rename(data.with_name(f"data-prev-{now.strftime('%H%M%S')}"))
            moved.append(name)
    return moved


def previous_counts(runs_root: Path, today: str) -> Dict[str, int]:
    """Productos del último run correcto de cada cadena, anterior a hoy."""
    counts: Dict[str, int] = {}
    for day in sorted((p for p in runs_root.iterdir() if p.is_dir() and p.name < today), reverse=True):
        try:
            summary = json.loads((day / 'summary.json').read_text())
        except (OSError, ValueError):
            continue
        for row in summary.get('chains', []):
            if (row['chain'] not in counts and row.get('status') == 'ok'
                    and isinstance(row.get('unique_products'), int) and not summary.get('dry_run')):
                counts[row['chain']] = row['unique_products']
    return counts


def check_coverage(results: List[dict], previous: Dict[str, int], max_drop: float) -> None:
    """Marca como degradada una cadena correcta que pierde más de `max_drop` productos."""
    for row in results:
        before, now = previous.get(row['chain']), row.get('unique_products')
        if row['status'] != 'ok' or not before or not isinstance(now, int):
            continue
        row['previous_products'] = before
        drop = (before - now) / before
        if drop > max_drop:
            row['status'] = 'degraded'
            row['error'] = f'cobertura {now} vs {before} el último run correcto (-{drop:.0%})'


def embed_new_products() -> dict:
    """Embeddings incrementales de los productos nuevos (no recalcula los existentes)."""
    started = time.monotonic()
    proc = subprocess.run([sys.executable, str(SCRAPER / 'embed.py'), 'products'], cwd=REPO,
                          capture_output=True, text=True, timeout=3600)
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-5:]
    return {'status': 'ok' if proc.returncode == 0 else 'failed', 'exit_code': proc.returncode,
            'duration_s': round(time.monotonic() - started), 'log_tail': tail}


def search_vectors() -> dict:
    """Vectores de búsqueda de OpenAI (0010) de lo nuevo; sin clave no se hace nada."""
    started = time.monotonic()
    proc = subprocess.run([sys.executable, str(SCRAPER / 'search_vectors.py'),
                           '--cache', str(REPO / '.cache' / 'openai_vectors.npz')],
                          cwd=REPO, capture_output=True, text=True, timeout=1800)
    out = (proc.stdout + proc.stderr).strip()
    return {'status': 'ok' if proc.returncode == 0 else 'failed', 'exit_code': proc.returncode,
            'duration_s': round(time.monotonic() - started), 'log_tail': out.splitlines()[-3:]}


def match_products() -> dict:
    """Rehace los grupos idéntico/equivalente (F7) con el catálogo del día."""
    started = time.monotonic()
    cmd = [sys.executable, str(SCRAPER / 'match.py'), 'emparejar', '--escribir']
    if os.getenv('OPENAI_API_KEY') and os.getenv('DAILY_MATCH_OPENAI', '1') != '0':
        # Solo los productos nuevos llaman a la API; el resto sale de la caché.
        cmd += ['--openai', 'candidatos', '--cache-openai', str(REPO / '.cache' / 'openai_vectors.npz')]
    proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=3600)
    out = proc.stdout + proc.stderr
    groups = {tier: int(n) for tier, n in re.findall(r'^(identico|equivalente): (\d+) grupos', out, re.M)}
    return {'status': 'ok' if proc.returncode == 0 else 'failed', 'exit_code': proc.returncode,
            'duration_s': round(time.monotonic() - started), 'groups': groups,
            'openai': '--openai' in cmd, 'log_tail': out.strip().splitlines()[-5:]}


def prune_runs(runs_root: Path, keep_days: int, today: datetime) -> List[str]:
    """Borra carpetas de días (YYYY-MM-DD) fuera de la retención."""
    # Se conservan `keep_days` días contando hoy.
    limit = (today - timedelta(days=keep_days - 1)).date().isoformat()
    removed = []
    for day in runs_root.iterdir():
        if day.is_dir() and len(day.name) == 10 and day.name[4] == '-' and day.name < limit:
            shutil.rmtree(day)
            removed.append(day.name)
    return sorted(removed)


def search_categories() -> dict:
    """Tipo de producto del buscador (0011) de lo nuevo, con un LLM; sin clave no se hace nada.
    Si cambia la taxonomía se reclasifica todo (~25 min, ~1,2 USD): de ahí la hora de margen."""
    started = time.monotonic()
    proc = subprocess.run([sys.executable, str(SCRAPER / 'search_categories.py'), '--escribir',
                           '--cache', str(REPO / '.cache' / 'search_categories.json')],
                          cwd=REPO, capture_output=True, text=True, timeout=3600)
    out = (proc.stdout + proc.stderr).strip()
    return {'status': 'ok' if proc.returncode == 0 else 'failed', 'exit_code': proc.returncode,
            'duration_s': round(time.monotonic() - started), 'log_tail': out.splitlines()[-3:]}


def format_alert(summary: dict) -> Optional[str]:
    """Texto de la alerta, o None si todo fue bien."""
    bad = [r for r in summary['chains'] if r['status'] != 'ok']
    embed = summary.get('embeddings', {})
    match = summary.get('matching', {})
    vectors = summary.get('search_vectors', {})
    cats = summary.get('search_categories', {})
    if (not bad and embed.get('status') != 'failed' and match.get('status') != 'failed'
            and vectors.get('status') != 'failed' and cats.get('status') != 'failed'):
        return None
    lines = [f"⚠️ Stalvi · scrape {summary['date']} ({summary['province']})"]
    for row in summary['chains']:
        icon = {'ok': '✅', 'degraded': '🟠'}.get(row['status'], '❌')
        detail = f"{row.get('unique_products') or 0} productos"
        if row['status'] != 'ok':
            detail = row.get('error', 'fallo')
            if row.get('blocked'):
                detail = 'bloqueado (antibot) · ' + detail
        lines.append(f"{icon} {row['chain']}: {detail}")
    if embed.get('status') == 'failed':
        lines.append(f"❌ embeddings: código {embed.get('exit_code')}")
    if summary.get('search_vectors', {}).get('status') == 'failed':
        # El buscador sigue funcionando: lo nuevo sale por texto hasta la próxima noche.
        lines.append(f"❌ vectores de búsqueda: código {summary['search_vectors'].get('exit_code')}")
    if summary.get('search_categories', {}).get('status') == 'failed':
        # Lo nuevo queda sin tipo hasta la próxima noche: el buscador lo ordena tras lo clasificado.
        lines.append(f"❌ categorías de búsqueda: código {summary['search_categories'].get('exit_code')}")
    if match.get('status') == 'failed':
        lines.append(f"❌ emparejado: código {match.get('exit_code')}")
    lines.append(f"Informe: {summary['run_dir']}/summary.json")
    return '\n'.join(lines)


def persisted(row: dict) -> bool:
    """La cadena guardó datos (también en un fallo parcial tolerado por el conector)."""
    return isinstance(row.get('persistence'), dict)


def _changes(row: dict) -> str:
    """Nuevos y cambios de precio de una cadena, con los campos que traiga su report."""
    parts = []
    persistence = row.get('persistence') if isinstance(row.get('persistence'), dict) else {}
    if 'new' in persistence:
        parts.append(f"{persistence['new']} nuevos")
    if 'price_changed' in persistence:
        parts.append(f"{persistence['price_changed']} precios cambiados")
    regional = row.get('availability') if isinstance(row.get('availability'), dict) else persistence
    if 'history_added' in regional:
        parts.append(f"{regional['history_added']} cambios por zona")
    if regional.get('no_longer_available'):
        parts.append(f"{regional['no_longer_available']} retirados")
    return ', '.join(parts)


def format_report(summary: dict) -> str:
    """Resumen diario de cada run, haya fallos o no."""
    bad = any(r['status'] != 'ok' for r in summary['chains'])
    embed = summary.get('embeddings', {})
    match = summary.get('matching', {})
    head = '⚠️' if bad or 'failed' in (embed.get('status'), match.get('status')) else '🛒'
    lines = [f"{head} Stalvi · scrape {summary['date']} ({summary['province']})"
             + (' · prueba sin persistir' if summary.get('dry_run') else '')]
    for row in summary['chains']:
        icon = {'ok': '✅', 'degraded': '🟠'}.get(row['status'], '❌')
        minutes = f"{round((row.get('duration_s') or 0) / 60)} min"
        if row['status'] == 'failed':
            detail = row.get('error', 'fallo')
            if row.get('blocked'):
                detail = 'bloqueado (antibot) · ' + detail
            if persisted(row):
                # Fallo parcial tolerado por el conector: sí guardó lo demás.
                detail += f" · guardados {row.get('unique_products') or 0} productos"
                changes = _changes(row)
                if changes:
                    detail += f" ({changes})"
        else:
            detail = f"{row.get('unique_products') or 0} productos"
            changes = _changes(row)
            if changes:
                detail += f" · {changes}"
            if row['status'] == 'degraded':
                detail += f" · {row.get('error')}"
        lines.append(f"{icon} {row['chain']} ({minutes}): {detail}")
    if embed.get('status') == 'failed':
        lines.append(f"❌ embeddings: código {embed.get('exit_code')}")
    if summary.get('search_vectors', {}).get('status') == 'failed':
        # El buscador sigue funcionando: lo nuevo sale por texto hasta la próxima noche.
        lines.append(f"❌ vectores de búsqueda: código {summary['search_vectors'].get('exit_code')}")
    if summary.get('search_categories', {}).get('status') == 'failed':
        # Lo nuevo queda sin tipo hasta la próxima noche: el buscador lo ordena tras lo clasificado.
        lines.append(f"❌ categorías de búsqueda: código {summary['search_categories'].get('exit_code')}")
    if match.get('status') == 'failed':
        lines.append(f"❌ emparejado: código {match.get('exit_code')}")
    elif match:
        g = match.get('groups', {})
        lines.append(f"🔗 grupos: {g.get('identico', '?')} idénticos · {g.get('equivalente', '?')} equivalentes"
                     f" ({round((match.get('duration_s') or 0) / 60)} min)")
    if bad or match.get('status') == 'failed':
        lines.append(f"Informe: {summary['run_dir']}/summary.json")
    return '\n'.join(lines)


def send_alert(text: str) -> bool:
    """Envía por Telegram si está configurado. Siempre queda en el log/journal."""
    logger.warning('Telegram\n%s', text)
    token, chat = os.getenv('TELEGRAM_BOT_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    if not (token and chat):
        logger.warning('Sin TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID: la alerta solo queda en el journal')
        return False
    try:
        response = requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                                 json={'chat_id': chat, 'text': text}, timeout=20)
        response.raise_for_status()
        return True
    except requests.RequestException as error:
        # No registrar la URL: contiene el token.
        logger.error('No se pudo enviar la alerta por Telegram: %s', type(error).__name__)
        return False


def ping_healthcheck(failed: bool) -> None:
    """Avisa a un monitor externo; si el timer deja de ejecutarse, el monitor alerta solo."""
    url = os.getenv('HEALTHCHECK_URL')
    if not url:
        return
    try:
        requests.get(url.rstrip('/') + ('/fail' if failed else ''), timeout=10)
    except requests.RequestException:
        logger.warning('Ping de healthcheck fallido')


def model_cache_env() -> None:
    """Cachés del modelo dentro del repo (único sitio escribible bajo systemd).

    Con ProtectHome=read-only, ~/.cache no es escribible y la descarga de
    Hugging Face falla. hf-xet se cuelga desde la VPS: se usa la descarga HTTP.
    """
    os.environ.setdefault('FASTEMBED_CACHE_PATH', str(REPO / '.cache' / 'fastembed'))
    os.environ.setdefault('HF_HOME', str(REPO / '.cache' / 'huggingface'))
    os.environ.setdefault('HF_HUB_DISABLE_XET', '1')


def main(argv=None) -> int:
    load_dotenv(REPO / '.env')
    model_cache_env()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s',
                        datefmt='%H:%M:%S')
    parser = argparse.ArgumentParser(description='Recogida diaria de precios de Alicante')
    parser.add_argument('--chains', default=os.getenv('DAILY_CHAINS', DEFAULT_CHAINS),
                        help='Cadenas separadas por comas (orden de ejecución)')
    parser.add_argument('--province', default=os.getenv('DAILY_PROVINCE', '03'))
    parser.add_argument('--runs-dir', type=Path,
                        default=Path(os.getenv('DAILY_RUNS_DIR', REPO / 'runs' / 'daily')))
    parser.add_argument('--retention-days', type=int, default=int(os.getenv('DAILY_RETENTION_DAYS', '7')))
    parser.add_argument('--workers', type=int, choices=range(1, 5), default=int(os.getenv('DAILY_WORKERS', '2')))
    parser.add_argument('--max-drop', type=float, default=0.10, help='Caída de cobertura que dispara alerta')
    parser.add_argument('--dry-run', action='store_true', help='No persistir ni calcular embeddings')
    parser.add_argument('--fresh', action='store_true',
                        help='Descargar de cero aunque ya haya checkpoints de hoy (por defecto se reanudan)')
    parser.add_argument('--test-alert', action='store_true', help='Enviar una alerta de prueba y salir')
    args = parser.parse_args(argv)

    if args.test_alert:
        return 0 if send_alert('🔔 Stalvi: alerta de prueba del scrape diario') else 1

    names = [c.strip() for c in args.chains.split(',') if c.strip()]
    unknown = [n for n in names if n not in CHAINS]
    if unknown or not names:
        parser.error(f"Cadenas desconocidas: {', '.join(unknown) or '(ninguna)'}. Válidas: {', '.join(CHAINS)}")

    now = datetime.now(TZ)
    today = now.date().isoformat()
    runs_root = args.runs_dir.resolve()
    run_dir = runs_root / today
    run_dir.mkdir(parents=True, exist_ok=True)
    previous = previous_counts(runs_root, today)

    if args.fresh:
        archive_checkpoints(run_dir, names, now)
    results = [run_chain(CHAINS[n], run_dir, args.province, args.workers, args.dry_run) for n in names]
    check_coverage(results, previous, args.max_drop)

    summary = {'date': today, 'province': args.province, 'dry_run': args.dry_run,
               'started_at': now.isoformat(), 'run_dir': str(run_dir), 'chains': results}
    if not args.dry_run and any(r['status'] != 'failed' or persisted(r) for r in results):
        try:
            summary['embeddings'] = embed_new_products()
        except subprocess.TimeoutExpired:
            summary['embeddings'] = {'status': 'failed', 'exit_code': None, 'error': 'timeout'}
        if os.getenv('OPENAI_API_KEY') and os.getenv('DAILY_SEARCH_OPENAI', '1') != '0':
            try:
                summary['search_vectors'] = search_vectors()
            except subprocess.TimeoutExpired:
                summary['search_vectors'] = {'status': 'failed', 'exit_code': None, 'error': 'timeout'}
            try:
                summary['search_categories'] = search_categories()
            except subprocess.TimeoutExpired:
                summary['search_categories'] = {'status': 'failed', 'exit_code': None, 'error': 'timeout'}
        if os.getenv('DAILY_MATCH', '0') == '1' and summary['embeddings'].get('status') == 'ok':
            try:
                summary['matching'] = match_products()
            except subprocess.TimeoutExpired:
                summary['matching'] = {'status': 'failed', 'exit_code': None, 'error': 'timeout'}
    summary['finished_at'] = datetime.now(TZ).isoformat()
    summary['pruned'] = prune_runs(runs_root, args.retention_days, now)
    target = run_dir / 'summary.json'
    if target.exists():
        # Un segundo run el mismo día no borra el informe del anterior.
        target.replace(run_dir / f"summary-{now.strftime('%H%M%S')}-prev.json")
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str))

    alert = format_alert(summary)
    # Siempre se envía el resumen; si algo falló, el mismo mensaje hace de alerta.
    if os.getenv('DAILY_REPORT', '1') != '0':
        send_alert(format_report(summary))
    elif alert:
        send_alert(alert)
    ping_healthcheck(failed=bool(alert))
    ok = sum(r['status'] == 'ok' for r in results)
    logger.info('Run %s: %d/%d cadenas correctas', today, ok, len(results))
    # Código ≠ 0 si algo falló, para que systemd lo marque (las demás cadenas ya corrieron).
    return 1 if alert else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:  # fallo del propio orquestador: avisar igualmente
        logger.exception('El orquestador ha fallado')
        send_alert(f'❌ Stalvi · el scrape diario ha fallado antes de terminar: {type(error).__name__}: {error}')
        ping_healthcheck(failed=True)
        sys.exit(2)
