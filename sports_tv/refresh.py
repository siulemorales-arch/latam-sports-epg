"""Sports TV scheduler. No XMLTV access or repository writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
import random
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ORIGIN = 'https://sports-tv-morales.siulemorales.chatgpt.site'
COUNTRIES = ('AR','AU','BR','CA','CO','ES','US','IT','MX','PT','GB','TR','UY','VE')
TRANSIENT = {408, 429, 500, 502, 503, 504}
DEGRADED = ('partial','fallback','savedPartial','footballFallback',
            'sportsFallback','nflFallback','cazeFallback')
ATTEMPTS = 3


class Disabled(Exception):
    """Only raised on the origin's explicit disabled:true response."""


class RemoteError(Exception):
    pass


def request_json(url, timeout=30):
    request = Request(url, headers={
        'User-Agent': 'SportsTVScheduledRefresh/2.0',
        'Accept': 'application/json',
    })
    for attempt in range(ATTEMPTS):
        try:
            with urlopen(request, timeout=timeout) as response:
                data = json.load(response)
            break
        except HTTPError as exc:
            try:
                data = json.load(exc)
            except (ValueError, OSError):
                data = {}
            finally:
                exc.close()
            if exc.code == 503 and isinstance(data, dict) and data.get('disabled') is True:
                raise Disabled('Origin intentionally disabled') from None
            if exc.code not in TRANSIENT or attempt == ATTEMPTS - 1:
                raise RemoteError(f'HTTP {exc.code}') from None
            retry_after = (exc.headers or {}).get('Retry-After', '')
            delay = 5 * 3 ** attempt
            if retry_after.isdigit():
                # If the requested wait exceeds our bounded budget, fail
                # instead of ignoring the server's requested retry interval.
                delay = max(delay, int(retry_after))
                if delay > 60:
                    raise RemoteError(f'HTTP {exc.code}; Retry-After exceeds budget') from None
            elif retry_after:
                from email.utils import parsedate_to_datetime
                try:
                    wait = (parsedate_to_datetime(retry_after) -
                            datetime.now(timezone.utc)).total_seconds()
                except (ValueError, TypeError, OverflowError):
                    wait = 0
                delay = max(delay, wait)
                if delay > 60:
                    raise RemoteError(f'HTTP {exc.code}; Retry-After exceeds budget') from None
        except (URLError, TimeoutError, OSError) as exc:
            if attempt == ATTEMPTS - 1:
                raise RemoteError(f'Transport error: {type(exc).__name__}') from None
            delay = 5 * 3 ** attempt
        time.sleep(delay + random.uniform(0, 1))
    if not isinstance(data, dict):
        raise RemoteError('Expected JSON object')
    return data


def endpoint(code):
    return ORIGIN + ('/api/brasil' if code == 'BR' else f'/api/agenda?country={code}&view=all')


def query(url, value):
    return url + ('&' if '?' in url else '?') + value


def preflight():
    try:
        state = request_json(ORIGIN + '/api/refresh-health', 15)
    except Disabled:
        return False
    if state.get('enabled') is not True or state.get('storageReady') is not True:
        raise RemoteError('Origin is not ready for persistent refresh')
    return True


def prepared_timestamp(data):
    if data.get('serverPrepared') is not True or not isinstance(data.get('games'), list):
        raise RemoteError('Invalid or unpersisted agenda')
    stamp = data.get('preparedAt')
    if not isinstance(stamp, str):
        raise RemoteError('Missing preparedAt')
    try:
        parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed
    except ValueError:
        raise RemoteError('Invalid preparedAt') from None


def refresh_country(code):
    url = endpoint(code)
    try:
        start = datetime.now(timezone.utc)
        fresh = request_json(query(url, 'refresh=1'), 90)
        stamp = prepared_timestamp(fresh)
        if not start - timedelta(seconds=60) <= stamp <= datetime.now(timezone.utc) + timedelta(seconds=60):
            raise RemoteError('Stale or future preparedAt; refresh not confirmed')
        # Readback has independent retries; never repeat the refresh merely
        # because verification failed. Readback never contacts providers.
        saved = request_json(query(url, 'readback=1'), 30)
        prepared_timestamp(saved)
        if fresh['preparedAt'] != saved['preparedAt'] or fresh['games'] != saved['games']:
            raise RemoteError('Persisted agenda differs from refresh')
        if any(bool(fresh.get(k)) != bool(saved.get(k)) for k in DEGRADED):
            raise RemoteError('Persisted agenda quality flags differ')
        degraded = any(fresh.get(k) for k in DEGRADED) or bool(fresh.get('failedSources'))
        return {'country': code, 'status': 'partial' if degraded else 'verified',
                'events': len(saved['games']), 'preparedAt': saved['preparedAt']}
    except (RemoteError, Disabled, ValueError) as exc:
        return {'country': code, 'status': 'failed', 'error': str(exc)}


def summary(message):
    print(message, flush=True)
    if path := os.getenv('GITHUB_STEP_SUMMARY'):
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write(message + '\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('preflight', 'refresh'))
    args = parser.parse_args()
    try:
        if args.mode == 'preflight':
            enabled = preflight()
            if path := os.getenv('GITHUB_OUTPUT'):
                with open(path, 'a', encoding='utf-8') as fh:
                    fh.write(f"enabled={str(enabled).lower()}\n")
            if not enabled:
                summary('::notice::Sports TV deliberately disabled; agenda refresh omitted (0/14 refreshed).')
            else:
                summary('Sports TV ready; preflight did not refresh or modify agendas.')
            return 0
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(refresh_country, COUNTRIES))
        for result in results:
            summary(json.dumps(result, ensure_ascii=False))
        counts = {status: sum(r['status'] == status for r in results)
                  for status in ('verified', 'partial', 'failed')}
        summary(f"Sports TV result: {counts}")
        if counts['partial']:
            print('::warning::Some agendas are partial or contain fallback data; do not claim full freshness.')
        # Partial source coverage is reported explicitly, but the job fails
        # only if a country could not confirm a fresh persisted snapshot.
        return 1 if counts['failed'] else 0
    except (RemoteError, ValueError) as exc:
        print(f'::error::Sports TV origin check failed: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
