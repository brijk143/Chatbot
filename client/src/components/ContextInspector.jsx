/**
 * A drawer showing the exact array of messages that would be sent to the
 * model right now - system prompt, summary and all.
 *
 * Useful for seeing that "memory" is not magic: it is just an array of
 * messages with roles, rebuilt on every single turn.
 *
 * Document excerpts are not shown here, and that is deliberate: retrieval
 * searches for a SPECIFIC question, and no question has been asked yet.
 * Searching just because a panel was opened would also bill an API call
 * every time you looked. To see retrieved passages, ask something - they
 * appear as chips under the answer.
 */
export default function ContextInspector({ data, onClose }) {
  if (!data) return null;

  return (
    <div className="inspector__backdrop" onClick={onClose}>
      <aside className="inspector" onClick={(event) => event.stopPropagation()}>
        <header className="inspector__head">
          <h3>What the model receives</h3>
          <button className="btn btn--icon" onClick={onClose}>
            ×
          </button>
        </header>

        <p className="inspector__note">
          This exact array goes to <code>{data.stats.model}</code> on your next message —
          about {data.stats.tokensUsed.toLocaleString()} tokens.
          {data.stats.messagesDropped > 0 && (
            <>
              {' '}
              {data.stats.messagesDropped} older message
              {data.stats.messagesDropped === 1 ? ' is' : 's are'} not sent verbatim.
            </>
          )}
        </p>

        {data.stats.documentsAttached > 0 && (
          <p className="inspector__note">
            {data.stats.documentsAttached} document
            {data.stats.documentsAttached === 1 ? '' : 's'} attached to this chat.
            Up to {data.stats.retrievalBudget?.toLocaleString()} of those tokens are
            reserved for excerpts when you ask a question, which is why history is
            trimmed sooner than the budget alone suggests.
          </p>
        )}

        <ol className="inspector__list">
          {data.payload.map((message, index) => (
            <li key={index} className={`inspector__item inspector__item--${message.role}`}>
              <div className="inspector__role">
                <span className="tag">{message.role}</span>
                <span className="inspector__index">#{index}</span>
              </div>
              <pre className="inspector__content">{message.content}</pre>
            </li>
          ))}
        </ol>
      </aside>
    </div>
  );
}
