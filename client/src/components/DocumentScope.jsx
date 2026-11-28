/**
 * What the current chat can see, shown right above the composer.
 *
 * This strip exists because the document library lives behind a tab: without
 * it you would have to switch tabs to remember whether the question you are
 * typing can reach your documents at all.
 *
 * Note what it does NOT do: guess whether a question is "about the
 * documents". "What does the policy say about refunds" and "what's your
 * refund policy" are indistinguishable from here, and a wrong guess would
 * nag on every ordinary message. Showing the truth is better than guessing.
 */
export default function DocumentScope({ documents, attachedIds, onManage }) {
  const attached = documents.filter((doc) => attachedIds.has(doc.id));

  if (attached.length === 0) {
    return (
      <div className="scope">
        <span className="scope__empty">
          No documents in scope — answers use this conversation only.
        </span>
        <button type="button" className="scope__manage" onClick={onManage}>
          Add documents
        </button>
      </div>
    );
  }

  const shown = attached.slice(0, 2);
  const extra = attached.length - shown.length;

  return (
    <div className="scope">
      <span className="scope__label">In scope</span>

      {shown.map((doc) => (
        <span key={doc.id} className="scope__chip" title={doc.filename}>
          {doc.filename}
        </span>
      ))}

      {extra > 0 && <span className="scope__chip">+{extra}</span>}

      <span className="scope__count">{attached.length} documents</span>

      <button type="button" className="scope__manage" onClick={onManage}>
        Manage
      </button>
    </div>
  );
}
