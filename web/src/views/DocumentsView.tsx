import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, FileUp, Lock } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent } from "react";
import { api } from "../api/client";
import { Badge, Button, ErrorNote, SectionLabel, Surface, cx } from "../components/ui";
import { useIdentity } from "../state/identity";

const ACCEPT = ".md,.markdown,.txt,.html,.htm,.csv,.pdf,.docx";
const STATUS_TONE = { ready: "good", pending: "warn", processing: "warn", failed: "bad" } as const;

function timeAgo(iso: string): string {
  const seconds = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

export function DocumentsView() {
  const { persona } = useIdentity();
  const identity = persona?.identity;
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [acl, setAcl] = useState<string[]>([]);

  const me = useQuery({
    queryKey: ["me", identity?.userId],
    queryFn: () => api.me(identity!),
    enabled: !!identity,
  });
  const uploads = useQuery({
    queryKey: ["documents", identity?.userId, "upload"],
    queryFn: () => api.documents(identity!, "upload"),
    enabled: !!identity,
    // Poll while anything is still being processed by the worker.
    refetchInterval: (q) => (q.state.data?.some((d) => d.status === "pending") ? 1500 : false),
  });
  const upload = useMutation({
    mutationFn: () => api.upload(identity!, file!, acl),
    onSuccess: () => {
      setFile(null);
      if (input.current) input.current.value = "";
      void queryClient.invalidateQueries({ queryKey: ["documents", identity?.userId] });
    },
  });

  // Reset the ACL choice when the persona changes: groups differ per user.
  useEffect(() => setAcl([]), [identity?.userId]);

  function toggle(group: string) {
    setAcl((current) => (current.includes(group) ? current.filter((g) => g !== group) : [...current, group]));
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    const dropped = event.dataTransfer.files[0];
    if (dropped) setFile(dropped);
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="text-center">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Your documents</h1>
        <p className="mt-2 text-sm text-zinc-500 dark:text-zinc-400">
          Upload a file and choose who can read it. It is parsed, chunked and embedded in the background.
        </p>
      </div>

      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
        <Surface className="p-5">
          <SectionLabel>Upload</SectionLabel>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (file && acl.length) upload.mutate();
            }}
            className="mt-4 flex flex-col gap-5"
          >
            <label
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
              className={cx(
                "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-4 py-8 text-center transition",
                dragging
                  ? "border-violet-400 bg-violet-50 dark:bg-violet-500/10"
                  : "border-zinc-200 bg-zinc-50 hover:border-zinc-300 dark:border-zinc-700 dark:bg-zinc-900/40",
              )}
            >
              <span className="inline-flex size-11 items-center justify-center rounded-2xl bg-white shadow-float dark:bg-zinc-800">
                <FileUp className="size-5 text-zinc-500" aria-hidden />
              </span>
              <span className="text-sm font-medium">{file ? file.name : "Drop a file or click to browse"}</span>
              <span className="text-xs text-zinc-400">PDF, DOCX, Markdown, HTML, CSV or TXT · up to 20 MB</span>
              <input
                ref={input}
                type="file"
                accept={ACCEPT}
                aria-label="File"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="sr-only"
              />
            </label>

            <fieldset>
              <legend className="mb-2 inline-flex items-center gap-1.5 text-sm font-medium">
                <Lock className="size-3.5 text-zinc-400" aria-hidden /> Who can read it
              </legend>
              <div className="flex flex-wrap gap-2">
                {me.data?.groups.map((group) => {
                  const on = acl.includes(group);
                  return (
                    <button
                      key={group}
                      type="button"
                      role="checkbox"
                      aria-checked={on}
                      onClick={() => toggle(group)}
                      className={cx(
                        "inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition",
                        on
                          ? "bg-zinc-900 text-white dark:bg-white dark:text-zinc-900"
                          : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700",
                      )}
                    >
                      {on && <Check className="size-3" aria-hidden />}
                      {group}
                    </button>
                  );
                })}
              </div>
              <p className="mt-2 text-xs text-zinc-500 dark:text-zinc-400">You can only share with groups you belong to.</p>
            </fieldset>

            <Button type="submit" disabled={!file || !acl.length || upload.isPending}>
              {upload.isPending ? "Uploading…" : "Upload"}
            </Button>
            {upload.error && <ErrorNote>{upload.error.message}</ErrorNote>}
            {upload.data && (
              <p className="text-center text-sm text-zinc-600 dark:text-zinc-300">
                {upload.data.outcome === "unchanged" ? "Already up to date." : "Queued for processing."}
              </p>
            )}
          </form>
        </Surface>

        <Surface className="p-5">
          <SectionLabel>Uploaded documents you can read</SectionLabel>
          {uploads.data?.length ? (
            <ul className="mt-4 flex flex-col gap-2">
              {uploads.data.map((doc) => (
                <li
                  key={doc.id}
                  className="flex items-center justify-between gap-3 rounded-2xl bg-zinc-50 p-3 dark:bg-zinc-900/40"
                >
                  <span className="flex min-w-0 items-center gap-3">
                    <span className="inline-flex size-9 shrink-0 items-center justify-center rounded-xl bg-white shadow-sm dark:bg-zinc-800">
                      <FileUp className="size-4 text-zinc-400" aria-hidden />
                    </span>
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium">{doc.title}</span>
                      <span className="block truncate font-mono text-[10px] text-zinc-400">
                        {doc.external_id} · {timeAgo(doc.updated_at)}
                      </span>
                      {doc.error && <span className="block text-xs text-rose-600">{doc.error}</span>}
                    </span>
                  </span>
                  <Badge tone={STATUS_TONE[doc.status as keyof typeof STATUS_TONE] ?? "neutral"}>{doc.status}</Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-4 rounded-2xl bg-zinc-50 p-6 text-center text-sm text-zinc-500 dark:bg-zinc-900/40 dark:text-zinc-400">
              Nothing uploaded yet.
            </p>
          )}
        </Surface>
      </div>
    </div>
  );
}
