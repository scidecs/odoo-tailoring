# Tailoring & Boutique

Measurements, orders, workshop stages, trials, fabric, delivery bills and tailor pay for tailors, boutiques and
made-to-measure workshops, inside Odoo. Free, LGPL-3, for Odoo 17, 18, 19 and 20, Community and Enterprise.
Published by [Scidecs](https://www.scidecs.com).

## Install

Copy `scidecs_tailoring` into your addons folder, restart Odoo, update the apps list and install **Tailoring & Boutique**.
Invoicing and Inventory are installed with it. Set up a chart of accounts before you take money.
The user *Administrator* gets the role *Shop Manager*; give roles to others in their user form.

## Set up

1. **Settings > Shops.** Usual days to delivery, advance, urgent extra, discount limit, terms on the slip, messages.
2. **Today.** On an empty database, *Load Starter List* adds common garments with measurements, designs and steps. Set prices and taxes.
3. **Settings > Pay Plans.** Per piece, salary or both, with rates by garment and step.
4. **Team > Tailors and Job Workers.** What each person does, the pay plan, and an Odoo user if they should see their own work.
5. **Today > New Order.** Then print the tags.

## How it works

- **Order.** One customer, a line for each garment with person, measurements, design, fabric and price. An advance is an Odoo payment.
- **Workshop.** Each garment has steps. Finishing a step moves the garment on and notes the pay. Scan the tag to find it.
- **Trial.** It fits, or what to change. A change opens an alteration, with or without a charge.
- **Sent out.** Work done outside goes on a slip with a due date and comes back piece by piece.
- **Delivery.** Hand over what is ready. An Odoo invoice for exactly those garments is posted and matched with the payments.
- **Pay.** A statement adds salary, piece work, commission and the guaranteed minimum, and takes off advances.
  *Confirm* posts a journal entry.

## Rules worth knowing

| Subject | Rule |
|---|---|
| Measurements in use | Locked while a garment is in work. Copy the set to today to correct a value |
| Order without measurements | Allowed, and shown in yellow until they are chosen |
| Fabric from stock | Leaves stock when the step that cuts fabric is finished, with the metres used |
| Trims | Leave stock when the garment is ready |
| Counter sales | Leave stock when delivered |
| Stage of a garment | The first step that is still open. Moving a garment back opens the step again and takes back its pay |
| Part delivery | Own invoice for each delivery. The advance is used first |
| Order total | What was invoiced plus what is still open, so rounding never leaves a small rest |
| Pay later | Up to the limit of the customer. Above it a manager |
| Rates | Garment and step first, then garment, then step, then a rate for everything |
| Refund | Managers only. Credit note for the garment, and the commission is taken back |
| Cancel after cutting | Work done keeps its pay, cut fabric stays used, and a charge can be kept |

## Who can do what

| | Tailor or Cutter | Counter | Manager |
|---|---|---|---|
| Garments, designs, measurements | garments they work on | all | all |
| Finish a step | their own | all | all |
| Orders, prices, payments, deliveries | no | yes | yes |
| Discount | no | up to the limit of the shop | any |
| Garment list and stages | read, no prices | read | yes |
| Pay | their own earnings and statements | no | yes |
| Refunds | no | no | yes |

## Limits to know about

- No online orders, online payment or online trial booking. Staff do this in the app.
- WhatsApp opens a chat with the text filled in; somebody presses send. Nothing is sent automatically.
- No body scanning and no pattern making (CAD). No Point of Sale screen.
- No tax rate is built in. Ask your accountant about tax on advances and on work sent out. The sent-out slip is not a tax document.
- Pay statements do not work out PF, ESI, income tax or other deductions. Add them as lines, or use a payroll app.
- People outside are paid through the same statement as tailors. Book a job worker who sends tax invoices as a vendor bill.
- A refund covers the garment. An alteration that was charged separately is not part of it.
- Tags use 80 x 50 mm labels. Scanners that type like a keyboard work with the search box.

## Development

`scripts/make_series.py <17|18|19|20> <dest>` writes the module for one Odoo version. `scripts/make_access.py` writes the access files. The tests need no demo data.

## Usage reporting and update alerts

After an install or upgrade from Apps, an administrator is asked once for an email or phone number for update alerts and
set-up help. *Skip* sends no contact details and is not asked again.

The app checks once a day for updates and critical fixes and shows them in *Tailoring & Boutique > Updates & Alerts*. The
daily report contains an install ID, the Odoo address, company names and country, Odoo and app versions, user counts, record
counts for this app and an alert contact if you entered one. Never customers, measurements, photos, orders, staff, prices or
amounts. Turn it off on the same screen. Each administrator gets one to-do per new version, removed after the upgrade.
