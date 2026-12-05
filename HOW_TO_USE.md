# How to use the part-list pipeline

It turns one-page PDF drawings of aluminium profile frames into an Excel part list: profiles with their cut lengths, and parts with their quantities. Every value comes from the drawing and can be checked in a picture. Anything uncertain is marked for review rather than guessed.

## Run it (Windows PowerShell, in this folder)

Once:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
[Environment]::SetEnvironmentVariable("DRAWING_PARTS_API_KEY", "paste your key here", "User")
```

Then open a new PowerShell window and run, with the path in quotes:

```powershell
.\.venv\Scripts\python.exe parts_list.py "D:\my drawings"
```

The Excel file and its pictures go in `results`. The command prints the file's path.

- A drawing already read is skipped, so running again costs nothing.
- Add `--readings 2` to read each drawing twice and see where the two readings disagree. It costs double, so use it for drawings that matter.
- A reading costs about $0.35–2 per drawing, $1.15 on average.
- Every request goes to **Sonnet 5.5** only (`claude-sonnet-5-5` in `configs/default.yaml`). The API is not allowed to switch to another model when Sonnet is busy; it waits and retries instead.
- To test the key without reading a drawing: `.\.venv\Scripts\python.exe parts_list.py --check-api` (a few tokens).

## Or: read with Claude Code agents, no API key

Claude Code agents can do the reading step in place of the API, on your Claude subscription instead of API billing. The instructions, tools and validator are the same, and so is the Excel file, pictures included. In Claude Code, opened in this folder, type:

```
/read-drawings "D:\my drawings"
```

It plans the work (free checks, no model), starts one agent per drawing (at most 3 at a time), and then writes the Excel file to `results`. The Drawings sheet says "read by a Claude Code agent, not the API".

- **Slower:** about 6 to 15 minutes per drawing. It uses your subscription's usage limits, not API money.
- **Same folder:** readings from the API and from agents share `results`, and a drawing read either way isn't read again.
- **Confidentiality:** the drawings still go to Anthropic, as with the API.
- **Tested** on 18 new drawings: 53 of 58 reference lengths found, against 49 for the API, and the same quantities (22 of 25). On a drawing with known counts, all 16 piece counts were right.
- **Run check (on by default in `/read-drawings`):** on drawings with cable channels or covers, one more agent answers only how each channel and cover run is cut into pieces, without seeing the reading. A channel or cover row it doesn't share goes to review with the reason ("a position along the run, not a piece", "the whole run", "the other type"), and a piece only it found is added for review. Frame profiles and parts are untouched. About 1 to 7 minutes per drawing.
- **Agent jury (optional, say "with the jury"):** checks the review rows so you don't have to. Three agents per drawing each answer blind questions about every review row (and, as a sample, the confirmed ones): "the channel piece in this box: its cut length and count?", "this part: quantity and part number?". None of them sees the part list. Each row then gets an **Agent check**:
  - **agent-verified:** all three gave the part list's value and none was unsure. This is an agent check, not a person's, and the row's Check stays as it was.
  - **agents agree, but the length is measured, not printed:** as agent-verified, but no printed dimension stands behind the length (Check note "measured from the drawing, not printed"). Such a row is never confirmed or agent-verified: agents measuring the same drawn line share its error.
  - **jury reads X:** the three agree on another value. The part list keeps its own value; look at the row.
  - **split:** a judge agent sees the three answers (not the part list's value) and settles it, or says it can't.
  - **For you to check** sheet: only the rows the judge couldn't settle, and confirmed rows the agents read differently, each with its question in one line and its picture.
  Tested on the 18 new drawings against your decisions and against planted mistakes (see EVALUATION.md). It takes about 1 to 15 minutes per juror, 3 per drawing, plus the judges.
- **Read twice:** say "read twice" with the command. A second agent reads each drawing again on its own, and the two readings are compared: a row they don't share goes to review, and a piece only the second found is added for review. The comparison counts frame, channel and cover profiles apart, so 700 of channel and 700 of cover are two pieces. It doubles the usage. On 11 drawings it caught 2 rows of the wrong profile type and added the right channel pieces on one drawing for review. It can't catch a mistake both readings make.

## Read the Excel file

| Where | What to look at |
|---|---|
| **Part list** | One row per profile length or part. **Check** is `confirmed` or `review`; review rows are shaded yellow. **Check note** says why. |
| **Snip** column | `see picture` jumps to the picture of where that length or quantity comes from. |
| **Snips** sheet | The picture, plus **What the picture marks**, made from the drawing, and **How the reader got it**, the reader's own reasoning. |
| **3D model** column | "cross-check with the 3D model" on every row of a drawing whose notes refer to a 3D or STEP model. Check those lengths, and how long runs are split into pieces, against the model. The Drawings sheet quotes the note. |
| **Drawing notes** | Every note on the drawing as printed, with an English translation beside it. Read the notes on sizes and caps first. |
| **Overview** link (Drawings sheet) | The whole sheet, with every listed piece boxed in orange and every listed part's label in blue, each with its row's Pos. **A piece with no box is not in the part list:** look there for anything missed. One-page drawings; isometric views aren't marked. |
| **Drawings** | One row per drawing: how many rows are confirmed or to review, and any drawing that wasn't read, with the reason. **Scale** says when the printed dimensions measure a clearly different scale from the title block's (as 1:20 on a sheet marked 1:10); that scale is then used. |
| **How it's built** (Drawings sheet) | The reader's own description of the whole assembly, written before it listed any piece: the main frame, doors, panels, and how channels and covers are split. Read it first. If it doesn't match the drawing, check the rows too. |
| **Agreement** column | On drawings read twice: whether the two readings share the row. On channel and cover rows: what the run checker found. |
| **Agent check** column | If the agent jury ran: "agent-verified" (three blind agents gave this value), "jury reads X" (they agree on another value), or what the judge decided. Not a person's check. |
| **For you to check** sheet | If the agent jury ran: only the rows the agents couldn't settle, each with its question, what the part list and each agent read, and a link to its picture. |

In a picture:
- **blue boxes** are the printed dimensions a length uses, or the labels that name a part;
- **orange** is the drawn piece, or an orange dot where a label's leader points;
- **the small map** shows where on the sheet the picture was taken.

For a length, the caption says how the dimension lines up with the piece. "Lines up with both ends of the piece" means the printed number is exactly this piece's length. "Reaches 45 mm past its right end" shows why 45 was taken off.

**To check a row:** open its picture, read the caption, and compare it with the drawing. Check every `review` row. `confirmed` rows passed every check. In testing on 25 drawings, they were right 79 of 80 times where the right length was known.

## What it can't do yet

- **Several pages:** only one-page drawings are fully supported. A longer drawing is read, but gets no pictures.
- **Drawings with no text layer:** a scan, or a CAD export that saved its text as outlines, has its text read by OCR, built in and offline. The Drawings sheet says so. On a vector drawing, OCR'd numbers are still checked against the drawn lines, and most pass the scale check. A scan has no lines, so all its rows go to review, and its pictures mark only the printed numbers and labels. Reading a page by OCR takes about a minute, once.
- **Assembly overviews:** a sheet whose parts table lists sub-assemblies by drawing number gets one row per sub-assembly, not their profiles. Read each sub-assembly's own drawing for those.
- **Views stored as images:** these can't be checked against drawn lines, so some lengths may be missed (DO000001).
- **Unprinted lengths:** a piece whose length isn't printed and can't be worked out from printed numbers may be missed. Missed so far: 859 on DO000001 and 1948 on 1000005. On the 18 OCR drawings, 47 of 58 lengths were found, so compare the row count with the drawing.
- **Profile counts:** a count of profile pieces is the reader's own count, not checked. Check it before ordering.
- **Part numbers:** these are taken only when printed with the part's name, not when printed beside it.
- **Profile structures only:** welded steel, sheet metal and single panes are skipped, and marked `NOT READ`.
- **Without an API key:** use the agent mode above. Or the fixed rules run alone (see README, "Without the API"). They read a parts table almost completely, but find only about 30% of lengths on a drawing without one, and fewer on a scan.
- **Confidentiality:** drawings are sent to Anthropic's API, so make sure that's allowed. They may carry an ISO 16016 notice.

## Open requests (not built yet)

These came from the review on 2026-11-07, and were left for after the first handover:

1. **Several assemblies on one sheet** (DO000002 has 3) should be read as separate drawings, each with its own part list, with a warning when a part's details aren't enough. Today they come out as one mixed list.
2. **Profile type from the notes:** where the type isn't printed on every piece, use the drawing notes to decide it (DO000001).
3. **Part numbers beside an item:** take a part number printed next to an item, not only one printed in its name.

Test results are in `EVALUATION.md`, and full details in `README.md`.
