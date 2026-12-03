-- Run:  psql -d fabmetric -f 03_queries.sql

-- ---------------------------------------------------------------------
-- INSERT
-- ---------------------------------------------------------------------
INSERT INTO experiment (exp_code, num_pa, num_pb, num_tw, num_rows)
VALUES ('1-1-0-0', 1, 1, 0, 0);

INSERT INTO runs_in (component_id, exp_code)
VALUES ('a1', '1-1-0-0'), ('tr', '1-1-0-0');

SELECT * FROM experiment WHERE exp_code = '1-1-0-0';

-- ---------------------------------------------------------------------
-- UPDATE
-- ---------------------------------------------------------------------
UPDATE experiment
SET    num_rows = 120
WHERE  exp_code = '1-1-0-0';

SELECT * FROM experiment WHERE exp_code = '1-1-0-0';

-- ---------------------------------------------------------------------
-- DELETE
-- ---------------------------------------------------------------------
DELETE FROM experiment WHERE exp_code = '1-1-0-0';

SELECT count(*) AS leftover_runs_in FROM runs_in WHERE exp_code = '1-1-0-0';

-- ---------------------------------------------------------------------
-- SELECT 1
-- Machines which have been idle the most and their tool segment.
-- Observation rows are not evenly spaced in time, so each row is weighted by
-- the time until the next row, last row running to the 50000 horizon).
-- ---------------------------------------------------------------------
WITH spans AS (
    SELECT o.component_id, o.phase,
           COALESCE(LEAD(o.time) OVER (PARTITION BY o.component_id, o.exp_code
                                       ORDER BY o.time), 50000) - o.time AS dur
    FROM   observation o
    WHERE  o.component_id IN (SELECT component_id FROM machine)
)
SELECT m.component_id, m.segment_name,
       ROUND((100.0 * SUM(s.dur) FILTER (WHERE s.phase = 'idle') / SUM(s.dur))::numeric, 1) AS pct_idle_time,
       ROUND((SUM(s.dur) FILTER (WHERE s.phase = 'idle'))::numeric, 0) AS idle_units,
       ROUND(SUM(s.dur)::numeric, 0) AS total_units
FROM   spans s
JOIN   machine m ON m.component_id = s.component_id
GROUP  BY m.component_id, m.segment_name
ORDER  BY pct_idle_time DESC
LIMIT  6;

-- ---------------------------------------------------------------------
-- SELECT 2
-- Bottleneck segment, Average and peak queue size per coordinator
-- ---------------------------------------------------------------------
SELECT m.segment_name,
       c.component_id AS coordinator,
       ROUND(AVG(co.queue_sizes)::numeric, 2) AS avg_queue,
       MAX(co.queue_sizes)           AS max_queue
FROM   coordinator c
JOIN   coordinator_obs co ON co.component_id = c.component_id
JOIN   (SELECT DISTINCT coordinator_id, segment_name FROM machine) m
       ON m.coordinator_id = c.component_id
GROUP  BY m.segment_name, c.component_id
ORDER  BY avg_queue DESC;

-- ---------------------------------------------------------------------
-- SELECT 3
-- Average complete cycle time per segment, photolithography vs diffusion.
-- A cycle starts when a machine enters 'loading' and lasts until the next
-- 'loading' start; its length is the non-idle time in between, so it covers
-- loading, processing, unloading and transport.
-- ---------------------------------------------------------------------
WITH seq AS (
    SELECT m.segment_name, o.component_id, o.exp_code, o.time, o.phase,
           LAG(o.phase) OVER w AS prev_phase,
           COALESCE(LEAD(o.time) OVER w, o.time) - o.time AS dur
    FROM   observation o
    JOIN   machine m ON m.component_id = o.component_id
    WINDOW w AS (PARTITION BY o.component_id, o.exp_code ORDER BY o.time)
), marked AS (
    SELECT *,
           SUM(CASE WHEN phase = 'loading' AND COALESCE(prev_phase, '') <> 'loading'
                    THEN 1 ELSE 0 END)
               OVER (PARTITION BY component_id, exp_code ORDER BY time) AS cycle_no
    FROM   seq
), cycles AS (
    SELECT segment_name, component_id, exp_code, cycle_no, SUM(dur) AS cycle_time
    FROM   marked
    WHERE  cycle_no > 0 AND phase <> 'idle'
    GROUP  BY segment_name, component_id, exp_code, cycle_no
)
SELECT segment_name,
       COUNT(*)                           AS cycles,
       ROUND(AVG(cycle_time)::numeric, 2) AS avg_cycle_time,
       ROUND(MIN(cycle_time)::numeric, 2) AS min_cycle_time,
       ROUND(MAX(cycle_time)::numeric, 2) AS max_cycle_time
FROM   cycles
WHERE  segment_name IN ('Lithography', 'Diffusion')
GROUP  BY segment_name
ORDER  BY avg_cycle_time DESC;
