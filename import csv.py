import csv
import os
import sqlite3
import statistics

def safe_int(val, default=0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(float(str(val).strip()))
    except (ValueError, TypeError):
        return default

def safe_float(val, default=None):
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(str(val).strip())
    except (ValueError, TypeError):
        return default

# 1. FIND THE CSV AUTOMATICALLY
csv_path = "raw_patient_data.csv"
if not os.path.exists(csv_path):
    csv_path = os.path.join(os.path.expanduser("~"), "Downloads", "raw_patient_data.csv")

if not os.path.exists(csv_path):
    print("ERROR: Put raw_patient_data.csv in the same folder as this script and run again.")
    raise SystemExit

# 2. READ & CLEAN DATA
seen_ids = set()
clean_rows = []
valid_ages = []
valid_los = []

with open(csv_path, mode="r", encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)
    for row in reader:
        pid = (row.get("patient_id") or "").strip()
        if not pid or pid in seen_ids:
            continue
        seen_ids.add(pid)

        # Clean Gender
        g = (row.get("gender") or "").strip().upper()
        if g in ("M", "MALE"):
            gender = "Male"
        elif g in ("F", "FEMALE"):
            gender = "Female"
        else:
            gender = "Unknown"

        # Clean Department
        dept = (row.get("department") or "").strip().title()
        if dept == "Gen Med":
            dept = "General Medicine"
        elif not dept:
            dept = "Unknown"

        # Clean Text Fields
        ethnicity = (row.get("ethnicity") or "").strip().title() or "Unknown"
        insurance = (row.get("insurance_type") or "").strip().title() or "Unknown"

        # Parse Numbers Safely with Range Checks
        raw_age = safe_int(row.get("age"), default=-1)
        age = raw_age if 18 <= raw_age <= 110 else None

        raw_los = safe_float(row.get("length_of_stay"), default=None)
        los = raw_los if (raw_los is not None and 0.1 <= raw_los <= 120) else None

        if age is not None:
            valid_ages.append(age)
        if los is not None:
            valid_los.append(los)

        clean_rows.append({
            "patient_id": pid,
            "age": age,
            "gender": gender,
            "ethnicity": ethnicity,
            "insurance_type": insurance,
            "department": dept,
            "comorbidity_count": safe_int(row.get("comorbidity_count"), 0),
            "heart_failure": safe_int(row.get("heart_failure"), 0),
            "ckd": safe_int(row.get("ckd"), 0),
            "length_of_stay": los,
            "time_to_readmission_days": safe_int(row.get("time_to_readmission_days"), 365),
            "readmitted_event": safe_int(row.get("readmitted_event"), 0),
        })

# Impute missing/outlier ages and length of stay using medians
med_age = int(round(statistics.median(valid_ages))) if valid_ages else 55
med_los = round(statistics.median(valid_los), 1) if valid_los else 4.0

for r in clean_rows:
    if r["age"] is None:
        r["age"] = med_age
    if r["length_of_stay"] is None:
        r["length_of_stay"] = med_los

# 3. LOAD INTO SQLITE DATABASE (EXACT TUPLES MATCHING EACH TABLE)
patient_tuples = [
    (r["patient_id"], r["age"], r["gender"], r["ethnicity"], r["insurance_type"])
    for r in clean_rows
]

admission_tuples = [
    (
        r["patient_id"], r["department"], r["comorbidity_count"],
        r["heart_failure"], r["ckd"], r["length_of_stay"],
        r["time_to_readmission_days"], r["readmitted_event"]
    )
    for r in clean_rows
]

with sqlite3.connect("healthcare.db") as conn:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("DROP TABLE IF EXISTS admissions;")
    conn.execute("DROP TABLE IF EXISTS patients;")

    conn.execute("""
        CREATE TABLE patients (
            patient_id TEXT PRIMARY KEY,
            age INTEGER NOT NULL,
            gender TEXT NOT NULL,
            ethnicity TEXT NOT NULL,
            insurance_type TEXT NOT NULL
        );
    """)

    conn.execute("""
        CREATE TABLE admissions (
            admission_id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id TEXT NOT NULL,
            department TEXT NOT NULL,
            comorbidity_count INTEGER NOT NULL,
            heart_failure INTEGER NOT NULL,
            ckd INTEGER NOT NULL,
            length_of_stay REAL NOT NULL,
            time_to_readmission_days INTEGER NOT NULL,
            readmitted_event INTEGER NOT NULL,
            FOREIGN KEY (patient_id) REFERENCES patients(patient_id)
        );
    """)

    conn.executemany(
        "INSERT INTO patients (patient_id, age, gender, ethnicity, insurance_type) VALUES (?, ?, ?, ?, ?)",
        patient_tuples
    )
    conn.executemany(
        """INSERT INTO admissions (
            patient_id, department, comorbidity_count, heart_failure,
            ckd, length_of_stay, time_to_readmission_days, readmitted_event
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        admission_tuples
    )

    # 4. RUN SQL QUERIES & PRINT RESULTS
    print("\n--- DEPARTMENT READMISSION RATES (SQL OUTPUT) ---")
    for dept_name, total, rate in conn.execute("""
        SELECT department,
               COUNT(*) AS total,
               ROUND(100.0 * SUM(readmitted_event) / COUNT(*), 1) AS readmit_pct
        FROM admissions
        GROUP BY department
        ORDER BY readmit_pct DESC;
    """):
        print(f"{dept_name:<18} | Patients: {total:<5} | Readmission Rate: {rate}%")

# 5. EXPORT CLEAN CSV FOR POWER BI
if clean_rows:
    with open("clean_patient_data.csv", mode="w", encoding="utf-8", newline="") as out_f:
        writer = csv.DictWriter(out_f, fieldnames=list(clean_rows[0].keys()))
        writer.writeheader()
        writer.writerows(clean_rows)

print(f"\nSuccess! Cleaned {len(clean_rows)} records and saved healthcare.db + clean_patient_data.csv")
