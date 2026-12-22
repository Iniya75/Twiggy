import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import { Budget, Landing, Repair } from './pages'

afterEach(cleanup)
const show = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>)

test('landing links to signup', () => {
  show(<Landing />)
  expect(screen.getByText('Get started').getAttribute('href')).toBe('/signup')
})

test('budget page starts with no invented results', () => {
  show(<Budget />)
  expect(screen.queryByText(/dishes within budget/)).toBeNull()
})

test('cart repair changes nothing on render', () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  show(<Repair cart={{ items: [{ item_id: '1' }], issues: [] }} />)
  screen.getByText('Check for replacements')
  expect(fetch).not.toHaveBeenCalled()
})
