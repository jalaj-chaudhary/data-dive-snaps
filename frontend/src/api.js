// Small wrapper around fetch for the Data Dive Snaps API.

const SESSION_KEY = "dds_session";

export function getSession() {
  try {
    return localStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}

export function setSession(token) {
  try {
    if (token) localStorage.setItem(SESSION_KEY, token);
    else localStorage.removeItem(SESSION_KEY);
  } catch {
    /* storage can be blocked (private mode); the user just has to sign in again */
  }
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function request(path, { method = "GET", json, form, auth = false, blob = false } = {}) {
  const headers = {};
  if (auth) {
    const token = getSession();
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form) {
    body = form;
  }

  let res;
  try {
    res = await fetch(path, { method, headers, body });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }

  if (!res.ok) {
    let message = `Something went wrong (${res.status}).`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = data.detail.map((d) => d.msg).join(", ");
    } catch {
      /* not JSON */
    }
    if (res.status === 401 && auth) setSession(null);
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return null;
  return blob ? res.blob() : res.json();
}

const enc = encodeURIComponent;

export const api = {
  // photographer accounts
  register: (body) => request("/api/auth/register", { method: "POST", json: body }),
  login: (body) => request("/api/auth/login", { method: "POST", json: body }),
  me: () => request("/api/auth/me", { auth: true }),

  // photographer: events and photos
  events: () => request("/api/events", { auth: true }),
  createEvent: (body) => request("/api/events", { method: "POST", json: body, auth: true }),
  event: (id) => request(`/api/events/${id}`, { auth: true }),
  patchEvent: (id, body) => request(`/api/events/${id}`, { method: "PATCH", json: body, auth: true }),
  rotateLink: (id) => request(`/api/events/${id}/rotate-link`, { method: "POST", auth: true }),
  deleteEvent: (id) => request(`/api/events/${id}`, { method: "DELETE", auth: true }),
  images: (id, offset, limit) =>
    request(`/api/events/${id}/images?offset=${offset}&limit=${limit}`, { auth: true }),
  uploadImages: (id, files) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file, file.name));
    return request(`/api/events/${id}/images`, { method: "POST", form, auth: true });
  },
  deleteImage: (id, imageId) =>
    request(`/api/events/${id}/images/${imageId}`, { method: "DELETE", auth: true }),

  // guests (everything is keyed by the secret link token)
  publicEvent: (token) => request(`/api/public/${enc(token)}`),
  search: (token, file, threshold) => {
    const form = new FormData();
    form.append("file", file, file.name || "photo.jpg");
    form.append("threshold", String(threshold));
    return request(`/api/public/${enc(token)}/search`, { method: "POST", form });
  },
  download: (token, imageIds) =>
    request(`/api/public/${enc(token)}/download`, { method: "POST", json: { image_ids: imageIds }, blob: true }),
  fullImage: async (token, imageId) => {
    const res = await fetch(imageUrl(token, imageId, "full"));
    if (!res.ok) throw new ApiError(res.status, "Could not download that photo.");
    return res.blob();
  },
};

export function imageUrl(token, imageId, kind) {
  return `/api/public/${enc(token)}/images/${imageId}/${kind}`;
}

export function shareUrl(token) {
  return `${window.location.origin}/e/${token}`;
}

// Accepts a full link or just the code that follows /e/
export function tokenFromInput(text) {
  const value = (text || "").trim();
  const inLink = value.match(/\/e\/([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)/);
  if (inLink) return inLink[1];
  return /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(value) ? value : "";
}

export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export function slug(text) {
  return (text || "photos").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 50) || "photos";
}

export function formatDate(seconds) {
  if (!seconds) return "";
  return new Date(seconds * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
