import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from './App'

describe('design system preview', () => {
  it('says plainly that product screens are not built yet', () => {
    render(<App />)
    expect(screen.getByRole('heading', { level: 1, name: 'NexOps AI' })).toBeInTheDocument()
    expect(screen.getByText(/Product screens are not built yet/)).toBeInTheDocument()
  })

  it('renders every honesty label', () => {
    render(<App />)
    for (const label of ['AI suggestion', 'Not verified', 'Synthetic data', 'Simulated', 'Not configured']) {
      expect(screen.getByText(label)).toBeInTheDocument()
    }
  })
})
