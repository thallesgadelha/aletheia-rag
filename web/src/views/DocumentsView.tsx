import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { Badge, Button, Card, ErrorNote } from "../components/ui";
import { useIdentity } from "../state/identity";

const ACCEPT = ".md,.markdown,.txt,.html,.htm,.csv,.pdf,.docx";
const STATUS_TONE = { ready: "good", pending: "warn", processing: "warn", failed: "bad" } as const;

export function DocumentsView() {
  const { persona } = useIdentity();
  const identity = persona?.identity;
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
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
      void queryClient.invalidateQueries({ queryKey: ["documents", identity?.userId] });
    },
  });

  // Reset the ACL choice when the persona changes: groups differ per user.
  useEffect(() => setAcl([]), [identity?.userId]);

  function toggle(group: string) {
    setAcl((current) => (current.includes(group) ? current.filter((g) => g !== group) : [...current, group]));
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (file && acl.length) upload.mutate();
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,24rem)_minmax(0,1fr)]">
      <Card className="p-4">
        <h2 className="mb-3 font-semibold">Upload a document</h2>
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          <input
            type="file"
            accept={ACCEPT}
            aria-label="File"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-2 file:text-sm dark:file:bg-slate-800 dark:file:text-slate-200"
          />
          <fieldset>
            <legend className="mb-2 text-sm text-slate-600 dark:text-slate-300">Who can read it</legend>
            <div className="flex flex-wrap gap-2">
              {me.data?.groups.map((group) => (
                <label
                  key={group}
                  className="flex items-center gap-1.5 rounded-full border border-slate-200 px-3 py-1 text-sm dark:border-slate-700"
                >
                  <input type="checkbox" checked={acl.includes(group)} onChange={() => toggle(group)} />
                  {group}
                </label>
              ))}
            </div>
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
              You can only share with groups you belong to.
            </p>
          </fieldset>
          <Button type="submit" disabled={!file || !acl.length || upload.isPending}>
            {upload.isPending ? "Uploading…" : "Upload"}
          </Button>
          {upload.error && <ErrorNote>{upload.error.message}</ErrorNote>}
          {upload.data && (
            <p className="text-sm text-slate-600 dark:text-slate-300">
              {upload.data.outcome === "unchanged" ? "Already up to date." : "Queued for processing."}
            </p>
          )}
        </form>
      </Card>

      <Card className="p-4">
        <h2 className="mb-3 font-semibold">Uploaded documents you can read</h2>
        {uploads.data?.length ? (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {uploads.data.map((doc) => (
              <li key={doc.id} className="flex items-center justify-between gap-3 py-2">
                <span className="min-w-0">
                  <span className="block truncate font-medium">{doc.title}</span>
                  <span className="block truncate font-mono text-[11px] text-slate-400">{doc.external_id}</span>
                  {doc.error && <span className="block text-xs text-rose-600">{doc.error}</span>}
                </span>
                <Badge tone={STATUS_TONE[doc.status as keyof typeof STATUS_TONE] ?? "neutral"}>{doc.status}</Badge>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-500 dark:text-slate-400">Nothing uploaded yet.</p>
        )}
      </Card>
    </div>
  );
}
