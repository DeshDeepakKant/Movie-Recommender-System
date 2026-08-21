import { onTestFinished, vi } from 'vitest'

const ALL_TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']

/** Stands in for the browser's MediaRecorder, which jsdom does not have. */
export class FakeMediaRecorder {
  static supported = new Set(ALL_TYPES)
  static all: FakeMediaRecorder[] = []

  state: RecordingState = 'inactive'
  ondataavailable: ((event: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  readonly stream: MediaStream
  readonly mimeType: string

  constructor(stream: MediaStream, options: MediaRecorderOptions = {}) {
    this.stream = stream
    this.mimeType = options.mimeType ?? ''
    FakeMediaRecorder.all.push(this)
  }

  /** `supported` plays a browser that can record only in some formats. */
  static install(supported: string[] = ALL_TYPES): void {
    FakeMediaRecorder.all = []
    FakeMediaRecorder.supported = new Set(supported)
    vi.stubGlobal('MediaRecorder', FakeMediaRecorder)
  }

  static isTypeSupported(type: string): boolean {
    return FakeMediaRecorder.supported.has(type)
  }

  static get latest(): FakeMediaRecorder {
    const recorder = FakeMediaRecorder.all.at(-1)
    if (!recorder) throw new Error('Nothing was recorded')
    return recorder
  }

  start(): void {
    this.state = 'recording'
  }

  stop(): void {
    if (this.state === 'inactive') return
    this.state = 'inactive'
    // Like a real recorder, the data and the stop event come after stop() has returned
    queueMicrotask(() => {
      this.ondataavailable?.({ data: new Blob(['fake audio'], { type: this.mimeType }) })
      this.onstop?.()
    })
  }
}

/**
 * Gives the page a microphone, or refuses it with the error passed. jsdom has no
 * `navigator.mediaDevices`, so it is added for this test only.
 */
export function stubMicrophone(refusal?: DOMException) {
  const track = { kind: 'audio', stop: vi.fn() }
  const stream = { getTracks: () => [track] } as unknown as MediaStream
  const getUserMedia = vi.fn(() => (refusal ? Promise.reject(refusal) : Promise.resolve(stream)))
  Object.defineProperty(navigator, 'mediaDevices', { value: { getUserMedia }, configurable: true })
  onTestFinished(() => {
    Reflect.deleteProperty(navigator, 'mediaDevices')
  })
  return { getUserMedia, track }
}

/** jsdom cannot play audio or make object URLs for it. Records what would have played. */
export function stubPlayback() {
  const played: HTMLMediaElement[] = []
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(function (this: HTMLMediaElement) {
    played.push(this)
    return Promise.resolve()
  })
  const pause = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined)
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:speech')
  const revokeObjectURL = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
  return { played, pause, revokeObjectURL }
}
