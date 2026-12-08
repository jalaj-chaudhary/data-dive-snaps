import { useEffect } from "react";
import { imageUrl } from "../api.js";

// Full-size viewer with previous/next and keyboard support (Esc, ←, →).
export default function Lightbox({ token, photos, index, onClose, onIndex }) {
  const photo = photos[index];

  useEffect(() => {
    function onKey(event) {
      if (event.key === "Escape") onClose();
      if (event.key === "ArrowLeft" && index > 0) onIndex(index - 1);
      if (event.key === "ArrowRight" && index < photos.length - 1) onIndex(index + 1);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [index, photos.length, onClose, onIndex]);

  if (!photo) return null;
  return (
    <div className="lightbox" role="dialog" aria-modal="true" aria-label={photo.name} onClick={onClose}>
      <div className="lightbox-inner" onClick={(e) => e.stopPropagation()}>
        <img src={imageUrl(token, photo.id, "full")} alt={photo.name} />
        <div className="lightbox-bar">
          <button type="button" className="button ghost" disabled={index === 0} onClick={() => onIndex(index - 1)}>‹ Previous</button>
          <span>{index + 1} / {photos.length}</span>
          <button type="button" className="button ghost" disabled={index === photos.length - 1} onClick={() => onIndex(index + 1)}>Next ›</button>
          <button type="button" className="button" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}
