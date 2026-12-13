import { Link } from 'react-router'

export function NotFoundPage() {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 py-24 text-center">
      <p className="font-mono text-sm text-text-muted">404</p>
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="text-sm text-text-muted">The page you asked for does not exist, or you do not have access to it.</p>
      <Link to="/" className="inline-flex h-9 items-center rounded-control bg-primary px-4 text-sm font-medium text-white hover:bg-primary-strong">
        Go to your home page
      </Link>
    </div>
  )
}
