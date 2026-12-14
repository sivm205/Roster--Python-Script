F&R ADM Roster v3 - RULE FIX PROTOTYPE (NOT PRODUCTION READY)

Run:
 python -m pip install openpyxl
 python generate_roster_v3.py --month 2027-01 --employees employees_inferred.json --requirements requirements_draft.json --leaves leaves_template.csv --holidays holidays_template.csv --output .

Changes:
1. Holiday calendar is used during allocation. Employees not required for mandatory coverage are not assigned General or Support on holidays. Some will show Week Off / Comp Off / approved Leave instead of Holiday Off.
2. General is a week-level Monday-Friday assignment, excluding all other work shifts in that week. Approved leave or Holiday Off can interrupt it.
3. A Saturday Week Off is paired with a Sunday Week Off when both days fall within the requested month. One-day weekend leave may cause the other day to be off.
4. One compensatory-off credit is earned per weekend or holiday day worked, without double-counting a weekend holiday. Credits are scheduled in subsequent weeks when possible, otherwise carried forward and shown in the Employee Summary and issues.

Limitations:
- Example input contains NO real leaves or holiday entries. Use your approved company holiday calendar.
- Coverage gaps and pending comp offs remain in the illustrative output. NEVER publish without resolving.
- Some required duties remain unfilled because of skills, weekly lock and weekend pairing constraints.
- Full week-level logic at month boundaries needs previous/next month context.
- Existing historical skills are inferred, not formally approved.
- General is a placeholder; General shift selection currently limited to one employee per full week and needs configurable demand.
- No actual working-hour rest/comp off entitlement policy or maximum consecutive shift check is guaranteed.
- Comp offs are additional to explicit weekly offs, assumed one credit per worked weekend/holiday day. Confirm policy.
- Heuristic algorithm does not guarantee a feasible solution even if one exists. Upgrade to a constraint solver.
