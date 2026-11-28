/**
 * One document in the library.
 *
 * The checkbox is disabled until the document is `ready`: a half-embedded
 * file cannot be searched, so letting it be ticked would promise something
 * the server could not deliver.
 */
const LABELS = {
  uploading: 'Uploading',
  parsing: 'Reading',
  embedding: 'Embedding',
  ready: 'Ready',
  failed: 'Failed',
};

const TONE = {
  uploading: 'busy',
  parsing: 'busy',
  embedding: 'busy',
  ready: 'ok',
  failed: 'bad',
};

function formatSize(bytes) {
  if (!bytes) return null;
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1_000_000) return `${Math.round(bytes / 1000)} KB`;
  return `${(bytes / 1_000_000).toFixed(1)} MB`;
}

export default function DocumentRow({ doc, attached, onToggle, onDelete, onRetry }) {
  const ready = doc.status === 'ready';
  const failed = doc.status === 'failed';
  const embedding = doc.status === 'embedding';

  // A real percentage, but only once the chunk count is known. During parsing
  // we have no denominator, so showing a number would be inventing one.
  const percent =
    embedding && doc.chunk_count > 0
      ? Math.round(((doc.embedded_count ?? 0) / doc.chunk_count) * 100)
      : null;

  const size = formatSize(doc.byte_size);

  return (
    <div className={`doc ${failed ? 'doc--failed' : ''}`}>
      <input
        type="checkbox"
        className="doc__check"
        checked={attached}
        disabled={!ready}
        onChange={onToggle}
        title={ready ? 'Let this chat search this document' : 'Still being prepared'}
      />

      <div className="doc__body">
        <span className="doc__name" title={doc.filename}>
          {doc.filename}
        </span>

        <span className="doc__meta">
          <span className={`doc__status doc__status--${TONE[doc.status] ?? 'busy'}`}>
            {LABELS[doc.status] ?? doc.status}
          </span>
          {ready && ` · ${doc.chunk_count} chunks`}
          {ready && size && ` · ${size}`}
          {embedding && percent != null && ` · ${doc.embedded_count}/${doc.chunk_count}`}
        </span>

        {failed && doc.error && <span className="doc__error">{doc.error}</span>}

        {(embedding || doc.status === 'parsing') && (
          <div className="doc__bar">
            <div
              className={`doc__fill ${percent == null ? 'doc__fill--indeterminate' : ''}`}
              style={percent == null ? undefined : { width: `${percent}%` }}
            />
          </div>
        )}

        {failed && (
          <button type="button" className="doc__retry" onClick={onRetry}>
            Try again
          </button>
        )}
      </div>

      <button
        type="button"
        className="doc__delete"
        title="Remove from the library"
        onClick={onDelete}
      >
        ×
      </button>
    </div>
  );
}
