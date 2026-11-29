import { ChevronDown } from "lucide-react";
import { useIdentity } from "../state/identity";

function initials(name: string): string {
  return name
    .replace(/\(.*\)/, "")
    .trim()
    .split(/\s+/)
    .map((part) => part[0] ?? "")
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

/** Capsule showing who you are asking as; a native select underneath keeps it accessible. */
export function PersonaPicker() {
  const { tenants, persona, setPersona, loading, error } = useIdentity();

  if (loading) return <span className="px-3 text-xs text-zinc-500">Loading personas…</span>;
  if (error) return <span className="px-3 text-xs text-rose-600">Personas unavailable</span>;
  if (!tenants.length) return <span className="px-3 text-xs text-zinc-500">Run make ingest-corpus</span>;

  const name = persona?.user.display_name ?? "";
  return (
    <label className="relative flex min-w-0 items-center gap-2 rounded-full bg-zinc-100 py-1 pr-8 pl-1 transition hover:bg-zinc-200/70 dark:bg-zinc-800 dark:hover:bg-zinc-700/70">
      <span
        aria-hidden
        className="inline-flex size-7 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-violet-500 to-indigo-700 text-[11px] font-semibold text-white"
      >
        {initials(name)}
      </span>
      <span className="hidden min-w-0 flex-col leading-tight sm:flex" aria-hidden>
        <span className="truncate text-xs font-semibold">{name.replace(/\s*\(.*\)/, "")}</span>
        <span className="truncate text-[10px] text-zinc-500 dark:text-zinc-400">
          {persona?.user.groups.filter((g) => g !== "all-employees").join(" · ") || "all employees"}
        </span>
      </span>
      <ChevronDown aria-hidden className="pointer-events-none absolute right-2.5 size-4 text-zinc-500" />
      <select
        aria-label="Persona"
        className="absolute inset-0 cursor-pointer opacity-0"
        value={persona?.user.user_id ?? ""}
        onChange={(e) => setPersona(e.target.value)}
      >
        {tenants.map((tenant) => (
          <optgroup key={tenant.tenant_id} label={tenant.name}>
            {tenant.users.map((user) => (
              <option key={user.user_id} value={user.user_id}>
                {user.display_name}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}
