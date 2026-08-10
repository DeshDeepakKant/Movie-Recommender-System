import { Component, type ReactNode } from 'react'
import { Button } from './Button'

/** Shown instead of a blank page when a bug stops the page from rendering. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  override render() {
    if (!this.state.failed) return this.props.children
    return (
      <main className="mx-auto max-w-prose px-5 py-16">
        <h1 className="font-serif text-3xl">This page has stopped working.</h1>
        <p role="alert" className="mt-4 mb-6 text-lg text-muted">
          That is a fault in the app, not something you did. Everything you have sent is saved.
          Reload the page to carry on.
        </p>
        <Button variant="primary" onClick={() => window.location.reload()}>
          Reload
        </Button>
      </main>
    )
  }
}
