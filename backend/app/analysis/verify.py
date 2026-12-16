"""Live check: submit one question, reopen its report, and verify source provenance."""
import argparse
import sys
from uuid import UUID

import httpx
from pydantic import ValidationError

from app.agent.schemas import InvestigationRequest
from app.config import Settings
from app.schemas.investigations import SavedInvestigation
from app.schemas.retrieval import SourceResponse
from app.schemas.snapshots import SnapshotResponse


class VerificationError(Exception):
    pass


def request_json(client, method, path, **kwargs):
    response = client.request(method, path, **kwargs)
    try:
        data = response.json()
    except ValueError as exc:
        raise VerificationError(f'HTTP {response.status_code}: API did not return JSON') from exc
    if response.status_code != 200:
        detail = data.get('detail') if isinstance(data, dict) else None
        message = detail if isinstance(detail, str) else 'API request failed'
        raise VerificationError(f'HTTP {response.status_code}: {message}')
    return data


def verify(client, snapshot_id: UUID, question: str, semantic: bool) -> SavedInvestigation:
    payload = InvestigationRequest(question=question, use_semantic=semantic)
    snapshot = SnapshotResponse.model_validate(request_json(client, 'GET', f'/snapshots/{snapshot_id}', timeout=10))
    if snapshot.id != snapshot_id or snapshot.status != 'ready':
        raise VerificationError('Requested snapshot must exist and be structurally ready')
    # Verify history/storage availability before invoking a paid endpoint.
    request_json(client, 'GET', f'/snapshots/{snapshot_id}/investigations?limit=1', timeout=10)
    report = SavedInvestigation.model_validate(request_json(
        client, 'POST', f'/snapshots/{snapshot_id}/investigations', json=payload.model_dump()))
    if report.snapshot_id != snapshot_id or report.commit_sha != snapshot.commit_sha:
        raise VerificationError('Returned report does not match the requested snapshot/commit')
    if report.question != payload.question:
        raise VerificationError('Returned report does not match the submitted question')
    reopened = SavedInvestigation.model_validate(request_json(client, 'GET', f'/investigations/{report.id}', timeout=10))
    if reopened.model_dump(mode='json') != report.model_dump(mode='json'):
        raise VerificationError('Reopened report differs from the POST response')
    ids = {item.evidence_id for item in report.evidence}
    if len(ids) != len(report.evidence):
        raise VerificationError('Duplicate evidence IDs in report')
    for claim in report.findings + report.proposed_changes:
        if any(evidence_id not in ids for evidence_id in claim.evidence_ids):
            raise VerificationError('A claim references an unknown evidence ID')
    for item in report.evidence:
        if item.snapshot_id != snapshot_id or item.commit_sha != snapshot.commit_sha:
            raise VerificationError('Source evidence belongs to a different snapshot/commit')
        actual = SourceResponse.model_validate(request_json(
            client, 'GET', f'/snapshots/{snapshot_id}/files/{item.file_id}/source',
            params={'start_line': item.start_line, 'limit': item.end_line - item.start_line + 1}, timeout=10))
        if actual.model_dump(mode='json') != item.model_dump(mode='json', exclude={'evidence_id'}):
            raise VerificationError('Saved evidence differs from the source endpoint')
    if report.status == 'answered' and (not report.findings or not report.evidence):
        raise VerificationError('Answered report has no findings or source evidence')
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot_id', type=UUID)
    parser.add_argument('--question', required=True)
    parser.add_argument('--semantic', action='store_true', help='Allow hybrid search; default is keyword-only')
    parser.add_argument('--api-url', default='http://127.0.0.1:8000')
    args = parser.parse_args()
    posted = False
    try:
        def track(request):
            nonlocal posted
            if request.method == 'POST':
                posted = True
        token = Settings().write_token.get_secret_value()
        headers = {'Authorization': f'Bearer {token}'} if token else {}
        with httpx.Client(base_url=args.api_url.rstrip('/'), timeout=120, headers=headers,
                          event_hooks={'request': [track]}) as client:
            report = verify(client, args.snapshot_id, args.question, args.semantic)
        print(f'Report: {report.id}; status: {report.status}; commit: {report.commit_sha}')
        print(f'Checked {len(report.evidence)} source windows; saved report round-trip matches')
        print(f'Model requests: {report.model_requests}; extra provider retries: {report.provider_retries}; '
              f'embeddings: {report.embedded_chunks}/{report.total_chunks}')
        if report.status != 'answered':
            print('PARTIAL: report is saved, but a successful answered investigation is not confirmed')
            return 2
        print('PASS: live flow and source provenance verified. Review claim correctness manually.')
        return 0
    except (httpx.HTTPError, VerificationError, ValidationError, ValueError) as exc:
        message = str(exc) if isinstance(exc, VerificationError) else 'Request/configuration or response validation failed'
        print(f'Error: {message}', file=sys.stderr)
        if posted:
            print('A POST was attempted. Check history before rerunning; the report may already be saved.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
