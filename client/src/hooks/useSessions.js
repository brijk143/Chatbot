/**
 * Session management, from the UI's point of view.
 *
 * Owns the list of conversations in the sidebar and which one is active.
 * The active session id is kept in localStorage, so a page refresh drops you
 * back into the same chat.
 */
import { useCallback, useEffect, useState } from 'react';
import { chatApi } from '../api/chatApi.js';

const LAST_SESSION_KEY = 'chatbot:lastSessionId';

export function useSessions() {
  const [sessions, setSessions] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const list = await chatApi.listSessions();
      setSessions(list);
      return list;
    } catch (err) {
      setError(err.message);
      return [];
    }
  }, []);

  // On first load: pick up where the user left off, or start a chat.
  useEffect(() => {
    (async () => {
      const list = await refresh();
      const remembered = localStorage.getItem(LAST_SESSION_KEY);

      if (remembered && list.some((s) => s.id === remembered)) {
        setActiveId(remembered);
      } else if (list.length > 0) {
        setActiveId(list[0].id);
      } else {
        try {
          const created = await chatApi.createSession();
          setSessions([created]);
          setActiveId(created.id);
        } catch (err) {
          setError(err.message);
        }
      }
      setLoading(false);
    })();
  }, [refresh]);

  // Remember the active chat across refreshes.
  useEffect(() => {
    if (activeId) localStorage.setItem(LAST_SESSION_KEY, activeId);
  }, [activeId]);

  const createSession = useCallback(async () => {
    const created = await chatApi.createSession();
    setSessions((prev) => [created, ...prev]);
    setActiveId(created.id);
    return created;
  }, []);

  const deleteSession = useCallback(
    async (id) => {
      await chatApi.deleteSession(id);
      const remaining = sessions.filter((s) => s.id !== id);
      setSessions(remaining);

      if (activeId === id) {
        if (remaining.length > 0) setActiveId(remaining[0].id);
        else await createSession();
      }
    },
    [sessions, activeId, createSession]
  );

  const renameSession = useCallback(async (id, title) => {
    const updated = await chatApi.renameSession(id, title);
    setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, ...updated } : s)));
  }, []);

  return {
    sessions,
    activeId,
    loading,
    error,
    setActiveId,
    createSession,
    deleteSession,
    renameSession,
    refresh,
  };
}
