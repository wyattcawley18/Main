import type { ApiError } from "../core/api";

export function Loading({ what }: { what?: string }) {
  return <div className="loading">Loading{what ? ` ${what}` : ""} </div>;
}

export function ErrorBox({ error, what }: { error: ApiError; what?: string }) {
  return (
    <div className="err">
      {error.status === 404 ? "N/A — not found" : "N/A — data unavailable"}
      {what ? `: ${what}` : ""}
      <div className="why">{error.message}</div>
      {error.attempts?.length > 0 && (
        <div className="why">
          {error.attempts.map((a, i) => (
            <div key={i}>
              · {a.provider}: {a.reason}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="empty">{children}</div>;
}
