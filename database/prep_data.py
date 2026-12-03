"""FabMetric Part 2 prep: Two-Stage Dataset CSVs -> CSVs that match fabmetric_ddl.sql.

Usage: python3 prep_data.py "<path to Two-Stage Dataset>"
Writes data/*.csv and 02_load_data.sql next to this script.

Each source CSV row is one observation of one component. The raw files have
no experiment or component column, so this script adds exp_code and
component_id. Where a file has several rows at the same simulation time
(zero-time DEVS transitions, compared at the DDL's 4-decimal precision), the last row is kept as that instant's state,
because observation's key is (component_id, exp_code, time). Wafer counts
(dispatch_outs, ariv) are summed over those rows so no wafer event is lost.
"""
import csv, os, re, sys

SRC = sys.argv[1] if len(sys.argv) > 1 else 'Two-Stage Dataset'
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'data')
os.makedirs(OUT, exist_ok=True)

SEGMENT = {'a': 'Diffusion', 'b': 'Diffusion', 'c': 'Implantation', 'd': 'Implantation',
           'e': 'Lithography', 'f': 'Lithography', 'g': 'Lithography'}
MACHINES = ['a1', 'b1', 'c1', 'd1', 'e1', 'f1', 'g1', 'a2', 'b2', 'c2', 'd2', 'e2']
COORDS = {'ab1': 'Diffusion', 'cd1': 'Implantation', 'ee1': 'Lithography',
          'ab2': 'Diffusion', 'cd2': 'Implantation', 'ee2': 'Lithography'}
TRANSDUCERS = {'tr': None, 'trd1': 'Diffusion', 'tri1': 'Implantation', 'trl1': 'Lithography',
               'trd2': 'Diffusion', 'tri2': 'Implantation', 'trl2': 'Lithography'}
WAFER = re.compile(r'\{(?:Pa|Pb|TW)\d+\}')


def stage(cid):
    return 'All' if cid == 'tr' else 'Stage ' + cid[-1]


def coordinator_of(m):
    return {'Diffusion': 'ab', 'Implantation': 'cd', 'Lithography': 'ee'}[SEGMENT[m[0]]] + m[1]


def num(v):
    v = (v or '').strip()
    return '' if v == '' else v          # '' -> NULL in COPY csv; 'Infinity' is valid for float


def count_wafers(*cells):
    return sum(len(WAFER.findall(c or '')) for c in cells)


def read(path):
    """Group rows by time; return list of (time, last_row, rows_at_that_time)."""
    with open(path, newline='') as f:
        r = csv.reader(f)
        hdr = next(r)
        hdr[0] = 'time'
        groups = {}
        order = []
        for row in r:
            if not row or not row[0].strip():
                continue                   # blank initial-state row
            row += [''] * (len(hdr) - len(row))
            d = dict(zip(hdr, row))
            if not d.get('Phase'):
                continue                   # truncated trailing row (time only)
            t = '%.4f' % round(float(d['time']), 4)   # NUMERIC(14,4) precision
            if t not in groups:
                groups[t] = []
                order.append(t)
            groups[t].append(d)
    return hdr, [(t, groups[t][-1], groups[t]) for t in order]


def mean_pos(vals):
    vals = [float(v) for v in vals if v not in ('', None) and float(v) > 0]
    return round(sum(vals) / len(vals), 6) if vals else 0.0


obs, m_obs, c_obs, t_obs, runs_in, experiments = [], [], [], [], [], []
runs = sorted(d for d in os.listdir(SRC) if re.fullmatch(r'\d+-\d+-\d+-\d+', d))
for code in runs:
    pa, pb, tw, nrows = map(int, code.split('-'))
    experiments.append((code, pa, pb, tw, nrows))
    for cid in MACHINES + list(COORDS) + list(TRANSDUCERS):
        path = os.path.join(SRC, code, cid + '.csv')
        if not os.path.exists(path):
            print('  missing (skipped):', code + '/' + cid + '.csv')
            continue
        runs_in.append((cid, code))
        hdr, groups = read(path)
        for t, d, rows in groups:
            obs.append([cid, code, t, d['Phase'], num(d['Sigma'])])
            if cid in MACHINES:
                st = re.fullmatch(r'busy_(\d)', d['Phase'])
                proc = num(d.get('processingTime' + st.group(1))) if st else ''
                m_obs.append([cid, code, t, proc, num(d['loadTime']),
                              num(d['unloadTime']), num(d['transportTime'])])
            elif cid in COORDS:
                q = sum(int(d[k]) for k in hdr if k.startswith('q_step'))
                out = sum(count_wafers(*(x[k] for k in hdr if k.endswith('_out'))) for x in rows)
                c_obs.append([cid, code, t, q, out])
            else:
                if cid == 'tr':
                    thru, ta = num(d['compute_Thru']), num(d['compute_TA'])
                    ariv = sum(count_wafers(x['ariv']) for x in rows)
                else:   # segment transducer: machine-level columns are single capital letters
                    thru = round(sum(float(d[k] or 0) for k in hdr
                                     if re.fullmatch(r'compute_Thru_[A-G]', k)), 8)
                    ta = mean_pos(d[k] for k in hdr if re.fullmatch(r'compute_TA_[A-G]', k))
                    ariv = sum(count_wafers(*(x[k] for k in hdr if re.fullmatch(r'ariv[A-G]', k)))
                               for x in rows)
                t_obs.append([cid, code, t, thru, ta, ariv])


def dump(name, data):
    with open(os.path.join(OUT, name), 'w', newline='') as f:
        csv.writer(f, lineterminator='\n').writerows(data)
    print(f'{name:22s} {len(data):8d} rows')


dump('observation.csv', obs)
dump('machine_obs.csv', m_obs)
dump('coordinator_obs.csv', c_obs)
dump('transducer_obs.csv', t_obs)

# ---- 02_load_data.sql
q = lambda s: "'" + s + "'"
L = ['-- FabMetric Part 2: populate the database (run after fabmetric_ddl.sql)',
     '-- Run from this folder:  psql -d fabmetric -f 02_load_data.sql',
     '-- Data: ACIMS Two-Stage Dataset. "This data is provided by the Arizona Center for',
     '-- Integrative Modeling & Simulation for research and teaching purposes."', '',
     '-- segment']
for s in ['Diffusion', 'Implantation', 'Lithography']:
    L.append(f'INSERT INTO segment (segment_name) VALUES ({q(s)});')
L += ['', '-- component (superclass), then ISA subclasses']
for cid in MACHINES + list(COORDS) + list(TRANSDUCERS):
    L.append(f'INSERT INTO component (component_id, stage) VALUES ({q(cid)}, {q(stage(cid))});')
for cid in COORDS:
    L.append(f'INSERT INTO coordinator (component_id) VALUES ({q(cid)});')
for m in MACHINES:
    L.append(f'INSERT INTO machine (component_id, segment_name, coordinator_id) '
             f'VALUES ({q(m)}, {q(SEGMENT[m[0]])}, {q(coordinator_of(m))});')
for cid, seg in TRANSDUCERS.items():
    L.append(f'INSERT INTO transducer (component_id, segment_name) '
             f'VALUES ({q(cid)}, {q(seg) if seg else "NULL"});')
L += ['', '-- experiment (one per run folder: Pa-Pb-TW-rows)']
for code, pa, pb, tw, n in experiments:
    L.append(f'INSERT INTO experiment (exp_code, num_pa, num_pb, num_tw, num_rows) '
             f'VALUES ({q(code)}, {pa}, {pb}, {tw}, {n});')
L += ['', '-- runs_in (component has a CSV file in that experiment)']
for cid, code in runs_in:
    L.append(f'INSERT INTO runs_in (component_id, exp_code) VALUES ({q(cid)}, {q(code)});')
L += ['', '-- observations: \\copy is psql\'s client-side COPY (Lecture 10)',
      "\\copy observation (component_id, exp_code, time, phase, sigma) FROM 'data/observation.csv' WITH (FORMAT csv)",
      "\\copy machine_obs (component_id, exp_code, time, proc_times, load_time, unload_time, transport_time) FROM 'data/machine_obs.csv' WITH (FORMAT csv)",
      "\\copy coordinator_obs (component_id, exp_code, time, queue_sizes, dispatch_outs) FROM 'data/coordinator_obs.csv' WITH (FORMAT csv)",
      "\\copy transducer_obs (component_id, exp_code, time, thruput, turnaround, ariv) FROM 'data/transducer_obs.csv' WITH (FORMAT csv)",
      '']
open(os.path.join(HERE, '02_load_data.sql'), 'w').write('\n'.join(L))
print('wrote 02_load_data.sql')
