# Incomplete / trust owners method (moved out of CLAUDE.md)

Moved word for word from CLAUDE.md on 2026-12-24 so it stops loading into every session. New dated notes for this topic go here.

## Incomplete / trust owners -> a person's name (Jeff's method, first run 2026-12-18)

"Fix the trust owners in <preset>" / "the incomplete records" = this method, done by hand with
Jeff on preset "P1- 00 Needs Skipped" (38 records, 22 incomplete; 20 renamed, 1 deleted on
his say, 1 special needs trust left alone). **Jeff's standing rule: when this is handed to an
AI agent (likely Atlas, the data manager), it must do EXACTLY these steps on his behalf**, and
still stop for his numbered answers. Jeff explicitly OK'd these owner-record edits; the
"never write to owner records" rule still applies to everything else.

1. Read ONLY the preset Jeff names (never sweep the account). Incomplete = owner `type` not
   `person` (trust, incomplete, single-name).
2. Name sources, in order: the trust name itself ("Smith John Rev Trust" -> John Smith; "Ttee"
   = the trustee; two people -> the first named); then the Tulsa Assessor owner of record
   (OwnerName1/2: "c/o James & Linda ...", "FBO <name>", full names for single-name records);
   then the Assessor Sales/Documents deed history (`tulsa_assessor.get_parcel_sales_history`)
   for insider transfers, e.g. a $0 quit claim from the couple into their family trust.
3. Free death check (`src/obituary_check.py`, search the mailing-address state, and read any
   Tulsa funeral-home hit, e.g. Floral Haven) on every name BEFORE the table, not after the
   edit. "No record found" is not proof of life. On 12-18 it ran after the edit and found 2 of
   17 names already dead (a trust's first-named husband who died in 2018; a widow who died in
   2024): a dead first-named person -> propose the living co-trustee/spouse; no living person
   named -> it is an heir case, say so in the table.
4. ONE numbered table, most obvious first: A one person named / B two+ people / C judgment
   call / D no person. Wait for Jeff's answers by number.
5. Edit only what he approves: `datasift_api.update_owner_name(first, last)` with the trust
   name KEPT in `company` (so type often stays "trust"); mailing address, phones, tags, status
   untouched. Back up each owner first, skip if it changed since read, read back owner AND
   property. A shared owner record (one trust, several houses) is one edit.
6. One PROPERTY Message Board post per property (also on ones checked but not changed),
   starting "OWNER NAME UPDATE <date>.": was -> now, where the name came from, and every
   spouse / co-trustee / co-owner found on the trust or deeds. Read each back.
7. No trustee anywhere: the deed picture via LOCCAT in Chrome
   (`ais-usc-tulsacounty-web.azurewebsites.net/ParcelDocuments?parcel=<acct without R>`),
   only with Jeff's yes that session. Delete only records Jeff names (confirm, then 404 read-back).

Judgment calls Jeff accepted: special needs trust = leave alone (the named person is usually
the beneficiary, not the decision maker); "Equity Trust Company Custodian FBO X" = X (a
self-directed IRA investor). The record list and backups stay out of the repo (owner data):
`output/backups/p1_trust_owner_backup_2026-12-18.json`.

