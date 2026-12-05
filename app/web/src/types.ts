export type Status = 'open' | 'confirmed' | 'corrected' | 'rejected'
export type Editable = 'Part name' | 'Part number' | 'Dimensions' | 'Length mm' | 'Qty'
export const EDITABLE: Editable[] = ['Part name', 'Part number', 'Dimensions', 'Length mm', 'Qty']

export interface ReviewEvent {
  id: string
  at: string
  by: string
  drawing: string
  pos: number
  action: 'confirm' | 'correct' | 'reject' | 'reopen' | 'note'
  changes: Partial<Record<Editable, string | number | null>>
  note: string
  read: Partial<Record<Editable, string | number | null>>
}

export interface RowState {
  status: Status
  values: Record<Editable, string | number | null>
  changed: Partial<Record<Editable, { read: string | number | null; now: string | number | null }>>
  note: string
  by: string
  at: string
  history: ReviewEvent[]
}

export interface Row {
  Drawing: string
  Pos: number
  Assembly?: string | null
  'Part name': string
  'Part number'?: string | null
  Type: string
  Dimensions?: string | null
  'Length mm'?: number | string | null
  Working?: string | null
  'Length basis'?: string | null
  /** "total" on a cover strip or seal: Length mm is the total worked out from the listed profiles. */
  'Length kind'?: string | null
  Qty?: number | string | null
  'At least'?: number | string | null
  'Qty basis'?: string | null
  'Qty check'?: string | null
  Views?: string | null
  Check: 'confirmed' | 'review' | string
  'Check note'?: string | null
  Agreement?: string | null
  Confidence?: string | null
  Explanation?: string | null
  '3D model'?: string
  state: RowState
}

/** What a person fills in for a part the reader missed. */
export type AddedField = Editable | 'Type'
export const ADDED_FIELDS: AddedField[] = ['Part name', 'Part number', 'Type', 'Dimensions', 'Length mm', 'Qty']
/** The kinds of part to choose from, as the server accepts them. */
export const PART_TYPES = ['profile', 'cover_profile', 'panel', 'seal', 'cap', 'foot', 'connector', 'fastener', 'hinge', 'handle', 'other']

/** Where a person clicked on the sheet, in page points. */
export interface Place {
  page: number
  x: number
  y: number
}

/** A part the reader missed, added by a person. Kept apart from the reading; `item` follows the reading's last item. */
export interface AddedPart {
  id: string
  item: number
  values: Record<AddedField, string | number | null>
  place: Place | null
  at: string
  by: string
  edited?: { at: string; by: string } | null
}

/** The add-a-part form while it is open. `id` is set when an added part is being changed. */
export interface PartDraft {
  id: string | null
  values: Record<AddedField, string>
  place: Place | null
  picking: boolean
  tried: boolean
}

export interface Note {
  Pages: string
  Note: string
  'In English': string
  About: string
}

export interface Drawing {
  index: number
  name: string
  run: string
  newer_run: string
  hash: string
  read_by: string
  method: string
  structure: string
  model_note: string
  scale: string
  open_questions: string[]
  notes: Note[]
  rows: Row[]
  /** Parts a person added by hand, after the reading's rows. */
  added: AddedPart[]
  rejected_by_validator: Row[]
  unconfirmed?: { 'Length mm': number | string; Dimensions: string; 'Length basis': string; Working: string; Views: string }[]
  pdf: string
  pdf_matched_by: string
  key: string
  geometry: { status: string; error?: string }
}

export interface Progress {
  rows: number
  open: number
  confirmed: number
  corrected: number
  rejected: number
}

export interface Review {
  id: string
  title: string
  source: string
  created: string
  updated: string
  drawings: Drawing[]
  events: ReviewEvent[]
  progress: Progress
}

export interface Mark {
  kind: 'piece' | 'dimension' | 'label' | 'leader'
  box: [number, number, number, number]
  label: string
  group: number
}

export interface RowGeometry {
  marks: Mark[]
  caption: string[]
  plain?: string[]
  focus: [number, number, number, number] | null
  page: number
}

export interface Geometry {
  status: string
  error?: string
  pages: { width: number; height: number }[]
  rows: Record<string, RowGeometry>
  overview: { pos: number; kind: 'piece' | 'label'; box: [number, number, number, number] }[]
  views?: Record<string, string>
  message: string
}

export interface Source {
  path: string
  name: string
  drawings: number
  exists: boolean
  updated: string | null
}

export interface SourceDrawing {
  name: string
  run: string
  hash: string
  rows: number
  review: number
  confirmed: number
  read_by: string
}

export interface ReviewSummary {
  id: string
  title: string
  source: string
  created: string
  updated: string
  drawings: number
  decided: number
  events: number
  rows: number | null
}

export interface AppStatus {
  version: string
  api_key_set: boolean
  user: string
  data_dir: string
  built: boolean
}

export interface Upload {
  id: string
  name: string
  pages: number
  size_kb: number
  hash: string
  already_read: { source: string; drawing: string; run: string }[]
  api_key_set: boolean
  agent_available?: boolean
}

export interface Job {
  id: string
  kind: string
  status: 'running' | 'done' | 'failed'
  log: string[]
  started?: string
  result: any
  error: string
}
