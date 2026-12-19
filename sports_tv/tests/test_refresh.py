import io
import json
from datetime import datetime, timedelta, timezone
from unittest import TestCase, mock
from urllib.error import HTTPError
from sports_tv import refresh as r


def error(code, body=None, headers=None):
    return HTTPError(r.ORIGIN, code, 'test', headers or {},
                     io.BytesIO(json.dumps(body or {}).encode()))


def response(data):
    return io.BytesIO(json.dumps(data).encode())


def snapshot(**kwargs):
    return {'serverPrepared': True, 'preparedAt': datetime.now(timezone.utc).isoformat(),
            'games': [{'teams':'A vs B','channels':['ESPN','DSPORTS']}], **kwargs}


class SchedulerTests(TestCase):
    def test_disabled_preflight_no_retry(self):
        with mock.patch.object(r, 'urlopen', side_effect=error(503, {'disabled':True})), mock.patch.object(r.time, 'sleep') as sleep:
            self.assertFalse(r.preflight())
            r.urlopen.assert_called_once()
            self.assertIn('/api/refresh-health', r.urlopen.call_args.args[0].full_url)
            sleep.assert_not_called()

    def test_generic_503_is_failure_not_disabled(self):
        with mock.patch.object(r, 'urlopen', side_effect=[error(503) for _ in range(3)]), mock.patch.object(r.time, 'sleep'):
            with self.assertRaises(r.RemoteError):
                r.preflight()
            self.assertEqual(r.urlopen.call_count, 3)

    def test_retry_then_ready(self):
        with mock.patch.object(r, 'urlopen', side_effect=[error(503),response({'enabled':True,'storageReady':True})]), mock.patch.object(r.time, 'sleep'):
            self.assertTrue(r.preflight())
            self.assertEqual(r.urlopen.call_count,2)

    def test_forbidden_is_not_retried(self):
        with mock.patch.object(r, 'urlopen', side_effect=error(403)), mock.patch.object(r.time, 'sleep'):
            with self.assertRaises(r.RemoteError):
                r.preflight()
            self.assertEqual(r.urlopen.call_count,1)

    def test_missing_storage_fails_preflight(self):
        with mock.patch.object(r, 'request_json', return_value={'enabled':True,'storageReady':False}):
            with self.assertRaises(r.RemoteError):
                r.preflight()

    def test_verified_readback_and_country_urls(self):
        self.assertEqual(len(set(r.COUNTRIES)),14)
        self.assertTrue(r.endpoint('BR').endswith('/api/brasil'))
        for code in r.COUNTRIES:
            with self.subTest(code=code):
                agenda=snapshot()
                with mock.patch.object(r, 'request_json', side_effect=[agenda,agenda]) as req:
                    self.assertEqual(r.refresh_country(code)['status'],'verified')
                    self.assertTrue(req.call_args_list[0].args[0].endswith('refresh=1'))
                    self.assertTrue(req.call_args_list[1].args[0].endswith('readback=1'))

    def test_stale_fallback_not_success(self):
        prev=snapshot(preparedAt=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat(),fallback=True)
        with mock.patch.object(r,'request_json',return_value=prev) as req:
            self.assertEqual(r.refresh_country('AR')['status'],'failed')
            req.assert_called_once()

    def test_mismatched_readback_does_not_repeat_refresh(self):
        agenda=snapshot()
        for changed in ({**agenda,'games':[]},{**agenda,'preparedAt':'2026-01-01T00:00:00Z'},{**agenda,'partial':True}):
            with mock.patch.object(r,'request_json',side_effect=[agenda,changed]) as req:
                self.assertEqual(r.refresh_country('BR')['status'],'failed')
                self.assertEqual(req.call_count,2)

    def test_readback_failure_does_not_repeat_refresh(self):
        with mock.patch.object(r,'request_json',side_effect=[snapshot(),r.RemoteError('HTTP 503')]) as req:
            self.assertEqual(r.refresh_country('MX')['status'],'failed')
            self.assertEqual(req.call_count,2)

    def test_partial_not_reported_as_complete(self):
        agenda=snapshot(partial=True)
        with mock.patch.object(r,'request_json',side_effect=[agenda,agenda]):
            self.assertEqual(r.refresh_country('US')['status'],'partial')

    def test_missing_persistence_rejected(self):
        with mock.patch.object(r,'request_json',return_value=snapshot(serverPrepared=False)):
            self.assertEqual(r.refresh_country('ES')['status'],'failed')

    def test_retry_after_beyond_budget_fails_without_repeat(self):
        with mock.patch.object(r,'urlopen',side_effect=error(429,headers={'Retry-After':'120'})), mock.patch.object(r.time,'sleep'):
            with self.assertRaises(r.RemoteError):
                r.preflight()
            self.assertEqual(r.urlopen.call_count,1)

    def test_partial_persisted_is_warning_not_job_failure(self):
        with mock.patch.object(r.argparse.ArgumentParser, 'parse_args', return_value=r.argparse.Namespace(mode='refresh')), mock.patch.object(r, 'refresh_country', side_effect=lambda code: {'country':code,'status':'partial'}), mock.patch.object(r, 'summary'), mock.patch('builtins.print') as log:
            self.assertEqual(r.main(),0)
            self.assertTrue(any('::warning::' in call.args[0] for call in log.call_args_list))

    def test_unconfirmed_persistence_fails_job(self):
        with mock.patch.object(r.argparse.ArgumentParser, 'parse_args', return_value=r.argparse.Namespace(mode='refresh')), mock.patch.object(r, 'refresh_country', side_effect=lambda code: {'country':code,'status':'failed' if code=='AR' else 'verified'}), mock.patch.object(r, 'summary'):
            self.assertEqual(r.main(),1)
