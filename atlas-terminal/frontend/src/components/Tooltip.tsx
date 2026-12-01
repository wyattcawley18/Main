import { useEffect } from "react";

/** One global tooltip for every element carrying data-tip. Cheap: a single delegated listener. */
export function TooltipLayer() {
  useEffect(() => {
    const el = document.createElement("div");
    el.id = "tip";
    document.body.appendChild(el);
    let current: HTMLElement | null = null;
    const place = (e: MouseEvent) => {
      const pad = 14;
      const r = el.getBoundingClientRect();
      let x = e.clientX + pad;
      let y = e.clientY + pad;
      if (x + r.width > window.innerWidth - 4) x = e.clientX - r.width - pad;
      if (y + r.height > window.innerHeight - 4) y = e.clientY - r.height - pad;
      el.style.left = `${Math.max(4, x)}px`;
      el.style.top = `${Math.max(4, y)}px`;
    };
    const over = (e: MouseEvent) => {
      const t = (e.target as HTMLElement)?.closest?.("[data-tip]") as HTMLElement | null;
      if (t !== current) {
        current = t;
        const tip = t?.getAttribute("data-tip");
        if (tip) {
          el.textContent = tip;
          el.style.display = "block";
          place(e);
        } else el.style.display = "none";
      } else if (current) place(e);
    };
    const hide = () => {
      current = null;
      el.style.display = "none";
    };
    document.addEventListener("mousemove", over);
    document.addEventListener("mousedown", hide);
    window.addEventListener("blur", hide);
    return () => {
      document.removeEventListener("mousemove", over);
      document.removeEventListener("mousedown", hide);
      window.removeEventListener("blur", hide);
      el.remove();
    };
  }, []);
  return null;
}
