/**
 * The document library, and which documents the current chat can search.
 *
 * Documents are global: uploaded once, reusable in any conversation. What is
 * per-chat is the SELECTION - the subset this chat is allowed to search.
 *
 * Ingestion is slow and happens on the server in the background, so this hook
 * polls for status rather than opening a stream. See usePollWhilePending for
 * why polling is the right call here.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { chatApi } from '../api/chatApi.js';

export const ACCEPTED_EXTENSIONS = ['.pdf', '.txt', '.md', '.markdown', '.docx'];
export const MAX_UPLOAD_BYTES = 10_000_000;

// Statuses that mean the server is still working on this document.
const PENDING = new Set(['uploading', 'parsing', 'embedding']);

const isPending = (documents) => documents.some((d) => PENDING.has(d.status));

export function useDocuments(sessionId) {
  const [documents, setDocuments] = useState([]);
  const [attachedIds, setAttachedIds] = useState(() => new Set());
  const [uploads, setUploads] = useState([]);   // in-flight only, with a tempId
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Mirrors of state for callbacks that must not re-create on every change.
  const attachedRef = useRef(attachedIds);
  attachedRef.current = attachedIds;

  // Guards against an older attach response overwriting a newer one.
  const seqRef = useRef(0);

  // documentId -> the session it was uploaded from, so a document that
  // finishes after the user has wandered off still lands in the right chat.
  const autoAttachRef = useRef(new Map());

  const sessionRef = useRef(sessionId);
  sessionRef.current = sessionId;

  /**
   * Reload the library. Deliberately depends on NOTHING, so its identity is
   * stable - the polling effect below re-arms whenever this changes, and an
   * unstable refresh would reset the backoff on every render.
   */
  const refresh = useCallback(async () => {
    try {
      const list = await chatApi.listDocuments();
      setDocuments(list);
      setError(null);
      await settleAutoAttach(list);
      return list;
    } catch (err) {
      setError(err.message);
      return [];
    }
  }, []);

  /** Attach documents that just became ready to wherever they were uploaded. */
  async function settleAutoAttach(list) {
    const waiting = autoAttachRef.current;
    if (waiting.size === 0) return;

    for (const document of list) {
      const origin = waiting.get(document.id);
      if (!origin) continue;
      if (document.status === 'failed') {
        waiting.delete(document.id);
        continue;
      }
      if (document.status !== 'ready') continue;

      waiting.delete(document.id);
      try {
        const current = await chatApi.getSessionDocuments(origin);
        const next = [...new Set([...current.documentIds, document.id])];
        const saved = await chatApi.setSessionDocuments(origin, next);
        // Only touch local state if that chat is the one on screen.
        if (origin === sessionRef.current) setAttachedIds(new Set(saved));
      } catch {
        // Not worth surfacing: the checkbox is right there.
      }
    }
  }

  // Load the library once.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      await refresh();
      if (!cancelled) setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [refresh]);

  // Load this chat's selection whenever the active chat changes.
  useEffect(() => {
    if (!sessionId) {
      setAttachedIds(new Set());
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const { documentIds } = await chatApi.getSessionDocuments(sessionId);
        if (!cancelled) setAttachedIds(new Set(documentIds));
      } catch (err) {
        if (!cancelled) setError(err.message);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  usePollWhilePending(documents, refresh);

  // ----------------------------------------------------------------
  //  Uploading
  // ----------------------------------------------------------------

  const uploadFiles = useCallback(
    async (files) => {
      const list = Array.from(files ?? []);
      if (list.length === 0) return;

      for (const file of list) {
        const problem = validateFile(file);
        if (problem) {
          setError(problem);
          continue;
        }

        const tempId = `upload-${Date.now()}-${Math.random().toString(36).slice(2)}`;
        const origin = sessionRef.current;
        setUploads((prev) => [...prev, { tempId, filename: file.name, percent: 0 }]);

        try {
          const document = await chatApi.uploadDocument({
            file,
            onProgress: (percent) =>
              setUploads((prev) =>
                prev.map((u) => (u.tempId === tempId ? { ...u, percent } : u))
              ),
          });

          if (origin) autoAttachRef.current.set(document.id, origin);
          setUploads((prev) => prev.filter((u) => u.tempId !== tempId));
          await refresh();
        } catch (err) {
          if (err.name === 'AbortError') {
            setUploads((prev) => prev.filter((u) => u.tempId !== tempId));
          } else {
            setUploads((prev) =>
              prev.map((u) => (u.tempId === tempId ? { ...u, error: err.message } : u))
            );
            setError(err.message);
          }
        }
      }
    },
    [refresh]
  );

  const uploadText = useCallback(
    async (title, content) => {
      if (!content.trim()) {
        setError('There is no text to add.');
        return;
      }
      try {
        const origin = sessionRef.current;
        const document = await chatApi.pasteDocument(title || 'Pasted text', content);
        if (origin) autoAttachRef.current.set(document.id, origin);
        await refresh();
      } catch (err) {
        setError(err.message);
      }
    },
    [refresh]
  );

  const dismissUpload = useCallback((tempId) => {
    setUploads((prev) => prev.filter((u) => u.tempId !== tempId));
  }, []);

  // ----------------------------------------------------------------
  //  Library management
  // ----------------------------------------------------------------

  const removeDocument = useCallback(
    async (id) => {
      try {
        await chatApi.deleteDocument(id);
        setDocuments((prev) => prev.filter((d) => d.id !== id));
        setAttachedIds((prev) => {
          const next = new Set(prev);
          next.delete(id);
          return next;
        });
      } catch (err) {
        setError(err.message);
      }
    },
    []
  );

  const retry = useCallback(
    async (id) => {
      try {
        await chatApi.reindexDocument(id);
        await refresh();
      } catch (err) {
        setError(err.message);
      }
    },
    [refresh]
  );

  /**
   * Tick or untick one document for this chat.
   *
   * The server is sent the COMPLETE set, not "add this one" - that makes the
   * write idempotent, so clicking several checkboxes quickly cannot interleave
   * into a state nobody asked for. The sequence number then ignores any
   * response that has been overtaken by a later click.
   */
  const toggleAttach = useCallback(
    async (id) => {
      if (!sessionId) return;

      const previous = attachedRef.current;
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);

      setAttachedIds(next);               // optimistic: a checkbox must feel instant
      const mine = ++seqRef.current;

      try {
        const saved = await chatApi.setSessionDocuments(sessionId, [...next]);
        if (mine === seqRef.current) setAttachedIds(new Set(saved));
      } catch (err) {
        if (mine === seqRef.current) {
          setAttachedIds(previous);       // put the tick back where it was
          setError(err.message);
        }
      }
    },
    [sessionId]
  );

  return {
    documents,
    attachedIds,
    uploads,
    loading,
    error,
    clearError: useCallback(() => setError(null), []),
    uploadFiles,
    uploadText,
    dismissUpload,
    removeDocument,
    retry,
    toggleAttach,
    refresh,
  };
}

/** Reject the two common mistakes locally, without a round-trip. */
export function validateFile(file) {
  const dot = file.name.lastIndexOf('.');
  const extension = dot === -1 ? '' : file.name.slice(dot).toLowerCase();

  if (!ACCEPTED_EXTENSIONS.includes(extension)) {
    return `${file.name} is not supported - use PDF, DOCX, TXT or Markdown.`;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    const mb = (file.size / 1_000_000).toFixed(1);
    return `${file.name} is ${mb} MB - the limit is ${MAX_UPLOAD_BYTES / 1_000_000} MB.`;
  }
  return null;
}

/**
 * Poll the library while anything is still ingesting.
 *
 * Why polling and not a stream: browsers allow only about six concurrent
 * connections per origin, and the chat reply already holds one open. A status
 * stream per document would exhaust that budget after a handful of uploads,
 * and it would be paying streaming's whole cost - reconnects, abort handling,
 * a dispatch branch - to deliver a status word and a count.
 *
 * Polling also self-heals: it survives a reload, a second tab, and a server
 * restart in the middle of an upload, none of which a stream handles for free.
 */
function usePollWhilePending(documents, refresh) {
  const pending = isPending(documents);
  const startedAt = useRef(0);

  useEffect(() => {
    if (!pending) {
      startedAt.current = 0;
      return undefined;
    }
    if (!startedAt.current) startedAt.current = Date.now();

    let stopped = false;
    let timer = null;

    // Fast while the user is watching the first few seconds, then relax.
    const delay = () => {
      const elapsed = Date.now() - startedAt.current;
      if (elapsed < 10_000) return 1_000;
      if (elapsed < 60_000) return 2_500;
      return 5_000;
    };

    const tick = async () => {
      if (stopped) return;
      // Polling every second for a tab nobody is looking at is just rude.
      if (document.visibilityState === 'visible') await refresh();
      if (stopped) return;
      timer = setTimeout(tick, delay());
    };

    timer = setTimeout(tick, delay());

    // Coming back to the tab should show the truth at once, not in five seconds.
    const onVisible = () => {
      if (document.visibilityState === 'visible') refresh();
    };
    window.addEventListener('visibilitychange', onVisible);

    return () => {
      stopped = true;
      clearTimeout(timer);
      window.removeEventListener('visibilitychange', onVisible);
    };
  }, [pending, refresh]);
}
