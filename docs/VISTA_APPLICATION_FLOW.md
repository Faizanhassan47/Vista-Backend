# VISTA application flow

How a person moves through VISTA from login to a finalized report. Screen routes live in `frontend/src/routes/AppRouter.jsx`. The API is mounted from `backend/routes/api.py`.

## 1. End-to-end

```mermaid
flowchart TD
  login["Login /api/auth/login"] --> shell["Clinical shell"]
  shell --> dash["Dashboard /"]
  shell --> patients["Patients /patients"]
  shell --> cases["Workspace /cases"]
  shell --> library["Case library /case-library"]
  shell --> slides["Slide library /slides"]
  shell --> aiPage["My AI features /ai-features"]
  shell --> admin["Admin /admin"]
  shell --> platform["Platform operations /platform"]

  admin --> createUser["Create user and role"]
  createUser --> aiGrant["AI access: plan, dates, feature checkboxes"]
  aiGrant --> entitled["user_subscriptions + feature codes"]

  patients --> patientRow["Patient with MRN"]
  cases --> intake["Create case, assign reviewer, upload imaging or slides"]
  patientRow --> intake
  intake --> openCase["Open case in workspace"]
  openCase --> kind{"Slide type"}
  kind -->|WSI / picture| pathViewer["Pathology viewer"]
  kind -->|DICOM / NIfTI| radViewer["Radiology viewer"]

  pathViewer --> pathAi["Pathology AI if entitled"]
  radViewer --> radAi["Radiology AI if entitled"]
  pathViewer --> annotate["Annotations"]
  radViewer --> viewTools["Window, MPR, 3D, HU threshold"]

  pathAi --> report["Report draft"]
  annotate --> report
  radAi --> report
  report --> final["Finalize report PDF"]
  final --> oru["Queue HL7 ORU if a result channel is configured"]
```

## 2. Login and roles

```mermaid
flowchart TD
  creds["Username and password"] --> auth["POST /api/auth/login"]
  auth --> session["Session cookie"]
  session --> role{"Role"}
  role --> super["Super Administrator"]
  role --> sys["System Administrator"]
  role --> lab["Laboratory Manager"]
  role --> path["Pathologist"]
  role --> aud["Auditor"]

  super --> allAdmin["Users, AI catalog, AI licensing, settings, logs, platform"]
  sys --> adminLimited["Users and AI access, but only features this admin already has"]
  lab --> intakeOps["Patients, cases, upload, platform"]
  path --> readWork["Assigned cases, viewers, own AI toggles"]
  aud --> readOnly["Read clinical data, no create or AI grant"]
```

A new account can log in immediately. AI models stay hidden until an administrator saves **AI access** for that account.

## 3. AI access

```mermaid
flowchart TD
  adminUser["Super Administrator or System Administrator"] --> row["User row, AI access"]
  row --> dialog["Plan name, start, end, feature checkboxes"]
  dialog --> save["POST or PATCH /api/admin/ai/subscriptions"]
  save --> codes["Enabled feature codes on that subscription"]
  codes --> viewer["Viewer asks /api/ai/my-entitlements"]
  viewer --> show{"Code entitled, active, implemented, and user-enabled?"}
  show -->|yes| panel["Model panel in the matching workspace"]
  show -->|no| hidden["Model stays off the panel"]

  superGrant["Super Administrator"] --> anyFeature["May grant any catalog feature"]
  sysGrant["System Administrator"] --> ownOnly["May grant only features on their own subscription"]
  sysGrant --> targets["Target must be Pathologist or Laboratory Manager"]
```

Pathology models (HoVer-Net, KongNet, CAMELYON, GrandQC, DIP) appear in the pathology viewer. NeuroMRI, TotalSegmentator, and chest X-ray appear in the radiology viewer. The same entitlement check gates both.

The pathologist can turn an already granted model off for themselves at `/ai-features`. That does not delete the grant.

## 4. Case intake

```mermaid
flowchart TD
  who{"Intake role?"} -->|Super Admin, System Admin, Laboratory Manager| create["POST /api/cases"]
  who -->|Pathologist or Auditor| noCreate["Cannot create the case"]
  create --> reviewer["Assign reviewer"]
  create --> linkPatient["Link patient when an MRN exists"]
  reviewer --> upload{"What was uploaded?"}
  upload -->|Whole-slide or picture| slide["POST /api/cases/{id}/slides"]
  upload -->|DICOM or NIfTI| imaging["POST /api/cases/{id}/imaging"]
  slide --> workspace["Workspace lists the case"]
  imaging --> workspace
  workspace --> assigned{"Current user is assigned, or is an administrator?"}
  assigned -->|yes| open["Open the viewer"]
  assigned -->|no| blocked["Case stays out of that user's work"]
```

HL7 can create the same patient, case, and accession without the form. See section 7.

## 5. Pathology viewer

```mermaid
flowchart TD
  slide["Open a WSI or picture slide"] --> tiles["Slide tiles and viewport"]
  tiles --> tools["Pan, zoom, annotations"]
  tools --> saveAnn["GET/POST/PATCH/DELETE /api/slides/{id}/annotations"]
  tiles --> aiPanel["AI panel"]
  aiPanel --> entitled{"Entitled pathology feature?"}
  entitled -->|HoVer-Net or KongNet or CAMELYON| run["POST analysis on the slide or region"]
  entitled -->|GrandQC| qc["POST /api/slides/{id}/qc/analyses"]
  entitled -->|DIP| dip["Segmentation and CLAHE on the slide"]
  run --> evidence["Completed analysis is copied into AI evidence"]
  qc --> evidence
  evidence --> overlay["Overlay, counts, QC map"]
  overlay --> report["Findings can be pulled into the report draft"]
```

Registration of two slides on the same case is a separate workspace opened from the case. It calls `/api/registrations`.

## 6. Radiology viewer

```mermaid
flowchart TD
  image["Open DICOM or NIfTI"] --> meta["GET /api/slides/{id}/radiology"]
  meta --> frame["GET /api/slides/{id}/radiology/frame"]
  frame --> fit["Fitted frame stays the same size while slices change"]
  frame --> wl["Window center and width"]
  frame --> hu{"CT with slope and intercept, or trusted NIfTI HU?"}
  hu -->|yes| thresh["HU threshold: membership on calibrated values, grayscale display"]
  hu -->|no| intensity["Intensity threshold, not labeled HU"]
  frame --> mpr["MPR"]
  frame --> vol["3D volume"]
  vol --> preset["Preset look, or the same shared threshold"]

  frame --> model{"Modality"}
  model -->|CR or DX and X-ray entitled| xray["POST /api/ai/xray/predict"]
  model -->|CT and TotalSegmentator entitled| ts["TotalSegmentator job, then overlay"]
  model -->|other and NeuroMRI entitled| nm["POST /api/ai/neuromri/predict"]
```

Threshold display has its own window. Auto fits the selected interval so those voxels stay gray. The slice window does not decide which voxels are inside the range.

## 7. Report and HL7

```mermaid
flowchart TD
  draft["Open reports for the case"] --> versions["GET /api/cases/{id}/reports"]
  versions --> edit["Write the report, link annotations"]
  edit --> aiDraft["Optional GET /api/cases/{id}/ai-report-draft from verified evidence"]
  edit --> finalize["POST /api/reports/{id}/finalize"]
  finalize --> pdf["GET /api/reports/{id}/pdf"]
  finalize --> oru["deliver_final_result queues ORU^R01"]
  oru --> send["Send to HL7_RESULT_HOST:HL7_RESULT_PORT when that channel is up"]

  lis["LIS message ADT, ORM, or OML"] --> mllp["python -m services.hl7_mllp"]
  sandbox["Platform HL7 sandbox"] --> validate["/hl7/sandbox/validate and /simulate"]
  mllp --> apply["hl7_apply writes patient, case, accession"]
  validate --> apply
  apply --> ack["ACK stored; a repeated control id is not inserted again"]
```

Uvicorn does not start the MLLP listener. The sandbox on `/platform` is the in-app way to validate and simulate a message.

## 8. What is not on a screen

These exist on the server and are not a page in the UI:

- `GET/POST /api/slides/{id}/ai/evidence` and `/api/ai/evidence/{id}` — evidence is written when an analysis finishes; no evidence screen calls these routes.
- `/api/queue/jobs` — the operations work queue uses the platform dashboard API instead.
- `ai_case_intelligence_api.py` — not mounted.
- Fusion routes — removed.
