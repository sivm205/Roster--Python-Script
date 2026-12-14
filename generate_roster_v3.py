#!/usr/bin/env python3
"""F&R ADM roster generator v2 (standard library + openpyxl).

Inputs: employees.json, requirements.json, leaves.csv, holidays.csv (optional).
Skills inferred from a historical roster are PROVISIONAL: confirm before production.
The generator uses a multi-start heuristic, not a mathematical feasibility solver.
It never claims missing coverage is filled; check 'Coverage & Issues' before use.
"""
import argparse
import calendar
import csv
import json
import random
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

OFF = 'Week Off'
LEAVE = 'Leave'
OPTIONAL = 'Optional Holiday'
FESTIVAL = 'Festival Leave'
NA = 'NA'
HOLIDAY_OFF = 'Holiday Off'
COMP = 'Comp Off'
GENERAL = 'General'
BLOCKED = {OFF, LEAVE, OPTIONAL, FESTIVAL, NA, HOLIDAY_OFF, COMP}

def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)

def parse_date(value):
    return date.fromisoformat(str(value).strip())

def dates_in_month(month):
    year, mon = map(int, month.split('-'))
    return [date(year, mon, day) for day in range(1, calendar.monthrange(year, mon)[1]+1)]

def load_people(path):
    raw = read_json(path)
    # Backwards compatibility with original region -> list of names format.
    if isinstance(raw, dict):
        raw = [{'name': name, 'region': region, 'skills': []}
               for region, names in raw.items() for name in names]
    if not isinstance(raw, list) or not raw:
        raise ValueError('Employee file must be a nonempty list or region/name mapping.')
    seen = set()
    for p in raw:
        name = p.get('name', '').strip()
        if not name or name.casefold() in seen:
            raise ValueError('Employee names must be nonempty and unique: '+name)
        seen.add(name.casefold())
        p['name'] = name
        p['skills'] = list(dict.fromkeys(p.get('skills', [])))
        p.setdefault('grade', '')
        p.setdefault('region', '')
        p.setdefault('active', True)
    return raw

def load_absences(path, names):
    blocked = {}
    if not path or not Path(path).exists():
        return blocked
    with open(path, encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            name = row['Employee'].strip()
            if name not in names:
                raise ValueError('Unknown employee in leaves file: '+name)
            start = parse_date(row['Start']); end = parse_date(row['End'])
            if end < start: raise ValueError('Leave end before start for '+name)
            kind = row.get('Type', 'Leave').strip() or 'Leave'
            if kind not in {LEAVE, OPTIONAL, FESTIVAL, NA}:
                raise ValueError('Unsupported absence type: '+kind)
            day = start
            while day <= end:
                key = (name, day)
                if key in blocked and blocked[key] != kind:
                    raise ValueError('Overlapping absence types: '+name+' '+str(day))
                blocked[key] = kind
                day += timedelta(days=1)
    return blocked

def load_holidays(path):
    holidays = {}
    if path and Path(path).exists():
        with open(path, encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                holidays[parse_date(row['Date'])] = row.get('Description', 'Holiday')
    return holidays

def weeks_for_days(days):
    groups = defaultdict(list)
    for d in days:
        groups[d-timedelta(days=d.weekday())].append(d)
    return dict(groups)

def is_night(shift):
    return 'Night' in shift

def is_early(shift):
    return 'Morning' in shift or shift == 'Day - On Call INC'

def solve(people, days, requirements, absences, seed, attempts=120, holidays=None):
    """Week-level allocation with paired weekends and earned compensatory leave.

    The calendar month boundary is not assumed to be a completed scheduling week.
    Outstanding comp offs are reported, never silently discarded.
    """
    holidays = holidays or {}
    active = [p for p in people if p['active']]
    names = [p['name'] for p in active]
    skills = {p['name']: set(p['skills']) for p in active}
    req = {s:int(q) for s,q in requirements.items() if int(q)>0}
    if not req: raise ValueError('No mandatory coverage requirements')
    for shift in req:
        if not any(shift in skills[n] for n in names):
            raise ValueError('No qualified employee for '+shift)
    weeks = weeks_for_days(days)
    all_days = set(days)
    best = None
    for attempt in range(max(1,attempts)):
        rng = random.Random((seed or 0)+attempt*7919)
        assigned = dict(absences)
        loads = Counter(); shift_loads=Counter(); weekend_loads=Counter()
        entitlements = Counter(); earned = Counter(); redeemed=Counter()
        issues=[]; missing=[]
        for wk, wd in sorted(weeks.items()):
            mon_to_fri = [d for d in wd if d.weekday()<5]
            sat = wk+timedelta(days=5); sun = sat+timedelta(days=1)
            full_weekend = sat in all_days and sun in all_days
            # Select General staff for a whole Monday-Friday block, never per day.
            # General is a protected assignment; absences take precedence.
            general_eligible = [n for n in names if entitlements[n] == 0 and (GENERAL in skills[n] or
                                'General INC/SC/Ptask' in skills[n])]
            # Keep general staffing small to preserve mandatory coverage.
            rng.shuffle(general_eligible)
            general_names = set(general_eligible[:1]) if len(mon_to_fri)==5 else set()
            for n in general_names:
                for d in mon_to_fri:
                    if (n,d) not in assigned:
                        assigned[n,d]=HOLIDAY_OFF if d in holidays else GENERAL
            # Weekend is one indivisible scheduling block for every employee.
            if full_weekend:
                # Prioritize scarce skills, while rotating weekend workers.
                candidates=[n for n in names if n not in general_names and
                            (n,sat) not in assigned and (n,sun) not in assigned]
                rng.shuffle(candidates)
                coverage_skills={s for s in req}
                crew=set()
                for shift in sorted(coverage_skills,key=lambda s:sum(s in skills[n] for n in candidates)):
                    if any(shift in skills[n] for n in crew):continue
                    opts=[n for n in candidates if shift in skills[n] and n not in crew]
                    if opts:crew.add(min(opts,key=lambda n:(weekend_loads[n],loads[n],rng.random())))
                target=min(len(candidates),max(sum(req.values())+3,17))
                for n in sorted(candidates,key=lambda n:(weekend_loads[n],loads[n],rng.random())):
                    if len(crew)>=target:break
                    crew.add(n)
                for n in names:
                    if (n,sat) in assigned or (n,sun) in assigned:
                        # Leave on one weekend day must not cause a shift on the other.
                        for d in (sat,sun):
                            if (n,d) not in assigned:assigned[n,d]=OFF
                    elif n not in crew:
                        assigned[n,sat]=OFF;assigned[n,sun]=OFF
                # Two weekday offs for weekend crew; comp offs are extra.
                for n in crew:
                    available=[d for d in mon_to_fri if (n,d) not in assigned]
                    rng.shuffle(available)
                    for d in available[:2]:assigned[n,d]=OFF
            # Comp offs earned in earlier weeks are scheduled before new duties.
            # One comp off per weekend or holiday day worked.
            for n in sorted(names,key=lambda n:-entitlements[n]):
                need=entitlements[n]
                if not need:continue
                options=[d for d in mon_to_fri if (n,d) not in assigned]
                rng.shuffle(options)
                for d in options[:need]:
                    assigned[n,d]=COMP;entitlements[n]-=1;redeemed[n]+=1
            # Weekday offs for staff not already granted a full weekend pair.
            for n in names:
                if n in general_names:continue
                explicit=sum(assigned.get((n,d))==OFF for d in wd)
                target=2 if len(wd)==7 else (2*len(wd))//7
                for d in sorted(mon_to_fri,key=lambda d:(d in holidays,rng.random())):
                    if explicit>=target:break
                    if (n,d) not in assigned:
                        assigned[n,d]=OFF;explicit+=1
            # Holiday rule: only mandatory operations may be staffed.
            # Everyone not needed receives Holiday Off, not a regular shift.
            for d in wd:
                slots=[s for s,q in req.items() for _ in range(q)]
                rng.shuffle(slots)
                slots.sort(key=lambda s:sum(s in skills[n] for n in names))
                for shift in slots:
                    choices=[]
                    for n in names:
                        if shift not in skills[n] or (n,d) in assigned:continue
                        if n in general_names and d.weekday()<5:continue
                        if full_weekend and d.weekday()>=5 and n not in crew:continue
                        prev=assigned.get((n,d-timedelta(days=1)))
                        if prev and is_night(prev) and is_early(shift):continue
                        score=loads[n]*2+shift_loads[n,shift]*3+weekend_loads[n]*(2 if d.weekday()>=5 else 0)+rng.random()*5
                        choices.append((score,n))
                    if not choices:
                        missing.append((d,shift));continue
                    n=min(choices)[1]
                    assigned[n,d]=shift;loads[n]+=1;shift_loads[n,shift]+=1
                    if d.weekday()>=5:weekend_loads[n]+=1
                    if d.weekday()>=5 or d in holidays:
                        earned[n]+=1;entitlements[n]+=1
                for n in names:
                    if (n,d) in assigned:continue
                    if d in holidays:assigned[n,d]=HOLIDAY_OFF
                    elif d.weekday()>=5:
                        # If selected for the weekend crew, both days are work.
                        # No mandatory role left: explicitly mark support duty.
                        assigned[n,d]='Weekend Support'
                        loads[n]+=1;weekend_loads[n]+=1
                        earned[n]+=1;entitlements[n]+=1
                    else:
                        assigned[n,d]='General'
                        loads[n]+=1
            # All General weekday entries are either General or approved absence.
            for n in general_names:
                for d in mon_to_fri:
                    if assigned.get((n,d)) not in {GENERAL,HOLIDAY_OFF,LEAVE,OPTIONAL,FESTIVAL,NA}:
                        issues.append(f'General lock exception: {n} {d}')
            if full_weekend:
                for n in names:
                    a=assigned.get((n,sat));b=assigned.get((n,sun))
                    if (a==OFF)!=(b==OFF):
                        issues.append(f'Split weekend off: {n} {sat} / {sun}')
        # All pending comp offs are surfaced in the report and ledger.
        for n in names:
            if entitlements[n]:issues.append(f'PENDING COMP OFF: {n}: {entitlements[n]} day(s), carry forward')
        objective=len(missing)*1000+sum('General lock' in x or 'Split weekend' in x for x in issues)*10000+len(issues)*10
        if best is None or objective<best[0]:
            best=(objective,assigned,missing,issues,dict(earned),dict(redeemed),dict(entitlements))
        if not missing and not issues:break
    return best[1:]

def export(people, days, assigned, missing, issues, holidays, requirements, destination, earned, redeemed, pending):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    from openpyxl.formatting.rule import CellIsRule
    wb = Workbook(); ws = wb.active; ws.title = 'Roster'
    ws.append(['Employee','Grade','Region'] + days + ['Work','Week Off','Leave / OH','Night','On-call','Comp Off','Holiday Off'])
    header = PatternFill('solid',fgColor='17365D')
    for c in ws[1]: c.fill=header; c.font=Font(color='FFFFFF',bold=True)
    fills = {OFF:'D9E2F3',LEAVE:'F4CCCC',OPTIONAL:'FCE4D6',FESTIVAL:'FCE4D6',NA:'D9D9D9',HOLIDAY_OFF:'D9EAD3',COMP:'B4C6E7',
             GENERAL:'FFF2CC','Support / Unallocated':'FFF2CC','Weekend Support':'E2F0D9'}
    for i,p in enumerate(people,2):
        n=p['name']; vals=[assigned.get((n,d),NA) for d in days]
        row=[n,p['grade'],p['region']] + vals + [sum(v not in BLOCKED for v in vals),
            vals.count(OFF),sum(v in {LEAVE,OPTIONAL,FESTIVAL} for v in vals),
            sum(is_night(v) for v in vals),sum('On Call' in v for v in vals),vals.count(COMP),vals.count(HOLIDAY_OFF)]
        ws.append(row)
        for j,v in enumerate(vals,4):
            color=fills.get(v,'DDEBF7' if is_night(v) else 'E2F0D9')
            ws.cell(i,j).fill=PatternFill('solid',fgColor=color)
            ws.cell(i,j).alignment=Alignment(horizontal='center')
    for j,d in enumerate(days,4):
        ws.cell(1,j).number_format='dd-mmm ddd'
        if d.weekday()>=5 or d in holidays:
            ws.cell(1,j).fill=PatternFill('solid',fgColor='8064A2')
    ws.freeze_panes='D2'; ws.auto_filter.ref=ws.dimensions
    ws.column_dimensions['A'].width=27; ws.column_dimensions['B'].width=10;ws.column_dimensions['C'].width=13
    for j in range(4,4+len(days)): ws.column_dimensions[get_column_letter(j)].width=24
    for j in range(4+len(days),11+len(days)):ws.column_dimensions[get_column_letter(j)].width=14
    ws.sheet_view.zoomScale=70
    cv=wb.create_sheet('Coverage & Issues')
    cv.append(['Date','Shift','Required','Assigned','Gap','Status'])
    for d in days:
        for shift,qty in requirements.items():
            if qty <= 0: continue
            actual=sum(assigned.get((p['name'],d))==shift for p in people)
            cv.append([d,shift,qty,actual,max(0,qty-actual),'OK' if actual>=qty else 'UNCOVERED'])
    cv.append([]);cv.append(['Scheduling issues'])
    for issue in issues:cv.append([issue])
    for d,shift in missing:cv.append([f'Uncovered: {d} {shift}'])
    cv.freeze_panes='A2';cv.auto_filter.ref=f'A1:F{1+len(days)*sum(v>0 for v in requirements.values())}'
    for col,width in {'A':26,'B':30,'C':14,'D':14,'E':12,'F':18}.items():cv.column_dimensions[col].width=width
    cv.conditional_formatting.add(f'E2:E{cv.max_row}',CellIsRule(operator='greaterThan',formula=['0'],fill=PatternFill('solid',fgColor='FFC7CE')))
    summ=wb.create_sheet('Employee Summary')
    summ.append(['Employee','Work','Week Off','Leave / OH','Night','Weekend Work','On-call','Comp Earned','Comp Used','Comp Pending'])
    for p in people:
        n=p['name'];vs=[assigned.get((n,d),NA) for d in days]
        summ.append([n,sum(v not in BLOCKED for v in vs),vs.count(OFF),
                     sum(v in {LEAVE,OPTIONAL,FESTIVAL} for v in vs),
                     sum(is_night(v) for v in vs),
                     sum(d.weekday()>=5 and v not in BLOCKED for d,v in zip(days,vs)),
                     sum('On Call' in v for v in vs),earned.get(n,0),redeemed.get(n,0),pending.get(n,0)])
    summ.column_dimensions['A'].width=28
    for col in 'BCDEFGHIJ':summ.column_dimensions[col].width=18
    hol=wb.create_sheet('Holiday Calendar');hol.append(['Date','Description'])
    for d,label in sorted(holidays.items()):hol.append([d,label])
    hol.column_dimensions['A'].width=18;hol.column_dimensions['B'].width=45
    for sh in [cv,summ,hol]:
        for cell in sh[1]:cell.fill=header;cell.font=Font(color='FFFFFF',bold=True)
    wb.save(destination)

def main():
    ap=argparse.ArgumentParser(description='F&R ADM leave-aware roster generator (heuristic)')
    ap.add_argument('--month',required=True,help='YYYY-MM')
    ap.add_argument('--employees',default='employees.json')
    ap.add_argument('--requirements',default='requirements.json')
    ap.add_argument('--leaves',default='leaves.csv')
    ap.add_argument('--holidays',default='holidays.csv')
    ap.add_argument('--output',default='.')
    ap.add_argument('--seed',type=int,default=42)
    ap.add_argument('--attempts',type=int,default=120)
    args=ap.parse_args()
    try:
        days=dates_in_month(args.month)
        people=load_people(args.employees)
        requirements=read_json(args.requirements)
        if not isinstance(requirements,dict):raise ValueError('Requirements must be shift -> daily count.')
        requirements={k:int(v) for k,v in requirements.items()}
        if any(v<0 for v in requirements.values()):raise ValueError('Negative shift requirement.')
        absences=load_absences(args.leaves,{p['name'] for p in people})
        holidays=load_holidays(args.holidays)
        assigned,missing,issues,earned,redeemed,pending=solve(people,days,requirements,absences,args.seed,args.attempts,holidays)
        dest=Path(args.output);dest.mkdir(parents=True,exist_ok=True)
        xlsx=dest/f'F_R_ADM_Roster_v3_{args.month}.xlsx'
        export(people,days,assigned,missing,issues,holidays,requirements,xlsx,earned,redeemed,pending)
        report=dest/f'F_R_ADM_Issues_v3_{args.month}.txt'
        report.write_text('Coverage gaps: '+str(len(missing))+'\n'+'\n'.join(f'{d} {s}' for d,s in missing)
                          +'\nWeekly off exceptions: '+str(len(issues))+'\n'+'\n'.join(issues)+'\n',encoding='utf-8')
        print(f'Excel: {xlsx}\nIssues: {report}\nCoverage gaps: {len(missing)}\nScheduling issues (including pending comp offs): {len(issues)}')
        if missing or issues: print('WARNING: Draft only. Review Coverage & Issues; do not publish as final.')
    except (ValueError,KeyError,OSError) as exc:
        ap.exit(2,f'Input error: {exc}\n')
if __name__=='__main__':main()
