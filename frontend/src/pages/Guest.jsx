import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api, saveBlob, slug } from "../api.js";
import CameraCapture from "../components/CameraCapture.jsx";
import Dropzone from "../components/Dropzone.jsx";
import Lightbox from "../components/Lightbox.jsx";
import PhotoGrid from "../components/PhotoGrid.jsx";

export default function Guest() {
  const { token } = useParams();
  const [info, setInfo] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [mode, setMode] = useState("camera"); // camera | upload
  const [queryFile, setQueryFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [threshold, setThreshold] = useState(0.9);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(() => new Set());
  const [viewing, setViewing] = useState(-1);
  const [downloading, setDownloading] = useState(false);
  const latestSearch = useRef(0);

  useEffect(() => {
    let alive = true;
    api
      .publicEvent(token)
      .then((data) => {
        if (!alive) return;
        setInfo(data);
        setThreshold(data.default_threshold);
      })
      .catch((err) => alive && setLoadError(err.message));
    return () => {
      alive = false;
    };
  }, [token]);

  // Small preview of the photo being searched with.
  useEffect(() => {
    if (!queryFile) {
      setPreviewUrl("");
      return undefined;
    }
    const url = URL.createObjectURL(queryFile);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [queryFile]);

  const runSearch = useCallback(
    async (file, value) => {
      const mine = ++latestSearch.current;
      setBusy(true);
      setError("");
      try {
        const data = await api.search(token, file, value);
        if (mine !== latestSearch.current) return; // a newer search replaced this one
        setResult(data);
        setSelected(new Set());
      } catch (err) {
        if (mine !== latestSearch.current) return;
        setResult(null);
        setError(err.message);
      } finally {
        if (mine === latestSearch.current) setBusy(false);
      }
    },
    [token]
  );

  function choose(file) {
    setQueryFile(file);
    setResult(null);
    runSearch(file, threshold);
  }

  function reset() {
    latestSearch.current += 1; // ignore any search still in flight
    setQueryFile(null);
    setResult(null);
    setSelected(new Set());
    setError("");
    setBusy(false);
  }

  // Moving the slider re-runs the search after a short pause.
  useEffect(() => {
    if (!queryFile || !result) return undefined;
    const timer = setTimeout(() => runSearch(queryFile, threshold), 450);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [threshold]);

  function toggle(imageId) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(imageId)) next.delete(imageId);
      else next.add(imageId);
      return next;
    });
  }

  async function download(ids) {
    if (ids.length === 0) return;
    setDownloading(true);
    setError("");
    try {
      if (ids.length === 1) {
        const match = result.matches.find((m) => m.id === ids[0]);
        saveBlob(await api.fullImage(token, ids[0]), match ? match.name : "photo.jpg");
      } else {
        saveBlob(await api.download(token, ids), `${slug(info.name)}-photos.zip`);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setDownloading(false);
    }
  }

  if (loadError) {
    return (
      <div className="narrow">
        <div className="card">
          <h1>We couldn't open this event</h1>
          <p>{loadError}</p>
          <p className="muted">Ask your photographer for a new link.</p>
        </div>
      </div>
    );
  }
  if (!info) return <p className="center muted">Opening event…</p>;

  const matches = result ? result.matches : [];
  const percent = Math.round(threshold * 100);

  return (
    <div>
      <h1>{info.name}</h1>
      {info.description && <p className="lead">{info.description}</p>}
      <p className="muted">{info.photos} photos in this event</p>

      <section className="card">
        <h2>Find my photos</h2>
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={mode === "camera"} className={mode === "camera" ? "tab active" : "tab"} onClick={() => setMode("camera")}>Take a selfie</button>
          <button role="tab" aria-selected={mode === "upload"} className={mode === "upload" ? "tab active" : "tab"} onClick={() => setMode("upload")}>Upload a photo</button>
        </div>

        {info.backend === "face" && <p className="muted">Use a clear photo where your face is easy to see.</p>}

        {mode === "camera" ? (
          <CameraCapture onCapture={choose} disabled={busy} />
        ) : (
          <Dropzone disabled={busy} hint="From your files, gallery or a folder" onFiles={(files) => choose(files[0])} />
        )}

        {previewUrl && (
          <div className="query-row">
            <img className="query-thumb" src={previewUrl} alt="The photo you searched with" />
            <div>
              <p>{busy ? "Searching…" : "Searching with this photo."}</p>
              <button type="button" className="link-button" onClick={reset}>Choose a different photo</button>
            </div>
          </div>
        )}

        <label className="field">
          <span>Match strictness: <strong>{percent}%</strong></span>
          <input type="range" min="0.05" max="1" step="0.01" value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
          <span className="range-labels muted small-text"><span>More photos</span><span>Only the closest matches</span></span>
        </label>
        <p className="muted small-text">Your photo is used only for this search and is not saved on the server.</p>
      </section>

      {error && <p className="error" role="alert">{error}</p>}

      {result && (
        <section>
          <h2>{matches.length === 0 ? "No photos found" : `${matches.length} photo${matches.length === 1 ? "" : "s"} found`}</h2>
          {matches.length === 0 ? (
            <p className="muted">Try moving the slider to the left, or use a different photo.</p>
          ) : (
            <>
              <div className="toolbar">
                <button className="button ghost small" onClick={() => setSelected(new Set(matches.map((m) => m.id)))}>Select all</button>
                <button className="button ghost small" onClick={() => setSelected(new Set())} disabled={selected.size === 0}>Clear</button>
                <span className="spacer" />
                <button className="button" disabled={selected.size === 0 || downloading} onClick={() => download([...selected])}>
                  {downloading ? "Preparing…" : `Download selected (${selected.size})`}
                </button>
                <button className="button ghost" disabled={downloading} onClick={() => download(matches.map((m) => m.id))}>
                  Download all ({matches.length})
                </button>
              </div>
              <PhotoGrid token={token} photos={matches} selected={selected} onToggle={toggle} onOpen={setViewing}
                         badge={(photo) => `${Math.round(photo.score * 100)}%`} />
            </>
          )}
        </section>
      )}

      {viewing >= 0 && (
        <Lightbox token={token} photos={matches} index={viewing} onClose={() => setViewing(-1)} onIndex={setViewing} />
      )}
    </div>
  );
}
