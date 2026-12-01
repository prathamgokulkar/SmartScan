function resolveApiBase() {
  const raw = import.meta.env.VITE_API_URL;
  if (raw === undefined || raw === null || String(raw).trim() === "") {
    return import.meta.env.DEV ? "http://localhost:8000" : "";
  }
  return String(raw).replace(/\/+$/, "");
}

const API_BASE_URL = resolveApiBase();
const KEY_STORAGE = "smartscan_api_key";
const TOKEN_STORAGE = "smartscan_token";

export function apiUrl(path = "") {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE_URL}${normalizedPath}`;
}

export function getApiKey() {
  const stored = window.sessionStorage.getItem(KEY_STORAGE) || "";
  const builtIn = import.meta.env.VITE_API_KEY || "";
  return (stored || builtIn).trim();
}

export function setApiKey(value) {
  const key = (value || "").trim();
  if (key) window.sessionStorage.setItem(KEY_STORAGE, key);
  else window.sessionStorage.removeItem(KEY_STORAGE);
}

export function getToken() {
  return (window.sessionStorage.getItem(TOKEN_STORAGE) || "").trim();
}

export function setToken(value) {
  const token = (value || "").trim();
  if (token) window.sessionStorage.setItem(TOKEN_STORAGE, token);
  else window.sessionStorage.removeItem(TOKEN_STORAGE);
}

export function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const key = getApiKey();
  if (key) headers.set("X-API-Key", key);
  const token = getToken();
  if (token && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${token}`);
  return fetch(apiUrl(path), { ...options, headers });
}

export { API_BASE_URL };
