import DocumentRow from './DocumentRow.jsx';
import DocumentUpload from './DocumentUpload.jsx';

/**
 * The Docs tab: the whole library, with a checkbox per document saying
 * whether the CURRENT chat is allowed to search it.
 *
 * Documents are global and conversations are not, so the same PDF can be
 * ticked in one chat and ignored in another without uploading it twice.
 */
export default function DocumentPanel({
  documents,
  attachedIds,
  uploads,
  loading,
  onToggleAttach,
  onDelete,
  onRetry,
  onUploadFiles,
  onUploadText,
  onDismissUpload,
}) {
  return (
    <div className="docpanel">
      <DocumentUpload onFiles={onUploadFiles} onText={onUploadText} />

      <div className="doclist">
        {uploads.map((upload) => (
          <div key={upload.tempId} className={`doc ${upload.error ? 'doc--failed' : ''}`}>
            <span className="doc__check doc__check--placeholder" />
            <div className="doc__body">
              <span className="doc__name">{upload.filename}</span>
              <span className="doc__meta">
                <span className="doc__status doc__status--busy">
                  {upload.error ? 'Failed' : 'Uploading'}
                </span>
                {!upload.error && ` · ${upload.percent}%`}
              </span>
              {upload.error && <span className="doc__error">{upload.error}</span>}
              {!upload.error && (
                <div className="doc__bar">
                  <div className="doc__fill" style={{ width: `${upload.percent}%` }} />
                </div>
              )}
            </div>
            <button
              type="button"
              className="doc__delete"
              title="Dismiss"
              onClick={() => onDismissUpload(upload.tempId)}
            >
              ×
            </button>
          </div>
        ))}

        {loading && <p className="doclist__empty">Loading documents…</p>}

        {!loading && documents.length === 0 && uploads.length === 0 && (
          <p className="doclist__empty">
            No documents yet. Add one above, then tick it to let this chat answer
            questions from it.
          </p>
        )}

        {documents.map((doc) => (
          <DocumentRow
            key={doc.id}
            doc={doc}
            attached={attachedIds.has(doc.id)}
            onToggle={() => onToggleAttach(doc.id)}
            onDelete={() => onDelete(doc.id)}
            onRetry={() => onRetry(doc.id)}
          />
        ))}
      </div>
    </div>
  );
}
