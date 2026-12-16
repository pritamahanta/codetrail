"""Gemini Embedding 2, fixed dimensions and retrieval formatting."""
import math

import httpx

MODEL = 'gemini-embedding-2'
DIMENSIONS = 768
PROFILE = f'{MODEL}:code-v1:{DIMENSIONS}'


class EmbeddingError(Exception):
    pass


class GeminiEmbeddings:
    def __init__(self, api_key: str, client: httpx.Client):
        if not api_key.strip():
            raise EmbeddingError('Set CODETRAIL_GEMINI_API_KEY in backend/.env')
        self.api_key = api_key
        self.client = client

    def _embed(self, text: str) -> list[float]:
        try:
            response = self.client.post(
                f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:embedContent',
                headers={'x-goog-api-key': self.api_key},
                json={'model': f'models/{MODEL}', 'content': {'parts': [{'text': text}]},
                      'embedContentConfig': {'outputDimensionality': DIMENSIONS, 'autoTruncate': False}},
            )
        except httpx.HTTPError as exc:
            raise EmbeddingError('Gemini network request failed; retry later') from exc
        if response.status_code == 429:
            raise EmbeddingError('Gemini quota/rate limit reached; retry later')
        if response.status_code in {401, 403, 404}:
            raise EmbeddingError('Gemini access denied or embedding model unavailable; check key/model access')
        if response.status_code != 200:
            raise EmbeddingError(f'Gemini rejected the embedding request ({response.status_code}); check input/configuration')
        try:
            values = response.json()['embedding']['values']
            if (not isinstance(values, list) or len(values) != DIMENSIONS
                    or any(type(value) not in {int, float} or not math.isfinite(value) for value in values)):
                raise ValueError('Invalid vector')
            norm = math.hypot(*values)
            if not math.isfinite(norm) or norm == 0:
                raise ValueError('Invalid vector norm')
            return [value / norm for value in values]
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise EmbeddingError('Gemini returned an invalid embedding') from exc

    def document(self, content: str, title: str) -> list[float]:
        return self._embed(f'title: {title} | text: {content}')

    def query(self, text: str) -> list[float]:
        return self._embed(f'task: code retrieval | query: {text}')
