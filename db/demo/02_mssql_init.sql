-- =============================================================================
-- Optimus Demo DB — Microsoft SQL Server / Azure SQL Edge (`pfizer_supply`)
-- Idempotent T-SQL schema and seed script (also automated via docker/demo-dbs/seed_demo_dbs.py)
-- Manual apply:
--   sqlcmd -S 127.0.0.1,1433 -U sa -P "Optimus_Mssql_Pass1!" -i db/demo/02_mssql_init.sql
-- =============================================================================

IF DB_ID('pfizer_supply') IS NULL
    CREATE DATABASE pfizer_supply;
GO

USE pfizer_supply;
GO

IF OBJECT_ID('dbo.cold_chain_shipments', 'U') IS NULL
CREATE TABLE dbo.cold_chain_shipments (
    shipment_id VARCHAR(32) PRIMARY KEY,
    lot_number VARCHAR(32) NOT NULL,
    destination_hub VARCHAR(64) NOT NULL,
    temp_celsius DECIMAL(5,2) NOT NULL,
    status VARCHAR(24) NOT NULL
);
GO

IF OBJECT_ID('dbo.warehouse_inventory', 'U') IS NULL
CREATE TABLE dbo.warehouse_inventory (
    sku_code VARCHAR(32) PRIMARY KEY,
    facility VARCHAR(64) NOT NULL,
    on_hand_units INT NOT NULL,
    reorder_threshold INT NOT NULL
);
GO

IF OBJECT_ID('dbo.lot_releases', 'U') IS NULL
CREATE TABLE dbo.lot_releases (
    lot_number VARCHAR(32) PRIMARY KEY,
    product_family VARCHAR(64) NOT NULL,
    qa_disposition VARCHAR(24) NOT NULL,
    released_by VARCHAR(64) NOT NULL
);
GO

IF NOT EXISTS (SELECT 1 FROM dbo.cold_chain_shipments)
INSERT INTO dbo.cold_chain_shipments (shipment_id, lot_number, destination_hub, temp_celsius, status) VALUES
    ('SHP-7001', 'LOT-2026-A1', 'Kalamazoo Cold Hub', -68.40, 'IN_TRANSIT'),
    ('SHP-7002', 'LOT-2026-B4', 'Puurs EU Depot', -70.10, 'DELIVERED'),
    ('SHP-7003', 'LOT-2026-C9', 'Memphis Gateway', -64.80, 'TEMP_WATCH'),
    ('SHP-7004', 'LOT-2026-D2', 'Tokyo Narita Vault', -69.50, 'IN_TRANSIT');
GO

IF NOT EXISTS (SELECT 1 FROM dbo.warehouse_inventory)
INSERT INTO dbo.warehouse_inventory (sku_code, facility, on_hand_units, reorder_threshold) VALUES
    ('SKU-ONC-401', 'Kalamazoo Plant', 18400, 5000),
    ('SKU-IMM-212', 'Puurs Belgium', 9200, 4000),
    ('SKU-VAC-905', 'Pleasant Prairie', 42500, 12000);
GO

IF NOT EXISTS (SELECT 1 FROM dbo.lot_releases)
INSERT INTO dbo.lot_releases (lot_number, product_family, qa_disposition, released_by) VALUES
    ('LOT-2026-A1', 'Oncology Biologics', 'RELEASED', 'Dr. R. Nair'),
    ('LOT-2026-B4', 'mRNA Platform', 'RELEASED', 'Dr. M. Silva'),
    ('LOT-2026-C9', 'Immunology Mab', 'QA_HOLD', 'Dr. K. Chen');
GO
