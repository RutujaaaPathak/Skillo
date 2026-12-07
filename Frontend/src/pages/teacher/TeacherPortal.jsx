import { useCallback, useMemo, lazy, Suspense } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

const TeacherDashboard = lazy(() => import('./Dashboard/TeacherDashboard.jsx'))
const TeacherProfile = lazy(() => import('./Profile/TeacherProfile.jsx'))
const TeacherSettings = lazy(() => import('./Settings/TeacherSettings.jsx'))
const AnswerEvaluation = lazy(() => import('./Evaluation/AnswerEvaluation.jsx'))
const Reports = lazy(() => import('./Evaluation/Reports.jsx'))
const Results = lazy(() => import('./Evaluation/Results.jsx'))
const CreateExam = lazy(() => import('./ExamManagement/CreateExam.jsx'))
const ExamScheduling = lazy(() => import('./ExamManagement/ExamScheduling.jsx'))
const AssignStudents = lazy(() => import('./ExamManagement/AssignStudents.jsx'))
const TeacherClasses = lazy(() => import('./Classes/TeacherClasses.jsx'))
const ManageClass = lazy(() => import('./Classes/ManageClass.jsx'))
const QuestionBankManagement = lazy(() => import('./ExamManagement/QuestionBankManagement.jsx'))
const SyllabusMapping = lazy(() => import('./ExamManagement/SyllabusMapping.jsx'))
const StudentIntelligenceProfileViewer = lazy(() => import('./Intelligence/StudentIntelligenceProfileViewer.jsx'))
const LiveExamControlRoom = lazy(() => import('./Monitoring/LiveExamControlRoom.jsx'))
const StudentMonitoring = lazy(() => import('./Monitoring/StudentMonitoring.jsx'))
const SuspiciousActivityAlerts = lazy(() => import('./Monitoring/SuspiciousActivityAlerts.jsx'))
const ExamSecurityDashboard = lazy(() => import('./Monitoring/ExamSecurityDashboard.jsx'))

// Every teacher screen has its own address, so refresh, the browser's back
// button and shared links work. Pages still call setPage(key, arg) and read
// pageRef.current[key] exactly as before; the arg now travels in the query.
const ROUTES = {
  dashboard: { path: 'dashboard', Component: TeacherDashboard },
  profile: { path: 'profile', Component: TeacherProfile },
  settings: { path: 'settings', Component: TeacherSettings },
  answerEvaluation: { path: 'evaluation', Component: AnswerEvaluation },
  reports: { path: 'reports', Component: Reports },
  results: { path: 'results', Component: Results },
  createExam: { path: 'exams/new', Component: CreateExam },
  editExam: { path: 'exams/edit', Component: CreateExam },
  scheduling: { path: 'exams/schedule', Component: ExamScheduling },
  assignStudents: { path: 'exams/assign', Component: AssignStudents },
  classes: { path: 'classes', Component: TeacherClasses },
  manageClass: { path: 'classes/manage', Component: ManageClass },
  questionBank: { path: 'questions', Component: QuestionBankManagement },
  syllabus: { path: 'syllabus', Component: SyllabusMapping },
  studentProfile: { path: 'students/intelligence', Component: StudentIntelligenceProfileViewer },
  liveRoom: { path: 'monitoring/live', Component: LiveExamControlRoom },
  monitoring: { path: 'monitoring/student', Component: StudentMonitoring },
  alerts: { path: 'monitoring/alerts', Component: SuspiciousActivityAlerts },
  securityDashboard: { path: 'monitoring/security', Component: ExamSecurityDashboard },
}

const PAGE_BY_PATH = Object.fromEntries(Object.entries(ROUTES).map(([key, r]) => [r.path, key]))

function toQuery(arg) {
  if (arg === undefined || arg === null) return ''
  const params = new URLSearchParams()
  if (typeof arg === 'object') {
    Object.entries(arg).forEach(([k, v]) => {
      if (v !== undefined && v !== null) params.set(k, String(v))
    })
  } else {
    params.set('id', String(arg))
  }
  const q = params.toString()
  return q ? `?${q}` : ''
}

const parseValue = (v) => (/^-?\d+$/.test(v) ? Number(v) : v)

function fromQuery(search) {
  const params = new URLSearchParams(search)
  const entries = [...params.entries()]
  if (entries.length === 0) return undefined
  if (entries.length === 1 && entries[0][0] === 'id') return parseValue(entries[0][1])
  return Object.fromEntries(entries.map(([k, v]) => [k, parseValue(v)]))
}

function LoadingFallback() {
  return (
    <div className="min-h-screen bg-background flex items-center justify-center" role="status">
      <div className="text-primary text-lg font-semibold">Loading...</div>
    </div>
  )
}

export default function TeacherPortal() {
  const location = useLocation()
  const navigate = useNavigate()

  const subPath = location.pathname.replace(/^\/teacher\/?/, '').replace(/\/$/, '')
  const page = PAGE_BY_PATH[subPath] || 'dashboard'

  // A fresh holder per navigation, filled from the URL, so a page reading
  // pageRef.current on mount always sees the arguments it was opened with.
  const pageRef = useMemo(() => {
    const arg = fromQuery(location.search)
    return { current: arg === undefined ? {} : { [page]: arg } }
  }, [location.key, location.search, page]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleSetPage = useCallback((p, ...args) => {
    const route = ROUTES[p] || ROUTES.dashboard
    // Some pages set pageRef.current themselves and then call setPage(key).
    const arg = args.length > 0 ? args[0] : pageRef.current?.[p]
    navigate(`/teacher/${route.path}${toQuery(arg)}`)
  }, [navigate, pageRef])

  const { Component } = ROUTES[page]
  return (
    <Suspense fallback={<LoadingFallback />}>
      <Component key={location.key} page={page} setPage={handleSetPage} pageRef={pageRef} />
    </Suspense>
  )
}
