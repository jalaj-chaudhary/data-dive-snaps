import { useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { shareUrl } from "../api.js";

// The private link for an event, with copy button and QR code.
export default function ShareBox({ token, onRotate }) {
  const [copied, setCopied] = useState(false);
  const url = shareUrl(token);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      window.prompt("Copy this link:", url);
    }
  }

  return (
    <section className="card share">
      <div className="share-text">
        <h2>Private link for your guests</h2>
        <p className="muted">
          Anyone with this link can search the event and download their photos. Nobody can open the event
          without it. Share it only with the people who should see these photos.
        </p>
        <input className="link-field" readOnly value={url} onFocus={(e) => e.target.select()} aria-label="Event link" />
        <div className="row">
          <button type="button" className="button" onClick={copy}>{copied ? "Copied ✓" : "Copy link"}</button>
          <a className="button ghost" href={url} target="_blank" rel="noreferrer noopener">Open as guest</a>
          <button type="button" className="button ghost danger-text" onClick={onRotate}>Make a new link</button>
        </div>
        <p className="muted small-text">“Make a new link” stops the old link from working immediately.</p>
      </div>
      <div className="share-qr">
        <QRCodeSVG value={url} size={148} marginSize={2} />
        <span className="muted small-text">Scan to open</span>
      </div>
    </section>
  );
}
