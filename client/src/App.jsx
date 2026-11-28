import { useCallback, useState } from 'react';
import { useSessions } from './hooks/useSessions.js';
import { useChat } from './hooks/useChat.js';
import { useDocuments } from './hooks/useDocuments.js';
import { chatApi } from './api/chatApi.js';

import Sidebar from './components/Sidebar.jsx';
import MessageList from './components/MessageList.jsx';
import Composer from './components/Composer.jsx';
import ContextMeter from './components/ContextMeter.jsx';
import ContextInspector from './components/ContextInspector.jsx';
import DocumentPanel from './components/DocumentPanel.jsx';
import DocumentScope from './components/DocumentScope.jsx';
import DropVeil from './components/DropVeil.jsx';

/**
 * Wires the pieces together:
 *
 *   useSessions  -> which conversation are we in       (session management)
 *   useChat      -> that conversation's messages       (conversation history)
 *   useDocuments -> the library, and what this chat may search   (retrieval)
 *   ContextMeter -> what fits in the next request      (context window)
 *   roles        -> user / assistant / system          (message roles)
 */
export default function App() {
  const {
    sessions,
    activeId,
    loading: sessionsLoading,
    error: sessionsError,
    setActiveId,
    createSession,
    deleteSession,
    refresh,
  } = useSessions();

  // After each turn the sidebar needs new titles and message counts.
  const onTurnComplete = useCallback(() => refresh(), [refresh]);

  const {
    messages,
    streamingText,
    liveSources,
    contextStats,
    isStreaming,
    loading: chatLoading,
    error: chatError,
    send,
    stop,
    clear,
  } = useChat(activeId, { onTurnComplete });

  const {
    documents,
    attachedIds,
    uploads,
    loading: docsLoading,
    error: docsError,
    clearError: clearDocsError,
    uploadFiles,
    uploadText,
    dismissUpload,
    removeDocument,
    retry,
    toggleAttach,
  } = useDocuments(activeId);

  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [sidebarTab, setSidebarTab] = useState('chats');
  const [inspectorData, setInspectorData] = useState(null);

  const activeSession = sessions.find((s) => s.id === activeId);
  const error = sessionsError || chatError || docsError;

  /** Open the library, wherever the user was. */
  const showDocuments = useCallback(() => {
    setSidebarOpen(true);
    setSidebarTab('docs');
  }, []);

  /** A file dropped anywhere should land somewhere the user can see it. */
  const handleDroppedFiles = useCallback(
    (files) => {
      showDocuments();
      uploadFiles(files);
    },
    [showDocuments, uploadFiles]
  );

  async function handleInspect() {
    try {
      setInspectorData(await chatApi.getContext(activeId));
    } catch (err) {
      console.error(err);
    }
  }

  async function handleClear() {
    if (confirm('Clear this conversation? The chatbot will forget everything in it.')) {
      await clear();
    }
  }

  return (
    <div className="app">
      <Sidebar
        sessions={sessions}
        activeId={activeId}
        onSelect={setActiveId}
        onCreate={createSession}
        onDelete={deleteSession}
        open={sidebarOpen}
        onToggle={() => setSidebarOpen(false)}
        tab={sidebarTab}
        onTabChange={setSidebarTab}
        docCount={attachedIds.size}
      >
        <DocumentPanel
          documents={documents}
          attachedIds={attachedIds}
          uploads={uploads}
          loading={docsLoading}
          onToggleAttach={toggleAttach}
          onDelete={removeDocument}
          onRetry={retry}
          onUploadFiles={uploadFiles}
          onUploadText={uploadText}
          onDismissUpload={dismissUpload}
        />
      </Sidebar>

      <main className="main">
        <header className="topbar">
          {!sidebarOpen && (
            <button className="btn btn--icon" onClick={() => setSidebarOpen(true)} title="Show sidebar">
              »
            </button>
          )}

          <div className="topbar__title">
            <h1>{activeSession?.title ?? 'Context-Aware Chatbot'}</h1>
            <span className="topbar__model">{contextStats?.model ?? 'loading…'}</span>
          </div>

          <button className="btn btn--ghost" onClick={handleClear} disabled={messages.length === 0}>
            Clear history
          </button>
        </header>

        {error && (
          <div className="banner banner--error" onClick={clearDocsError}>
            {error}
          </div>
        )}

        <MessageList
          messages={messages}
          streamingText={streamingText}
          liveSources={liveSources}
          loading={sessionsLoading || chatLoading}
        />

        <footer className="footer">
          <DocumentScope
            documents={documents}
            attachedIds={attachedIds}
            onManage={showDocuments}
          />
          <ContextMeter stats={contextStats} onInspect={handleInspect} />
          <Composer
            onSend={send}
            onStop={stop}
            isStreaming={isStreaming}
            disabled={!activeId || sessionsLoading}
          />
        </footer>
      </main>

      <ContextInspector data={inspectorData} onClose={() => setInspectorData(null)} />
      <DropVeil onFiles={handleDroppedFiles} />
    </div>
  );
}
