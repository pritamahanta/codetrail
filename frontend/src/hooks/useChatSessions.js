import { useEffect, useState } from 'react';
import { chatApi } from '../services/api.js';
import { CHAT_PAGE_SIZE, validChatId } from '../utils/chatSessions.js';

export function useChatSessions(chatKey, accountScope) {
  const hasIdentity = !!chatKey || validChatId(accountScope);
  const [page, setPage] = useState(null);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(hasIdentity);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!hasIdentity) return;
    const controller = new AbortController();
    setLoading(true); setError('');
    chatApi(`/chat-sessions?offset=${offset}&limit=${CHAT_PAGE_SIZE}`, chatKey, { signal: controller.signal, accountScope })
      .then((result) => {
        if (controller.signal.aborted) return;
        if (!Array.isArray(result.items) || !result.items.every((item) =>
          validChatId(item.id) && validChatId(item.snapshot_id) && typeof item.title === 'string')) {
          throw new Error('Saved chat API returned an unexpected response.');
        }
        setPage(result);
      })
      .catch((error) => { if (!controller.signal.aborted) setError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [chatKey, accountScope, hasIdentity, offset, revision]);

  function refresh(latest = false) {
    if (latest) setOffset(0);
    setRevision((n) => n + 1);
  }

  return { items: page?.items || [], hasMore: !!page?.has_more, offset, loading, error,
    ready: hasIdentity && !!page && !error, refresh,
    older: () => setOffset((n) => n + CHAT_PAGE_SIZE),
    newer: () => setOffset((n) => Math.max(0, n - CHAT_PAGE_SIZE)) };
}
