import { useRef, useState } from "react";

const IMAGE_NAME = /\.(jpe?g|png|webp|bmp)$/i;

// Drag-and-drop area that also opens the file picker on click.
// `allowFolder` adds a second button that picks a whole folder of photos.
export default function Dropzone({ multiple = false, allowFolder = false, disabled = false, title, hint, onFiles }) {
  const [over, setOver] = useState(false);
  const fileInput = useRef(null);
  const folderInput = useRef(null);

  function accept(list) {
    const files = Array.from(list || []).filter((f) => f.type.startsWith("image/") || IMAGE_NAME.test(f.name));
    if (files.length === 0) return;
    onFiles(multiple ? files : files.slice(0, 1));
  }

  function onKeyDown(event) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      fileInput.current?.click();
    }
  }

  return (
    <div>
      <div
        className={`dropzone${over ? " over" : ""}${disabled ? " disabled" : ""}`}
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-disabled={disabled}
        onClick={() => !disabled && fileInput.current?.click()}
        onKeyDown={onKeyDown}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (!disabled) accept(e.dataTransfer.files);
        }}
      >
        <strong>{title || (multiple ? "Drag photos here, or click to choose" : "Drag a photo here, or click to choose")}</strong>
        {hint && <span className="muted">{hint}</span>}
        <input
          ref={fileInput}
          type="file"
          accept="image/jpeg,image/png,image/webp,image/bmp"
          multiple={multiple}
          hidden
          onChange={(e) => {
            accept(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      {allowFolder && (
        <>
          <button type="button" className="button ghost small" disabled={disabled} onClick={() => folderInput.current?.click()}>
            Choose a whole folder
          </button>
          <input
            ref={folderInput}
            type="file"
            webkitdirectory=""
            multiple
            hidden
            onChange={(e) => {
              accept(e.target.files);
              e.target.value = "";
            }}
          />
        </>
      )}
    </div>
  );
}
