import { useState } from "react";
import { Aurora } from "./components/Aurora";
import { Navbar, type TabId } from "./components/Navbar";
import { AskView } from "./views/AskView";
import { DocumentsView } from "./views/DocumentsView";
import { SearchView } from "./views/SearchView";

const VIEWS = { ask: AskView, search: SearchView, documents: DocumentsView } as const;

export function App() {
  const [tab, setTab] = useState<TabId>("ask");
  const View = VIEWS[tab];

  return (
    <div className="relative min-h-screen">
      <Aurora />
      <Navbar tab={tab} onTab={setTab} />
      <main key={tab} className="mx-auto max-w-6xl animate-rise px-3 pt-8 pb-16 sm:px-4 sm:pt-12">
        <View />
      </main>
      <footer className="pb-8 text-center text-xs text-zinc-400 dark:text-zinc-600">
        Aletheia — answers only from documents you can read, every claim with its source.
      </footer>
    </div>
  );
}
