import { Component, createRef } from "react";

// A malformed reply must not leave a blank page. Reloading drops the reply and returns to the overview.
export default class ErrorBoundary extends Component {
  state = { failed: false };

  heading = createRef();

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidUpdate(_, before) {
    if (this.state.failed && !before.failed) this.heading.current?.focus();
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="page crash" role="alert">
        <h1 ref={this.heading} tabIndex={-1}>This page stopped working.</h1>
        <p>The data it received could not be shown. Reloading goes back to the overview, where the saved cases still open.</p>
        <button type="button" className="btn btn-main" onClick={() => window.location.reload()}>Reload ChainTrace</button>
      </main>
    );
  }
}
