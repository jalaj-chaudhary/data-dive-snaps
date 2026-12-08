# Data Dive Snaps

Find yourself in thousands of event photos.

A photographer uploads the photos from a wedding or function to a private event. A guest opens the event's secret link, takes a selfie (or uploads any photo), and gets back the photos that match, with a strictness slider and select-and-download as a zip.

It is a content-based image retrieval system: every photo becomes a feature vector, and a query photo is matched against them by cosine similarity.

> **B.Tech project.** Built by a team of students: Jalaj Chaudhary, Sanyam ([sanyamjain875](https://github.com/sanyamjain875)), and *[add the other teammates]*. Academic year: *[add the real year, e.g. 2023-24]*.
> The first prototype (a Colab notebook) lives in [sanyamjain875/Image-search](https://github.com/sanyamjain875/Image-search). This repository holds the cleaned-up and extended version: tidy retrieval code, a real evaluation, and the full web application.

---

## How it works

```
 Photographer                                   Guest
 ────────────                                   ─────
 upload photos ──► FastAPI ──► background       open secret link ──► selfie / upload
                     │         worker                                   │
                     │           │                                      ▼
                     │           ▼                              feature vector
                     │   feature extractor (ResNet-50 or face)          │
                     │           │                                      ▼
                     └──► per-event index (vectors, L2-normalised) ◄── cosine similarity
                                                                  keep >= threshold
                                                                          │
                                                       thumbnails ◄───────┘ select ► download zip
```

1. **Extract.** Each photo goes through a pre-trained network. `resnet50` (default) is the original approach: ResNet-50 with ImageNet weights and global average pooling, giving one 2048-number vector per photo. `face` uses InsightFace to give one 512-number vector per detected face.
2. **Index.** Vectors are L2-normalised and stored per event (`data/events/<id>/index.npz`).
3. **Search.** The query photo becomes a vector; `index @ query` is the cosine similarity. Photos at or above the threshold come back, best first. For `face`, a photo with several people scores by the best-matching face.

**About the model:** nothing is trained or fine-tuned here. The networks are used as frozen, pre-trained feature extractors. The project's work is the retrieval pipeline, the evaluation, and the application around it.

### Which backend should I use?

| Backend | What it measures | Good for | Needs |
|---|---|---|---|
| `resnet50` | Overall look: scene, colours, composition | "Photos similar to this one" | TensorFlow |
| `face` | Identity of the faces in the photo | "Photos that contain *me*" at an event | InsightFace + ONNX Runtime |
| `demo` | Colour histogram | Tests and smoke runs only. Not a real model | nothing extra |

ResNet-50 ImageNet features describe what a photo *looks like*, not *who* is in it, so for the wedding use case the `face` backend gives far better results. Start with `resnet50` (it is what the first prototype used), then switch to `face` and compare.

---

## Quick start

You need **Python 3.10-3.12** and **Node.js 18+**.

### 1. Backend

```bash
# macOS / Linux
python3 -m venv .venv && source .venv/bin/activate
# Windows (PowerShell):  py -3.11 -m venv .venv ; .venv\Scripts\Activate.ps1

pip install -r requirements.txt
pip install -r requirements-ml.txt          # TensorFlow, for the resnet50 backend
# pip install -r requirements-face.txt      # optional: face backend (see Troubleshooting)

cp .env.example .env                         # then set DDS_SECRET_KEY (see the file)
uvicorn backend.main:create_app --factory --reload --port 8000
```

The first ResNet-50 run downloads its weights (~95 MB). The face backend downloads its model pack (~280 MB) the first time. API docs: <http://localhost:8000/api/docs>.

### 2. Website (development)

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173  (forwards /api to port 8000)
```

### 3. Try it

1. Open <http://localhost:5173/organizer>, create a photographer account, then **New event**.
2. Drop some photos on the upload area (or **Choose a whole folder**). They are indexed in the background; the page shows progress.
3. Copy the **private link** (or scan the QR code), open it in a private window as a guest, and search with the camera or an uploaded photo.

### Single-server mode (closest to production)

```bash
cd frontend && npm run build && cd ..
uvicorn backend.main:create_app --factory --host 0.0.0.0 --port 8000
```

FastAPI then serves the built website and the API from the same address.

**Camera and HTTPS.** Browsers only allow camera access on `https://` pages or `localhost`. To test selfies from a phone, put the app behind HTTPS (for example a Cloudflare Tunnel or ngrok, or Caddy/Nginx with a certificate). Uploading a photo works over plain HTTP.

---

## Command line and notebook

```bash
python -m ddsnaps index    --images photos/ --out index.npz --backend resnet50
python -m ddsnaps search   --index index.npz --query me.jpg --threshold 0.9
python -m ddsnaps evaluate --index index.npz --images photos/
```

`notebooks/data_dive_snaps_clean.ipynb` is the cleaned-up Colab version of the original experiment: it builds the index, searches, plots similarity scores, and runs the evaluation.

---

## Security model

- **Secret event links.** A link is `/e/<token>`, where the token is the event id plus a link version, signed with HMAC-SHA256 using `DDS_SECRET_KEY`. Tokens cannot be guessed or forged, and without a valid one the event, its name and its photos are not reachable. (The token is *signed*, not encrypted; keep the link private and use HTTPS.)
- **Revocable.** *Make a new link* bumps the version, which kills the old link and QR code immediately. Events can also expire automatically.
- **Brute-force limits.** Repeated invalid links or wrong passwords are rate-limited per client address.
- **Passwords** are hashed with scrypt; sessions are signed, expiring tokens.
- **Photographers only see their own events.** Other people's events answer "not found".
- **Guest selfies are never saved.** They are processed in memory and discarded.
- **Uploads are validated**: content is decoded and checked, the stored file type comes from the content (not the filename), files get random names, and thumbnails have EXIF/GPS data removed.
- **Headers**: `Referrer-Policy: no-referrer` (the link doesn't leak), `nosniff`, a Content-Security-Policy for the web pages, and no caching of API responses.

**Limits to be aware of:** the link token appears in photo URLs, so don't log full request URLs somewhere others can read them; rate limiting is in memory (one server process); the photographer's login token is kept in the browser's local storage; there is no email verification or password reset; and face data may count as biometric data under privacy law in some places, so get consent and delete events when they are no longer needed.

---

## Evaluation

The original notebook reported precision = recall = F1 = 1.0, but that came from 8 hand-picked pairs that were all labelled "similar", so it measured nothing. This repository replaces it with:

- `augmentation_recall`: distorted copies of indexed photos are used as queries; we report Recall@1/5/10 and MRR. Needs no labels; measures robustness, not "same person in a different photo".
- `threshold_sweep`: with labelled photos (one folder per person) it reports precision, recall and F1 at several thresholds, the right way to pick a cut-off.

Report numbers from your own runs of these, on your own photos.

---

## Project layout

```
ddsnaps/            core library
  features.py         ResNet-50, face and demo extractors
  index.py            vector index + cosine search + save/load
  pipeline.py         index a folder, search with an image
  evaluate.py         augmentation robustness, threshold sweep
  security.py         password hashing, signed links/sessions, rate limiter
  service.py          accounts, events, uploads, indexing worker, search, zip
  cli.py              command-line interface
backend/main.py     FastAPI routes (thin layer over service.py)
frontend/           React + Vite website
notebooks/          cleaned Colab notebook
tests/              pytest suite
```

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The core, service, security, CLI and evaluation tests need only NumPy and Pillow. They use the `demo` extractor, so no model download is needed. `tests/test_api.py` runs the HTTP layer end to end and is skipped unless FastAPI and httpx are installed.

## Troubleshooting

- **`insightface` fails to install on Windows** (asks for "Microsoft C++ Build Tools"): install the Visual Studio Build Tools, or run the face backend in WSL / Colab.
- **TensorFlow won't install**: check `python --version`; TensorFlow needs Python 3.10-3.12 (newer releases add 3.13).
- **"The 'resnet50' model is not available on this server"**: TensorFlow isn't installed in the environment running `uvicorn`.
- **Event links stopped working after a restart**: `DDS_SECRET_KEY` changed. Keep it fixed.

## Ideas for next steps

HEIC photo support, a vector database for very large events, email invites and password reset, per-event download limits, and a labelled benchmark of `resnet50` vs `face`.
