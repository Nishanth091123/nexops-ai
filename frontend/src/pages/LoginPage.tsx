import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { Link, Navigate, useLocation } from 'react-router'
import { useAuth } from '../lib/auth'
import { homeFor } from '../lib/routes'
import { errorMessage } from '../lib/toast'
import { Button } from '../components/ui/Button'
import { Field, Input } from '../components/ui/Field'
import { AuthLayout, FormError } from './AuthLayout'

const schema = z.object({
  email: z.email('Enter a valid email address.'),
  password: z.string().min(1, 'Enter your password.').max(128),
})
type Values = z.infer<typeof schema>

export function LoginPage() {
  const { user, login } = useAuth()
  const location = useLocation()
  const [error, setError] = useState<string | null>(null)
  const { register, handleSubmit, formState } = useForm<Values>({ resolver: zodResolver(schema) })

  const from = (location.state as { from?: string } | null)?.from
  // Covers both an already signed-in visitor and the re-render right after a successful sign-in.
  if (user) return <Navigate to={from ?? homeFor(user.permissions)} replace />

  const onSubmit = handleSubmit(async (values) => {
    setError(null)
    try {
      await login(values.email, values.password)
    } catch (err) {
      setError(errorMessage(err))
    }
  })

  return (
    <AuthLayout title="Sign in" subtitle="Use your work email to access PraganyaDesk AI.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <FormError message={error} />
        <Field label="Work email" error={formState.errors.email?.message}>
          {(p) => <Input {...p} type="email" autoComplete="username" {...register('email')} />}
        </Field>
        <Field label="Password" error={formState.errors.password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="current-password" {...register('password')} />}
        </Field>
        <Button type="submit" className="w-full" size="lg" disabled={formState.isSubmitting}>
          {formState.isSubmitting ? 'Signing in…' : 'Sign in'}
        </Button>
        <p className="text-center text-sm">
          <Link to="/forgot-password" className="text-primary-soft hover:underline">
            Forgot your password?
          </Link>
        </p>
      </form>
    </AuthLayout>
  )
}
