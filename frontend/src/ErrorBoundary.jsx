import { Component } from "react";

// A malformed reply must not leave a blank page. Reloading drops the reply and returns to the overview.
export default class ErrorBoundary extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="page crash" role="alert">
        <h1>This page stopped working.</h1>
        <p>The data it received could not be shown. Nothing was changed or sent.</p>
        <button type="button" className="btn btn-main" onClick={() => window.location.reload()}>Reload ChainTrace</button>
      </main>
    );
  }
}
