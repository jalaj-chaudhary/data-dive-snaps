import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, formatDate } from "../api.js";
import { useAuth } from "../auth.jsx";

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [events, setEvents] = useState(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ name: "", description: "", expires_in_days: "" });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.events().then(setEvents).catch((err) => setError(err.message));
  }, []);

  async function create(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const created = await api.createEvent({
        name: form.name,
        description: form.description,
        expires_in_days: form.expires_in_days ? Number(form.expires_in_days) : null,
      });
      navigate(`/organizer/events/${created.id}`);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return (
    <div>
      <h1>Hello, {user.name}</h1>

      <form className="card" onSubmit={create}>
        <h2>New event</h2>
        <div className="form-grid">
          <label className="field">
            <span>Event name</span>
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required maxLength={120} placeholder="Priya and Rahul's wedding" />
          </label>
          <label className="field">
            <span>Link expires</span>
            <select value={form.expires_in_days} onChange={(e) => setForm({ ...form, expires_in_days: e.target.value })}>
              <option value="">Never</option>
              <option value="7">After 7 days</option>
              <option value="30">After 30 days</option>
              <option value="90">After 90 days</option>
            </select>
          </label>
        </div>
        <label className="field">
          <span>Message for guests <em className="muted">(optional)</em></span>
          <input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} maxLength={1000} placeholder="Thank you for celebrating with us!" />
        </label>
        <button className="button" type="submit" disabled={busy}>{busy ? "Creating…" : "Create event"}</button>
      </form>

      {error && <p className="error" role="alert">{error}</p>}

      <h2>Your events</h2>
      {events === null ? (
        <p className="muted">Loading…</p>
      ) : events.length === 0 ? (
        <p className="muted">No events yet. Create your first one above.</p>
      ) : (
        <ul className="event-list">
          {events.map((ev) => (
            <li key={ev.id}>
              <Link to={`/organizer/events/${ev.id}`} className="card event-card">
                <strong>{ev.name}</strong>
                <span className="muted">
                  {ev.indexed} of {ev.photos} photos ready{ev.pending > 0 ? ` · ${ev.pending} processing` : ""} · created {formatDate(ev.created_at)}
                  {ev.expires_at ? ` · expires ${formatDate(ev.expires_at)}` : ""}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
