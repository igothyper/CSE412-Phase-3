-- =====================================================================
-- FabMetric: ER-to-Relational schema (PostgreSQL)
-- Re-runnable: drops everything first, children before parents.
-- =====================================================================

DROP TABLE IF EXISTS transducer_obs   CASCADE;
DROP TABLE IF EXISTS coordinator_obs  CASCADE;
DROP TABLE IF EXISTS machine_obs      CASCADE;
DROP TABLE IF EXISTS observation      CASCADE;
DROP TABLE IF EXISTS runs_in          CASCADE;
DROP TABLE IF EXISTS experiment       CASCADE;
DROP TABLE IF EXISTS transducer       CASCADE;
DROP TABLE IF EXISTS machine          CASCADE;
DROP TABLE IF EXISTS coordinator      CASCADE;
DROP TABLE IF EXISTS component        CASCADE;
DROP TABLE IF EXISTS segment          CASCADE;

-- ---------------------------------------------------------------------
-- Segment (strong entity)
-- ---------------------------------------------------------------------
CREATE TABLE segment (
    segment_name  VARCHAR(50) PRIMARY KEY
);

-- ---------------------------------------------------------------------
-- Component (superclass of ISA: Machine / Coordinator / Transducer)
-- ---------------------------------------------------------------------
CREATE TABLE component (
    component_id  VARCHAR(50) PRIMARY KEY,
    stage         VARCHAR(50) NOT NULL
);

-- ---------------------------------------------------------------------
-- ISA subclasses: each subclass PK is also an FK to component.
--   machine.segment_name   <- "Belongs to"  (Machine -> Segment, N:1)
--   machine.coordinator_id <- "Dispatches"  (Coordinator 1 : N Machine)
--   transducer.segment_name<- "Watches"     (Transducer -> Segment, N:1)
-- The N:1 relationships are merged into the "many" side as foreign keys.
-- ---------------------------------------------------------------------
CREATE TABLE coordinator (
    component_id  VARCHAR(50) PRIMARY KEY
                  REFERENCES component(component_id) ON DELETE CASCADE
);

CREATE TABLE machine (
    component_id    VARCHAR(50) PRIMARY KEY
                    REFERENCES component(component_id) ON DELETE CASCADE,
    segment_name    VARCHAR(50)
                    REFERENCES segment(segment_name) ON UPDATE CASCADE,
    coordinator_id  VARCHAR(50)
                    REFERENCES coordinator(component_id)
);

CREATE TABLE transducer (
    component_id  VARCHAR(50) PRIMARY KEY
                  REFERENCES component(component_id) ON DELETE CASCADE,
    segment_name  VARCHAR(50)
                  REFERENCES segment(segment_name) ON UPDATE CASCADE
);

-- ---------------------------------------------------------------------
-- Experiment (strong entity)
-- ---------------------------------------------------------------------
CREATE TABLE experiment (
    exp_code  VARCHAR(100) PRIMARY KEY,
    num_pa    INTEGER NOT NULL CHECK (num_pa   >= 0),   -- Product A wafers
    num_pb    INTEGER NOT NULL CHECK (num_pb   >= 0),   -- Product B wafers
    num_tw    INTEGER NOT NULL CHECK (num_tw   >= 0),   -- Test wafers
    num_rows  INTEGER NOT NULL CHECK (num_rows >= 0)    -- rows in the source CSV
);

-- ---------------------------------------------------------------------
-- Runs in (M:N between Component and Experiment)
-- Thick lines in the ER diagram = total participation; see report note.
-- ---------------------------------------------------------------------
CREATE TABLE runs_in (
    component_id  VARCHAR(50)  NOT NULL
                  REFERENCES component(component_id) ON DELETE CASCADE,
    exp_code      VARCHAR(100) NOT NULL
                  REFERENCES experiment(exp_code)    ON DELETE CASCADE,
    PRIMARY KEY (component_id, exp_code)
);

-- ---------------------------------------------------------------------
-- Observation (WEAK entity, identified through the "Records" relationship
-- on the Runs_in aggregation). Partial key = time.
-- Full PK = (component_id, exp_code, time).
-- ---------------------------------------------------------------------
CREATE TABLE observation (
    component_id  VARCHAR(50)  NOT NULL,
    exp_code      VARCHAR(100) NOT NULL,
    time          NUMERIC(14,4) NOT NULL CHECK (time >= 0),  -- simulation time
    phase         VARCHAR(30),
    sigma         DOUBLE PRECISION,
    PRIMARY KEY (component_id, exp_code, time),
    FOREIGN KEY (component_id, exp_code)
        REFERENCES runs_in(component_id, exp_code) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------
-- Observation ISA subclasses. PK = FK to observation (full composite key).
-- Extra FK keeps each subclass tied to the matching component subclass.
-- ---------------------------------------------------------------------
CREATE TABLE machine_obs (
    component_id    VARCHAR(50)   NOT NULL,
    exp_code        VARCHAR(100)  NOT NULL,
    time            NUMERIC(14,4) NOT NULL,
    proc_times      DOUBLE PRECISION CHECK (proc_times      >= 0),
    load_time       DOUBLE PRECISION CHECK (load_time       >= 0),
    unload_time     DOUBLE PRECISION CHECK (unload_time     >= 0),
    transport_time  DOUBLE PRECISION CHECK (transport_time  >= 0),
    PRIMARY KEY (component_id, exp_code, time),
    FOREIGN KEY (component_id, exp_code, time)
        REFERENCES observation(component_id, exp_code, time) ON DELETE CASCADE,
    FOREIGN KEY (component_id) REFERENCES machine(component_id)
);

CREATE TABLE coordinator_obs (
    component_id   VARCHAR(50)   NOT NULL,
    exp_code       VARCHAR(100)  NOT NULL,
    time           NUMERIC(14,4) NOT NULL,
    queue_sizes    DOUBLE PRECISION CHECK (queue_sizes  >= 0),
    dispatch_outs  DOUBLE PRECISION CHECK (dispatch_outs >= 0),
    PRIMARY KEY (component_id, exp_code, time),
    FOREIGN KEY (component_id, exp_code, time)
        REFERENCES observation(component_id, exp_code, time) ON DELETE CASCADE,
    FOREIGN KEY (component_id) REFERENCES coordinator(component_id)
);

CREATE TABLE transducer_obs (
    component_id  VARCHAR(50)   NOT NULL,
    exp_code      VARCHAR(100)  NOT NULL,
    time          NUMERIC(14,4) NOT NULL,
    thruput       DOUBLE PRECISION CHECK (thruput    >= 0),
    turnaround    DOUBLE PRECISION CHECK (turnaround >= 0),
    ariv          DOUBLE PRECISION CHECK (ariv       >= 0),
    PRIMARY KEY (component_id, exp_code, time),
    FOREIGN KEY (component_id, exp_code, time)
        REFERENCES observation(component_id, exp_code, time) ON DELETE CASCADE,
    FOREIGN KEY (component_id) REFERENCES transducer(component_id)
);

-- Helpful indexes for the demo queries (joins/filters on experiment + time)
CREATE INDEX idx_observation_exp  ON observation(exp_code, time);
CREATE INDEX idx_machine_segment  ON machine(segment_name);
CREATE INDEX idx_machine_coord    ON machine(coordinator_id);
