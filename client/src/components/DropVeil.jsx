import { useEffect, useRef, useState } from 'react';

/**
 * Drag a file anywhere over the window and this appears.
 *
 * The counter is the point. dragenter and dragleave fire for EVERY element
 * the pointer crosses, so tracking a boolean makes the veil flicker on and
 * off as the cursor moves between children - which reads as a rendering bug.
 * Counting enters minus leaves is stable.
 *
 * preventDefault on dragover matters just as much: without it the browser
 * treats the drop as navigation, opens the file, and the app is gone.
 */
export default function DropVeil({ onFiles }) {
  const [active, setActive] = useState(false);
  const depth = useRef(0);

  useEffect(() => {
    const carriesFiles = (event) =>
      Array.from(event.dataTransfer?.types ?? []).includes('Files');

    function onEnter(event) {
      if (!carriesFiles(event)) return;     // dragging selected text is not an upload
      depth.current += 1;
      setActive(true);
    }

    function onLeave(event) {
      if (!carriesFiles(event)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setActive(false);
    }

    function onOver(event) {
      if (carriesFiles(event)) event.preventDefault();
    }

    function onDrop(event) {
      if (!carriesFiles(event)) return;
      event.preventDefault();
      depth.current = 0;
      setActive(false);
      onFiles(event.dataTransfer.files);
    }

    window.addEventListener('dragenter', onEnter);
    window.addEventListener('dragleave', onLeave);
    window.addEventListener('dragover', onOver);
    window.addEventListener('drop', onDrop);

    return () => {
      window.removeEventListener('dragenter', onEnter);
      window.removeEventListener('dragleave', onLeave);
      window.removeEventListener('dragover', onOver);
      window.removeEventListener('drop', onDrop);
    };
  }, [onFiles]);

  if (!active) return null;

  return (
    <div className="dropveil">
      <div className="dropveil__frame">
        <strong>Drop to add to your library</strong>
        <span className="upload__hint">PDF · DOCX · TXT · MD</span>
      </div>
    </div>
  );
}
