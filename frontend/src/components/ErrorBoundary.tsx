import { Component, type ReactNode } from "react";

/** A rendering bug must never leave a white screen: show a Hebrew message and a reload button. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="m-10 space-y-3 rounded-[4px] border border-red-700 bg-ink-900 p-6">
        <p className="text-lg font-semibold text-red-300">משהו השתבש בתצוגה. ההתקדמות בעיבוד נשמרה.</p>
        <button className="rounded-[4px] bg-brand-600 px-4 py-2 text-white" onClick={() => location.reload()}>טעינה מחדש</button>
      </div>
    );
  }
}
