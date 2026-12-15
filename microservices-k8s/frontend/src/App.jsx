import { useEffect, useState } from 'react'
import './App.css'

function App() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [token, setToken] = useState('')
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(false)
  const [profileLoading, setProfileLoading] = useState(false)
  const [error, setError] = useState('')

  async function handleLogin(event) {
    event.preventDefault()
    setLoading(true)
    setError('')

    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ email, password }),
      })

      const data = await response.json()

      if (!response.ok) {
        throw new Error(data.detail || 'Login failed')
      }

      setToken(data.access_token)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!token) return

    async function fetchProfile() {
      setProfileLoading(true)
      setError('')

      try {
        const response = await fetch('/api/auth/me', {
          headers: {
            Authorization: `Bearer ${token}`,
          },
        })

        const data = await response.json()

        if (!response.ok) {
          throw new Error(data.detail || 'Could not fetch profile')
        }

        setUser(data)
      } catch (err) {
        setError(err.message)
      } finally {
        setProfileLoading(false)
      }
    }

    fetchProfile()
  }, [token])

  function handleLogout() {
    setToken('')
    setUser(null)
    setEmail('')
    setPassword('')
    setError('')
  }

  if (token) {
    return (
      <main className="container">
        <section className="login-card dashboard-card">
          <h1>Microservices Dashboard</h1>
          <p className="success">Login successful!</p>

          {profileLoading && <p>Loading your profile...</p>}

          {user && (
            <div className="profile">
              <h2>Welcome, {user.full_name}</h2>

              <div className="profile-row">
                <span>Username</span>
                <strong>{user.username}</strong>
              </div>

              <div className="profile-row">
                <span>Email</span>
                <strong>{user.email}</strong>
              </div>

              <div className="profile-row">
                <span>Phone</span>
                <strong>{user.phone_number || 'Not provided'}</strong>
              </div>

              <div className="profile-row">
                <span>Account Status</span>
                <strong>{user.is_active ? 'Active' : 'Inactive'}</strong>
              </div>

              <div className="profile-row">
                <span>Email Verified</span>
                <strong>{user.is_email_verified ? 'Yes' : 'No'}</strong>
              </div>
            </div>
          )}

          {error && <p className="error">{error}</p>}

          <button onClick={handleLogout}>Logout</button>
        </section>
      </main>
    )
  }

  return (
    <main className="container">
      <section className="login-card">
        <h1>Microservices Platform</h1>
        <p className="subtitle">Sign in to access your dashboard</p>

        <form onSubmit={handleLogin}>
          <label htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            placeholder="Enter your email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />

          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            placeholder="Enter your password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />

          {error && <p className="error">{error}</p>}

          <button type="submit" disabled={loading}>
            {loading ? 'Signing in...' : 'Sign In'}
          </button>
        </form>
      </section>
    </main>
  )
}

export default App
