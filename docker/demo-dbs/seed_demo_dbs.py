"""Bootstrap realistic Pfizer demo schemas & rows into Docker MySQL, MSSQL, Oracle, and Redis."""

from __future__ import annotations

import time


def wait_and_run(label: str, fn, retries: int = 25, delay: float = 3.0) -> None:
    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            res = fn()
            print(f"[OK] {label} (attempt {attempt}): {res}")
            return
        except Exception as exc:
            last_err = str(exc)
            if attempt < retries:
                time.sleep(delay)
    print(f"[FAIL] {label} after {retries} attempts: {last_err}")


def seed_mysql() -> str:
    import pymysql

    conn = pymysql.connect(
        host="127.0.0.1", port=3306, user="pfizer_ro", password="optimus_mysql_pass", database="pfizer_orders", connect_timeout=4
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION(), COUNT(*) FROM copay_claims")
            ver, cnt = cur.fetchone()
            return f"MySQL {ver} · copay_claims={cnt} rows"
    finally:
        conn.close()


def seed_mssql() -> str:
    import pytds

    with pytds.connect(
        server="127.0.0.1", port=1433, database="master", user="sa", password="Optimus_Mssql_Pass1!", autocommit=True, timeout=5
    ) as conn:
        with conn.cursor() as cur:
            cur.execute("IF DB_ID('pfizer_supply') IS NULL CREATE DATABASE pfizer_supply")

    with pytds.connect(
        server="127.0.0.1", port=1433, database="pfizer_supply", user="sa", password="Optimus_Mssql_Pass1!", autocommit=True, timeout=5
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                IF OBJECT_ID('dbo.cold_chain_shipments', 'U') IS NULL
                CREATE TABLE dbo.cold_chain_shipments (
                    shipment_id VARCHAR(32) PRIMARY KEY,
                    lot_number VARCHAR(32) NOT NULL,
                    destination_hub VARCHAR(64) NOT NULL,
                    temp_celsius DECIMAL(5,2) NOT NULL,
                    status VARCHAR(24) NOT NULL
                )
                """
            )
            cur.execute(
                """
                IF OBJECT_ID('dbo.warehouse_inventory', 'U') IS NULL
                CREATE TABLE dbo.warehouse_inventory (
                    sku_code VARCHAR(32) PRIMARY KEY,
                    facility VARCHAR(64) NOT NULL,
                    on_hand_units INT NOT NULL,
                    reorder_threshold INT NOT NULL
                )
                """
            )
            cur.execute(
                """
                IF OBJECT_ID('dbo.lot_releases', 'U') IS NULL
                CREATE TABLE dbo.lot_releases (
                    lot_number VARCHAR(32) PRIMARY KEY,
                    product_family VARCHAR(64) NOT NULL,
                    qa_disposition VARCHAR(24) NOT NULL,
                    released_by VARCHAR(64) NOT NULL
                )
                """
            )
            cur.execute("SELECT COUNT(*) FROM dbo.cold_chain_shipments")
            if cur.fetchone()[0] == 0:
                cur.execute(
                    """
                    INSERT INTO dbo.cold_chain_shipments VALUES
                    ('SHP-7001', 'LOT-2026-A1', 'Kalamazoo Cold Hub', -68.40, 'IN_TRANSIT'),
                    ('SHP-7002', 'LOT-2026-B4', 'Puurs EU Depot', -70.10, 'DELIVERED'),
                    ('SHP-7003', 'LOT-2026-C9', 'Memphis Gateway', -64.80, 'TEMP_WATCH'),
                    ('SHP-7004', 'LOT-2026-D2', 'Tokyo Narita Vault', -69.50, 'IN_TRANSIT')
                    """
                )
            cur.execute("SELECT COUNT(*) FROM dbo.warehouse_inventory")
            if cur.fetchone()[0] == 0:
                cur.execute(
                    """
                    INSERT INTO dbo.warehouse_inventory VALUES
                    ('SKU-ONC-401', 'Kalamazoo Plant', 18400, 5000),
                    ('SKU-IMM-212', 'Puurs Belgium', 9200, 4000),
                    ('SKU-VAC-905', 'Pleasant Prairie', 42500, 12000)
                    """
                )
            cur.execute("SELECT COUNT(*) FROM dbo.lot_releases")
            if cur.fetchone()[0] == 0:
                cur.execute(
                    """
                    INSERT INTO dbo.lot_releases VALUES
                    ('LOT-2026-A1', 'Oncology Biologics', 'RELEASED', 'Dr. R. Nair'),
                    ('LOT-2026-B4', 'mRNA Platform', 'RELEASED', 'Dr. M. Silva'),
                    ('LOT-2026-C9', 'Immunology Mab', 'QA_HOLD', 'Dr. K. Chen')
                    """
                )
            cur.execute("SELECT @@VERSION, (SELECT COUNT(*) FROM dbo.cold_chain_shipments)")
            ver, cnt = cur.fetchone()
            return f"{str(ver).splitlines()[0]} · cold_chain_shipments={cnt} rows"


def seed_oracle() -> str:
    import oracledb

    with oracledb.connect(
        user="pfizer_clinical", password="Optimus_Oracle_Pass1", dsn="127.0.0.1:1521/FREEPDB1", tcp_connect_timeout=5
    ) as conn:
        ver = conn.version
        with conn.cursor() as cur:
            for ddl in [
                """
                CREATE TABLE CLINICAL_TRIALS (
                    TRIAL_ID VARCHAR2(32) PRIMARY KEY,
                    PROTOCOL_NAME VARCHAR2(120) NOT NULL,
                    PHASE VARCHAR2(16) NOT NULL,
                    STATUS VARCHAR2(24) NOT NULL,
                    ENROLLED_COUNT NUMBER(8) NOT NULL
                )
                """,
                """
                CREATE TABLE TRIAL_SITES (
                    SITE_CODE VARCHAR2(24) PRIMARY KEY,
                    TRIAL_ID VARCHAR2(32) NOT NULL,
                    COUNTRY VARCHAR2(48) NOT NULL,
                    INVESTIGATOR VARCHAR2(80) NOT NULL,
                    ACTIVE_FLAG NUMBER(1) DEFAULT 1
                )
                """,
                """
                CREATE TABLE ADVERSE_EVENTS (
                    EVENT_ID VARCHAR2(32) PRIMARY KEY,
                    TRIAL_ID VARCHAR2(32) NOT NULL,
                    SEVERITY VARCHAR2(24) NOT NULL,
                    REVIEW_STATE VARCHAR2(24) NOT NULL
                )
                """,
            ]:
                try:
                    cur.execute(ddl)
                except oracledb.DatabaseError as exc:
                    if "ORA-00955" not in str(exc):
                        raise

            cur.execute("SELECT COUNT(*) FROM CLINICAL_TRIALS")
            if cur.fetchone()[0] == 0:
                cur.executemany(
                    "INSERT INTO CLINICAL_TRIALS VALUES (:1, :2, :3, :4, :5)",
                    [
                        ("CT-2026-ONC1", "Phase III Solid Tumor Biomarker Study", "Phase III", "RECRUITING", 418),
                        ("CT-2026-IMM2", "Autoimmune Pathway Biologic Efficacy", "Phase II", "ACTIVE", 206),
                        ("CT-2026-VAC3", "Next-Gen Multivalent Respiratory Study", "Phase III", "FOLLOW_UP", 1120),
                    ],
                )
            cur.execute("SELECT COUNT(*) FROM TRIAL_SITES")
            if cur.fetchone()[0] == 0:
                cur.executemany(
                    "INSERT INTO TRIAL_SITES VALUES (:1, :2, :3, :4, :5)",
                    [
                        ("US-BOS-01", "CT-2026-ONC1", "United States", "Dr. Elena Vance", 1),
                        ("DE-MUC-04", "CT-2026-ONC1", "Germany", "Dr. Lukas Weber", 1),
                        ("JP-TYO-02", "CT-2026-IMM2", "Japan", "Dr. Kenji Sato", 1),
                    ],
                )
            cur.execute("SELECT COUNT(*) FROM ADVERSE_EVENTS")
            if cur.fetchone()[0] == 0:
                cur.executemany(
                    "INSERT INTO ADVERSE_EVENTS VALUES (:1, :2, :3, :4)",
                    [
                        ("AE-1001", "CT-2026-ONC1", "GRADE_2", "REVIEWED"),
                        ("AE-1002", "CT-2026-IMM2", "GRADE_3", "ESCALATED"),
                    ],
                )
            conn.commit()
            # Gather quick table stats so NUM_ROWS shows cleanly in ALL_TABLES
            for tbl in ("CLINICAL_TRIALS", "TRIAL_SITES", "ADVERSE_EVENTS"):
                try:
                    cur.execute(f"ANALYZE TABLE {tbl} COMPUTE STATISTICS")
                except Exception:
                    pass
            cur.execute("SELECT COUNT(*) FROM CLINICAL_TRIALS")
            cnt = cur.fetchone()[0]
            return f"Oracle {ver} (FREEPDB1) · CLINICAL_TRIALS={cnt} rows"


def seed_redis() -> str:
    import redis

    r = redis.Redis(host="127.0.0.1", port=6379, db=0, password="optimus_redis_pass", decode_responses=True, socket_timeout=4)
    try:
        r.ping()
        r.set("psp:session:active_count", "1482")
        r.set("psp:rate_limit:copay_api", "1200/min")
        r.hset("health:checkout", mapping={"p99_ms": "420", "error_rate": "0.02%", "status": "HEALTHY"})
        r.hset("cache:formulary:v4", mapping={"entries": "3420", "region": "US-East"})
        return f"Redis {r.info('server').get('redis_version')} · db0 keys={r.dbsize()}"
    finally:
        r.close()


if __name__ == "__main__":
    wait_and_run("Redis 7", seed_redis, retries=10, delay=1.5)
    wait_and_run("MySQL 8.4", seed_mysql, retries=20, delay=2.5)
    wait_and_run("MSSQL / Azure SQL Edge", seed_mssql, retries=25, delay=3.0)
    wait_and_run("Oracle 23ai Free", seed_oracle, retries=30, delay=3.0)
