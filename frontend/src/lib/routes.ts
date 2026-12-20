import { PORTAL_HOME, portalFor } from './portal'

/** The first screen a user lands on after sign-in: the home of their portal. */
export function homeFor(permissions: string[]): string {
  return PORTAL_HOME[portalFor(permissions)]
}
