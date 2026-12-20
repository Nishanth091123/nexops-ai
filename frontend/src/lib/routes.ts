/** The first screen a user lands on after sign-in, by permission. */
export function homeFor(permissions: string[]): string {
  if (permissions.includes('dashboard.view')) return '/dashboard'
  return permissions.includes('ticket.create') ? '/portal' : '/tickets'
}
