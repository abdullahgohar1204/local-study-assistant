import { IconAlert, IconClose, IconRefresh } from "./Icons";

export function ErrorBanner({ message, onRetry, onDismiss }) {
  if (!message) return null;
  return (
    <div className="error-banner" role="alert">
      <span className="error-banner-icon">
        <IconAlert />
      </span>
      <span className="error-banner-text">{message}</span>
      <div className="error-banner-actions">
        {onRetry && (
          <button type="button" className="ghost-xs" onClick={onRetry}>
            <IconRefresh size={12} /> Retry
          </button>
        )}
        {onDismiss && (
          <button
            type="button"
            className="icon-btn"
            onClick={onDismiss}
            aria-label="Dismiss error"
          >
            <IconClose size={13} />
          </button>
        )}
      </div>
    </div>
  );
}

export function LoadingState({ label = "Loading..." }) {
  return (
    <div className="loading-state" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({ icon, title, subtitle }) {
  return (
    <div className="empty-state">
      {icon && <div className="empty-icon">{icon}</div>}
      <div className="empty-title">{title}</div>
      {subtitle && <div className="empty-subtitle">{subtitle}</div>}
    </div>
  );
}
