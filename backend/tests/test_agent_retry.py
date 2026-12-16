import unittest
from unittest.mock import AsyncMock, patch

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import FunctionModel

from app.agent.retry import TransientRetryModel


class RetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_503_and_preserves_the_request(self):
        seen = []
        def respond(messages, info):
            seen.append(messages)
            if len(seen) < 3:
                raise ModelHTTPError(503, 'test', body={'secret': 'private-provider-data'})
            return ModelResponse(parts=[TextPart('ok')])
        model = TransientRetryModel(FunctionModel(respond))
        messages = []
        with (patch('app.agent.retry.asyncio.sleep', new_callable=AsyncMock) as sleep,
              patch('app.agent.retry.random.uniform', return_value=0),
              self.assertLogs('app.agent.retry', level='WARNING') as logs):
            response = await model.request(messages, None, ModelRequestParameters())
        self.assertEqual(response.parts[0].content, 'ok')
        self.assertEqual(model.provider_retries, 2)
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [1, 2])
        self.assertTrue(all(item is messages for item in seen))
        self.assertNotIn('private-provider-data', '\n'.join(logs.output))

    async def test_total_retry_budget_is_shared_between_model_requests(self):
        calls = 0
        def respond(messages, info):
            nonlocal calls
            calls += 1
            if calls in {1, 3, 5}:
                raise ModelHTTPError(503, 'test')
            return ModelResponse(parts=[TextPart('ok')])
        model = TransientRetryModel(FunctionModel(respond))
        with patch('app.agent.retry.asyncio.sleep', new_callable=AsyncMock), self.assertLogs('app.agent.retry'):
            await model.request([], None, ModelRequestParameters())
            await model.request([], None, ModelRequestParameters())
            with self.assertRaises(ModelHTTPError):
                await model.request([], None, ModelRequestParameters())
        self.assertEqual(calls, 5)
        self.assertEqual(model.provider_retries, 2)

    async def test_other_provider_errors_are_not_retried(self):
        for status in [400, 401, 403, 404, 429, 500, 504]:
            with self.subTest(status=status):
                def respond(messages, info):
                    raise ModelHTTPError(status, 'test')
                model = TransientRetryModel(FunctionModel(respond))
                with patch('app.agent.retry.asyncio.sleep', new_callable=AsyncMock) as sleep:
                    with self.assertRaises(ModelHTTPError):
                        await model.request([], None, ModelRequestParameters())
                    sleep.assert_not_awaited()
                self.assertEqual(model.provider_retries, 0)
