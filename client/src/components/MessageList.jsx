import { useEffect, useRef } from 'react';
import Message from './Message.jsx';

/** The scrolling transcript. Auto-sticks to the bottom as text streams in. */
export default function MessageList({ messages, streamingText, liveSources, loading }) {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, streamingText]);

  if (loading) {
    return <div className="transcript transcript--centered">Loading conversation…</div>;
  }

  const isEmpty = messages.length === 0 && !streamingText;

  return (
    <div className="transcript">
      {isEmpty && (
        <div className="welcome">
          <h2>Start a conversation</h2>
          <p>
            Every message is saved to Postgres, so this chat remembers what you said
            earlier — even after a refresh. Tell it something about yourself, then ask
            about it a few turns later.
          </p>
          <p>
            Or open the <strong>Docs</strong> tab, add a PDF, tick it, and ask
            questions answered straight from the document.
          </p>
        </div>
      )}

      {messages.map((message) => (
        <Message
          key={message.id}
          role={message.role}
          content={message.content}
          sources={message.sources}
        />
      ))}

      {streamingText && (
        <Message role="assistant" content={streamingText} sources={liveSources} streaming />
      )}

      <div ref={bottomRef} />
    </div>
  );
}
