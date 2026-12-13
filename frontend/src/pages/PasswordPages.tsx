import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { errorMessage, useToast } from '../lib/toast'
import type { TokenResponse } from '../lib/types'
import { Button } from '../components/ui/Button'
import { Field, Input } from '../components/ui/Field'
import { AuthLayout, FormError } from './AuthLayout'
import { homeFor } from '../lib/routes'
import { newPassword } from '../lib/validation'


const confirmable = z
  .object({ password: newPassword, confirm: z.string() })
  .refine((v) => v.password === v.confirm, { message: 'The passwords do not match.', path: ['confirm'] })

export function ForgotPasswordPage() {
  const [sent, setSent] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const { register, handleSubmit, formState } = useForm<{ email: string }>({
    resolver: zodResolver(z.object({ email: z.email('Enter a valid email address.') })),
  })
  const onSubmit = handleSubmit(async ({ email }) => {
    setError(null)
    try {
      await api.post('/auth/password-reset/request', { email })
      setSent(true)
    } catch (err) {
      setError(errorMessage(err))
    }
  })
  return (
    <AuthLayout title="Reset your password" subtitle="We will email you a link to choose a new password.">
      {sent ? (
        <div className="space-y-4 text-sm">
          <p role="status">If an active account uses that email, a reset link is on its way. The link works for 30 minutes.</p>
          <Link to="/login" className="text-primary-soft hover:underline">
            Back to sign in
          </Link>
        </div>
      ) : (
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          <FormError message={error} />
          <Field label="Work email" error={formState.errors.email?.message}>
            {(p) => <Input {...p} type="email" autoComplete="username" {...register('email')} />}
          </Field>
          <Button type="submit" className="w-full" disabled={formState.isSubmitting}>
            {formState.isSubmitting ? 'Sending…' : 'Send reset link'}
          </Button>
          <p className="text-center text-sm">
            <Link to="/login" className="text-primary-soft hover:underline">
              Back to sign in
            </Link>
          </p>
        </form>
      )}
    </AuthLayout>
  )
}

export function ResetPasswordPage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const navigate = useNavigate()
  const toast = useToast()
  const [error, setError] = useState<string | null>(token ? null : 'This reset link is incomplete. Request a new one.')
  const { register, handleSubmit, formState } = useForm<z.infer<typeof confirmable>>({ resolver: zodResolver(confirmable) })
  const onSubmit = handleSubmit(async ({ password }) => {
    setError(null)
    try {
      await api.post('/auth/password-reset/confirm', { token, new_password: password })
      toast.success('Password changed. Sign in with your new password.')
      void navigate('/login', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    }
  })
  return (
    <AuthLayout title="Choose a new password" subtitle="At least 12 characters. Avoid common or guessable passwords.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <FormError message={error} />
        <Field label="New password" error={formState.errors.password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('password')} />}
        </Field>
        <Field label="Confirm new password" error={formState.errors.confirm?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('confirm')} />}
        </Field>
        <Button type="submit" className="w-full" disabled={!token || formState.isSubmitting}>
          {formState.isSubmitting ? 'Saving…' : 'Set new password'}
        </Button>
      </form>
    </AuthLayout>
  )
}

const inviteSchema = z
  .object({ full_name: z.string().trim().min(1, 'Enter your name.').max(200), password: newPassword, confirm: z.string() })
  .refine((v) => v.password === v.confirm, { message: 'The passwords do not match.', path: ['confirm'] })

export function AcceptInvitePage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const navigate = useNavigate()
  const { acceptSession } = useAuth()
  const [error, setError] = useState<string | null>(token ? null : 'This invitation link is incomplete. Ask your administrator for a new one.')
  const { register, handleSubmit, formState } = useForm<z.infer<typeof inviteSchema>>({ resolver: zodResolver(inviteSchema) })
  const onSubmit = handleSubmit(async ({ full_name, password }) => {
    setError(null)
    try {
      const session = await api.post<TokenResponse>('/auth/invitations/accept', { token, full_name, password })
      acceptSession(session)
      void navigate(homeFor(session.user.permissions), { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    }
  })
  return (
    <AuthLayout title="Activate your account" subtitle="Confirm your name and choose a password.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <FormError message={error} />
        <Field label="Full name" error={formState.errors.full_name?.message}>
          {(p) => <Input {...p} autoComplete="name" {...register('full_name')} />}
        </Field>
        <Field label="Password" error={formState.errors.password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('password')} />}
        </Field>
        <Field label="Confirm password" error={formState.errors.confirm?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('confirm')} />}
        </Field>
        <Button type="submit" className="w-full" disabled={!token || formState.isSubmitting}>
          {formState.isSubmitting ? 'Activating…' : 'Activate account'}
        </Button>
      </form>
    </AuthLayout>
  )
}
