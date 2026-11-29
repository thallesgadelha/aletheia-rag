import { FileText, Monitor, Moon, Search, Sparkles, Sun } from "lucide-react";
import { useTheme, type ThemeMode } from "../state/theme";
import { PersonaPicker } from "./PersonaPicker";
import { Orb, Segmented } from "./ui";

export type TabId = "ask" | "search" | "documents";

const TABS: { value: TabId; label: string; Icon: typeof Search }[] = [
  { value: "ask", label: "Ask", Icon: Sparkles },
  { value: "search", label: "Search", Icon: Search },
  { value: "documents", label: "Documents", Icon: FileText },
];

const THEMES: { value: ThemeMode; label: string; Icon: typeof Sun }[] = [
  { value: "light", label: "Light", Icon: Sun },
  { value: "dark", label: "Dark", Icon: Moon },
  { value: "system", label: "System", Icon: Monitor },
];

export function Navbar({ tab, onTab }: { tab: TabId; onTab: (tab: TabId) => void }) {
  const { mode, setMode } = useTheme();

  return (
    <header className="sticky top-3 z-20 px-3 sm:top-4 sm:px-4">
      <nav
        aria-label="Main"
        className="glass mx-auto flex max-w-6xl items-center justify-between gap-2 rounded-full py-1.5 pr-1.5 pl-2 sm:gap-4 sm:pl-3"
      >
        <a href="/" className="flex shrink-0 items-center gap-2 rounded-full pr-1" aria-label="Aletheia home">
          <Orb size={22} busy={false} />
          <span className="hidden text-sm font-semibold tracking-tight md:inline">Aletheia</span>
        </a>

        <Segmented
          label="Sections"
          value={tab}
          onChange={onTab}
          options={TABS.map(({ value, label, Icon }) => ({
            value,
            title: label,
            label: (
              <>
                <Icon className="size-4" aria-hidden />
                <span className="hidden sm:inline">{label}</span>
                <span className="sr-only sm:hidden">{label}</span>
              </>
            ),
          }))}
        />

        <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
          <div className="hidden lg:block">
            <Segmented
              size="sm"
              label="Theme"
              value={mode}
              onChange={setMode}
              options={THEMES.map(({ value, label, Icon }) => ({
                value,
                title: `${label} theme`,
                label: (
                  <>
                    <Icon className="size-3.5" aria-hidden />
                    <span className="sr-only">{label}</span>
                  </>
                ),
              }))}
            />
          </div>
          <PersonaPicker />
        </div>
      </nav>
    </header>
  );
}
