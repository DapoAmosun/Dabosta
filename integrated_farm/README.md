# Integrated Farm Management (Odoo 19)

Author: Grand Data Solutions - https://granddatasolutions.com

## Install
1. Copy the `integrated_farm` folder into your Odoo addons path.
2. Restart Odoo, enable developer mode, Apps > Update Apps List.
3. Install "Integrated Farm Management" (depends on mail, product, stock, account).

## First-time setup
1. Farm > Configuration > Farms: create your farm; optionally set the store location,
   egg product and default income account.
2. Create products (Farm tab on the product form): feed, medication/vaccine (with withdrawal
   days), egg product. Tick "Track Inventory" so usage creates stock moves.
3. Set expense accounts on Farm > Configuration > Expense Categories (needed for vendor bills).
4. Review Vaccination Protocols (reference data only, confirm with your vet).

## Upgrading from 19.0.1.0.0
Copy the new folder over the old one and run `-u integrated_farm`. Existing data is untouched;
the crop catalog, sequence and reminder cron are created as new records.

## Workflows
- Poultry: Flock (draft > active) > daily Egg Production > Confirm (stock in) / Mortality / Feed logs.
- Hatchery: Batch > Start > Record Hatch > Create Flock.
- Livestock: Animal > Generate Vaccination Plan; Breeding > Pregnancy > Delivery > Register Offspring.
- Health: tasks marked Done consume stock and set withdrawal dates; sales of animals/flocks in
  withdrawal are blocked.
- Finance: Expense > Confirm > Create Vendor Bill; Sale > Confirm > Create Invoice.
  Do not record feed/medication purchases as Farm Expenses if they are also consumed via
  stock logs (cost would be counted twice in flock profitability).
- Crops: Field (plot) > Crop Cycle (planned > growing > harvested) > "Generate Crop Calendar" creates
  planned operations from the crop's calendar > operations marked Done consume seed/fertilizer/agrochemical
  stock and add cost > Harvest records confirmed add net quantity to stock.
- Pesticide/herbicide products with a "Withdrawal Period" act as a pre-harvest interval: harvests are
  blocked until it ends.
- Integrated loop: use a Feed-type product as a fodder crop's harvest product so it appears in feed logs;
  use a Fertilizer-type product for manure in crop operations.
- Crop sales: Farm Sale line type "Crops" (linked to the cycle) gives per-cycle revenue and profit.
  Operation labour cost is internal costing only; post paid wages through Farm Expenses.

### Advanced dashboard (19.0.1.2.0)
Upgrade the existing integrated_farm addon after replacing its files and restarting Odoo. Farm > Dashboard opens the OWL analytics dashboard; Farm Overview (Classic) retains the original Kanban. Select a farm and refresh to retrieve current data. Tiles open filtered records. The dashboard uses native SVG, with no CDN dependencies. Egg and harvest totals use confirmed records; harvest quantities are separated by unit. Financial totals are untaxed operational sales and expenses, not posted accounting profit. Current month excludes future dates. Health and crop due tasks include overdue records. Existing permissions apply; no sudo is used. Test in a staging database before production deployment.

### 19.0.1.5.0 — Sales and Accounting
Upgrade with `-u integrated_farm` after backing up. Requires sale_stock. On sales order and customer invoice lines, enable optional Flock, Animal or Crop Cycle columns and choose one source. Standard sales deliveries remain standard Odoo deliveries; no additional farm stock posting is performed. Invoice preparation copies attribution. New legacy Farm Sales invoices also carry attribution; existing invoices must be reviewed and tagged manually. Do not enter the same transaction through both sales workflows. The Sales & Accounting tab shows confirmed sales and posted net invoice revenue separately in company currency. Refunds must carry the original source. Estimated received/outstanding are untaxed proportional allocations of invoice residual, not actual cash or tax-inclusive receivables. Operational profit subtracts accumulated costs, not accounting COGS. Users need both Sales and Accounting read permissions. Existing profitability fields remain legacy-only. Standard sales do not automatically change live flock counts or animal status; harvest batch/lot attribution and withdrawal enforcement are not included. Test in a copy of the database before production.
