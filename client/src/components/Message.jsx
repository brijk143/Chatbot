import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import SourceList from './SourceList.jsx';

/**
 * One message bubble.
 *
 * The `role` is what the model sees too - 'user' or 'assistant'. Rendering
 * them differently is the UI's version of the same distinction.
 *
 * An assistant reply that leaned on documents carries its `sources`, so the
 * passages behind the answer sit directly under it.
 *
 * MARKDOWN IS RENDERED ONLY ONCE THE REPLY IS COMPLETE.
 * Partial markdown is broken markdown: a half-arrived table is a malformed
 * row that reflows on every token, and an unclosed ** bolds everything after
 * it. So the streaming bubble stays plain text - which is what the CSS
 * `white-space: pre-wrap` already handles - and the finished message is
 * re-rendered properly. The swap at the end of a turn is barely visible;
 * the alternative thrashes the whole transcript while it types.
 */
export default function Message({ role, content, streaming = false, sources = null }) {
  return (
    <article className={`message message--${role}`}>
      <div className="message__role">{role === 'user' ? 'You' : 'Assistant'}</div>

      <div className="message__content">
        {streaming || role === 'user' ? (
          <>
            {content}
            {streaming && <span className="cursor" aria-hidden="true" />}
          </>
        ) : (
          // remark-gfm adds tables, strikethrough and task lists. No
          // rehype-raw: that would re-enable raw HTML from model output and
          // undo the escaping this library is chosen for.
          <Markdown remarkPlugins={[remarkGfm]}>{content}</Markdown>
        )}
      </div>

      {role === 'assistant' && <SourceList sources={sources} />}
    </article>
  );
}
