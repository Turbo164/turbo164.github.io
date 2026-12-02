"""Discover production and shadow runs through GitHub's read-only Actions API."""
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

API = 'https://api.github.com/repos/Turbo164/turbo164.github.io'
BANGKOK = timezone(timedelta(hours=7), 'Bangkok')


def get(path):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'Turbo164Research'}
    if token := os.environ.get('GH_TOKEN'):
        headers['Authorization'] = f'Bearer {token}'
    with urlopen(Request(API + path, headers=headers), timeout=20) as response:
        return json.load(response)


def workflow_runs(filename, branch, status=None):
    path = f'/actions/workflows/{filename}/runs?branch={branch}'
    if status:
        path += f'&status={status}'
    return get(path + '&per_page=1')


def describe(result):
    runs = result['workflow_runs']
    if not runs:
        return None
    run = runs[0]
    return {
        **{key: run[key] for key in ('id', 'status', 'conclusion', 'head_sha', 'html_url')},
        **{key + '_bangkok': datetime.fromisoformat(run[key]).astimezone(BANGKOK).isoformat()
           for key in ('created_at', 'updated_at')},
    }


def discover():
    production = 'turbo164-research.yml'
    shadow = 'research-v7-shadow.yml'
    branch = 'research-v7-rebuild'
    return {
        'master_sha': get('/branches/main')['commit']['sha'],
        'shadow_head': get(f'/branches/{branch}')['commit']['sha'],
        'v6_latest': describe(workflow_runs(production, 'main')),
        'v6_latest_success': describe(workflow_runs(production, 'main', 'success')),
        'v7_latest': describe(workflow_runs(shadow, branch)),
        'v7_active_counts': {
            status: workflow_runs(shadow, branch, status)['total_count']
            for status in ('queued', 'in_progress', 'waiting', 'pending', 'requested')
        },
    }


if __name__ == '__main__':
    print(json.dumps(discover(), indent=2))
