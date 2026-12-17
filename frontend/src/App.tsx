import { Outlet, Route, Routes } from 'react-router-dom'
import Gate from './components/Gate'
import InstallPrompt from './components/InstallPrompt'
import Layout from './components/Layout'
import Admin from './pages/Admin'
import AiOcr from './pages/AiOcr'
import Dashboard from './pages/Dashboard'
import Exam from './pages/Exam'
import ExamBank from './pages/ExamBank'
import ExamBankQuality from './pages/ExamBankQuality'
import ExamBankReview from './pages/ExamBankReview'
import ExamBankStats from './pages/ExamBankStats'
import Knowledge from './pages/Knowledge'
import Materials from './pages/Materials'
import Mistakes from './pages/Mistakes'
import Plan from './pages/Plan'
import Practice from './pages/Practice'
import Questions from './pages/Questions'
import Reading from './pages/Reading'
import Review from './pages/Review'
import Settings from './pages/Settings'
import Stats from './pages/Stats'
import Vocab from './pages/Vocab'
import VocabMistakes from './pages/VocabMistakes'
import VocabStats from './pages/VocabStats'
import VocabStudy from './pages/VocabStudy'

/** 受账号门禁保护的业务外壳：未登录时只渲染登录/注册卡片，不挂载任何业务页面。 */
function GatedShell() {
  return (
    <Gate>
      <Outlet />
      <InstallPrompt />
    </Gate>
  )
}

export default function App() {
  return (
    <Routes>
      {/* 管理后台独立于业务门禁，只认管理员账号（见 pages/Admin.tsx） */}
      <Route path="admin" element={<Admin />} />
      <Route element={<GatedShell />}>
        <Route element={<Layout />}>
          <Route index element={<Dashboard />} />
          <Route path="plan" element={<Plan />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="questions" element={<Questions />} />
          <Route path="ai/ocr" element={<AiOcr />} />
          <Route path="practice" element={<Practice />} />
          <Route path="exam" element={<Exam />} />
          <Route path="mistakes" element={<Mistakes />} />
          <Route path="vocab" element={<Vocab />} />
          <Route path="vocab/study" element={<VocabStudy />} />
          <Route path="vocab/mistakes" element={<VocabMistakes />} />
          <Route path="vocab/stats" element={<VocabStats />} />
          <Route path="vocab/reading" element={<Reading />} />
          <Route path="review" element={<Review />} />
          <Route path="materials" element={<Materials />} />
          <Route path="exam-bank" element={<ExamBank />} />
          <Route path="exam-bank/papers/:id/review" element={<ExamBankReview />} />
          <Route path="exam-bank/quality" element={<ExamBankQuality />} />
          <Route path="exam-bank/stats" element={<ExamBankStats />} />
          <Route path="stats" element={<Stats />} />
          <Route path="settings" element={<Settings />} />
        </Route>
      </Route>
    </Routes>
  )
}
