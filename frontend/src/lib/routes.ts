/** The first screen a user lands on after sign-in, by permission. */
export function homeFor(permissions: string[]): string {
  return permissions.includes('dashboard.view') ? '/dashboard' : '/tickets'
}
