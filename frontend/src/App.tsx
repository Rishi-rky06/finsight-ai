import { Link, Route, Routes } from 'react-router'
import { Ask } from './screens/Ask'
import { Report } from './screens/Report'
import { Run } from './screens/Run'

export default function App() {
  return (
    <>
      <header className="border-b border-line bg-card">
        <nav className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3">
          <Link to="/" className="font-semibold">FinSight AI</Link>
          <Link to="/" className="text-sm text-accent underline">New question</Link>
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-5 py-8">
        <Routes>
          <Route path="/" element={<Ask />} />
          <Route path="/run/:id" element={<Run />} />
          <Route path="/report/:id" element={<Report />} />
          <Route path="*" element={<p>This page does not exist.</p>} />
        </Routes>
      </main>
    </>
  )
}
