// Auditoría 2026-12-24 (REN-2): con la pestaña oculta los sondeos no piden nada.
import { describe, expect, it, vi } from 'vitest'
import { siVisible } from '../utils/visible'

describe('siVisible', () => {
  it('no llama mientras la pestaña está oculta', () => {
    const fn = vi.fn()
    const sondeo = siVisible(fn)
    const oculto = vi.spyOn(document, 'hidden', 'get')
    oculto.mockReturnValue(true)
    sondeo()
    expect(fn).not.toHaveBeenCalled()
    oculto.mockReturnValue(false)
    sondeo()
    expect(fn).toHaveBeenCalledTimes(1)
    oculto.mockRestore()
  })
})
