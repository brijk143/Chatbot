/**
 * Makes the context window visible.
 *
 * This panel is the whole lesson in one widget: how many tokens the next
 * request will carry, how many stored messages actually get sent, and whether
 * the older ones have been compressed into a summary.
 */
export default function ContextMeter({ stats, onInspect }) {
  if (!stats) return null;

  const {
    tokensUsed,
    tokenBudget,
    percentUsed,
    messagesSent,
    messagesStored,
    hasSummary,
    retrievedChunks = 0,
    retrievalTokens = 0,
  } = stats;

  // Colour shifts as the window fills.
  const level = percentUsed > 90 ? 'danger' : percentUsed > 70 ? 'warn' : 'ok';

  return (
    <div className="meter">
      <div className="meter__row">
        <span className="meter__label">Context window</span>
        <span className="meter__value">
          {tokensUsed.toLocaleString()} / {tokenBudget.toLocaleString()} tokens
        </span>
      </div>

      <div className="meter__bar">
        <div className={`meter__fill meter__fill--${level}`} style={{ width: `${percentUsed}%` }} />
      </div>

      <div className="meter__row meter__row--small">
        <span>
          Sending {messagesSent} of {messagesStored} stored messages
        </span>
        <div className="meter__tags">
          {retrievedChunks > 0 && (
            <span
              className="tag tag--sources"
              title={`${retrievalTokens.toLocaleString()} tokens of the window went to document excerpts`}
            >
              {retrievedChunks} excerpt{retrievedChunks === 1 ? '' : 's'}
            </span>
          )}
          {hasSummary && (
            <span className="tag tag--summary" title="Older messages were compressed into a summary">
              summarised
            </span>
          )}
          <button className="meter__inspect" onClick={onInspect}>
            Inspect
          </button>
        </div>
      </div>
    </div>
  );
}
