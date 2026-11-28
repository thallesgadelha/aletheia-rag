import { useIdentity } from "../state/identity";
import { Badge } from "./ui";

export function PersonaPicker() {
  const { tenants, persona, setPersona, loading, error } = useIdentity();

  if (loading) return <span className="text-sm text-slate-500">Loading personas…</span>;
  if (error) return <span className="text-sm text-rose-600">Personas unavailable</span>;
  if (!tenants.length) return <span className="text-sm text-slate-500">No tenants — run make ingest-corpus</span>;

  return (
    <div className="flex min-w-0 items-center gap-3">
      <label className="flex min-w-0 items-center gap-2 text-sm">
        <span className="hidden text-slate-500 sm:inline dark:text-slate-400">Ask as</span>
        <select
          className="min-w-0 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
          value={persona?.user.user_id ?? ""}
          onChange={(e) => setPersona(e.target.value)}
          aria-label="Persona"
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
      <div className="hidden flex-wrap gap-1 lg:flex" aria-label="Groups">
        {persona?.user.groups
          .filter((g) => g !== "all-employees")
          .map((g) => (
            <Badge key={g}>{g}</Badge>
          ))}
      </div>
    </div>
  );
}
