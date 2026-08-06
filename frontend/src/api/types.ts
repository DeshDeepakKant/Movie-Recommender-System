import type { components } from './schema'

type Schemas = components['schemas']

export type Config = Schemas['ConfigOut']
export type User = Schemas['UserOut']
export type Role = Schemas['Role']
export type Tokens = Schemas['TokensOut']
export type CodeRef = Schemas['CodeRef']
export type Signal = Schemas['SignalOut']
export type Claim = Schemas['ClaimOut']
export type Repo = Schemas['RepoOut']
export type Project = Schemas['ProjectOut']
export type Resume = Schemas['ResumeOut']
export type Interview = Schemas['InterviewOut']
export type InterviewDetail = Schemas['InterviewDetailOut']
export type InterviewCreate = Schemas['InterviewCreateIn']
export type InterviewMode = Interview['mode']
export type InterviewStatus = Interview['status']
export type Turn = Schemas['TurnOut']
export type Difficulty = NonNullable<Turn['difficulty']>
export type Report = Schemas['ReportOut']
export type Score = Schemas['ScoreOut']
export type ScoreOverride = Schemas['ScoreOverrideIn']
export type Dimension = Score['dimension']
export type Recommendation = NonNullable<Report['recommendation']>
export type Decision = NonNullable<Report['decision']>
export type ReviewerInterview = Schemas['ReviewerInterviewOut']
