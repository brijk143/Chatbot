/**
 * Every network call the UI makes, in one place.
 *
 * Requests go to /api/... which Vite proxies to the FastAPI server. The Groq
 * and Cohere API keys live only on that server - neither reaches the browser.
 */

/**
 * Pull a readable message out of an error response.
 *
 * FastAPI reports errors as {"detail": ...}, and for validation failures
 * `detail` is an ARRAY of objects rather than a string - which is why reading
 * it naively would show "[object Object]" in the error banner. Upload
 * rejections (wrong file type, too large, no readable text) all arrive this
 * way, so getting this right is what makes them visible at all.
 */
function messageFromErrorBody(body, status) {
  const detail = body?.detail ?? body?.error;

  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail.map((item) => item.msg || JSON.stringify(item)).join('; ');
  }
  if (detail && typeof detail === 'object' && detail.msg) return detail.msg;

  return `Request failed (${status})`;
}

async function request(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });

  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(messageFromErrorBody(body, response.status));
  }

  return response.status === 204 ? null : response.json();
}

export const chatApi = {
  health: () => request('/health'),

  // --- session management ---
  listSessions: () => request('/sessions'),
  createSession: () => request('/sessions', { method: 'POST', body: JSON.stringify({}) }),
  getSession: (id) => request(`/sessions/${id}`),
  renameSession: (id, title) =>
    request(`/sessions/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) }),
  deleteSession: (id) => request(`/sessions/${id}`, { method: 'DELETE' }),
  clearMessages: (id) => request(`/sessions/${id}/messages`, { method: 'DELETE' }),

  // --- context inspection ---
  getContext: (id) => request(`/sessions/${id}/context`),

  // --- the document library ---
  listDocuments: () => request('/documents'),
  getDocument: (id) => request(`/documents/${id}`),
  deleteDocument: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  reindexDocument: (id) => request(`/documents/${id}/reindex`, { method: 'POST', body: '{}' }),
  pasteDocument: (filename, content) =>
    request('/documents/paste', { method: 'POST', body: JSON.stringify({ filename, content }) }),

  // --- which documents a chat can search ---
  getSessionDocuments: (sessionId) => request(`/sessions/${sessionId}/documents`),
  setSessionDocuments: (sessionId, documentIds) =>
    request(`/sessions/${sessionId}/documents`, {
      method: 'PUT',
      body: JSON.stringify({ documentIds }),
    }),

  /**
   * Upload one document.
   *
   * Two things here are deliberate and easy to get wrong:
   *
   *   1. We never set Content-Type. The browser has to generate
   *      "multipart/form-data; boundary=----WebKitFormBoundary..." itself.
   *      Setting the header by hand omits the boundary, and the server then
   *      cannot parse the body at all - for an opaque 400 with no clue why.
   *
   *   2. XMLHttpRequest rather than fetch, because fetch cannot report upload
   *      progress. A 15 MB PDF on a slow connection needs a moving bar, not a
   *      frozen screen.
   *
   * @param {object} params
   * @param {File} params.file
   * @param {(percent: number) => void} [params.onProgress]
   * @param {AbortSignal} [params.signal]
   */
  uploadDocument({ file, onProgress, signal }) {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      form.append('file', file, file.name);

      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/documents');
      xhr.responseType = 'json';
      // NO xhr.setRequestHeader('Content-Type', ...) - see above.

      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          onProgress?.(Math.round((event.loaded / event.total) * 100));
        }
      };

      xhr.onload = () => {
        // responseType 'json' means this is already parsed - but it is null
        // if the body was not valid JSON, hence the fallback.
        const body = xhr.response ?? {};
        if (xhr.status >= 200 && xhr.status < 300) resolve(body);
        else reject(new Error(messageFromErrorBody(body, xhr.status)));
      };

      xhr.onerror = () => reject(new Error('Upload failed - is the server running?'));
      xhr.onabort = () =>
        reject(Object.assign(new Error('Upload cancelled'), { name: 'AbortError' }));

      signal?.addEventListener('abort', () => xhr.abort(), { once: true });
      xhr.send(form);
    });
  },

  /**
   * Send a message and stream the reply.
   *
   * We use fetch rather than EventSource because EventSource cannot issue a
   * POST, and we need to send the message body.
   *
   * @param {object} params
   * @param {string} params.sessionId
   * @param {string} params.content
   * @param {AbortSignal} [params.signal]        - abort to stop generation
   * @param {(stats) => void} [params.onContext] - fires once, before the reply
   * @param {(sources) => void} [params.onSources] - document passages being quoted
   * @param {(text) => void}  [params.onDelta]   - fires for each fragment
   * @param {(payload) => void} [params.onDone]
   * @param {(message) => void} [params.onError]
   */
  async streamChat({
    sessionId,
    content,
    signal,
    onContext,
    onSources,
    onDelta,
    onDone,
    onError,
  }) {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sessionId, content }),
      signal,
    });

    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(messageFromErrorBody(body, response.status));
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      // SSE events are separated by a blank line. Keep any partial event in
      // the buffer until the rest of it arrives.
      const events = buffer.split('\n\n');
      buffer = events.pop() ?? '';

      for (const raw of events) {
        const { event, data } = parseEvent(raw);
        if (!event) continue;

        // There is no generic fallthrough: an event name missing from this
        // chain is silently dropped. Adding a server event means adding it here.
        if (event === 'context') onContext?.(data);
        else if (event === 'sources') onSources?.(data.sources);
        else if (event === 'delta') onDelta?.(data.text);
        else if (event === 'done') onDone?.(data);
        else if (event === 'error') onError?.(data.message);
      }
    }
  },
};

/** Turn a raw "event: x\ndata: {...}" block into { event, data }. */
function parseEvent(raw) {
  let event = null;
  let data = '';

  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    else if (line.startsWith('data:')) data += line.slice(5).trim();
  }

  try {
    return { event, data: data ? JSON.parse(data) : {} };
  } catch {
    return { event: null, data: {} };
  }
}
