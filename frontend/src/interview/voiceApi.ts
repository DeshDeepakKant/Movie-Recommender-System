import { api } from '../api/client'
import { networkError, toApiError } from '../api/errors'
import type { components, paths } from '../api/schema'
import { endSession, getAccessToken } from '../api/session'

const SYNTHESIZE = '/api/v1/voice/synthesize' satisfies keyof paths
type SynthesizeIn = components['schemas']['SynthesizeIn']

/** The server reads at most this much aloud. */
export const MAX_SPOKEN_CHARS = 2000

export function transcribe(audio: Blob, mimeType: string) {
  const subtype = /^audio\/(\w+)/.exec(mimeType)?.[1] ?? 'audio'
  const body = new FormData()
  // The server goes by the part's content type, which comes from the file's type
  body.append('audio', new File([audio], `answer.${subtype}`, { type: mimeType }))
  return api('post', '/api/v1/voice/transcribe', { body })
}

/**
 * The text as speech. The reply is audio, which `api` cannot read, so this sends the request
 * itself, refreshing the access token once if it was rejected, as `api` does.
 */
export async function synthesize(text: string, signal: AbortSignal): Promise<Blob> {
  const body: SynthesizeIn = { text: text.slice(0, MAX_SPOKEN_CHARS) }
  const send = async (token: string) => {
    try {
      return await fetch(SYNTHESIZE, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(body),
        signal,
      })
    } catch (error) {
      if (signal.aborted) throw error
      throw networkError()
    }
  }
  const token = await getAccessToken()
  let response = await send(token)
  if (response.status === 401) {
    response = await send(await getAccessToken(token))
    if (response.status === 401) endSession('expired')
  }
  if (!response.ok) throw await toApiError(response)
  return response.blob()
}
