/**
 * The left rail: conversations on one tab, documents on the other.
 *
 * They are tabs rather than two stacked lists because this column is 268px
 * wide and document rows are tall (name, status, progress bar). Splitting
 * the height would leave about three rows visible in each.
 *
 * The documents panel itself is passed in as children, so this component
 * never needs to know anything about the document API.
 */
export default function Sidebar({
  sessions,
  activeId,
  onSelect,
  onCreate,
  onDelete,
  open,
  onToggle,
  tab,
  onTabChange,
  docCount,
  children,
}) {
  return (
    <aside className={`sidebar ${open ? '' : 'sidebar--collapsed'}`}>
      <div className="sidebar__head">
        <button className="btn btn--primary" onClick={onCreate}>
          <span aria-hidden="true">+</span> New chat
        </button>
        <button className="btn btn--icon" onClick={onToggle} title="Hide sidebar">
          «
        </button>
      </div>

      <div className="sidebar__tabs">
        <button
          type="button"
          className={`sidebar__tab ${tab === 'chats' ? 'sidebar__tab--active' : ''}`}
          onClick={() => onTabChange('chats')}
        >
          Chats
        </button>
        <button
          type="button"
          className={`sidebar__tab ${tab === 'docs' ? 'sidebar__tab--active' : ''}`}
          onClick={() => onTabChange('docs')}
        >
          Docs
          {docCount > 0 && <span className="sidebar__tab-count">{docCount}</span>}
        </button>
      </div>

      {tab === 'docs' ? (
        children
      ) : (
      <nav className="sidebar__list">
        {sessions.length === 0 && <p className="sidebar__empty">No conversations yet</p>}

        {sessions.map((session) => (
          <div
            key={session.id}
            className={`session ${session.id === activeId ? 'session--active' : ''}`}
            onClick={() => onSelect(session.id)}
          >
            <div className="session__body">
              <span className="session__title">{session.title}</span>
              <span className="session__meta">
                {session.message_count ?? 0} messages
                {session.summary ? ' · summarised' : ''}
              </span>
            </div>
            <button
              className="session__delete"
              title="Delete conversation"
              onClick={(event) => {
                event.stopPropagation();
                onDelete(session.id);
              }}
            >
              ×
            </button>
          </div>
        ))}
      </nav>
      )}
    </aside>
  );
}
