import type {
  Interview,
  InterviewDetail,
  Project,
  Repo,
  Report,
  Resume,
  ReviewerInterview,
  Score,
  Turn,
  User,
} from '../api/types'
import type { QuestionMessage } from '../api/ws'

export const aUser = (overrides: Partial<User> = {}): User => ({
  id: 'user-1',
  email: 'asha@example.com',
  role: 'candidate',
  git_emails: [],
  ...overrides,
})

export const aRepo = (overrides: Partial<Repo> = {}): Repo => ({
  id: 'repo-1',
  project_id: 'project-1',
  url: 'https://github.com/asha/queue',
  commit_sha: 'abc1234def',
  status: 'done',
  stage: null,
  error: null,
  stats: { files_parsed: 42, authored_share: 0.83 },
  summary: 'A job queue with retries.',
  signals: [],
  ...overrides,
})

export const aProject = (overrides: Partial<Project> = {}): Project => ({
  id: 'project-1',
  name: 'Job queue',
  description: 'Runs background jobs',
  stack: ['Python', 'Redis'],
  confirmed: true,
  claims: [],
  repo: aRepo(),
  ...overrides,
})

export const aResume = (overrides: Partial<Resume> = {}): Resume => ({
  id: 'resume-1',
  filename: 'asha.pdf',
  status: 'parsed',
  error: null,
  skills: ['Python'],
  created_at: '2026-07-10T14:00:00Z',
  ...overrides,
})

export const anInterview = (overrides: Partial<Interview> = {}): Interview => ({
  id: 'interview-1',
  mode: 'interview',
  status: 'active',
  error: null,
  time_limit_s: 1800,
  time_left_s: 1500,
  project_names: ['Job queue'],
  topics_covered: 0,
  topics_total: 4,
  started_at: '2026-07-10T14:00:00Z',
  ended_at: null,
  created_at: '2026-07-10T14:00:00Z',
  ...overrides,
})

export const anInterviewDetail = (overrides: Partial<InterviewDetail> = {}): InterviewDetail => ({
  ...anInterview(),
  turns: [],
  ...overrides,
})

export const aTurn = (overrides: Partial<Turn> = {}): Turn => ({
  id: 'turn-1',
  idx: 0,
  role: 'interviewer',
  text: 'Why does the worker retry?',
  topic: 'Retries',
  difficulty: 'L1',
  citations: [{ path: 'worker/retry.py', start_line: 10, end_line: 24 }],
  spoken: false,
  stt_confidence: null,
  ...overrides,
})

export const aQuestion = (overrides: Partial<QuestionMessage> = {}): QuestionMessage => ({
  type: 'question',
  turn_id: 'turn-1',
  text: 'Why does the worker retry?',
  citations: [{ path: 'worker/retry.py', start_line: 10, end_line: 24 }],
  topic: 'Retries',
  difficulty: 'L2',
  ...overrides,
})

export const aScore = (overrides: Partial<Score> = {}): Score => ({
  id: 'score-1',
  dimension: 'code_understanding',
  score: 3,
  confidence: 0.8,
  quote: 'it backs off exponentially',
  turn_id: 'turn-2',
  code_ref: 'worker/retry.py:10-24',
  rationale: 'Explained the retry loop precisely.',
  flagged: false,
  human: null,
  ...overrides,
})

/** What a reviewer receives. Use `asCandidateSees` for the limited version. */
export const aReport = (overrides: Partial<Report> = {}): Report => ({
  id: 'report-1',
  interview_id: 'interview-1',
  mode: 'interview',
  summary: 'Knows the retry logic well.',
  scores: [aScore()],
  recommendation: 'mixed',
  signals: [
    { kind: 'history', title: 'One large first commit', explanation: '90% arrived at once.' },
  ],
  decision: null,
  decided_by: null,
  stt_used: false,
  models: { strong: 'gemini-test' },
  prompt_versions: { rubric_score: 2 },
  ...overrides,
})

export const asCandidateSees = (report: Report): Report => ({
  ...report,
  recommendation: null,
  signals: null,
  decision: null,
  decided_by: null,
  models: null,
  prompt_versions: null,
  scores: report.scores.map((score) => ({ ...score, human: null })),
})

export const aReviewerInterview = (
  overrides: Partial<ReviewerInterview> = {},
): ReviewerInterview => ({
  id: 'interview-1',
  candidate_email: 'asha@example.com',
  mode: 'interview',
  status: 'done',
  project_names: ['Job queue'],
  recommendation: 'mixed',
  decision: null,
  created_at: '2026-07-10T14:00:00Z',
  ...overrides,
})
