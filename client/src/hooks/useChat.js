/**
 * The messages of one conversation, and the act of sending a new one.
 *
 * Note what is NOT here: the history is never assembled in the browser. The
 * client sends one message, the server loads the history from Postgres and
 * decides what the model sees. The UI just renders what came back.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { chatApi } from '../api/chatApi.js';

export function useChat(sessionId, { onTurnComplete } = {}) {
  const [messages, setMessages] = useState([]);
  const [streamingText, setStreamingText] = useState('');
  // Document passages the in-flight reply is quoting. They arrive before the
  // first word, so the citations are on screen while the answer types itself.
  const [liveSources, setLiveSources] = useState([]);
  const [contextStats, setContextStats] = useState(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  // Lets the stop button abort an in-flight reply.
  const abortRef = useRef(null);

  // onDone closes over the liveSources value from when send() was called, so
  // it cannot read the state directly - this ref is what it reads instead.
  const sourcesRef = useRef([]);

  // Load this session's history whenever the active chat changes.
  useEffect(() => {
    if (!sessionId) return;

    let cancelled = false;
    setLoading(true);
    setError(null);
    setStreamingText('');
    setLiveSources([]);

    (async () => {
      try {
        const { messages: history } = await chatApi.getSession(sessionId);
        if (!cancelled) setMessages(history);

        const { stats } = await chatApi.getContext(sessionId);
        if (!cancelled) setContextStats(stats);
      } catch (err) {
        if (!cancelled) setError(err.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const send = useCallback(
    async (content) => {
      if (!sessionId || !content.trim() || isStreaming) return;

      setError(null);
      setIsStreaming(true);
      setStreamingText('');
      setLiveSources([]);
      sourcesRef.current = [];

      // Show the user's message immediately; the server is the one that
      // actually persists it, and we reconcile when the turn finishes.
      const optimistic = {
        id: `pending-${Date.now()}`,
        role: 'user',
        content: content.trim(),
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, optimistic]);

      const controller = new AbortController();
      abortRef.current = controller;

      let accumulated = '';

      try {
        await chatApi.streamChat({
          sessionId,
          content: content.trim(),
          signal: controller.signal,
          onContext: (stats) => setContextStats(stats),
          onSources: (sources) => {
            sourcesRef.current = sources ?? [];
            setLiveSources(sources ?? []);
          },
          onDelta: (text) => {
            accumulated += text;
            setStreamingText(accumulated);
          },
          onDone: ({ message }) => {
            // The server stores the citations alongside the reply, so the
            // message usually arrives with them. The ref is the fallback.
            if (message) {
              setMessages((prev) => [
                ...prev,
                { ...message, sources: message.sources ?? sourcesRef.current },
              ]);
            }
            setStreamingText('');
            setLiveSources([]);
          },
          onError: (message) => setError(message),
        });
      } catch (err) {
        // An abort is the user pressing stop, not a failure. Keep whatever
        // text had already streamed in so the partial reply isn't lost.
        if (err.name === 'AbortError') {
          if (accumulated) {
            setMessages((prev) => [
              ...prev,
              {
                id: `stopped-${Date.now()}`,
                role: 'assistant',
                content: accumulated,
                sources: sourcesRef.current,
                created_at: new Date().toISOString(),
              },
            ]);
          }
        } else {
          setError(err.message);
        }
        setStreamingText('');
        setLiveSources([]);
      } finally {
        setIsStreaming(false);
        abortRef.current = null;
        onTurnComplete?.();
      }
    },
    [sessionId, isStreaming, onTurnComplete]
  );

  const stop = useCallback(() => abortRef.current?.abort(), []);

  const clear = useCallback(async () => {
    if (!sessionId) return;
    await chatApi.clearMessages(sessionId);
    setMessages([]);
    setContextStats(null);
    onTurnComplete?.();
  }, [sessionId, onTurnComplete]);

  return {
    messages,
    streamingText,
    liveSources,
    contextStats,
    isStreaming,
    loading,
    error,
    send,
    stop,
    clear,
  };
}
