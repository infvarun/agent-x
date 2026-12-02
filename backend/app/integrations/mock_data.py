"""Deterministic sample data for the mock ServiceNow / Dynatrace connectors."""

# email, name, title (kept blank — role badges come strictly from RBAC), network_id (Pfizer NTID), default AD CN groups
# Exact roster: 1 Admin + 2 Leads + 4 Normal Users
USERS = [
    ("jordan.lee@pfizer.com", "Jordan Lee", "", "LEEJ08", ["PFZ-OPT-BASE-USER", "PFZ-OPT-ADMIN", "PFZ-OPT-DPE-LEAD"]),
    ("maya.chen@pfizer.com", "Maya Chen", "", "CHENM12", ["PFZ-OPT-BASE-USER", "PFZ-OPT-DPE-LEAD"]),
    ("priya.shah@pfizer.com", "Priya Shah", "", "SHAHP05", ["PFZ-OPT-BASE-USER", "PFZ-OPT-CLINICAL-LEAD", "PFZ-OPT-SUPPLY-LEAD"]),
    ("alex.kim@pfizer.com", "Alex Kim", "", "KIMA04", ["PFZ-OPT-BASE-USER", "PFZ-OPT-DPE-MEMBER"]),
    ("nina.patel@pfizer.com", "Nina Patel", "", "PATELN09", ["PFZ-OPT-BASE-USER", "PFZ-OPT-DPE-MEMBER"]),
    ("omar.haddad@pfizer.com", "Omar Haddad", "", "HADDADO3", ["PFZ-OPT-BASE-USER", "PFZ-OPT-DPE-MEMBER", "PFZ-OPT-SUPPLY-MEMBER"]),
    ("grace.liu@pfizer.com", "Grace Liu", "", "LIUG02", ["PFZ-OPT-BASE-USER", "PFZ-OPT-CLINICAL-MEMBER"]),
    ("sam.taylor@pfizer.com", "Sam Taylor", "", "TAYLS01", ["PFZ-OPT-BASE-USER"]),
]

# team name -> (lead_cn_group, member_cn_group)
TEAM_CN_GROUPS = {
    "Digital Patient Experience": ("PFZ-OPT-DPE-LEAD", "PFZ-OPT-DPE-MEMBER"),
    "Clinical Platforms": ("PFZ-OPT-CLINICAL-LEAD", "PFZ-OPT-CLINICAL-MEMBER"),
    "Global Supply Operations": ("PFZ-OPT-SUPPLY-LEAD", "PFZ-OPT-SUPPLY-MEMBER"),
}

# team name, description, [(email, role)]
TEAMS = [
    (
        "Digital Patient Experience",
        "Patient-facing platforms and digital services.",
        [
            ("maya.chen@pfizer.com", "lead"),
            ("jordan.lee@pfizer.com", "lead"),
            ("alex.kim@pfizer.com", "member"),
            ("nina.patel@pfizer.com", "member"),
            ("omar.haddad@pfizer.com", "member"),
        ],
    ),
    (
        "Clinical Platforms",
        "Clinical trial and research operations.",
        [("priya.shah@pfizer.com", "lead"), ("grace.liu@pfizer.com", "member")],
    ),
    (
        "Global Supply Operations",
        "Supply chain and distribution systems.",
        [("priya.shah@pfizer.com", "lead"), ("omar.haddad@pfizer.com", "member")],
    ),
]

# sys_id, number, name, kind, description, owner, support_group, service, offering, entity
CIS = [
    ("ci-psp", "CI-10428", "Patient Services Portal", "Custom",
     "Patient-facing portal for co-pay, enrollment, and support programs (React + Java microservices on AWS).",
     "Maya Chen", "PSP Application Support", "Patient Services", "Patient Portal", "SERVICE-PSP-CHECKOUT"),
    ("ci-cth", "CI-10562", "Clinical Trial Hub", "SaaS",
     "Vendor-hosted clinical trial management platform with Pfizer integrations for enrollment and study data.",
     "Priya Shah", "Clinical Platforms Support", "Clinical Trials", "Trial Management", "SERVICE-CTH-SYNC"),
    ("ci-sct", "CI-10697", "Supply Chain Control Tower", "COTS",
     "Commercial supply-chain visibility suite tracking inventory, shipments, and supplier feeds.",
     "Sam Rivera", "Supply Chain Operations", "Global Supply", "Supply Monitoring", "SERVICE-SCT-INGEST"),
    ("ci-mic", "CI-10831", "Medical Information Cloud", "SaaS",
     "Medical information content delivery and inquiry management for HCPs.",
     "Jordan Lee", "Medical Information Support", "Medical Information", "Content Delivery", "SERVICE-MIC-SEARCH"),
    ("ci-erc", "CI-10903", "Enterprise Request Center", "SaaS",
     "Employee self-service request catalog and approvals.",
     "Nina Patel", "Enterprise Service Desk", "Employee Services", "Request Center", "SERVICE-ERC-FORMS"),
    ("ci-lop", "CI-11056", "Learning Operations", "COTS",
     "Learning management system for GxP and compliance training.",
     "Grace Liu", "Learning Platform Support", "Learning Services", "Learning Portal", "SERVICE-LOP-LAUNCH"),
    ("ci-lab", "CI-11204", "Lab Data Exchange", "Custom",
     "Integration hub moving lab instrument results into LIMS and the data lake.",
     "Grace Liu", "Clinical Platforms Support", "Research Data", "Lab Integrations", "SERVICE-LDX-PIPELINE"),
    ("ci-hcp", "CI-11318", "HCP Engagement Portal", "Custom",
     "Healthcare-professional portal for samples, events, and medical inquiries.",
     "Jordan Lee", "PSP Application Support", "HCP Services", "HCP Portal", "SERVICE-HCP-WEB"),
]

# Team links: team name -> [(ci sys_id, runbook)]
TEAM_APPS = {
    "Digital Patient Experience": ["ci-psp", "ci-mic"],
    "Clinical Platforms": ["ci-cth"],
    "Global Supply Operations": ["ci-sct"],
}

# Incidents per CI: (short_description, description, priority, state, assigned_to, opened_by, minutes_ago, category, notes)
INCIDENTS = {
    "ci-psp": [
        ("Checkout response time above baseline",
         "Users report the co-pay checkout step takes 8–12 seconds. Dynatrace shows response time on the checkout service rising since 09:40.",
         "2 - High", "In Progress", "Alex Kim", "Alex Kim", 18, "Performance",
         ["Dynatrace problem P-2611 correlates with checkout latency.", "DB connection pool on payments-db at 96% utilization."]),
        ("Intermittent sign-in failures",
         "Roughly 3% of sign-ins fail with 'callback error' after the identity provider redirect.",
         "3 - Moderate", "New", "Maya Chen", "Service Desk", 42, "Authentication", []),
        ("Notification emails delayed",
         "Enrollment confirmation emails are delayed by up to 45 minutes. Queue depth increasing on notification worker.",
         "4 - Low", "On Hold", "Alex Kim", "Service Desk", 1300, "Messaging",
         ["Waiting on vendor (email relay) to confirm throttling."]),
        ("Document upload fails for PDF > 10MB",
         "Patients cannot upload insurance documents larger than 10MB; API gateway returns 413.",
         "3 - Moderate", "Resolved", "Omar Haddad", "Service Desk", 4300, "Application", ["Gateway body limit raised to 25MB via CHG0030112."]),
    ],
    "ci-cth": [
        ("Trial enrollment sync delayed",
         "Enrollment records from sites are not appearing in Trial Hub for 2+ hours. Sync worker retrying downstream integration.",
         "2 - High", "In Progress", "Grace Liu", "Priya Shah", 25, "Integration",
         ["Vendor API returning HTTP 429 since 08:55.", "Retry backoff at maximum (15 min)."]),
        ("Study dashboard loads slowly",
         "Study overview dashboard takes ~20s to load for large studies.",
         "3 - Moderate", "New", "", "Service Desk", 95, "Performance", []),
        ("Scheduled export incomplete",
         "Nightly export to the data lake stopped after the first batch.",
         "3 - Moderate", "On Hold", "Grace Liu", "Service Desk", 1500, "Batch", []),
    ],
    "ci-sct": [
        ("Inventory updates delayed",
         "Supplier inventory feed is 3 hours older than the refresh window.",
         "2 - High", "New", "Sam Rivera", "Service Desk", 33, "Integration", []),
        ("Shipment status missing for EU lanes",
         "Shipment events for EU lanes arrive without a matching reference ID.",
         "3 - Moderate", "In Progress", "Omar Haddad", "Sam Rivera", 240, "Data", ["Mapping table missing 14 new carrier codes."]),
        ("Daily reconciliation delayed",
         "Reconciliation job finished 2h late due to slow input feed.",
         "4 - Low", "Resolved", "Sam Rivera", "Service Desk", 2900, "Batch", []),
    ],
    "ci-mic": [
        ("Article search timing out",
         "HCP-facing article search returns 504 for ~10% of queries.",
         "2 - High", "In Progress", "Nina Patel", "Service Desk", 55, "Performance",
         ["Search index cluster node 3 at 98% heap."]),
        ("Content publishing queue backed up",
         "Publishing queue age rose to 40 minutes after the last publishing window.",
         "3 - Moderate", "New", "", "Jordan Lee", 130, "Application", []),
    ],
    "ci-erc": [
        ("Request forms loading slowly", "Catalog forms take 6–8s to render.", "3 - Moderate", "New", "Nina Patel", "Service Desk", 70, "Performance", []),
        ("Approval reminders delayed", "Reminder scheduler is running 2 hours behind.", "4 - Low", "In Progress", "Nina Patel", "Service Desk", 400, "Batch", []),
    ],
    "ci-lop": [
        ("Course launch errors", "Learners see 'content failed to load' for SCORM courses.", "2 - High", "New", "Grace Liu", "Service Desk", 45, "Application", []),
        ("Completion records out of sync", "Completion import backlog growing since yesterday.", "3 - Moderate", "In Progress", "Grace Liu", "Service Desk", 1100, "Integration", []),
    ],
    "ci-lab": [
        ("Instrument results not arriving in LIMS", "Results from 2 HPLC instruments missing since 07:00.", "2 - High", "New", "Grace Liu", "Service Desk", 60, "Integration", []),
    ],
    "ci-hcp": [
        ("Sample request form validation error", "Form rejects valid NPI numbers starting with 2.", "3 - Moderate", "New", "Jordan Lee", "Service Desk", 200, "Application", []),
    ],
}

# Changes: (short_description, type, state, risk, days_offset, implementation_plan)
CHANGES = {
    "ci-psp": [
        ("Increase payments-db connection pool from 50 to 80", "Normal", "Assess", "Moderate", 1,
         "1. Update pool size in config service.\n2. Rolling restart of checkout pods.\n3. Monitor pool utilization for 30 min."),
        ("Patient portal release 4.18", "Normal", "Scheduled", "Moderate", 3, "Blue/green deployment via pipeline."),
        ("Raise API gateway body limit to 25MB", "Standard", "Closed", "Low", -3, "Apply gateway policy update."),
    ],
    "ci-cth": [("Rotate vendor API credentials", "Standard", "Scheduled", "Low", 2, "Rotate secret in vault; update integration.")],
    "ci-sct": [("Add 14 EU carrier codes to mapping table", "Normal", "New", "Low", 1, "Insert mapping rows; replay last 24h events.")],
    "ci-mic": [("Scale search cluster from 3 to 5 nodes", "Normal", "Authorize", "Moderate", 1, "Add nodes; rebalance shards.")],
}

REQUESTS = {
    "ci-psp": [("Access request: Dynatrace read-only for new engineer", "Open", "Nina Patel"),
               ("New environment variable for staging", "Work in Progress", "Omar Haddad")],
    "ci-cth": [("Add study coordinator role for site 1042", "Open", "Grace Liu")],
    "ci-sct": [("Report export for EU lanes", "Open", "Sam Rivera")],
    "ci-mic": [("Create new content category: Oncology", "Open", "Jordan Lee")],
}

# Dynatrace problems: (title, severity, status, impact, root_cause, affected_users, minutes_ago)
PROBLEMS = {
    "SERVICE-PSP-CHECKOUT": [
        ("Response time degradation on CheckoutService", "PERFORMANCE", "OPEN", "SERVICE",
         "Database connection pool exhaustion on payments-db (wait time +480%)", 1240, 22),
        ("Failure rate increase on IdentityCallback", "ERROR", "OPEN", "SERVICE",
         "HTTP 502 from identity provider callback endpoint", 310, 47),
    ],
    "SERVICE-CTH-SYNC": [("Failure rate increase on EnrollmentSyncWorker", "ERROR", "OPEN", "SERVICE",
                          "Downstream vendor API responding 429 Too Many Requests", 0, 30)],
    "SERVICE-SCT-INGEST": [("Processing delay on SupplierFeedIngest", "PERFORMANCE", "OPEN", "SERVICE",
                            "Upstream SFTP delivery late by 2h 50m", 0, 40)],
    "SERVICE-MIC-SEARCH": [("Response time degradation on ArticleSearch", "PERFORMANCE", "OPEN", "SERVICE",
                            "JVM heap saturation on search-node-3", 820, 60),
                           ("Host unavailable: search-node-2", "AVAILABILITY", "CLOSED", "INFRASTRUCTURE",
                            "Planned reboot exceeded window", 0, 2000)],
    "SERVICE-LOP-LAUNCH": [("Failure rate increase on CourseLaunch", "ERROR", "OPEN", "SERVICE",
                            "CDN returning 403 for SCORM packages", 450, 50)],
}

# Baselines for synthetic metrics: entity -> (response_ms, failure_pct, throughput_rpm, cpu_pct)
BASELINES = {
    "SERVICE-PSP-CHECKOUT": (420, 0.6, 1800, 41),
    "SERVICE-CTH-SYNC": (900, 0.4, 240, 33),
    "SERVICE-SCT-INGEST": (1500, 0.3, 120, 28),
    "SERVICE-MIC-SEARCH": (310, 0.5, 950, 52),
    "SERVICE-ERC-FORMS": (650, 0.3, 600, 37),
    "SERVICE-LOP-LAUNCH": (520, 0.7, 400, 30),
    "SERVICE-LDX-PIPELINE": (1100, 0.2, 90, 25),
    "SERVICE-HCP-WEB": (380, 0.4, 700, 35),
}

RUNBOOKS = {
    "ci-psp": """# Patient Services Portal — Operations runbook

## Architecture
- Web (React) → API Gateway → checkout-service, enrollment-service, identity-callback
- Data: payments-db (PostgreSQL, pool 50), enrollment-db
- Messaging: notification-worker (SQS → email relay)

## Common issues
### Checkout latency
1. Check Dynatrace `CheckoutService` response time and DB connection wait time.
2. If pool utilization > 90%, raise a Normal change to increase the pool (see CHG template).
3. Do **not** restart payments-db during business hours.

### Sign-in failures
1. Check `IdentityCallback` failure rate; compare against IdP status page.
2. Escalate to IAM team (assignment group "Identity Platform") if IdP-side.

## Escalation
- Primary: PSP Application Support (Maya Chen, Jordan Lee)
- P1: page on-call via ServiceNow major incident process.
""",
    "ci-cth": """# Clinical Trial Hub — Operations runbook

- SaaS vendor: support portal ticket required for platform issues.
- Enrollment sync runs every 5 minutes; vendor rate limit is 600 req/min.
- On HTTP 429: reduce batch size to 50 and notify vendor; do not disable retries.
- Escalation: Clinical Platforms Support (Priya Shah).
""",
    "ci-sct": """# Supply Chain Control Tower — Operations runbook

- Supplier feeds arrive via SFTP hourly; ingest job polls every 10 minutes.
- Missing carrier mappings: add rows to `carrier_map` via Normal change, then replay events.
- Escalation: Supply Chain Operations (Sam Rivera).
""",
    "ci-mic": """# Medical Information Cloud — Operations runbook

- Search runs on a 3-node cluster; heap > 90% on any node degrades search latency.
- Mitigation: rolling restart of the affected node (Standard change), then scale out via Normal change.
- Escalation: Medical Information Support (Jordan Lee).
""",
}
