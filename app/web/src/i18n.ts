/**
 * English and German for everything the page says. The English sentence is the key, so a missing entry
 * falls back to English instead of breaking. Values read from the drawings stay as they are.
 */
import { useSyncExternalStore } from 'react'

export type Lang = 'en' | 'de'

let lang: Lang = 'en'
try {
  const stored = localStorage.getItem('lang')
  if (stored === 'de' || stored === 'en') lang = stored
  else if (typeof navigator !== 'undefined' && (navigator.language || '').toLowerCase().startsWith('de')) lang = 'de'
} catch {
  /* storage blocked: English */
}

const listeners = new Set<() => void>()

export function getLang(): Lang {
  return lang
}

export function setLang(next: Lang): void {
  lang = next
  try {
    localStorage.setItem('lang', next)
  } catch {
    /* a convenience only */
  }
  listeners.forEach((f) => f())
}

export function useLang(): Lang {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb)
      return () => listeners.delete(cb)
    },
    () => lang,
  )
}

/** The sentence in the chosen language. `{n}`-style gaps are filled from `fill`. */
export function t(key: string, fill?: Record<string, string | number>): string {
  let out = lang === 'de' ? (DE[key] ?? key) : key.replace(/ \((legend)\)$/, '')
  if (fill) for (const [k, v] of Object.entries(fill)) out = out.split(`{${k}}`).join(String(v))
  return out
}

/** The reading's part types in German. A type not listed here is shown as the reading wrote it. */
const TYPES_DE: Record<string, string> = {
  profile: 'Profil',
  'cover profile': 'Abdeckprofil',
  cap: 'Abdeckkappe',
  'end cap': 'Endkappe',
  foot: 'Stellfuß',
  panel: 'Platte',
  plate: 'Platte',
  connector: 'Verbinder',
  'connector set': 'Verbindersatz',
  fastener: 'Befestigungselement',
  screw: 'Schraube',
  washer: 'Scheibe',
  hinge: 'Scharnier',
  handle: 'Griff',
  hardware: 'Beschlag',
  mounting: 'Befestigung',
  'bracket plate': 'Winkelplatte',
  'angle bracket set': 'Winkelsatz',
  other: 'Sonstiges',
  seal: 'Dichtung',
  unknown: 'unbekannt',
}

/** A part type in plain words: `cover_profile` reads "cover profile", and German has its own word for each. */
export function typeName(type: unknown): string {
  const plain = String(type ?? '').replace(/_/g, ' ').trim()
  return lang === 'de' ? (TYPES_DE[plain] ?? plain) : plain
}

/** What a drawing note is about (the topics of configs/default.yaml), in German. */
const TOPICS_DE: Record<string, string> = {
  'end caps': 'Abdeckkappen',
  sizes: 'Maße',
  '3D model': '3D-Modell',
  slots: 'Nuten',
  material: 'Werkstoff',
  quantity: 'Menge',
}

/** A note's topics ("end caps, material") in the app's language. A topic not listed stays as it was written. */
export function topicNames(about: unknown): string {
  const topics = String(about ?? '').split(',').map((x) => x.trim()).filter(Boolean)
  return topics.map((x) => (lang === 'de' ? (TOPICS_DE[x] ?? x) : x)).join(', ')
}

const DE: Record<string, string> = {
  // start page
  'Part lists from your drawings': 'Stücklisten aus Ihren Zeichnungen',
  'Open a part list, check it against the drawing, correct what is wrong, and export it to Excel. Rest the pointer on a row to see how its length and quantity were found. Every value comes from the drawing; what you change is kept apart, with your name and the time.':
    'Öffnen Sie eine Stückliste, prüfen Sie sie gegen die Zeichnung, korrigieren Sie Fehler und exportieren Sie sie nach Excel. Lassen Sie den Zeiger auf einer Zeile ruhen, um zu sehen, wie Länge und Menge gefunden wurden. Jeder Wert stammt aus der Zeichnung; was Sie ändern, wird getrennt gespeichert, mit Ihrem Namen und der Zeit.',
  'Open results': 'Ergebnisse öffnen',
  'Continue a review': 'Prüfung fortsetzen',
  'Read a new drawing': 'Neue Zeichnung lesen',
  'Your reviews appear here, so you can come back to them at any time.': 'Ihre Prüfungen erscheinen hier, damit Sie jederzeit zurückkehren können.',
  '{n} drawings': '{n} Zeichnungen',
  '1 drawing': '1 Zeichnung',
  'rows checked': 'Zeilen geprüft',
  'of': 'von',
  'rows': 'Zeilen',
  'to check': 'zu prüfen',
  'Loading drawings…': 'Zeichnungen werden geladen…',
  'No readings in this folder yet.': 'Noch keine Lesungen in diesem Ordner.',
  'drawings chosen': 'Zeichnungen gewählt',
  'All': 'Alle',
  'None': 'Keine',
  'Start review of {n} drawing(s)': 'Prüfung von {n} Zeichnung(en) starten',
  'Close': 'Schließen',
  'Add': 'Hinzufügen',
  'Another results folder, e.g. D:\\drawings\\results': 'Ein weiterer Ergebnisordner, z. B. D:\\Zeichnungen\\results',
  'Path of another results folder': 'Pfad eines weiteren Ergebnisordners',
  'Your name goes with every decision you make': 'Ihr Name steht an jeder Ihrer Entscheidungen',
  'Your name': 'Ihr Name',
  'Decisions will be signed "{name}"': 'Entscheidungen werden mit „{name}“ gezeichnet',
  rules: 'Regeln',
  agent: 'Agent',

  // read a new drawing
  'Drop a PDF drawing here': 'PDF-Zeichnung hier ablegen',
  'or click to choose one': 'oder klicken und eine wählen',
  'It is read with the company rules on this computer. Nothing leaves it.': 'Sie wird mit den Firmenregeln auf diesem Rechner gelesen. Nichts verlässt ihn.',
  'Choose a PDF file': 'Bitte eine PDF-Datei wählen',
  'Choose another': 'Andere wählen',
  Pages: 'Seiten',
  'Profile drawing': 'Profilzeichnung',
  'checking…': 'wird geprüft…',
  'yes, because': 'ja, denn',
  'no, because': 'nein, denn',
  'Already read.': 'Bereits gelesen.',
  'This exact file was read before': 'Genau diese Datei wurde schon gelesen',
  'in this app': 'in dieser App',
  'Open that part list': 'Diese Stückliste öffnen',
  'This drawing doesn\u2019t look like an aluminium profile structure, which is what the rules read. You can still try.':
    'Diese Zeichnung sieht nicht nach einer Aluminiumprofil-Konstruktion aus, und nur die liest das Regelwerk. Sie können es trotzdem versuchen.',
  'Read with the company rules': 'Mit den Firmenregeln lesen',
  'Read it again with the rules': 'Noch einmal mit den Regeln lesen',
  'Reading with the company rules on this computer. This takes about half a minute.': 'Die Firmenregeln lesen die Zeichnung auf diesem Rechner. Das dauert etwa eine halbe Minute.',
  '{n} part(s) found': '{n} Teil(e) gefunden',
  ', {n} of them fully printed on the drawing': ', davon {n} vollständig auf der Zeichnung gedruckt',
  'The rules found little on this drawing. Use the API for better reasoning.': 'Die Regeln haben auf dieser Zeichnung wenig gefunden. Nutzen Sie die API für besseres Verständnis.',
  'Open the part list': 'Stückliste öffnen',
  'Use the API for better reasoning…': 'API für besseres Verständnis nutzen…',
  'Better reasoning with the API needs {key} to be set.': 'Besseres Lesen mit der API braucht die Variable {key}.',
  'Read with the API?': 'Mit der API lesen?',
  '{name} is sent to the Anthropic API and read there. Make sure this drawing may be sent (ISO 16016).':
    '{name} wird an die Anthropic-API gesendet und dort gelesen. Stellen Sie sicher, dass diese Zeichnung gesendet werden darf (ISO 16016).',
  'The reading is kept, so the same file is never sent twice.': 'Die Lesung wird gespeichert; dieselbe Datei wird nie zweimal gesendet.',
  'Send and read': 'Senden und lesen',
  Cancel: 'Abbrechen',
  'The API is reading the drawing. This takes a few minutes; you can keep working.': 'Die API liest die Zeichnung. Das dauert ein paar Minuten; Sie können weiterarbeiten.',
  'Done.': 'Fertig.',
  'The API has read the drawing. Opening it.': 'Die API hat die Zeichnung gelesen. Sie wird geöffnet.',

  // review page
  'Export to Excel': 'Nach Excel exportieren',
  checked: 'geprüft',
  'Name of this review': 'Name dieser Prüfung',
  'Keyboard shortcuts': 'Tastaturkürzel',
  Keyboard: 'Tastatur',
  'Light view': 'Helle Ansicht',
  'Dark view': 'Dunkle Ansicht',
  'To check': 'Zu prüfen',
  'Looks right': 'Sieht richtig aus',
  Done: 'Erledigt',
  Rejected: 'Verworfen',
  'Rows the pipeline was not sure of': 'Zeilen, bei denen das System unsicher war',
  'Rows the pipeline confirmed from the drawing; they only need your OK': 'Zeilen, die das System aus der Zeichnung bestätigt hat; sie brauchen nur Ihr OK',
  'Rows you confirmed or corrected': 'Zeilen, die Sie bestätigt oder korrigiert haben',
  'Rows you rejected': 'Zeilen, die Sie verworfen haben',
  'Every row': 'Jede Zeile',
  'The pipeline confirmed these from the drawing. Rest the pointer on a row to see how it was found.':
    'Das System hat diese Zeilen aus der Zeichnung bestätigt. Lassen Sie den Zeiger auf einer Zeile ruhen, um zu sehen, wie sie gefunden wurde.',
  'Confirm all {n}': 'Alle {n} bestätigen',
  'Confirmed {n} rows': '{n} Zeilen bestätigt',
  'confirmed with the rows the pipeline confirmed': 'zusammen mit den vom System bestätigten Zeilen bestätigt',
  'Search name, length, item…': 'Name, Länge, Position suchen…',
  'Search rows': 'Zeilen suchen',
  'Drawing notes': 'Hinweise der Zeichnung',
  'The drawing\u2019s notes as printed, and how it was read (I)': 'Die Hinweise der Zeichnung wie gedruckt, und wie sie gelesen wurde (I)',
  'Cross-check with the 3D model': 'Mit dem 3D-Modell abgleichen',
  'for every row: the drawing refers to one.': 'bei jeder Zeile: Die Zeichnung verweist auf eines.',
  'This drawing was read again.': 'Diese Zeichnung wurde neu gelesen.',
  'You are looking at the earlier reading.': 'Sie sehen die frühere Lesung.',
  'Open the new reading': 'Neue Lesung öffnen',
  'Nothing the pipeline was unsure of.': 'Nichts, wobei das System unsicher war.',
  'Nothing left here.': 'Hier ist nichts mehr offen.',
  'See the {n} rows that look right': 'Die {n} Zeilen ansehen, die richtig aussehen',
  'Next drawing': 'Nächste Zeichnung',
  'No rows match.': 'Keine Zeile passt.',
  'Every row of this drawing is decided.': 'Jede Zeile dieser Zeichnung ist entschieden.',
  '(no name)': '(ohne Namen)',
  'Previous drawing ([)': 'Vorige Zeichnung ([)',
  'Next drawing (])': 'Nächste Zeichnung (])',
  'refers to a 3D model': 'verweist auf ein 3D-Modell',
  'Drawings in this review': 'Zeichnungen dieser Prüfung',
  'Which rows': 'Welche Zeilen',
  'Part list': 'Stückliste',
  'Resize the part list': 'Stückliste breiter oder schmaler ziehen',
  'Opening the review…': 'Die Prüfung wird geöffnet…',
  'Start page': 'Startseite',
  'The drawing\u2019s PDF wasn\u2019t found.': 'Die PDF der Zeichnung wurde nicht gefunden.',
  'The app looks for the very file that was read in the drawing folders. You can still check the rows on the right.':
    'Die App sucht in den Zeichnungsordnern nach genau der gelesenen Datei. Die Zeilen rechts können Sie trotzdem prüfen.',
  'This drawing couldn\u2019t be placed on the sheet.': 'Diese Zeichnung konnte nicht auf dem Blatt verortet werden.',
  'Placing the rows on the drawing…': 'Die Zeilen werden auf der Zeichnung verortet…',
  'The first time a drawing is opened, its lines and text are read on this computer. This can take a minute; after that it opens at once.':
    'Beim ersten Öffnen werden Linien und Text der Zeichnung auf diesem Rechner gelesen. Das kann eine Minute dauern; danach öffnet sie sofort.',
  'confirmed, ': 'bestätigt, ',
  'corrected, ': 'korrigiert, ',
  'rejected, ': 'verworfen, ',
  'not checked': 'ungeprüft',

  // row card
  'To check (chip)': 'Zu prüfen',
  'Looks right (chip)': 'Sieht richtig aus',
  'Part no.': 'Teilenr.',
  Length: 'Länge',
  Quantity: 'Menge',
  Dimensions: 'Abmessungen',
  'Part name': 'Teilname',
  'Part number': 'Teilenummer',
  Confirm: 'Bestätigen',
  Correct: 'Korrigieren',
  Reject: 'Verwerfen',
  Change: 'Ändern',
  'Undo decision': 'Entscheidung zurücknehmen',
  'Back to not checked. The history is kept.': 'Zurück auf ungeprüft. Der Verlauf bleibt erhalten.',
  'As read': 'Wie gelesen',
  'Put back the values as read from the drawing': 'Die Werte wieder so setzen, wie sie aus der Zeichnung gelesen wurden',
  'Save and confirm': 'Speichern und bestätigen',
  'Confirm as is': 'Unverändert bestätigen',
  'Reject row': 'Zeile verwerfen',
  'Why is this row wrong?': 'Warum ist diese Zeile falsch?',
  'Note (optional)': 'Notiz (optional)',
  'e.g. not a separate piece: it is the gap between two arms': 'z. B. kein eigenes Teil: Es ist der Abstand zwischen zwei Armen',
  'e.g. checked against the section': 'z. B. gegen den Schnitt geprüft',
  Details: 'Details',
  Reading: 'Lesung',
  'Pipeline check': 'Prüfung des Systems',
  Marks: 'Markierungen',
  History: 'Verlauf',
  'As read from the drawing': 'Wie aus der Zeichnung gelesen',
  'a number': 'eine Zahl',
  'a whole number': 'eine ganze Zahl',
  'Enter {what}': 'Bitte {what} eingeben',
  confirmed: 'bestätigt',
  corrected: 'korrigiert',
  rejected: 'verworfen',
  reopened: 'wieder geöffnet',
  noted: 'notiert',
  'Confirmed item {n}': 'Position {n} bestätigt',
  'Corrected item {n}': 'Position {n} korrigiert',
  'Rejected item {n}': 'Position {n} verworfen',
  Undo: 'Rückgängig',
  undone: 'rückgängig gemacht',
  'restored the values as read': 'Werte wie gelesen wiederhergestellt',

  // status words
  'Not checked': 'Ungeprüft',
  Confirmed: 'Bestätigt',
  Corrected: 'Korrigiert',
  'To check: the pipeline was not sure': 'Zu prüfen: Das System war unsicher',
  'Looks right: the pipeline confirmed it': 'Sieht richtig aus: Das System hat es bestätigt',

  // how found animation
  'The piece': 'Das Teil',
  'This is the drawn profile, {len} mm long.': 'Das ist das gezeichnete Profil, {len} mm lang.',
  'Printed dimension': 'Gedrucktes Maß',
  'Printed dimensions': 'Gedruckte Maße',
  'Printed on the drawing: {v} mm': 'Auf der Zeichnung gedruckt: {v} mm',
  'The length is put together from the printed dimensions:': 'Die Länge wird aus den gedruckten Maßen zusammengesetzt:',
  'printed on the drawing': 'auf der Zeichnung gedruckt',
  'printed in the part name': 'im Teilnamen gedruckt',
  'worked out from the printed dimensions': 'aus den gedruckten Maßen berechnet',
  'partly measured from the drawing': 'teils aus der Zeichnung gemessen',
  'measured on the drawing, not printed': 'in der Zeichnung gemessen, nicht gedruckt',
  'Measured on the drawing, not printed': 'In der Zeichnung gemessen, nicht gedruckt',
  'The total length is worked out from the listed profiles, not printed. Check it before ordering.': 'Die Gesamtlänge ist aus den aufgelisteten Profilen berechnet, nicht gedruckt. Bitte vor der Bestellung prüfen.',
  'The reading gave a total length that does not add up from the listed profiles, so it is not shown.': 'Die Lesung nannte eine Gesamtlänge, die sich nicht aus den aufgelisteten Profilen ergibt. Sie wird deshalb nicht gezeigt.',
  'total, worked out from the listed profiles': 'gesamt, aus den aufgelisteten Profilen berechnet',
  'Worked out from the listed profiles, not printed': 'Aus den aufgelisteten Profilen berechnet, nicht gedruckt',
  'Total length': 'Gesamtlänge',
  '1 earlier review': '1 frühere Prüfung',
  '{n} earlier reviews': '{n} frühere Prüfungen',
  'Earlier review': 'Frühere Prüfung',
  'in total': 'gesamt',
  'Cut to length, so there is no count. Order the total length.': 'Wird auf Länge geschnitten, daher keine Stückzahl. Die Gesamtlänge bestellen.',
  'The length is measured on the drawing, not printed. Check it before ordering.': 'Die Länge ist in der Zeichnung gemessen, nicht gedruckt. Bitte vor der Bestellung prüfen.',
  'matched to a printed value': 'einem gedruckten Wert zugeordnet',
  'not found on the sheet': 'auf dem Blatt nicht gefunden',
  'as read': 'wie gelesen',
  'No length was found on the drawing.': 'Auf der Zeichnung wurde keine Länge gefunden.',
  'Named on the drawing': 'Auf der Zeichnung benannt',
  'The label that names this part.': 'Die Beschriftung, die dieses Teil benennt.',
  'Where it points': 'Wohin sie zeigt',
  'The label points to the part here.': 'Die Beschriftung zeigt hier auf das Teil.',
  piece: 'Teil',
  pieces: 'Teile',
  'Not found on the drawing: enter it with Correct.': 'Auf der Zeichnung nicht gefunden: Tragen Sie sie über „Korrigieren“ ein.',
  'counted from the drawing': 'aus der Zeichnung gezählt',
  'not printed; counted from the drawing': 'nicht gedruckt; aus der Zeichnung gezählt',
  'counted: {how}': 'gezählt: {how}',
  'Drawn in {n} places on the sheet; one piece can show in several views.': 'An {n} Stellen auf dem Blatt gezeichnet; ein Teil kann in mehreren Ansichten erscheinen.',
  Replay: 'Nochmal',
  'Play again': 'Noch einmal abspielen',
  Steps: 'Schritte',
  'Finding this row on the sheet…': 'Diese Zeile wird auf dem Blatt gesucht…',
  'The drawing\u2019s PDF wasn\u2019t found, so it can\u2019t be shown.': 'Die PDF der Zeichnung wurde nicht gefunden, daher kann sie nicht gezeigt werden.',
  'Not marked on the drawing: the pipeline found no drawn piece or printed number for it.':
    'Nicht auf der Zeichnung markiert: Das System fand dafür kein gezeichnetes Teil und keine gedruckte Zahl.',
  'show on drawing': 'auf der Zeichnung zeigen',
  'Show this on the drawing': 'Das auf der Zeichnung zeigen',
  'Cut-out of the drawing for this row': 'Ausschnitt der Zeichnung für diese Zeile',
  'The whole sheet': 'Das ganze Blatt',

  // canvas
  'the piece': 'das Teil',
  'printed number / label': 'gedruckte Zahl / Beschriftung',
  'checked (legend)': 'geprüft',
  'Zoom in (+)': 'Vergrößern (+)',
  'Zoom out (−)': 'Verkleinern (−)',
  'Whole sheet (F)': 'Ganzes Blatt (F)',
  'Zoom to the selected row (Z)': 'Auf die gewählte Zeile zoomen (Z)',
  'Show every listed piece on the drawing (A). What has no box is not in the part list.':
    'Jedes gelistete Teil auf der Zeichnung zeigen (A). Was keinen Rahmen hat, steht nicht in der Stückliste.',
  'Pale drawing, so the marks stand out': 'Zeichnung blasser, damit die Markierungen hervortreten',
  'Sheet map: click to move there': 'Blattübersicht: Klicken, um dorthin zu springen',
  'Drawing. Drag to move, scroll to zoom, click a marked piece to select its row.':
    'Zeichnung. Ziehen verschiebt, Scrollen zoomt, Klick auf ein markiertes Teil wählt seine Zeile.',
  Item: 'Position',
  qty: 'Menge',

  // drawing info drawer
  'About this drawing': 'Über diese Zeichnung',
  '3D model.': '3D-Modell.',
  'The sheet says:': 'Auf dem Blatt steht:',
  'A newer reading of this drawing exists ({run}). This review stays on the reading it was opened at, so your decisions keep matching their rows. Start a new review to use the newer one.':
    'Es gibt eine neuere Lesung dieser Zeichnung ({run}). Diese Prüfung bleibt bei der Lesung, mit der sie geöffnet wurde, damit Ihre Entscheidungen zu ihren Zeilen passen. Für die neuere Lesung starten Sie eine neue Prüfung.',
  'Notes on the sheet ({n})': 'Hinweise auf dem Blatt ({n})',
  'No notes were found on this sheet.': 'Auf diesem Blatt wurden keine Hinweise gefunden.',
  'No English yet: the rules do not translate.': 'Noch keine Übersetzung: Die Regeln übersetzen nicht.',
  'page {p}': 'Seite {p}',
  'How it\u2019s built': 'Wie es aufgebaut ist',
  'Open questions ({n})': 'Offene Fragen ({n})',
  'Rejected by the validator ({n})': 'Vom Prüfschritt verworfen ({n})',
  'Values the reader proposed that the sheet doesn\u2019t support. They are not in the part list.':
    'Vorschläge der Lesung, die das Blatt nicht stützt. Sie stehen nicht in der Stückliste.',
  'Lengths the rules measured but could not name ({n})': 'Längen, die die Regeln gemessen, aber keinem Teil zuordnen konnten ({n})',
  'Possible pieces, not in the part list. If one is a real piece, it is missing from the list.':
    'Mögliche Teile, nicht in der Stückliste. Ist eines davon echt, fehlt es in der Liste.',
  'in {view}': 'in {view}',
  'Read by': 'Gelesen von',
  'the company rules, on this computer': 'den Firmenregeln, auf diesem Rechner',
  'a Claude Code agent': 'einem Claude-Code-Agenten',
  'the Anthropic API': 'der Anthropic-API',
  Method: 'Methode',
  Run: 'Lauf',
  Scale: 'Maßstab',
  'not found': 'nicht gefunden',
  '(matched by name only)': '(nur über den Namen zugeordnet)',

  // export dialog
  'Export the part list to Excel': 'Die Stückliste nach Excel exportieren',
  'not checked (n)': 'ungeprüft',
  '{n} row(s) are not checked yet. You can export now: those rows are filled amber, and the sheet says how many.':
    '{n} Zeile(n) sind noch ungeprüft. Sie können trotzdem exportieren: Diese Zeilen sind bernsteinfarben gefüllt, und das Blatt nennt ihre Zahl.',
  'Every row is checked.': 'Jede Zeile ist geprüft.',
  'One sheet per drawing with the columns Item, Part name, Part number, Type, Dimensions, Length mm and Quantity. Rejected rows are left out. A value you changed is filled teal, with the value as read in its comment.':
    'Ein Blatt je Zeichnung mit den Spalten Position, Teilname, Teilenummer, Typ, Abmessungen, Länge mm und Menge. Verworfene Zeilen bleiben weg. Ein von Ihnen geänderter Wert ist türkis gefüllt, mit dem gelesenen Wert im Kommentar.',
  'Download Excel': 'Excel herunterladen',

  // keyboard dialog
  'next row': 'nächste Zeile',
  'previous row': 'vorige Zeile',
  'next row not checked': 'nächste ungeprüfte Zeile',
  'confirm the row as read': 'Zeile wie gelesen bestätigen',
  'correct the row': 'Zeile korrigieren',
  'reject the row': 'Zeile verwerfen',
  'cancel editing, or back to the whole sheet': 'Bearbeiten abbrechen, sonst zurück zum ganzen Blatt',
  'zoom the drawing to the row': 'Zeichnung auf die Zeile zoomen',
  'whole sheet': 'ganzes Blatt',
  'zoom in / out': 'vergrößern / verkleinern',
  'show or hide every listed piece on the drawing': 'jedes gelistete Teil zeigen oder verbergen',
  'previous / next drawing': 'vorige / nächste Zeichnung',
  'the drawing notes': 'die Hinweise der Zeichnung',

  // cut list, queue, gallery
  View: 'Ansicht',
  'Cut list': 'Zuschnittliste',
  'No profile with a length in this drawing.': 'Kein Profil mit Länge auf dieser Zeichnung.',
  Profile: 'Profil',
  '{n} pieces · {m} m': '{n} Stück · {m} m',
  '{n} stock bar(s) of 6 m · {u}% used': '{n} Stange(n) à 6 m · {u} % genutzt',
  'A first estimate without saw cuts, not a cutting plan. Click a length to check it in the part list.':
    'Eine erste Schätzung ohne Sägeschnitt, kein Zuschnittplan. Klicken Sie auf eine Länge, um sie in der Stückliste zu prüfen.',
  '{a} of {b} to check': '{a} von {b} zu prüfen',
  'Your drawings': 'Ihre Zeichnungen',
  'Needs you': 'Braucht Sie',
  'Finished': 'Fertig',
  '{n} of {m} checked': '{n} von {m} geprüft',
  'Not started': 'Nicht begonnen',
  'More results folders': 'Weitere Ergebnisordner',

  'Not printed. Counted on the drawing: at least {n}.': 'Nicht gedruckt. Auf der Zeichnung gezählt: mindestens {n}.',
  'Use {n}': '{n} übernehmen',

  'Read with my Claude (agent)': 'Mit meinem Claude lesen (Agent)',
  'Your Claude is reading the drawing, on your own Claude seat. This takes several minutes; you can keep working.':
    'Ihr Claude liest die Zeichnung, über Ihren eigenen Claude-Zugang. Das dauert einige Minuten; Sie können weiterarbeiten.',
  'Your Claude has read the drawing. Opening it.': 'Ihr Claude hat die Zeichnung gelesen. Sie wird geöffnet.',

  // reasons (logic.ts)
  'The reading was unsure about this row.': 'Die Lesung war sich bei dieser Zeile unsicher.',
  'The reading was only fairly sure about this row.': 'Die Lesung war sich bei dieser Zeile nur mäßig sicher.',
  'A second reading did not find this.': 'Eine zweite Lesung hat das nicht gefunden.',
  'Only one of two readings found this.': 'Nur eine von zwei Lesungen hat das gefunden.',
  'There is no drawn line to measure it against.': 'Es gibt keine gezeichnete Linie, an der man es messen könnte.',
  'No drawn line has this length in a main view.': 'Keine gezeichnete Linie hat diese Länge in einer Hauptansicht.',
  'Only one drawn line has this length, so it may not be a profile.': 'Nur eine gezeichnete Linie hat diese Länge; es ist vielleicht kein Profil.',
  'One edge of the piece has this length; the other is hidden or split.': 'Eine Kante des Teils hat diese Länge; die andere ist verdeckt oder unterbrochen.',
  'The length uses {v}, which is not printed as a dimension.': 'Die Länge nutzt {v}, das nicht als Maß gedruckt ist.',
  'The size {v} is not printed or drawn on this sheet.': 'Die Größe {v} ist auf diesem Blatt weder gedruckt noch gezeichnet.',
  'The quantity is counted from the drawing, not printed.': 'Die Menge ist aus der Zeichnung gezählt, nicht gedruckt.',
  'The quantity {v} is not printed on the sheet.': 'Die Menge {v} ist auf dem Blatt nicht gedruckt.',
  'No length was found.': 'Es wurde keine Länge gefunden.',
  'The pipeline could not confirm this row from the sheet.': 'Das System konnte diese Zeile nicht aus dem Blatt bestätigen.',
  'No length was found on the sheet.': 'Auf dem Blatt wurde keine Länge gefunden.',
  'Part of the length is measured from the drawing, not printed.': 'Ein Teil der Länge ist aus der Zeichnung gemessen, nicht gedruckt.',
  'The quantity is not printed where the reading said.': 'Die Menge ist nicht dort gedruckt, wo die Lesung es angab.',
  'Part type not recognised.': 'Teiletyp nicht erkannt.',
  'Quantity not printed.': 'Menge nicht gedruckt.',
  'Printed in a note with no leader, so it is not tied to a place on the drawing.': 'In einem Hinweis ohne Hinweislinie gedruckt, also keinem Ort auf der Zeichnung zugeordnet.',
  // final check, reading progress, card menu, tour
  "not checked yet": "noch nicht geprüft",
  "rejected (legend)": "verworfen",
  "Final check": "Schlusskontrolle",
  "Final check on the drawing": "Schlusskontrolle auf der Zeichnung",
  "The whole sheet with every part of the list numbered on it: see at a glance whether anything is missing (G)": "Das ganze Blatt, jedes Teil der Liste darauf nummeriert: auf einen Blick sehen, ob etwas fehlt (G)",
  "parts in the list": "Teile in der Liste",
  "numbered on the drawing": "auf der Zeichnung nummeriert",
  "not on the drawing": "nicht auf der Zeichnung",
  "Is anything missing?": "Fehlt etwas?",
  "Every part of the list wears its item number where the app found it on the drawing. A part drawn in several views may be numbered in only some of them. Look over the whole sheet: a part, a label or a table line that has no number anywhere is not in the part list.": "Jedes Teil der Liste trägt seine Positionsnummer dort, wo die App es auf der Zeichnung gefunden hat. Ein Teil, das in mehreren Ansichten gezeichnet ist, kann nur in einigen davon nummeriert sein. Sehen Sie das ganze Blatt durch: Ein Teil, eine Beschriftung oder eine Tabellenzeile, die nirgends eine Nummer hat, steht nicht in der Stückliste.",
  "In the list, but not on the drawing": "In der Liste, aber nicht auf der Zeichnung",
  "The app could not find a place for these on the sheet, for example a part that only a note names. Check them by their row.": "Für diese Teile hat die App keine Stelle auf dem Blatt gefunden, zum Beispiel ein Teil, das nur ein Hinweis nennt. Prüfen Sie sie in ihrer Zeile.",
  "Numbered on the drawing": "Auf der Zeichnung nummeriert",
  "1 place on the drawing": "1 Stelle auf der Zeichnung",
  "{n} places on the drawing": "{n} Stellen auf der Zeichnung",
  "Open row": "Zeile öffnen",
  "Open its row": "Zeile öffnen",
  "Show it on the drawing": "Auf der Zeichnung zeigen",
  "Whole sheet": "Ganzes Blatt",
  "{n} of {m} rows are not checked yet.": "{n} von {m} Zeilen sind noch nicht geprüft.",
  "The drawing’s PDF wasn’t found, so the parts can’t be numbered on it. The list below is complete all the same.": "Die PDF der Zeichnung wurde nicht gefunden, daher können die Teile nicht darauf nummeriert werden. Die Liste unten ist trotzdem vollständig.",
  "final check: every part numbered on the whole sheet": "Schlusskontrolle: jedes Teil auf dem ganzen Blatt nummeriert",
  "The balloon shows where it is on the sheet.": "Die Positionsblase zeigt, wo es auf dem Blatt ist.",
  "The balloons show the {n} places where it is drawn. The places are not the count.": "Die Positionsblasen zeigen die {n} Stellen, an denen es gezeichnet ist. Die Stellen sind nicht die Stückzahl.",
  "Prepare the drawing": "Zeichnung vorbereiten",
  "Your Claude reads it": "Ihr Claude liest sie",
  "The API reads it": "Die API liest sie",
  "Check and save": "Prüfen und speichern",
  "Running for {time}": "Läuft seit {time}",
  "Read in this app": "In dieser App gelesen",
  "last read": "zuletzt gelesen",
  "Drop the PDF to read it": "PDF hier ablegen, um sie zu lesen",
  "Rename": "Umbenennen",
  "Save": "Speichern",
  "Remove from the list": "Aus der Liste entfernen",
  "Remove from the list?": "Aus der Liste entfernen?",
  "Removed \"{name}\" from the list": "„{name}“ aus der Liste entfernt",
  "Rename or remove \"{name}\"": "„{name}“ umbenennen oder entfernen",
  "The review leaves this page. Its decisions are not deleted: the file is kept on this computer, and the drawing and its reading stay as they are.": "Die Prüfung verschwindet von dieser Seite. Ihre Entscheidungen werden nicht gelöscht: Die Datei bleibt auf diesem Rechner, und die Zeichnung und ihre Lesung bleiben, wie sie sind.",
  "How it works": "So funktioniert es",
  "Step {n} of {m}": "Schritt {n} von {m}",
  "Back": "Zurück",
  "Next": "Weiter",
  "Skip": "Überspringen",
  "Start": "Los geht’s",
  "1. Read a drawing": "1. Zeichnung lesen",
  "Drop a PDF anywhere on the start page. It is read on this computer with the company rules. Your Claude or the API reads it only when you choose that.": "Legen Sie eine PDF irgendwo auf der Startseite ab. Sie wird auf diesem Rechner mit den Firmenregeln gelesen. Ihr Claude oder die API liest sie nur, wenn Sie das wählen.",
  "2. See how each value was found": "2. Sehen, wie jeder Wert gefunden wurde",
  "Rest the pointer on a row: a short animation shows the piece, its printed length and where it is on the sheet. Nothing is invented; a measured or worked-out length is marked with ≈.": "Lassen Sie den Zeiger auf einer Zeile ruhen: Eine kurze Animation zeigt das Teil, seine gedruckte Länge und wo es auf dem Blatt ist. Nichts wird erfunden; eine gemessene oder errechnete Länge ist mit ≈ markiert.",
  "3. Confirm, correct or reject": "3. Bestätigen, korrigieren oder verwerfen",
  "The rows the app was not sure of come first, one at a time. What you change is kept apart from what was read, with your name and the time.": "Die Zeilen, bei denen die App nicht sicher war, kommen zuerst, eine nach der anderen. Was Sie ändern, wird getrennt vom Gelesenen gespeichert, mit Ihrem Namen und der Zeit.",
  "4. Final check on the drawing": "4. Schlusskontrolle auf der Zeichnung",
  "At the end the whole sheet shows every part of the list with its item number. A part that has no number anywhere is missing from the list: you see it at a glance.": "Am Ende zeigt das ganze Blatt jedes Teil der Liste mit seiner Positionsnummer. Ein Teil, das nirgends eine Nummer hat, fehlt in der Liste: Sie sehen es auf einen Blick.",
  // A part a person adds by hand in the final check
  "Add a missing part": "Fehlendes Teil hinzufügen",
  "Change the added part": "Hinzugefügtes Teil ändern",
  "For a part the reading missed. It is kept apart from the reading, with your name.": "Für ein Teil, das die Lesung übersehen hat. Es wird getrennt von der Lesung gespeichert, mit Ihrem Namen.",
  "Added by hand": "Von Hand hinzugefügt",
  "added by hand": "von Hand hinzugefügt",
  "Not read from the drawing: a person added these. In the Excel file they are filled violet.": "Nicht aus der Zeichnung gelesen: Eine Person hat sie hinzugefügt. In der Excel-Datei sind sie violett gefüllt.",
  "added by {who}, {when}": "hinzugefügt von {who}, {when}",
  "Remove this part": "Dieses Teil entfernen",
  "Remove item {n}": "Position {n} entfernen",
  "Not marked on the drawing. Click to change the part.": "Nicht auf der Zeichnung markiert. Klicken, um das Teil zu ändern.",
  "Write what the drawing shows. Leave empty what it does not say.": "Schreiben Sie, was die Zeichnung zeigt. Lassen Sie leer, was sie nicht sagt.",
  "Kind of part": "Art des Teils",
  "Length mm": "Länge mm",
  "Choose…": "Wählen…",
  "for example 40x40": "zum Beispiel 40x40",
  "Now click its place on the drawing.": "Klicken Sie jetzt auf seine Stelle in der Zeichnung.",
  "Marked on the drawing: it wears number {n} there.": "Auf der Zeichnung markiert: Dort trägt es die Nummer {n}.",
  "Move": "Verschieben",
  "Take off": "Entfernen",
  "Mark where it is on the drawing, so its number shows there (optional).": "Markieren Sie, wo es auf der Zeichnung ist, damit seine Nummer dort steht (freiwillig).",
  "The drawing is not shown, so the part can’t be marked on it.": "Die Zeichnung wird nicht angezeigt, deshalb kann das Teil nicht darauf markiert werden.",
  "Mark on the drawing": "Auf der Zeichnung markieren",
  "Save changes": "Änderungen speichern",
  "Add to the part list": "Zur Stückliste hinzufügen",
  "Kept apart from the reading, with your name and the time.": "Getrennt von der Lesung gespeichert, mit Ihrem Namen und der Zeit.",
  "Give the part a name": "Geben Sie dem Teil einen Namen",
  "Choose what kind of part it is": "Wählen Sie, was für ein Teil es ist",
  "Enter a number": "Geben Sie eine Zahl ein",
  "Enter a whole number": "Geben Sie eine ganze Zahl ein",
  "Enter your name first, so the part says who added it": "Geben Sie zuerst Ihren Namen ein, damit am Teil steht, wer es hinzugefügt hat",
  "That part was removed": "Dieses Teil wurde entfernt",
  "No such added part": "Dieses hinzugefügte Teil gibt es nicht",
  "The place is not on the sheet": "Die Stelle liegt nicht auf dem Blatt",
  "Click the place of the missing part. Drag to move the sheet, Esc to cancel.": "Klicken Sie auf die Stelle des fehlenden Teils. Ziehen verschiebt das Blatt, Esc bricht ab.",
  "Added by {who}. Not read from the drawing. Click to change it.": "Hinzugefügt von {who}. Nicht aus der Zeichnung gelesen. Klicken, um es zu ändern.",
  "Added item {n} to the part list": "Position {n} zur Stückliste hinzugefügt",
  "Removed item {n}": "Position {n} entfernt",
  "Saved item {n}": "Position {n} gespeichert",
  "1 part was added by hand. It follows the read rows, filled violet, with who added it in its comment.": "1 Teil wurde von Hand hinzugefügt. Es folgt auf die gelesenen Zeilen, violett gefüllt, mit dem Namen der Person im Kommentar.",
  "{n} parts were added by hand. They follow the read rows, filled violet, with who added them in the comment.": "{n} Teile wurden von Hand hinzugefügt. Sie folgen auf die gelesenen Zeilen, violett gefüllt, mit dem Namen der Person im Kommentar.",
  "5. Export to Excel": "5. Nach Excel exportieren",
  "The part list goes to Excel with your corrections. Values to check carry a comment in their cell.": "Die Stückliste geht mit Ihren Korrekturen nach Excel. Werte, die zu prüfen sind, tragen einen Kommentar in ihrer Zelle.",
}
