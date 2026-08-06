import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ErrorBoundary } from './ErrorBoundary'

function Broken(): never {
  throw new Error('a bug')
}

it('explains a crash and offers to reload, instead of a blank page', () => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined)
  render(
    <ErrorBoundary>
      <Broken />
    </ErrorBoundary>,
  )
  expect(screen.getByRole('alert')).toHaveTextContent('Everything you have sent is saved')
  expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument()
})
