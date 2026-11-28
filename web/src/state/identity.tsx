import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type DevTenant, type DevUser, type Identity } from "../api/client";

const STORAGE_KEY = "aletheia.persona";

export interface Persona {
  tenant: DevTenant;
  user: DevUser;
  identity: Identity;
}

interface IdentityContextValue {
  tenants: DevTenant[];
  persona: Persona | null;
  setPersona: (userId: string) => void;
  loading: boolean;
  error: Error | null;
}

const IdentityContext = createContext<IdentityContextValue | null>(null);

function readStored(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null; // storage blocked (private mode, sandbox): fall back to the default persona
  }
}

function store(userId: string): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, userId);
  } catch {
    // not critical
  }
}

function findPersona(tenants: DevTenant[], userId: string | null): Persona | null {
  for (const tenant of tenants) {
    for (const user of tenant.users) {
      if (user.user_id === userId) {
        return { tenant, user, identity: { tenantId: tenant.tenant_id, userId: user.user_id } };
      }
    }
  }
  return null;
}

export function IdentityProvider({ children }: { children: ReactNode }) {
  const query = useQuery({ queryKey: ["dev-identities"], queryFn: api.identities, staleTime: 60_000 });
  const tenants = useMemo(() => query.data ?? [], [query.data]);
  const [userId, setUserId] = useState<string | null>(readStored);

  // Default to the first persona of the first tenant once identities load.
  useEffect(() => {
    if (tenants.length && !findPersona(tenants, userId)) {
      const first = tenants[0]?.users[0];
      if (first) setUserId(first.user_id);
    }
  }, [tenants, userId]);

  const value = useMemo<IdentityContextValue>(
    () => ({
      tenants,
      persona: findPersona(tenants, userId),
      setPersona: (id) => {
        store(id);
        setUserId(id);
      },
      loading: query.isLoading,
      error: query.error,
    }),
    [tenants, userId, query.isLoading, query.error],
  );

  return <IdentityContext.Provider value={value}>{children}</IdentityContext.Provider>;
}

export function useIdentity(): IdentityContextValue {
  const value = useContext(IdentityContext);
  if (!value) throw new Error("useIdentity outside IdentityProvider");
  return value;
}
