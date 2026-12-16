import copy
import unittest
from uuid import UUID

import httpx

from app.analysis.verify import VerificationError, verify


class LiveCheckTests(unittest.TestCase):
    def setUp(self):
        self.snapshot_id = UUID('337d96b8-aff3-4898-bdf0-0c083c0b2898')
        self.calls = []
        sha = 'a' * 40
        self.source = dict(file_id='22222222-2222-4222-8222-222222222222', snapshot_id=str(self.snapshot_id),
                           commit_sha=sha, path='jobs.ts', start_line=1, end_line=1, total_lines=1,
                           content='return now < deadline;', source_url=f'https://github.com/example/demo/blob/{sha}/jobs.ts#L1')
        self.snapshot = dict(id=str(self.snapshot_id), repository_id='33333333-3333-4333-8333-333333333333',
                             commit_sha=sha, status='ready', error=None, created_at='2026-12-16T12:00:00Z')
        self.report = dict(id='11111111-1111-4111-8111-111111111111', snapshot_id=str(self.snapshot_id),
                           commit_sha=sha, question='Explain the deadline check', model='test', status='answered',
                           findings=[dict(text='Checks the deadline.', evidence_ids=['E1'])], proposed_changes=[],
                           uncertainties=[], evidence=[dict(**self.source, evidence_id='E1')], tool_events=[],
                           total_chunks=1, embedded_chunks=0, model_requests=2, input_tokens=100, output_tokens=20,
                           created_at='2026-12-16T12:00:00Z')
        self.post_status = 200
        self.reopened = None

    def transport(self, request):
        self.calls.append(request)
        if request.method == 'POST':
            data = self.report if self.post_status == 200 else {'detail': 'Gemini HTTP 503'}
            return httpx.Response(self.post_status, json=data)
        if request.url.path.startswith('/investigations/'):
            data = self.reopened if self.reopened is not None else self.report
        elif request.url.path.endswith('/source'):
            data = self.source
        elif request.url.path.endswith('/investigations'):
            data = {'items': [], 'has_more': False}
        else:
            data = self.snapshot
        return httpx.Response(200, json=data)

    def run_check(self):
        with httpx.Client(base_url='http://test', transport=httpx.MockTransport(self.transport)) as client:
            return verify(client, self.snapshot_id, 'Explain the deadline check', False)

    def test_one_post_then_saved_report_and_source_round_trip(self):
        result = self.run_check()
        self.assertEqual(result.status, 'answered')
        self.assertEqual(result.provider_retries, 0)  # Old report JSON remains readable.
        self.assertEqual(sum(request.method == 'POST' for request in self.calls), 1)
        self.assertEqual(self.calls[-1].url.params['start_line'], '1')

    def test_non_ready_snapshot_stops_before_paid_request(self):
        self.snapshot['status'] = 'pending'
        with self.assertRaisesRegex(VerificationError, 'structurally ready'):
            self.run_check()
        self.assertFalse(any(request.method == 'POST' for request in self.calls))

    def test_provider_failure_is_not_resubmitted(self):
        self.post_status = 503
        with self.assertRaisesRegex(VerificationError, 'HTTP 503'):
            self.run_check()
        self.assertEqual(sum(request.method == 'POST' for request in self.calls), 1)

    def test_detects_changed_persisted_report_and_source_content(self):
        self.reopened = copy.deepcopy(self.report)
        self.reopened['model'] = 'changed'
        with self.assertRaisesRegex(VerificationError, 'Reopened report differs'):
            self.run_check()
        self.reopened = None
        self.source['content'] = 'altered source'
        with self.assertRaisesRegex(VerificationError, 'Saved evidence differs'):
            self.run_check()

    def test_rejects_unknown_citations_and_wrong_snapshot_identity(self):
        self.report['findings'][0]['evidence_ids'] = ['invented']
        with self.assertRaisesRegex(VerificationError, 'unknown evidence'):
            self.run_check()
        self.report['findings'][0]['evidence_ids'] = ['E1']
        self.report['commit_sha'] = 'b' * 40
        with self.assertRaisesRegex(VerificationError, 'snapshot/commit'):
            self.run_check()

    def test_partial_report_is_checked_but_not_converted_to_answered(self):
        self.report['status'] = 'limit_reached'
        self.report['findings'] = []
        self.report['uncertainties'] = ['Budget reached']
        result = self.run_check()
        self.assertEqual(result.status, 'limit_reached')
