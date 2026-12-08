import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api.js";
import Dropzone from "../components/Dropzone.jsx";
import Lightbox from "../components/Lightbox.jsx";
import PhotoGrid from "../components/PhotoGrid.jsx";
import ShareBox from "../components/ShareBox.jsx";

const PAGE = 60;
const BATCH = 10; // photos per upload request

export default function EventManage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [event, setEvent] = useState(null);
  const [photos, setPhotos] = useState({ total: 0, items: [] });
  const [limit, setLimit] = useState(PAGE);
  const [error, setError] = useState("");
  const [uploading, setUploading] = useState(null); // { done, total }
  const [rejected, setRejected] = useState([]);
  const [viewing, setViewing] = useState(-1);
  const [settings, setSettings] = useState(null);
  const [saved, setSaved] = useState(false);

  const refresh = useCallback(async () => {
    const [ev, imgs] = await Promise.all([api.event(id), api.images(id, 0, limit)]);
    setEvent(ev);
    setPhotos(imgs);
  }, [id, limit]);

  useEffect(() => {
    refresh().catch((err) => setError(err.message));
  }, [refresh]);

  // While photos are still being analysed, check back every few seconds.
  const pending = event ? event.pending : 0;
  useEffect(() => {
    if (!pending) return undefined;
    const timer = setInterval(() => refresh().catch(() => {}), 2500);
    return () => clearInterval(timer);
  }, [pending, refresh]);

  async function upload(files) {
    setError("");
    setRejected([]);
    const bad = [];
    let done = 0;
    setUploading({ done: 0, total: files.length });
    try {
      for (let i = 0; i < files.length; i += BATCH) {
        const part = files.slice(i, i + BATCH);
        const res = await api.uploadImages(id, part);
        res.results.filter((r) => !r.ok).forEach((r) => bad.push(`${r.name}: ${r.error}`));
        done += part.length;
        setUploading({ done, total: files.length });
      }
    } catch (err) {
      setError(err.message);
    }
    setUploading(null);
    setRejected(bad);
    refresh().catch((err) => setError(err.message));
  }

  async function removePhoto(photo) {
    if (!window.confirm(`Delete ${photo.name}? This can't be undone.`)) return;
    try {
      await api.deleteImage(id, photo.id);
      await refresh();
    } catch (err) {
      setError(err.message);
    }
  }

  async function rotate() {
    if (!window.confirm("Make a new link? The old link and QR code will stop working straight away.")) return;
    try {
      setEvent(await api.rotateLink(id));
    } catch (err) {
      setError(err.message);
    }
  }

  async function saveSettings(e) {
    e.preventDefault();
    try {
      setEvent(await api.patchEvent(id, settings));
      setSettings(null);
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (err) {
      setError(err.message);
    }
  }

  async function removeEvent() {
    if (!window.confirm(`Delete “${event.name}” and all of its photos? This can't be undone.`)) return;
    try {
      await api.deleteEvent(id);
      navigate("/organizer");
    } catch (err) {
      setError(err.message);
    }
  }

  if (!event) return error ? <p className="error" role="alert">{error}</p> : <p className="muted">Loading…</p>;

  const percent = (value) => `${Math.round(value * 100)}%`;
  const badge = (photo) => (photo.status === "pending" ? "Processing…" : photo.status === "failed" ? "Failed" : null);

  return (
    <div>
      <p><Link to="/organizer">← All events</Link></p>
      <h1>{event.name}</h1>
      <p className="muted">
        {event.indexed} of {event.photos} photos ready{pending > 0 ? ` · ${pending} still processing` : ""}
        {event.failed > 0 ? ` · ${event.failed} could not be read` : ""}
        {event.backend === "demo" ? " · demo model (not a real search model)" : ""}
      </p>

      {error && <p className="error" role="alert">{error}</p>}

      <ShareBox token={event.link_token} onRotate={rotate} />

      <section className="card">
        <h2>Upload photos</h2>
        <Dropzone multiple allowFolder disabled={Boolean(uploading)} hint="JPG, PNG, WEBP or BMP · up to 25 MB each"
                  onFiles={upload} />
        {uploading && (
          <p role="status">Uploading {uploading.done} of {uploading.total}…
            <progress value={uploading.done} max={uploading.total} />
          </p>
        )}
        {rejected.length > 0 && (
          <details open className="error-box">
            <summary>{rejected.length} file(s) were skipped</summary>
            <ul>{rejected.slice(0, 20).map((line) => <li key={line}>{line}</li>)}</ul>
          </details>
        )}
      </section>

      <section>
        <h2>Photos ({photos.total})</h2>
        {photos.items.length === 0 ? (
          <p className="muted">No photos yet. Drop some above.</p>
        ) : (
          <>
            <PhotoGrid token={event.link_token} photos={photos.items} onOpen={setViewing} badge={badge} onDelete={removePhoto} />
            {photos.items.length < photos.total && (
              <p className="center">
                <button className="button ghost" onClick={() => setLimit(limit + PAGE)}>Show more</button>
              </p>
            )}
          </>
        )}
      </section>

      <section className="card">
        <h2>Event settings</h2>
        {settings ? (
          <form onSubmit={saveSettings}>
            <label className="field">
              <span>Name</span>
              <input value={settings.name} onChange={(e) => setSettings({ ...settings, name: e.target.value })} required maxLength={120} />
            </label>
            <label className="field">
              <span>Message for guests</span>
              <input value={settings.description} onChange={(e) => setSettings({ ...settings, description: e.target.value })} maxLength={1000} />
            </label>
            <label className="field">
              <span>Starting match strictness: {percent(settings.default_threshold)}</span>
              <input type="range" min="0.05" max="1" step="0.01" value={settings.default_threshold}
                     onChange={(e) => setSettings({ ...settings, default_threshold: Number(e.target.value) })} />
              <span className="muted small-text">Guests can still change this. Test with a few real guest photos and set it where the right people show up.</span>
            </label>
            <div className="row">
              <button className="button" type="submit">Save</button>
              <button className="button ghost" type="button" onClick={() => setSettings(null)}>Cancel</button>
            </div>
          </form>
        ) : (
          <div className="row">
            <button className="button ghost" onClick={() => setSettings({ name: event.name, description: event.description, default_threshold: event.default_threshold })}>
              Edit name, message and strictness
            </button>
            {saved && <span role="status">Saved ✓</span>}
            <button className="button ghost danger-text" onClick={removeEvent}>Delete this event</button>
          </div>
        )}
      </section>

      {viewing >= 0 && (
        <Lightbox token={event.link_token} photos={photos.items} index={viewing} onClose={() => setViewing(-1)} onIndex={setViewing} />
      )}
    </div>
  );
}
