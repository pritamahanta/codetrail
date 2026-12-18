import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.exceptions import (ModelAPIError, ModelConnectionError, ModelEmptyResponseError,
                                    ModelHTTPError, ModelInvalidResponseError, ModelTimeoutError)
from sqlalchemy.orm import Session

from app.agent.context import InvestigationContext
from app.agent.runner import InvestigationFailure, investigate, model_failure_detail
from app.agent.schemas import InvestigationRequest
from app.config import Settings
from app.db.models import Base, Repository, Snapshot, SourceFile
from app.db.session import build_engine
from app.main import create_app


class AgentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        url = f"sqlite:///{Path(temporary.name) / 'agent.db'}"
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.settings = Settings(_env_file=None, environment='test', database_url=url, gemini_api_key='')
        with Session(self.engine, expire_on_commit=False) as db:
            repo = Repository(owner='example', name='demo')
            db.add(repo)
            db.flush()
            ready = Snapshot(repository_id=repo.id, commit_sha='a' * 40, status='ready')
            pending = Snapshot(repository_id=repo.id, commit_sha='b' * 40)
            db.add_all([ready, pending])
            db.flush()
            source = SourceFile(snapshot_id=ready.id, path='validate.ts',
                                content='export function validate(n: number) {\n  return n > 0;\n}',
                                functions=[{'name': 'validate', 'kind': 'function', 'start_line': 1, 'end_line': 3}],
                                imports=[])
            foreign = SourceFile(snapshot_id=pending.id, path='secret.ts', content='foreign', functions=[], imports=[])
            db.add_all([source, foreign])
            db.commit()
            self.snapshot_id, self.pending_id = ready.id, pending.id
            self.file_id, self.foreign_id = source.id, foreign.id

    def request(self):
        return InvestigationRequest(question='What does validate do?', use_semantic=False)

    def scripted_model(self, invalid_citation=False):
        calls = []

        def respond(messages, info):
            step = len(calls)
            calls.append(messages)
            if step == 0:
                part = ToolCallPart('search_code', {'query': 'validate'})
            elif step == 1:
                part = ToolCallPart('read_source', {'file_id': str(self.file_id)})
            elif step == 2:
                part = ToolCallPart('inspect_file', {'file_id': str(self.file_id)})
            else:
                evidence_id = 'E999' if invalid_citation and step == 3 else 'E1'
                part = ToolCallPart(info.output_tools[0].name, {
                    'status': 'answered',
                    'findings': [{'text': 'validate returns whether n is greater than zero.',
                                  'evidence_ids': [evidence_id]}],
                    'proposed_changes': [], 'uncertainties': [],
                })
            return ModelResponse(parts=[part])
        return FunctionModel(respond), calls

    def test_real_tool_loop_returns_source_and_trace(self):
        model, calls = self.scripted_model()
        progress = []
        result = investigate(self.engine, self.snapshot_id, self.request(), self.settings, model=model,
                             progress=lambda name, data: progress.append((name, data)))
        self.assertEqual([name for name, _ in progress], ['tool_started', 'tool_finished'] * 3)
        for i, tool in enumerate(['search_code', 'read_source', 'inspect_file']):
            self.assertEqual(progress[i * 2][1], {'number': i + 1, 'tool': tool})
            self.assertEqual(progress[i * 2 + 1][1]['tool'], tool)
            self.assertTrue(progress[i * 2 + 1][1]['ok'])
            self.assertNotIn('arguments', progress[i * 2 + 1][1])
        self.assertEqual(result.status, 'answered')
        self.assertEqual(result.model_requests, 4)
        self.assertEqual(len(calls), 4)
        self.assertEqual([e.tool for e in result.tool_events], ['search_code', 'read_source', 'inspect_file'])
        self.assertTrue(all(e.ok for e in result.tool_events))
        self.assertEqual(result.evidence[0].content, 'export function validate(n: number) {\n  return n > 0;\n}')
        self.assertTrue(result.evidence[0].source_url.endswith('/validate.ts#L1-L3'))
        self.assertEqual(result.findings[0].evidence_ids, ['E1'])

    def test_invented_citation_is_retried_before_acceptance(self):
        model, calls = self.scripted_model(invalid_citation=True)
        result = investigate(self.engine, self.snapshot_id, self.request(), self.settings, model=model)
        self.assertEqual(len(calls), 5)
        self.assertEqual(result.findings[0].evidence_ids, ['E1'])

    def test_transient_failure_after_tool_calls_does_not_repeat_tools(self):
        model, calls = self.scripted_model()
        original = model.function
        failed = False
        def respond(messages, info):
            nonlocal failed
            if len(calls) == 3 and not failed:
                failed = True
                raise ModelHTTPError(503, 'test')
            return original(messages, info)
        with (patch('app.agent.retry.asyncio.sleep', new_callable=AsyncMock),
              self.assertLogs('app.agent.retry', level='WARNING')):
            result = investigate(self.engine, self.snapshot_id, self.request(), self.settings,
                                 model=FunctionModel(respond))
        self.assertEqual(result.status, 'answered')
        self.assertEqual(result.provider_retries, 1)
        self.assertEqual(result.model_requests, 4)
        self.assertEqual(len(result.tool_events), 3)
        self.assertEqual(len(result.evidence), 1)

    def test_model_cannot_answer_without_a_tool(self):
        def respond(messages, info):
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {
                'status': 'insufficient_evidence', 'uncertainties': ['Unknown'],
            })])
        with self.assertLogs('app.agent.runner', level='WARNING') as logs:
            with self.assertRaises(InvestigationFailure):
                investigate(self.engine, self.snapshot_id, self.request(), self.settings, model=FunctionModel(respond))
        self.assertIn('reason=no_tool_calls', '\n'.join(logs.output))
        self.assertIn('Agent execution failed: category=', '\n'.join(logs.output))
        self.assertIn('evidence=0', '\n'.join(logs.output))

    def test_search_loop_finalizes_without_evidence(self):
        def respond(messages, info):
            if info.function_tools:
                part = ToolCallPart('search_code', {'query': 'no_matching_identifier'})
            else:
                part = ToolCallPart(info.output_tools[0].name, {
                    'status': 'insufficient_evidence',
                    'uncertainties': ['No source was read'],
                })
            return ModelResponse(parts=[part])
        result = investigate(self.engine, self.snapshot_id, self.request(), self.settings, model=FunctionModel(respond))
        self.assertEqual(result.status, 'insufficient_evidence')
        self.assertEqual(result.model_requests, 5)
        self.assertEqual(len(result.tool_events), 4)
        self.assertEqual(result.findings, [])
        self.assertEqual(result.evidence, [])
        self.assertTrue(result.uncertainties)

    def test_search_provides_citable_source_without_an_extra_model_request(self):
        calls = []

        def respond(messages, info):
            calls.append(messages)
            if len(calls) == 1:
                part = ToolCallPart('search_code', {'query': 'validate'})
            else:
                part = ToolCallPart(info.output_tools[0].name, {
                    'status': 'answered',
                    'findings': [{'text': 'validate returns whether n is positive.',
                                  'evidence_ids': ['E1']}],
                })
            return ModelResponse(parts=[part])

        result = investigate(self.engine, self.snapshot_id, self.request(), self.settings, model=FunctionModel(respond))
        self.assertEqual(result.status, 'answered')
        self.assertEqual(result.model_requests, 2)
        self.assertEqual([event.tool for event in result.tool_events], ['search_code'])
        self.assertEqual(result.evidence[0].file_id, self.file_id)
        self.assertEqual(result.evidence[0].content, 'export function validate(n: number) {\n  return n > 0;\n}')
        self.assertEqual(result.findings[0].evidence_ids, ['E1'])

    def test_automatic_source_reads_are_bounded(self):
        context = InvestigationContext(self.engine, self.snapshot_id, '', False)
        for _ in range(4):
            result = context.search_with_evidence('validate', 'keyword')
            self.assertEqual(result['source_evidence']['evidence_id'], 'E1')
        result = context.search_with_evidence('validate', 'keyword')
        self.assertIsNone(result['source_evidence'])
        self.assertTrue(result['items'])
        self.assertEqual(len(context.evidence), 1)
        self.assertEqual(context.auto_source_reads, 4)

    def test_finalization_reserves_a_citation_retry(self):
        calls = []

        def respond(messages, info):
            calls.append(bool(info.function_tools))
            step = len(calls)
            if step == 1:
                part = ToolCallPart('search_code', {'query': 'validate'})
            elif step <= 4:
                part = ToolCallPart('read_source', {'file_id': str(self.file_id)})
            else:
                self.assertFalse(info.function_tools)
                part = ToolCallPart(info.output_tools[0].name, {
                    'status': 'answered',
                    'findings': [{'text': 'validate returns whether n is positive.',
                                  'evidence_ids': ['E999' if step == 5 else 'E1']}],
                })
            return ModelResponse(parts=[part])

        result = investigate(self.engine, self.snapshot_id, self.request(), self.settings, model=FunctionModel(respond))
        self.assertEqual(calls, [True, True, True, True, False, False])
        self.assertEqual(result.status, 'answered')
        self.assertEqual(result.model_requests, 6)
        self.assertEqual(len(result.tool_events), 4)
        self.assertEqual(result.findings[0].evidence_ids, ['E1'])

    def test_tools_reject_foreign_files_and_unavailable_semantic_search(self):
        context = InvestigationContext(self.engine, self.snapshot_id, '', False)
        for function in [lambda: context.read(self.foreign_id, 1, 40),
                         lambda: context.inspect(self.foreign_id, 'both', 0),
                         lambda: context.search('validation', 'hybrid')]:
            result = context.call('test', {}, function)
            self.assertIn('error', result)
        self.assertEqual(context.evidence, {})
        self.assertTrue(all(not event.ok for event in context.events))

    def test_large_windows_shrink_and_duplicate_reads_reuse_evidence(self):
        with Session(self.engine) as db:
            db.get(SourceFile, self.file_id).content = '\n'.join(['x' * 500] * 30)
            db.commit()
        context = InvestigationContext(self.engine, self.snapshot_id, '')
        first = context.read(self.file_id, 1, 40)
        second = context.read(self.file_id, 1, 40)
        self.assertLessEqual(len(first['content']), 6000)
        self.assertLess(first['end_line'], 30)
        self.assertEqual(first['evidence_id'], second['evidence_id'])
        self.assertEqual(len(context.evidence), 1)

    def test_missing_key_fails_before_provider_call(self):
        with self.assertRaisesRegex(InvestigationFailure, 'CODETRAIL_GEMINI_API_KEY'):
            investigate(self.engine, self.snapshot_id, self.request(), self.settings)

    def test_provider_failures_report_status_without_sensitive_body(self):
        for status in (400, 401, 403, 404, 429, 500, None):
            with self.subTest(status=status):
                body = {'error': {'message': 'secret-key-and-source', 'details': [
                    {'reason': 'API_KEY_INVALID'}, {'reason': 'secret-key-and-source'}]}}
                error = (ModelHTTPError(status, 'test', body=body) if status is not None
                         else ModelAPIError('test', 'secret-key-and-source', body=body))
                def respond(messages, info):
                    raise error
                with self.assertLogs('app.agent.runner', level='WARNING') as logs:
                    with self.assertRaises(InvestigationFailure) as caught:
                        investigate(self.engine, self.snapshot_id, self.request(), self.settings,
                                    model=FunctionModel(respond))
                detail = str(caught.exception)
                self.assertIn(f'HTTP {status}' if status else 'no HTTP status', detail)
                self.assertIn('API_KEY_INVALID', detail)
                self.assertNotIn('secret-key-and-source', detail)
                self.assertNotIn('secret-key-and-source', '\n'.join(logs.output))

    def test_hybrid_search_has_a_separate_two_call_budget(self):
        context = InvestigationContext(self.engine, self.snapshot_id, 'test-key', True)
        result = SimpleNamespace(warnings=['Partial coverage'], embedded_chunks=1, total_chunks=10, items=[])
        with (patch('app.agent.context.retrieve_chunks', return_value=result) as retrieve,
              patch('app.agent.context.httpx.Client')):
            for _ in range(2):
                self.assertEqual(context.search('validation', 'hybrid')['warnings'], ['Partial coverage'])
            with self.assertRaisesRegex(ValueError, 'two-call budget'):
                context.search('validation', 'hybrid')
        self.assertEqual(retrieve.call_count, 2)

    def test_non_http_failures_expose_category_without_raw_error_data(self):
        for error_class in (ModelTimeoutError, ModelConnectionError, ModelEmptyResponseError, ModelInvalidResponseError):
            with self.subTest(category=error_class.__name__):
                arguments = {'phase': 'read'} if error_class is ModelTimeoutError else {}
                error = error_class('test', 'private-key-or-provider-message', **arguments)
                detail = model_failure_detail(error)
                self.assertIn('no HTTP status', detail)
                self.assertIn('category=' + error_class.__name__, detail)
                self.assertNotIn('private-key-or-provider-message', detail)
                if error_class is ModelTimeoutError:
                    self.assertIn('phase=read', detail)

    def test_api_loop_and_snapshot_validation(self):
        model, _ = self.scripted_model()
        def run(engine, snapshot_id, payload, settings):
            return investigate(engine, snapshot_id, payload, settings, model=model)
        with TestClient(create_app(self.settings)) as client:
            endpoint = f'/snapshots/{self.snapshot_id}/investigations'
            with patch('app.routes.investigations.investigate', side_effect=run):
                response = client.post(endpoint, json=self.request().model_dump())
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['status'], 'answered')
            self.assertEqual(client.post(endpoint, json={'question': '   '}).status_code, 422)
            self.assertEqual(client.post(f'/snapshots/{uuid4()}/investigations', json=self.request().model_dump()).status_code, 404)
            self.assertEqual(client.post(f'/snapshots/{self.pending_id}/investigations', json=self.request().model_dump()).status_code, 409)
            self.assertEqual(client.post(endpoint, json=self.request().model_dump()).status_code, 503)
