import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { tokenFromInput } from "../api.js";

export default function Landing() {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  function open(event) {
    event.preventDefault();
    const token = tokenFromInput(text);
    if (!token) {
      setError("That doesn't look like an event link. Paste the full link your photographer sent you.");
      return;
    }
    navigate(`/e/${token}`);
  }

  return (
    <div className="landing">
      <section className="hero">
        <h1>Find yourself in thousands of event photos.</h1>
        <p className="lead">
          Take a quick selfie or upload any photo of yourself, and Data Dive Snaps pulls out the pictures
          from the event that match, ready to download.
        </p>
      </section>

      <div className="two-up">
        <form className="card" onSubmit={open}>
          <h2>I'm a guest</h2>
          <p className="muted">Paste the private link your photographer shared with you.</p>
          <label className="field">
            <span>Event link</span>
            <input value={text} onChange={(e) => { setText(e.target.value); setError(""); }} placeholder="https://…/e/…" autoComplete="off" />
          </label>
          {error && <p className="error" role="alert">{error}</p>}
          <button className="button" type="submit">Open my event</button>
        </form>

        <div className="card">
          <h2>I'm the photographer</h2>
          <p className="muted">Create an event, upload the photos, and send your guests a private link or QR code.</p>
          <Link className="button" to="/organizer">Open photographer area</Link>
        </div>
      </div>

      <section className="steps">
        <h2>How it works</h2>
        <ol>
          <li><strong>Photographer uploads.</strong> Photos go into a private event. Each one is analysed once, in the background.</li>
          <li><strong>Guest searches.</strong> Open the event link, then use the camera or upload a photo of yourself.</li>
          <li><strong>Pick and download.</strong> Choose how strict the match should be, select photos, and download them as a zip.</li>
        </ol>
      </section>
    </div>
  );
}
