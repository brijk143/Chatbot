import { useRef, useState } from 'react';
import { ACCEPTED_EXTENSIONS } from '../hooks/useDocuments.js';

/**
 * Adding something to the library: drop a file, pick one, or paste text.
 *
 * Pasting exists because it is the fastest way to try retrieval out - you can
 * see the whole pipeline work without going to find a PDF first.
 */
export default function DocumentUpload({ onFiles, onText, disabled }) {
  const [mode, setMode] = useState('file');
  const [over, setOver] = useState(false);
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const inputRef = useRef(null);

  function handleDrop(event) {
    event.preventDefault();
    setOver(false);
    if (!disabled) onFiles(event.dataTransfer.files);
  }

  function handlePick(event) {
    onFiles(event.target.files);
    // Reset, so choosing the same file twice in a row still fires onChange.
    event.target.value = '';
  }

  function submitText(event) {
    event.preventDefault();
    if (!text.trim()) return;
    onText(title.trim(), text);
    setTitle('');
    setText('');
  }

  return (
    <div className="upload">
      <div className="upload__modes">
        <button
          type="button"
          className={`upload__mode ${mode === 'file' ? 'upload__mode--active' : ''}`}
          onClick={() => setMode('file')}
        >
          File
        </button>
        <button
          type="button"
          className={`upload__mode ${mode === 'paste' ? 'upload__mode--active' : ''}`}
          onClick={() => setMode('paste')}
        >
          Paste text
        </button>
      </div>

      {mode === 'file' ? (
        <>
          <div
            className={`upload__drop ${over ? 'upload__drop--over' : ''}`}
            onClick={() => inputRef.current?.click()}
            onDragOver={(event) => {
              event.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={handleDrop}
          >
            <strong>Drop a file here</strong>
            <span className="upload__hint">or click to browse</span>
            <span className="upload__hint">PDF · DOCX · TXT · MD</span>
          </div>
          <input
            ref={inputRef}
            type="file"
            multiple
            hidden
            accept={ACCEPTED_EXTENSIONS.join(',')}
            onChange={handlePick}
            disabled={disabled}
          />
        </>
      ) : (
        <form className="upload__paste" onSubmit={submitText}>
          <input
            type="text"
            className="upload__title"
            placeholder="Name this text"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
          <textarea
            className="upload__textarea"
            placeholder="Paste anything you want to ask questions about…"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <button type="submit" className="btn btn--primary" disabled={disabled || !text.trim()}>
            Add text
          </button>
        </form>
      )}
    </div>
  );
}
