// Auditoría 2026-12-24 (REN-2): los sondeos periódicos no piden nada mientras la pestaña está oculta; al volver,
// el siguiente ciclo ya trae datos frescos.
export const siVisible = (fn: () => void) => () => {
  if (!document.hidden) fn()
}
