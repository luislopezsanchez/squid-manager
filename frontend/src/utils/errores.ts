/** Texto de un error atrapado en un `catch` (que TypeScript tipa como `unknown`). */
export function mensajeError(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}
