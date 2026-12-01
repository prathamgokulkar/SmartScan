import React, { useRef, useState } from "react";
import { motion } from "framer-motion";
import { IconUpload, IconTrash, IconFileAnalytics } from "@tabler/icons-react";
import { useDropzone } from "react-dropzone";
import { apiFetch } from "@/lib/api";
import { useWorkspace } from "@/context/WorkspaceContext";

const mainVariant = {
  initial: { x: 0, y: 0 },
  animate: { x: 20, y: -20, opacity: 0.9 },
};

export const FileUpload = ({ onChange }) => {
  const { markIndexed, markCleared, isIndexed, setIsIndexing, signOut } = useWorkspace();
  const [files, setFiles] = useState([]);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isClearing, setIsClearing] = useState(false);
  const [analysisStatus, setAnalysisStatus] = useState(null);
  const fileInputRef = useRef(null);

  const handleFileChange = (newFiles) => {
    const incoming = Array.from(newFiles || []);
    const pdfs = incoming.filter(
      (file) =>
        file.type === "application/pdf" ||
        file.name.toLowerCase().endsWith(".pdf")
    );
    if (pdfs.length === 0) {
      setAnalysisStatus({
        type: "error",
        message: "Only PDF files can be indexed.",
      });
      return;
    }
    const updatedFiles = [...files, ...pdfs];
    setFiles(updatedFiles);
    setAnalysisStatus(
      incoming.length === pdfs.length
        ? null
        : {
            type: "error",
            message: "Some files were skipped because they are not PDFs. Click Analyse to index the PDFs that were added.",
          }
    );
    if (onChange) onChange(updatedFiles);
  };

  const removeFileAt = (index, e) => {
    e.stopPropagation();
    e.preventDefault();
    const updated = files.filter((_, i) => i !== index);
    setFiles(updated);
    if (fileInputRef.current) fileInputRef.current.value = "";
    if (onChange) onChange(updated);
  };

  const handleClearFiles = async (e) => {
    e.stopPropagation();
    e.preventDefault();
    setIsClearing(true);
    try {
      const response = await apiFetch("/api/clear-store", {
        method: "POST",
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        const detail =
          errorData.detail ||
          "Your documents could not be cleared. They were left as they were.";
        if (response.status === 401 && !String(detail).toLowerCase().includes("api key")) {
          signOut();
        }
        throw new Error(detail);
      }
      setFiles([]);
      setAnalysisStatus(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      markCleared();
      if (onChange) onChange([]);
    } catch (err) {
      setAnalysisStatus({
        type: "error",
        message: err.message || "Could not clear document memory.",
      });
    } finally {
      setIsClearing(false);
    }
  };

  const handleAnalyzePDF = async (e) => {
    e.stopPropagation();
    e.preventDefault();
    
    if (files.length === 0) {
      setAnalysisStatus({ type: 'error', message: 'Please upload at least one PDF file' });
      return;
    }

    // Validate all files
    const invalidFile = files.find(file => file.type !== 'application/pdf');
    if (invalidFile) {
      setAnalysisStatus({ type: 'error', message: `File '${invalidFile.name}' is not a valid PDF` });
      return;
    }

    setIsAnalyzing(true);
    setIsIndexing(true);
    setAnalysisStatus(null);

    try {
      const formData = new FormData();
      files.forEach((file) => {
        formData.append('files', file);
      });

      const response = await apiFetch("/api/process-invoice", {
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        const detail = errorData.detail || errorData.error || "Indexing failed. Your previous documents were left in place if the new files were rejected.";
        if (response.status === 401 && !String(detail).toLowerCase().includes("api key")) {
          signOut();
        }
        throw new Error(detail);
      }

      const data = await response.json();
      if (data.success) {
        const indexedNames =
          Array.isArray(data.files) && data.files.length > 0
            ? data.files
            : files.map((file) => file.name);
        markIndexed(indexedNames);
        setAnalysisStatus({
          type: "success",
          message: `${indexedNames.length} PDF${indexedNames.length === 1 ? "" : "s"} indexed. Ask about ${indexedNames.length === 1 ? "this file" : "these files"} in the chat.`,
        });
      } else {
        throw new Error(data.message || "Analysis failed");
      }
    } catch (err) {
      setAnalysisStatus({ type: 'error', message: err.message || 'Error analyzing PDF' });
    } finally {
      setIsAnalyzing(false);
      setIsIndexing(false);
    }
  };

  const handleClick = (e) => {
    e.stopPropagation();
    fileInputRef.current?.click();
  };

  const { getRootProps, isDragActive } = useDropzone({
    multiple: true,
    noClick: true,
    accept: { "application/pdf": [".pdf"] },
    onDrop: handleFileChange,
    onDropRejected: () =>
      setAnalysisStatus({
        type: "error",
        message: "Only PDF files can be indexed.",
      }),
  });

  return (
    <div className="w-full" {...getRootProps()}>
      <motion.div
        onClick={files.length === 0 ? handleClick : undefined}
        whileHover={files.length === 0 ? "animate" : undefined}
        className={`p-6 md:p-8 group/file block rounded-lg w-full relative overflow-hidden border border-gray-200 ${
          files.length === 0 ? "cursor-pointer" : "cursor-default"
        }`}
      >
        <input
          ref={fileInputRef}
          id="file-upload-handle"
          type="file"
          multiple
          accept="application/pdf,.pdf"
          onChange={(e) => handleFileChange(Array.from(e.target.files || []))}
          className="hidden"
        />

        {/* Background pattern */}
        <div className="absolute inset-0 [mask-image:radial-gradient(ellipse_at_center,white,transparent)] pointer-events-none">
          <GridPattern />
        </div>

        {/* Upload Instructions */}
        <div className="flex flex-col items-center justify-center">
          <p className="relative z-20 font-sans font-bold text-foreground text-base">
            Upload PDFs
          </p>
          <p className="relative z-20 font-sans font-normal text-muted-foreground text-base mt-2 text-center max-w-md">
            Drag in one or more PDFs, then click Analyse. Chat will not see them until indexing finishes.
          </p>

          <div className="relative w-full mt-10 max-w-xl mx-auto">
            {/* Uploaded Files List */}
            {files.length > 0 &&
              files.map((file, idx) => (
                <motion.div
                  key={`file-${idx}`}
                  layoutId={idx === 0 ? "file-upload" : `file-upload-${idx}`}
                  onClick={(e) => e.stopPropagation()}
                  className="relative overflow-hidden z-40 bg-white border border-gray-200 flex flex-col items-start justify-start md:h-24 p-4 mt-4 w-full mx-auto rounded-md shadow-sm"
                >
                  <div className="flex justify-between w-full items-center gap-4">
                    <motion.p
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      className="text-base text-foreground truncate max-w-xs"
                    >
                      {file.name}
                    </motion.p>
                    <div className="flex items-center gap-2 shrink-0">
                      <motion.p
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        className="rounded-lg px-2 py-1 w-fit text-sm text-foreground bg-white border border-gray-200 shadow-sm"
                      >
                        {(file.size / (1024 * 1024)).toFixed(2)} MB
                      </motion.p>
                      <button
                        type="button"
                        onClick={(e) => removeFileAt(idx, e)}
                        className="text-xs text-red-600 hover:underline"
                      >
                        Remove
                      </button>
                    </div>
                  </div>

                  <div className="flex text-sm md:flex-row flex-col items-start md:items-center w-full mt-2 justify-between text-muted-foreground">
                    <motion.p
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      className="px-1 py-0.5 rounded-md bg-gray-100 border border-gray-200"
                    >
                      {file.type || "Unknown Type"}
                    </motion.p>
                    <motion.p
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                    >
                      Modified {new Date(file.lastModified).toLocaleDateString()}
                    </motion.p>
                  </div>
                </motion.div>
              ))}

            {/* Empty upload area */}
            {!files.length && (
              <motion.div
                layoutId="file-upload"
                variants={mainVariant}
                transition={{
                  type: "spring",
                  stiffness: 300,
                  damping: 20,
                }}
                className="relative group-hover/file:shadow-2xl z-40 bg-white border border-gray-200 flex items-center justify-center h-32 mt-4 w-full max-w-[8rem] mx-auto rounded-md shadow-[0px_10px_50px_rgba(0,0,0,0.1)]"
              >
                {isDragActive ? (
                  <motion.p
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    className="text-foreground flex flex-col items-center"
                  >
                    Drop PDF
                    <IconUpload className="h-4 w-4 text-foreground" />
                  </motion.p>
                ) : (
                  <IconUpload className="h-4 w-4 text-foreground" />
                )}
              </motion.div>
            )}
          </div>

          {/* Action Buttons */}
          {files.length > 0 && (
            <div className="flex flex-col items-center gap-3 mt-6">
              <button
                type="button"
                onClick={handleClick}
                disabled={isAnalyzing}
                onMouseDown={(e) => e.stopPropagation()}
                className="relative z-50 px-4 py-2 bg-white hover:bg-gray-50 border border-gray-300 text-foreground rounded-md text-sm"
              >
                Add more PDFs
              </button>
              <button
                type="button"
                onClick={handleAnalyzePDF}
                disabled={isAnalyzing}
                onMouseDown={(e) => e.stopPropagation()}
                onMouseUp={(e) => e.stopPropagation()}
                className="relative z-50 px-6 py-2 bg-blue-500 hover:bg-blue-600 disabled:bg-blue-400 disabled:cursor-not-allowed text-white rounded-md flex items-center gap-2 transition-all duration-200 shadow-sm cursor-pointer"
                style={{ pointerEvents: 'auto' }}
              >
                {isAnalyzing ? (
                  <>
                    <svg className="animate-spin h-4 w-4" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                    Analyzing...
                  </>
                ) : (
                  <>
                    <IconFileAnalytics className="w-4 h-4" />
                    {files.length === 1 ? "Analyse PDF" : `Analyse ${files.length} PDFs`}
                  </>
                )}
              </button>

              {/* Clear Button */}
              <button
                type="button"
                onClick={handleClearFiles}
                disabled={isClearing}
                onMouseDown={(e) => e.stopPropagation()}
                onMouseUp={(e) => e.stopPropagation()}
                className="relative z-50 px-4 py-2 bg-red-500 hover:bg-red-600 disabled:bg-red-400 disabled:cursor-not-allowed text-white rounded-md flex items-center gap-2 transition-all duration-200 shadow-sm cursor-pointer"
                style={{ pointerEvents: 'auto' }}
              >
                <IconTrash className="w-4 h-4" />
                {isClearing
                  ? "Clearing memory…"
                  : isIndexed
                    ? "Clear indexed documents"
                    : "Remove files"}
              </button>
              {isIndexed && (
                <p className="relative z-50 text-xs text-muted-foreground">
                  This also wipes the vector store, not just the file list.
                </p>
              )}
            </div>
          )}

          {files.length === 0 && isIndexed && (
            <button
              type="button"
              onClick={handleClearFiles}
              disabled={isClearing}
              onMouseDown={(e) => e.stopPropagation()}
              onMouseUp={(e) => e.stopPropagation()}
              className="relative z-50 mt-6 px-4 py-2 bg-red-500 hover:bg-red-600 disabled:bg-red-400 disabled:cursor-not-allowed text-white rounded-md flex items-center gap-2 transition-all duration-200 shadow-sm cursor-pointer mx-auto"
              style={{ pointerEvents: "auto" }}
            >
              <IconTrash className="w-4 h-4" />
              {isClearing ? "Clearing memory…" : "Clear indexed documents"}
            </button>
          )}

          {analysisStatus && (
            <div
              className={`relative z-50 mt-4 px-4 py-2 rounded-md text-sm text-center ${
                analysisStatus.type === "success"
                  ? "bg-green-100 text-green-800 border border-green-300"
                  : "bg-red-100 text-red-800 border border-red-300"
              }`}
            >
              {analysisStatus.message}
            </div>
          )}
        </div>
      </motion.div>
    </div>
  );
};

// ✅ Grid pattern helper
export function GridPattern() {
  const columns = 41;
  const rows = 11;
  return (
    <div className="flex bg-gray-100 flex-shrink-0 flex-wrap justify-center items-center gap-x-px gap-y-px scale-105">
      {Array.from({ length: rows }).map((_, row) =>
        Array.from({ length: columns }).map((_, col) => {
          const index = row * columns + col;
          return (
            <div
              key={`${col}-${row}`}
              className={`w-10 h-10 flex flex-shrink-0 rounded-[2px] ${
                index % 2 === 0
                  ? "bg-gray-50"
                  : "bg-gray-50 shadow-[0px_0px_1px_3px_rgba(255,255,255,1)_inset]"
              }`}
            />
          );
        })
      )}
    </div>
  );
}

export default FileUpload;
