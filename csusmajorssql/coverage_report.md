# Coverage report: Sacramento State undergraduate majors (2026-2027 catalog)

**Status: partial.** All 144 discovered undergraduate program pages were extracted and loaded, but only 40 pass every automated check. 101 have items flagged for review and 3 publish no requirement tables. Treat flagged items as unverified.

## Catalog edition and extraction

- **Catalog year:** 2026-2027 University Catalog (current edition). The catalog site header and title identify the 2026-2027 University Catalog as the current edition (checked 2026-11-08 and re-checked at final verification). All extracted pages are served from current-catalog paths; no /archives/ pages were used.
- **Extraction date:** 2026-11-08 (Pacific). Pages were retrieved between 2026-11-09T02:32:19Z and 2026-11-09T03:15:00Z UTC.
- **Page last-modified range (HTTP):** 2026-10-22T21:59:11Z to 2026-10-22T22:15:59Z.
- **Method:** same-origin fetch of each official page, DOM table extraction, and transcription to raw files. Every file was verified with SHA-256 chunk hashes and per-line hashes. Course descriptions were not copied; each course row links to its official subject page.
- **Second pass (final verification):** all 144 program pages were fetched again. Every heading, paragraph, footnote, and course table matched the transcription. The pass also recovered 103 rule paragraphs that the first pass had skipped with a keyword filter, plus 6 course tables printed inside list items (BA English exclusion list, Biological Sciences unit cap, four Economics lists). Both are stored in hash-verified supplement files.

| source type | documents | first retrieved | last retrieved | oldest Last-Modified | newest Last-Modified |
|---|---|---|---|---|---|
| course_subject_page | 125 | 2026-11-09T03:08:58Z | 2026-11-09T03:08:58Z | 2026-10-22T22:01:02Z | 2026-10-22T22:02:21Z |
| navigation | 1 | 2026-11-09T02:32:19Z | 2026-11-09T02:32:19Z |  |  |
| program_index | 1 | 2026-11-09T02:32:19Z | 2026-11-09T02:32:19Z |  |  |
| program_page | 144 | 2026-11-09T03:08:45Z | 2026-11-09T03:08:45Z | 2026-10-22T22:10:39Z | 2026-10-22T22:15:59Z |
| shared_policy_page | 2 | 2026-11-09T03:15:00Z | 2026-11-09T03:15:00Z | 2026-10-22T21:59:11Z | 2026-10-22T22:10:36Z |
| sitemap | 1 | 2026-11-09T02:32:19Z | 2026-11-09T02:32:19Z |  |  |

## Program counts

- Program pages discovered (catalog navigation + sitemap): **144**. Listed in the official /programs/ index: **140**.
- By kind: blended_bs_ms 4, concentration 73, individualized 1, informational 1, major 63, track 2.
- By degree: (none) 2, BA 67, BFA 5, BM 6, BS 62, BSN 2.
- Distinct majors (degree + major name): **80**.
- Extraction status: **verified 40**, **partial 101**, **no structured requirements 3**.
- Graduate degrees, minors, credentials, and certificates were excluded. The 4 blended BS/MS pages are included because they are undergraduate entry tracks of a BS major. Their MS coursework is stored as printed.

Pages present in navigation but absent from the official program index:

| title | url | note |
|---|---|---|
| BA in Earth Science | https://catalog.csus.edu/colleges/natural-sciences-mathematics/geology/ba-earth-science/ | in college navigation but absent from /programs/ index |
| BA in Psychology | https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/psychology/ba-in-psychology/ | in college navigation but absent from /programs/ index |
| Interdisciplinary Studies | https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/interdisciplinary-studies/ | Interdisciplinary Studies page; may describe an individualized BA |
| Special Major (Undergraduate) | https://catalog.csus.edu/colleges/academic-affairs/special-major-minor/special-major-undergraduate/ | individualized Special Major (undergraduate) |

### What "verified" means

A program is **verified** when every one of these automated checks passes. A person has not reviewed it.

1. Every requirement group has an interpreted selection rule, with no review flag.
2. Every option resolves to a 2026-2027 catalog course, a structured range, or a sibling program page.
3. The modeled units match the published major total. A match can be exact; equal to the minimum of a choice-dependent range; or within a range that the page publishes for all concentrations.
4. Every table or section with a printed unit total adds up to that total.

Everything else is **partial**. The reasons are in `program.verification_note` and in `review_item`.

## Validation results

| check | result |
|---|---|
| Program coverage vs official index | 140 of 144 pages are in /programs/. Every undergraduate bachelor's entry in the index corresponds to a discovered page. 4 navigation pages are not in the index (listed above). |
| Duplicate programs | 0 duplicate URLs. 1 title published at two URLs with **different** requirements (see issues). |
| Duplicate courses | 0 (course_id is the primary key; 5298 catalog courses) |
| Missing source URLs | 0 |
| Broken foreign keys | 0 (PRAGMA foreign_key_check) |
| SQL round trip | schema.sql + data.sql rebuild matches row counts and foreign keys |
| Groups without options or rules | 8 empty selection groups. 0 choose-groups lack a count or unit value. 93 open requirements state only units or courses: 52 of them have no subject or level filter and no linked list, and are flagged. |
| Unresolved course references | crosslist: 22 refs / 18 codes; ge_list: 5 refs / 2 codes; program_requirement: 117 refs / 77 codes; requisite: 80 refs / 32 codes; rule_mention: 15 refs / 7 codes |
| Prerequisite cycles | 0 cycles among prerequisites that must be completed first. 5 when alternatives and concurrent-enrollment options are included. |
| Suspicious self-references | 0 statements name their own course |
| Published vs modeled units | match 78, match_minimum 3, mismatch 16, not_computable 9, overlap 15, within 23. Printed table/section totals: 678 of 730 agree. |
| Catalog-year consistency | 0 rows outside 2026-2027; 0 sources outside catalog.csus.edu or under /archives/ |

### Prerequisite parsing

| kind | parse status | statements |
|---|---|---|
| COREQUISITE | parsed | 90 |
| COREQUISITE | partial | 17 |
| PREREQUISITE | parsed | 1210 |
| PREREQUISITE | partial | 341 |

A statement is `parsed` only when every clause was understood. `partial` statements keep the official text, the understood structure, and a review reason. Ambiguous AND/OR wording is never guessed.

Prerequisite cycles (alternatives included; most are mutual alternatives, not blocking loops):

- CE 130 / CE 130L
- CE 9 / CE 9L
- CE 140 / CE 140L
- CE 150 / CE 150L
- CE 170 / CE 170L

### Option status distribution

| requirement_status | options |
|---|---|
| ELECTIVE_CHOICE | 4376 |
| REQUIRED | 1750 |
| REQUIRED_IF_OPTION_CHOSEN | 265 |
| REQUIRED_ONE_OF | 171 |
| UNRESOLVED | 139 |
| INFO | 80 |
| ADMISSION_REQUIRED | 42 |
| EXCLUDED | 29 |

### Policy rules

| rule_type | rules | needs review |
|---|---|---|
| DOUBLE_COUNT | 578 | 578 |
| OTHER | 349 | 349 |
| MIN_GRADE | 224 | 0 |
| UNITS_SUMMARY | 155 | 0 |
| ADMISSION | 133 | 0 |
| GPA | 66 | 0 |
| GE_SATISFACTION | 53 | 0 |
| SEQUENCING | 48 | 0 |
| SUBSTITUTION | 42 | 42 |
| UNIT_LIMIT | 31 | 0 |
| REPEAT | 24 | 0 |
| PROGRAM_STATUS | 18 | 0 |
| RESIDENCY | 16 | 0 |
| FOREIGN_LANGUAGE | 16 | 0 |
| COURSE_EXCLUSION | 4 | 4 |

Overlap, substitution, exclusion, and other free-text rules keep their official wording with `interpretation_status = text_only`. No automated interpretation is applied to them.

## Unresolved issues

### Inconsistencies in the official catalog

- **BA in Political Science and Journalism** is published at 2 URLs with different requirements: https://catalog.csus.edu/colleges/arts-letters/communication-studies/journalism/ba-political-science-journalism/ ; https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/political-science/ba-political-science-journalism/. Both are stored as separate program records and flagged. Confirm the authoritative page with the department.
- **General Education tables on program pages.** The GE page uses Areas 1-6, effective Fall 2025. Program pages show: OLD_A_F 106, NEW_1_6 30, NONE 8 (OLD_A_F = pre-2025 Areas A-F). Program GE rows are stored as printed. Only Areas 1-6 rows are linked to `university_requirement`.
- **Courses named in requirements but absent from the 2026-2027 course catalog:** 77 codes. By subject: HLTH 19, RPTA 17, MUSC 7, TH 7, HIST 5, EDUC 4, COMS 3, ANTH 2, ETHN 2, WOMS 2, ARCH 1, ENGL 1, GERO 1, INTD 1, KINS 1, PHYS 1, POLS 1, PSYC 1, THEA 1. Subjects with no course page in this catalog: HLTH, TH, WOMS (their /courses-a-z/ pages returned HTTP 404 on 2026-11-08). The other codes belong to subjects that do exist, but those numbers are not in the subject's 2026-2027 course list (for example discontinued or renumbered courses). These options stay in the database with `course_id` NULL and an error-level review item.
- **Options listed on a page that match no section on the page and no sibling program page:**
  - "General Anthropology Concentration" on BA in Anthropology (Culture, Language and Society)
  - "General Anthropology Concentration" on BA in Anthropology (Integrative Anthropology)
  - "Chicana/o Studies" on BA in Ethnic Studies (Asian American Studies)
  - "Chicana/o Studies" on BA in Ethnic Studies (General)
  - "Chicana/o Studies" on BA in Ethnic Studies (Pan African Studies)
  - "Chicana/o Studies" on BA in Ethnic Studies (Teachers in Bilingual Education)
  - "Chicana/o Studies" on BA in Ethnic Studies (Teachers in Urban Settings)
  - "Option B: Cinema Studies" on BA in Film (Digital Film/Video Production)
  - "Forensic Biology" on BS in Biological Science (Biomedical Sciences)
  - "Forensic Biology" on BS in Biological Science (Cell and Molecular Biology)
  - "Forensic Biology" on BS in Biological Science (Clinical Laboratory Sciences)
  - "Forensic Biology" on BS in Biological Science (Ecology, Evolution, and Conservation)
  - "Forensic Biology" on BS in Biological Science (General Biology)
  - "Forensic Biology" on BS in Biological Science (Microbiology)
  - "Sport Management" on BS in Kinesiology (Athletic Administration)
  - "Sport Management" on BS in Kinesiology (Athletic Coaching Education)
  - "Power: EEE 142, EEE 143, EEE 192A, and EEE 192B" on Blended BS/MS in Electrical and Electronic Engineering
  - "Product: EEE 109, EEE 193A, and EEE 193B" on Blended BS/MS in Electrical and Electronic Engineering
- **Published unit totals that disagree with the page's own tables** (mismatch/overlap):

| program | published | modeled | check | variant | notes |
|---|---|---|---|---|---|
| BA in Chemistry (Biochemistry) | 64-77 | 99-105 | mismatch | all requirement tables | sum of printed table totals 99-105: match with modeled |
| BA in Child and Adolescent Development (Educational Contexts) | 48-49 | 50-52 | mismatch | all requirement tables |  |
| BA in English | 44-44 | 47-48 | mismatch | all requirement tables |  |
| BA in Ethnic Studies (Teachers in Urban Settings) | 36-36 | 38-38 | mismatch | all requirement tables | sum of printed table totals 36-36: mismatch with modeled |
| BA in Film (Digital Film/Video Production) | 47-47 | 40-41 | mismatch | all requirement tables | sum of printed table totals 47-47: mismatch with modeled |
| BA in Music | 40-40 | 37-37 | mismatch | all requirement tables | sum of printed table totals 37-37: match with modeled |
| BA in Sociology | 43-43 | 44-44 | mismatch | all requirement tables | sum of printed table totals 44-44: match with modeled |
| BA in Theatre | 48-48 | 46-46 | mismatch | all requirement tables | sum of printed table totals 48-48: mismatch with modeled |
| BS in Business Administration (AI Management) | 66-66 | 69-69 | mismatch | all requirement tables | sum of printed table totals 69-69: match with modeled |
| BS in Business Administration (International Business) | 66-66 | 75-75 | mismatch | all requirement tables | sum of printed table totals 66-66: mismatch with modeled |
| BS in Business Administration (Management of Human Resources & Organizational Behavior) | 63-63 | 75-75 | mismatch | all requirement tables |  |
| BS in Civil Engineering | 94-94 | 124-124 | mismatch | all requirement tables | sum of printed table totals 124-124: match with modeled |
| BS in Computer Engineering | 97-97 | 130-131 | mismatch | all requirement tables | sum of printed table totals 124-124: mismatch with modeled |
| BS in Mechanical Engineering | 50-50 | 122-122 | mismatch | all requirement tables | page states separate pre-major and major unit counts; sum of printed table totals 122-122: match with modeled |
| BS in Nursing (Pre-Licensure) | 64-64 | 96-96 | mismatch | all requirement tables | sum of printed table totals 96-96: match with modeled |
| Blended BS/MS in Electrical and Electronic Engineering | 110-110 | 127-127 | mismatch | all requirement tables |  |
| BA in Anthropology (Integrative Anthropology) | 43-44 | 43-46 | overlap | all requirement tables | sum of printed table totals 43-44: overlap with modeled |
| BA in Chemistry (Forensic Chemistry) | 64-77 | 64- | overlap | all requirement tables | sum of printed table totals 64-71: overlap with modeled |
| BA in Dance | 48-48 | 47-48 | overlap | all requirement tables | sum of printed table totals 48-48: overlap with modeled |
| BA in Earth Science | 62-64 | 58-64 | overlap | all requirement tables | sum of printed table totals 63-64: overlap with modeled |
| BA in Environmental Studies | 62-64 | 62- | overlap | all requirement tables | sum of printed table totals 62-63: overlap with modeled |
| BA in Film (Film Studies) | 47-47 | 46-47 | overlap | all requirement tables | major units taken from a statement labelled 'Major'; sum of printed table totals 47-47: overlap with modeled |
| BA in Humanities | 39-39 | 30-48 | overlap | all requirement tables | sum of printed table totals 39-39: overlap with modeled |
| BA in Humanities (Religious Studies) | 39-39 | 30-48 | overlap | all requirement tables | sum of printed table totals 30-48: match with modeled |
| BA in Psychology | 46-50 | 43-47 | overlap | all requirement tables | sum of printed table totals 46-50: overlap with modeled |
| BS in Environmental Studies | 63-64 | 62-63 | overlap | all requirement tables | sum of printed table totals 62-63: match with modeled |
| BS in Family Studies and Human Development | 51-51 | 49-51 | overlap | all requirement tables | sum of printed table totals 51-51: overlap with modeled |
| BS in Geology | 72-72 | 72- | overlap | all requirement tables | sum of printed table totals 72-72: overlap with modeled |
| BS in Hospitality and Tourism Management | 47-47 | 45-52 | overlap | all requirement tables | sum of printed table totals 47-47: overlap with modeled |
| BS in Physics (Biophysics) | 74-82 | 78- | overlap | all requirement tables | sum of printed table totals 74-82: overlap with modeled |
| BS in Psychology | 46-50 | 46- | overlap | excluding admission/pre-major tables |  |

### Program status flags stated on the pages

| program | admission | approval | impacted | evidence (verbatim) |
|---|---|---|---|---|
| BA in French | suspended | approved |  | Admission to the BA in French is currently suspended. |
| BA in Psychology | suspended | approved | yes | Admission to the BA in Psychology is currently suspended. \| The Psychology program at Sacramento State is highly sought after and the undergraduate major is officially impacted. |
| BS in Biological Science (Biomedical Sciences) | open | approved | yes | Due to the large number of applications, the program is now officially impacted. |
| BS in Criminal Justice | open | approved | yes | Due to the large number of applications, the program is now officially impacted. |
| BS in Psychology | open | approved | yes | The Psychology program at Sacramento State is highly sought after and the undergraduate major is officially impacted. |
| BS in Statistics | open | pending_final_approval |  | NOTE: Program is pending final approval. |
| RN-BSN and ADN-BSN Collaborative Tracks | suspended | approved |  | Admission to RN-BSN and ADN-BSN Collaborative Tracks are currently suspended. |

### Review queue

| severity | entity | items |
|---|---|---|
| error | program | 2 |
| error | requirement_option | 133 |
| info | program | 1 |
| info | program_rule | 973 |
| warning | course | 1 |
| warning | program | 31 |
| warning | requirement_group | 161 |
| warning | requirement_option | 115 |
| warning | requisite_statement | 358 |
| warning | university_requirement | 2 |

Query `v_review_queue` for each item and its source URL. Error-level items are course codes that do not exist in the catalog.

## Database contents

| table | rows |
|---|---|
| catalog_edition | 1 |
| source_document | 274 |
| college | 8 |
| department | 60 |
| degree_type | 5 |
| major | 80 |
| subject | 125 |
| course | 5298 |
| course_version | 5298 |
| course_term_offering | 4646 |
| course_attribute | 701 |
| course_crosslist | 122 |
| requisite_statement | 1658 |
| requisite_node | 4549 |
| course_enrollment_note | 82 |
| university_requirement | 67 |
| university_requirement_course | 1235 |
| program | 144 |
| footnote | 1017 |
| requirement_group | 1706 |
| requirement_option | 6852 |
| requirement_option_course | 6818 |
| requirement_footnote_ref | 983 |
| program_rule | 1757 |
| program_rule_course | 595 |
| program_university_requirement | 3044 |
| unresolved_course_reference | 239 |
| program_validation | 144 |
| review_item | 1777 |

Course details were extracted for 2562 courses: every course referenced by a requirement, plus the recursive closure of their prerequisites and corequisites. The other catalog courses are listed by code only (`detail_status = listed_only`), so references resolve. 1366 courses are shared by two or more programs.

## Continuation manifest

Every discovered program has been extracted. Nothing is pending retrieval. The remaining work is review of partial programs. IDs are stable (`<edition>:<page slug>`, groups `/gN`, options `/oN`, rules `/rN`), so a corrected batch can replace one program's rows without touching others.

| status | program | remaining issues |
|---|---|---|
| verified | [BA in Anthropology (Archaeology and Biological Anthropology)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/anthropology/ba-in-anthropology-archaeology-and-biological-anthropology/) | all automated checks passed |
| verified | [BA in Art History](https://catalog.csus.edu/colleges/arts-letters/art/ba-in-art-history/) | all automated checks passed |
| verified | [BA in Biological Science](https://catalog.csus.edu/colleges/natural-sciences-mathematics/biological-sciences/ba-in-biological-science/) | all automated checks passed |
| verified | [BA in Child and Adolescent Development (Early Development, Care, and Education)](https://catalog.csus.edu/colleges/education/undergraduate-studies-education/ba-in-child-adolescent-development-early-development-care-education/) | all automated checks passed |
| verified | [BA in Communication Studies (Media and Mediated Communication)](https://catalog.csus.edu/colleges/arts-letters/communication-studies/communication-studies/ba-communication-studies-media-mediated-communication/) | all automated checks passed |
| verified | [BA in Deaf Studies](https://catalog.csus.edu/colleges/education/undergraduate-studies-education/ba-in-deaf-studies/) | all automated checks passed |
| verified | [BA in Economics](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/economics/ba-in-economics/) | all automated checks passed |
| verified | [BA in Geography (Physical Geography)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/geography/ba-in-geography-physical-geography/) | all automated checks passed |
| verified | [BA in History (Law and Social Justice)](https://catalog.csus.edu/colleges/arts-letters/history/ba-in-history-law-social-justice/) | all automated checks passed |
| verified | [BA in Journalism](https://catalog.csus.edu/colleges/arts-letters/communication-studies/journalism/ba-in-journalism/) | all automated checks passed |
| verified | [BA in Mathematics](https://catalog.csus.edu/colleges/natural-sciences-mathematics/mathematics-statistics/ba-in-mathematics/) | all automated checks passed |
| verified | [BA in Philosophy (Ethics, Politics, and Law)](https://catalog.csus.edu/colleges/arts-letters/philosophy/ba-in-philosophy-ethics-politics-and-law/) | all automated checks passed |
| verified | [BA in Philosophy (General Concentration)](https://catalog.csus.edu/colleges/arts-letters/philosophy/ba-in-philosophy-general-concentration/) | all automated checks passed |
| verified | [BA in Philosophy (Science, Reason and Values)](https://catalog.csus.edu/colleges/arts-letters/philosophy/ba-in-philosophy-science-reason-values/) | all automated checks passed |
| verified | [BA in Public Relations](https://catalog.csus.edu/colleges/arts-letters/communication-studies/communication-studies/ba-public-relations/) | all automated checks passed |
| verified | [BA in Social Science](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/social-science/ba-in-social-science/) | all automated checks passed |
| verified | [BA in Sport and Recreation Management](https://catalog.csus.edu/colleges/health-human-services/kinesiology/ba-in-sport-and-recreation-management/) | all automated checks passed |
| verified | [BFA in Interior Architecture](https://catalog.csus.edu/colleges/arts-letters/design/interior-architecture/bfa-interior-architecture/) | all automated checks passed |
| verified | [BFA in Photography](https://catalog.csus.edu/colleges/arts-letters/design/photography/bfa-photography/) | all automated checks passed |
| verified | [BS in Biochemistry](https://catalog.csus.edu/colleges/natural-sciences-mathematics/chemistry/bs-in-biochemistry/) | all automated checks passed |
| verified | [BS in Business Administration (Accountancy)](https://catalog.csus.edu/colleges/business-administration/accounting/bs-in-business-administration-accountancy/) | all automated checks passed |
| verified | [BS in Business Administration (Business Analytics)](https://catalog.csus.edu/colleges/business-administration/information-systems-and-business-analytics/bs-in-business-administration-business-analytics/) | all automated checks passed |
| verified | [BS in Business Administration (Entrepreneurship)](https://catalog.csus.edu/colleges/business-administration/strategy-and-entrepreneurship/bs-in-business-administration-entrepreneurship/) | all automated checks passed |
| verified | [BS in Business Administration (General Management)](https://catalog.csus.edu/colleges/business-administration/strategy-and-entrepreneurship/bs-in-business-administration-general-management/) | all automated checks passed |
| verified | [BS in Business Administration (Management Information Systems)](https://catalog.csus.edu/colleges/business-administration/information-systems-and-business-analytics/bs-in-business-administration-management-information-systems/) | all automated checks passed |
| verified | [BS in Business Administration (Marketing)](https://catalog.csus.edu/colleges/business-administration/marketing-and-supply-chain-management/bs-in-business-administration-marketing/) | all automated checks passed |
| verified | [BS in Business Administration (Supply Chain Management)](https://catalog.csus.edu/colleges/business-administration/marketing-and-supply-chain-management/bs-in-business-administration-supply-chain-management/) | all automated checks passed |
| verified | [BS in Career and Technical Studies](https://catalog.csus.edu/colleges/education/undergraduate-studies-education/bs-in-career-and-technical-studies/) | all automated checks passed |
| verified | [BS in Chemistry](https://catalog.csus.edu/colleges/natural-sciences-mathematics/chemistry/bs-in-chemistry/) | all automated checks passed |
| verified | [BS in Communication Sciences and Disorders](https://catalog.csus.edu/colleges/health-human-services/communication-sciences-disorders/bs-in-communication-sciences-and-disorders/) | all automated checks passed |
| verified | [BS in Computer Science](https://catalog.csus.edu/colleges/engineering-computer-science/computer-science/bs-in-computer-science/) | all automated checks passed |
| verified | [BS in Family and Consumer Sciences](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/family-consumer-sciences/bs-in-family-and-consumer-sciences/) | all automated checks passed |
| verified | [BS in Fashion Merchandising and Management](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/family-consumer-sciences/bs-in-fashion-merchandising-management/) | all automated checks passed |
| verified | [BS in Health Services Administration](https://catalog.csus.edu/colleges/health-human-services/public-health/bs-in-health-services-administration/) | all automated checks passed |
| verified | [BS in Kinesiology (Physical Education Teacher Education)](https://catalog.csus.edu/colleges/health-human-services/kinesiology/bs-in-kinesiology-physical-education/) | all automated checks passed |
| verified | [BS in Nutrition and Food](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/nutrition-food-dietetics/bs-nutrition-food/) | all automated checks passed |
| verified | [BS in Public Health (Health Informatics and Data Science)](https://catalog.csus.edu/colleges/health-human-services/public-health/bs-in-public-health-health-informatics-data-science/) | all automated checks passed |
| verified | [BS in Public Health (Health Promotion)](https://catalog.csus.edu/colleges/health-human-services/public-health/bs-in-public-health-health-promotion/) | all automated checks passed |
| verified | [BS in Public Health (Occupational Safety and Health)](https://catalog.csus.edu/colleges/health-human-services/public-health/bs-in-public-health-occupational-safety-and-health/) | all automated checks passed |
| verified | [BS in Women's and Gender Studies](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/womens-studies/womens-gender-studies/) | all automated checks passed |
| partial | [BA in Anthropology (Culture, Language and Society)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/anthropology/ba-in-anthropology-culture-language-and-society/) | 1 option(s) need review |
| partial | [BA in Anthropology (Integrative Anthropology)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/anthropology/ba-in-anthropology-integrative-anthropology/) | 2 requirement group(s) need review; 1 option(s) need review; 3 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in Art](https://catalog.csus.edu/colleges/arts-letters/art/ba-in-art/) | 2 requirement group(s) need review |
| partial | [BA in Arts and Letters](https://catalog.csus.edu/colleges/arts-letters/ba-in-arts-and-letters/) | 5 requirement group(s) need review; published major units: not_computable |
| partial | [BA in Asian Studies](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/asian-studies/ba-asian-studies/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Chemistry (Biochemistry)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/chemistry/ba-in-chemistry-biochemistry/) | 3 requirement group(s) need review; published major units: mismatch |
| partial | [BA in Chemistry (Forensic Chemistry)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/chemistry/ba-in-chemistry-forensic-chemistry/) | 1 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in Chemistry (General)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/chemistry/ba-in-chemistry-general/) | 1 requirement group(s) need review |
| partial | [BA in Child and Adolescent Development (Educational Contexts)](https://catalog.csus.edu/colleges/education/undergraduate-studies-education/ba-child-adolescent-development-educational-contexts/) | 1 requirement group(s) need review; published major units: mismatch |
| partial | [BA in Child and Adolescent Development (Social and Community Contexts)](https://catalog.csus.edu/colleges/education/undergraduate-studies-education/ba-child-adolescent-development-social-community-contexts/) | 4 requirement group(s) need review; 4 option(s) need review; 4 course reference(s) not in the course catalog |
| partial | [BA in Communication Studies (Culture and Advocacy)](https://catalog.csus.edu/colleges/arts-letters/communication-studies/communication-studies/ba-communication-studies-culture-advocacy/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Communication Studies (General Communication)](https://catalog.csus.edu/colleges/arts-letters/communication-studies/communication-studies/ba-in-communication-studies-general-communication/) | 1 requirement group(s) need review |
| partial | [BA in Communication Studies (Identity, Health, and Personal Relationships)](https://catalog.csus.edu/colleges/arts-letters/communication-studies/communication-studies/ba-communication-studies-identity-health-personal-relationships/) | 1 requirement group(s) need review |
| partial | [BA in Communication Studies (Work/Life and Organizational Communication)](https://catalog.csus.edu/colleges/arts-letters/communication-studies/communication-studies/ba-communication-studies-work-life-organizational-communication/) | 1 requirement group(s) need review |
| partial | [BA in Dance](https://catalog.csus.edu/colleges/arts-letters/theatre-dance/ba-in-dance/) | 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in Design Studies](https://catalog.csus.edu/colleges/arts-letters/design/ba-design-studies/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Earth Science](https://catalog.csus.edu/colleges/natural-sciences-mathematics/geology/ba-earth-science/) | 1 option(s) need review; 1 course reference(s) not in the course catalog; 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in English](https://catalog.csus.edu/colleges/arts-letters/english/ba-in-english/) | 1 requirement group(s) need review; 1 printed table/section unit total(s) differ from the modeled sum; published major units: mismatch |
| partial | [BA in Environmental Studies](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/environmental-studies/ba-in-environmental-studies/) | 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in Ethnic Studies (Asian American Studies)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/ethnic-studies/ba-in-ethnic-studies-asian-american-studies/) | 2 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Ethnic Studies (Chicanx/Latinx Studies)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/ethnic-studies/ba-in-ethnic-studies-chicanx-studies/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Ethnic Studies (General)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/ethnic-studies/ba-in-ethnic-studies/) | 3 option(s) need review; 2 course reference(s) not in the course catalog |
| partial | [BA in Ethnic Studies (Native-American Studies)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/ethnic-studies/ba-in-ethnic-studies-native-american-studies/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Ethnic Studies (Pan African Studies)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/ethnic-studies/ba-in-ethnic-studies-pan-african-studies/) | 4 option(s) need review; 3 course reference(s) not in the course catalog |
| partial | [BA in Ethnic Studies (Teachers in Bilingual Education)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/ethnic-studies/ba-in-ethnic-studies-teacher-bilingual-education/) | 2 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Ethnic Studies (Teachers in Urban Settings)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/ethnic-studies/ba-in-ethnic-studies-teacher-urban-settings/) | 2 option(s) need review; 1 course reference(s) not in the course catalog; 2 printed table/section unit total(s) differ from the modeled sum; published major units: mismatch |
| partial | [BA in Film (Digital Film/Video Production)](https://catalog.csus.edu/colleges/arts-letters/communication-studies/film/ba-in-film-digital-film-video-production/) | 1 requirement group(s) need review; 3 option(s) need review; 2 course reference(s) not in the course catalog; 3 printed table/section unit total(s) differ from the modeled sum; published major units: mismatch |
| partial | [BA in Film (Film Studies)](https://catalog.csus.edu/colleges/arts-letters/communication-studies/film/ba-in-film-film-studies/) | 1 requirement group(s) need review; 1 option(s) need review; 1 course reference(s) not in the course catalog; 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in Fine and Creative Arts (Art Education)](https://catalog.csus.edu/colleges/arts-letters/art/ba-in-fine-and-creative-arts-art-education/) | 2 requirement group(s) need review |
| partial | [BA in French](https://catalog.csus.edu/colleges/arts-letters/world-languages-literatures/french/ba-in-french/) | 1 requirement group(s) need review; published major units: not_computable |
| partial | [BA in Geography (Geographic Information Science)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/geography/ba-in-geography-geographic-information-science/) | 1 printed table/section unit total(s) differ from the modeled sum |
| partial | [BA in Geography (Human Geography)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/geography/ba-in-geography-human-geography/) | 1 requirement group(s) need review |
| partial | [BA in Geography (Metropolitan Area Planning)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/geography/ba-in-geography-metropolitan-area-planning/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in History](https://catalog.csus.edu/colleges/arts-letters/history/ba-in-history/) | 2 requirement group(s) need review; 2 option(s) need review; 2 course reference(s) not in the course catalog |
| partial | [BA in Humanities](https://catalog.csus.edu/colleges/arts-letters/humanities-religious-studies/ba-in-humanities/) | 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in Humanities (Religious Studies)](https://catalog.csus.edu/colleges/arts-letters/humanities-religious-studies/ba-in-humanities-religious-studies/) | 2 option(s) need review; 2 course reference(s) not in the course catalog; published major units: overlap |
| partial | [BA in International Relations](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/political-science/ba-international-relations/) | 1 requirement group(s) need review |
| partial | [BA in Liberal Studies](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/liberal-studies/ba-in-liberal-studies/) | 4 option(s) need review; 4 course reference(s) not in the course catalog; 3 printed table/section unit total(s) differ from the modeled sum |
| partial | [BA in Music](https://catalog.csus.edu/colleges/arts-letters/music/ba-in-music/) | 1 requirement group(s) need review; 3 option(s) need review; 3 course reference(s) not in the course catalog; published major units: mismatch |
| partial | [BA in Philosophy (Honors)](https://catalog.csus.edu/colleges/arts-letters/philosophy/ba-in-philosophy-honors/) | 1 requirement group(s) need review |
| partial | [BA in Physics](https://catalog.csus.edu/colleges/natural-sciences-mathematics/physics-astronomy-physical-science/physics/ba-in-physics/) | 1 requirement group(s) need review; 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Physics (Teacher Preparation)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/physics-astronomy-physical-science/physics/ba-in-physics-teacher-preparation/) | 2 requirement group(s) need review; 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BA in Political Science](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/political-science/ba-political-science/) | 1 requirement group(s) need review |
| partial | [BA in Political Science and Journalism](https://catalog.csus.edu/colleges/arts-letters/communication-studies/journalism/ba-political-science-journalism/) | 1 option(s) need review; 1 course reference(s) not in the course catalog; conflicting duplicate program page |
| partial | [BA in Political Science and Journalism](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/political-science/ba-political-science-journalism/) | conflicting duplicate program page |
| partial | [BA in Psychology](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/psychology/ba-in-psychology/) | 1 requirement group(s) need review; 1 option(s) need review; 1 course reference(s) not in the course catalog; 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BA in Social Work](https://catalog.csus.edu/colleges/health-human-services/social-work/ba-in-social-work/) | 2 printed table/section unit total(s) differ from the modeled sum |
| partial | [BA in Sociology](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/sociology/ba-in-sociology/) | 1 requirement group(s) need review; published major units: mismatch |
| partial | [BA in Spanish](https://catalog.csus.edu/colleges/arts-letters/world-languages-literatures/spanish/ba-in-spanish/) | 2 requirement group(s) need review |
| partial | [BA in Theatre](https://catalog.csus.edu/colleges/arts-letters/theatre-dance/ba-in-theatre/) | 1 option(s) need review; 1 course reference(s) not in the course catalog; 2 printed table/section unit total(s) differ from the modeled sum; published major units: mismatch |
| partial | [BFA in Architecture Studies](https://catalog.csus.edu/colleges/arts-letters/design/interior-architecture/bfa-architecture-studies/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BFA in Graphic Design](https://catalog.csus.edu/colleges/arts-letters/design/graphic-design/bfa-in-graphic-design/) | 1 requirement group(s) need review; 2 option(s) need review; 2 course reference(s) not in the course catalog |
| partial | [BFA in Studio Art](https://catalog.csus.edu/colleges/arts-letters/art/bfa-in-studio-art/) | 1 option(s) need review |
| partial | [BS in Biological Science (Biomedical Sciences)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/biological-sciences/bs-in-biological-science-biomedical-sciences/) | 1 option(s) need review |
| partial | [BS in Biological Science (Cell and Molecular Biology)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/biological-sciences/bs-in-biological-science-cell-and-molecular-biology/) | 1 option(s) need review |
| partial | [BS in Biological Science (Clinical Laboratory Sciences)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/biological-sciences/bs-in-biological-science-clinical-laboratory-sciences/) | 1 option(s) need review |
| partial | [BS in Biological Science (Ecology, Evolution, and Conservation)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/biological-sciences/bs-in-biological-science-ecology-evolution-and-conservation/) | 1 option(s) need review |
| partial | [BS in Biological Science (General Biology)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/biological-sciences/bs-in-biological-science-general-biology/) | 1 option(s) need review |
| partial | [BS in Biological Science (Microbiology)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/biological-sciences/bs-in-biological-science-microbiology/) | 1 requirement group(s) need review; 1 option(s) need review |
| partial | [BS in Business Administration (AI Management)](https://catalog.csus.edu/colleges/business-administration/information-systems-and-business-analytics/bs-in-business-administration-ai-management/) | published major units: mismatch |
| partial | [BS in Business Administration (Finance)](https://catalog.csus.edu/colleges/business-administration/finance/bs-in-business-administration-finance/) | 1 requirement group(s) need review |
| partial | [BS in Business Administration (International Business)](https://catalog.csus.edu/colleges/business-administration/strategy-and-entrepreneurship/bs-in-business-administration-international-business/) | 6 requirement group(s) need review; 1 printed table/section unit total(s) differ from the modeled sum; published major units: mismatch |
| partial | [BS in Business Administration (Management of Human Resources & Organizational Behavior)](https://catalog.csus.edu/colleges/business-administration/management-and-organization/bs-in-business-administration-management-of-human-resources-organizational-behavior/) | published major units: mismatch |
| partial | [BS in Civil Engineering](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-civil/bs-in-civil-engineering/) | published major units: mismatch |
| partial | [BS in Computer Engineering](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-computer-engineering/bs-in-computer-engineering/) | 2 requirement group(s) need review; 1 printed table/section unit total(s) differ from the modeled sum; published major units: mismatch |
| partial | [BS in Construction Management](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-construction-management/bs-in-construction-management/) | 1 requirement group(s) need review |
| partial | [BS in Criminal Justice](https://catalog.csus.edu/colleges/health-human-services/criminal-justice/bs-in-criminal-justice/) | 2 option(s) need review; 2 course reference(s) not in the course catalog |
| partial | [BS in Electrical and Electronic Engineering](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-electrical-electronic/bs-in-electrical-and-electronic-engineering/) | 4 requirement group(s) need review; published major units: not_computable |
| partial | [BS in Environmental Studies](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/environmental-studies/bs-in-environmental-studies/) | published major units: overlap |
| partial | [BS in Exercise Science (Clinical Exercise & Rehabilitation Specialist)](https://catalog.csus.edu/colleges/health-human-services/kinesiology/bs-in-exercise-science-clinical-exercise-rehabilitation-specialist/) | 1 requirement group(s) need review |
| partial | [BS in Exercise Science (Health Fitness/Strength Conditioning)](https://catalog.csus.edu/colleges/health-human-services/kinesiology/bs-in-exercise-science-health-fitness-strength-conditioning/) | 1 requirement group(s) need review |
| partial | [BS in Family Studies and Human Development](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/family-consumer-sciences/bs-family-studies-and-human-development/) | 2 requirement group(s) need review; 1 option(s) need review; 1 course reference(s) not in the course catalog; 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BS in Geology](https://catalog.csus.edu/colleges/natural-sciences-mathematics/geology/bs-in-geology/) | 1 requirement group(s) need review; 4 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BS in Geology (Environmental Geology)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/geology/bs-in-geology-environmental-geology/) | 1 requirement group(s) need review |
| partial | [BS in Gerontology](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/gerontology/bs-in-gerontology/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BS in Health Science](https://catalog.csus.edu/colleges/health-human-services/allied-health-sciences/bs-health-science/) | 1 requirement group(s) need review; 20 option(s) need review; 20 course reference(s) not in the course catalog |
| partial | [BS in Hospitality and Tourism Management](https://catalog.csus.edu/colleges/health-human-services/public-health/bs-in-hospitality-and-tourism-management/) | 1 requirement group(s) need review; 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BS in Kinesiology (Athletic Administration)](https://catalog.csus.edu/colleges/health-human-services/kinesiology/bs-in-kinesiology-athletic-administration/) | 1 requirement group(s) need review; 14 option(s) need review; 13 course reference(s) not in the course catalog |
| partial | [BS in Kinesiology (Athletic Care)](https://catalog.csus.edu/colleges/health-human-services/kinesiology/bs-in-kinesiology-athletic-care/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BS in Kinesiology (Athletic Coaching Education)](https://catalog.csus.edu/colleges/health-human-services/kinesiology/bs-in-kinesiology-athletic-coaching-education/) | 3 option(s) need review; 2 course reference(s) not in the course catalog |
| partial | [BS in Kinesiology (Physical Activity and Wellness)](https://catalog.csus.edu/colleges/health-human-services/kinesiology/bs-in-kinesiology-physical-activity-and-wellness/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [BS in Mechanical Engineering](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-mechanical/bs-in-mechanical-engineering/) | published major units: mismatch |
| partial | [BS in Nursing (Pre-Licensure)](https://catalog.csus.edu/colleges/health-human-services/nursing/bachelor-of-nursing-pre-licensure/) | 8 requirement group(s) need review; published major units: mismatch |
| partial | [BS in Nutrition and Food (Dietetics)](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/nutrition-food-dietetics/bs-nutrition-food-dietetics/) | 1 printed table/section unit total(s) differ from the modeled sum |
| partial | [BS in Physics](https://catalog.csus.edu/colleges/natural-sciences-mathematics/physics-astronomy-physical-science/physics/bs-in-physics/) | 2 requirement group(s) need review |
| partial | [BS in Physics (Applied Physics)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/physics-astronomy-physical-science/physics/bs-in-physics-applied-physics/) | 2 requirement group(s) need review |
| partial | [BS in Physics (Biophysics)](https://catalog.csus.edu/colleges/natural-sciences-mathematics/physics-astronomy-physical-science/physics/bs-physics-biophysics/) | 2 requirement group(s) need review; 4 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BS in Psychology](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/psychology/bs-in-psychology/) | 1 requirement group(s) need review; 1 option(s) need review; 2 printed table/section unit total(s) differ from the modeled sum; published major units: overlap |
| partial | [BS in Statistics](https://catalog.csus.edu/colleges/natural-sciences-mathematics/mathematics-statistics/bs-in-statistics/) | 2 option(s) need review |
| partial | [BS in Therapeutic Health and Recreation](https://catalog.csus.edu/colleges/health-human-services/allied-health-sciences/bs-in-therapeutic-health-recreation/) | 38 option(s) need review; 38 course reference(s) not in the course catalog |
| partial | [Bachelor of Music (Instrumental)](https://catalog.csus.edu/colleges/arts-letters/music/bachelor-of-music-instrumental/) | 4 requirement group(s) need review; 3 option(s) need review; 3 course reference(s) not in the course catalog |
| partial | [Bachelor of Music (Jazz Studies)](https://catalog.csus.edu/colleges/arts-letters/music/bachelor-of-music-jazz-studies/) | 1 requirement group(s) need review; 6 option(s) need review; 1 printed table/section unit total(s) differ from the modeled sum |
| partial | [Bachelor of Music (Keyboard)](https://catalog.csus.edu/colleges/arts-letters/music/bachelor-of-music-keyboard/) | 1 option(s) need review; 1 course reference(s) not in the course catalog |
| partial | [Bachelor of Music (Music Education)](https://catalog.csus.edu/colleges/arts-letters/music/bachelor-of-music-music-education/) | 3 option(s) need review; 3 course reference(s) not in the course catalog |
| partial | [Bachelor of Music (Theory/Composition)](https://catalog.csus.edu/colleges/arts-letters/music/bachelor-of-music-theory-composition/) | 2 option(s) need review; 2 course reference(s) not in the course catalog |
| partial | [Bachelor of Music (Voice)](https://catalog.csus.edu/colleges/arts-letters/music/bachelor-of-music-voice/) | 4 option(s) need review; 4 course reference(s) not in the course catalog |
| partial | [Blended BS/MS in Civil Engineering](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-civil/blended-bs-ms-civil-engineering/) | 8 requirement group(s) need review; 4 option(s) need review; 2 printed table/section unit total(s) differ from the modeled sum; published major units: not_computable |
| partial | [Blended BS/MS in Computer Science](https://catalog.csus.edu/colleges/engineering-computer-science/computer-science/blended-bs-ms-computer-science/) | 2 requirement group(s) need review; 1 option(s) need review |
| partial | [Blended BS/MS in Electrical and Electronic Engineering](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-electrical-electronic/blended-bs-ms-electrical-engineering/) | 5 requirement group(s) need review; 9 option(s) need review; 2 printed table/section unit total(s) differ from the modeled sum; published major units: mismatch |
| partial | [RN-BSN (Track B)](https://catalog.csus.edu/colleges/health-human-services/nursing/rn-bsn-track-b/) | 1 requirement group(s) need review |
| partial | [RN-BSN and ADN-BSN Collaborative Tracks](https://catalog.csus.edu/colleges/health-human-services/nursing/rn-bsn-and-adn-bsn-collaborative-tracks/) | 1 requirement group(s) need review |
| no_structured_requirements | [Blended BS/MS in Mechanical Engineering Program](https://catalog.csus.edu/colleges/engineering-computer-science/engineering-mechanical/blended-bs-ms-in-mechanical-engineering-program/) | page publishes no requirement tables; its requirements are stated as text only (18 rule(s) in program_rule) |
| no_structured_requirements | [Interdisciplinary Studies](https://catalog.csus.edu/colleges/social-sciences-interdisciplinary-studies/interdisciplinary-studies/) | page publishes no requirement tables and no requirement statements (description and contact information only) |
| no_structured_requirements | [Special Major (Undergraduate)](https://catalog.csus.edu/colleges/academic-affairs/special-major-minor/special-major-undergraduate/) | page publishes no requirement tables; its requirements are stated as text only (20 rule(s) in program_rule) |

## Sources

- [Sacramento State 2026-2027 University Catalog](https://catalog.csus.edu/)
- [Colleges (program navigation)](https://catalog.csus.edu/colleges/)
- [Official program index](https://catalog.csus.edu/programs/)
- [Courses A-Z](https://catalog.csus.edu/courses-a-z/)
- [General Education](https://catalog.csus.edu/colleges/academic-affairs/general-education/)
- [Baccalaureate Degree Requirements](https://catalog.csus.edu/baccalaureate-degree-requirements/)
- [BS in Computer Science (example program)](https://catalog.csus.edu/colleges/engineering-computer-science/computer-science/bs-in-computer-science/)

Every program page URL is listed in `program_sources.csv` and in `source_document`.
