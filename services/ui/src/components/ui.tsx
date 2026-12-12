import type { ReactNode } from "react";
import { ApiError, type Loadable } from "../lib/api";

export function Figures({ label, children }: { label: string; children: ReactNode }) {
  return (
    <dl className="figures" aria-label={label}>
      {children}
    </dl>
  );
}

export function Figure({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value ?? "…"}</dd>
    </div>
  );
}

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="notice" role="status">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

export function LoadError({ of }: { of: Loadable<unknown> }) {
  if (!of.error) return null;
  const down = !(of.error instanceof ApiError) || of.error.status >= 500;
  return (
    <Notice title={down ? "Podatki trenutno niso dosegljivi" : "Podatkov ni"}>
      <p>
        {down
          ? "Storitev s podatki se ne odziva. Poskusite znova čez nekaj trenutkov."
          : "Za to izbiro ni obdelanih plačil."}
      </p>
      <button type="button" className="plain" onClick={of.reload}>
        Poskusi znova
      </button>
    </Notice>
  );
}

/** Tooltip next to the pointer; flips near the right and bottom edge. */
export function Tooltip({ x, y, children }: { x: number; y: number; children: ReactNode }) {
  const dx = x > window.innerWidth - 260 ? "calc(-100% - 14px)" : "14px";
  const dy = y > window.innerHeight - 110 ? "calc(-100% - 14px)" : "14px";
  return (
    <div className="tooltip" style={{ left: x, top: y, transform: `translate(${dx}, ${dy})` }}>
      {children}
    </div>
  );
}
