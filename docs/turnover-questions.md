# New Site Turnover Survey · question map

**Version 1 contains all 46 original questions and the new backflow check, ID 50.** The inspection follows the walk around the site. The Excel report keeps the source workbook's row order, including IDs 46 and 45 near the CO2 questions. The original IDs omit 40, 42 and 44. Date and survey type are metadata in cells B1 and B2.

**For review.** The two potable well prompts, IDs 31 and 48, are separate answers and can have separate notes. Both appear together on the phone and retain their original Excel rows. The source has no answer list for ID 46. The phone and completed form use Yes or No when the tank is outside.

[Phone walkthrough](turnover-walkthrough.md) · [Baseline template](../src/turnover_template.json) · [Export tests](../tests/test_turnover_exports.py)

## Reading the map

The last column shows when a question applies. A dash means it is independent of other answers. The 13 conditional questions reduce the minimum applicable count to 34. Changing a parent response removes any newly inapplicable answer and note from the current inspection. Explicit zero is valid in every quantity field. Choosing No for a restaurant affects only its type.

### 1. Store & participation

| ID | Excel row | Question on phone | Input | Applies when |
|---:|---:|---|---|---|
| 1 | 4 | Store number | Five digits as text | — |
| 2 | 5 | Store address | Street address | — |
| 3 | 6 | Is the store franchise or corporate? | Franchise / Corporate | — |
| 4 | 7 | Has the franchise opted into landscaping? | Yes / No | Q3 = Franchise |
| 5 | 8 | Has the franchise opted into pest control? | Yes / No | Q3 = Franchise |
| 6 | 9 | Has the franchise opted into non-equipment maintenance? | Yes / No | Q3 = Franchise |

### 2. Grounds & landscaping

| ID | Excel row | Question on phone | Input | Applies when |
|---:|---:|---|---|---|
| 12 | 17 | Number of trees, excluding palms | Whole number ≥ 0 | — |
| 13 | 18 | Number of palm trees | Whole number ≥ 0 | — |
| 14 | 19 | Are the trees staked? | Yes / No | — |
| 15 | 20 | Is there a retention pond on site? | Yes / No | — |
| 16 | 21 | Retention pond location | Front / Back / Side / Multiple | Q15 = Yes |
| 17 | 22 | Is there a side lot? | Yes / No | — |
| 18 | 23 | Side lot location | Left / Right / Rear | Q17 = Yes |
| 19 | 24 | Does the property have mulch or rock? | Mulch / Rock | — |
| 20 | 25 | Does the property have irrigation? | Yes / No | — |
| 21 | 26 | Irrigation status | Started / Shutdown | Q20 = Yes |

### 3. Exterior equipment & utilities

| ID | Excel row | Question on phone | Input | Applies when |
|---:|---:|---|---|---|
| 10 | 13 | CO2 tank location | Inside / Outside | — |
| 46 | 14 | Is the outside CO2 tank caged or secured? | Yes / No | Q10 = Outside |
| 11 | 15 | CO2 provider | Airgas / NuCO2 / Reliant / Other | — |
| 45 | 16 | Is there a CO2 monitoring device? | Yes / No | — |
| 29 | 34 | Number of HVAC units | Whole number ≥ 0 | — |
| 30 | 35 | HVAC unit location | Roof / Ground / Mixed | — |
| 38 | 43 | Does the site have canopy suppression? | Yes / No | — |
| 41 | 45 | Number of fire extinguishers outside | Whole number ≥ 0 | — |
| 50 | 50 | Does this site have backflows? | Yes / No | — |

### 4. Water & environmental systems

| ID | Excel row | Question on phone | Input | Applies when |
|---:|---:|---|---|---|
| 7 | 10 | Does the store have a grease trap? | Yes / No | — |
| 8 | 11 | Grease trap type | Internal / External | Q7 = Yes |
| 9 | 12 | Grease trap size | Small / Medium / Large | Q7 = Yes |
| 31 | 36 | Is there a potable well on site? | Yes / No | — |
| 48 | 48 | Potable wells on site? | Yes / No | — |
| 32 | 37 | Does the property have a stormwater system? | Yes / No | — |
| 33 | 38 | Stormwater requirements | Inspection / Permits / Maintenance | Q32 = Yes |
| 34 | 39 | Does the property have a wastewater system? | Yes / No | — |
| 35 | 40 | Wastewater requirements | Inspection / Permits / Maintenance | Q34 = Yes |
| 36 | 41 | Does the property have a septic system? | Yes / No | — |
| 37 | 42 | Septic requirements | Inspection / Pumping / Permits | Q36 = Yes |
| 49 | 49 | Does the site have an oil-water separator? | Yes / No | — |

### 5. Interior equipment & restaurant

| ID | Excel row | Question on phone | Input | Applies when |
|---:|---:|---|---|---|
| 22 | 27 | Does the store have a restaurant? | Yes / No | — |
| 23 | 28 | Restaurant type | Quick Serve / Full Kitchen | Q22 = Yes |
| 24 | 29 | Does the store have a hood? | Yes / No | — |
| 25 | 30 | Does the store have a kitchen suppression system? | Yes / No | — |
| 26 | 31 | Does the store have a fryer? | Yes / No | — |
| 28 | 33 | Does the store have an elevator? | Yes / No | — |
| 47 | 47 | Does the store have water filtration? | Yes / No | — |

### 6. Fire & life safety

| ID | Excel row | Question on phone | Input | Applies when |
|---:|---:|---|---|---|
| 27 | 32 | Does the store have a fire monitoring or alarm system? | Yes / No | — |
| 39 | 44 | Number of fire extinguishers inside | Whole number ≥ 0 | — |
| 43 | 46 | Number of emergency exit signs | Whole number ≥ 0 | — |

## Download examples

These downloads were generated by the API in a disposable PostgreSQL workspace using fictional data. The two individual files describe the same inspection. The filtered workbook includes that inspection and a second site recorded during a different year.

- [Store 20405 · Excel](turnover/examples/Store_20405_NTI_Survey_2027-01-12.xlsx)
- [Store 20405 · PDF](turnover/examples/Store_20405_NTI_Survey_2027-01-12.pdf)
- [Management · filtered Excel](turnover/examples/New_Site_Turnover_Surveys.xlsx)

The individual Excel report uses the original **Survey** sheet name and four-column layout. It preserves the five-digit store number as text and the visit date and quantities as typed cells. The first two rows also identify the surveying ASM and locality. Version 1 of the example matched all 46 original IDs and question labels, the four column headings and every original dropdown list in the supplied workbook. Styling, widths and print settings were updated. No private path or copy of the submitted workbook is required at runtime.

PDF follows the walkthrough order, with the original IDs beside each question. The representative PDF covers two US Letter pages. All notes use the space beneath their answers. Page breaks repeat the section header and identify a continuing note when needed. For unusually long notes, use the PDF for printing or the Excel formula bar to inspect the entire cell. Excel limits the height of a displayed row.

## Revised questionnaires

Publishing an Admin change creates another template version. Existing inspections keep their own questions, answer types and response rules. An individual download uses the template saved with that inspection. The original Excel wording is preserved on unchanged baseline questions. Edited prompts use their published wording.

Moving a question in Admin changes the order on the phone and in the PDF. Excel keeps its separate submission order. A new question gets a new ID at the end of the submission list. Removing a question leaves it in earlier inspections.

Only applicable required questions count toward completion. A note can be saved even when the ASM leaves an optional answer blank. Text responses can span multiple lines. PDF continues long responses and notes on the next page with the question ID.

| Report label | Meaning |
|---|---|
| Unanswered | An applicable required response is missing from a draft. |
| Optional — unanswered | The question applied and could be left blank. |
| Not applicable | The answer that would make this follow-up applicable was absent. |
| Not in template | This version did not contain that question ID. |

The consolidated **Surveys** sheet identifies the template version and uses the most recent included wording for each question ID. Earlier IDs that have since been removed appear after the more recent questions. Managed downloads contain completed inspections only.

Join the **Notes** sheet to **Surveys** by survey ID, which distinguishes repeated surveys of one location. A mixed-version export also includes a **Templates** sheet with the question text for each version and ID. Review that sheet when comparing results after a wording change.

## Verification

The disposable API tests independently compare individual Excel cells, PDF content, consolidated answer columns and the separate notes sheet against stored survey data. The cases include 47 answered questions with a note on each, a corporate inspection with 34 answers and 13 omitted follow-ups, a leading-zero store number, a leap-day date, zero quantities, a filtered date range and a draft excluded from management downloads. Separate checks cover long notes, interrupted spreadsheet cleanup, a 500-character multiline response, optional blanks, type changes, reordering and an admin publishing a revised form with an addition, edit and removal.

A separate local renderer run used 15,000 fictional surveys across 30 ASM labels and three years. It produced 15,000 survey rows and 45,000 note rows in a 4,177,828-byte workbook. Generation took 16.764 seconds with 45 MiB peak process memory, rounded down. A separate reader confirmed the two sheet counts, store identifier and ASM label on each survey row. This single observation excludes database reads, network transfer and browser rendering.
