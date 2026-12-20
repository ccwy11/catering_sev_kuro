# Prompt: turn a menu into rows for the catering sheet

Copy everything below the line into an AI agent (Claude, etc.) and attach or link the menu
(PDF, photo, or Eats365 page). Paste the result into the **items** tab of the Google Sheet, under the last row.

---

You are converting a restaurant menu into rows for our catering order sheet. Output **only** a tab-separated
table (TSV) with exactly this header row and column order, so it can be pasted straight into Google Sheets:

```
id	shop	category	name	name_zh	description	description_zh	portion	serves	price	kind	tags	option_groups	available	catering_only	sort	image_url	source	notes
```

## Rules

1. **One row per orderable size.** If an item comes as "1 pax / 6 pax / 12 pax", output three rows with the same
   names, different `portion`, `serves` and `price`, and ids ending `-6`, `-12`.
2. **id**: lowercase-with-dashes, unique, prefixed by brand: `sv-` for SEVENS, `kk-` for KURO KARE.
   Add `cat-` for catering-menu items, e.g. `sv-cat-set-salmon`, `kk-cat-curry-beef-6`.
3. **shop**: `sevens` or `kuro`.
4. **category**: the menu's section heading, English + Chinese if both exist, e.g. `Soups 原盅燉湯`.
5. **name / name_zh**: copy exactly as printed (keep `·`, `w/`, `&`). Leave `name_zh` empty if there is no Chinese.
6. **description / description_zh**: what's included or the short blurb, as printed. Use `｜` between components.
7. **portion**: as printed: `1 pax`, `3 pcs`, `1 cup`, `1 jar`, `Platter · 6 pax`, `Whole (6 pax)`.
8. **serves**: number of people the row feeds (1 for individual items, 6 or 12 for platters).
9. **price**: HKD number only, no `$`. If there is no price, leave it empty and write `price missing` in `notes`.
10. **kind**, choose one:
    - `main`: a set / rice / curry / noodle that counts as one person's meal
    - `snack`: a single-portion side or small bite
    - `soup`: individual soup
    - `drink`: an individual drink (incl. soy milk / tea)
    - `dessert`: an individual dessert or fruit cup
    - `extra`: add-ons like sauces or extra rice
    - `share`: anything for the group (platters, whole chicken, 6/12-pax sizes)
11. **tags**: allergen/diet codes separated by `;`, only from:
    `vegetarian` 🌱, `vegan` 🌿, `seafood` 🦐, `nuts` 🥜, `soy` 🫘, `dairy` 🥛, `gluten_free` 🌾, `alcohol` 🍶.
    Map the menu's icons to these. If you see an icon not in this list, don't guess: put it in `notes`.
12. **option_groups**: leave empty unless the item is build-your-own (then say so in `notes`; we set it up by hand).
13. **available**: `TRUE`. **catering_only**: `TRUE` if from the catering menu, `FALSE` if from the regular (Eats365) menu.
14. **sort**: number in menu order. Start at 10 and step by 10 within each section; jump by 100 for a new section
    (sizes of the same item: 200, 201, 202).
15. **image_url**: empty. **source**: the file/page name you read, e.g. `KURO KARE Catering Menu V1 (PDF)`.
16. **notes**: anything uncertain (unclear price, unknown icon, sold-out marks). Otherwise empty.

Do not invent items, prices or translations. If something is unreadable, still output the row and explain in `notes`.

After the table, list in plain text any rows you were unsure about.

## Example rows

```
sv-cat-set-salmon	sevens	Catering Sets 定食	Grilled Salmon Set	香烤三文魚定食	Grilled Salmon｜Grilled Seasonal Vegetables｜Tofu w/ Sesame Sauce｜Jasmine Rice	香烤三文魚｜慢烤時蔬｜日式胡麻豆腐｜茉莉香米	1 pax	1	98	main	seafood		TRUE	TRUE	10		SEVENS Corporate Catering Menu V2 (PDF)	
sv-cat-siumai	sevens	Snacks & Platters 精緻小食	Handmade Pork Siu Mai	手工豬肉燒賣			3 pcs	1	38	snack			TRUE	TRUE	220		SEVENS Corporate Catering Menu V2 (PDF)	
sv-cat-siumai-6	sevens	Snacks & Platters 精緻小食	Handmade Pork Siu Mai	手工豬肉燒賣			Platter · 6 pax	6	208	share			TRUE	TRUE	221		SEVENS Corporate Catering Menu V2 (PDF)	
```
