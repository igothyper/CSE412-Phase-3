-- Part 2 demo: SELECT * from every table (observation tables limited to 20 rows)
SELECT * FROM segment;
SELECT * FROM component;
SELECT * FROM machine;
SELECT * FROM coordinator;
SELECT * FROM transducer;
SELECT * FROM experiment;
SELECT * FROM runs_in LIMIT 20;
SELECT * FROM observation LIMIT 20;
SELECT * FROM machine_obs LIMIT 20;
SELECT * FROM coordinator_obs LIMIT 20;
SELECT * FROM transducer_obs LIMIT 20;
