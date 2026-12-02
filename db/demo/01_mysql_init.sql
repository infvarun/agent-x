-- =============================================================================
-- Optimus Demo DB — MySQL 8.4 (`pfizer_orders`)
-- Mounted automatically by docker-compose.yml via docker/demo-dbs/mysql-init.sql
-- Manual apply:
--   mysql -h 127.0.0.1 -P 3306 -u root -poptimus_mysql_pass pfizer_orders < db/demo/01_mysql_init.sql
-- =============================================================================

CREATE DATABASE IF NOT EXISTS pfizer_orders;
USE pfizer_orders;

CREATE TABLE IF NOT EXISTS copay_claims (
  claim_id VARCHAR(32) PRIMARY KEY,
  patient_ref VARCHAR(32) NOT NULL,
  therapy_area VARCHAR(64) NOT NULL,
  status VARCHAR(24) NOT NULL,
  amount_usd DECIMAL(10,2) NOT NULL,
  submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS patient_enrollments (
  enrollment_id INT AUTO_INCREMENT PRIMARY KEY,
  program_name VARCHAR(96) NOT NULL,
  region VARCHAR(32) NOT NULL,
  tier VARCHAR(24) NOT NULL,
  active_flag TINYINT(1) DEFAULT 1,
  enrolled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pharmacy_fulfillments (
  fulfillment_id VARCHAR(32) PRIMARY KEY,
  claim_id VARCHAR(32) NOT NULL,
  hub_partner VARCHAR(64) NOT NULL,
  sla_minutes INT NOT NULL,
  state VARCHAR(24) NOT NULL
);

INSERT IGNORE INTO copay_claims (claim_id, patient_ref, therapy_area, status, amount_usd) VALUES
  ('CLM-90411', 'PAT-88210', 'Oncology', 'APPROVED', 145.00),
  ('CLM-90412', 'PAT-88244', 'Immunology', 'PENDING_AUTH', 220.50),
  ('CLM-90413', 'PAT-88301', 'Vaccines', 'APPROVED', 45.00),
  ('CLM-90414', 'PAT-88359', 'Internal Medicine', 'TIMEOUT_RETRY', 310.00),
  ('CLM-90415', 'PAT-88402', 'Rare Disease', 'APPROVED', 485.00);

INSERT IGNORE INTO patient_enrollments (enrollment_id, program_name, region, tier, active_flag) VALUES
  (1, 'Pfizer Oncology Together', 'US-East', 'Priority', 1),
  (2, 'Co-Pay Assistance Portal', 'US-West', 'Standard', 1),
  (3, 'Specialty Hub Direct', 'EU-Central', 'Priority', 1),
  (4, 'Vaccines Access Program', 'US-Midwest', 'Standard', 1);

INSERT IGNORE INTO pharmacy_fulfillments (fulfillment_id, claim_id, hub_partner, sla_minutes, state) VALUES
  ('FUL-5501', 'CLM-90411', 'CVS Specialty', 14, 'DISPATCHED'),
  ('FUL-5502', 'CLM-90412', 'Accredo Health', 42, 'QUEUED'),
  ('FUL-5503', 'CLM-90414', 'OptumRx Hub', 88, 'DELAYED');

GRANT SELECT ON pfizer_orders.* TO 'pfizer_ro'@'%';
FLUSH PRIVILEGES;
