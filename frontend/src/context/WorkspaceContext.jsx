import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { apiFetch, getApiKey, getToken, setApiKey, setToken } from "@/lib/api";

const WorkspaceContext = createContext(null);

export function WorkspaceProvider({ children }) {
  const [indexedFiles, setIndexedFiles] = useState([]);
  const [remoteIndexed, setRemoteIndexed] = useState(false);
  const [indexSession, setIndexSession] = useState(0);
  const [clearSession, setClearSession] = useState(0);
  const [isIndexing, setIsIndexing] = useState(false);
  const [needsKey, setNeedsKey] = useState(false);
  const [keyDraft, setKeyDraft] = useState("");
  const [username, setUsername] = useState("");
  const [authError, setAuthError] = useState("");
  const [apiError, setApiError] = useState("");

  const refreshStatus = useCallback(() => {
    if (!getToken()) {
      setUsername("");
      setApiError("");
      return () => {};
    }
    let cancelled = false;
    apiFetch("/api/index-status")
      .then(async (response) => {
        if (cancelled) return null;
        if (response.status === 401) {
          const body = await response.json().catch(() => ({}));
          const detail = String(body.detail || "");
          if (detail.toLowerCase().includes("api key")) {
            setNeedsKey(true);
            setApiError("This server expects your key before sign-in works.");
          } else {
            setToken("");
            setUsername("");
            setNeedsKey(false);
            setApiError("");
          }
          return null;
        }
        if (response.status === 503) {
          const body = await response.json().catch(() => ({}));
          setApiError(body.detail || "The document index is unavailable right now.");
          return null;
        }
        if (!response.ok) {
          setApiError("SmartScan could not load your documents. Try again in a moment.");
          return null;
        }
        setNeedsKey(false);
        setApiError("");
        return response.json();
      })
      .then((data) => {
        if (cancelled || !data) return;
        setUsername(data.username || "");
        if (Array.isArray(data.files)) setIndexedFiles(data.files);
        setRemoteIndexed(Boolean(data.indexed));
      })
      .catch(() => {
        if (!cancelled) setApiError("SmartScan is not reachable. Check that the API is running.");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => refreshStatus(), [refreshStatus]);

  const signIn = useCallback(
    async (name, password, mode) => {
      setAuthError("");
      let response;
      try {
        response = await apiFetch(mode === "register" ? "/api/register" : "/api/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username: name, password }),
        });
      } catch (_err) {
        setAuthError("SmartScan is not reachable. Check that the API is running.");
        return false;
      }
      const body = await response.json().catch(() => ({}));
      const detail = body.detail || "";
      if (response.status === 401 && String(detail).toLowerCase().includes("api key")) {
        setNeedsKey(true);
        setAuthError("Enter the server key first.");
        return false;
      }
      if (!response.ok) {
        setAuthError(typeof detail === "string" && detail ? detail : "Could not sign in.");
        return false;
      }
      setToken(body.token);
      setUsername(body.username || name);
      setAuthError("");
      refreshStatus();
      return true;
    },
    [refreshStatus]
  );

  const signOut = useCallback(() => {
    setToken("");
    setUsername("");
    setIndexedFiles([]);
    setRemoteIndexed(false);
    setAuthError("");
    setApiError("");
  }, []);

  const saveKey = useCallback(
    (value) => {
      setApiKey(value);
      setKeyDraft("");
      setNeedsKey(false);
      setApiError("");
      refreshStatus();
    },
    [refreshStatus]
  );

  const markIndexed = useCallback((fileNames) => {
    const names = (fileNames || []).filter(Boolean);
    setIndexedFiles(names);
    setRemoteIndexed(true);
    setIndexSession((n) => n + 1);
  }, []);

  const markCleared = useCallback(() => {
    setIndexedFiles([]);
    setRemoteIndexed(false);
    setClearSession((n) => n + 1);
  }, []);

  const value = useMemo(
    () => ({
      indexedFiles,
      isIndexed: indexedFiles.length > 0 || remoteIndexed,
      remoteIndexed,
      indexSession,
      clearSession,
      isIndexing,
      setIsIndexing,
      needsKey,
      keyDraft,
      setKeyDraft,
      saveKey,
      hasKey: Boolean(getApiKey()),
      username,
      authError,
      apiError,
      signIn,
      signOut,
      markIndexed,
      markCleared,
    }),
    [
      indexedFiles,
      remoteIndexed,
      indexSession,
      clearSession,
      isIndexing,
      needsKey,
      keyDraft,
      username,
      authError,
      apiError,
      signIn,
      signOut,
      saveKey,
      markIndexed,
      markCleared,
    ]
  );

  return (
    <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
  );
}

export function useWorkspace() {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error("useWorkspace must be used within WorkspaceProvider");
  }
  return ctx;
}
