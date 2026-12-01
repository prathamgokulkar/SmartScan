import React from "react";
import FileUploader from "./FileUploader";
import ChatInterface from "./ChatInterface";
import { CardTitle } from "../ui/card";
import { Upload, MessageSquare } from "lucide-react";
import { WorkspaceProvider, useWorkspace } from "@/context/WorkspaceContext";

function AccessKeyBar() {
  const { needsKey, keyDraft, setKeyDraft, saveKey } = useWorkspace();
  if (!needsKey) return null;
  return (
    <form
      className="mb-4 flex flex-col gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 sm:flex-row sm:items-center"
      onSubmit={(event) => {
        event.preventDefault();
        saveKey(keyDraft);
      }}
    >
      <label className="text-sm text-amber-950" htmlFor="smartscan-key">
        This server expects your key. It stays in this browser tab.
      </label>
      <input
        id="smartscan-key"
        type="password"
        value={keyDraft}
        onChange={(event) => setKeyDraft(event.target.value)}
        className="rounded-md border border-amber-300 bg-white px-3 py-1.5 text-sm"
        autoComplete="off"
      />
      <button type="submit" className="rounded-md bg-amber-800 px-3 py-1.5 text-sm text-white">
        Unlock
      </button>
    </form>
  );
}

function SignInPanel() {
  const { username, authError, apiError, signIn, signOut } = useWorkspace();
  const [name, setName] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [mode, setMode] = React.useState("login");

  if (username) {
    return (
      <div className="mb-4 flex flex-col gap-2 text-sm text-muted-foreground sm:flex-row sm:items-center sm:justify-between">
        <span>Signed in as {username}. Your PDFs stay separate from other people.</span>
        <button type="button" onClick={signOut} className="text-sm underline">
          Sign out
        </button>
      </div>
    );
  }

  return (
    <form
      className="mx-auto mb-6 flex w-full max-w-md flex-col gap-3 rounded-lg border border-gray-200 bg-gray-50 px-4 py-4"
      onSubmit={(event) => {
        event.preventDefault();
        signIn(name, password, mode);
      }}
    >
      <h2 className="text-lg font-semibold text-foreground">
        {mode === "register" ? "Create an account" : "Sign in"}
      </h2>
      <p className="text-sm text-muted-foreground">
        Each account has its own documents. A failed answer is hidden instead of guessed.
      </p>
      <input
        value={name}
        onChange={(event) => setName(event.target.value)}
        placeholder="Username"
        autoComplete="username"
        className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm"
      />
      <input
        type="password"
        value={password}
        onChange={(event) => setPassword(event.target.value)}
        placeholder="Password"
        autoComplete={mode === "register" ? "new-password" : "current-password"}
        className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm"
      />
      {authError && <p className="text-sm text-red-700">{authError}</p>}
      {apiError && <p className="text-sm text-red-700">{apiError}</p>}
      <button type="submit" className="rounded-md bg-blue-600 px-3 py-2 text-sm text-white">
        {mode === "register" ? "Create account" : "Sign in"}
      </button>
      <button
        type="button"
        className="text-sm text-muted-foreground underline"
        onClick={() => setMode(mode === "register" ? "login" : "register")}
      >
        {mode === "register" ? "I already have an account" : "Create an account"}
      </button>
    </form>
  );
}

function WorkspaceBody() {
  const { username, apiError } = useWorkspace();
  if (!username) return null;
  return (
    <>
      {apiError && (
        <p className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900">
          {apiError}
        </p>
      )}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 lg:gap-8 flex-1 min-h-0 lg:items-stretch">
            <section className="flex flex-col min-h-0 lg:max-h-[calc(100vh-9rem)] lg:overflow-y-auto">
              <div className="flex items-center gap-3 mb-3">
                <div className="w-10 h-10 rounded-lg bg-white border border-gray-200 flex items-center justify-center shrink-0">
                  <Upload className="w-5 h-5 text-gray-600" />
                </div>
                <div>
                  <CardTitle className="text-foreground text-lg font-semibold">
                    Index PDFs
                  </CardTitle>
                  <p className="text-sm text-muted-foreground mt-0.5">
                    Chat can search them only after Analyse finishes.
                  </p>
                </div>
              </div>
              <FileUploader />
            </section>

            <section className="flex flex-col min-h-0 lg:h-[calc(100vh-9rem)]">
              <div className="flex items-center gap-3 mb-3 shrink-0">
                <div className="w-10 h-10 rounded-lg bg-white border border-gray-200 flex items-center justify-center shrink-0">
                  <MessageSquare className="w-5 h-5 text-gray-600" />
                </div>
                <div>
                  <h2 className="text-foreground text-lg font-semibold">
                    Chat
                  </h2>
                  <p className="text-sm text-muted-foreground mt-0.5">
                    Answers come only from the indexed files.
                  </p>
                </div>
              </div>
              <ChatInterface />
            </section>
          </div>
    </>
  );
}

export default function ChatWorkspace() {
  return (
    <WorkspaceProvider>
      <div className="min-h-screen bg-white flex flex-col pt-28 pb-6 px-4 md:px-6">
        <div className="mx-auto max-w-7xl w-full flex-1 flex flex-col min-h-0">
          <AccessKeyBar />
          <SignInPanel />
          <WorkspaceBody />
        </div>
      </div>
    </WorkspaceProvider>
  );
}
