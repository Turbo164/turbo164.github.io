"""Record up to 24 distinct V6.5/V7 observations against the same catalog."""
import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

from engine import atomic_json


def pair(report, baselines, ledger, master_sha, shadow_run, now):
    used = {entry['v6_run'] for entry in ledger}
    if len(ledger) >= 24 or any(entry['v7_run'] == shadow_run for entry in ledger):
        return ledger
    if not any(source['attempts'] for source in report['sources'].values()):
        return ledger
    eligible = []
    for baseline in baselines:
        coverage = baseline.get('coverage', {})
        if (coverage.get('version') != '6.5' or coverage.get('research_status') != 'completed'
                or coverage.get('publication_step_outcome') != 'success'
                or coverage.get('catalog_master_commit') != master_sha
                or not coverage.get('run_id') or coverage['run_id'] in used):
            continue
        finished = datetime.fromisoformat(coverage['report_completed_at'])
        if timedelta(0) <= now - finished <= timedelta(hours=4):
            eligible.append((finished, coverage))
    if not eligible:
        return ledger
    _, baseline = max(eligible, key=lambda item: (item[0], item[1]['run_id']))
    return [*ledger, {
        'round': len(ledger) + 1, 'master_sha': master_sha,
        'v6_run': baseline['run_id'], 'v7_run': shadow_run,
        'v6_official_exact': baseline.get('official_exact_candidates'),
        'v6_new_leads': baseline.get('new_leads'), 'v6_published': baseline.get('published'),
        'v7_extracted_this_round': report['extracted'],
        'v7_shadow_candidate_pool': len(report['shadow_candidates']),
        'v7_source_attempts': sum(source['attempts'] for source in report['sources'].values()),
    }]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('master_sha')
    parser.add_argument('shadow_run')
    parser.add_argument('--history', default='v6-history')
    args = parser.parse_args()
    load = lambda path: json.loads(path.read_text(encoding='utf-8'))
    path = Path('v7-paired.json')
    ledger = load(path) if path.exists() else []
    baselines = [load(item) for item in Path(args.history).glob('*.json')]
    report = load(Path('v7-report.json'))
    updated = pair(report, baselines, ledger, args.master_sha, args.shadow_run, datetime.now().astimezone())
    atomic_json(path, updated)
    print(f'Paired rounds: {len(updated)}/24 (added {len(updated) - len(ledger)})')
