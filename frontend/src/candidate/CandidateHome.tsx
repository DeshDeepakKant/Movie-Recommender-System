import { PageHeader, Section } from '../components/Section'
import { DeleteData } from './DeleteData'
import { GitEmails } from './GitEmails'
import { InterviewList } from './InterviewList'
import { ProjectList } from './ProjectList'
import { ResumeUpload } from './ResumeUpload'
import { StartInterview } from './StartInterview'

export function CandidateHome() {
  return (
    <>
      <PageHeader title="Your projects and interviews" documentTitle="My projects">
        <p className="mt-3 max-w-prose text-lg text-muted">
          Link the code behind your projects, let it be read, then talk about it.
        </p>
      </PageHeader>
      <Section title="Resume" note="Optional. Projects and claims are read from it.">
        <ResumeUpload />
      </Section>
      <Section
        title="Your commit emails"
        note="Used to find which code you wrote, so you are asked about your own work. Never scored."
      >
        <GitEmails />
      </Section>
      <Section title="Projects" note="The code is read, never run.">
        <ProjectList />
      </Section>
      <Section title="Start an interview">
        <StartInterview />
      </Section>
      <Section title="Past interviews">
        <InterviewList />
      </Section>
      <Section title="Your data">
        <DeleteData />
      </Section>
    </>
  )
}
