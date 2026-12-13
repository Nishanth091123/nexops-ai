import { z } from 'zod'

/** Client-side mirror of the server password length rule; the server also rejects common and personal passwords. */
export const newPassword = z.string().min(12, 'Use at least 12 characters.').max(128, 'Use at most 128 characters.')
