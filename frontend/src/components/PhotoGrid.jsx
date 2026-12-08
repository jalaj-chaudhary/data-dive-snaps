import { imageUrl } from "../api.js";

// Grid of thumbnails. Optional: checkbox selection, click-to-open, a badge per photo, and a delete button.
export default function PhotoGrid({ token, photos, selected, onToggle, onOpen, badge, onDelete }) {
  return (
    <ul className="grid">
      {photos.map((photo, index) => {
        const isSelected = selected ? selected.has(photo.id) : false;
        return (
          <li key={photo.id} className={`tile${isSelected ? " selected" : ""}`}>
            <button type="button" className="tile-image" onClick={() => onOpen && onOpen(index)} aria-label={`Open ${photo.name}`}>
              <img src={imageUrl(token, photo.id, "thumb")} alt={photo.name} loading="lazy" />
            </button>
            {onToggle && (
              <label className="tile-check">
                <input type="checkbox" checked={isSelected} onChange={() => onToggle(photo.id)} />
                <span className="sr-only">Select {photo.name}</span>
              </label>
            )}
            {badge && <span className="tile-badge">{badge(photo)}</span>}
            {onDelete && (
              <button type="button" className="tile-delete" onClick={() => onDelete(photo)} aria-label={`Delete ${photo.name}`}>×</button>
            )}
          </li>
        );
      })}
    </ul>
  );
}
