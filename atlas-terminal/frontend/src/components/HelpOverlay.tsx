import { useStore } from "../core/store";
import { HelpDirectory } from "../functions/HELP";

export function HelpOverlay() {
  const open = useStore((s) => s.help);
  const setHelp = useStore((s) => s.setHelp);
  if (!open) return null;
  return (
    <div className="overlay" onMouseDown={() => setHelp(false)} onKeyDown={(e) => e.key === "Escape" && setHelp(false)}>
      <div className="help-modal" onMouseDown={(e) => e.stopPropagation()}>
        <HelpDirectory autoFocus onRun={() => setHelp(false)} />
      </div>
    </div>
  );
}
