import type { Decision, Dimension, Recommendation } from '../api/types'

/** Every dimension of the rubric, in the order the report shows them. */
export const DIMENSIONS: { key: Dimension; title: string; asks: string }[] = [
  {
    key: 'code_understanding',
    title: 'Code understanding',
    asks: 'Can they explain what the code does and how?',
  },
  {
    key: 'design_reasoning',
    title: 'Design reasoning',
    asks: 'Can they say why it is built this way?',
  },
  {
    key: 'tradeoffs_and_limitations',
    title: 'Trade-offs and limitations',
    asks: 'Do they know what it gives up and where it breaks?',
  },
  {
    key: 'debugging_and_testing',
    title: 'Debugging and testing',
    asks: 'Can they find faults and show that it works?',
  },
  {
    key: 'claim_substantiation',
    title: 'Backing up claims',
    asks: 'Do their answers support what the resume says?',
  },
]

export const RECOMMENDATION_LABELS: Record<Recommendation, string> = {
  strong: 'Strong',
  mixed: 'Mixed',
  weak: 'Weak',
  insufficient_evidence: 'Not enough evidence',
}

export const DECISIONS: { value: Decision; title: string; done: string }[] = [
  { value: 'advance', title: 'Advance', done: 'Advanced' },
  { value: 'hold', title: 'Hold', done: 'On hold' },
  { value: 'reject', title: 'Reject', done: 'Rejected' },
]

export const decisionLabel = (decision: Decision) =>
  DECISIONS.find(({ value }) => value === decision)?.done ?? decision
