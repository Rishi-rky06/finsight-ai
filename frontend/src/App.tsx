import { Link, Route, Routes } from 'react-router'
import { Ask } from './screens/Ask'
import { Company } from './screens/Company'
import { Report } from './screens/Report'
import { Run } from './screens/Run'
import { Warnings } from './screens/Warnings'

export default function App() {
  return (
    <>
      <header className="border-b border-line bg-card">
        <nav className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3">
          <Link to="/" className="font-semibold">FinSight AI</Link>
          <div className="flex gap-5 text-sm text-accent underline"><Link to="/warnings">Warnings</Link><Link to="/">New question</Link></div>
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-5 py-8">
        <Routes>
          <Route path="/" element={<Ask />} />
          <Route path="/warnings" element={<Warnings />} />
          <Route path="/company/:id" element={<Company />} />
          <Route path="/run/:id" element={<Run />} />
          <Route path="/report/:id" element={<Report />} />
          <Route path="*" element={<p>This page does not exist.</p>} />
        </Routes>
      </main>
    </>
  )
}
