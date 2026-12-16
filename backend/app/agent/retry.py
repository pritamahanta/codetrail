import asyncio
import logging
import random

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.models.wrapper import WrapperModel


class TransientRetryModel(WrapperModel):
    """Share two extra HTTP-503 attempts across one investigation's model calls."""

    def __init__(self, wrapped):
        super().__init__(wrapped)
        self.provider_retries = 0

    async def request(self, messages, model_settings, model_request_parameters):
        while True:
            try:
                return await self.wrapped.request(messages, model_settings, model_request_parameters)
            except ModelHTTPError as exc:
                if exc.status_code != 503 or self.provider_retries >= 2:
                    raise
                delay = 2 ** self.provider_retries + random.uniform(0, 0.5)
                logging.getLogger(__name__).warning('Gemini HTTP 503; retry %s/2 after %.1fs',
                                                     self.provider_retries + 1, delay)
                await asyncio.sleep(delay)
                self.provider_retries += 1
