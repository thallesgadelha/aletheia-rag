import { useState } from "react";
import { PersonaPicker } from "./components/PersonaPicker";
import { cx } from "./components/ui";
import { AskView } from "./views/AskView";
import { DocumentsView } from "./views/DocumentsView";
import { SearchView } from "./views/SearchView";

const TABS = [
  { id: "ask", label: "Ask", View: AskView },
  { id: "search", label: "Search", View: SearchView },
  { id: "documents", label: "Documents", View: DocumentsView },
] as const;

type TabId = (typeof TABS)[number]["id"];

export function App() {
  const [tab, setTab] = useState<TabId>("ask");
  const { View } = TABS.find((t) => t.id === tab) ?? TABS[0];

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/85 backdrop-blur dark:border-slate-800 dark:bg-slate-950/85">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-6">
            <div className="flex items-baseline gap-2">
              <span className="text-lg font-semibold tracking-tight">Aletheia</span>
              <span className="hidden text-xs text-slate-500 md:inline dark:text-slate-400">
                Truth, grounded in your knowledge.
              </span>
            </div>
            <nav className="flex gap-1" aria-label="Sections">
              {TABS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTab(t.id)}
                  aria-current={tab === t.id ? "page" : undefined}
                  className={cx(
                    "rounded-lg px-3 py-1.5 text-sm transition",
                    tab === t.id
                      ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                      : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
                  )}
                >
                  {t.label}
                </button>
              ))}
            </nav>
          </div>
          <PersonaPicker />
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        <View />
      </main>
    </div>
  );
}
