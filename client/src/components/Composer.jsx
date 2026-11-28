import { useEffect, useRef, useState } from 'react';

/**
 * The input box.
 * Enter sends, Shift+Enter makes a new line, and the send button becomes a
 * stop button while a reply is streaming.
 */
export default function Composer({ onSend, onStop, isStreaming, disabled }) {
  const [value, setValue] = useState('');
  const textareaRef = useRef(null);

  // Grow the textarea with its content, up to a limit.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  function submit(event) {
    event?.preventDefault();
    if (!value.trim() || isStreaming) return;
    onSend(value);
    setValue('');
  }

  function handleKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey) submit(event);
  }

  return (
    <form className="composer" onSubmit={submit}>
      <textarea
        ref={textareaRef}
        className="composer__input"
        value={value}
        rows={1}
        placeholder={isStreaming ? 'Generating reply…' : 'Send a message…  (Shift+Enter for a new line)'}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={handleKeyDown}
        disabled={disabled}
      />

      {isStreaming ? (
        <button type="button" className="btn btn--stop" onClick={onStop}>
          Stop
        </button>
      ) : (
        <button type="submit" className="btn btn--primary" disabled={!value.trim() || disabled}>
          Send
        </button>
      )}
    </form>
  );
}
