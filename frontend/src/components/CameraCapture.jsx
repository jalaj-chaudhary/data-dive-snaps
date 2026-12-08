import { useCallback, useEffect, useRef, useState } from "react";

function friendlyCameraError(error) {
  switch (error && error.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "Camera permission was blocked. Allow the camera in your browser's address bar, or use “Upload a photo”.";
    case "NotFoundError":
    case "OverconstrainedError":
      return "No camera was found on this device. Use “Upload a photo” instead.";
    case "NotReadableError":
      return "The camera is busy in another app. Close that app and try again.";
    default:
      return "Could not start the camera. Use “Upload a photo” instead.";
  }
}

// Opens the front camera, shows a mirrored preview, and hands back a JPEG File when the user snaps.
export default function CameraCapture({ onCapture, disabled = false }) {
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const [state, setState] = useState("idle"); // idle | starting | live | error
  const [error, setError] = useState("");

  const stop = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    setState("idle");
  }, []);

  // Always release the camera when the component goes away.
  useEffect(() => () => {
    if (streamRef.current) streamRef.current.getTracks().forEach((track) => track.stop());
  }, []);

  // Attach the stream once the <video> element exists.
  useEffect(() => {
    if (state === "live" && videoRef.current && streamRef.current) {
      videoRef.current.srcObject = streamRef.current;
      videoRef.current.play().catch(() => {});
    }
  }, [state]);

  async function start() {
    setError("");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setError("This page can't open the camera. Browsers only allow it on secure (https) pages or localhost. Use “Upload a photo” instead.");
      setState("error");
      return;
    }
    setState("starting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 960 } },
        audio: false,
      });
      streamRef.current = stream;
      setState("live");
    } catch (err) {
      setError(friendlyCameraError(err));
      setState("error");
    }
  }

  function snap() {
    const video = videoRef.current;
    if (!video || !video.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0); // saved un-mirrored, as the camera sees you
    canvas.toBlob(
      (blob) => {
        if (!blob) return;
        onCapture(new File([blob], "selfie.jpg", { type: "image/jpeg" }));
        stop();
      },
      "image/jpeg",
      0.92
    );
  }

  return (
    <div className="camera">
      {state === "live" ? (
        <>
          <video ref={videoRef} className="camera-video" playsInline muted />
          <div className="row center-row">
            <button type="button" className="button" onClick={snap} disabled={disabled}>Take photo</button>
            <button type="button" className="button ghost" onClick={stop}>Cancel</button>
          </div>
        </>
      ) : (
        <>
          <button type="button" className="button" onClick={start} disabled={disabled || state === "starting"}>
            {state === "starting" ? "Opening camera…" : "Open camera"}
          </button>
          {error && <p className="error" role="alert">{error}</p>}
        </>
      )}
    </div>
  );
}
