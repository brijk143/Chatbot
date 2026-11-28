import { useState } from 'react';

/**
 * What an answer was built from.
 *
 * Collapsed, it is one chip per retrieved passage. Click one and the passage
 * itself opens underneath, verbatim, in the same monospace treatment the
 * context inspector uses - because seeing the actual text is what makes a
 * citation a citation rather than a decoration.
 *
 * The score is cosine similarity: 1.0 would be an identical direction in the
 * embedding space, and anything below RAG_MIN_SCORE never got this far.
 */
export default function SourceList({ sources }) {
  const [openId, setOpenId] = useState(null);

  if (!sources?.length) return null;

  const keyOf = (source, index) => `${source.documentId}-${source.chunkIndex}-${index}`;
  const open = sources.find((source, index) => keyOf(source, index) === openId) ?? null;

  return (
    <div className="sources">
      <div className="sources__chips">
        <span className="sources__label">
          {sources.length} source{sources.length === 1 ? '' : 's'}
        </span>

        {sources.map((source, index) => {
          const key = keyOf(source, index);
          return (
            <button
              key={key}
              type="button"
              className={`source ${key === openId ? 'source--open' : ''}`}
              onClick={() => setOpenId(key === openId ? null : key)}
              title={`${source.filename} — relevance ${source.score?.toFixed(2) ?? '?'}`}
            >
              <span className="source__rank">{source.n ?? index + 1}</span>
              <span className="source__name">{source.filename}</span>
              <span className="source__score">{source.score?.toFixed(2)}</span>
            </button>
          );
        })}
      </div>

      {open && (
        <div className="sources__panel">
          <div className="sources__meta">
            {open.filename}
            {open.page != null && ` · page ${open.page}`}
            {` · chunk ${open.chunkIndex}`}
          </div>
          <pre className="sources__chunk">{open.text}</pre>
        </div>
      )}
    </div>
  );
}
